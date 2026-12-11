"""Best-effort readers for transcripts and exported chats.

Transcript formats (Copilot CLI ``events.jsonl``, VS Code transcripts, chat
exports) are not stable APIs, so everything here is tolerant: unknown shapes are
skipped instead of raising.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any, Iterator

from .normalize import parse_ts, to_text


def _content_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts = []
        for item in value:
            if isinstance(item, dict):
                parts.append(to_text(item.get("text") or item.get("value") or item.get("content") or ""))
            elif isinstance(item, str):
                parts.append(item)
        return "\n".join(p for p in parts if p)
    if isinstance(value, dict):
        return to_text(value.get("text") or value.get("content") or value.get("value") or "")
    return ""


def classify_record(obj: dict[str, Any]) -> tuple[str, str] | None:
    """Return (role, text) for a transcript record, or None if it is not a message."""
    kind = str(obj.get("type") or obj.get("event") or obj.get("kind") or "").lower()
    data = obj.get("data") if isinstance(obj.get("data"), dict) else obj
    role = str(data.get("role") or obj.get("role") or "").lower()
    if not role:
        if "user" in kind:
            role = "user"
        elif any(word in kind for word in ("assistant", "agent.message", "model", "response")):
            role = "assistant"
    if role not in ("user", "assistant"):
        return None
    message = data.get("message")
    text = _content_text(data.get("content")) or _content_text(data.get("text")) or _content_text(message)
    if not text and isinstance(message, dict):
        text = _content_text(message.get("content"))
    text = text.strip()
    return (role, text) if text else None


def iter_records(path: Path) -> Iterator[dict[str, Any]]:
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return
    stripped = raw.lstrip()
    if stripped.startswith("---"):  # optional YAML header used by some versions
        end = stripped.find("\n---", 3)
        if end != -1:
            stripped = stripped[end + 4:]
    if stripped.startswith("[") or (stripped.startswith("{") and "\n{" not in stripped.strip()):
        try:
            data = json.loads(stripped)
        except ValueError:
            data = None
        if isinstance(data, list):
            yield from (d for d in data if isinstance(d, dict))
            return
        if isinstance(data, dict):
            yield from _iter_export(data)
            return
    for line in stripped.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            yield obj


def _iter_export(data: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """VS Code 'Chat: Export Session' style: {requests: [{message, response}]}."""
    requests = data.get("requests")
    if isinstance(requests, list):
        for req in requests:
            if not isinstance(req, dict):
                continue
            msg = req.get("message")
            text = msg.get("text") if isinstance(msg, dict) else msg
            ts = req.get("timestamp")
            if text:
                yield {"role": "user", "content": to_text(text), "timestamp": ts}
            response = req.get("response")
            reply = _content_text(response) if response is not None else ""
            if reply:
                yield {"role": "assistant", "content": reply, "timestamp": ts}
        return
    messages = data.get("messages")
    if isinstance(messages, list):
        yield from (m for m in messages if isinstance(m, dict))


def find_cwd(path: Path, limit: int = 200) -> str:
    """Look for a working-directory hint inside a transcript."""
    for i, obj in enumerate(iter_records(path)):
        if i >= limit:
            break
        stack: list[Any] = [obj]
        while stack:
            item = stack.pop()
            if isinstance(item, dict):
                for key in ("cwd", "workingDirectory", "working_directory", "workspaceFolder", "repoPath"):
                    val = item.get(key)
                    if isinstance(val, str) and val.startswith("/"):
                        return val
                stack.extend(v for v in item.values() if isinstance(v, (dict, list)))
            elif isinstance(item, list):
                stack.extend(item)
    return ""


def transcript_events(path: Path, session_id: str, repo: str, cwd: str, max_chars: int = 600) -> list[dict[str, Any]]:
    events = []
    fallback_ts = os.path.getmtime(path) if path.exists() else time.time()
    for i, obj in enumerate(iter_records(path)):
        classified = classify_record(obj)
        if not classified:
            continue
        role, text = classified
        data = obj.get("data") if isinstance(obj.get("data"), dict) else {}
        ts = obj.get("timestamp") or data.get("timestamp")
        events.append({
            "ts": parse_ts(ts) if ts else fallback_ts + i * 1e-3,
            "session_id": session_id,
            "repo": repo,
            "cwd": cwd,
            "source": "transcript",
            "format": "transcript",
            "event": "assistant" if role == "assistant" else "prompt",
            "text": text[:max_chars],
            "tool_name": "",
            "tool_input": "",
            "tool_result": "",
            "result_type": "",
            "extra": {"transcript": str(path)},
        })
    return events


def parse_share_markdown(text: str) -> list[tuple[str, str]]:
    """Split a Copilot CLI ``--share`` markdown file into (role, text) turns (best effort)."""
    turns: list[tuple[str, str]] = []
    role, buf = "", []
    header = re.compile(r"^\s*(?:#{1,6}\s*|\*\*)(?:[^\w\s]\s*)?(user|you|ユーザー|copilot|assistant|agent)\b", re.I)
    for line in text.splitlines():
        m = header.match(line)
        if m:
            if role and buf:
                turns.append((role, "\n".join(buf).strip()))
            word = m.group(1).lower()
            role = "user" if word in ("user", "you", "ユーザー") else "assistant"
            buf = []
        elif role:
            buf.append(line)
    if role and buf:
        turns.append((role, "\n".join(buf).strip()))
    return [(r, t) for r, t in turns if t]
