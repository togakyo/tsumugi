"""Recent work for a handoff: what the last session did, from saved metadata only.

Paths the agent edited, command heads, counts, times and the agent. Never prompts, answers, error text or
session IDs, so a handoff can be passed to another agent without carrying the conversation. Uncommitted files
are only counted (handoff._git_summary): their names may be private and the next agent can run git status."""
from __future__ import annotations

import re
import subprocess
import time
from collections import Counter
from pathlib import Path
from typing import Any

from .language import local
from .redact import Redactor

DAY = 86400
WINDOW = 14 * DAY  # how far back to look for the last session
FILES = 10
FAILING = 5


def git_state(repo: Path) -> dict[str, Any] | None:
    """HEAD and the status of each change inside the project folder (paths relative to it)."""
    def git(*args):
        return subprocess.run(["git", "--no-optional-locks", "-c", "core.fsmonitor=false", *args],
                              cwd=repo, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=8)

    try:
        head = git("rev-parse", "--short=12", "HEAD")
        status = git("status", "--porcelain=v1", "-z", "--no-renames", "--", ".")
        prefix = git("rev-parse", "--show-prefix")
    except (OSError, subprocess.TimeoutExpired):
        return None
    if status.returncode:
        return None
    base = prefix.stdout.decode("utf-8", "replace").strip() if not prefix.returncode else ""
    changes = []
    for record in status.stdout.split(b"\0"):
        if len(record) > 3:
            path = record[3:].decode("utf-8", "replace")
            changes.append((record[:2].decode("ascii", "replace"), path[len(base):] if path.startswith(base) else path))
    return dict(head=head.stdout.strip().decode("ascii", "replace") if not head.returncode else "", changes=changes)


def _inside(path: str) -> bool:
    return bool(path) and not path.startswith(("/", "~", "..")) and not re.match(r"[A-Za-z]:[\\/]", path)


def recent(store, repo: Path, cfg: dict[str, Any], now: float | None = None) -> dict[str, Any]:
    from .evaluate import sessions as agents_of
    from .ingest import waiting
    from .signals import _legacy_start, build_sessions, checks as checks_of
    from .textutil import followup_kind, shell_head, short, without_setup

    now = time.time() if now is None else now
    redactor = Redactor(cfg)

    def clean(command: str) -> str:
        command = without_setup(command)
        text = redactor.redact(command.splitlines()[0] if command.strip() else "")[0]
        return short(re.sub(r"https?://\S+", "[URL]", text, flags=re.I), 80)

    events = [e for e in store.events(str(repo), now - WINDOW) if e["ts"] <= now and not _legacy_start(e)]
    found = agents_of(store, repo)
    work = {sid: s for sid, s in build_sessions(events).items()
            if not sid.startswith("anon:") and not found.get(sid, {}).get("review") and (s.prompts or s.edits or s.commands)}
    day = Counter(found[sid]["agent"] or "unknown" for sid in work if sid in found and found[sid]["last"] >= now - DAY)
    result: dict[str, Any] = dict(days=WINDOW // DAY, session=None, today=dict(sorted(day.items(), key=lambda x: (-x[1], x[0]))))
    if missing := waiting(store, repo, now):
        result["waiting"] = missing
    if not work:
        return result
    last = lambda sid: max([t for seq in (work[sid].prompts, work[sid].edits) for t, *_ in seq] +
                           [t for t, _, _ in work[sid].commands] + [found.get(sid, {}).get("last") or 0])
    sid = max(work, key=last)
    s, info = work[sid], found.get(sid, {})
    times = [t for seq in (s.prompts, s.edits) for t, *_ in seq] + [t for t, _, _ in s.commands]
    result["session"] = dict(start=min(times), end=max(times), agent=info.get("agent"),
                             prompts=sum(not followup_kind(text) for _, text in s.prompts), edits=s.edit_count)
    edited: dict[str, list[float]] = {}
    for ts, path in s.edits:
        if _inside(path):
            edited.setdefault(path, []).append(ts)
    order = sorted(edited, key=lambda p: -max(edited[p]))
    result.update(files=[dict(path=p, count=len(edited[p])) for p in order[:FILES]], more_files=max(0, len(order) - FILES))
    checks = checks_of(s, cfg["analysis"]["verify_patterns"])
    edit = s.edits[-1][0] if s.edits else None
    if checks:
        ts, cmd, outcome, _ = checks[-1]
        status = "stale" if edit is not None and edit > ts else outcome
        result["verification"] = dict(status=status, command=clean(cmd), ts=ts)
    elif edit is not None:
        result["verification"] = dict(status="missing", ts=edit)
    state: dict[str, tuple[bool, int, str]] = {}
    for _, cmd, ok in s.commands:
        key = shell_head(cmd, 2)
        if key:
            _, failures, _ = state.get(key, (True, 0, ""))
            state[key] = (ok, failures + (not ok), clean(key))
    failing = [(failures, text) for ok, failures, text in state.values() if not ok]
    result["failing"] = [dict(command=text, count=n) for n, text in sorted(failing, key=lambda x: -x[0])[:FAILING]]
    return result


AGENTS = {"claude": "Claude Code", "codex": "Codex", "copilot": "Copilot", "unknown": None}


def _when(ts: float, cfg) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))


def _names(items, cfg, more: int) -> str:
    """items: names, or (name, note) pairs with the note outside the code span."""
    text = ", ".join(f"`{x[0]}`{x[1]}" if isinstance(x, tuple) else f"`{x}`" for x in items)
    return text + (local(cfg, " ほか {0} 件", " and {0} more").format(more) if more else "")


def waiting_text(missing: dict[str, Any], cfg=None) -> str:
    """Mirrored in app.js (waitingText)."""
    return local(cfg, "⚠ 未取り込みの記録が {0} 件あります（最新 {1}）。以下は古い可能性があります。`tsumugi ingest` で取り込めます。",
                 "⚠ {0} captured event(s) not imported yet (latest {1}). What follows may be out of date. Run `tsumugi ingest`.").format(
        missing["events"], _when(missing["latest"], cfg))


def lines(work: dict[str, Any], cfg=None) -> list[str]:
    """Markdown bullets for the handoff. Mirrored in app.js (recentWorkLines)."""
    out = ["- " + waiting_text(work["waiting"], cfg)] if work.get("waiting") else []
    s = work.get("session")
    if s:
        span = _when(s["start"], cfg) + local(cfg, "〜", "–") + (time.strftime("%H:%M", time.localtime(s["end"]))
                                                if time.strftime("%Y%m%d", time.localtime(s["start"])) == time.strftime("%Y%m%d", time.localtime(s["end"]))
                                                else _when(s["end"], cfg))
        agent = AGENTS.get(s["agent"] or "unknown") or local(cfg, "エージェント不明", "agent unknown")
        out.append(local(cfg, "- 最後のセッション: {0} · {1} · 入力 {2} 件 · 編集 {3} 回",
                         "- Last session: {0} · {1} · {2} prompt(s) · {3} edit(s)").format(span, agent, s["prompts"], s["edits"]))
    else:
        out.append(local(cfg, "- 直近{0}日間の作業記録はありません。", "- No work recorded in the last {0} days.").format(work["days"]))
    if work.get("today"):
        out.append(local(cfg, "- 直近24時間: ", "- Last 24 hours: ") + local(cfg, "・", ", ").join(
            local(cfg, "{0} {1} セッション", "{0} {1} session(s)").format(AGENTS.get(a) or local(cfg, "不明", "unknown"), n)
            for a, n in work["today"].items()))
    if work.get("files"):
        items = [(f["path"], local(cfg, "（{0}回）", " ({0}×)").format(f["count"]) if f["count"] > 1 else "") for f in work["files"]]
        out.append(local(cfg, "- 編集したファイル: ", "- Files edited: ") + _names(items, cfg, work["more_files"]))
    v = work.get("verification")
    if v:
        at = time.strftime("%H:%M", time.localtime(v["ts"]))
        out.append({
            "passed": local(cfg, "- 最後の検証: ✓ 成功 `{0}`（{1}）", "- Last check: ✓ passed `{0}` ({1})"),
            "failed": local(cfg, "- 最後の検証: ✗ 失敗 `{0}`（{1}）", "- Last check: ✗ failed `{0}` ({1})"),
            "unknown": local(cfg, "- 最後の検証: `{0}`（{1}）を実行。成否は記録から分かりません",
                             "- Last check: ran `{0}` ({1}); the records do not show whether it passed"),
            "stale": local(cfg, "- 最後の検証: ⚠ `{0}`（{1}）の後に編集があります", "- Last check: ⚠ files were edited after `{0}` ({1})"),
            "missing": local(cfg, "- 最後の検証: ⚠ 編集（{1}）の後にテストやビルドを実行していません",
                             "- Last check: ⚠ no test or build after the last edit ({1})"),
        }[v["status"]].format(v.get("command", ""), at))
    if work.get("failing"):
        out.append(local(cfg, "- 失敗したまま終わったコマンド: ", "- Commands that last failed: ") + ", ".join(
            f"`{f['command']}`" + (local(cfg, "（{0}回）", " ({0}×)").format(f["count"]) if f["count"] > 1 else "") for f in work["failing"]))
    return out
