"""Reuse LLM proposals across cycles, and remember an exhausted Copilot quota across runs."""
from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import datetime, timezone
from typing import Any

QUOTA_KEY = "copilot-quota-until"
VERSION = 1  # bump when the prompt or the meaning of cached data changes


def _digits(value: Any) -> str:
    # Counts grow every cycle; a signal whose wording, targets and context are unchanged is the same request.
    return re.sub(r"\d+", "#", str(value))


def cache_key(sig: Any, cfg: dict[str, Any], harness: str, hint: str, system: str, schema: str,
              suggested: str, label: str) -> str:
    data = {k: v for k, v in sig.data.items() if k not in ("variants", "examples")}
    examples = sig.data.get("variants") or sig.data.get("examples") or []
    material = dict(
        version=VERSION, engine=label, language=cfg.get("general", {}).get("language", "ja"),
        signal=sig.id, kind=sig.kind, title=_digits(sig.title), summary=_digits(sig.summary),
        targets=list(sig.targets), data=_digits(json.dumps(data, ensure_ascii=False, sort_keys=True)),
        examples=[_digits(x) for x in examples[:4]], harness=_digits(harness), hint=_digits(hint),
        system=system, schema=schema, suggested=suggested,
    )  # Disabled output kinds are caught when cached data is validated again on reuse.
    encoded = json.dumps(material, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class LLMCache:
    """The latest LLM answer per repository and signal, kept in the local SQLite meta table."""

    def __init__(self, store: Any, repo: str, days: int, force: bool = False, now: float | None = None):
        self.store = store
        self.prefix = f"llm-cache:{repo}:"
        self.ttl = max(0, int(days)) * 86400
        self.force = force
        self.now = time.time() if now is None else now

    def _entry(self, signal_id: str) -> dict[str, Any] | None:
        try:
            entry = json.loads(self.store.get_meta(self.prefix + signal_id) or "null")
        except ValueError:
            return None
        return entry if isinstance(entry, dict) else None

    def lookup(self, signal_id: str, key: str) -> tuple[str, dict[str, Any] | None]:
        """(state, data). state: off (disabled), new, changed (different input or expired), hit, or forced.
        With force, data is the answer that would have been reused, kept as a fallback for a failed request."""
        if not self.ttl:
            return "off", None
        entry = self._entry(signal_id)
        fresh = entry is not None and isinstance(entry.get("ts"), (int, float)) and self.now - entry["ts"] < self.ttl
        data = entry["data"] if fresh and entry.get("key") == key and isinstance(entry.get("data"), dict) else None
        if self.force:
            return "forced", data
        if entry is None:
            return "new", None
        return ("hit", data) if data is not None else ("changed", None)

    def save(self, signal_id: str, key: str, data: dict[str, Any]) -> None:
        if self.ttl:
            self.store.set_meta(self.prefix + signal_id, json.dumps(
                {"key": key, "ts": self.now, "data": data}, ensure_ascii=False))

    def prune(self) -> None:
        stale = []
        for name, raw in self.store.meta_prefix(self.prefix).items():
            try:
                ts = json.loads(raw).get("ts")
            except (ValueError, AttributeError):
                ts = None
            if not self.ttl or not isinstance(ts, (int, float)) or self.now - ts >= self.ttl:
                stale.append(name)
        self.store.delete_meta(stale)


def next_quota_reset(now: float) -> float:
    """Copilot monthly allowances reset on the first day of the month at 00:00 UTC."""
    day = datetime.fromtimestamp(now, timezone.utc)
    year, month = (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)
    return datetime(year, month, 1, tzinfo=timezone.utc).timestamp()


def quota_paused_until(store: Any, now: float | None = None) -> float:
    try:
        until = float(store.get_meta(QUOTA_KEY, "0") or 0)
    except ValueError:
        return 0.0
    return until if until > (time.time() if now is None else now) else 0.0


def pause_quota(store: Any, until: float) -> None:
    store.set_meta(QUOTA_KEY, str(until))


def resume_quota(store: Any) -> None:
    store.delete_meta([QUOTA_KEY])
