"""How often the person only pressed "continue": the first thing tsumugi shows.

Rule-based and descriptive. Some of those prompts are approvals the person wants to keep giving, so the text
says so and never calls all of them avoidable."""
from __future__ import annotations

import tempfile
import time
from collections import Counter
from datetime import datetime, time as clock, timedelta
from pathlib import Path
from statistics import median
from typing import Any

from .language import local
from .signals import Session, build_sessions
from .textutil import followup_kind, short

DAYS = 30
MINIMUM = 10  # prompts needed before a share means anything
BAR = 24
KINDS = ("continue", "verify", "vcs")
WEEKS_SHOWN = 4


def _phrase(text: str) -> str:
    return short(text.strip().rstrip("。.!！"), 40)


def _requests(sess: Session) -> list[tuple[float, str]]:
    """Picking a model or running a command is not a request."""
    return [(ts, text) for ts, text in sess.prompts if not text.lstrip().startswith(("/", "<command-"))]


def weekly(sessions: dict[str, Session], start: float, now: float) -> list[dict[str, Any]]:
    """Requests per calendar week (Monday to Sunday, local time), oldest first, to compare before and after.

    A week the window cuts short, or that is still running, is not complete."""
    rows: dict[Any, dict[str, int]] = {}
    for sess in sessions.values():
        for ts, text in _requests(sess):
            day = datetime.fromtimestamp(ts).date()
            row = rows.setdefault(day - timedelta(days=day.weekday()), dict(prompts=0, **{k: 0 for k in KINDS}))
            row["prompts"] += 1
            if kind := followup_kind(text):
                row[kind] += 1

    def whole(monday) -> bool:
        return (start <= datetime.combine(monday, clock.min).timestamp()
                and datetime.combine(monday + timedelta(days=7), clock.min).timestamp() <= now)
    return [dict(week=monday.isoformat(), complete=whole(monday), **rows[monday]) for monday in sorted(rows)]


def measure(sessions: dict[str, Session], days: int = DAYS, now: float | None = None) -> dict[str, Any]:
    now = time.time() if now is None else now
    kinds, phrases, waits, prompts, active = Counter(), Counter(), [], 0, set()
    for sess in sessions.values():
        moves = sorted([t for t, _ in sess.assistant] + [t for t, *_ in sess.commands] + [t for t, _ in sess.edits])
        for ts, text in _requests(sess):
            prompts += 1
            active.add(sess.id)
            kind = followup_kind(text)
            if not kind:
                continue
            kinds[kind] += 1
            phrases[_phrase(text)] += 1
            before = [t for t in moves if t <= ts]
            if before:
                waits.append(ts - before[-1])
    return dict(days=days, prompts=prompts, sessions=len(active), nudges=sum(kinds.values()), kinds=dict(kinds),
                phrases=[[p, n] for p, n in phrases.most_common(3) if n > 1],
                wait=median(waits) if len(waits) >= 5 else None, weeks=weekly(sessions, now - days * 86400, now))


def from_logs(repo: Path, days: int = DAYS) -> tuple[dict[str, Any], dict[str, int]]:
    """Measure the agents' own logs without saving anything: the working copy is a temporary, masked database."""
    from .agentlogs import SOURCES, import_agent_logs
    from .store import Store
    with tempfile.TemporaryDirectory(prefix="tsumugi-mirror-") as tmp:
        store = Store(Path(tmp) / "mirror.db")
        try:
            stats = import_agent_logs(store, {str(repo): set(SOURCES)}, days)
            result = saved(store, repo, days)
        finally:
            store.close()
    return result, {s: stats[s]["turns"] for s in stats if stats[s]["turns"]}


def saved(store, repo: Path, days: int = DAYS) -> dict[str, Any]:
    return measure(build_sessions(store.events(str(repo), time.time() - days * 86400)), days)


def _duration(seconds: float, cfg) -> str:
    if seconds < 90:
        return local(cfg, "{0:.0f} 秒", "{0:.0f} s").format(seconds)
    if seconds < 5400:
        return local(cfg, "{0:.0f} 分", "{0:.0f} min").format(seconds / 60)
    return local(cfg, "{0:.1f} 時間", "{0:.1f} h").format(seconds / 3600)


def _trend(weeks: list[dict[str, Any]], cfg=None) -> str | None:
    """The share of continue-or-approve requests in the latest weeks that have enough requests for a share."""
    rows = [w for w in weeks if w["prompts"] >= MINIMUM][-WEEKS_SHOWN:]
    if len(rows) < 2:
        return None

    def cell(w: dict[str, Any]) -> str:
        day = f"{int(w['week'][5:7])}/{int(w['week'][8:])}"
        share, count = f"{w['continue'] / w['prompts']:.0%}", f"{w['continue']}/{w['prompts']}"
        if w["complete"]:
            return local(cfg, "{0} {1}（{2}）", "{0} {1} ({2})").format(day, share, count)
        return local(cfg, "{0} {1}（{2}、途中）", "{0} {1} ({2}, part of the week)").format(day, share, count)
    return local(cfg, "  週ごとの続行・承認（月曜からの週）: ", "  Continue or approve by week (starting Monday): ") + " → ".join(map(cell, rows))


def lines(m: dict[str, Any], cfg=None) -> list[str]:
    if m["prompts"] < MINIMUM:
        return [local(cfg, "直近 {0} 日の依頼は {1} 件です。割合を出すにはまだ少なすぎます。",
                      "{1} requests in the last {0} days: too few for a share.").format(m["days"], m["prompts"])]
    if not m["nudges"]:
        return [local(cfg, "直近 {0} 日の依頼 {1} 件に、「進めて」のような一言はありませんでした。",
                      "None of your {1} requests in the last {0} days was a one-liner like \"go ahead\".").format(m["days"], m["prompts"])]
    share = m["nudges"] / m["prompts"]
    filled = max(1, round(share * BAR))
    out = [local(cfg, "あなたの依頼の {0:.0%} は「進めて」のような一言でした。", "{0:.0%} of your requests were one-liners like \"go ahead\".").format(share),
           f"{'█' * filled}{'░' * (BAR - filled)}  " + local(
               cfg, "{0}/{1} 件 · 直近 {2} 日 · {3} セッション", "{0} of {1} · last {2} days · {3} sessions").format(
               m["nudges"], m["prompts"], m["days"], m["sessions"])]
    names = (("continue", "続行・承認", "continue or approve"), ("verify", "テストや確認", "test or check"),
             ("vcs", "コミットなど", "commit and the like"))
    out.append("  " + " · ".join(f"{local(cfg, ja, en)} {m['kinds'][k]}" for k, ja, en in names if m["kinds"].get(k)))
    if trend := _trend(m.get("weeks") or [], cfg):
        out.append(trend)
    if m["phrases"]:
        out.append(local(cfg, "  よく使う言葉: ", "  Most used: ") + " · ".join(f"「{p}」×{n}" if not _en(cfg) else f'"{p}" ×{n}'
                                                                        for p, n in m["phrases"]))
    if m["wait"] is not None:
        out.append(local(cfg, "  その前に AI が止まっていた時間: 中央値 {0}", "  The agent had been idle for a median of {0}").format(
            _duration(m["wait"], cfg)))
    out.append(local(cfg, "  （公開や費用の前など、残したい確認も含みます）", "  (Includes approvals you may want to keep, such as before publishing.)"))
    return out


def _en(cfg) -> bool:
    from .language import english
    return english(cfg)
