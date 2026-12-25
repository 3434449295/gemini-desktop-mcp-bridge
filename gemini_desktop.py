"""Serialize DSH requests in the installed Gemini app, separate from website slots."""
import asyncio
import json
import re
from datetime import datetime, timedelta
import os
from pathlib import Path
from time import monotonic
import subprocess
from contextlib import aclosing

SCRIPT = Path(__file__).with_suffix(".ps1")
# Local editor safety budget, not a provider context-window claim.
MAX_EDITOR_CHARS = 96_000
_lock = asyncio.Lock()
_current = ("", 0)
MODELS = {
    "gemini-web-helium": ("Gemini Web · Helium", "Helium"),
    "gemini-web-350944beae7d": ("Gemini Web · 氦", "氦"),
    "gemini-web-36147b7e34df": ("Gemini Web · 自動", "自動"),
    "gemini-web-carbon": ("Gemini Web · Carbon", "Carbon"),
}


async def _worker(request):
    exe = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    proc = await asyncio.create_subprocess_exec(
        str(exe), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned",
        "-File", str(SCRIPT), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, limit=8*1024*1024, creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        proc.stdin.write((json.dumps(request, ensure_ascii=False) + "\n").encode())
        await proc.stdin.drain()
        proc.stdin.close()
        while line := await proc.stdout.readline():
            yield json.loads(line)
    finally:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        await proc.wait()


async def _metadata(action):
    if _lock.locked():
        return {"ok": False, "error": "Gemini desktop busy"}
    async with _lock:
        try:
            async with asyncio.timeout(15 if action == "usage" else 5), aclosing(_worker({"action": action})) as stream:
                async for event in stream:
                    if event.get("type") == action:
                        return json.loads(event["text"])
        except Exception as exc:
            print("Desktop metadata unavailable:", type(exc).__name__, flush=True)
    return {"ok": False, "error": "Gemini desktop metadata unavailable"}


UPSTREAM_ERROR = "Gemini 桌面版返回 I seem to be encountering an error.，本次未派发工具、未自动重发。"


async def confirm_late_failure(prompt, marker):
    if _lock.locked() or not marker or not prompt:
        return False
    req = {"action": "check-failure", "toolMarker": marker, "prompt": prompt}
    async with _lock:
        try:
            async with asyncio.timeout(10), aclosing(_worker(req)) as stream:
                async for event in stream:
                    if event.get("type") == "check-failure" and event.get("text") == "confirmed":
                        return True
        except Exception as exc:
            print("DSH desktop late check unavailable:", type(exc).__name__, flush=True)
    return False


async def list_models():
    return await _metadata("menu")


def _reset_time(row, now):
    match = re.search(r"(?:重設時間|重置时间)\s*[:：]\s*(?:(\d{1,2})月(\d{1,2})日)?\s*(上午|下午)?\s*(\d{1,2}):(\d{2})", row)
    if not match:
        return None
    month, day, period, hour, minute = match.groups()
    hour = int(hour)
    if period:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if period == "下午" else 0)
    try:
        when = now.replace(hour=hour, minute=int(minute), second=0, microsecond=0)
        if month:
            return when.replace(month=int(month), day=int(day)).strftime("%m-%d %H:%M")
        if when < now.replace(second=0, microsecond=0):
            when += timedelta(days=1)
        return when.strftime("%m-%d %H:%M")
    except ValueError:
        return None


def _parse_usage(data, now):
    unavailable = {"ok": False, "error": "Gemini desktop usage unavailable"}
    result = {}
    for row in data.get("rows", []):
        if not isinstance(row, str):
            continue
        if re.match(r"^(目前用量|当前用量|当前使用量|Current usage)", row, re.I):
            key = "current_5h"
        elif re.match(r"^(每週上限|每周上限|Weekly limit)", row, re.I):
            key = "weekly"
        else:
            continue
        values = re.findall(r"已使用\s*(\d{1,3})\s*[%％]|(?<![\d.])(\d{1,3})\s*%\s*used\b", row, re.I)
        if key in result or len(values) != 1:
            return unavailable
        pct = int("".join(values[0]))
        if pct > 100:
            return unavailable
        result[key] = {"used_pct": pct, "reset_at": _reset_time(row, now)}
    if len(result) != 2:
        return unavailable
    if data.get("tier") in ("PRO", "PLUS", "ULTRA", "FREE"):
        result["tier"] = data["tier"]
    return {"ok": True, **result}


async def get_usage():
    # A disconnected caller must not abort the worker halfway back from /usage.
    data = await asyncio.shield(_metadata("usage"))
    if not data.get("rows"):
        return data if data.get("ok") is False else {"ok": False}
    return _parse_usage(data, datetime.now())


# Only relay fixed activity labels, never arbitrary UI text or prompt fragments.
_ACTIVITY = {
    "connect": "正在连接 Gemini 桌面版",
    "new": "正在新建对话",
    "thread": "正在核对当前对话",
    "upload": "正在上传图片",
    "verify": "正在写入并校验消息",
    "waiting": "正在等待发送按钮就绪",
    "sent": "已发送，正在等待 Gemini 回复",
    "search": "正在搜索网页",
    "reload": "正在重新读取当前对话",
    "receiving": "正在接收 Gemini 回复",
}


async def send_chat_stream(prompt, paths, *, model, effort, gemini_url="", tool_marker="", pin=None, auto_allow_connector=""):
    """Queue concurrent callers, and only retry stale threads before submission."""
    global _current
    if len(prompt) > MAX_EDITOR_CHARS:
        yield {"type": "error", "error": "Gemini 桌面输入过长，请缩短消息或附件内容；未写入输入框"}
        return
    label, url = model, gemini_url
    if _lock.locked():
        yield {"type": "progress", "text": "正在排队等待 Gemini 桌面版空闲"}
    async with _lock:
        if pin and (pin.pending or pin.url != url):
            yield {"type": "error", "error": "Gemini 会话绑定已变化，未发送，未新建。"}
            return
        if not pin and url and url != _current[0]:
            yield {"type": "error", "error": "Desktop thread changed"}
            return
        req = dict(progress=True, snapshotProgress=True, watchPreview=True, toolMarker=tool_marker, prompt=prompt, model=label, effort=effort[-1].lower() if effort else "",
                   pinned=bool(pin), url=url, count=pin.count if pin else (_current[1] if url else 0), paths=[str(p) for p in paths or ()],
                   autoAllowConnector=auto_allow_connector or "")
        if pin and not url:
            try:
                pin.reserve()
            except OSError:
                if getattr(pin, "rolling_over", False):
                    pin.release_unused()
                yield {"type": "error", "error": "无法确认首次会话，未发送，未新建。"}
                return
        submitted = False
        acknowledged = False
        next_notice = 120
        latest = ""
        try:
            async with aclosing(_worker(req)) as source:
                async for event in source:
                    kind, text = event["type"], event.get("text", "")
                    if kind == "bound" and pin and submitted:
                        pin.save(text, event["count"])
                        continue
                    if kind == "preview":
                        # Verified in the current UI on each renewal, not a cached SSE label.
                        if acknowledged:
                            yield {"type": "generating"}
                            # Internal renewals don't reset DSH's 660s stream watchdog.
                            # Publish only fresh, verified activity; never replay UI text.
                            elapsed = int(monotonic() - sent_at)
                            if elapsed >= next_notice:
                                next_notice = elapsed + 120
                                yield {"type": "progress", "text": f"Gemini 仍在处理，已等待 {elapsed} 秒"}
                        continue
                    if kind == "progress":
                        if submitted and text == "sent" and not acknowledged:
                            sent_at = monotonic()
                            acknowledged = True
                        if text in _ACTIVITY:
                            yield {"type": "progress", "text": _ACTIVITY[text]}
                        continue
                    if kind == "unavailable" and not submitted:
                        if pin and not url:
                            # The UI explicitly confirmed that no message was sent.
                            pin.release_unused()
                        print("DSH desktop unavailable before submit:", text, flush=True)
                        detail = {"loading": "页面未就绪，请检查桌面版加载状态及网络", "consent": "请先在桌面窗口处理首次文件上传政策提示", "busy": "窗口忙或有未发送的草稿", "thread": "无法核对原对话，请在 Gemini 打开原对话后重试；未新建对话",
                                  "connect": "未启动或未登录", "model": "没有可用的指定模型",
                                  "effort": "无法选择思考程度", "upload": "无法添加图片",
                                  "new": "无法新建对话", "editor": "输入框状态已变化"}
                        yield {"type": "error", "error": "Gemini 桌面版：" + detail.get(text, "不可用") + "；未转网页"}
                        return
                    if kind == "submitted":
                        submitted = True
                        if pin and not pin.url:
                            pin.save("", 0)
                        _current = ("", 0)
                        print("DSH desktop submitted:", label or "current", "images:", len(req["paths"]), flush=True)
                        yield {"type": "submitted"}
                    elif kind == "snapshot" and submitted:
                        # Only changed minimized snapshots count as progress. Never expose
                        # a draft to the streaming prefix heuristic before verified done.
                        if text and text != latest:
                            latest = text
                            yield {"type": "generating"}
                    elif kind == "blocks":
                        if submitted:
                            yield {"type": "blocks", "text": text}
                    elif kind == "chunk" and submitted:
                        latest = text
                        yield {"type": "chunk", "text": text}
                    elif kind == "done" and submitted and latest:
                        if pin:
                            pin.save(text, event["count"])
                        _current = (text, event["count"])
                        print("DSH desktop complete; turn:", event["count"], flush=True)
                        yield {"type": "done", "reply": latest, "gemini_url": text}
                        return
                    elif kind == "error" and submitted and text == "upstream-error":
                        print("DSH desktop: confirmed Gemini error reply", flush=True)
                        yield {"type": "error", "upstream_failure": True,
                               "error": UPSTREAM_ERROR}
                        return
                    elif kind == "error" and submitted and text == "lost-turn":
                        print("DSH desktop: confirmed turn disappeared after completion", flush=True)
                        yield {"type": "error", "error": "Gemini 已结束本轮，桌面窗口已回到空白新对话，未能读到回复。请先查看 Gemini 历史记录；未自动重发。"}
                        return
                    elif kind == "error" and submitted and text == "empty-turn":
                        print("DSH desktop: Gemini ended the turn without an answer", flush=True)
                        yield {"type": "error", "error": "Gemini 已结束这一轮，但没有给出任何回答，也没有保存对话；未自动重发。可稍后重试。"}
                        return
                    elif kind == "error" and submitted and text == "blank-turn":
                        print("DSH desktop: Gemini finished but the window shows no answer", flush=True)
                        yield {"type": "error", "error": "Gemini 已结束这一轮，但窗口里没有显示回答；未自动重发。可在 Gemini 里重新打开该对话查看，或稍后重试。"}
                        return
                    elif kind == "error" and submitted and text == "stalled-tool":
                        yield {"type": "error", "stalled_tool": True,
                               "error": "Gemini 桌面版工具调用停滞，已请求停止生成，未自动重发；请查看原对话。"}
                        return
                    elif kind == "error" and not submitted and text in ("verify", "editor"):
                        if pin and not url and getattr(pin, "rolling_over", False):
                            pin.release_unused()
                        print("DSH desktop pre-submit check failed:", text, flush=True)
                        yield {"type": "submitted", "not_sent": True}  # Block fallback after a draft write, not a later user retry.
                        yield {"type": "error", "error": "Gemini 桌面输入校验失败，未自动重发；请检查输入框"}
                        return
                    else:
                        raise RuntimeError("Desktop interaction failed")
        except Exception as exc:
            print("DSH desktop stopped:", type(exc).__name__, flush=True)
        # The helper could have lost its pipe after pressing Send.
        if not submitted:
            yield {"type": "submitted"}
        yield {"type": "error", "error": "Gemini 桌面交互中断，请查看桌面窗口；未自动重发"}
