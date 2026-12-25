"""Local conversation addresses for the standalone Windows CLI."""
from contextlib import contextmanager
import hashlib
import json
import os
import re
import uuid


@contextmanager
def desktop_lock(root):
    """One interactive bridge per Windows profile, even across separate checkouts."""
    import msvcrt

    root.mkdir(parents=True, exist_ok=True)
    with (root / "desktop.lock").open("a+b") as handle:
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError("Cannot lock Gemini Desktop. Close other bridge instances.") from exc
        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


class Pin:
    def __init__(self, root, name, *, create):
        if not re.fullmatch(r"[\w.-]{1,100}", name):
            raise ValueError("Use 1-100 letters, digits, underscores, dots or hyphens.")
        self.key = hashlib.sha256(name.encode()).hexdigest()
        self.path = root / "sessions" / (self.key + ".json")
        self.url, self.count, self.pending = "", 0, False
        self.rollover_next = False
        self.rollover_count = 0
        self.previous_urls = []
        self.rolling_summary = ""
        self.history = []
        self.rolling_over = False
        self._rollback_state = None
        if create:
            if self.path.exists():
                raise ValueError("Session already exists. Use --session to resume.")
            return
        try:
            item = json.loads(self.path.read_text(encoding="utf-8"))
            if item["session"] != self.key or item["pending"] is not False:
                raise ValueError
            self._validate(item["url"], item["count"])
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ValueError("Missing, unreadable or pending session. Check Gemini history; "
                             "no new chat was opened.") from exc
        self.url, self.count = item["url"], item["count"]
        self.rollover_next = bool(item.get("rollover_next", False))
        self.rollover_count = int(item.get("rollover_count") or 0)
        prev = item.get("previous_urls")
        if isinstance(prev, list):
            self.previous_urls = [u for u in prev if isinstance(u, str) and u][-20:]
        rs = item.get("rolling_summary")
        if isinstance(rs, str):
            self.rolling_summary = rs[:2000]
        hist = item.get("history")
        if isinstance(hist, list):
            self.history = [
                [str(pair[0]), str(pair[1])]
                for pair in hist
                if isinstance(pair, list) and len(pair) == 2 and pair[0] in ("user", "assistant")
            ][-24:]

    def _validate(self, url, count):
        if not re.fullmatch(r"https://gemini\.google\.com/(?:u/\d+/)?app/[A-Za-z0-9_-]+(?:\?[^\s#]*)?", url):
            raise ValueError("Invalid Gemini conversation URL")
        if (self.url and self.url != url) or type(count) is not int or count < max(1, self.count):
            raise ValueError("Gemini conversation or turn count changed")

    def _write_state(self, url, count, *, pending, rollover_next):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = dict(session=self.key, url=url, count=count, pending=pending)
        if rollover_next:
            payload["rollover_next"] = True
        if self.rollover_count:
            payload["rollover_count"] = self.rollover_count
        if self.previous_urls:
            payload["previous_urls"] = self.previous_urls[-20:]
        if self.rolling_summary:
            payload["rolling_summary"] = self.rolling_summary[:2000]
        if self.history:
            payload["history"] = self.history[-24:]
        tmp = self.path.with_suffix("." + uuid.uuid4().hex + ".tmp")
        try:
            tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.path)
        finally:
            tmp.unlink(missing_ok=True)

    def mark_rollover_next(self):
        if not self.url or self.pending:
            return
        self.rollover_next = True
        self._write_state(self.url, self.count, pending=False, rollover_next=True)

    def prepare_rollover(self, carried_summary=""):
        if self.pending:
            raise ValueError("Pending session cannot roll over before obtaining a Gemini URL.")
        self._rollback_state = (
            self.url, self.count, self.pending, self.rollover_next,
            list(self.previous_urls), self.rolling_summary,
        )
        if self.url and (not self.previous_urls or self.previous_urls[-1] != self.url):
            self.previous_urls.append(self.url)
            self.previous_urls = self.previous_urls[-20:]
        if isinstance(carried_summary, str) and carried_summary.strip():
            self.rolling_summary = carried_summary.strip()[:2000]
        self.url = ""
        self.count = 0
        self.pending = False
        self.rollover_next = False
        self.rolling_over = True

    def cancel_rollover(self):
        if not self.rolling_over or self._rollback_state is None:
            return
        (
            self.url, self.count, self.pending, self.rollover_next,
            self.previous_urls, self.rolling_summary,
        ) = self._rollback_state
        self._rollback_state = None
        self.rolling_over = False

    def record_turn(self, user_text, assistant_text):
        if not self.url or self.pending:
            return
        u = str(user_text or "").strip()[:1200]
        a = str(assistant_text or "").strip()[:1600]
        if u:
            self.history.append(["user", u])
        if a:
            self.history.append(["assistant", a])
        self.history = self.history[-24:]
        self._write_state(self.url, self.count, pending=False, rollover_next=self.rollover_next)

    def reserve(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.rolling_over:
            self._write_state("", 0, pending=True, rollover_next=False)
            self.pending = True
            return
        # Exclusive creation before UI automation. Even a crash leaves a blocked name.
        with self.path.open("x", encoding="utf-8") as handle:
            json.dump({"session": self.key, "pending": True}, handle)
        self.pending = True

    def release_unused(self):
        if self.rolling_over:
            self.cancel_rollover()
            if self.url:
                self._write_state(self.url, self.count, pending=False, rollover_next=self.rollover_next)
            return
        if self.pending and not self.url:
            self.path.unlink(missing_ok=True)
            self.pending = False

    def save(self, url, count):
        if not url:
            if self.pending and not self.url:
                return  # reserve() already recorded the uncertain first submission
            raise ValueError("Cannot discard a Gemini conversation")
        self._validate(url, count)
        if self.rolling_over:
            self.rollover_count += 1
            self.rolling_over = False
            self._rollback_state = None
        self.rollover_next = False
        self._write_state(url, count, pending=False, rollover_next=False)
        self.url, self.count, self.pending = url, count, False
