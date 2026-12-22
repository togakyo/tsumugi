"""Pre-evaluation: before a proposal is approved, what the saved records say about its likely effect.

Descriptive, never causal. It answers what the records can: does the output reach the agents whose
sessions produced the evidence, has the problem stopped occurring, do existing instructions already say it,
how much it adds to every conversation, and can its effect be measured after applying. Only counts per
agent leave this module, never session IDs or conversation text."""
from __future__ import annotations

import json
import time
from collections import Counter
from pathlib import Path
from typing import Any

from .agentlogs import claude_home
from .language import local

DAY = 86400
QUIET = 5        # later sessions without the signal before it counts as no longer occurring
QUIET_DAYS = 7   # and the days since it last occurred
GLOBAL = ("", "**", "**/*", "*")
AGENTS = {"claude": "Claude Code", "codex": "Codex", "copilot": "Copilot"}
LEVELS = ("ok", "info", "check", "low")
MARKS = {"ok": "✓", "info": "·", "check": "△", "low": "⚠"}
# Where each agent reads guidance of this kind. tsumugi only names these files, it never writes them.
WHERE = {"instruction": {"claude": ["CLAUDE.md", ".claude/rules/"], "codex": ["AGENTS.md"]},
         "skill": {"claude": [".claude/skills/"], "codex": [".agents/skills/"]}}


def _agent(source: str, fmt: str, upper: int, lower: int, claude: int) -> str | None:
    if source == "claude-code-log":
        return "claude"
    if source == "codex-log":
        return "codex"
    if source == "copilot-session":
        return "copilot"
    if source == "hook":
        if fmt == "camel":
            return "copilot"  # Copilot CLI sends camelCase payloads
        if claude or upper:
            return "claude"   # Claude Code: its transcripts, and tools named Bash, Edit, Read…
        if lower:
            return "copilot"  # VS Code: run_in_terminal, editFiles…
    return None


def sessions(store, repo) -> dict[str, dict[str, Any]]:
    """Each session's agent, when its records say so, and when it started and ended."""
    transcripts = str(claude_home() / "projects")
    rows = store.conn.execute(
        "SELECT session_id, source, format, MIN(ts), MAX(ts), MAX(tool_name GLOB '[A-Z]*'),"
        " MAX(tool_name GLOB '[a-z]*' AND tool_name NOT GLOB 'mcp__*'), MAX(instr(COALESCE(extra, ''), ?) > 0)"
        " FROM events WHERE repo=? AND session_id<>'' AND ts IS NOT NULL GROUP BY session_id, source, format",
        (transcripts, str(repo)))
    found: dict[str, dict[str, Any]] = {}
    for sid, source, fmt, first, last, upper, lower, claude in rows:
        s = found.setdefault(sid, dict(agent=None, first=first, last=last, review=False))
        s["first"], s["last"] = min(s["first"], first), max(s["last"], last)
        s["agent"] = s["agent"] or _agent(source or "", fmt or "", upper or 0, lower or 0, claude or 0)
        s["review"] = s["review"] or source == "github"
    return found


def generated(repo) -> float | None:
    """When signals.json was written: sessions after that were not analyzed yet."""
    try:
        value = json.loads((Path(repo) / ".tsumugi" / "signals.json").read_text(encoding="utf-8")).get("generated")
    except (OSError, ValueError, AttributeError):
        return None
    return float(value) if isinstance(value, (int, float)) else None


def _readers(targets) -> set[str]:
    from .audit import readers
    return set().union(*(readers(rel) for rel in targets)) & set(AGENTS)


def _reach(p, targets, evidence, found, since) -> dict[str, Any] | None:
    if p.kind == "workflow":
        return None  # CI runs on every change, whichever agent made it
    readers = _readers(targets)
    counts, basis = Counter(found[s]["agent"] for s in evidence if s in found and found[s]["agent"]), "evidence"
    if not counts:  # an initial design, or evidence without a known agent: who works in this project at all
        counts, basis = Counter(s["agent"] for s in found.values() if s["agent"] and s["last"] >= since), "project"
    if not counts:
        return None
    missed = sorted(a for a in counts if a not in readers)
    level = "ok" if not missed else "low" if len(missed) == len(counts) else "check"
    return dict(check="reach", level=level, basis=basis, readers=sorted(readers),
                agents=dict(sorted(counts.items(), key=lambda x: (-x[1], x[0]))), missed=missed,
                where={a: WHERE[p.kind][a] for a in missed if a in WHERE.get(p.kind, {})})


def _recent(p, signals, evidence, found, analyzed, now) -> dict[str, Any] | None:
    kinds = {signals[s].get("kind") for s in p.evidence if s in signals}
    known = [found[s] for s in evidence if s in found]
    if not known or not analyzed or kinds <= {"review_feedback"}:
        return None  # pull request reviews come at their own pace
    last = max(s["last"] for s in known)
    # Only sessions the last analysis saw, so a quiet week or a fresh session is not mistaken for a fix.
    later = sum(sid not in evidence and not s["review"] and last < s["first"] <= analyzed for sid, s in found.items())
    level = "low" if later >= QUIET and analyzed - last >= QUIET_DAYS * DAY else "ok"
    return dict(check="recent", level=level, later=later, days=max(0, int((now - last) // DAY)))


def _user_agents() -> dict[str, str]:
    from .common import display, user_files
    return {display(path): agent for agent, path in user_files()}


def _rules(matches, readers) -> list[dict[str, Any]]:
    from .audit import readers as who
    checks = []
    same = [m["path"] for m in matches if m["kind"] == "重複候補"]
    if same:
        user = _user_agents()
        covered = set().union(*(who(path) | ({user[path]} if path in user else set()) for path in same))
        # Saying it again only helps agents that do not read the existing copy.
        level = "low" if readers and readers <= covered else "check"
        checks.append(dict(check="covered", level=level, count=len(same)))
    opposite = [m for m in matches if m["kind"] == "矛盾候補"]
    if opposite:
        checks.append(dict(check="conflict", level="check", count=len(opposite)))
    return checks


def verdict(checks) -> str:
    worst = max((LEVELS.index(c["level"]) for c in checks), default=0)
    return {3: "low", 2: "check"}.get(worst, "ok")


def quick(p, row, signals, context) -> dict[str, Any] | None:
    """The checks cheap enough for every listed proposal; priority uses them."""
    if context is None or row["deploy_status"] == "applied" or not row["targets"]:
        return None
    found, now = context["sessions"], context["now"]
    evidence = {sid for s in p.evidence if s in signals and isinstance(signals[s].get("sessions"), list)
                for sid in signals[s]["sessions"] if isinstance(sid, str)}
    checks = [c for c in (_reach(p, row["targets"], evidence, found, context["since"]),
                          _recent(p, signals, evidence, found, context["generated"], now)) if c]
    checks += _rules(row["matches"], _readers(row["targets"]))
    return dict(verdict=verdict(checks), checks=checks)


def flagged(row, check: str) -> bool:
    evaluation = row.get("evaluation") or {}
    return any(c["check"] == check and c["level"] == "low" for c in evaluation.get("checks", ()))


def _cost(repo, p, targets) -> dict[str, Any] | None:
    if p.kind != "instruction" or (p.apply_to or "").strip() not in GLOBAL:
        return None  # skills, prompts and scoped instructions load only when needed
    from .audit import TOTAL_LIMIT, collect, readers, tokens
    from .inventory import read_frontmatter
    agents = _readers(targets)
    added = tokens(p.content)
    try:
        total = sum(tokens(read_frontmatter(f["text"])[1]) for f in collect(repo)
                    if f["always"] and readers(f["path"]) & agents)
    except (OSError, ValueError):
        return None
    return dict(check="cost", level="check" if total + added > TOTAL_LIMIT else "info",
                tokens=added, total=total, limit=TOTAL_LIMIT, agents=sorted(agents))


def _same(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if a.get("kind") != b.get("kind"):
        return False
    if "keys" in a:  # the same correction or request, even if its wording grew since
        return bool({tuple(k) for k in a["keys"]} & {tuple(k) for k in b.get("keys", ())})
    return a == b


def _measured(store, repo, cfg, p, signals, now) -> list[dict[str, Any]]:
    from .recurrence import KEY, MINIMUM, WINDOW, _count, basis, measure
    from .signals import _legacy_start
    item = next((b for b in (basis(signals[s]) for s in p.evidence if s in signals) if b), None)
    if item is None:
        reason = "kind" if any(s in signals for s in p.evidence) else "no_signal"
        return [dict(check="unmeasured", level="info", reason=reason)]
    events = [e for e in store.events(str(repo), now - WINDOW)
              if e["ts"] < now and e.get("session_id") and not _legacy_start(e)]
    count = _count(item, events, cfg)
    # The same bar as the measurement after applying (recurrence._verdict), on the 14 days it will compare with.
    sufficient = count["count"] >= 2 and count["sessions"] >= MINIMUM and count["base"] >= MINIMUM
    checks = [dict(check="baseline", level="info", signal=item["kind"], sufficient=sufficient, **count)]
    for result in measure(store, repo, cfg, now):
        if result["verdict"] != "not_improving":
            continue
        try:
            bases = json.loads(store.get_meta(KEY + result["deployment"]) or "{}")
        except ValueError:
            continue
        earlier = bases.get(result.get("fingerprint", ""))
        if isinstance(earlier, dict) and _same(item, earlier):
            checks.append(dict(check="previous", level="check", proposal=result["proposal"], ts=result["ts"]))
            break
    return checks


def full(store, repo, cfg, p, row, signals, now: float | None = None) -> dict[str, Any] | None:
    """For one proposal's details: adds the cost per conversation, the measurement baseline and earlier results."""
    evaluation = row.get("evaluation")
    if evaluation is None:
        return None
    now = time.time() if now is None else now
    checks = list(evaluation["checks"])
    if cost := _cost(repo, p, row["targets"]):
        checks.append(cost)
    checks += _measured(store, repo, cfg, p, signals, now)
    return dict(verdict=verdict(checks), checks=checks)


VERDICTS = {"low": ("⚠ 効果が薄い可能性", "⚠ Possibly low effect"), "check": ("△ 確認が必要", "△ Worth a closer look"),
            "ok": ("✓ 目立った問題なし", "✓ No concerns found")}


def _agents(counts: dict[str, int], cfg) -> str:
    return local(cfg, "・", ", ").join(local(cfg, "{0} {1} セッション", "{0} {1} session(s)").format(AGENTS[a], n)
                                       for a, n in counts.items())


def _names(agents, cfg) -> str:
    return local(cfg, "・", ", ").join(AGENTS[a] for a in agents) or local(cfg, "どのエージェントも", "no agent")


def lines(evaluation: dict[str, Any] | None, cfg=None) -> list[str]:
    """Mirrored in app.js (evaluationLines)."""
    if not evaluation:
        return []
    from .recurrence import METRICS, UNITS
    out = [local(cfg, "事前評価: ", "Pre-evaluation: ") + local(cfg, *VERDICTS[evaluation["verdict"]])]
    for c in evaluation["checks"]:
        mark, kind = MARKS[c["level"]], c["check"]
        if kind == "reach":
            seen = (local(cfg, "根拠", "evidence") if c["basis"] == "evidence"
                    else local(cfg, "このプロジェクトの記録", "this project's records"))
            if not c["readers"]:
                text = local(cfg, "出力先を読み込むエージェントはありません（{0}: {1}）。", "No agent reads the output ({0}: {1}).").format(
                    seen, _agents(c["agents"], cfg))
            elif not c["missed"]:
                text = local(cfg, "出力先は {0} が読みます（{1}: {2}）。", "The output is read by {0} ({1}: {2}).").format(
                    _names(c["readers"], cfg), seen, _agents(c["agents"], cfg))
            else:
                text = local(cfg, "出力先を読むのは {0} だけです。{1}は {2}で、{3} には届きません。",
                             "Only {0} reads the output. The {1} is {2}; it does not reach {3}.").format(
                    _names(c["readers"], cfg), seen, _agents(c["agents"], cfg), _names(c["missed"], cfg))
                for agent, where in c["where"].items():
                    text += local(cfg, "{0} は {1} から読み込みます。", " {0} reads {1}.").format(
                        AGENTS[agent], local(cfg, "・", " or ").join(where))
        elif kind == "recent":
            days = (local(cfg, "{0} 日前", "{0} days ago").format(c["days"]) if c["days"]
                    else local(cfg, "24時間以内", "within a day"))
            text = (local(cfg, "最後の発生は {0}です。", "Last seen {0}.").format(days) if c["level"] == "ok" else local(
                cfg, "最後の発生（{0}）より後の {1} セッションでは起きていません。すでに解消している可能性があります。",
                "Not seen in the {1} sessions since it last occurred ({0}). It may already be resolved.").format(days, c["later"]))
        elif kind == "covered":
            text = (local(cfg, "出力先を読むエージェントは、同じ内容の指示をすでに読んでいます（重複候補 {0} 件）。",
                          "The agents that read the output already read the same guidance ({0} possible duplicate(s)).")
                    if c["level"] == "low" else
                    local(cfg, "同じ内容の指示がありますが、読むエージェントが異なります（重複候補 {0} 件）。",
                          "Similar guidance exists, read by other agents ({0} possible duplicate(s)).")).format(c["count"])
        elif kind == "conflict":
            text = local(cfg, "矛盾する可能性のある指示があります（{0} 件）。", "Possibly contradicting guidance ({0}).").format(c["count"])
        elif kind == "cost":
            text = (local(cfg, "毎回読み込まれる指示が約 {0} トークン増えます（{1} が毎回読む指示は現在 約 {2} トークン）。",
                          "Adds about {0} tokens to every conversation ({1} already load about {2}).") if c["total"] else
                    local(cfg, "毎回読み込まれる指示が約 {0} トークン増えます（{1} が毎回読む指示は今はありません）。",
                          "Adds about {0} tokens to every conversation (nothing else is loaded every time for {1}).")).format(
                c["tokens"], _names(c["agents"], cfg), c["total"])
            if c["level"] == "check":
                text += local(cfg, "合計が目安の {0} トークンを超えます。", " The total exceeds the {0}-token guideline.").format(c["limit"])
        elif kind == "baseline":
            basis = "{0} {1}/{2} {3} · {4}".format(local(cfg, *METRICS[c["signal"]]), c["count"], c["base"], local(cfg, *UNITS[c["unit"]]),
                                                 local(cfg, "{0} セッション", "{0} session(s)").format(c["sessions"]))
            text = (local(cfg, "適用後の効果を測定できます。比較の基準（直近14日）: {0}", "Its effect can be measured after applying. "
                          "Baseline (last 14 days): {0}") if c["sufficient"] else
                    local(cfg, "直近14日の記録（{0}）では、適用後の測定は「データ不足」になる見込みです。",
                          "With the last 14 days ({0}), the measurement after applying would show insufficient data.")).format(basis)
        elif kind == "unmeasured":
            text = (local(cfg, "この種類のシグナルは、適用後の再発を測定しません。", "This kind of signal is not measured after applying.")
                    if c["reason"] == "kind" else
                    local(cfg, "シグナル由来でないため、適用後の個別測定はありません。", "Not derived from a signal, so it is not measured after applying."))
        elif kind == "previous":
            text = local(cfg, "同じシグナルで以前に適用した提案（{0}、{1}）は改善未確認です。同じ書き方では効果が出ない可能性があります。",
                         "An earlier proposal for the same signal ({0}, {1}) showed no clear improvement. The same wording may not help.").format(
                c["proposal"], time.strftime("%Y-%m-%d", time.localtime(c["ts"])))
        else:
            continue
        out.append(f"  {mark} {text}")
    return out
