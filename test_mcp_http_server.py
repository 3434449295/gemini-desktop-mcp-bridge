"""Offline tests for standalone Streamable HTTP MCP server & local workspace tools."""
import base64
import hashlib
import json
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest.mock import patch

import mcp_http_server as srv
import mcp_local_tools as tools
import mcp_proxy


async def _call_asgi(app, method, path, *, body=b"", headers=None, host="example.test:8444"):
    hdrs = [(b"host", host.encode("ascii"))]
    for k, v in (headers or {}).items():
        hdrs.append((k.lower().encode("ascii"), v.encode("utf-8")))
    query = b""
    if "?" in path:
        path, qs = path.split("?", 1)
        query = qs.encode("ascii")
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": method, "scheme": "http", "path": path, "raw_path": path.encode("ascii"),
        "query_string": query, "headers": hdrs, "client": ("127.0.0.1", 50000), "server": ("127.0.0.1", 18089),
    }
    sent = False

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    status = 0
    resp_headers = {}
    chunks = []

    async def send(msg):
        nonlocal status
        if msg["type"] == "http.response.start":
            status = msg["status"]
            for k, v in msg.get("headers", []):
                resp_headers[k.decode("latin1").lower()] = v.decode("latin1")
        elif msg["type"] == "http.response.body":
            chunks.append(msg.get("body", b""))

    await app(scope, receive, send)
    return status, resp_headers, b"".join(chunks)


def _pkce(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")


class McpHttpServerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.work = self.tmp / "work"
        self.work.mkdir()
        (self.work / "sample.py").write_text("x = 1\nneedle = 99\n", encoding="utf-8")
        (self.work / ".env").write_text("TOKEN=secret\n", encoding="utf-8")
        self.outside = self.tmp / "outside.txt"
        self.outside.write_text("nope\n", encoding="utf-8")
        self.store = srv.AuthStore(self.tmp / "mcp-oauth.json")

    async def test_secret_path_readonly_defaults(self):
        policy = tools.ToolPolicy(roots=(self.work,), enable_write=False, enable_pwsh=False)
        app = srv.create_app(policy=policy, store=self.store, oauth_advertise=False)

        # Well-known OAuth endpoints return clean 404 when oauth_advertise=False.
        for p in ("/.well-known/oauth-protected-resource", "/.well-known/oauth-authorization-server", f"/.well-known/oauth-protected-resource/mcp-s/{self.store.path_secret}"):
            st, _, _ = await _call_asgi(app, "GET", p)
            self.assertEqual(st, 404)

        sp = f"/mcp-s/{self.store.path_secret}"
        st, hdrs, _ = await _call_asgi(app, "HEAD", sp)
        self.assertEqual(st, 200)
        self.assertEqual(hdrs.get("mcp-protocol-version"), "2025-11-25")

        st, _, body = await _call_asgi(
            app, "POST", sp,
            body=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}}).encode(),
            headers={"content-type": "application/json", "accept": "application/json, text/event-stream"},
        )
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(body)["result"]["protocolVersion"], "2025-11-25")

        st, _, body = await _call_asgi(
            app, "POST", sp,
            body=json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}).encode(),
        )
        names = [t["name"] for t in json.loads(body)["result"]["tools"]]
        self.assertEqual(names, ["batch_calls", "list_dir", "glob_files", "grep_text", "read_file"])

        # Calling disabled write_file is denied.
        st, _, body = await _call_asgi(
            app, "POST", sp,
            body=json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "write_file", "arguments": {"path": str(self.work / "a.txt"), "content": "hi"}}}).encode(),
        )
        self.assertTrue(json.loads(body)["result"]["isError"])

        # Sensitive file and outside path denied.
        for bad in (self.work / ".env", self.outside):
            st, _, body = await _call_asgi(
                app, "POST", sp,
                body=json.dumps({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "read_file", "arguments": {"path": str(bad)}}}).encode(),
            )
            self.assertTrue(json.loads(body)["result"]["isError"])

    async def test_opt_in_write_edit_pwsh_and_oauth(self):
        policy = tools.ToolPolicy(roots=(self.work,), enable_write=True, enable_pwsh=True)
        app = srv.create_app(policy=policy, store=self.store, oauth_advertise=True)

        st, hdrs, _ = await _call_asgi(app, "POST", "/mcp", body=b"{}")
        self.assertEqual(st, 401)
        self.assertIn("resource_metadata=", hdrs.get("www-authenticate", ""))

        # DCR + PKCE flow.
        redir = "https://oauth-redirect.googleusercontent.com/r/test"
        st, _, body = await _call_asgi(
            app, "POST", "/mcp-oauth/register",
            body=json.dumps({"client_name": "Google", "redirect_uris": [redir], "token_endpoint_auth_method": "none"}).encode(),
        )
        self.assertEqual(st, 201)
        cid = json.loads(body)["client_id"]
        verifier = "pkce-verifier-0123456789abcdefghijklmnopqrstuvwxyz"
        challenge = _pkce(verifier)
        st, hdrs, _ = await _call_asgi(
            app, "POST", "/mcp-oauth/authorize",
            body=urllib.parse.urlencode({
                "response_type": "code", "client_id": cid, "redirect_uri": redir, "state": "s1",
                "scope": "mcp:read", "code_challenge": challenge, "code_challenge_method": "S256",
                "passcode": self.store.approval_code,
            }).encode(),
            headers={"content-type": "application/x-www-form-urlencoded"},
        )
        self.assertEqual(st, 302)
        code = urllib.parse.parse_qs(urllib.parse.urlparse(hdrs["location"]).query)["code"][0]
        st, _, body = await _call_asgi(
            app, "POST", "/mcp-oauth/token",
            body=urllib.parse.urlencode({
                "grant_type": "authorization_code", "code": code, "client_id": cid,
                "redirect_uri": redir, "code_verifier": verifier,
            }).encode(),
            headers={"content-type": "application/x-www-form-urlencoded"},
        )
        self.assertEqual(st, 200)
        tok = json.loads(body)["access_token"]
        auth = {"authorization": f"Bearer {tok}", "content-type": "application/json"}

        # Write + edit + pwsh.
        f = self.work / "test.ps1"
        st, _, body = await _call_asgi(
            app, "POST", "/mcp",
            body=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "write_file", "arguments": {"path": str(f), "content": "# 中文\nWrite-Output 'hi'\n"}}}).encode(),
            headers=auth,
        )
        self.assertFalse(json.loads(body)["result"]["isError"])
        self.assertEqual(f.read_bytes()[:3], b"\xef\xbb\xbf")

        st, _, body = await _call_asgi(
            app, "POST", "/mcp",
            body=json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "edit_file", "arguments": {"path": str(f), "target": "'hi'", "replacement": "'ok'"}}}).encode(),
            headers=auth,
        )
        self.assertFalse(json.loads(body)["result"]["isError"])
        self.assertEqual(f.read_bytes()[:3], b"\xef\xbb\xbf")

        st, _, body = await _call_asgi(
            app, "POST", "/mcp",
            body=json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "run_pwsh", "arguments": {"command": "Write-Output 'PWSH_OK'", "cwd": str(self.work)}}}).encode(),
            headers=auth,
        )
        res = json.loads(body)["result"]
        self.assertFalse(res["isError"])
        self.assertIn("PWSH_OK", res["content"][0]["text"])

    async def test_batch_calls_stdio_proxy_memory_instructions_and_healthz(self):
        policy = tools.ToolPolicy(roots=(self.work,), enable_write=True, enable_pwsh=False)
        demo_script = str(Path(__file__).with_name("demo_server.py"))
        pool = mcp_proxy.McpProxyPool(upstreams_dict={
            "demo": {"prefix": "demo", "command": sys.executable, "args": [demo_script], "call_timeout": 30},
        })
        mem_rules = str(self.work / "AGENTS.md")
        mem_file = str(self.work / "memories.md")
        app = srv.create_app(
            policy=policy,
            store=self.store,
            oauth_advertise=False,
            proxy_pool=pool,
            memory_files=[mem_rules, mem_file],
            memory_write_file=mem_file,
        )
        try:
            st, _, body = await _call_asgi(app, "GET", "/healthz")
            self.assertEqual(st, 200)
            hz = json.loads(body)
            self.assertTrue(hz["ok"])
            self.assertEqual(hz["upstreams"], ["demo"])
            self.assertEqual(hz["memory_files_configured"], 2)
            self.assertTrue(hz["memory_write_configured"])

            sp = f"/mcp-s/{self.store.path_secret}"
            st, _, body = await _call_asgi(
                app, "POST", sp,
                body=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}}).encode(),
            )
            instr = json.loads(body)["result"]["instructions"]
            self.assertIn("AGENTS.md", instr)
            self.assertIn("MEMORY WRITE-BACK", instr)
            self.assertIn("batch_calls", instr)

            st, _, body = await _call_asgi(
                app, "POST", sp,
                body=json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}).encode(),
            )
            names = [t["name"] for t in json.loads(body)["result"]["tools"]]
            self.assertEqual(names[0], "batch_calls")
            self.assertIn("demo__multiply", names)

            st, _, body = await _call_asgi(
                app, "POST", sp,
                body=json.dumps({
                    "jsonrpc": "2.0", "id": 3, "method": "tools/call",
                    "params": {
                        "name": "batch_calls",
                        "arguments": {
                            "calls": [
                                {"name": "read_file", "arguments": {"path": str(self.work / "sample.py")}},
                                {"name": "demo__multiply", "arguments": {"a": 6, "b": 7}},
                            ]
                        },
                    },
                }).encode(),
            )
            res = json.loads(body)["result"]
            self.assertFalse(res["isError"])
            combined = "\n".join(c["text"] for c in res["content"] if c["type"] == "text")
            self.assertIn("needle = 99", combined)
            self.assertIn("42", combined)

            st, _, body = await _call_asgi(
                app, "POST", sp,
                body=json.dumps({
                    "jsonrpc": "2.0", "id": 4, "method": "tools/call",
                    "params": {"name": "batch_calls", "arguments": {"calls": [{"name": "batch_calls", "arguments": {}}]}},
                }).encode(),
            )
            self.assertTrue(json.loads(body)["result"]["isError"])
        finally:
            await pool.close_all()


if __name__ == "__main__":
    unittest.main()
