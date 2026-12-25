"""Drive Gemini Web (gemini.google.com) via the local Edge/Chrome MV3 extension."""
from __future__ import annotations

import os
import re
from contextlib import aclosing
from pathlib import Path
from typing import Any, AsyncGenerator, Optional

from ext_engine import ExtensionBrowserEngine
from ext_hub import DEFAULT_EXT_PORT, ExtHub, ensure_ext_token, serve_ext_hub, write_extension_config


def _same_chat_id(a: str, b: str) -> bool:
    ma = re.search(r"/app/([A-Za-z0-9_-]+)", str(a or ""))
    mb = re.search(r"/app/([A-Za-z0-9_-]+)", str(b or ""))
    return bool(ma and mb and ma.group(1) == mb.group(1))


def init_extension(state_root: Path, ext_dir: Path, port: int = DEFAULT_EXT_PORT) -> tuple[str, Path]:
    """Ensure local pairing token exists and write extension/config.js."""
    token = ensure_ext_token(state_root)
    cfg_path = write_extension_config(ext_dir, token, port=port)
    return token, cfg_path


def _release_pin(pin: Any) -> None:
    if not pin:
        return
    if hasattr(pin, "release_unused"):
        pin.release_unused()
    elif getattr(pin, "rolling_over", False) and hasattr(pin, "cancel_rollover"):
        pin.cancel_rollover()


async def send_chat_stream(
    prompt: str,
    paths: list[Path] | tuple[Path, ...] = (),
    *,
    model: str = "",
    effort: list[str] | tuple[str, ...] = (),
    gemini_url: str = "",
    tool_marker: str = "",
    pin: Any = None,
    auto_allow_connector: str = "",
    port: int = DEFAULT_EXT_PORT,
    connect_timeout: float = 15.0,
    state_root: Optional[Path] = None,
    ext_dir: Optional[Path] = None,
    engine_override: Optional[ExtensionBrowserEngine] = None,
) -> AsyncGenerator[dict[str, Any], None]:
    """Send a message through Gemini Web (Edge/Chrome extension) with Pin & MCP banner auto-allow support."""
    del tool_marker  # Web extension does not require a desktop UIA stall marker.
    if pin and (pin.pending or pin.url != gemini_url):
        yield {"type": "error", "error": "Gemini session pin changed before send; aborted without creating a new chat."}
        return
    if pin and not gemini_url:
        try:
            pin.reserve()
        except OSError:
            _release_pin(pin)
            yield {"type": "error", "error": "Could not reserve first-turn session pin; aborted."}
            return

    allow_conn = str(auto_allow_connector or "").strip().lstrip("@").strip()

    async def _run_with_engine(eng: ExtensionBrowserEngine) -> AsyncGenerator[dict[str, Any], None]:
        submitted = False
        kwargs: dict[str, Any] = {
            "model": model or None,
            "effort": tuple(effort) if effort else (),
            "auto_allow_connector": allow_conn,
        }
        if gemini_url:
            kwargs["gemini_url"] = gemini_url
        try:
            async with aclosing(eng.send_chat_stream(prompt, list(paths) if paths else None, **kwargs)) as stream:
                async for event in stream:
                    kind = event.get("type")
                    if kind == "submitted":
                        submitted = True
                        if pin and not pin.url:
                            pin.save("", 0)
                        yield event
                    elif kind == "status":
                        yield {"type": "progress", "text": event.get("text", "")}
                    elif kind == "done":
                        res_url = str(event.get("gemini_url") or "")
                        if pin and res_url and not event.get("stopped") and not event.get("partial"):
                            save_url = pin.url if (pin.url and _same_chat_id(pin.url, res_url)) else res_url
                            pin.save(save_url, (pin.count or 0) + 1)
                        yield event
                    elif kind == "error":
                        if not submitted and pin and not gemini_url:
                            _release_pin(pin)
                        yield event
                    else:
                        yield event
        except Exception:
            if not submitted and pin and not gemini_url:
                _release_pin(pin)
            raise

    if engine_override is not None:
        async for evt in _run_with_engine(engine_override):
            yield evt
        return

    root = state_root or (Path(os.environ.get("LOCALAPPDATA", ".")) / "GeminiDesktopMcpBridge")
    extension_dir = ext_dir or (Path(__file__).resolve().parent / "extension")
    token = ensure_ext_token(root)
    if not (extension_dir / "config.js").exists():
        write_extension_config(extension_dir, token, port=port)

    hub = ExtHub(token=token, port=port)
    eng = ExtensionBrowserEngine(
        hub=hub,
        role="main",
        default_url="https://gemini.google.com/app",
        upload_dir=root / "uploads",
        media_dir=root / "media",
    )
    async with serve_ext_hub(hub, port=port):
        yield {"type": "progress", "text": f"Waiting for Gemini Web browser extension on 127.0.0.1:{port}..."}
        connected = await hub.wait_connected(timeout_s=connect_timeout)
        if not connected:
            if pin and not gemini_url:
                _release_pin(pin)
            yield {
                "type": "error",
                "error": (
                    f"Browser extension did not connect on http://127.0.0.1:{port} within {int(connect_timeout)}s. "
                    "Make sure Edge/Chrome is open with the 'Gemini Web MCP Bridge' unpacked extension loaded "
                    "(run `python bridge.py --init-ext` to generate extension/config.js)."
                ),
            }
            return
        async for evt in _run_with_engine(eng):
            yield evt
