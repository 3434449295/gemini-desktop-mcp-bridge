"""Local HTTP long-poll hub bridging the Edge/Chrome MV3 extension to Gemini Web (pure Starlette)."""
from __future__ import annotations

import asyncio
from collections import deque
from contextlib import asynccontextmanager
import hmac
import secrets
import time
import uuid
from pathlib import Path
from typing import Any, Optional

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Route

DEFAULT_EXT_PORT = 18766
EXT_VERSION = "1.2.50"


def ensure_ext_token(base_dir: Path) -> str:
    """Load or create the shared bearer token for local extension requests."""
    base_dir.mkdir(parents=True, exist_ok=True)
    token_file = base_dir / ".ext-token"
    if token_file.exists():
        existing = token_file.read_text(encoding="ascii", errors="ignore").strip()
        if existing:
            return existing
    token = secrets.token_hex(24)
    token_file.write_text(token, encoding="ascii")
    return token


def write_extension_config(ext_dir: Path, token: str, port: int = DEFAULT_EXT_PORT) -> Path:
    """Write local extension/config.js (gitignored) paired with the local bridge token & port."""
    ext_dir.mkdir(parents=True, exist_ok=True)
    cfg = ext_dir / "config.js"
    content = (
        f'const RELAY_BASE = "http://127.0.0.1:{int(port)}";\n'
        f'const EXT_TOKEN = "{token}";\n'
        f'const EXT_VERSION = "{EXT_VERSION}";\n'
        "const RELAY_WINDOW_BOUNDS = {\n"
        "  main: { left: 80, top: 60, width: 1080, height: 820 },\n"
        "  sub: { left: 160, top: 90, width: 1080, height: 820 },\n"
        "};\n"
    )
    cfg.write_text(content, encoding="utf-8")
    return cfg


class ExtHub:
    """In-memory command queue and result router for the browser extension."""

    def __init__(self, token: str, port: int = DEFAULT_EXT_PORT):
        self.token = token
        self.allowed_host = f"127.0.0.1:{int(port)}"
        self.last_seen: float = 0.0
        self.ext_version: str = ""
        self._cmds: deque[dict[str, Any]] = deque()
        self._cond = asyncio.Condition()
        self._connected_event = asyncio.Event()
        self._poll_gen: int = 0
        self._futures: dict[str, asyncio.Future[Any]] = {}
        self._files: dict[str, tuple[Path, str, str, float]] = {}

    def register_file(self, path: Path, filename: str, mime: str, ttl_s: float = 300.0) -> str:
        now = time.monotonic()
        for k in [k for k, v in self._files.items() if v[3] <= now]:
            self._files.pop(k, None)
        file_id = uuid.uuid4().hex
        self._files[file_id] = (path, filename, mime or "application/octet-stream", now + ttl_s)
        return file_id

    def get_file(self, file_id: str) -> Optional[tuple[Path, str, str]]:
        entry = self._files.get(file_id)
        if not entry:
            return None
        path, filename, mime, exp = entry
        if exp <= time.monotonic() or not path.is_file():
            self._files.pop(file_id, None)
            return None
        return path, filename, mime

    def unregister_file(self, file_id: str) -> None:
        self._files.pop(file_id, None)

    def is_connected(self, max_age_s: float = 40.0) -> bool:
        return self.last_seen > 0 and (time.monotonic() - self.last_seen) < max_age_s

    def touch(self, version: str = "") -> None:
        self.last_seen = time.monotonic()
        if version:
            self.ext_version = version
        self._connected_event.set()

    async def wait_connected(self, timeout_s: float = 15.0) -> bool:
        if self.is_connected():
            return True
        try:
            await asyncio.wait_for(self._connected_event.wait(), timeout=timeout_s)
            return self.is_connected()
        except TimeoutError:
            return False

    def authorize(self, request: Request) -> Optional[JSONResponse]:
        client_host = request.client.host if request.client else ""
        host_hdr = (request.headers.get("host") or "").strip()
        if client_host != "127.0.0.1" or host_hdr != self.allowed_host:
            return JSONResponse({"ok": False, "error": "Local extension endpoint only"}, status_code=403)
        auth = request.headers.get("authorization") or ""
        expected = f"Bearer {self.token}"
        if not hmac.compare_digest(auth.encode("utf-8"), expected.encode("ascii")):
            return JSONResponse({"ok": False, "error": "Unauthorized extension token"}, status_code=401)
        return None

    async def poll(self, timeout_s: float = 25.0) -> dict[str, Any]:
        self.touch()
        async with self._cond:
            self._poll_gen += 1
            my_gen = self._poll_gen
            self._cond.notify_all()
            deadline = time.monotonic() + timeout_s
            while not self._cmds and my_gen == self._poll_gen:
                rem = deadline - time.monotonic()
                if rem <= 0:
                    break
                try:
                    await asyncio.wait_for(self._cond.wait(), timeout=rem)
                except TimeoutError:
                    break
            self.touch()
            if my_gen != self._poll_gen:
                return {"ok": True, "cmd": None, "superseded": True}
            if self._cmds:
                return {"ok": True, "cmd": self._cmds.popleft()}
            return {"ok": True, "cmd": None}

    def submit_result(self, cmd_id: str, ok: bool, result: Any = None, error: str = "") -> bool:
        self.touch()
        fut = self._futures.pop(cmd_id, None)
        if fut is None or fut.done():
            return False
        if ok:
            fut.set_result(result)
        else:
            fut.set_exception(RuntimeError(error or "Extension action failed"))
        return True

    async def call(self, op: str, role: str = "main", payload: Optional[dict[str, Any]] = None, timeout: float = 30.0) -> Any:
        if not self.is_connected():
            raise RuntimeError(
                "Browser extension is not connected. Open Edge/Chrome with the 'Gemini Web MCP Bridge' "
                "extension enabled (run `python bridge.py --init-ext` if not configured yet)."
            )
        cmd_id = uuid.uuid4().hex[:16]
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[Any] = loop.create_future()
        self._futures[cmd_id] = fut
        msg: dict[str, Any] = {"id": cmd_id, "op": op, "role": role}
        if payload:
            msg.update(payload)
        async with self._cond:
            self._cmds.append(msg)
            self._cond.notify_all()
        try:
            return await asyncio.wait_for(fut, timeout=timeout)
        finally:
            self._futures.pop(cmd_id, None)


def build_ext_app(hub: ExtHub) -> Starlette:
    """Create a minimal Starlette ASGI app serving /api/ext/* on 127.0.0.1."""

    async def ext_poll(request: Request):
        if denied := hub.authorize(request):
            return denied
        ver = request.headers.get("x-ext-version") or ""
        hub.touch(ver)
        return JSONResponse(await hub.poll(timeout_s=25.0))

    async def ext_result(request: Request):
        if denied := hub.authorize(request):
            return denied
        data = await request.json()
        cmd_id = str(data.get("id") or "")
        ok = bool(data.get("ok", False))
        accepted = hub.submit_result(cmd_id, ok, data.get("result"), str(data.get("error") or ""))
        return JSONResponse({"ok": True, "accepted": accepted})

    async def ext_file(request: Request):
        if denied := hub.authorize(request):
            return denied
        file_id = request.path_params.get("file_id", "")
        info = hub.get_file(file_id)
        if not info:
            return JSONResponse({"ok": False, "error": "File not found or expired"}, status_code=404)
        path, filename, mime = info
        return FileResponse(path, media_type=mime, filename=filename)

    async def ext_ping(request: Request):
        if denied := hub.authorize(request):
            return denied
        ver = ""
        try:
            data = await request.json()
            if isinstance(data, dict):
                ver = str(data.get("version") or "")
        except Exception:
            pass
        hub.touch(ver)
        return JSONResponse({"ok": True})

    return Starlette(
        routes=[
            Route("/api/ext/poll", ext_poll, methods=["GET"]),
            Route("/api/ext/result", ext_result, methods=["POST"]),
            Route("/api/ext/file/{file_id}", ext_file, methods=["GET"]),
            Route("/api/ext/ping", ext_ping, methods=["POST"]),
        ]
    )


@asynccontextmanager
async def serve_ext_hub(hub: ExtHub, port: int = DEFAULT_EXT_PORT):
    """Run an embedded localhost uvicorn server for the browser extension during a CLI run."""
    app = build_ext_app(hub)
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=int(port),
        log_level="warning",
        access_log=False,
        proxy_headers=False,
    )
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None  # type: ignore[assignment]
    task = asyncio.create_task(server.serve())
    try:
        while not server.started:
            if task.done():
                task.result()
            await asyncio.sleep(0.05)
        yield server
    finally:
        server.should_exit = True
        try:
            await asyncio.wait_for(task, timeout=3.0)
        except Exception:
            task.cancel()
