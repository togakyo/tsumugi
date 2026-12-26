"""Today's improvements: the few things worth looking at first, from saved data only.

The order is a fixed rule, not a model. Open proposals keep the existing priority, and within
a priority the ones whose signal shows up in sessions from the last seven days come first.
One slot is kept for upkeep: a deployed proposal whose signal did not drop, or rule-file
cleanup found by the health check. Results are descriptive and never claim causation.
"""
from __future__ import annotations

import time
from collections import Counter
from typing import Any

from .language import local

DAY = 86400
WINDOW = 7 * DAY
LIMIT = 3       # actions per project
HOME_LIMIT = 5  # actions across projects
RESULTS = 3
OPEN = ("推奨", "要検討")
RATES = ("edited", "verified", "calls", "failures")


def recent_sessions(store, repo, now: float | None = None) -> set[str]:
    """Sessions (or PRs, for review comments) with any saved record in the last seven days."""
    now = time.time() if now is None else now
    rows = store.conn.execute("SELECT DISTINCT session_id FROM events WHERE repo=? AND ts>=? AND session_id<>''",
                              (str(repo), now - WINDOW))
    return {sid for (sid,) in rows if sid}


def activity(store, repo, cfg, now: float | None = None) -> dict[str, Any]:
    """Collection and the two session rates for the last seven days and the seven days before."""
    from .insights import _rates
    from .signals import _legacy_start
    now = time.time() if now is None else now
    events = [e for e in store.events(str(repo), now - 2 * WINDOW) if e["ts"] < now and not _legacy_start(e)]
    current = [e for e in events if e["ts"] >= now - WINDOW]
    previous = [e for e in events if e["ts"] < now - WINDOW]
    patterns = cfg["analysis"]["verify_patterns"]

    def rates(rows):
        return _rates([e for e in rows if e["session_id"]], patterns)

    return dict(days=WINDOW // DAY, events=len(current), sessions=len({e["session_id"] for e in current if e["session_id"]}),
                current=rates(current), previous=rates(previous))


def _proposal(row: dict[str, Any]) -> dict[str, Any]:
    return dict(kind="proposal", id=row["id"], title=row["title"], priority=row["priority"], reason=row["reason"],
                review_status=row["review_status"], recent_sessions=row.get("recent_sessions", 0),
                session_count=row["session_count"], occurrences=row["occurrences"])


def _revise(item: dict[str, Any]) -> dict[str, Any]:
    return dict(kind="revise", id=item["proposal"], title=item["title"] or item["deployment"], signal=item["signal"],
                before=item["before"], after=item["after"], seconds=item["seconds"], ts=item["ts"])


def _cleanup(audit: dict[str, Any] | None) -> dict[str, Any] | None:
    """One action for rule files. Only findings that are clearly worth fixing; long files and
    scopes for files yet to be created stay in the diagnostics view."""
    if not audit:
        return None
    kinds = Counter(f["kind"] for f in audit["findings"])
    duplicates = sum(f["kind"] == "duplicate" and not f["cross_agent"] for f in audit["findings"])
    stale = kinds["dead_path"] + kinds["stale_command"] + kinds["stale_name"]
    if not (kinds["conflict"] or duplicates or stale):
        return None
    topic = "conflict" if kinds["conflict"] else "duplicate" if duplicates else "stale"
    return dict(kind="cleanup", id="", topic=topic, conflicts=kinds["conflict"], duplicates=duplicates,
                stale=stale, savings=audit["savings"])


def build(rows, activity: dict[str, Any], recurrence, audit, limit: int = LIMIT, waiting=None) -> dict[str, Any]:
    """rows must already be in priority order (service.priority_key)."""
    proposals = [_proposal(r) for r in rows if r["priority"] in OPEN and r["session_count"]]
    upkeep = [_revise(i) for i in sorted(recurrence, key=lambda i: -i["ts"]) if i["verdict"] == "not_improving"]
    if cleanup := _cleanup(audit):
        upkeep.append(cleanup)
    ordered = proposals[:limit - 1] + upkeep[:1] + proposals[limit - 1:] + upkeep[1:]
    measured = [i for i in recurrence if "before" in i]
    improving = sorted((i for i in measured if i["verdict"] == "improving"), key=lambda i: -i["ts"])
    status = audit.get('name_check', {}).get('status', 'complete') if audit is not None else 'partial'
    return dict(waiting=waiting, audit_pending=int(status == 'pending'), audit_partial=int(status == 'partial'),
                days=activity["days"], activity=activity, actions=ordered[:limit], more=max(0, len(ordered) - limit),
                results=improving[:RESULTS], deployed=len(recurrence), measured=len(measured), improving=len(improving))


def _weight(action: dict[str, Any]) -> tuple:
    if action["kind"] == "proposal":
        recent = action["recent_sessions"]
        return (0 if recent else 2, OPEN.index(action["priority"]), -recent, -action["session_count"], -action["occurrences"])
    return (1, 0, 0, 0, 0)


def merge(entries, limit: int = HOME_LIMIT) -> dict[str, Any]:
    """entries: (project key, name, today) per project. Every project's first action comes
    before any project's second, so one busy project cannot hide the others."""
    pool = sorted(((rank, _weight(a), name, dict(a, project=key, name=name))
                   for key, name, today in entries for rank, a in enumerate(today["actions"])), key=lambda x: x[:3])
    total = dict(days=WINDOW // DAY, events=0, sessions=0, current=dict.fromkeys(RATES, 0), previous=dict.fromkeys(RATES, 0))
    results = []
    for key, name, today in entries:
        a = today["activity"]
        total["events"] += a["events"]
        total["sessions"] += a["sessions"]
        for side in ("current", "previous"):
            for k in RATES:
                total[side][k] += a[side][k]
        results += [dict(r, project=key, name=name) for r in today["results"]]
    more = len(pool) - min(limit, len(pool)) + sum(t["more"] for _, _, t in entries)
    missing = [t['waiting'] for _, _, t in entries if t.get('waiting')]
    waiting = dict(events=sum(w['events'] for w in missing), latest=max(w['latest'] for w in missing)) if missing else None
    return dict(waiting=waiting, audit_pending=sum(t.get('audit_pending', 0) for _, _, t in entries),
                audit_partial=sum(t.get('audit_partial', 0) for _, _, t in entries),
                days=total["days"], activity=total, actions=[x[3] for x in pool[:limit]], more=more,
                results=sorted(results, key=lambda r: -r["ts"])[:RESULTS],
                **{k: sum(t[k] for _, _, t in entries) for k in ("deployed", "measured", "improving")})


TOPICS = {"conflict": ("矛盾する可能性のある指示を確認する", "Check rules that may contradict each other"),
          "duplicate": ("重複している指示を整理する", "Merge duplicated rules"),
          "stale": ("参照やコマンドを確認する", "Review references and commands")}


def _rate(count: int, total: int, cfg) -> str:
    return local(cfg, "{0:.0%}（{1}/{2}）", "{0:.0%} ({1}/{2})").format(count / total, count, total) if total \
        else local(cfg, "記録なし", "no records")


def cleanup_detail(action: dict[str, Any], cfg=None) -> str:
    parts = []
    if action["conflicts"]:
        parts.append(local(cfg, "矛盾候補 {0}", "{0} possible contradiction(s)").format(action["conflicts"]))
    if action["duplicates"]:
        parts.append(local(cfg, "重複 {0}", "{0} duplicate(s)").format(action["duplicates"]) + (local(
            cfg, "（約 {0:,} トークン削減見込み）", " (saves about {0:,} tokens)").format(action["savings"]) if action["savings"] else ""))
    if action["stale"]:
        parts.append(local(cfg, "要確認の参照 {0}", "{0} reference(s) to review").format(action["stale"]))
    return " · ".join(parts)


def recent_text(action: dict[str, Any], cfg=None) -> str:
    recent = action["recent_sessions"]
    tail = (local(cfg, "（うち直近7日間 {0}）", " ({0} in the last 7 days)").format(recent) if recent
            else local(cfg, "（直近7日間は記録なし）", " (none in the last 7 days)"))
    return local(cfg, "関連記録 最大 {0} 件 · {1} セッション", "Up to {0} records · {1} session(s)").format(
        action["occurrences"], action["session_count"]) + tail


def describe(today: dict[str, Any], cfg=None) -> list[str]:
    from .language import label
    from .recurrence import METRICS, UNITS
    a, c, p = today["activity"], today["activity"]["current"], today["activity"]["previous"]
    lines = [local(cfg, "今日の改善（直近 {0} 日間・保存済みデータ）", "Today's improvements (last {0} days, saved data)").format(today["days"]),
             local(cfg, "  収集 {0} 件 · {1} セッション", "  Collected {0} events · {1} sessions").format(a["events"], a["sessions"]),
             local(cfg, "  編集後の検証率 {0} · その前の7日間 {1}", "  Verification after edits {0} · previous 7 days: {1}").format(
                 _rate(c["verified"], c["edited"], cfg), _rate(p["verified"], p["edited"], cfg)),
             local(cfg, "  ツール失敗率 {0} · その前の7日間 {1}", "  Tool failure rate {0} · previous 7 days: {1}").format(
                 _rate(c["failures"], c["calls"], cfg), _rate(p["failures"], p["calls"], cfg))]
    if today.get('waiting'):
        from .worklog import waiting_text
        lines.insert(1, "  " + waiting_text(today['waiting'], cfg))
    if today.get('audit_partial'):
        lines.append(local(cfg, '⚠ 監査は一部未完了です。tsumugi audit で詳細を確認してください。',
                           '⚠ Audit incomplete. Run tsumugi audit for details.'))
    if not today["actions"] and today.get("state", {}).get("kind", "quiet") != "quiet":
        if not today.get("waiting"):  # already said above
            from .state import lines as state_lines
            lines += state_lines(today["state"], cfg)
    elif not today["actions"] and not today.get('audit_partial'):
        lines.append(local(cfg, "今すぐ確認したい提案や整理はありません。", "Nothing needs your attention right now."))
    for n, x in enumerate(today["actions"], 1):
        if x["kind"] == "proposal":
            lines += [f"{n}. [{label(x['priority'], cfg)}] {x['title']} ({x['id']})",
                      f"   {recent_text(x, cfg)}", f"   {label(x['reason'], cfg)}", f"   → tsumugi show {x['id']}"]
        elif x["kind"] == "revise":
            unit = local(cfg, *UNITS[x["before"]["unit"]])
            lines += [local(cfg, "{0}. 効果が見えない指示を見直す: {1} ({2})", "{0}. Revisit a deployed proposal with no clear effect: {1} ({2})").format(
                n, x["title"], x["id"] or "—"),
                      f"   {local(cfg, *METRICS[x['signal']])} {x['before']['count']}/{x['before']['base']} {unit}"
                      f" → {x['after']['count']}/{x['after']['base']} {unit}", "   → tsumugi effects"]
        else:
            lines += [f"{n}. {local(cfg, *TOPICS[x['topic']])}", f"   {cleanup_detail(x, cfg)}", "   → tsumugi audit"]
    if today["more"]:
        lines.append(local(cfg, "ほか {0} 件", "and {0} more").format(today["more"]))
    if today["deployed"]:
        lines.append(local(cfg, "最近の改善成果（直近90日の適用）", "Recent results (deployments in the last 90 days)"))
        for r in today["results"]:
            unit = local(cfg, *UNITS[r["before"]["unit"]])
            lines.append(f"  ✓ {r['title'] or r['proposal']}: {local(cfg, *METRICS[r['signal']])} "
                         f"{r['before']['count']}/{r['before']['base']} {unit} → {r['after']['count']}/{r['after']['base']} {unit}")
        if not today["results"]:
            lines.append(local(cfg, "  適用 {0} 件のうち、改善傾向を確認できたものはまだありません。",
                               "  None of the {0} deployment(s) shows a clear improvement yet.").format(today["deployed"]))
        lines.append(local(cfg, "  （適用前後の比較による参考値で、原因は断定できません）", "  (Before-and-after comparison; descriptive, not causal.)"))
    return lines
