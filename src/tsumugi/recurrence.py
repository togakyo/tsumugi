"""Per-proposal recurrence: did the signal behind a deployed proposal occur less often afterwards?

Descriptive only. Equal windows before and after each deployment (up to 14 days each), sessions that span
the deployment excluded, the same matching rules as signal extraction. Causation is never claimed."""
from __future__ import annotations

import hashlib
import json
import time
from typing import Any

from .language import local
from .lifecycle import history
from .signals import _directive_items, _legacy_start, build_sessions
from .textutil import directive_sentences, followup_kind, keyword_sim, keywords, sentences, shell_head

WINDOW = 14 * 86400
HORIZON = 90 * 86400  # deployments older than this are no longer measured
LIMIT = 20
MINIMUM = 3  # sessions and base count needed on each side
KEY = "deployment-basis:"


def _h(text: Any) -> str:
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()[:16]


def _keysets(texts: list[str]) -> list[list[str]]:
    return [sorted({_h(k) for k in keywords(t)}) for t in texts if t and keywords(t)]


def basis(signal: dict[str, Any]) -> dict[str, Any] | None:
    """What identifies a signal's occurrences. Only hashes are kept, so no conversation text outlives
    event retention."""
    kind, data = signal.get("kind"), signal.get("data") or {}
    if kind in ("correction", "review_feedback"):
        keys = _keysets([data.get("rule") or ""] + list(data.get("variants") or []))
    elif kind == "recurring_prompt":
        keys = _keysets(list(data.get("examples") or []))
    elif kind == "tool_failure":
        return dict(kind=kind, tool=data.get("tool") or "?", head=_h(data.get("command_head") or ""))
    elif kind == "permission_friction":
        return dict(kind=kind, key=_h(data.get("key") or ""))
    elif kind in ("verification_gap", "routine_followup"):
        return dict(kind=kind)
    else:
        return None  # repeated commands keep running after a skill or CI is added; not a recurrence
    return dict(kind=kind, keys=keys) if keys else None


def _signal_index(repo) -> dict[str, dict[str, Any]]:
    from .service import _signals
    try:
        return _signals(repo)
    except (ValueError, OSError):
        return {}


def remember(store, repo, op: str, proposals) -> None:
    """Right after a deployment, keep what identifies each proposal's signal, before it can disappear."""
    if not op:
        return
    signals = _signal_index(repo)
    found = {}
    for p in proposals:
        for sid in p.evidence:
            item = basis(signals.get(sid) or {})
            if item:
                found[p.fingerprint()] = item
                break
    if found:
        store.set_meta(KEY + op, json.dumps(found, sort_keys=True))


def fill_missing(store, repo, cfg, now: float | None = None) -> None:
    """For deployments made by older versions: take the basis from current proposals and signals."""
    now = time.time() if now is None else now
    ops = [d for d in history(store, repo)["deployments"]
           if d["status"] == "applied" and now - d["ts"] < HORIZON and not store.get_meta(KEY + d["id"])]
    if not ops:
        return
    from .service import ReadService
    try:
        proposals = {p.fingerprint(): p for p in ReadService(repo)._proposals(cfg)}
    except (ValueError, OSError):
        return
    for op in ops:
        owners = {entry["proposal"][0] for entry in op["manifest"].values() if entry.get("proposal")}
        remember(store, repo, op["id"], [proposals[fp] for fp in sorted(owners) if fp in proposals])


def _similar(text: str, keysets: list[list[str]], threshold: float, mode: str) -> bool:
    kw = {_h(k) for k in keywords(text)}
    return bool(kw) and any(keyword_sim(kw, set(ks), mode) >= threshold for ks in keysets)


def _count(item: dict[str, Any], events: list[dict[str, Any]], cfg: dict[str, Any]) -> dict[str, Any]:
    sessions = build_sessions(events)
    # Approvals and nudges are not counted as prompts, so a user who stops correcting and only says
    # "continue" does not make a correction look rarer.
    prompts = sum(not followup_kind(text) for s in sessions.values() for _, text in s.prompts)
    kind, hits, base, unit = item["kind"], [], prompts, "prompts"
    if kind == "correction":
        hits = [sid for sent, sid, _ in _directive_items(sessions) if _similar(sent, item["keys"], 0.5, "overlap")]
    elif kind == "review_feedback":
        comments = [e for e in events if e.get("event") == "review_comment"]
        base, unit = len(comments), "reviews"
        for e in comments:
            text = e.get("text") or ""
            if any(_similar(s, item["keys"], 0.5, "overlap") for s in directive_sentences(text) or [text[:200]]):
                hits.append(e.get("session_id") or "")
    elif kind == "recurring_prompt":
        for s in sessions.values():
            for _, text in s.prompts:
                parts, directives = sentences(text), directive_sentences(text)
                if text.lstrip().startswith("/tsumugi") or (parts and len(directives) * 2 >= len(parts)):
                    continue  # the same filter as signal extraction
                if _similar(text, item["keys"], 0.45, "jaccard"):
                    hits.append(s.id)
    elif kind == "tool_failure":
        shell = item["head"] != _h("")
        base, unit = 0, "runs" if shell else "tool_calls"
        for s in sessions.values():
            for f in s.failures:
                head = shell_head(f["command"], 2) if f["command"] else ""
                if (f["tool"] or "?") == item["tool"] and _h(head) == item["head"]:
                    hits.append(s.id)
            base += sum(_h(shell_head(cmd, 2)) == item["head"] for _, cmd, _ in s.commands) if shell else 0
        if not shell:
            base = sum(e.get("event") in ("tool_post", "tool_fail") for e in events)
    elif kind == "permission_friction":
        for s in sessions.values():
            for p in s.permissions:
                head = shell_head(p["command"], 2) if p["command"] else ""
                if _h(head or p["tool"] or "?") == item["key"]:
                    hits.append(s.id)
    elif kind == "routine_followup":
        hits = [s.id for s in sessions.values() for _, text in s.prompts if followup_kind(text)]
        base = sum(len(s.prompts) for s in sessions.values())
    elif kind == "verification_gap":
        from .insights import _rates
        rates = _rates(events, cfg["analysis"]["verify_patterns"])
        hits, base, unit = ["gap"] * (rates["edited"] - rates["verified"]), rates["edited"], "edited_sessions"
    return dict(count=len(hits), base=base, unit=unit, sessions=len(sessions))


def _verdict(before: dict[str, Any], after: dict[str, Any]) -> str:
    if min(before["sessions"], after["sessions"], before["base"], after["base"]) < MINIMUM or before["count"] < 2:
        return "insufficient"
    # Improving means the rate at least halved; a small drop is not called an improvement.
    return "improving" if after["count"] * before["base"] * 2 <= before["count"] * after["base"] else "not_improving"


def measure(store, repo, cfg, now: float | None = None) -> list[dict[str, Any]]:
    now = time.time() if now is None else now
    ops = [d for d in history(store, repo)["deployments"]
           if d["status"] == "applied" and now - d["ts"] < HORIZON][:LIMIT]
    if not ops:
        return []
    states = {r["fingerprint"]: r for r in store.proposals(str(repo))}
    since = min(d["ts"] for d in ops) - WINDOW
    events = [e for e in store.events(str(repo), since) if not _legacy_start(e)]
    results = []
    for op in ops:
        try:
            bases = json.loads(store.get_meta(KEY + op["id"]) or "{}")
        except ValueError:
            bases = {}
        pivot, window = op["ts"], max(0.0, min(WINDOW, now - op["ts"]))
        before = [e for e in events if pivot - window <= e["ts"] < pivot]
        after = [e for e in events if pivot <= e["ts"] < pivot + window]
        shared = {e["session_id"] for e in before} & {e["session_id"] for e in after}
        before = [e for e in before if e["session_id"] and e["session_id"] not in shared]
        after = [e for e in after if e["session_id"] and e["session_id"] not in shared]
        owners = sorted({entry["proposal"][0] for entry in op["manifest"].values() if entry.get("proposal")})
        for fp in owners:
            row = states.get(fp) or {}
            item = dict(deployment=op["id"], ts=pivot, seconds=int(window), proposal=row.get("id", ""), fingerprint=fp,
                        title=row.get("title", ""), kind=row.get("kind", ""), signal="", verdict="unmeasured")
            if isinstance(bases.get(fp), dict) and bases[fp].get("kind"):
                b = bases[fp]
                a, c = _count(b, before, cfg), _count(b, after, cfg)
                item.update(signal=b["kind"], before=a, after=c, verdict=_verdict(a, c))
            results.append(item)
    return results


VERDICTS = {"improving": ("✓ 改善傾向", "✓ Improving"), "not_improving": ("△ 改善未確認", "△ No clear improvement"),
            "insufficient": ("· データ不足", "· Insufficient data"), "unmeasured": ("· 個別測定なし", "· Not measured")}
METRICS = {"correction": ("同じ指摘", "Same correction"), "review_feedback": ("同じレビュー指摘", "Same review comment"),
           "recurring_prompt": ("同じ依頼", "Same request"), "tool_failure": ("失敗", "Failures"),
           "permission_friction": ("承認要求", "Approval requests"),
           "routine_followup": ("確認・継続だけの指示", "Prompts that only approve or continue"),
           "verification_gap": ("検証なしの編集セッション", "Edited sessions without verification")}
UNITS = {"prompts": ("プロンプト", "prompts"), "reviews": ("レビューコメント", "review comments"),
         "runs": ("実行", "runs"), "tool_calls": ("ツール呼び出し", "tool calls"),
         "edited_sessions": ("編集セッション", "edited sessions")}


def describe(item: dict[str, Any], cfg=None) -> list[str]:
    lines = [f"{local(cfg, *VERDICTS[item['verdict']])} · {item['title'] or item['proposal']} ({item['proposal']})"]
    if "before" in item:
        a, c = item["before"], item["after"]
        unit = local(cfg, *UNITS[a["unit"]])
        days = item["seconds"] / 86400
        lines.append(local(cfg, "{0} {1}/{2} {3} → {4}/{5} {3}（前後各 {6} 日・セッション {7} → {8}）",
                           "{0} {1}/{2} {3} → {4}/{5} {3} ({6} days each side · sessions {7} → {8})").format(
            local(cfg, *METRICS[item["signal"]]), a["count"], a["base"], unit, c["count"], c["base"],
            f"{days:.0f}" if days >= 1 else f"{days:.1f}", a["sessions"], c["sessions"]))
    if item["verdict"] == "not_improving":
        lines.append(local(cfg, "指示の内容や適用範囲の見直しを検討してください。", "Consider revising its wording or scope."))
    return lines
