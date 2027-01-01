"""Per-agent tendencies: how work with Claude Code, Codex and Copilot differs in the saved records.

Descriptive, never a ranking: the tasks given to each agent differ, and so does what gets recorded (hooks or the
agents' own logs). Every rate comes with its counts, and small samples are marked as insufficient data. Only
counts leave this module, never prompts, session IDs or file names."""
from __future__ import annotations

import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from .language import local

DAY = 86400
ORDER = ("claude", "codex", "copilot", "unknown")
NAMES = {"claude": "Claude Code", "codex": "Codex", "copilot": "Copilot"}
# The smallest base for a rate: edited sessions, tool calls, prompts.
MINIMUM = {"verification": 3, "failures": 10, "corrections": 5, "followups": 5}
METRICS = ("verification", "failures", "corrections", "followups")
FIELDS = ("sessions", "prompts", "tasks", "followups", "corrections", "edited", "verified", "calls", "failures")


def _kind(source: str) -> str:
    return "log" if source.endswith("-log") or source == "copilot-session" else "hook"


def counts(store, repo: Path, cfg: dict[str, Any], days: int | None = None, now: float | None = None) -> dict[str, dict[str, Any]]:
    from .evaluate import sessions as agents_of
    from .insights import _rates
    from .mirror import weekly
    from .signals import _directive_items, _legacy_start, build_sessions
    from .textutil import cluster_keywords, followup_kind, keywords

    now = time.time() if now is None else now
    days = days or cfg["analysis"]["lookback_days"]
    found = agents_of(store, repo)
    events = [e for e in store.events(str(repo), now - days * DAY)
              if e["ts"] <= now and e["session_id"] and not _legacy_start(e) and not found.get(e["session_id"], {}).get("review")]
    agent = {sid: (info["agent"] or "unknown") for sid, info in found.items()}
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in events:
        grouped[agent.get(e["session_id"], "unknown")].append(e)
    sessions = build_sessions(events)
    # Prompts that repeat what an earlier session was already told, clustered as the correction signals are.
    # The first time is not a repeat; a prompt counts once however many of its sentences repeat.
    items = _directive_items(sessions)
    again: set[tuple[str, float]] = set()
    for members in cluster_keywords([keywords(text) for text, _, _ in items], threshold=0.5, mode="overlap"):
        ordered = sorted(members, key=lambda i: items[i][2])
        first = items[ordered[0]][1]
        again.update((items[i][1], items[i][2]) for i in ordered[1:] if items[i][1] != first)
    repeated = Counter(agent.get(sid, "unknown") for sid, _ in again)
    result = {}
    for name, rows in grouped.items():
        own = [s for sid, s in sessions.items() if agent.get(sid, "unknown") == name]
        prompts = [text for s in own for _, text in s.prompts]
        nudges = sum(bool(followup_kind(text)) for text in prompts)
        rates = _rates(rows, cfg["analysis"]["verify_patterns"])
        result[name] = dict(sessions=len(own), prompts=len(prompts), tasks=len(prompts) - nudges, followups=nudges,
                            corrections=repeated[name], edited=rates["edited"], verified=rates["verified"],
                            calls=rates["calls"], failures=rates["failures"],
                            sources=dict(Counter(_kind(e.get("source") or "") for e in rows)),
                            weeks=weekly({s.id: s for s in own}, now - days * DAY, now))
    return result


def _add_weeks(total: list[dict[str, Any]], more: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = {w["week"]: dict(w) for w in total}
    for w in more:
        if (row := rows.get(w["week"])) is None:
            rows[w["week"]] = dict(w)
            continue
        for k in w:
            if k not in ("week", "complete"):
                row[k] += w[k]
        row["complete"] = row["complete"] and w["complete"]
    return [rows[k] for k in sorted(rows)]


def reached(cfg: dict[str, Any]) -> set[str]:
    """Agents that read what tsumugi writes for instructions and skills under the current [outputs] agents."""
    from .audit import readers
    from .proposals import Proposal
    from .render import target_paths
    agents: set[str] = set()
    for kind in ("instruction", "skill"):
        for rel in target_paths(Proposal(kind, "x", "x", "- x"), cfg):
            agents |= readers(rel)
    return agents & set(NAMES)


def _rate(count: int, base: int, metric: str) -> dict[str, Any]:
    return dict(count=count, base=base, enough=base >= MINIMUM[metric])


def summarize(per_agent: dict[str, dict[str, Any]], reach: dict[str, int], projects: int, days: int) -> dict[str, Any]:
    rows = []
    for name in sorted(per_agent, key=lambda a: (ORDER.index(a) if a in ORDER else len(ORDER), a)):
        c = per_agent[name]
        if not c["sessions"]:
            continue
        rows.append(dict(agent=name, sessions=c["sessions"], prompts=c["prompts"], sources=c["sources"],
                         reached=reach.get(name, 0) if name in NAMES else None,
                         verification=_rate(c["verified"], c["edited"], "verification"),
                         failures=_rate(c["failures"], c["calls"], "failures"),
                         corrections=_rate(c["corrections"], c["tasks"], "corrections"),
                         followups=_rate(c["followups"], c["prompts"], "followups"), weeks=c["weeks"]))
    return dict(days=days, projects=projects, agents=rows)


def compare(store, repo: Path, cfg: dict[str, Any], days: int | None = None, now: float | None = None) -> dict[str, Any]:
    days = days or cfg["analysis"]["lookback_days"]
    return summarize(counts(store, repo, cfg, days, now), {a: 1 for a in reached(cfg)}, 1, days)


def merge(parts: list[tuple[dict[str, dict[str, Any]], set[str]]], days: int) -> dict[str, Any]:
    """Across projects: add the counts, and count the projects whose outputs reach each agent."""
    total: dict[str, dict[str, Any]] = {}
    reach: Counter[str] = Counter()
    for per_agent, agents in parts:
        reach.update(agents)
        for name, c in per_agent.items():
            t = total.setdefault(name, dict({k: 0 for k in FIELDS}, sources={}, weeks=[]))
            for k in FIELDS:
                t[k] += c[k]
            t["sources"] = dict(Counter(t["sources"]) + Counter(c["sources"]))
            t["weeks"] = _add_weeks(t["weeks"], c["weeks"])
    return summarize(total, dict(reach), len(parts), days)


LABELS = {"verification": ("編集後の検証率", "Verified after editing"), "failures": ("ツール失敗率", "Tool failure rate"),
          "corrections": ("同じ指摘の繰り返し", "Repeated corrections"), "followups": ("確認・継続だけの入力", "Approve-or-continue prompts")}
UNITS = {"verification": ("編集セッション", "edited sessions"), "failures": ("回", "calls"),
         "corrections": ("入力", "prompts"), "followups": ("入力", "prompts")}


def rate_text(r: dict[str, Any], metric: str, cfg=None) -> str:
    unit = local(cfg, *UNITS[metric])
    if not r["enough"]:
        return local(cfg, "データ不足（{0}/{1} {2}）", "insufficient data ({0}/{1} {2})").format(r["count"], r["base"], unit)
    return local(cfg, "{0}%（{1}/{2} {3}）", "{0}% ({1}/{2} {3})").format(round(100 * r["count"] / r["base"]), r["count"], r["base"], unit)


def describe(result: dict[str, Any], cfg=None) -> list[str]:
    """Mirrored in app.js (agentRows)."""
    scope = (local(cfg, "このプロジェクト", "this project") if result["projects"] == 1
             else local(cfg, "登録 {0} プロジェクト", "{0} registered projects").format(result["projects"]))
    out = [local(cfg, "エージェント別の傾向（直近{0}日・{1}）", "Tendencies by agent (last {0} days, {1})").format(result["days"], scope)]
    if not result["agents"]:
        return out + [local(cfg, "  この期間の作業記録はありません。", "  No work recorded in this period.")]
    for a in result["agents"]:
        name = NAMES.get(a["agent"]) or local(cfg, "エージェント不明", "Unknown agent")
        sources = local(cfg, "・", ", ").join({"hook": "hooks", "log": local(cfg, "会話記録", "session logs")}[k] for k in sorted(a["sources"]))
        line = local(cfg, "{0} · {1} セッション · 入力 {2} 件 · 記録: {3}", "{0} · {1} session(s) · {2} prompt(s) · recorded from {3}").format(
            name, a["sessions"], a["prompts"], sources)
        if a["reached"] is not None:
            if result["projects"] == 1:
                line += local(cfg, " · tsumugi の出力: {0}", " · tsumugi's output: {0}").format(
                    local(cfg, "届く", "reaches it") if a["reached"] else local(cfg, "届かない", "does not reach it"))
            else:
                line += local(cfg, " · tsumugi の出力が届く: {0}/{1} プロジェクト", " · tsumugi's output reaches it in {0}/{1} projects").format(
                    a["reached"], result["projects"])
        out.append(line)
        for metric in METRICS:
            out.append(f"  {local(cfg, *LABELS[metric])} {rate_text(a[metric], metric, cfg)}")
        if a["reached"] == 0 and result["projects"] == 1:
            out.append(local(cfg, '  提案をこのエージェントにも届けるには、.tsumugi/config.toml の [outputs] agents に "{0}" を加えてください。',
                             '  To write proposals for this agent too, add "{0}" to [outputs] agents in .tsumugi/config.toml.').format(a["agent"]))
    out.append(local(cfg, "作業内容や記録の方法が違うため、優劣ではなく傾向として見てください。母数が少ない値は「データ不足」です。",
                     "Tasks and recording differ between agents: read these as tendencies, not a ranking. Small samples show as insufficient data."))
    return out
