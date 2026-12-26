"""Move captured hook events from the inbox into the store, plus transcript/backfill import."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from . import paths
from .capture import sanitize
from .config import load_config
from .redact import Redactor
from .store import Store
from .transcripts import find_cwd, parse_share_markdown, transcript_events


def ingest_inbox(store: Store, keep_days: int = 7) -> dict[str, int]:
    """Read new complete lines from inbox files (append-only, offset tracked)."""
    stats = {"files": 0, "lines": 0, "inserted": 0, "bad": 0}
    today = time.strftime("%Y%m%d")
    for path in sorted(paths.inbox_dir().glob("*.jsonl")):
        stats["files"] += 1
        key = f"offset:{path.name}"
        offset = int(store.get_meta(key, "0") or 0)
        size = path.stat().st_size
        if size < offset:  # file was replaced
            offset = 0
        if size > offset:
            with open(path, "rb") as fh:
                fh.seek(offset)
                chunk = fh.read()
            end = chunk.rfind(b"\n")
            if end != -1:
                complete = chunk[: end + 1]
                events = []
                for line in complete.decode("utf-8", errors="replace").splitlines():
                    if not line.strip():
                        continue
                    stats["lines"] += 1
                    try:
                        ev = json.loads(line)
                    except ValueError:
                        stats["bad"] += 1
                        continue
                    if isinstance(ev, dict):
                        events.append(ev)
                stats["inserted"] += store.insert_events(events)
                offset += len(complete)
                store.set_meta(key, str(offset))
        # tidy old, fully ingested files
        if path.stem != today and offset >= path.stat().st_size:
            age_days = (time.time() - path.stat().st_mtime) / 86400
            if age_days > keep_days:
                path.unlink(missing_ok=True)
                store.set_meta(key, "0")
    return stats


def waiting(store: Store, repo: Path | str, now: float | None = None, grace: float | None = None) -> dict[str, Any] | None:
    """Captured hook events of a project that nothing has imported yet. Read-only, counts and times only.

    Views of saved data do not import. When the daemon is stopped they would otherwise present old work as
    the latest. None while the oldest one is recent enough for a running daemon to pick up."""
    now = time.time() if now is None else now
    if grace is None:
        grace = max(600, 2 * float(load_config(None)["daemon"].get("ingest_interval_sec", 120)))
    repo, times = str(repo), []
    for path in sorted(paths.inbox_dir().glob("*.jsonl")):
        try:
            offset = int(store.get_meta(f"offset:{path.name}", "0") or 0)
            size = path.stat().st_size
            if size == offset:
                continue
            with open(path, "rb") as fh:
                fh.seek(offset if size > offset else 0)
                chunk = fh.read()
        except OSError:
            continue  # tidied by the daemon meanwhile
        for line in chunk[: chunk.rfind(b"\n") + 1].splitlines():
            try:
                ev = json.loads(line)
                if isinstance(ev, dict) and ev.get("repo") == repo:
                    times.append(float(ev.get("ts") or path.stat().st_mtime))
            except (ValueError, TypeError, OSError):
                continue
    if not times or now - min(times) < grace:
        return None
    return dict(events=len(times), latest=max(times))


def ingest_transcripts(store: Store, since_ts: float = 0.0) -> int:
    """Parse transcripts referenced by stop/compact events for assistant replies."""
    rows = store.conn.execute(
        "SELECT DISTINCT session_id, repo, cwd, extra FROM events WHERE ts >= ? AND extra LIKE '%transcript_path%'",
        (since_ts,),
    ).fetchall()
    inserted = 0
    for row in rows:
        try:
            extra = json.loads(row["extra"] or "{}")
        except ValueError:
            continue
        tpath = Path(str(extra.get("transcript_path", "")))
        if not tpath.is_file():
            continue
        key = f"transcript:{tpath}"
        mtime = str(int(tpath.stat().st_mtime))
        if store.get_meta(key) == mtime:
            continue
        repo = row["repo"]
        cfg = load_config(Path(repo) if repo else None)
        if not cfg.get("collect", {}).get("transcripts", True):
            continue
        redactor = Redactor(cfg)
        events = [sanitize(ev, cfg, redactor) for ev in transcript_events(tpath, row["session_id"], repo, row["cwd"])]
        # only keep assistant turns; prompts already come from hooks
        inserted += store.insert_events(e for e in events if e["event"] == "assistant")
        store.set_meta(key, mtime)
    return inserted


def _import_events(store: Store, repo_root: Path, session_id: str, turns: list[tuple[str, str, float]], source: str) -> int:
    cfg = load_config(repo_root)
    redactor = Redactor(cfg)
    events = []
    for role, text, ts in turns:
        ev = {
            "ts": ts, "session_id": session_id, "repo": str(repo_root), "cwd": str(repo_root),
            "source": source, "format": source, "event": "prompt" if role == "user" else "assistant",
            "text": text, "tool_name": "", "tool_input": "", "tool_result": "", "result_type": "", "extra": {},
        }
        events.append(sanitize(ev, cfg, redactor))
    return store.insert_events(events)


def import_files(store: Store, repo_root: Path, files: list[Path]) -> int:
    """Import exported chats: VS Code JSON export, JSON/JSONL transcripts, Copilot CLI --share markdown."""
    total = 0
    for path in files:
        mtime = path.stat().st_mtime
        session_id = f"import:{path.name}"
        if path.suffix.lower() == ".md":
            turns = [(r, t, mtime + i * 1e-3) for i, (r, t) in enumerate(parse_share_markdown(path.read_text(encoding="utf-8", errors="replace")))]
            total += _import_events(store, repo_root, session_id, turns, "import")
        else:
            evs = transcript_events(path, session_id, str(repo_root), str(repo_root), max_chars=2000)
            turns = [("user" if e["event"] == "prompt" else "assistant", e["text"], e["ts"]) for e in evs]
            total += _import_events(store, repo_root, session_id, turns, "import")
    return total


def import_copilot_sessions(store: Store, repo_root: Path, since_days: int = 30, include_unknown: bool = False) -> dict[str, int]:
    """Backfill from ~/.copilot/session-state (Copilot CLI / Copilot app). Experimental."""
    base = paths.copilot_home() / "session-state"
    stats = {"sessions": 0, "imported": 0, "skipped": 0}
    if not base.is_dir():
        return stats
    cutoff = time.time() - since_days * 86400
    candidates: list[tuple[str, Path]] = []
    for entry in base.iterdir():
        if entry.is_dir() and (entry / "events.jsonl").is_file():
            candidates.append((entry.name, entry / "events.jsonl"))
        elif entry.is_file() and entry.suffix == ".jsonl":
            candidates.append((entry.stem, entry))
    root = str(Path(repo_root).resolve())
    for session_id, path in candidates:
        if path.stat().st_mtime < cutoff:
            continue
        cwd = find_cwd(path)
        inside = bool(cwd) and (cwd == root or cwd.startswith(root.rstrip(os.sep) + os.sep))
        if not inside and not (include_unknown and not cwd):
            stats["skipped"] += 1
            continue
        stats["sessions"] += 1
        evs = transcript_events(path, session_id, root, cwd or root, max_chars=2000)
        turns = [("user" if e["event"] == "prompt" else "assistant", e["text"], e["ts"]) for e in evs]
        stats["imported"] += _import_events(store, Path(root), session_id, turns, "copilot-session")
    return stats


def ingest_all(store: Store) -> dict[str, Any]:
    from .agentlogs import configured_targets, import_agent_logs

    stats: dict[str, Any] = dict(ingest_inbox(store))
    stats["assistant_turns"] = ingest_transcripts(store, since_ts=time.time() - 14 * 86400)
    targets = configured_targets()
    if targets:
        logs = import_agent_logs(store, targets, since_days=14)
        stats["agent_log_events"] = sum(s["imported"] for s in logs.values())
    return stats
