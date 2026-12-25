"""Standalone Streamable HTTP MCP server for Gemini's native Custom Apps connector.

Supports:
- MCP Streamable HTTP (2025-11-25, 2025-06-18, 2025-03-26, 2024-11-05)
- Secret-path mode (/mcp-s/<256-bit-token>) with clean 404 on /.well-known/oauth-*
  (works cleanly behind HTTPS reverse proxies / Let's Encrypt IP or domain TLS)
- Optional OAuth 2.1 mode (--oauth) with RFC 9728, RFC 8414, RFC 7591 DCR & PKCE S256
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import hmac
import html
import json
import os
import secrets
import time
import urllib.parse
import uuid
from pathlib import Path
from typing import Any

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Route

import mcp_local_tools as mcp_tools

SUPPORTED_PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
ACCESS_TOKEN_TTL = 24 * 3600
REFRESH_TOKEN_TTL = 90 * 24 * 3600
AUTH_CODE_TTL = 180
MAX_DYNAMIC_CLIENTS = 20


def default_state_file() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "GeminiDesktopMcpBridge"
    return base / "mcp-oauth.json"


def _sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _pkce_s256(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _allowed_redirect_uri(uri: str) -> bool:
    try:
        parsed = urllib.parse.urlparse(uri)
    except Exception:
        return False
    if parsed.fragment or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    if parsed.scheme == "http" and host in ("127.0.0.1", "localhost"):
        return True
    if parsed.scheme != "https":
        return False
    return (
        host == "google.com"
        or host.endswith(".google.com")
        or host.endswith(".googleusercontent.com")
        or host.endswith(".gstatic.com")
    )


def _public_origin(request: Request) -> str:
    host = (request.headers.get("host") or "127.0.0.1:18089").strip()
    xfp = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if xfp in ("http", "https"):
        scheme = xfp
    elif host.startswith(("127.0.0.1", "localhost")):
        scheme = "http"
    else:
        scheme = "https"
    return f"{scheme}://{host}"


def _cors_headers(request: Request) -> dict[str, str]:
    origin = request.headers.get("origin") or "*"
    return {
        "Access-Control-Allow-Origin": origin,
        "Access-Control-Allow-Methods": "GET, POST, HEAD, DELETE, OPTIONS",
        "Access-Control-Allow-Headers": "Authorization, Content-Type, Accept, Mcp-Session-Id, MCP-Protocol-Version",
        "Access-Control-Expose-Headers": "Mcp-Session-Id, WWW-Authenticate, MCP-Protocol-Version",
        "Vary": "Origin",
    }


class AuthStore:
    def __init__(self, path: Path):
        self.path = path
        self.auth_codes: dict[str, dict[str, Any]] = {}
        self.sessions: dict[str, float] = {}
        self._data: dict[str, Any] = {}
        self._load_or_init()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix("." + uuid.uuid4().hex + ".tmp")
        tmp.write_text(json.dumps(self._data, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(tmp, self.path)

    def _load_or_init(self) -> None:
        if self.path.exists():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict) and loaded.get("static_client_id"):
                    self._data = loaded
                    self._data.setdefault("dynamic_clients", {})
                    self._data.setdefault("access_tokens", {})
                    self._data.setdefault("refresh_tokens", {})
                    if not self._data.get("path_secret"):
                        self._data["path_secret"] = secrets.token_urlsafe(32)
                        self._save()
                    self._prune()
                    return
            except Exception:
                pass
        self._data = {
            "static_client_id": "gemini-mcp-" + secrets.token_hex(6),
            "static_client_secret": secrets.token_urlsafe(32),
            "approval_code": secrets.token_hex(4).upper(),
            "path_secret": secrets.token_urlsafe(32),
            "dynamic_clients": {},
            "access_tokens": {},
            "refresh_tokens": {},
        }
        self._save()

    @property
    def static_client_id(self) -> str:
        return self._data["static_client_id"]

    @property
    def static_client_secret(self) -> str:
        return self._data["static_client_secret"]

    @property
    def approval_code(self) -> str:
        return self._data["approval_code"]

    @property
    def path_secret(self) -> str:
        return self._data["path_secret"]

    def _prune(self) -> None:
        now = time.time()
        changed = False
        for bucket in ("access_tokens", "refresh_tokens"):
            stale = [k for k, v in self._data[bucket].items() if float(v.get("exp", 0)) <= now]
            for k in stale:
                self._data[bucket].pop(k, None)
                changed = True
        for k in [k for k, v in self.auth_codes.items() if float(v.get("exp", 0)) <= now]:
            self.auth_codes.pop(k, None)
        if changed:
            self._save()

    def register_client(self, body: dict[str, Any]) -> dict[str, Any]:
        redirects = body.get("redirect_uris")
        if not isinstance(redirects, list) or not redirects or not all(isinstance(u, str) and _allowed_redirect_uri(u) for u in redirects):
            raise ValueError("Invalid or disallowed redirect_uris")
        auth_method = str(body.get("token_endpoint_auth_method") or "none")
        if auth_method not in ("none", "client_secret_post", "client_secret_basic"):
            auth_method = "client_secret_post"
        cid = "dcr-" + secrets.token_hex(12)
        csecret = secrets.token_urlsafe(32) if auth_method != "none" else ""
        clients = self._data["dynamic_clients"]
        if len(clients) >= MAX_DYNAMIC_CLIENTS:
            oldest = min(clients.items(), key=lambda kv: float(kv[1].get("created_at", 0)))[0]
            clients.pop(oldest, None)
        clients[cid] = {
            "client_name": str(body.get("client_name") or "MCP Client")[:80],
            "redirect_uris": redirects,
            "token_endpoint_auth_method": auth_method,
            "client_secret_hash": _sha256_hex(csecret) if csecret else "",
            "created_at": int(time.time()),
        }
        self._save()
        resp: dict[str, Any] = {
            "client_id": cid,
            "client_id_issued_at": clients[cid]["created_at"],
            "client_name": clients[cid]["client_name"],
            "redirect_uris": redirects,
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": auth_method,
        }
        if csecret:
            resp["client_secret"] = csecret
            resp["client_secret_expires_at"] = 0
        return resp

    def get_client(self, client_id: str) -> dict[str, Any] | None:
        if hmac.compare_digest(client_id, self.static_client_id):
            return {
                "static": True,
                "client_id": self.static_client_id,
                "client_name": "Gemini Custom Connector",
                "redirect_uris": None,
                "token_endpoint_auth_method": "client_secret_post",
            }
        rec = self._data["dynamic_clients"].get(client_id)
        return {"static": False, "client_id": client_id, **rec} if rec else None

    def verify_client_secret(self, client: dict[str, Any], provided_secret: str) -> bool:
        if client.get("static"):
            return bool(provided_secret) and hmac.compare_digest(provided_secret, self.static_client_secret)
        if client.get("token_endpoint_auth_method") == "none":
            return True
        expected = client.get("client_secret_hash") or ""
        return bool(expected and provided_secret) and hmac.compare_digest(_sha256_hex(provided_secret), expected)

    def create_auth_code(self, client_id: str, redirect_uri: str, code_challenge: str, challenge_method: str, scope: str) -> str:
        self._prune()
        code = secrets.token_urlsafe(32)
        self.auth_codes[code] = {
            "client_id": client_id, "redirect_uri": redirect_uri,
            "code_challenge": code_challenge, "challenge_method": challenge_method,
            "scope": scope or "mcp:read", "exp": time.time() + AUTH_CODE_TTL,
        }
        return code

    def consume_auth_code(self, code: str) -> dict[str, Any] | None:
        self._prune()
        rec = self.auth_codes.pop(code, None)
        return rec if rec and float(rec.get("exp", 0)) > time.time() else None

    def issue_tokens(self, client_id: str, scope: str, *, include_refresh: bool = True) -> dict[str, Any]:
        self._prune()
        access = "gmcp_" + secrets.token_urlsafe(36)
        now = time.time()
        self._data["access_tokens"][_sha256_hex(access)] = {
            "client_id": client_id, "scope": scope or "mcp:read", "exp": now + ACCESS_TOKEN_TTL,
        }
        out: dict[str, Any] = {"access_token": access, "token_type": "Bearer", "expires_in": ACCESS_TOKEN_TTL, "scope": scope or "mcp:read"}
        if include_refresh:
            refresh = "gmcpr_" + secrets.token_urlsafe(40)
            self._data["refresh_tokens"][_sha256_hex(refresh)] = {
                "client_id": client_id, "scope": scope or "mcp:read", "exp": now + REFRESH_TOKEN_TTL,
            }
            out["refresh_token"] = refresh
        self._save()
        return out

    def rotate_refresh(self, refresh_token: str, client_id: str) -> dict[str, Any] | None:
        self._prune()
        h = _sha256_hex(refresh_token)
        rec = self._data["refresh_tokens"].get(h)
        if not rec or rec.get("client_id") != client_id or float(rec.get("exp", 0)) <= time.time():
            return None
        self._data["refresh_tokens"].pop(h, None)
        return self.issue_tokens(client_id, rec.get("scope") or "mcp:read", include_refresh=True)

    def verify_bearer(self, auth_header: str) -> dict[str, Any] | None:
        if not auth_header or not auth_header.startswith("Bearer "):
            return None
        token = auth_header[7:].strip()
        if not token:
            return None
        rec = self._data["access_tokens"].get(_sha256_hex(token))
        if not rec or float(rec.get("exp", 0)) <= time.time():
            return None
        return rec


def _rpc_error(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def create_app(*, policy: mcp_tools.ToolPolicy, store: AuthStore, oauth_advertise: bool = False) -> Starlette:
    specs = mcp_tools.tool_specs(policy)
    tool_names = ", ".join(t["name"] for t in specs)

    def _extract_client_auth(request: Request, form_data: dict[str, str]) -> tuple[str, str]:
        auth = request.headers.get("authorization") or ""
        if auth.startswith("Basic "):
            try:
                raw = base64.b64decode(auth[6:].strip()).decode("utf-8")
                cid, csec = raw.split(":", 1)
                return urllib.parse.unquote_plus(cid), urllib.parse.unquote_plus(csec)
            except Exception:
                pass
        return (form_data.get("client_id") or "").strip(), (form_data.get("client_secret") or "").strip()

    def _unauthorized(request: Request) -> JSONResponse:
        origin = _public_origin(request)
        headers = {
            **_cors_headers(request),
            "WWW-Authenticate": f'Bearer realm="local-mcp", resource_metadata="{origin}/.well-known/oauth-protected-resource/mcp"',
        }
        return JSONResponse({"error": "unauthorized"}, status_code=401, headers=headers)

    def _handle_rpc(msg: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
            return _rpc_error(msg.get("id") if isinstance(msg, dict) else None, -32600, "Invalid Request"), None
        method = msg["method"]
        req_id = msg.get("id")
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
        if "id" not in msg:
            return None, None
        if method == "initialize":
            req_ver = str(params.get("protocolVersion") or "")
            version = req_ver if req_ver in SUPPORTED_PROTOCOLS else SUPPORTED_PROTOCOLS[0]
            sid = uuid.uuid4().hex
            store.sessions[sid] = time.time()
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": version,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "local-workspace-mcp", "version": "1.0.0"},
                    "instructions": f"Local workspace MCP tools available: {tool_names}.",
                },
            }, sid
        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}, None
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": specs}}, None
        if method == "tools/call":
            name = str(params.get("name") or "")
            arguments = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
            text, is_error = mcp_tools.call_tool(name, arguments, policy)
            return {"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": text}], "isError": is_error}}, None
        if method == "resources/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"resources": []}}, None
        if method == "prompts/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"prompts": []}}, None
        return _rpc_error(req_id, -32601, f"Method not found: {method}"), None

    async def _handle_mcp_post(request: Request) -> Response:
        try:
            payload = await request.json()
        except Exception:
            return JSONResponse(_rpc_error(None, -32700, "Parse error"), status_code=400, headers=_cors_headers(request))
        headers = _cors_headers(request)
        incoming_sid = request.headers.get("mcp-session-id")
        accept = (request.headers.get("accept") or "").lower()
        want_sse = "text/event-stream" in accept and "application/json" not in accept

        def _encode(data: Any) -> Response:
            if want_sse:
                return Response(content=f"event: message\ndata: {json.dumps(data, ensure_ascii=False)}\n\n",
                                media_type="text/event-stream", headers={**headers, "Cache-Control": "no-cache"})
            return JSONResponse(data, headers=headers)

        if isinstance(payload, list):
            responses, new_sid = [], None
            for item in payload:
                resp, sid = _handle_rpc(item)
                if sid:
                    new_sid = sid
                if resp is not None:
                    responses.append(resp)
            if new_sid or incoming_sid:
                headers["Mcp-Session-Id"] = new_sid or incoming_sid
            return Response(status_code=202, headers=headers) if not responses else _encode(responses)
        resp, new_sid = _handle_rpc(payload)
        if new_sid or incoming_sid:
            headers["Mcp-Session-Id"] = new_sid or incoming_sid
        return Response(status_code=202, headers=headers) if resp is None else _encode(resp)

    async def well_known_prm(request: Request) -> Response:
        subpath = request.path_params.get("subpath", "")
        if not oauth_advertise or subpath.startswith("mcp-s/"):
            return Response(status_code=404, headers=_cors_headers(request))
        origin = _public_origin(request)
        return JSONResponse({
            "resource": f"{origin}/mcp",
            "authorization_servers": [origin],
            "bearer_methods_supported": ["header"],
            "scopes_supported": ["mcp:read"],
        }, headers=_cors_headers(request))

    async def well_known_as(request: Request) -> Response:
        if not oauth_advertise:
            return Response(status_code=404, headers=_cors_headers(request))
        origin = _public_origin(request)
        return JSONResponse({
            "issuer": origin,
            "authorization_endpoint": f"{origin}/mcp-oauth/authorize",
            "token_endpoint": f"{origin}/mcp-oauth/token",
            "registration_endpoint": f"{origin}/mcp-oauth/register",
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code", "refresh_token", "client_credentials"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["client_secret_post", "client_secret_basic", "none"],
            "authorization_response_iss_parameter_supported": True,
            "scopes_supported": ["mcp:read"],
        }, headers=_cors_headers(request))

    async def oauth_register(request: Request) -> Response:
        if request.method == "OPTIONS":
            return Response(status_code=204, headers=_cors_headers(request))
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError("Expected JSON object")
            return JSONResponse(store.register_client(body), status_code=201, headers=_cors_headers(request))
        except Exception as exc:
            return JSONResponse({"error": "invalid_client_metadata", "error_description": str(exc)}, status_code=400, headers=_cors_headers(request))

    def _validate_authz(params: dict[str, str]) -> tuple[dict[str, Any], str | None]:
        if params.get("response_type") != "code":
            return {}, "Unsupported response_type"
        client = store.get_client(params.get("client_id", "").strip())
        if not client:
            return {}, "Unknown client_id"
        ruri = params.get("redirect_uri", "").strip()
        if not _allowed_redirect_uri(ruri):
            return {}, "Disallowed redirect_uri"
        reg_uris = client.get("redirect_uris")
        if reg_uris is not None and ruri not in reg_uris:
            return {}, "redirect_uri not registered"
        cc, ccm = params.get("code_challenge", "").strip(), params.get("code_challenge_method", "").strip()
        if cc and ccm != "S256":
            return {}, "Only S256 PKCE is supported"
        if not client.get("static") and client.get("token_endpoint_auth_method") == "none" and not cc:
            return {}, "PKCE S256 required"
        return client, None

    def _consent_html(params: dict[str, str], client_name: str, err: str = "") -> str:
        hidden = "\n".join(f'<input type="hidden" name="{html.escape(k)}" value="{html.escape(v)}">' for k, v in params.items())
        err_p = f'<p style="color:#c62828">{html.escape(err)}</p>' if err else ""
        return (
            "<!doctype html><html><head><meta charset='utf-8'><title>Authorize Local MCP</title></head>"
            f"<body><h2>Authorize {html.escape(client_name)}</h2><p>Tools: {html.escape(tool_names)}</p>{err_p}"
            f"<form method='post' action='/mcp-oauth/authorize'>{hidden}"
            "<label>Approval code: <input name='passcode' type='password' required></label>"
            "<button type='submit'>Approve</button></form></body></html>"
        )

    async def oauth_authorize(request: Request) -> Response:
        keys = ("response_type", "client_id", "redirect_uri", "state", "scope", "code_challenge", "code_challenge_method", "resource")
        if request.method == "GET":
            params = {k: request.query_params.get(k, "") for k in keys}
            client, err = _validate_authz(params)
            if err:
                return JSONResponse({"error": "invalid_request", "error_description": err}, status_code=400)
            return HTMLResponse(_consent_html(params, client.get("client_name") or params["client_id"]))
        raw = (await request.body()).decode("utf-8", errors="replace")
        form = {k: v[0] for k, v in urllib.parse.parse_qs(raw, keep_blank_values=True).items() if v}
        params = {k: form.get(k, "") for k in keys}
        client, err = _validate_authz(params)
        if err:
            return JSONResponse({"error": "invalid_request", "error_description": err}, status_code=400)
        if not hmac.compare_digest((form.get("passcode") or "").strip().upper(), store.approval_code):
            await asyncio.sleep(1.0)
            return HTMLResponse(_consent_html(params, client.get("client_name") or params["client_id"], "Invalid approval code"), status_code=403)
        code = store.create_auth_code(params["client_id"], params["redirect_uri"], params["code_challenge"], params["code_challenge_method"], params["scope"] or "mcp:read")
        ruri = params["redirect_uri"]
        sep = "&" if "?" in ruri else "?"
        qs = urllib.parse.urlencode({k: v for k, v in (("code", code), ("state", params["state"]), ("iss", _public_origin(request))) if v})
        return RedirectResponse(f"{ruri}{sep}{qs}", status_code=302)

    async def oauth_token(request: Request) -> Response:
        if request.method == "OPTIONS":
            return Response(status_code=204, headers=_cors_headers(request))
        ctype = (request.headers.get("content-type") or "").lower()
        raw = (await request.body()).decode("utf-8", errors="replace")
        if "application/json" in ctype:
            obj = json.loads(raw)
            form = {str(k): str(v) for k, v in obj.items() if v is not None} if isinstance(obj, dict) else {}
        else:
            form = {k: v[0] for k, v in urllib.parse.parse_qs(raw, keep_blank_values=True).items() if v}
        grant = form.get("grant_type", "").strip()
        cid, csec = _extract_client_auth(request, form)
        headers = {**_cors_headers(request), "Cache-Control": "no-store", "Pragma": "no-cache"}
        if grant == "authorization_code":
            rec = store.consume_auth_code(form.get("code", "").strip())
            if not rec or (cid and cid != rec["client_id"]):
                return JSONResponse({"error": "invalid_grant"}, status_code=400, headers=headers)
            cid = rec["client_id"]
            client = store.get_client(cid)
            if not client or not store.verify_client_secret(client, csec):
                return JSONResponse({"error": "invalid_client"}, status_code=401, headers=headers)
            ruri = form.get("redirect_uri", "").strip()
            if ruri and ruri != rec["redirect_uri"]:
                return JSONResponse({"error": "invalid_grant"}, status_code=400, headers=headers)
            if rec.get("code_challenge"):
                verifier = form.get("code_verifier", "").strip()
                if not verifier or not hmac.compare_digest(_pkce_s256(verifier), rec["code_challenge"]):
                    return JSONResponse({"error": "invalid_grant"}, status_code=400, headers=headers)
            return JSONResponse(store.issue_tokens(cid, rec.get("scope") or "mcp:read"), headers=headers)
        if grant == "refresh_token":
            client = store.get_client(cid)
            if not client or not store.verify_client_secret(client, csec):
                return JSONResponse({"error": "invalid_client"}, status_code=401, headers=headers)
            tokens = store.rotate_refresh(form.get("refresh_token", "").strip(), cid)
            return JSONResponse(tokens, headers=headers) if tokens else JSONResponse({"error": "invalid_grant"}, status_code=400, headers=headers)
        if grant == "client_credentials":
            client = store.get_client(cid)
            if not client or not client.get("static") or not store.verify_client_secret(client, csec):
                return JSONResponse({"error": "invalid_client"}, status_code=401, headers=headers)
            return JSONResponse(store.issue_tokens(cid, form.get("scope") or "mcp:read", include_refresh=False), headers=headers)
        return JSONResponse({"error": "unsupported_grant_type"}, status_code=400, headers=headers)

    async def mcp_bearer_endpoint(request: Request) -> Response:
        if request.method == "OPTIONS":
            return Response(status_code=204, headers=_cors_headers(request))
        if not store.verify_bearer(request.headers.get("authorization") or ""):
            return _unauthorized(request)
        if request.method == "HEAD":
            return Response(status_code=200, headers={**_cors_headers(request), "MCP-Protocol-Version": SUPPORTED_PROTOCOLS[0]})
        if request.method == "GET":
            return Response(status_code=405, headers={**_cors_headers(request), "Allow": "POST, HEAD, DELETE, OPTIONS"})
        if request.method == "DELETE":
            sid = request.headers.get("mcp-session-id")
            if sid:
                store.sessions.pop(sid, None)
            return Response(status_code=204, headers=_cors_headers(request))
        return await _handle_mcp_post(request)

    async def mcp_secret_endpoint(request: Request) -> Response:
        if request.method == "OPTIONS":
            return Response(status_code=204, headers=_cors_headers(request))
        token = request.path_params.get("token", "")
        if not token or not hmac.compare_digest(token, store.path_secret):
            return Response(status_code=404)
        if request.method == "HEAD":
            return Response(status_code=200, headers={**_cors_headers(request), "MCP-Protocol-Version": SUPPORTED_PROTOCOLS[0]})
        if request.method == "GET":
            return Response(status_code=405, headers={**_cors_headers(request), "Allow": "POST, HEAD, DELETE, OPTIONS"})
        if request.method == "DELETE":
            sid = request.headers.get("mcp-session-id")
            if sid:
                store.sessions.pop(sid, None)
            return Response(status_code=204, headers=_cors_headers(request))
        return await _handle_mcp_post(request)

    return Starlette(routes=[
        Route("/.well-known/oauth-protected-resource", well_known_prm, methods=["GET"]),
        Route("/.well-known/oauth-protected-resource/{subpath:path}", well_known_prm, methods=["GET"]),
        Route("/.well-known/oauth-authorization-server", well_known_as, methods=["GET"]),
        Route("/.well-known/openid-configuration", well_known_as, methods=["GET"]),
        Route("/mcp-oauth/register", oauth_register, methods=["POST", "OPTIONS"]),
        Route("/mcp-oauth/authorize", oauth_authorize, methods=["GET", "POST"]),
        Route("/mcp-oauth/token", oauth_token, methods=["POST", "OPTIONS"]),
        Route("/mcp", mcp_bearer_endpoint, methods=["HEAD", "GET", "POST", "DELETE", "OPTIONS"]),
        Route("/mcp-s/{token}", mcp_secret_endpoint, methods=["HEAD", "GET", "POST", "DELETE", "OPTIONS"]),
    ])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18089)
    parser.add_argument("--root", action="append", help="Allowed local directory root (repeatable; default: cwd)")
    parser.add_argument("--enable-write", action="store_true", help="Enable write_file and edit_file inside allowed roots")
    parser.add_argument("--enable-pwsh", action="store_true", help="Enable run_pwsh inside allowed roots")
    parser.add_argument("--oauth", action="store_true", help="Advertise OAuth 2.1 metadata on /.well-known/* (requires trusted HTTPS domain)")
    parser.add_argument("--state-file", default=str(default_state_file()), help="Path to OAuth/secret state JSON")
    args = parser.parse_args()

    roots = mcp_tools.normalize_roots([Path(r) for r in args.root] if args.root else [Path.cwd()])
    policy = mcp_tools.ToolPolicy(roots=roots, enable_write=args.enable_write, enable_pwsh=args.enable_pwsh)
    store = AuthStore(Path(args.state_file))
    app = create_app(policy=policy, store=store, oauth_advertise=args.oauth)

    print(f"Allowed roots: {', '.join(str(r) for r in roots)}", flush=True)
    print(f"Tools: {', '.join(t['name'] for t in mcp_tools.tool_specs(policy))}", flush=True)
    print(f"Secret-path MCP route: /mcp-s/{store.path_secret}", flush=True)
    if args.oauth:
        print(f"OAuth Client ID: {store.static_client_id}", flush=True)
        print(f"OAuth Approval Code: {store.approval_code}", flush=True)
    print(f"Put a trusted public HTTPS reverse proxy in front of http://{args.host}:{args.port} for Gemini Custom Apps.", flush=True)
    uvicorn.run(app, host=args.host, port=args.port, proxy_headers=False)


if __name__ == "__main__":
    main()
