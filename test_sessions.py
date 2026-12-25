"""Offline named-session tests: no desktop interaction."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import gemini_desktop
from bridge import chat
from sessions import Pin, desktop_lock


class SessionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.calls = []
        self.url = "https://gemini.google.com/app/example"
        self.status = "ok"
        self.enterContext(patch.object(gemini_desktop, "_current", ("", 0)))

        async def worker(req):
            self.calls.append(req)
            if self.status == "away":
                yield dict(type="unavailable", text="thread")
                return
            yield dict(type="submitted")
            if self.status == "lost":
                yield dict(type="error", text="lost-turn")
                return
            yield dict(type="bound", text=self.url, count=req["count"] + 1)
            yield dict(type="progress", text="sent")
            yield dict(type="preview")
            yield dict(type="chunk", text="answer")
            yield dict(type="done", text=self.url, count=req["count"] + 1)
        self.enterContext(patch.object(gemini_desktop, "_worker", worker))

    async def run_chat(self, pin):
        server = AsyncMock()
        tool = SimpleNamespace(name="multiply", description="", inputSchema={"type": "object"})
        server.list_tools.return_value = SimpleNamespace(tools=[tool], nextCursor=None)
        return await chat(server, "same prompt", ["multiply"], pin=pin)

    async def test_resume_after_restart_and_isolate(self):
        await self.run_chat(Pin(self.root, "one", create=True))
        gemini_desktop._current = ("", 0)
        await self.run_chat(Pin(self.root, "one", create=False))
        self.assertEqual(self.calls[-1]["count"], 1)
        self.assertEqual(Pin(self.root, "one", create=False).count, 2)
        self.url = "https://gemini.google.com/app/second"
        await self.run_chat(Pin(self.root, "two", create=True))
        self.assertEqual([c["url"] for c in self.calls], ["", "https://gemini.google.com/app/example", ""])

    async def test_progress_requires_verified_preview(self):
        async def worker(req):
            yield dict(type="submitted")
            yield dict(type="preview")
            yield dict(type="progress", text="sent")
            for _ in range(4):
                yield dict(type="preview")
            yield dict(type="chunk", text="answer")
            yield dict(type="done", text=self.url, count=1)

        with patch.object(gemini_desktop, "_worker", worker), patch.object(
                gemini_desktop, "monotonic", side_effect=[0, 119, 120, 121, 240]):
            events = [e async for e in gemini_desktop.send_chat_stream(
                "test", [], model="", effort=[])]
        notices = [e["text"] for e in events if e["type"] == "progress" and "秒" in e["text"]]
        self.assertEqual(len(notices), 2)
        self.assertIn("120", notices[0])
        self.assertIn("240", notices[1])
        self.assertEqual(events[-1]["type"], "done")

    async def test_unavailable_never_retries(self):
        await self.run_chat(Pin(self.root, "one", create=True))
        self.status = "away"
        with self.assertRaises(RuntimeError):
            await self.run_chat(Pin(self.root, "one", create=False))
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.calls[-1]["url"], self.url)

    async def test_lost_turn_blocks_replay(self):
        self.status = "lost"
        with self.assertRaises(RuntimeError):
            await self.run_chat(Pin(self.root, "one", create=True))
        for create in (True, False):
            with self.assertRaises(ValueError):
                Pin(self.root, "one", create=create)
        self.assertEqual(len(self.calls), 1)

    def test_invalid_missing_corrupt_and_changed(self):
        for name in ("../one", "", "one"):
            with self.assertRaises(ValueError):
                Pin(self.root, name, create=False)
        pin = Pin(self.root, "one", create=True)
        pin.reserve()
        pin.save(self.url, 2)
        with self.assertRaises(ValueError):
            pin.save(self.url + "changed", 3)
        pin.path.write_text("{")
        with self.assertRaises(ValueError):
            Pin(self.root, "one", create=False)

    @unittest.skipUnless(sys.platform == "win32", "Windows file locking")
    def test_lock_released(self):
        with desktop_lock(self.root):
            with self.assertRaises(RuntimeError), desktop_lock(self.root):
                self.fail("second bridge obtained lock")
        with desktop_lock(self.root):
            pass
