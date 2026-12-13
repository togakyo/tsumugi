"""Masking of secrets and personal data before anything is written to disk."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

_BUILTIN: list[tuple[str, str, str]] = [
    # (name, pattern, replacement)
    ("private_key", r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----", "[REDACTED:private_key]"),
    ("github_token", r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b", "[REDACTED:github_token]"),
    ("openai_key", r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}\b", "[REDACTED:api_key]"),
    ("aws_access_key", r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b", "[REDACTED:aws_key]"),
    ("slack_token", r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b", "[REDACTED:slack_token]"),
    ("jwt", r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b", "[REDACTED:jwt]"),
    ("azure_account_key", r"(?i)AccountKey=[A-Za-z0-9+/=]{20,}", "AccountKey=[REDACTED]"),
    ("bearer", r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{16,}", "Bearer [REDACTED]"),
    ("url_credentials", r"(?i)\b([a-z][a-z0-9+.-]*://)[^\s/:@]+:[^\s/@]+@", r"\1[REDACTED]@"),
    (
        "assigned_secret",
        r"(?i)\b(api[_-]?key|secret|token|passwd|password|pwd|access[_-]?key|client[_-]?secret)\b(\s*[:=]\s*)(['\"]?)([^\s'\"]{6,})\3",
        r"\1\2[REDACTED]",
    ),
]

_EMAIL = (r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", "[REDACTED:email]")
_IPV4 = (r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b", "[REDACTED:ip]")


class Redactor:
    def __init__(self, cfg: dict[str, Any] | None = None):
        rcfg = (cfg or {}).get("redact", {})
        rules = list(_BUILTIN)
        if rcfg.get("emails", True):
            rules.append(("email", *_EMAIL))
        if rcfg.get("ip_addresses", False):
            rules.append(("ip", *_IPV4))
        for i, pattern in enumerate(rcfg.get("extra_patterns", []) or []):
            rules.append((f"custom_{i}", str(pattern), "[REDACTED:custom]"))
        self._rules: list[tuple[str, re.Pattern[str], str]] = []
        for name, pattern, repl in rules:
            try:
                self._rules.append((name, re.compile(pattern), repl))
            except re.error:
                continue
        self._home = str(Path.home()) if rcfg.get("home_paths", True) else ""

    def redact(self, text: str) -> tuple[str, int]:
        text, kinds = self.redact_kinds(text)
        return text, sum(kinds.values())

    def redact_kinds(self, text: str) -> tuple[str, dict[str, int]]:
        """Masked text and the number of hits per rule (``email``, ``github_token`` …)."""
        kinds: dict[str, int] = {}
        if not text:
            return text, kinds
        for name, regex, repl in self._rules:
            if name == "assigned_secret":
                text = regex.sub(lambda m, r=repl: self._assigned(m, r, kinds), text)
                continue
            text, n = regex.subn(repl, text)
            if n:
                kinds[name] = kinds.get(name, 0) + n
        if self._home and len(self._home) > 1:
            text = text.replace(self._home, "~")
            text = re.sub(r"/home/[^/\s]+", "/home/<user>", text)
        return text, kinds


    @staticmethod
    def _assigned(match: re.Match[str], repl: str, kinds: dict[str, int]) -> str:
        """Mask every "token: value"; count it as a credential only if the value looks like one.

        Documentation such as "token: Optional Hugging Face token" is masked too, but counted
        as ``assigned_word``.
        """
        value = match.group(4)
        looks_like_key = len(value) >= 16 or (re.search(r"[A-Za-z]", value) and re.search(r"\d", value))
        kind = "assigned_secret" if looks_like_key else "assigned_word"
        kinds[kind] = kinds.get(kind, 0) + 1
        return match.expand(repl)


# Personal data rather than credentials: masked, but not counted as a leaked secret.
PERSONAL_KINDS = frozenset({"email", "ip"})
# Masked but not counted as secrets: personal data and assigned values that read as words.
NOT_SECRET_KINDS = PERSONAL_KINDS | {"assigned_word"}


def redact_text(text: str, cfg: dict[str, Any] | None = None) -> str:
    return Redactor(cfg).redact(text)[0]
