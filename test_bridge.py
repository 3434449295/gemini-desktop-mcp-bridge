"""Offline: real stdio MCP subprocess, scripted Gemini turns."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from bridge import chat, verbatim_chat
from dsh_gemini_protocol import ToolProtocol
from sessions import Pin

CALL = ' {"name":"multiply","arguments":{"a":17,"b":23}}'


class BridgeTests(unittest.IsolatedAsyncioTestCase):
    async def test_stdio_round_trip(self):
        params = StdioServerParameters(command=sys.executable,
                                       args=[str(Path(__file__).with_name("demo_server.py"))])
        approvals = []
        markers = []

        async def ask(prompt, marker, url, model, effort):
            self.assertIn(marker, prompt)
            self.assertNotIn(marker, markers)
            markers.append(marker)
            if not url:
                self.assertIn("multiply", prompt)
                return marker + CALL, "fake-thread"
            self.assertEqual(url, "fake-thread")
            self.assertIn("391", prompt)
            # Definitions are already in this thread and must not be sent again.
            self.assertNotIn("Function definitions", prompt)
            self.assertNotIn('"parameters":', prompt)
            return "done", url

        async with stdio_client(params) as streams, ClientSession(*streams) as session:
            await session.initialize()
            answer = await chat(session, "test", ["multiply"], ask=ask,
                                confirm=lambda label, data: approvals.append(data) is None)
        self.assertEqual(answer, "done")
        self.assertEqual(len(approvals), 2)
        self.assertEqual(approvals[0]["arguments"], {"a": 17, "b": 23})
        self.assertEqual(approvals[1]["text"], ["391"])

    async def test_deny(self):
        from types import SimpleNamespace
        session = AsyncMock()
        tool = SimpleNamespace(name="multiply", description="", inputSchema={})
        session.list_tools.return_value = SimpleNamespace(tools=[tool], nextCursor=None)

        async def ask(prompt, marker, *args):
            return marker + CALL, "fake-thread"

        with self.assertRaisesRegex(RuntimeError, "Cancelled"):
            await chat(session, "test", ["multiply"], ask=ask, confirm=lambda *_: False)
        session.call_tool.assert_not_awaited()

    async def test_deny_result_keeps_it_local(self):
        from types import SimpleNamespace
        session = AsyncMock()
        tool = SimpleNamespace(name="multiply", description="", inputSchema={})
        session.list_tools.return_value = SimpleNamespace(tools=[tool], nextCursor=None)
        session.call_tool.return_value = SimpleNamespace(
            isError=False, content=[SimpleNamespace(type="text", text="391")])
        ask = AsyncMock(side_effect=lambda prompt, marker, *args: (marker + CALL, "thread"))
        decisions = iter([True, False])
        with self.assertRaisesRegex(RuntimeError, "result was not sent"):
            await chat(session, "test", ["multiply"], ask=ask,
                       confirm=lambda *_: next(decisions))
        session.call_tool.assert_awaited_once_with("multiply", {"a": 17, "b": 23})
        self.assertEqual(ask.await_count, 1)

    def test_reject_wrong_tool_schema_or_marker(self):
        protocol = ToolProtocol({"tools": [{"type": "function", "function": {
            "name": "multiply", "parameters": {"type": "object", "required": ["a", "b"]}
        }}]})
        for reply in ("DSH_CALL_" + "0"*24 + CALL, protocol.marker + CALL[:-2],
                      protocol.marker + CALL.replace("multiply", "unknown"),
                      protocol.marker + CALL.replace('"b"', '"c"')):
            with self.subTest(reply=reply), self.assertRaises(ValueError):
                protocol.result(reply)

    async def test_verbatim_mode_sends_raw_prompt_without_injection(self):
        seen = []

        async def ask(prompt, marker, url, model, effort, *, pin=None, auto_allow_connector=""):
            seen.append((prompt, marker, url, auto_allow_connector))
            return "raw reply", "https://gemini.google.com/app/test"

        ans = await verbatim_chat("@l list desktop", ask=ask, auto_allow_connector="l")
        self.assertEqual(ans, "raw reply")
        self.assertEqual(seen, [("@l list desktop", "", "", "l")])

    async def test_custom_connector_auto_rollover_and_anti_amnesia_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pin = Pin(root, "work", create=True)
            pin.reserve()
            pin.save("https://gemini.google.com/app/chat1", 2)
            pin.record_turn("@mypc refactor auth module", "Decision: keep JWT stateless and add refresh rotation.")

            calls = []
            seq = 1

            async def ask(prompt, marker, url, model, effort, *, pin=None, auto_allow_connector=""):
                nonlocal seq
                calls.append((prompt, url, auto_allow_connector))
                if url == "https://gemini.google.com/app/chat1":
                    return "当前对话的工具调用次数已达上限（剩余 0 次），无法继续调用工具。", url
                seq += 1
                new_url = f"https://gemini.google.com/app/chat{seq}"
                if pin:
                    pin.reserve()
                    pin.save(new_url, 1)
                return f"Continued cleanly in {new_url}", new_url

            # First rollover triggered automatically by quota exhaustion.
            ans1 = await verbatim_chat(
                "Finish middleware tests",
                ask=ask,
                pin=pin,
                connector="mypc",
                auto_allow_connector="@mypc",
                auto_rollover=True,
            )
            self.assertIn("chat2", ans1)
            self.assertEqual(calls[0][1], "https://gemini.google.com/app/chat1")
            self.assertEqual(calls[0][2], "mypc")
            self.assertEqual(calls[1][1], "")
            self.assertTrue(calls[1][0].startswith("@mypc "))
            self.assertIn("keep JWT stateless", calls[1][0])
            self.assertIn("memory Markdown file", calls[1][0])
            self.assertEqual(pin.rollover_count, 1)
            self.assertTrue(pin.rolling_summary)

            # Second rollover via manual /newchat carries cumulative rolling_summary (anti-amnesia).
            calls.clear()
            ans2 = await verbatim_chat(
                "/newchat Run final verification",
                ask=ask,
                pin=pin,
                connector="@mypc",
                auto_allow_connector="mypc",
                auto_rollover=True,
            )
            self.assertIn("chat3", ans2)
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][1], "")
            self.assertTrue(calls[0][0].startswith("@mypc "))
            self.assertIn("Cumulative Progress", calls[0][0])
            self.assertIn("keep JWT stateless", calls[0][0])
            self.assertEqual(pin.rollover_count, 2)

            # Pre-submit failure during rollover cancels cleanly and keeps the previous pin URL.
            prev_url = pin.url
            pin.prepare_rollover(carried_summary="temp")
            pin.reserve()
            pin.release_unused()
            self.assertEqual(pin.url, prev_url)
            self.assertFalse(pin.pending)
