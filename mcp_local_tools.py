"""Local workspace tools for Gemini's native Custom MCP Connector.

Read-only tools (list_dir, glob_files, grep_text, read_file) are enabled by default.
write_file / edit_file and run_pwsh are opt-in via ServerConfig flags.
"""
from __future__ import annotations

import fnmatch
import os
import re
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SKIP_DIRS = frozenset({
    ".git", "node_modules", "venv", ".venv", "__pycache__", ".dart_tool",
    "build", ".gradle", "dist", ".next", "target", ".mypy_cache", ".pytest_cache",
})

BLOCKED_PATH_PARTS = frozenset({
    ".ssh", ".gnupg", ".aws", ".kube", "cookies", "login data", "local state",
})

BLOCKED_FILENAMES = frozenset({
    ".env", "id_rsa", "id_ed25519", "credentials.json", "token.json",
    "secrets.json", "mcp-oauth.json", ".mcp-oauth.json", "netrc", "_netrc",
})

BLOCKED_SUFFIXES = frozenset({
    ".pem", ".key", ".pfx", ".p12", ".jks", ".keystore", ".kdbx",
})

MAX_READ_LINES = 400
MAX_READ_BYTES = 32 * 1024
MAX_GREP_FILE_BYTES = 1024 * 1024
MAX_WRITE_BYTES = 512 * 1024
MAX_CMD_OUTPUT_BYTES = 32 * 1024
_BLOCKED_CMD_PATTERNS = (
    "mcp-oauth.json",
    "format-volume",
    "stop-computer",
    "restart-computer",
)


@dataclass(frozen=True)
class ToolPolicy:
    roots: tuple[Path, ...]
    enable_write: bool = False
    enable_pwsh: bool = False


def normalize_roots(roots: tuple[Path, ...] | list[Path] | None) -> tuple[Path, ...]:
    src = list(roots) if roots else [Path.cwd()]
    out = []
    for p in src:
        try:
            out.append(Path(p).resolve())
        except OSError:
            pass
    return tuple(out)


def is_sensitive_path(resolved: Path) -> bool:
    name_low = resolved.name.lower()
    if name_low in BLOCKED_FILENAMES or name_low.startswith(".env."):
        return True
    if name_low.endswith(("-key", ".key", "api-key")) or "secret" in name_low and name_low.startswith("."):
        return True
    if resolved.suffix.lower() in BLOCKED_SUFFIXES:
        return True
    parts_low = {part.lower() for part in resolved.parts}
    if parts_low & BLOCKED_PATH_PARTS:
        return True
    if any("mcp-oauth" in part for part in parts_low):
        return True
    return False


def resolve_allowed_path(raw_path: str, *, roots: tuple[Path, ...], allow_empty: bool = False) -> Path:
    allowed = normalize_roots(roots)
    if not raw_path or not raw_path.strip():
        if allow_empty and allowed:
            return allowed[0]
        raise ValueError("Path is required.")
    candidate = Path(raw_path.strip())
    if not candidate.is_absolute():
        if not allowed:
            raise ValueError("No allowed roots configured.")
        candidate = allowed[0] / candidate
    resolved = candidate.resolve()
    if is_sensitive_path(resolved):
        raise PermissionError(f"Access denied for sensitive path: {resolved.name}")
    for root in allowed:
        try:
            resolved.relative_to(root)
            return resolved
        except ValueError:
            continue
    roots_str = ", ".join(str(r) for r in allowed)
    raise PermissionError(f"Path outside allowed roots ({roots_str}): {resolved}")


def _read_text_safe(path: Path) -> str:
    raw = path.read_bytes()
    if b"\x00" in raw[:4096]:
        raise ValueError(f"Binary file cannot be read as text: {path}")
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _has_utf8_bom(path: Path) -> bool:
    try:
        return path.exists() and path.read_bytes()[:3] == b"\xef\xbb\xbf"
    except OSError:
        return False


def _atomic_write_text(path: Path, text: str, *, preserve_bom: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    enc = "utf-8-sig" if preserve_bom else "utf-8"
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    tmp.write_bytes(text.encode(enc))
    os.replace(tmp, path)


def tool_list_dir(args: dict[str, Any], policy: ToolPolicy) -> str:
    raw = str(args.get("path") or "").strip()
    max_entries = max(1, min(int(args.get("max_entries", 100)), 200))
    if not raw:
        lines = ["Allowed workspace roots:"]
        for r in normalize_roots(policy.roots):
            lines.append(f"  [dir] {r} ({'exists' if r.exists() else 'missing'})")
        return "\n".join(lines)
    target = resolve_allowed_path(raw, roots=policy.roots)
    if not target.exists():
        raise FileNotFoundError(f"Directory not found: {target}")
    if not target.is_dir():
        raise NotADirectoryError(f"Not a directory: {target}")
    entries = []
    for child in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
        try:
            res = child.resolve()
        except OSError:
            continue
        if is_sensitive_path(res):
            continue
        if child.is_dir():
            entries.append(f"[dir]  {child.name}/")
        else:
            try:
                size = child.stat().st_size
            except OSError:
                size = 0
            entries.append(f"[file] {child.name} ({size} B)")
        if len(entries) >= max_entries:
            entries.append(f"... (truncated at {max_entries} entries)")
            break
    return f"Directory: {target} ({len(entries)} shown)\n" + ("\n".join(entries) if entries else "(empty)")


def tool_glob_files(args: dict[str, Any], policy: ToolPolicy) -> str:
    pattern = str(args.get("pattern") or "").strip()
    if not pattern:
        raise ValueError("pattern is required (e.g. '*.py' or '**/*.md').")
    root = resolve_allowed_path(str(args.get("root") or ""), roots=policy.roots, allow_empty=True)
    if not root.is_dir():
        raise NotADirectoryError(f"Root is not a directory: {root}")
    max_results = max(1, min(int(args.get("max_results", 100)), 200))
    matches: list[str] = []
    pat_norm = pattern.replace("\\", "/")
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and d.lower() not in BLOCKED_PATH_PARTS)
        base = Path(dirpath)
        for fname in sorted(filenames):
            try:
                res = (base / fname).resolve()
                rel = res.relative_to(root).as_posix()
            except (OSError, ValueError):
                continue
            if is_sensitive_path(res):
                continue
            if fnmatch.fnmatch(rel, pat_norm) or ("/" not in pat_norm and fnmatch.fnmatch(fname, pat_norm)):
                matches.append(str(res))
                if len(matches) >= max_results:
                    return "\n".join(matches) + f"\n... (truncated at {max_results} matches)"
    return "\n".join(matches) if matches else f"No files matched '{pattern}' under {root}"


def tool_grep_text(args: dict[str, Any], policy: ToolPolicy) -> str:
    query = str(args.get("query") or "")
    if not query:
        raise ValueError("query is required.")
    target = resolve_allowed_path(str(args.get("path") or ""), roots=policy.roots, allow_empty=True)
    file_glob = str(args.get("glob") or "").strip().replace("\\", "/")
    use_regex = bool(args.get("regex", False))
    ignore_case = bool(args.get("ignore_case", True))
    max_matches = max(1, min(int(args.get("max_matches", 50)), 100))
    flags = re.IGNORECASE if ignore_case else 0
    try:
        rx = re.compile(query if use_regex else re.escape(query), flags)
    except re.error as exc:
        raise ValueError(f"Invalid regex: {exc}") from exc

    files: list[Path] = []
    if target.is_file():
        files = [target]
    elif target.is_dir():
        for dirpath, dirnames, filenames in os.walk(target):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and d.lower() not in BLOCKED_PATH_PARTS)
            base = Path(dirpath)
            for fname in sorted(filenames):
                if file_glob and not fnmatch.fnmatch(fname, file_glob):
                    continue
                files.append(base / fname)
    else:
        raise FileNotFoundError(f"Path not found: {target}")

    hits: list[str] = []
    for fpath in files:
        try:
            res = fpath.resolve()
            if is_sensitive_path(res) or res.stat().st_size > MAX_GREP_FILE_BYTES:
                continue
            text = _read_text_safe(res)
        except Exception:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            if rx.search(line):
                hits.append(f"{res}:{lineno}: {line.strip()[:220]}")
                if len(hits) >= max_matches:
                    return "\n".join(hits) + f"\n... (truncated at {max_matches} matches)"
    return "\n".join(hits) if hits else f"No matches for '{query}' in {target}"


def tool_read_file(args: dict[str, Any], policy: ToolPolicy) -> str:
    target = resolve_allowed_path(str(args.get("path") or ""), roots=policy.roots)
    if not target.exists():
        raise FileNotFoundError(f"File not found: {target}")
    if not target.is_file():
        raise IsADirectoryError(f"Path is a directory, use list_dir: {target}")
    start_line = max(1, int(args.get("start_line", 1)))
    end_line = int(args.get("end_line", start_line + 199))
    if end_line < start_line:
        end_line = start_line
    if end_line - start_line + 1 > MAX_READ_LINES:
        end_line = start_line + MAX_READ_LINES - 1

    all_lines = _read_text_safe(target).splitlines()
    total = len(all_lines)
    out_lines: list[str] = [f"File: {target} (lines {start_line}-{min(end_line, total)} of {total})"]
    used_bytes = len(out_lines[0].encode("utf-8"))
    for idx, content in enumerate(all_lines[start_line - 1 : end_line], start_line):
        row = f"{idx}: {content}"
        b = len(row.encode("utf-8")) + 1
        if used_bytes + b > MAX_READ_BYTES:
            out_lines.append(f"... (byte limit {MAX_READ_BYTES} B reached at line {idx}; pass start_line={idx} to continue)")
            break
        out_lines.append(row)
        used_bytes += b
    return "\n".join(out_lines)


def tool_write_file(args: dict[str, Any], policy: ToolPolicy) -> str:
    if not policy.enable_write:
        raise PermissionError("write_file is disabled (start server with --enable-write).")
    target = resolve_allowed_path(str(args.get("path") or ""), roots=policy.roots)
    content = args.get("content")
    if not isinstance(content, str):
        raise ValueError("content must be a string.")
    if len(content.encode("utf-8")) > MAX_WRITE_BYTES:
        raise ValueError(f"content exceeds limit ({MAX_WRITE_BYTES} bytes).")
    overwrite = bool(args.get("overwrite", False))
    append = bool(args.get("append", False))
    if overwrite and append:
        raise ValueError("overwrite and append cannot both be true.")
    if target.exists():
        if target.is_dir():
            raise IsADirectoryError(f"Path is a directory: {target}")
        if not overwrite and not append:
            raise FileExistsError(f"File already exists (pass overwrite=true or append=true): {target}")
        had_bom = _has_utf8_bom(target)
        if append:
            _atomic_write_text(target, _read_text_safe(target) + content, preserve_bom=had_bom)
            return f"Appended {len(content)} chars to {target}"
        _atomic_write_text(target, content, preserve_bom=had_bom)
        return f"Overwrote {target} ({len(content)} chars, {len(content.splitlines())} lines)"
    use_bom = target.suffix.lower() == ".ps1" and any(ord(ch) > 127 for ch in content)
    _atomic_write_text(target, content, preserve_bom=use_bom)
    return f"Created {target} ({len(content)} chars, {len(content.splitlines())} lines)"


def tool_edit_file(args: dict[str, Any], policy: ToolPolicy) -> str:
    if not policy.enable_write:
        raise PermissionError("edit_file is disabled (start server with --enable-write).")
    target_path = resolve_allowed_path(str(args.get("path") or ""), roots=policy.roots)
    if not target_path.exists():
        raise FileNotFoundError(f"File not found: {target_path}")
    if not target_path.is_file():
        raise IsADirectoryError(f"Path is a directory: {target_path}")
    old_str = args.get("target")
    new_str = args.get("replacement")
    if not isinstance(old_str, str) or not old_str:
        raise ValueError("target must be a non-empty string.")
    if not isinstance(new_str, str):
        raise ValueError("replacement must be a string.")
    replace_all = bool(args.get("replace_all", False))
    had_bom = _has_utf8_bom(target_path)
    text = _read_text_safe(target_path)
    count = text.count(old_str)
    if count == 0:
        raise ValueError("target text not found in file.")
    if count > 1 and not replace_all:
        raise ValueError(f"target matched {count} times; pass more context or set replace_all=true.")
    updated = text.replace(old_str, new_str) if replace_all else text.replace(old_str, new_str, 1)
    _atomic_write_text(target_path, updated, preserve_bom=had_bom)
    return f"Edited {target_path}: replaced {count if replace_all else 1} occurrence(s)."


def tool_run_pwsh(args: dict[str, Any], policy: ToolPolicy) -> str:
    if not policy.enable_pwsh:
        raise PermissionError("run_pwsh is disabled (start server with --enable-pwsh).")
    command = str(args.get("command") or "").strip()
    if not command:
        raise ValueError("command is required.")
    low = command.lower()
    for blocked in _BLOCKED_CMD_PATTERNS:
        if blocked in low:
            raise PermissionError(f"Command blocked by safety policy: {blocked}")
    cwd = resolve_allowed_path(str(args.get("cwd") or ""), roots=policy.roots, allow_empty=True)
    if not cwd.is_dir():
        raise NotADirectoryError(f"cwd is not a directory: {cwd}")
    timeout_sec = max(1, min(int(args.get("timeout_sec", 60)), 120))
    ps_exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    wrapped = "[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); " + command
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            [ps_exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", wrapped],
            cwd=str(cwd), capture_output=True, timeout=timeout_sec, creationflags=flags,
        )
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError(f"PowerShell command timed out after {timeout_sec}s") from exc
    out = (proc.stdout or b"").decode("utf-8", errors="replace")
    err = (proc.stderr or b"").decode("utf-8", errors="replace")
    combined = out
    if err.strip():
        combined = (combined.rstrip("\n") + "\n[stderr]\n" + err) if combined.strip() else ("[stderr]\n" + err)
    raw_bytes = combined.encode("utf-8")
    if len(raw_bytes) > MAX_CMD_OUTPUT_BYTES:
        combined = raw_bytes[:MAX_CMD_OUTPUT_BYTES].decode("utf-8", errors="ignore") + f"\n... (truncated at {MAX_CMD_OUTPUT_BYTES} B)"
    return f"ExitCode: {proc.returncode}\nCWD: {cwd}\n{combined.strip() or '(no output)'}"


_READONLY_SPECS: list[dict[str, Any]] = [
    {
        "name": "list_dir",
        "description": "List files and subdirectories in an allowed local directory (or list allowed roots when path is empty). Read-only.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Absolute or workspace-relative directory path. Omit to list allowed roots."},
                "max_entries": {"type": "integer", "description": "Maximum entries to return (1-200, default 100)."},
            },
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    },
    {
        "name": "glob_files",
        "description": "Find local files matching a glob pattern (e.g. '*.py', '**/*.md') under an allowed root directory. Read-only.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "Glob pattern such as '*.py' or '**/*.md'."},
                "root": {"type": "string", "description": "Optional directory to search under (defaults to first allowed root)."},
                "max_results": {"type": "integer", "description": "Maximum results (1-200, default 100)."},
            },
            "required": ["pattern"],
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    },
    {
        "name": "grep_text",
        "description": "Search text or regex inside local files under an allowed path. Read-only.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Literal text or regular expression to search for."},
                "path": {"type": "string", "description": "Optional file or directory path."},
                "glob": {"type": "string", "description": "Optional filename filter like '*.py' or '*.md'."},
                "regex": {"type": "boolean", "description": "Treat query as regex (default false)."},
                "ignore_case": {"type": "boolean", "description": "Case-insensitive search (default true)."},
                "max_matches": {"type": "integer", "description": "Maximum matching lines (1-100, default 50)."},
            },
            "required": ["query"],
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    },
    {
        "name": "read_file",
        "description": "Read a range of lines from a local text file (up to 400 lines / 32 KB per call). Read-only.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Absolute or workspace-relative file path."},
                "start_line": {"type": "integer", "description": "1-based start line (default 1)."},
                "end_line": {"type": "integer", "description": "1-based inclusive end line (default start_line + 199)."},
            },
            "required": ["path"],
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    },
]

_WRITE_SPECS: list[dict[str, Any]] = [
    {
        "name": "write_file",
        "description": "Create, overwrite, or append a UTF-8 text file inside an allowed local directory.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Absolute or workspace-relative file path."},
                "content": {"type": "string", "description": "Full text content to write or append."},
                "overwrite": {"type": "boolean", "description": "Set true to overwrite an existing file (default false)."},
                "append": {"type": "boolean", "description": "Set true to append to an existing file (default false)."},
            },
            "required": ["path", "content"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
    },
    {
        "name": "edit_file",
        "description": "Replace exact target text inside an existing local text file inside an allowed directory.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Absolute or workspace-relative file path."},
                "target": {"type": "string", "description": "Exact existing text to replace."},
                "replacement": {"type": "string", "description": "Replacement text (empty string to delete)."},
                "replace_all": {"type": "boolean", "description": "Replace all occurrences (default false)."},
            },
            "required": ["path", "target", "replacement"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
    },
]

_PWSH_SPECS: list[dict[str, Any]] = [
    {
        "name": "run_pwsh",
        "description": "Run a Windows PowerShell 5.1 command in an allowed local working directory (timeout up to 120s).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "PowerShell 5.1 command to execute."},
                "cwd": {"type": "string", "description": "Optional working directory inside allowed roots."},
                "timeout_sec": {"type": "integer", "description": "Timeout in seconds (1-120, default 60)."},
            },
            "required": ["command"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": False, "openWorldHint": True},
    },
]

_HANDLERS = {
    "list_dir": tool_list_dir,
    "glob_files": tool_glob_files,
    "grep_text": tool_grep_text,
    "read_file": tool_read_file,
    "write_file": tool_write_file,
    "edit_file": tool_edit_file,
    "run_pwsh": tool_run_pwsh,
}


def tool_specs(policy: ToolPolicy) -> list[dict[str, Any]]:
    specs = list(_READONLY_SPECS)
    if policy.enable_write:
        specs.extend(_WRITE_SPECS)
    if policy.enable_pwsh:
        specs.extend(_PWSH_SPECS)
    return specs


def call_tool(name: str, arguments: dict[str, Any] | None, policy: ToolPolicy) -> tuple[str, bool]:
    handler = _HANDLERS.get(name)
    if handler is None:
        return f"Unknown tool: {name}", True
    try:
        return handler(arguments or {}, policy), False
    except Exception as exc:
        return f"Error ({type(exc).__name__}): {exc}", True
