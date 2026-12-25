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

    def _validate(self, url, count):
        if not re.fullmatch(r"https://gemini\.google\.com/(?:u/\d+/)?app/[A-Za-z0-9_-]+(?:\?[^\s#]*)?", url):
            raise ValueError("Invalid Gemini conversation URL")
        if (self.url and self.url != url) or type(count) is not int or count < max(1, self.count):
            raise ValueError("Gemini conversation or turn count changed")

    def reserve(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Exclusive creation before UI automation. Even a crash leaves a blocked name.
        with self.path.open("x", encoding="utf-8") as handle:
            json.dump({"session": self.key, "pending": True}, handle)
        self.pending = True

    def release_unused(self):
        if self.pending and not self.url:
            self.path.unlink()
            self.pending = False

    def save(self, url, count):
        if not url:
            if self.pending and not self.url:
                return  # reserve() already recorded the uncertain first submission
            raise ValueError("Cannot discard a Gemini conversation")
        self._validate(url, count)
        tmp = self.path.with_suffix("." + uuid.uuid4().hex + ".tmp")
        try:
            tmp.write_text(json.dumps(dict(session=self.key, url=url, count=count,
                                           pending=False)), encoding="utf-8")
            os.replace(tmp, self.path)
        finally:
            tmp.unlink(missing_ok=True)
        self.url, self.count, self.pending = url, count, False
