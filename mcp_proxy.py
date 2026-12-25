"""Async stdio MCP aggregator proxy for mounting multiple local stdio MCP servers."""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
from pathlib import Path
from typing import Any

_DEFAULT_READONLY_TOOLS = frozenset({
    "Snapshot", "Screenshot", "DisplayInventory", "Wait", "WaitFor",
    "browser_snapshot", "browser_take_screenshot",
    "browser_console_messages", "browser_network_requests", "browser_tabs",
})


def _sanitize_schema(schema: Any) -> dict[str, Any]:
    if not isinstance(schema, dict):
        return {"type": "object", "properties": {}}
    out = {k: v for k, v in schema.items() if k != "$schema"}
    out.setdefault("type", "object")
    if out.get("type") == "object" and "properties" not in out:
        out["properties"] = {}
    return out


class StdioUpstream:
    """Manages one persistent stdio MCP server child process."""

    def __init__(
        self,
        name: str,
        prefix: str,
        command: str,
        args: list[str],
        *,
        env: dict[str, str] | None = None,
        call_timeout: float = 90.0,
        init_timeout: float = 25.0,
    ):
        self.name = name
        self.prefix = prefix
        self.command = command
        self.args = list(args)
        self.env = dict(env or {})
        self.call_timeout = call_timeout
        self.init_timeout = init_timeout
        self._proc: asyncio.subprocess.Process | None = None
        self._lock = asyncio.Lock()
        self._next_id = 1
        self._cached_tools: list[dict[str, Any]] | None = None
        self._stderr_task: asyncio.Task[None] | None = None

    async def _drain_stderr(self, proc: asyncio.subprocess.Process) -> None:
        if not proc.stderr:
            return
        try:
            while await proc.stderr.readline():
                pass
        except Exception:
            pass

    async def _close_proc(self) -> None:
        proc, self._proc = self._proc, None
        if self._stderr_task:
            self._stderr_task.cancel()
            self._stderr_task = None
        if proc is None:
            return
        if proc.returncode is None:
            try:
                proc.terminate()
                await asyncio.wait_for(proc.wait(), timeout=2.0)
            except Exception:
                try:
                    proc.kill()
                    await proc.wait()
                except Exception:
                    pass

    async def _write_msg(self, proc: asyncio.subprocess.Process, msg: dict[str, Any]) -> None:
        assert proc.stdin is not None
        raw = (json.dumps(msg, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        proc.stdin.write(raw)
        await proc.stdin.drain()

    async def _read_response(self, proc: asyncio.subprocess.Process, expected_id: int) -> dict[str, Any]:
        assert proc.stdout is not None
        while True:
            line = await proc.stdout.readline()
            if not line:
                raise EOFError(f"Upstream MCP '{self.name}' closed stdout (rc={proc.returncode})")
            text = line.decode("utf-8", errors="replace").strip()
            if not text:
                continue
            if text.lower().startswith("content-length:"):
                length = int(text.split(":", 1)[1].strip())
                while True:
                    hdr = await proc.stdout.readline()
                    if not hdr or hdr in (b"\r\n", b"\n"):
                        break
                body = await proc.stdout.readexactly(length)
                text = body.decode("utf-8", errors="replace").strip()
            if not text.startswith("{"):
                continue
            try:
                obj = json.loads(text)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict) and obj.get("id") == expected_id:
                return obj

    async def _ensure_started_locked(self) -> asyncio.subprocess.Process:
        if self._proc is not None and self._proc.returncode is None:
            return self._proc
        await self._close_proc()
        child_env = os.environ.copy()
        child_env.update(self.env)
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = await asyncio.create_subprocess_exec(
            self.command,
            *self.args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=child_env,
            limit=16 * 1024 * 1024,
            creationflags=flags,
        )
        self._proc = proc
        self._stderr_task = asyncio.create_task(self._drain_stderr(proc))
        try:
            req_id = self._next_id
            self._next_id += 1
            await self._write_msg(proc, {
                "jsonrpc": "2.0",
                "id": req_id,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "gemini-mcp-gateway", "version": "1.0.0"},
                },
            })
            resp = await asyncio.wait_for(self._read_response(proc, req_id), timeout=self.init_timeout)
            if "error" in resp:
                raise RuntimeError(f"Initialize error: {resp['error']}")
            await self._write_msg(proc, {"jsonrpc": "2.0", "method": "notifications/initialized"})
            return proc
        except Exception:
            await self._close_proc()
            raise

    async def _rpc_locked(self, method: str, params: dict[str, Any] | None, timeout: float) -> dict[str, Any]:
        last_exc: Exception | None = None
        for attempt in range(2):
            try:
                proc = await self._ensure_started_locked()
                req_id = self._next_id
                self._next_id += 1
                msg: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
                if params is not None:
                    msg["params"] = params
                await self._write_msg(proc, msg)
                return await asyncio.wait_for(self._read_response(proc, req_id), timeout=timeout)
            except Exception as exc:
                last_exc = exc
                await self._close_proc()
                if attempt == 1:
                    raise
        raise last_exc or RuntimeError("Upstream RPC failed")

    async def list_tools(self, *, refresh: bool = False) -> list[dict[str, Any]]:
        if self._cached_tools is not None and not refresh:
            return list(self._cached_tools)
        async with self._lock:
            if self._cached_tools is not None and not refresh:
                return list(self._cached_tools)
            all_tools: list[dict[str, Any]] = []
            cursor: str | None = None
            seen_cursors: set[str] = set()
            while True:
                params = {"cursor": cursor} if cursor else {}
                resp = await self._rpc_locked("tools/list", params, timeout=self.init_timeout)
                if "error" in resp:
                    raise RuntimeError(f"tools/list error: {resp['error']}")
                res = resp.get("result") or {}
                for raw in res.get("tools") or []:
                    orig_name = str(raw.get("name") or "").strip()
                    if not orig_name:
                        continue
                    ann = raw.get("annotations")
                    if not isinstance(ann, dict):
                        ro = orig_name in _DEFAULT_READONLY_TOOLS
                        ann = {"readOnlyHint": ro, "destructiveHint": not ro, "idempotentHint": ro, "openWorldHint": True}
                    desc = str(raw.get("description") or "").strip()
                    tagged_desc = f"[{self.name}] {desc}" if desc else f"[{self.name}] {orig_name}"
                    all_tools.append({
                        "name": f"{self.prefix}__{orig_name}",
                        "description": tagged_desc[:1000],
                        "inputSchema": _sanitize_schema(raw.get("inputSchema")),
                        "annotations": ann,
                    })
                cursor = res.get("nextCursor")
                if not cursor or cursor in seen_cursors:
                    break
                seen_cursors.add(cursor)
            self._cached_tools = all_tools
            return list(all_tools)

    async def call_tool(self, orig_name: str, arguments: dict[str, Any]) -> tuple[list[dict[str, Any]], bool]:
        async with self._lock:
            resp = await self._rpc_locked(
                "tools/call",
                {"name": orig_name, "arguments": arguments},
                timeout=self.call_timeout,
            )
            if "error" in resp:
                err = resp["error"]
                msg = err.get("message") if isinstance(err, dict) else str(err)
                return [{"type": "text", "text": f"Upstream {self.name} error: {msg}"}], True
            res = resp.get("result") or {}
            content = res.get("content")
            if not isinstance(content, list) or not content:
                content = [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}]
            return content, bool(res.get("isError", False))

    async def close(self) -> None:
        async with self._lock:
            await self._close_proc()


class McpProxyPool:
    """Aggregates multiple stdio MCP servers behind a single namespaced interface."""

    def __init__(self, config_path: Path | None = None, *, upstreams_dict: dict[str, Any] | None = None):
        self.config_path = config_path
        self.upstreams: dict[str, StdioUpstream] = {}
        if upstreams_dict is not None:
            self._load_dict(upstreams_dict)
        elif config_path is not None:
            self._load_config()

    def _load_dict(self, servers: dict[str, Any]) -> None:
        for name, cfg in servers.items():
            if not isinstance(cfg, dict) or cfg.get("disabled"):
                continue
            cmd = str(cfg.get("command") or "").strip()
            args = [str(a) for a in (cfg.get("args") or [])]
            prefix = str(cfg.get("prefix") or name).strip()
            if not cmd or not prefix:
                continue
            env = {str(k): str(v) for k, v in (cfg.get("env") or {}).items()}
            self.upstreams[prefix] = StdioUpstream(
                name=name,
                prefix=prefix,
                command=cmd,
                args=args,
                env=env,
                call_timeout=float(cfg.get("call_timeout", 90.0)),
                init_timeout=float(cfg.get("init_timeout", 25.0)),
            )

    def _load_config(self) -> None:
        if not self.config_path or not self.config_path.exists():
            return
        try:
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
        except Exception as exc:
            print(f"[MCP-PROXY] failed to read {self.config_path.name}: {exc}", flush=True)
            return
        servers = raw.get("upstreams") if isinstance(raw, dict) else None
        if isinstance(servers, dict):
            self._load_dict(servers)

    def owns_tool(self, tool_name: str) -> bool:
        if "__" not in tool_name:
            return False
        prefix = tool_name.split("__", 1)[0]
        return prefix in self.upstreams

    async def list_tools(self) -> list[dict[str, Any]]:
        if not self.upstreams:
            return []

        async def _safe_list(up: StdioUpstream) -> list[dict[str, Any]]:
            try:
                return await up.list_tools()
            except Exception as exc:
                print(f"[MCP-PROXY] upstream={up.name} list_tools failed: {type(exc).__name__}: {exc}", flush=True)
                return []

        groups = await asyncio.gather(*(_safe_list(u) for u in self.upstreams.values()))
        merged: list[dict[str, Any]] = []
        for g in groups:
            merged.extend(g)
        return merged

    async def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> tuple[list[dict[str, Any]], bool]:
        if "__" not in tool_name:
            return [{"type": "text", "text": f"Unknown proxied tool: {tool_name}"}], True
        prefix, orig_name = tool_name.split("__", 1)
        up = self.upstreams.get(prefix)
        if up is None:
            return [{"type": "text", "text": f"Unknown upstream prefix: {prefix}"}], True
        try:
            return await up.call_tool(orig_name, arguments)
        except Exception as exc:
            return [{"type": "text", "text": f"Upstream {up.name} call failed ({type(exc).__name__}): {exc}"}], True

    async def close_all(self) -> None:
        await asyncio.gather(*(u.close() for u in self.upstreams.values()), return_exceptions=True)
