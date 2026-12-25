"""Browser engine backed by the local Edge MV3 extension via ExtHub."""
import asyncio
import base64
import hashlib
import json
import mimetypes
import os
import re
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, AsyncGenerator, Callable, Optional
from urllib.parse import unquote, urlsplit
import urllib.request

from ext_hub import ExtHub

_ANY_GEMINI_APP_RE = re.compile(r"^(/u/(?:0|[1-9][0-9]*))?/app(?:/([A-Za-z0-9_-]+))?/?$")


def _default_auto_allow_connector() -> str:
    explicit = os.environ.get("GEMINI_BRIDGE_AUTO_ALLOW_CONNECTOR")
    if explicit is not None:
        return explicit.strip().lstrip("@").strip()
    return ""


_TRANSIENT_PROGRESS_TEXTS = {
    "正在搜尋網路", "正在搜索网络", "正在搜索网页", "正在搜尋網頁", "searching the web", "搜尋中", "搜索中",
    "正在思考", "思考中", "顯示思路", "显示思路", "顯示思考過程", "显示思考过程", "思考過程", "思考过程",
    "載入中", "加载中", "正在載入", "正在加载", "分析中", "正在分析", "處理中", "处理中",
    "稍候", "請稍候", "请稍候", "thinking", "loading", "analyzing", "processing",
    "just a sec", "one moment", "show thinking", "working",
}


def is_search_progress(text: str) -> bool:
    """Match only a standalone Gemini search status, not a reply mentioning it."""
    return str(text or "").strip().rstrip(".…").strip() in {
        "正在搜尋網路", "正在搜索网络", "正在搜索网页", "正在搜尋網頁", "Searching the web"
    }


def is_transient_progress(text: str) -> bool:
    """Match standalone Gemini thinking/loading/search status stubs so they never masquerade as reply text."""
    norm = " ".join(str(text or "").strip().rstrip(".…!！").strip().split()).lower()
    return norm in _TRANSIENT_PROGRESS_TEXTS


def _effort_key(text: str) -> str:
    t = " ".join((text or "").strip().split()).lower()
    if not t:
        return ""
    head = t.split(" ", 1)[0].split("\u00b7", 1)[0].split("(", 1)[0].split("（", 1)[0]
    if head in ("低", "low", "快速高效"):
        return "low"
    if head in ("中", "中等", "medium", "适中", "適中"):
        return "medium"
    if head in ("高", "high", "详尽", "詳盡"):
        return "high"
    return ""


def _effort_matches(current_thinking: str, targets: tuple[str, ...]) -> bool:
    if not targets:
        return True
    cur = (current_thinking or "").strip()
    if not cur:
        return False
    cur_key = _effort_key(cur)
    for e in targets:
        ek = _effort_key(e)
        if cur_key and ek and cur_key == ek:
            return True
        if e and e.casefold() in cur.casefold():
            return True
    return False


class ExtensionBrowserEngine:
    """Drop-in replacement for GeminiBrowserEngine driving the user's local Edge."""

    def __init__(
        self,
        hub: ExtHub,
        *,
        role: str = "main",
        slot: str = "",
        default_url: str = "https://gemini.google.com/app",
        auth_user: str = "",
        upload_dir: Path,
        media_dir: Path,
        log_fn: Optional[Callable[[dict], None]] = None,
    ):
        self.hub = hub
        self.role = role
        self.slot = slot or role
        self.default_url = default_url
        self.auth_user = auth_user
        self.upload_dir = upload_dir
        self.media_dir = media_dir
        self.log_fn = log_fn
        self.pw = None
        self.ctx = None
        self.page = None
        self.lock = asyncio.Lock()
        self.starting = False
        self.last_error: Optional[str] = None
        self.current_model: str = "Gemini"
        self.current_thinking: str = ""
        self._thinking_synced: bool = False
        self.stop_requested: bool = False
        self._stop_seq: int = 0
        self.active_chat_id: str = ""
        self.active_status: str = ""
        self.active_partial: str = ""
        self._img_cache: dict[str, str] = {}
        self._last_url: str = ""
        self._dirty_input: bool = False

    def _parse_route(self, url: str) -> Optional[tuple[str, str]]:
        if not url:
            return None
        try:
            parts = urlsplit(url)
        except ValueError:
            return None
        if (parts.scheme, parts.netloc) != ("https", "gemini.google.com"):
            return None
        m = _ANY_GEMINI_APP_RE.fullmatch(parts.path)
        if not m:
            return None
        prefix, chat_id = m.group(1) or "", m.group(2) or ""
        if self.auth_user and prefix != f"/u/{self.auth_user}":
            return None
        return prefix, chat_id

    def _chat_url(self, url: str) -> str:
        route = self._parse_route(url)
        if not route or not route[1]:
            return ""
        prefix, chat_id = route
        return f"https://gemini.google.com{prefix}/app/{chat_id}"

    async def _tab_op(self, op: str, payload: Optional[dict[str, Any]] = None, timeout: float = 30.0) -> Any:
        pl = dict(payload) if payload else {}
        if self.slot != self.role:
            pl["slot"] = self.slot
        return await self.hub.call(op, role=self.role, payload=pl or None, timeout=timeout)

    async def _exec(self, action: str, *args: Any, timeout: float = 20.0) -> Any:
        res = await self._tab_op("exec", {"action": action, "args": list(args)}, timeout=timeout)
        if isinstance(res, dict) and "__url" in res:
            self._last_url = str(res["__url"] or "")
            return res.get("value")
        return res

    async def start(self) -> None:
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        self.media_dir.mkdir(parents=True, exist_ok=True)
        self.starting = False
        self.last_error = None

    async def stop(self) -> None:
        self.last_error = None

    async def _ensure_tab(self, url: str = "") -> str:
        res = await self._tab_op("ensure_tab", {"url": url or self.default_url}, timeout=25.0)
        cur_url = str((res or {}).get("url") or "")
        self._last_url = cur_url
        return cur_url

    async def _goto(self, url: str) -> str:
        res = await self._tab_op("goto", {"url": url}, timeout=35.0)
        cur_url = str((res or {}).get("url") or "")
        self._last_url = cur_url
        return cur_url

    async def _reload(self) -> str:
        res = await self._tab_op("reload", {}, timeout=35.0)
        cur_url = str((res or {}).get("url") or "")
        self._last_url = cur_url
        return cur_url

    async def _check_login_state(self) -> tuple[bool, Optional[str], bool]:
        """Return (logged_in, error_message, need_google_login)."""
        if not self.hub.is_connected():
            self.last_error = "hub_disconnected"
            return False, "请在电脑 Edge 浏览器保持打开并启用 Gemini Relay 扩展", False
        try:
            cur_url = await self._ensure_tab(self.default_url)
            if not self._parse_route(cur_url):
                self.last_error = f"route_mismatch:{cur_url}"
                return False, "尚未登录 Google，请在电脑 Edge 窗口登录后再发消息", True
            ok = bool(await self._exec("is_logged_in", timeout=15.0))
            if not ok:
                self.last_error = f"is_logged_in_false:{cur_url}"
                return False, "尚未登录 Google，请在电脑 Edge 窗口登录后再发消息", True
            return True, None, False
        except asyncio.TimeoutError:
            self.last_error = "is_logged_in_timeout"
            return False, "Edge Gemini 标签页响应超时，请稍后重试", False
        except Exception as e:
            detail = str(e) or type(e).__name__
            self.last_error = f"is_logged_in_err:{type(e).__name__}:{e}"
            return False, f"Edge 扩展通信异常（{detail}），请检查电脑 Edge 标签页后重试", False

    async def _is_logged_in(self) -> bool:
        ok, _, _ = await self._check_login_state()
        return ok

    async def _read_current_model(self) -> str:
        try:
            name = await self._exec("read_current_model", timeout=10.0)
            if name:
                self.current_model = str(name)
        except Exception:
            pass
        return self.current_model

    async def get_status(self) -> dict:
        if not self.hub.is_connected():
            return {"ok": False, "need_login": False, "error": "Edge 扩展未连接", "mode": "extension"}
        try:
            ok, err, need_login = await asyncio.wait_for(self._check_login_state(), timeout=15.0)
            if not ok:
                return {"ok": False, "need_login": need_login, "error": err or "Edge 扩展状态异常", "mode": "extension"}
            model = await asyncio.wait_for(self._read_current_model(), timeout=3.0)
            if not self._thinking_synced and not self.current_thinking and not self.lock.locked():
                try:
                    res = await asyncio.wait_for(self.list_models(), timeout=8.0)
                    if isinstance(res, dict) and res.get("ok"):
                        model = self.current_model or model
                except Exception:
                    pass
            return {"ok": True, "need_login": False, "model": model, "thinking": self.current_thinking, "mode": "extension"}
        except asyncio.TimeoutError:
            self.last_error = "get_status_timeout"
            return {"ok": False, "need_login": False, "error": "Edge 标签页唤醒超时", "mode": "extension"}
        except Exception as e:
            detail = str(e) or type(e).__name__
            self.last_error = f"get_status_err:{type(e).__name__}:{e}"
            return {"ok": False, "need_login": False, "error": f"扩展异常: {detail}", "mode": "extension"}

    async def _is_generating(self) -> bool:
        return bool(await self._exec("is_generating", timeout=10.0))

    async def _get_responses(self) -> list[dict]:
        res = await self._exec("get_responses", timeout=15.0)
        return res if isinstance(res, list) else []

    async def _get_response_count(self) -> int:
        if self._supports_fast_actions():
            try:
                res = await self._exec("response_count_now", timeout=10.0)
                if isinstance(res, int):
                    return res
            except Exception:
                pass
        return len(await self._get_responses())

    def _supports_fast_actions(self) -> bool:
        ver = (self.hub.ext_version or "").strip()
        if not ver:
            return False
        try:
            parts = [int(p) for p in ver.split(".")[:2]]
            return len(parts) >= 2 and (parts[0], parts[1]) >= (1, 2)
        except ValueError:
            return False

    def _supports_latest_poll(self) -> bool:
        ver = (self.hub.ext_version or "").strip()
        if not ver:
            return False
        try:
            parts = [int(p) for p in ver.split(".")[:3]]
            while len(parts) < 3:
                parts.append(0)
            return tuple(parts) >= (1, 2, 23)
        except ValueError:
            return False

    async def _poll_response_state(self) -> tuple[list[dict], Optional[bool]]:
        if self._supports_fast_actions():
            res = await self._exec("poll_response_state", timeout=15.0)
            if isinstance(res, dict):
                raw_resp = res.get("responses")
                return (raw_resp if isinstance(raw_resp, list) else []), bool(res.get("generating"))
        return await self._get_responses(), None

    async def _poll_latest_state(self, auto_allow_connector: str = "") -> tuple[int, Optional[dict], Optional[bool]]:
        if self._supports_latest_poll():
            conn = auto_allow_connector or getattr(self, "_active_auto_allow_connector", "")
            args = (conn,) if conn else ()
            res = await self._exec("poll_latest_response_state", *args, timeout=15.0)
            if isinstance(res, dict):
                cnt = int(res.get("count") or 0)
                latest = res.get("latest")
                if res.get("mcp_allowed") or res.get("mcp_banner") or res.get("mcp_waiting"):
                    meta = dict(latest) if isinstance(latest, dict) else {}
                    if res.get("mcp_allowed"):
                        meta["_mcp_allowed"] = True
                    if res.get("mcp_banner"):
                        meta["_mcp_banner"] = True
                    if res.get("mcp_waiting"):
                        meta["_mcp_waiting"] = True
                    latest = meta
                return cnt, (latest if isinstance(latest, dict) else None), bool(res.get("generating"))
        cur_list, gen = await self._poll_response_state()
        return len(cur_list), (cur_list[-1] if cur_list else None), gen

    async def list_models(self) -> dict:
        async with self.lock:
            ok, err, _ = await self._check_login_state()
            if not ok:
                return {"ok": False, "error": err or "请先在电脑 Edge 窗口登录 Google"}
            res = await self._exec("list_models", timeout=20.0)
            if not isinstance(res, dict):
                return {"ok": False, "error": "读取模型列表失败"}
            if res.get("current"):
                self.current_model = str(res["current"])
            if "thinking" in res:
                self.current_thinking = str(res["thinking"] or "")
            if res.get("ok"):
                self._thinking_synced = True
            return res

    async def switch_model(self, name: str) -> dict:
        async with self.lock:
            return await self._switch_menu_targets_locked((name,))

    async def _switch_menu_targets_locked(self, targets: tuple[str, ...]) -> dict:
        clean_targets = [t.strip() for t in targets if t and t.strip()]
        if not clean_targets:
            return {"ok": False, "error": "未指定目标模型"}
        ok, err, _ = await self._check_login_state()
        if not ok:
            return {"ok": False, "error": err or "请先在电脑 Edge 窗口登录 Google"}
        res = await self._exec("switch_menu_targets", clean_targets, timeout=35.0)
        if not isinstance(res, dict):
            return {"ok": False, "error": "切换模型失败"}
        if res.get("current"):
            self.current_model = str(res["current"])
        if "thinking" in res:
            if res.get("ok"):
                self.current_thinking = str(res.get("thinking") or "")
                self._thinking_synced = True
            elif res.get("thinking"):
                self.current_thinking = str(res["thinking"])
                self._thinking_synced = True
        return res

    async def get_usage(self) -> dict:
        async with self.lock:
            ok, err, _ = await self._check_login_state()
            if not ok:
                return {"ok": False, "error": err or "尚未登录 Google"}
            try:
                route = self._parse_route(self._last_url)
                prefix = route[0] if route else (f"/u/{self.auth_user}" if self.auth_user else "")
                raw = await self._exec("get_usage_raw", prefix, timeout=15.0)
                if not raw or not raw.get("ok"):
                    return {"ok": False, "error": f"查询额度失败 (HTTP {raw.get('status') if raw else '?'})"}
                text = raw.get("text", "")
                tier_labels = {1: "FREE", 2: "PRO", 3: "ULTRA", 4: "PLUS", 6: "ULTRA"}
                parsed = None
                for line in text.splitlines():
                    line = line.strip()
                    if not line.startswith("["):
                        continue
                    try:
                        arr = json.loads(line)
                    except Exception:
                        continue
                    for item in arr:
                        if isinstance(item, list) and len(item) >= 3 and item[0] == "wrb.fr" and item[1] == "jSf9Qc" and item[2]:
                            parsed = json.loads(item[2])
                            break
                    if parsed is not None:
                        break
                if not isinstance(parsed, list):
                    return {"ok": False, "error": "未解析到额度数据"}
                tier_id = parsed[0] if len(parsed) > 0 else None
                usage_items = parsed[1] if len(parsed) > 1 and isinstance(parsed[1], list) else []
                out: dict[str, Any] = {
                    "ok": True,
                    "tier": tier_labels.get(tier_id, str(tier_id or "")),
                    "current_5h": None,
                    "weekly": None,
                    "ai_credits": None,
                }
                for it in usage_items:
                    if not isinstance(it, list) or len(it) < 3:
                        continue
                    remaining, usage_level, metric_type = it[0], it[1], it[2]
                    reset_ts = None
                    try:
                        reset_ts = it[3][0][0]
                    except Exception:
                        pass
                    if metric_type == 3:
                        out["ai_credits"] = remaining
                        continue
                    pct = round(usage_level * 100) if isinstance(usage_level, (int, float)) else None
                    reset_str = ""
                    if reset_ts:
                        try:
                            reset_str = datetime.fromtimestamp(reset_ts).strftime("%m-%d %H:%M")
                        except Exception:
                            pass
                    entry = {"used_pct": pct, "remaining": remaining, "reset_at": reset_str}
                    if metric_type == 1:
                        out["current_5h"] = entry
                    elif metric_type == 2:
                        out["weekly"] = entry
                return out
            except Exception as e:
                return {"ok": False, "error": f"查询额度出错: {e}"}

    async def stop_generation(self) -> dict:
        self._stop_seq += 1
        self.stop_requested = True
        if not self.hub.is_connected():
            return {"ok": True, "clicked": False}
        try:
            clicked = bool(await self._exec("click_stop", timeout=10.0))
            return {"ok": True, "clicked": clicked}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def _abort_stale_generation_locked(self) -> None:
        try:
            if not await self._is_generating():
                return
            await self._exec("click_stop", timeout=10.0)
            for _ in range(10):
                await asyncio.sleep(0.2)
                if not await self._is_generating():
                    return
            await self._goto(self.default_url)
            for _ in range(25):
                if not await self._is_generating():
                    break
                await asyncio.sleep(0.2)
        except Exception as e:
            print(f"[ExtensionBrowserEngine] stale generation recovery warn: {e}", flush=True)

    @staticmethod
    def _normalize_files(file_path: Optional[Path | list[Path] | tuple[Path, ...]]) -> list[Path]:
        if file_path is None:
            return []
        if isinstance(file_path, Path):
            return [file_path] if file_path.exists() else []
        return [Path(p) for p in file_path if p and Path(p).exists()]

    async def _upload_file(self, file_path: Path) -> None:
        await self._upload_files([file_path])

    async def _upload_files(self, files: list[Path]) -> None:
        if not files:
            return
        if len(files) == 1 and self.hub.ext_version.startswith("1.0."):
            fp = files[0]
            raw = fp.read_bytes()
            mime = mimetypes.guess_type(fp.name)[0] or "application/octet-stream"
            b64 = base64.b64encode(raw).decode("ascii")
            res = await self._tab_op("upload_file", {"filename": fp.name, "mime": mime, "b64": b64}, timeout=45.0)
            if not isinstance(res, dict) or not res.get("ok"):
                raise RuntimeError((res or {}).get("error") or "文件上传失败")
            return
        meta_list = []
        reg_ids: list[str] = []
        total_size = 0
        try:
            for fp in files:
                mime = mimetypes.guess_type(fp.name)[0] or "application/octet-stream"
                fid = self.hub.register_file(fp, fp.name, mime)
                reg_ids.append(fid)
                size = fp.stat().st_size if fp.exists() else 0
                total_size += size
                meta_list.append({"file_id": fid, "filename": fp.name, "mime": mime, "size": size})
            timeout_s = max(45.0, 30.0 * len(files) + total_size / (2 * 1024 * 1024))
            res = await self._tab_op("upload_files", {"files": meta_list}, timeout=timeout_s)
            if not isinstance(res, dict) or not res.get("ok"):
                raise RuntimeError((res or {}).get("error") or "文件上传失败")
        finally:
            for fid in reg_ids:
                self.hub.unregister_file(fid)

    def _supports_upload_state(self) -> bool:
        ver = (self.hub.ext_version or "").strip()
        if not ver:
            return False
        try:
            parts = [int(p) for p in ver.split(".")[:3]]
            while len(parts) < 3:
                parts.append(0)
            return tuple(parts) >= (1, 2, 30)
        except ValueError:
            return False

    async def _poll_upload_state(self) -> tuple[bool, int]:
        if self._supports_upload_state():
            res = await self._exec("get_upload_state", timeout=10.0)
            if isinstance(res, dict):
                return bool(res.get("busy")), int(res.get("preview_count") or 0)
        return bool(await self._exec("is_upload_busy", timeout=10.0)), 1

    async def _wait_upload_ready(self, max_wait: float = 180.0) -> bool:
        started = time.time()
        deadline = started + max_wait
        mount_grace_s = min(6.0, max_wait * 0.35)
        clear_streak = 0
        saw_busy = False
        saw_preview = False
        while time.time() < deadline:
            if self.stop_requested:
                return False
            busy, preview_cnt = await self._poll_upload_state()
            if preview_cnt > 0:
                saw_preview = True
            if busy:
                saw_busy = True
                clear_streak = 0
                await asyncio.sleep(0.6)
                continue
            # Wait briefly for Gemini to mount the file preview chip/spinner after input change.
            if not saw_busy and not saw_preview and (time.time() - started) < mount_grace_s:
                await asyncio.sleep(0.35)
                continue
            clear_streak += 1
            req_clear = 3 if (saw_busy or self._supports_upload_state()) else 1
            if clear_streak >= req_clear:
                return True
            await asyncio.sleep(0.45)
        return False

    async def _log_submit_diag_locked(self, stage: str) -> str:
        """Log input area diagnostics on submit failure and return any visible toast hint."""
        try:
            info = await self._exec("inspect_input", timeout=6.0)
            if isinstance(info, dict):
                summary = {
                    "editor_text": info.get("editor_text"),
                    "send_btn_found": info.get("send_btn_found"),
                    "send_btn_info": info.get("send_btn_info"),
                    "upload_busy": info.get("upload_busy"),
                    "has_overlay": info.get("has_overlay"),
                    "has_focus": info.get("has_focus"),
                    "vis_state": info.get("vis_state"),
                    "toasts": info.get("toasts"),
                    "previews": info.get("previews"),
                    "file_inputs": info.get("file_inputs"),
                    "btns": info.get("btns"),
                }
                print(
                    f"[ExtensionBrowserEngine] {stage} diag ({self.slot}): "
                    f"{json.dumps(summary, ensure_ascii=False)[:3500]}",
                    flush=True,
                )
                toasts = info.get("toasts") or []
                if isinstance(toasts, list):
                    for t in toasts:
                        ts = str(t or "").strip()
                        if ts and any(k in ts.lower() for k in ("fail", "error", "unsupported", "couldn't", "can't", "unable", "limit", "large", "失敗", "失败", "無法", "无法", "不支援", "不支持", "超過", "超过", "錯誤", "错误")):
                            return ts[:120]
        except Exception as e:
            print(f"[ExtensionBrowserEngine] {stage} diag warn: {e}", flush=True)
        return ""

    async def _recover_dirty_input_locked(self, target_url: str = "") -> None:
        try:
            if target_url:
                await self._goto(target_url)
            else:
                await self._reload()
        except Exception as e:
            print(f"[ExtensionBrowserEngine] dirty input recovery warn: {e}", flush=True)

    @staticmethod
    def _detect_image_ext(content_type: str, data: bytes) -> Optional[str]:
        ct = (content_type or "").lower()
        if "svg+xml" in ct:
            return "svg"
        if "jpeg" in ct or "jpg" in ct:
            return "jpg"
        if "png" in ct:
            return "png"
        if "webp" in ct:
            return "webp"
        if "gif" in ct:
            return "gif"
        if "avif" in ct:
            return "avif"
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            return "png"
        if data.startswith(b"\xff\xd8\xff"):
            return "jpg"
        if data.startswith((b"GIF87a", b"GIF89a")):
            return "gif"
        if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return "webp"
        head = data[:512].lstrip().lower()
        if head.startswith(b"<svg") or (head.startswith(b"<?xml") and b"<svg" in head):
            return "svg"
        if ct.startswith("image/"):
            return "png"
        return None

    @classmethod
    def _download_image_bytes(cls, url: str) -> Optional[tuple[bytes, str]]:
        if not url.startswith(("http://", "https://")):
            return None
        max_bytes = 25 * 1024 * 1024
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0",
                "Referer": "https://gemini.google.com/",
                "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
            },
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            if getattr(resp, "status", 200) >= 400:
                return None
            ctype = resp.headers.get("Content-Type") or ""
            raw = resp.read(max_bytes + 1)
            if not raw or len(raw) > max_bytes:
                return None
            ext = cls._detect_image_ext(ctype, raw)
            if not ext:
                return None
            return raw, ext

    def _save_data_url(self, key: str, data_url: str) -> Optional[str]:
        if not data_url.startswith("data:image/") or "," not in data_url:
            return None
        header, payload = data_url.split(",", 1)
        h_low = header.lower()
        ext = "png"
        if "svg+xml" in h_low:
            ext = "svg"
        elif "jpeg" in h_low or "jpg" in h_low:
            ext = "jpg"
        elif "webp" in h_low:
            ext = "webp"
        elif "gif" in h_low:
            ext = "gif"
        raw = base64.b64decode(payload) if ";base64" in h_low else unquote(payload).encode("utf-8")
        if not raw:
            return None
        target = self.media_dir / f"{key}.{ext}"
        target.write_bytes(raw)
        return f"/api/media/{target.name}"

    async def _mirror_images(self, urls: list[str]) -> list[str]:
        out: list[str] = []
        for u in urls:
            if u in self._img_cache:
                out.append(self._img_cache[u])
                continue
            try:
                key = hashlib.sha1(u.encode("utf-8")).hexdigest()[:16]
                existing = list(self.media_dir.glob(f"{key}.*"))
                if existing:
                    res_u = f"/api/media/{existing[0].name}"
                    self._img_cache[u] = res_u
                    out.append(res_u)
                    continue
                res_u: Optional[str] = None
                data_url = u if u.startswith("data:image/") else str(await self._exec("fetch_image_data_url", u, timeout=20.0) or "")
                if data_url:
                    res_u = self._save_data_url(key, data_url)
                if not res_u and u.startswith(("http://", "https://")):
                    fetched = await asyncio.to_thread(self._download_image_bytes, u)
                    if fetched:
                        raw, ext = fetched
                        target = self.media_dir / f"{key}.{ext}"
                        target.write_bytes(raw)
                        res_u = f"/api/media/{target.name}"
                if res_u:
                    self._img_cache[u] = res_u
                    out.append(res_u)
            except Exception as e:
                print(f"[ExtensionBrowserEngine] image mirror warn: {e}", flush=True)
        return out

    async def _capture_extra_media(self, capture_imgs: bool = True, capture_svgs: bool = True) -> list[str]:
        parts: list[str] = []
        try:
            items = await self._exec("capture_media", capture_imgs, capture_svgs, timeout=25.0)
            if isinstance(items, list):
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    prefix = str(item.get("prefix") or "img")
                    data_url = str(item.get("data_url") or "")
                    if not data_url.startswith("data:image/"):
                        continue
                    _, b64 = data_url.split(",", 1)
                    raw_png = base64.b64decode(b64)
                    key = hashlib.sha1(raw_png).hexdigest()[:16]
                    out_file = self.media_dir / f"{prefix}_{key}.png"
                    if not out_file.exists():
                        out_file.write_bytes(raw_png)
                    label = "SVG 预览" if prefix == "svg" else "Gemini图片"
                    parts.append(f"![{label}](/api/media/{out_file.name})")
        except Exception as e:
            print(f"[ExtensionBrowserEngine] capture_media warn: {e}", flush=True)
        return parts

    async def _wait_for_reused_history(self, target: str, max_wait: float) -> int:
        deadline = time.monotonic() + max_wait
        while not self.stop_requested and target == self._chat_url(self._last_url):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            # A stalled RPC is not an empty history; surface the timeout instead of reloading blindly.
            count = await asyncio.wait_for(self._get_response_count(), timeout=remaining)
            if count > 0:
                return count
            await asyncio.sleep(min(0.2, max(0.0, deadline - time.monotonic())))
        return 0

    async def _submit_prompt_locked(
        self,
        message: str,
        file_path: Optional[Path | list[Path] | tuple[Path, ...]],
        gemini_url: str = "",
        *,
        model=None,
        effort=(),
    ) -> tuple[int, Optional[str]]:
        files = self._normalize_files(file_path)
        target = self._chat_url(gemini_url)
        if gemini_url and not target:
            return 0, "REUSED_CHAT_EMPTY"
        prompt = (message or "请分析这个文件的内容").replace("\r\n", "\n").replace("\r", "\n")

        can_reuse_selection = bool(self._last_url) and not self._dirty_input
        if self._dirty_input:
            self._dirty_input = False
            await self._recover_dirty_input_locked(target)

        if not self._last_url and self._supports_fast_actions() and not files:
            try:
                await self._ensure_tab(target or self.default_url)
            except Exception:
                pass

        same_reused = bool(target and target == self._chat_url(self._last_url))
        same_fresh = bool(self._last_url and (not target) and (not self._chat_url(self._last_url)))
        model_ok = (not model) or (model.casefold() == self.current_model.casefold())
        effort_ok = _effort_matches(self.current_thinking, effort)
        if (self._supports_fast_actions() and not files and self._parse_route(self._last_url)
                and (can_reuse_selection or not (model or effort)) and model_ok and effort_ok
                and (same_reused or same_fresh)):
            fast = await self._exec("prepare_and_submit", prompt, -1, True, not bool(target), target, timeout=35.0)
            if isinstance(fast, dict):
                if fast.get("ok"):
                    bc = int(fast.get("before_count") or 0)
                    if target and (target != self._chat_url(self._last_url) or bc == 0):
                        return 0, "REUSED_CHAT_EMPTY"
                    return bc, None
                err_code = fast.get("error") or ""
                if err_code == "NOT_LOGGED_IN":
                    return 0, "尚未登录 Google，请在电脑 Edge 窗口登录后再发消息"
                if err_code == "NO_EDITOR":
                    await self._log_submit_diag_locked("fast_no_editor")
                    await self._recover_dirty_input_locked(target)
                elif err_code == "SUBMIT_FAILED":
                    toast = await self._log_submit_diag_locked("fast_submit_failed")
                    await self._recover_dirty_input_locked(target)
                    suffix = f"（{toast}）" if toast else ""
                    return 0, f"消息未能提交到 Gemini 输入框，请重试{suffix}"
                elif err_code == "STALE_GENERATING":
                    await self._abort_stale_generation_locked()

        ok, err, _ = await self._check_login_state()
        if not ok:
            return 0, err or "尚未登录 Google，请在电脑 Edge 窗口登录后再发消息"
        await self._abort_stale_generation_locked()

        before_count = 0
        if target:
            navigated = target != self._chat_url(self._last_url)
            if navigated:
                await self._goto(target)
            # A cold-restored tab can have the right URL before history is hydrated.
            before_count = await self._wait_for_reused_history(target, 15.0)
            if before_count == 0 and not navigated and not self.stop_requested and target == self._chat_url(self._last_url):
                await self._reload()
                before_count = await self._wait_for_reused_history(target, 10.0)
        elif self._chat_url(self._last_url):
            spa_ok = bool(await self._exec("click_new_chat", timeout=12.0))
            if not spa_ok:
                await self._goto(self.default_url)
                for _ in range(15):
                    if await self._get_response_count() == 0:
                        break
                    await asyncio.sleep(0.2)

        if self.stop_requested:
            return 0, "__STOPPED__"

        if not target:
            before_count = await self._get_response_count()
        if target and (target != self._chat_url(self._last_url) or before_count == 0):
            return 0, "REUSED_CHAT_EMPTY"

        if not (self._supports_fast_actions() and not files) or model or effort:
            await self._exec("dismiss_overlays", timeout=10.0)
        if model:
            current = await self._read_current_model()
            if model.casefold() != current.casefold():
                result = await self._switch_menu_targets_locked((model,))
                if not result.get("ok") or model.casefold() != (result.get("current") or "").casefold():
                    return 0, result.get("error") or f"Model {model} was not selected"
        if effort:
            result = await self._switch_menu_targets_locked(effort)
            if not result.get("ok"):
                if result.get("menu_failed"):
                    return 0, result.get("error") or "未找到页面上的模型切换按钮"
                return 0, "The selected Gemini model does not offer this reasoning effort"

        if files:
            await self._upload_files(files)
            if self.stop_requested:
                return 0, "__STOPPED__"
            upload_ready = await self._wait_upload_ready(max_wait=180.0)
            if self.stop_requested:
                return 0, "__STOPPED__"
            if not upload_ready:
                toast = await self._log_submit_diag_locked("upload_timeout")
                self._dirty_input = True
                suffix = f"（{toast}）" if toast else ""
                return 0, f"视频或文件上传到 Google 超时，请稍后重试或适当压缩后再发{suffix}"
            if self._supports_fast_actions():
                fast_f = await self._exec("prepare_and_submit", prompt, before_count, False, False, target, timeout=35.0)
                if isinstance(fast_f, dict) and fast_f.get("ok"):
                    return before_count, None
                if isinstance(fast_f, dict) and fast_f.get("error") == "REUSED_CHAT_NOT_READY":
                    return 0, "REUSED_CHAT_EMPTY"
                if isinstance(fast_f, dict) and fast_f.get("error") == "NO_EDITOR":
                    await self._log_submit_diag_locked("file_no_editor")
                    self._dirty_input = True
                    return 0, "未找到 Gemini 输入框，请重试"
                if isinstance(fast_f, dict) and fast_f.get("error") == "SUBMIT_FAILED":
                    if not self.stop_requested:
                        if await self._get_response_count() > before_count or await self._is_generating():
                            return before_count, None
                        still_busy, prev_cnt = await self._poll_upload_state()
                        if still_busy:
                            if await self._wait_upload_ready(max_wait=120.0):
                                if await self._get_response_count() > before_count or await self._is_generating():
                                    return before_count, None
                                fast_f2 = await self._exec("prepare_and_submit", prompt, before_count, False, False, target, timeout=35.0)
                                if isinstance(fast_f2, dict) and fast_f2.get("ok"):
                                    return before_count, None
                        elif prev_cnt > 0 and not fast_f.get("attempted_submit"):
                            # Upload may have just finished before any click/Enter was dispatched; retry once.
                            await asyncio.sleep(0.35)
                            if await self._get_response_count() > before_count or await self._is_generating():
                                return before_count, None
                            fast_f2 = await self._exec("prepare_and_submit", prompt, before_count, False, False, target, timeout=35.0)
                            if isinstance(fast_f2, dict) and fast_f2.get("ok"):
                                return before_count, None
                        elif fast_f.get("attempted_submit"):
                            # Click/Enter was already dispatched for an attachment; wait briefly instead of double-sending.
                            for _ in range(15):
                                if self.stop_requested:
                                    return 0, "__STOPPED__"
                                if await self._get_response_count() > before_count or await self._is_generating():
                                    return before_count, None
                                _, cur_prev = await self._poll_upload_state()
                                if cur_prev == 0:
                                    return before_count, None
                                await asyncio.sleep(0.25)
                    toast = await self._log_submit_diag_locked("file_submit_failed")
                    self._dirty_input = True
                    suffix = f"（{toast}）" if toast else ""
                    return 0, f"消息未能提交到 Gemini 输入框，请重试{suffix}"
        if self.stop_requested:
            return 0, "__STOPPED__"

        if self._supports_fast_actions() and not files:
            fast2 = await self._exec("prepare_and_submit", prompt, before_count, False, False, target, timeout=35.0)
            if isinstance(fast2, dict) and fast2.get("ok"):
                return before_count, None
            if isinstance(fast2, dict) and fast2.get("error") == "REUSED_CHAT_NOT_READY":
                return 0, "REUSED_CHAT_EMPTY"
            if isinstance(fast2, dict) and fast2.get("error") == "NO_EDITOR":
                await self._log_submit_diag_locked("fast2_no_editor")
                await self._recover_dirty_input_locked(target)
                return 0, "未找到 Gemini 输入框，已自动刷新页面，请重试"
            if isinstance(fast2, dict) and fast2.get("error") == "SUBMIT_FAILED":
                toast = await self._log_submit_diag_locked("fast2_submit_failed")
                await self._recover_dirty_input_locked(target)
                suffix = f"（{toast}）" if toast else ""
                return 0, f"消息未能提交到 Gemini 输入框，请重试{suffix}"

        fallback_prompt_file: Optional[Path] = None
        try:
            ready = bool(await self._exec("wait_for_editor", 8.0, timeout=15.0))
            if not ready:
                await self._log_submit_diag_locked("wait_editor_failed")
                await self._recover_dirty_input_locked(target)
                if not files:
                    ready = bool(await self._exec("wait_for_editor", 8.0, timeout=15.0))
                if not ready:
                    return 0, "未找到 Gemini 输入框，已自动刷新页面，请重试"

            pasted = bool(await self._exec("fill_prompt", prompt, timeout=20.0))
            if not pasted and len(prompt) > 16000:
                if files:
                    return 0, "Gemini did not accept the full long prompt"
                self.upload_dir.mkdir(parents=True, exist_ok=True)
                fallback_prompt_file = self.upload_dir / f"prompt_{uuid.uuid4().hex[:12]}.txt"
                fallback_prompt_file.write_text(prompt, encoding="utf-8")
                await self._upload_file(fallback_prompt_file)
                short_note = "请完整阅读并严格按附件文本中的全部指令、工具定义与最新对话内容回复，不要忽略末尾要求。"
                pasted = bool(await self._exec("fill_prompt", short_note, timeout=15.0))
                prompt = short_note
            if not pasted:
                await self._recover_dirty_input_locked(target)
                return 0, "未能将文字写入 Gemini 输入框，请重试"

            if fallback_prompt_file is not None:
                upload_ready = await self._wait_upload_ready(max_wait=180.0)
                if self.stop_requested:
                    return 0, "__STOPPED__"
                if not upload_ready:
                    toast = await self._log_submit_diag_locked("upload_timeout")
                    self._dirty_input = True
                    suffix = f"（{toast}）" if toast else ""
                    return 0, f"视频或文件上传到 Google 超时，请稍后重试或适当压缩后再发{suffix}"
            if self.stop_requested:
                return 0, "__STOPPED__"

            submitted = bool(await self._exec("submit_prompt", before_count, timeout=25.0))
            if not submitted and (fallback_prompt_file is not None or files) and not self.stop_requested:
                still_busy, _ = await self._poll_upload_state()
                if still_busy:
                    retry_ready = await self._wait_upload_ready(max_wait=120.0)
                    if self.stop_requested:
                        return 0, "__STOPPED__"
                    if retry_ready:
                        submitted = bool(await self._exec("submit_prompt", before_count, timeout=25.0))
            if not submitted:
                if self.stop_requested:
                    return 0, "__STOPPED__"
                toast = await self._log_submit_diag_locked("submit_failed")
                self._dirty_input = True
                suffix = f"（{toast}）" if toast else ""
                return 0, f"消息未能提交到 Gemini 输入框，请重试{suffix}"
            return before_count, None
        finally:
            if fallback_prompt_file is not None:
                try:
                    fallback_prompt_file.unlink(missing_ok=True)
                except Exception:
                    pass

    async def _compose_response(
        self,
        txt: str,
        raw_imgs: list[str],
        *,
        capture_extra: bool = False,
        has_extra_hint: bool = True,
        has_svg: bool = False,
        has_gen_img: bool = False,
    ) -> str:
        clean_txt = txt
        if capture_extra and (clean_txt or "").strip() == "SVG":
            clean_txt = ""
        parts: list[str] = [clean_txt] if clean_txt else []
        local_imgs = await self._mirror_images(raw_imgs) if raw_imgs else []
        for u in local_imgs:
            parts.append(f"![Gemini图片]({u})")
        if capture_extra and has_extra_hint:
            need_img_cap = (not local_imgs) and (
                has_gen_img
                or bool(raw_imgs)
                or "image_generation_content/" in (txt or "")
                or not (txt or "").strip()
            )
            need_svg_cap = ("<svg" not in (txt or "").lower()) and (has_svg or not (txt or "").strip())
            if need_img_cap or need_svg_cap:
                if need_svg_cap and has_svg:
                    await asyncio.sleep(0.35)
                parts.extend(await self._capture_extra_media(capture_imgs=need_img_cap, capture_svgs=need_svg_cap))
        return "\n\n".join(parts).strip()

    async def recover_pending_reply_stream(
        self,
        gemini_url: str,
        expected_min_count: int,
        *, exact_count: bool = False,
    ) -> AsyncGenerator[dict, None]:
        """Recover an unanswered turn directly from the Gemini web tab (e.g. after relay restart)."""
        target = self._chat_url(gemini_url)
        if not target or expected_min_count < 1:
            yield {"type": "not_found"}
            return
        my_stop_seq = self._stop_seq
        async with self.lock:
            self.stop_requested = self._stop_seq > my_stop_seq
            try:
                if not self._last_url:
                    try:
                        await self._ensure_tab(target)
                    except Exception:
                        pass
                if target != self._chat_url(self._last_url):
                    await self._goto(target)
                    await asyncio.sleep(0.6)

                deadline = time.time() + 180.0
                idle_miss_ticks = 0
                stable_ticks = 0
                last_text = ""
                last_imgs: list[str] = []
                last_has_svg = False
                last_has_gen_img = False

                while time.time() < deadline:
                    if self.stop_requested:
                        yield {"type": "not_found"}
                        return
                    cur_cnt, item, polled_gen = await self._poll_latest_state()
                    if self._chat_url(self._last_url) != target or (exact_count and cur_cnt != expected_min_count):
                        yield {"type": "not_found"}
                        return
                    generating = polled_gen if polled_gen is not None else await self._is_generating()
                    if cur_cnt >= expected_min_count and item is not None:
                        idle_miss_ticks = 0
                        txt = item.get("text", "") if isinstance(item, dict) else str(item)
                        imgs = item.get("images", []) if isinstance(item, dict) else []
                        has_svg = bool(item.get("has_svg_block", False)) if isinstance(item, dict) else False
                        has_gen_img = bool(item.get("has_generated_img", False)) if isinstance(item, dict) else False
                        if is_search_progress(txt) and not (imgs or has_svg or has_gen_img):
                            stable_ticks = 0
                            await asyncio.sleep(0.25)
                            continue
                        if txt != last_text or imgs != last_imgs or has_svg != last_has_svg or has_gen_img != last_has_gen_img:
                            last_text, last_imgs, last_has_svg, last_has_gen_img = txt, imgs, has_svg, has_gen_img
                            stable_ticks = 0
                            composed = await self._compose_response(txt, imgs, capture_extra=False)
                            if composed:
                                yield {"type": "chunk", "text": composed}
                        elif txt or imgs or has_svg or has_gen_img:
                            if not generating:
                                stable_ticks += 1
                                if stable_ticks >= 2:
                                    need_extra = (
                                        has_svg
                                        or has_gen_img
                                        or bool(imgs)
                                        or "<svg" in (txt or "").lower()
                                        or "image_generation_content/" in (txt or "")
                                        or not (txt or "").strip()
                                    )
                                    final_txt = await self._compose_response(
                                        txt,
                                        imgs,
                                        capture_extra=True,
                                        has_extra_hint=need_extra,
                                        has_svg=has_svg,
                                        has_gen_img=has_gen_img,
                                    )
                                    yield {"type": "done", "reply": final_txt or "(空回复)", "gemini_url": self._last_url}
                                    return
                    else:
                        if not generating:
                            idle_miss_ticks += 1
                            if idle_miss_ticks >= 12:
                                yield {"type": "not_found"}
                                return
                        else:
                            idle_miss_ticks = 0
                            yield {"type": "status", "text": "✓ 电脑 Edge Gemini 正在继续生成中…"}
                    await asyncio.sleep(0.25)

                if last_text or last_imgs or last_has_svg or last_has_gen_img:
                    final_txt = await self._compose_response(
                        last_text,
                        last_imgs,
                        capture_extra=True,
                        has_svg=last_has_svg,
                        has_gen_img=last_has_gen_img,
                    )
                    yield {"type": "done", "reply": final_txt or "(空回复)", "gemini_url": self._last_url}
                else:
                    yield {"type": "not_found"}
            except Exception as e:
                print(f"[ExtensionBrowserEngine] recover_pending_reply warn: {e}", flush=True)
                yield {"type": "not_found"}

    async def _poll_with_recovery(self, failures, before_count=0):
        """On repeated timeouts read the same tab's full state, never resubmit."""
        try:
            return await self._poll_latest_state()
        except asyncio.TimeoutError as timeout:
            if failures < 2:
                raise
            try:
                responses, generating = await asyncio.wait_for(self._poll_response_state(), 12)
            except Exception as fallback_error:
                raise timeout from fallback_error
            if len(responses) <= before_count:
                raise
            return len(responses), responses[-1], generating

    async def send_chat_stream(
        self,
        message: str,
        file_path: Optional[Path],
        gemini_url: str = "",
        *,
        model=None,
        effort=(),
        auto_allow_connector: Optional[str] = None,
    ) -> AsyncGenerator[dict, None]:
        t_start = time.time()
        t_lock = None
        t_submit = None
        t_first = None
        final_status = "unknown"
        err_msg = ""
        reply_len = 0
        dbg_before = -1
        dbg_cur = -1
        dbg_url = ""
        my_stop_seq = self._stop_seq
        yield {"type": "status", "text": "正在发送给 Gemini…"}
        async with self.lock:
            t_lock = time.time()
            self.stop_requested = self._stop_seq > my_stop_seq
            try:
                if self.stop_requested:
                    final_status = "stopped"
                    yield {"type": "done", "reply": "(已停止生成)", "stopped": True, "gemini_url": self._last_url}
                    return
                before_count, err = await self._submit_prompt_locked(message, file_path, gemini_url, model=model, effort=effort)
                t_submit = time.time()
                dbg_before = before_count
                dbg_url = self._last_url
                if err == "__STOPPED__":
                    final_status = "stopped"
                    yield {"type": "done", "reply": "(已停止生成)", "stopped": True, "gemini_url": self._last_url}
                    return
                if err:
                    final_status = "error"
                    err_msg = err
                    yield {"type": "error", "error": err}
                    return

                confirmed = False
                prefetched_state: Optional[tuple[int, Optional[dict], Optional[bool]]] = None
                for _ in range(15):
                    if self.stop_requested:
                        final_status = "stopped"
                        yield {"type": "done", "reply": "(已停止生成)", "stopped": True, "gemini_url": self._last_url}
                        return
                    try:
                        cur_cnt_chk, latest_chk, gen_check = await self._poll_latest_state()
                        if cur_cnt_chk > before_count or (gen_check if gen_check is not None else await self._is_generating()):
                            confirmed = True
                            if cur_cnt_chk > before_count:
                                prefetched_state = (cur_cnt_chk, latest_chk, gen_check)
                            break
                    except asyncio.TimeoutError:
                        break
                    await asyncio.sleep(0.10)
                yield {"type": "submitted"}
                yield {"type": "status", "text": "✓ 电脑 Edge 已收到，正在思考…" if confirmed else "已提交到 Edge，等待 Gemini 响应…"}

                deadline = time.time() + 1200.0
                last_ping = time.time()
                last_wait_status = last_generation_signal = time.time()
                last_text = ""
                last_thought = ""
                last_imgs: list[str] = []
                last_has_svg = False
                last_has_gen_img = False
                stable_ticks = 0
                unchanged_ticks = 0
                poll_timeouts = 0
                mcp_allows = 0
                saw_generating = False
                allow_conn = (
                    _default_auto_allow_connector()
                    if auto_allow_connector is None
                    else str(auto_allow_connector).strip().lstrip("@").strip()
                )

                while time.time() < deadline:
                    if self.stop_requested:
                        final_txt = await self._compose_response(last_text, last_imgs, capture_extra=False)
                        final_status = "stopped"
                        reply_len = len(final_txt or "")
                        yield {"type": "done", "reply": final_txt or "(已停止生成)", "stopped": True, "gemini_url": self._last_url}
                        return
                    if prefetched_state is not None:
                        cur_cnt, item, polled_gen = prefetched_state
                        prefetched_state = None
                        poll_timeouts = 0
                    else:
                        await asyncio.sleep(0.15)
                        if time.time() - last_ping >= 10.0:
                            last_ping = time.time()
                            yield {"type": "ping"}
                        if not last_text and not last_imgs and not last_has_svg and not last_thought and (time.time() - last_wait_status >= 5.0):
                            last_wait_status = time.time()
                            yield {"type": "status", "text": "✓ 电脑 Edge Gemini 正在思考中…"}
                        try:
                            self._active_auto_allow_connector = allow_conn if (allow_conn and mcp_allows < 600) else ""
                            cur_cnt, item, polled_gen = await self._poll_with_recovery(poll_timeouts, before_count)
                            poll_timeouts = 0
                        except asyncio.TimeoutError:
                            poll_timeouts += 1
                            print(f"[ExtensionBrowserEngine] poll timeout #{poll_timeouts} (slot={self.slot})", flush=True)
                            if poll_timeouts >= 3:
                                raise TimeoutError("Edge 扩展轮询连续超时，请检查电脑 Edge 标签页")
                            last_ping = time.time()
                            yield {"type": "ping"}
                            continue
                    dbg_cur = cur_cnt
                    if isinstance(item, dict) and (item.get("_mcp_allowed") or item.get("_mcp_banner") or item.get("_mcp_waiting")):
                        stable_ticks = 0
                        unchanged_ticks = 0
                        if item.get("_mcp_allowed"):
                            mcp_allows += 1
                            deadline = max(deadline, time.time() + 600.0)
                            last_text = ""
                            last_thought = ""
                            last_imgs = []
                            last_has_svg = False
                            last_has_gen_img = False
                            last_generation_signal = time.time()
                            yield {"type": "generating"}
                            yield {"type": "status", "text": f"已自动允许 @{allow_conn} 工具调用（第 {mcp_allows} 次）"}
                        elif time.time() - last_generation_signal >= 5.0:
                            last_generation_signal = time.time()
                            yield {"type": "generating"}
                        continue
                    if polled_gen:
                        saw_generating = True
                        if time.time() - last_generation_signal >= 5.0:
                            last_generation_signal = time.time()
                            yield {"type": "generating"}
                    if cur_cnt < before_count:
                        before_count = cur_cnt
                    if cur_cnt > before_count and item is not None:
                        txt = item.get("text", "") if isinstance(item, dict) else str(item)
                        thought = item.get("thought", "") if isinstance(item, dict) else ""
                        imgs = item.get("images", []) if isinstance(item, dict) else []
                        has_svg = bool(item.get("has_svg_block", False)) if isinstance(item, dict) else False
                        has_gen_img = bool(item.get("has_generated_img", False)) if isinstance(item, dict) else False
                        transient_txt = is_transient_progress(txt) and not (imgs or has_svg or has_gen_img)
                        if thought and thought != last_thought and (not txt or transient_txt) and not imgs and not has_svg:
                            last_thought = thought
                            deadline = max(deadline, time.time() + 600.0)
                            yield {"type": "thought", "text": thought}
                            yield {"type": "status", "text": f"💭 思考摘要：{thought[:80]}"}
                        if transient_txt:
                            stable_ticks = unchanged_ticks = 0
                            if time.time() - last_wait_status >= 5.0:
                                last_wait_status = time.time()
                                yield {"type": "status", "text": txt}
                            continue
                        if txt != last_text or imgs != last_imgs or has_svg != last_has_svg or has_gen_img != last_has_gen_img:
                            last_text, last_imgs, last_has_svg, last_has_gen_img = txt, imgs, has_svg, has_gen_img
                            deadline = max(deadline, time.time() + 600.0)
                            stable_ticks = 0
                            unchanged_ticks = 0
                            if has_svg and (not txt or txt.strip() == "SVG"):
                                if t_first is None:
                                    t_first = time.time()
                                yield {"type": "status", "text": "正在绘制 SVG 图形…"}
                            elif (txt and "image_generation_content/" in txt and not imgs) or (has_gen_img and not imgs and not txt):
                                yield {"type": "status", "text": "正在生成图片…"}
                            else:
                                composed = await self._compose_response(txt, imgs, capture_extra=False)
                                if composed:
                                    if t_first is None:
                                        t_first = time.time()
                                    yield {"type": "chunk", "text": composed}
                        elif txt or imgs or has_svg or has_gen_img:
                            unchanged_ticks += 1
                            generating = polled_gen if polled_gen is not None else await self._is_generating()
                            if generating:
                                # Never truncate a long-thinking or tool-calling reply while Gemini is still generating.
                                saw_generating = True
                                stable_ticks = 0
                                continue
                            stable_ticks += 1
                            stripped_txt = (txt or "").lstrip()
                            incomplete_call = (
                                stripped_txt.startswith("DSH_CALL")
                                and ("{" not in stripped_txt or stripped_txt.count("{") > stripped_txt.count("}"))
                            )
                            is_short_text = len(stripped_txt) < 80 and not (imgs or has_svg or has_gen_img)
                            req_stable = 25 if incomplete_call else ((6 if is_short_text else 3) if saw_generating else 2)
                            if stable_ticks >= req_stable:
                                need_extra = (
                                    has_svg
                                    or has_gen_img
                                    or bool(imgs)
                                    or "<svg" in (txt or "").lower()
                                    or "image_generation_content/" in (txt or "")
                                    or not (txt or "").strip()
                                )
                                final_txt = await self._compose_response(
                                    txt,
                                    imgs,
                                    capture_extra=True,
                                    has_extra_hint=need_extra,
                                    has_svg=has_svg,
                                    has_gen_img=has_gen_img,
                                )
                                final_status = "done"
                                reply_len = len(final_txt or "")
                                yield {"type": "done", "reply": final_txt or "(空回复)", "gemini_url": self._last_url}
                                return
                if last_text or last_imgs or last_has_svg or last_has_gen_img:
                    final_txt = await self._compose_response(
                        last_text,
                        last_imgs,
                        capture_extra=True,
                        has_svg=last_has_svg,
                        has_gen_img=last_has_gen_img,
                    )
                    final_status = "timeout_partial"
                    reply_len = len(final_txt or "")
                    yield {"type": "done", "reply": final_txt or "(生成超时)", "gemini_url": self._last_url, "partial": True}
                else:
                    final_status = "timeout"
                    await self._abort_stale_generation_locked()
                    yield {"type": "error", "error": "等待 Gemini 回复超时"}
            except Exception as e:
                final_status = "error"
                detail = str(e) or ("Edge 扩展通信超时" if isinstance(e, asyncio.TimeoutError) else type(e).__name__)
                err_msg = detail
                yield {"type": "error", "error": f"发送失败: {detail}"}
            finally:
                self._active_auto_allow_connector = ""
                t_end = time.time()
                if self.log_fn is not None:
                    self.log_fn({
                        "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        "model": self.current_model,
                        "thinking": self.current_thinking,
                        "msg_len": len(message or ""),
                        "has_file": bool(file_path),
                        "lock_wait_s": round((t_lock - t_start), 2) if t_lock else -1,
                        "submit_s": round((t_submit - t_lock), 2) if (t_submit and t_lock) else -1,
                        "first_chunk_s": round((t_first - t_start), 2) if t_first else -1,
                        "post_submit_first_chunk_s": round(t_first - t_submit, 2) if t_first and t_submit else -1,
                        "slot": self.slot,
                        "total_s": round((t_end - t_start), 2),
                        "reply_len": reply_len,
                        "before_cnt": dbg_before,
                        "cur_cnt": dbg_cur,
                        "page_url": dbg_url,
                        "status": final_status,
                        "error": err_msg,
                    })

    async def send_chat(self, message: str, file_path: Optional[Path], gemini_url: str = "") -> dict:
        final_res = {"ok": False, "error": "未收到回复"}
        async for ev in self.send_chat_stream(message, file_path, gemini_url):
            if ev["type"] == "done":
                final_res = {"ok": True, "reply": ev["reply"], "gemini_url": ev.get("gemini_url", "")}
            elif ev["type"] == "error":
                final_res = {"ok": False, "error": ev["error"]}
        return final_res

    async def debug_snapshot(self, url: str = "") -> dict:
        if not self.hub.is_connected():
            return {"ok": False, "error": "extension not connected"}
        target = self._chat_url(url)
        if target and target != self._chat_url(self._last_url):
            await self._goto(target)
            await asyncio.sleep(2.0)
        cur_url = await self._ensure_tab(self.default_url)
        logged_in = await self._is_logged_in()
        model_btn = await self._read_current_model()
        has_editor = bool(await self._exec("wait_for_editor", 0.1, timeout=10.0))
        resps = await self._get_responses()
        gen = await self._is_generating()
        usage_raw = await self._exec("get_usage_raw", "", timeout=10.0)
        input_info = await self._exec("inspect_input", timeout=10.0)
        return {
            "ok": True,
            "mode": "extension",
            "url": cur_url or self._last_url,
            "logged_in": logged_in,
            "last_error": self.last_error,
            "model_btn": model_btn,
            "has_editor": has_editor,
            "resp_count": len(resps),
            "last_resp_imgs": len(resps[-1]["images"]) if resps else 0,
            "is_generating": gen,
            "usage_ok": bool(isinstance(usage_raw, dict) and usage_raw.get("ok")),
            "usage_err": (usage_raw or {}).get("error", "") if isinstance(usage_raw, dict) else str(usage_raw),
            "input_info": input_info,
        }
