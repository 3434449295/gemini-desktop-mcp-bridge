"""Offline tests for default web transport, Starlette ExtHub, Pin lifecycle, and MCP banner auto-allow."""
import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import bridge
import ext_hub
import gemini_web
from ext_engine import ExtensionBrowserEngine
from sessions import Pin


class WebBridgeTests(unittest.TestCase):
    def test_default_transport_is_web_with_desktop_override(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GEMINI_BRIDGE_TRANSPORT", None)
            self.assertEqual(bridge._default_transport(), "web")
        with patch.dict(os.environ, {"GEMINI_BRIDGE_TRANSPORT": "desktop"}):
            self.assertEqual(bridge._default_transport(), "desktop")
        with patch.dict(os.environ, {"GEMINI_BRIDGE_TRANSPORT": "invalid"}):
            self.assertEqual(bridge._default_transport(), "web")

    def test_init_extension_creates_token_and_config(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "state"
            ext_dir = Path(td) / "extension"
            token, cfg = gemini_web.init_extension(root, ext_dir, port=18777)
            self.assertEqual(len(token), 48)
            self.assertTrue(cfg.is_file())
            txt = cfg.read_text(encoding="utf-8")
            self.assertIn("http://127.0.0.1:18777", txt)
            self.assertIn(token, txt)
            # Re-running reuses the same token.
            token2, _ = gemini_web.init_extension(root, ext_dir, port=18777)
            self.assertEqual(token, token2)

    def test_ext_hub_poll_and_submit_roundtrip(self):
        async def run():
            hub = ext_hub.ExtHub("tok123", port=18766)
            hub.touch("1.2.50")
            self.assertTrue(hub.is_connected())

            async def worker():
                polled = await hub.poll(timeout_s=2.0)
                cmd = polled["cmd"]
                self.assertEqual(cmd["op"], "exec")
                hub.submit_result(cmd["id"], True, {"value": 42})

            task = asyncio.create_task(worker())
            res = await hub.call("exec", payload={"action": "ping"}, timeout=2.0)
            await task
            return res

        self.assertEqual(asyncio.run(run()), {"value": 42})

    def test_gemini_web_pin_save_and_presubmit_rollback(self):
        seen_kwargs = {}

        async def ok_stream(prompt, paths, **kwargs):
            seen_kwargs.update(kwargs)
            yield {"type": "status", "text": "Sending to Gemini Web..."}
            yield {"type": "submitted"}
            yield {"type": "done", "reply": "web reply ok", "gemini_url": "https://gemini.google.com/app/webpin001"}

        async def fail_stream(prompt, paths, **kwargs):
            yield {"type": "error", "error": "extension disconnected"}

        fake_ok = SimpleNamespace(send_chat_stream=ok_stream)
        fake_fail = SimpleNamespace(send_chat_stream=fail_stream)

        async def run():
            with tempfile.TemporaryDirectory() as td:
                root = Path(td)
                # 1. Success saves pin URL & count
                p1 = Pin(root, "web-demo", create=True)
                evts = [
                    e async for e in gemini_web.send_chat_stream(
                        "hello", [], model="Neon", effort=["high"],
                        pin=p1, auto_allow_connector="@mypc", engine_override=fake_ok,
                    )
                ]
                self.assertEqual(seen_kwargs.get("auto_allow_connector"), "mypc")
                self.assertTrue(any(e.get("type") == "progress" for e in evts))
                self.assertEqual(p1.url, "https://gemini.google.com/app/webpin001")
                self.assertEqual(p1.count, 1)

                # 2. Pre-submit failure during rollover restores original URL
                p1.prepare_rollover(carried_summary="kept progress")
                _ = [
                    e async for e in gemini_web.send_chat_stream(
                        "@mypc continue", [], pin=p1, engine_override=fake_fail,
                    )
                ]
                self.assertEqual(p1.url, "https://gemini.google.com/app/webpin001")
                self.assertEqual(p1.count, 1)
                self.assertFalse(p1.rolling_over)

                # 3. Pre-submit failure on brand new session cleans seen claim
                p2 = Pin(root, "fresh-fail", create=True)
                _ = [
                    e async for e in gemini_web.send_chat_stream(
                        "hi", [], pin=p2, engine_override=fake_fail,
                    )
                ]
                self.assertFalse(p2.path.exists())
                self.assertFalse(p2.pending)

        asyncio.run(run())

    def test_ext_engine_auto_allow_banner_flow(self):
        eng = object.__new__(ExtensionBrowserEngine)
        eng.lock = asyncio.Lock()
        eng.slot = "main"
        eng.role = "main"
        eng._stop_seq = 0
        eng.stop_requested = False
        eng._last_url = "https://gemini.google.com/app/webmcp77"
        eng.log_fn = None
        eng._supports_latest_poll = lambda: True

        calls = []
        seq = [
            {"count": 1, "generating": True, "latest": None, "mcp_banner": True, "mcp_allowed": True},
            {"count": 1, "generating": True, "latest": None, "mcp_waiting": True},
            {"count": 2, "generating": True, "latest": {"text": "done via mcp", "images": []}},
            {"count": 2, "generating": False, "latest": {"text": "done via mcp", "images": []}},
            {"count": 2, "generating": False, "latest": {"text": "done via mcp", "images": []}},
            {"count": 2, "generating": False, "latest": {"text": "done via mcp", "images": []}},
        ]

        async def fake_exec(action, *args, timeout=20.0):
            calls.append((action, args))
            if action == "poll_latest_response_state":
                return seq.pop(0) if seq else {"count": 2, "generating": False, "latest": {"text": "done via mcp", "images": []}}
            raise AssertionError(f"Unexpected action: {action}")

        eng._exec = fake_exec
        eng._submit_prompt_locked = AsyncMock(return_value=(0, None))
        eng._is_generating = AsyncMock(return_value=False)
        eng._compose_response = AsyncMock(side_effect=lambda txt, imgs, **kw: txt)

        evts = asyncio.run(self._collect(eng.send_chat_stream("@mypc check", None, auto_allow_connector="mypc")))
        done = [e for e in evts if e.get("type") == "done"]
        self.assertEqual(len(done), 1)
        self.assertEqual(done[0]["reply"], "done via mcp")
        self.assertTrue(any(act == "poll_latest_response_state" and args == ("mypc",) for act, args in calls))

    def test_ext_engine_long_thinking_never_truncates_on_stub_or_1000_ticks(self):
        eng = object.__new__(ExtensionBrowserEngine)
        eng.lock = asyncio.Lock()
        eng.slot = "main"
        eng.role = "main"
        eng._stop_seq = 0
        eng.stop_requested = False
        eng._last_url = "https://gemini.google.com/app/longthink99"
        eng.log_fn = None
        eng._supports_latest_poll = lambda: True

        poll_seq = (
            [{"count": 1, "generating": True, "latest": {"text": "Thinking...", "thought": "analyzing", "images": []}}]
            + [{"count": 1, "generating": True, "latest": {"text": "draft lead", "thought": "", "images": []}}] * 1050
            + [{"count": 1, "generating": False, "latest": {"text": "draft lead", "thought": "", "images": []}}] * 2
            + [{"count": 1, "generating": True, "latest": {"text": "Complete final answer after long thinking.", "images": []}}]
            + [{"count": 1, "generating": False, "latest": {"text": "Complete final answer after long thinking.", "images": []}}] * 10
        )

        async def fake_exec(action, *args, timeout=20.0):
            if action == "poll_latest_response_state":
                return poll_seq.pop(0) if poll_seq else {"count": 1, "generating": False, "latest": {"text": "Complete final answer after long thinking.", "images": []}}
            raise AssertionError(f"Unexpected action: {action}")

        eng._exec = fake_exec
        eng._submit_prompt_locked = AsyncMock(return_value=(0, None))
        eng._is_generating = AsyncMock(return_value=False)
        eng._compose_response = AsyncMock(side_effect=lambda txt, imgs, **kw: txt)

        async def fast_sleep(_sec):
            return None

        with patch("ext_engine.asyncio.sleep", side_effect=fast_sleep):
            evts = asyncio.run(self._collect(eng.send_chat_stream("deep dive", None)))

        self.assertTrue(any(e.get("type") == "thought" and "analyzing" in e.get("text", "") for e in evts))
        self.assertFalse(any(e.get("type") == "chunk" and e.get("text") == "Thinking..." for e in evts))
        done = [e for e in evts if e.get("type") == "done"]
        self.assertEqual(len(done), 1)
        self.assertEqual(done[0]["reply"], "Complete final answer after long thinking.")

    def test_bridge_run_routes_web_vs_desktop(self):
        async def run():
            web_mock = AsyncMock(return_value=("web-ok", "https://gemini.google.com/app/w1"))
            desk_mock = AsyncMock(return_value=("desk-ok", "https://gemini.google.com/app/d1"))
            with patch.object(bridge, "web", web_mock), patch.object(bridge, "desktop", desk_mock):
                base_args = dict(
                    question="hi", model="", effort="", verbatim=True,
                    connector="", auto_allow_connector="", auto_rollover=False,
                    rollover_budget=6000, allow=None, server=None,
                    ext_port=18766, ext_connect_timeout=5.0,
                )
                await bridge.run(SimpleNamespace(transport="web", **base_args), None)
                self.assertEqual(web_mock.await_count, 1)
                self.assertEqual(desk_mock.await_count, 0)

                await bridge.run(SimpleNamespace(transport="desktop", **base_args), None)
                self.assertEqual(desk_mock.await_count, 1)

        asyncio.run(run())

    @staticmethod
    async def _collect(gen):
        return [e async for e in gen]


if __name__ == "__main__":
    unittest.main()
