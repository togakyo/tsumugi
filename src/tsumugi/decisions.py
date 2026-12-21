"""Review decisions besides approval: rejection with a reason, snoozing, and restoring either.

A rejection suppresses the proposal's signals unless the reason is "poor": then only this version is
rejected and the next generation is told why. A snooze hides the proposal, and any proposal from the same
signals, until a date. Records live in the local SQLite meta table so a decision can be undone after the
proposal has left proposals.json."""
from __future__ import annotations

import json
import time
from typing import Any

from .language import local
from .lifecycle import sync

REASONS = ("covered", "unneeded", "false-signal", "poor")
REASON_LABELS = {
    "covered": ("既存の指示で対応済み", "Already covered"),
    "unneeded": ("このプロジェクトでは不要", "Not needed here"),
    "false-signal": ("シグナルの検出が誤り", "Wrong signal"),
    "poor": ("提案内容を作り直す", "Regenerate"),
    "": ("理由なし", "No reason"),
}


def _prefix(repo) -> str:
    return f"decision:{repo}:"


def _save(store, repo, p, action: str, reason: str = "", until: float | None = None) -> dict[str, Any]:
    record = dict(action=action, reason=reason, id=p.id, fingerprint=p.fingerprint(), title=p.title, kind=p.kind,
                  signals=list(p.evidence), ts=time.time(), until=until)
    store.set_meta(_prefix(repo) + p.fingerprint(), json.dumps(record, ensure_ascii=False))
    return record


def records(store, repo, now: float | None = None) -> list[dict[str, Any]]:
    """Current rejections and unexpired snoozes, newest first."""
    now = time.time() if now is None else now
    out = []
    for raw in store.meta_prefix(_prefix(repo)).values():
        try:
            record = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(record, dict) or record.get("action") not in ("rejected", "snoozed"):
            continue
        if record["action"] == "snoozed" and not (record.get("until") or 0) > now:
            continue
        out.append(record)
    return sorted(out, key=lambda r: -float(r.get("ts") or 0))


def snoozes(store, repo, now: float | None = None) -> tuple[dict[str, float], dict[str, float]]:
    """Active snoozes by proposal fingerprint and by signal ID."""
    by_fp, by_signal = {}, {}
    for record in records(store, repo, now):
        if record["action"] == "snoozed":
            by_fp[record["fingerprint"]] = record["until"]
            for sid in record.get("signals") or []:
                by_signal[sid] = max(by_signal.get(sid, 0), record["until"])
    return by_fp, by_signal


def reject(store, repo, p, cfg, reason: str = "") -> dict[str, Any]:
    if reason and reason not in REASONS:
        raise ValueError(f"unknown reason: {reason}")
    sync(store, repo, p, cfg)
    store.set_status_by_id(p.fingerprint(), "rejected", str(repo))
    if reason != "poor":
        for sid in p.evidence:
            store.set_meta(f"rejected-signal:{repo}:{sid}", "1")
    return _save(store, repo, p, "rejected", reason)


def snooze(store, repo, p, cfg, days: int) -> dict[str, Any]:
    if not 1 <= int(days) <= 365:
        raise ValueError("days must be between 1 and 365")
    sync(store, repo, p, cfg)
    store.note_review(p.fingerprint(), "snoozed", str(repo))
    return _save(store, repo, p, "snoozed", until=time.time() + int(days) * 86400)


def restore(store, repo, ident: str, current=()) -> dict[str, Any]:
    """Undo a rejection or snooze by proposal ID or fingerprint, even if the proposal is no longer listed."""
    found = [r for r in records(store, repo) if ident in (r["id"], r["fingerprint"])]
    if found:
        record = found[0]
        store.delete_meta([_prefix(repo) + record["fingerprint"]])
        signals = record.get("signals") or []
    else:  # a rejection made before reasons were recorded
        row = next((r for r in store.proposals(str(repo)) if ident in (r["id"], r["fingerprint"])
                    and r["review_status"] == "rejected"), None)
        if row is None:
            raise ValueError(f"no rejected or snoozed proposal: {ident}")
        record = dict(action="rejected", reason="", id=row["id"], fingerprint=row["fingerprint"], title=row["title"])
        signals = next((list(p.evidence) for p in current if p.fingerprint() == row["fingerprint"]), [])
    if record["action"] == "rejected":
        store.set_status_by_id(record["fingerprint"], "pending", str(repo))
        still = {sid for r in records(store, repo) if r["action"] == "rejected" and r.get("reason") != "poor"
                 for sid in r.get("signals") or []}
        store.delete_meta([f"rejected-signal:{repo}:{sid}" for sid in signals if sid not in still])
    else:
        store.note_review(record["fingerprint"], "restored", str(repo))
    return record


def poor_hints(store, repo, cfg) -> dict[str, str]:
    """Tell the next generation which earlier proposal for a signal was rejected as insufficient."""
    hints = {}
    for record in records(store, repo):
        if record["action"] == "rejected" and record.get("reason") == "poor":
            text = local(cfg, "前回の提案「{0}」は内容が不十分として却下されました。種類や書き方を変えて提案してください。",
                         'An earlier proposal, "{0}", was rejected as insufficient. Propose a different kind or wording.'
                         ).format(record.get("title", ""))
            for sid in record.get("signals") or []:
                hints[sid] = text
    return hints


def reason_label(reason: str, cfg=None) -> str:
    return local(cfg, *REASON_LABELS.get(reason or "", REASON_LABELS[""]))
