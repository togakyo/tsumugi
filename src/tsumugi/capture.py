"""Hook entry point.

Copilot (CLI, VS Code Copilot harness) and VS Code's Local harness run
``python -m tsumugi capture --event <Name>`` with the event payload as JSON on
stdin. This module must be fast, must never block the agent and must never
print anything except an empty result, so every failure is swallowed and logged.
"""
from __future__ import annotations

import fcntl
import json
import os
import sys
import time
import traceback
from pathlib import Path
from typing import Any

from . import paths
from .config import load_config
from .normalize import normalize_hook
from .redact import NOT_SECRET_KINDS, Redactor


def _truncate(text: str, limit: int) -> str:
    if limit <= 0 or len(text) <= limit:
        return text
    return text[:limit] + f"…[+{len(text) - limit} chars]"


_KEEP = ("file_path", "filePath", "path", "filename", "target_file", "file", "notebook_path", "workdir")


def _shorten(value: Any, size: int) -> Any:
    if isinstance(value, dict):
        return {k: v if k in _KEEP and isinstance(v, str) else _shorten(v, size) for k, v in value.items()}
    if isinstance(value, list):
        return [_shorten(v, size) for v in value]
    return _truncate(value, size) if isinstance(value, str) else value


def _compact_input(text: str, limit: int) -> str:
    """Shorten long values instead of cutting the JSON, so the file name after a long body survives."""
    if limit < 600 or len(text) <= limit:
        return _truncate(text, limit)
    try:
        data = json.loads(text)
    except ValueError:
        return _truncate(text, limit)
    if isinstance(data, dict):
        for size in (limit - 200, limit // 2, limit // 3, 300):
            result = json.dumps(_shorten(data, size), ensure_ascii=False)
            # Imports read a log again. The part that identifies an event (store.dedupe_key) must not change.
            if len(result) <= limit and result[:300] == text[:300]:
                return result
    return _truncate(text, limit)


def sanitize(event: dict[str, Any], cfg: dict[str, Any], redactor: Redactor) -> dict[str, Any]:
    ccfg = cfg.get("collect", {})
    text_limit = int(ccfg.get("max_text_chars", 2000))
    tool_limit = int(ccfg.get("max_tool_chars", 1200))
    mode = str(ccfg.get("store_tool_results", "truncated"))
    hits = secrets = 0
    for key, limit in (("text", text_limit), ("tool_input", tool_limit), ("tool_result", tool_limit)):
        value = str(event.get(key) or "")
        if key == "tool_result":
            if mode == "none":
                value = ""
            elif mode == "metadata":
                value = f"[{len(value)} chars]" if value else ""
        value, kinds = redactor.redact_kinds(value)
        hits += sum(kinds.values())
        secrets += sum(n for name, n in kinds.items() if name not in NOT_SECRET_KINDS)
        event[key] = _compact_input(value, limit) if key == "tool_input" else _truncate(value, limit)
    if hits:
        event.setdefault("extra", {}).update(redactions=hits, secrets=secrets)
    return event


def append_inbox(lines: list[str]) -> None:
    if not lines:
        return
    path = paths.inbox_dir() / (time.strftime("%Y%m%d") + ".jsonl")
    with open(path, "a", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            fh.write("\n".join(lines) + "\n")
            fh.flush()
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def log_error(message: str) -> None:
    try:
        with open(paths.error_log_path(), "a", encoding="utf-8") as fh:
            fh.write(time.strftime("%Y-%m-%d %H:%M:%S ") + message[-4000:] + "\n")
    except OSError:
        pass


def capture(event_name: str, raw: str, cwd_fallback: str | None = None) -> int:
    """Normalize, redact and append one hook payload. Returns number of events written."""
    try:
        payload: Any = json.loads(raw) if raw.strip() else {}
    except ValueError:
        head = Redactor().redact(raw[:60])[0]
        log_error(f"capture({event_name}): JSONではない入力を無視しました（先頭: {head!r}）")
        return 0
    if not isinstance(payload, dict):
        payload = {"value": payload}
    registry = paths.load_registry()
    cwd = str(payload.get("cwd") or cwd_fallback or os.getcwd())
    repo = paths.repo_for_cwd(cwd, registry)
    cfg = load_config(Path(repo) if repo else None)
    if not repo and not cfg.get("collect", {}).get("capture_unregistered", False):
        return 0
    redactor = Redactor(cfg)
    lines = []
    for event in normalize_hook(event_name, payload):
        event["repo"] = repo
        event["cwd"] = event.get("cwd") or cwd
        sanitize(event, cfg, redactor)
        lines.append(json.dumps(event, ensure_ascii=False))
    append_inbox(lines)
    return len(lines)


def capture_main(event_name: str) -> int:
    try:
        raw = sys.stdin.read() if not sys.stdin.isatty() else ""
        capture(event_name, raw)
    except Exception:  # noqa: BLE001 - a hook must never fail the agent
        log_error(f"capture({event_name}) failed:\n{traceback.format_exc()}")
    return 0
