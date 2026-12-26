"""Proposal model, validation and the JSON schema shared with LLMs and VS Code."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any

from .redact import Redactor
from .textutil import norm, slugify, stable_id

KINDS = ("instruction", "skill", "prompt", "workflow", "hook", "harness")
RISKS = ("low", "medium", "high")
WORKFLOW_TRIGGERS = ("pull_request", "schedule", "workflow_dispatch")
WORKFLOW_OUTPUTS = ("comment", "issue", "pull_request")
HOOK_EVENTS = ("sessionStart", "userPromptSubmitted", "preToolUse", "postToolUse", "agentStop", "sessionEnd", "errorOccurred")
CONTENT_LIMITS = {"instruction": 4000, "skill": 8000, "prompt": 6000, "workflow": 6000, "hook": 2000, "harness": 6000}

SCHEMA_EXAMPLE: dict[str, Any] = {
    "kind": "instruction | skill | workflow | hook | harness",
    "slug": "kebab-case-ascii-name",
    "title": "短いタイトル",
    "rationale": "なぜ必要か。証拠（回数・セッション数）に基づいて1〜2文",
    "apply_to": "instructionのみ: 対象ファイルのglob（例: src/**/*.cpp）",
    "content": "Markdown本文。instruction は命令形の箇条書き、skill は『いつ使うか』『手順』を含める",
    "workflow": {
        "trigger": "pull_request | schedule | workflow_dispatch",
        "schedule": "daily | weekly（scheduleのとき）",
        "task": "CIでCopilotに任せる作業の指示（Markdown）",
        "bash_allow": ["許可するコマンド（例: cmake --build build）"],
        "output": "comment | issue | pull_request",
    },
    "hook": {"event": "agentStop | postToolUse | ...", "command": "実行するコマンド", "timeout": 60},
    "risk": "low | medium | high",
    "confidence": 0.7,
}


def schema_json(cfg=None) -> str:
    from .language import english
    schema = SCHEMA_EXAMPLE
    if english(cfg):
        schema = dict(schema, language="en", title="Short title", rationale="One or two sentences with counts and sessions",
                      apply_to="File glob for instructions only, e.g. src/**/*.cpp",
                      content="Markdown. Use imperative bullets for instructions and steps for skills.",
                      workflow=dict(schema["workflow"], schedule="daily | weekly (for schedule triggers)",
                                    task="CI task for Copilot in Markdown", bash_allow=["Allowed command, e.g. make test"]),
                      hook=dict(schema["hook"], command="Command to run"))
    return json.dumps(schema, ensure_ascii=False, indent=2)


@dataclass
class Proposal:
    kind: str
    title: str
    slug: str
    content: str = ""
    rationale: str = ""
    apply_to: str = ""
    evidence: list[str] = field(default_factory=list)
    dimensions: list[str] = field(default_factory=list)
    risk: str = "low"
    confidence: float = 0.5
    engine: str = "heuristic"
    workflow: dict[str, Any] = field(default_factory=dict)
    hook: dict[str, Any] = field(default_factory=dict)
    id: str = ""
    language: str = "ja"
    title_is_example: bool = False

    def __post_init__(self) -> None:
        if not self.id:
            self.id = "p-" + self.fingerprint()[:8]

    def fingerprint(self) -> str:
        return stable_id(self.kind, self.slug, norm(self.title), length=16)

    def to_dict(self) -> dict[str, Any]:
        fields = asdict(self)
        # Keep existing Japanese proposal revisions byte-for-byte compatible.
        if self.language == "ja":
            fields.pop("language")
        if not self.title_is_example:
            fields.pop("title_is_example")  # Preserve revisions of existing proposals.
        return fields


def _clean_slug(value: Any, kind: str, title: str) -> str:
    slug = re.sub(r"[^a-z0-9-]+", "-", str(value or "").lower()).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)[:48].strip("-")
    if len(slug) < 3:
        slug = slugify(title, f"{kind}-{stable_id(kind, title, length=6)}")
    return slug


def _str(value: Any, limit: int = 400) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else str(value)
    return value.strip()[:limit]


def from_dict(data: dict[str, Any], engine: str = "llm", redactor: Redactor | None = None) -> Proposal:
    """Coerce and validate an LLM- or human-produced proposal. Raises ValueError."""
    if not isinstance(data, dict):
        raise ValueError("proposal must be a JSON object")
    kind = _str(data.get("kind"), 20).lower().split("|")[0].strip()
    if kind not in KINDS:
        raise ValueError(f"unknown kind: {kind!r}")
    title = _str(data.get("title"), 120)
    if not title:
        raise ValueError("title is required")
    content = data.get("content") or ""
    if isinstance(content, list):
        content = "\n".join(f"- {c}" if not str(c).lstrip().startswith(("-", "#", "*")) else str(c) for c in content)
    content = str(content).strip()
    if len(content) > CONTENT_LIMITS[kind]:
        content = content[: CONTENT_LIMITS[kind]] + "\n…"
    risk = _str(data.get("risk"), 10).lower() or "low"
    if risk not in RISKS:
        risk = "medium"
    try:
        confidence = max(0.0, min(1.0, float(data.get("confidence", 0.5))))
    except (TypeError, ValueError):
        confidence = 0.5
    apply_to = _str(data.get("apply_to") or data.get("applyTo"), 200)
    # カンマ区切りの glob のどれか1つでもリポジトリ外（.. / 絶対パス / マスク済みの ~/…）なら使わない
    if apply_to and any(".." in g or g.strip().startswith(("/", "~")) for g in apply_to.split(",")):
        apply_to = "**"
    workflow: dict[str, Any] = {}
    hook: dict[str, Any] = {}
    if kind == "workflow":
        wf = data.get("workflow") if isinstance(data.get("workflow"), dict) else {}
        trigger = _str(wf.get("trigger"), 30) or "pull_request"
        output = _str(wf.get("output"), 30) or "comment"
        workflow = {
            "trigger": trigger if trigger in WORKFLOW_TRIGGERS else "pull_request",
            "schedule": "weekly" if _str(wf.get("schedule"), 20).startswith("week") else "daily",
            "task": _str(wf.get("task") or content, 4000),
            "bash_allow": [_str(c, 120) for c in (wf.get("bash_allow") or []) if _str(c, 120)][:8],
            "output": output if output in WORKFLOW_OUTPUTS else "comment",
        }
        if not workflow["task"]:
            raise ValueError("workflow.task is required")
        if workflow["output"] == "pull_request":
            risk = "high" if risk == "low" else risk
    if kind == "hook":
        hk = data.get("hook") if isinstance(data.get("hook"), dict) else {}
        event = _str(hk.get("event"), 40) or "agentStop"
        command = _str(hk.get("command"), 400)
        if not command:
            raise ValueError("hook.command is required")
        try:
            timeout = int(hk.get("timeout", 60))
        except (TypeError, ValueError):
            timeout = 60
        hook = {"event": event if event in HOOK_EVENTS else "agentStop", "command": command, "timeout": max(5, min(timeout, 600))}
        risk = "high"
    if kind in ("instruction", "skill", "prompt", "harness") and not content:
        raise ValueError("content is required")
    rationale = _str(data.get("rationale"), 600)
    if redactor is not None:
        content, _ = redactor.redact(content)
        rationale, _ = redactor.redact(rationale)
        title, _ = redactor.redact(title)
        apply_to, _ = redactor.redact(apply_to)
        slug_value = redactor.redact(_str(data.get("slug"), 120))[0]
    else:
        slug_value = data.get("slug")
    if redactor is not None:
        if hook:
            hook["command"], _ = redactor.redact(hook["command"])
        if workflow:
            workflow["task"], _ = redactor.redact(workflow["task"])
            workflow["bash_allow"] = [redactor.redact(c)[0] for c in workflow["bash_allow"]]
    evidence = [_str(e, 40) for e in (data.get("evidence") or []) if e][:10]
    dimensions = [_str(d, 30) for d in (data.get("dimensions") or []) if d][:7]
    if redactor is not None:
        evidence = [redactor.redact(e)[0] for e in evidence]
        dimensions = [redactor.redact(d)[0] for d in dimensions]
        engine = redactor.redact(engine)[0]
    return Proposal(
        kind=kind,
        language="en" if data.get("language") == "en" else "ja",
        title=title,
        title_is_example=kind in ("skill", "prompt") and data.get("title_is_example") is True,
        slug=_clean_slug(slug_value, kind, title),
        content=content,
        rationale=rationale,
        apply_to=apply_to,
        evidence=evidence,
        dimensions=dimensions,
        risk=risk,
        confidence=confidence,
        engine=engine,
        workflow=workflow,
        hook=hook,
    )


def load_proposals_file(text: str, redactor: Redactor | None = None) -> tuple[list[Proposal], list[str]]:
    from .engines import extract_json  # local import to avoid a cycle

    data = extract_json(text)
    if isinstance(data, dict) and isinstance(data.get("proposals"), list):
        data = data["proposals"]
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        return [], ["proposals.json is not a list of proposals"]
    proposals, errors = [], []
    for i, item in enumerate(data):
        try:
            if not isinstance(item, dict):
                raise ValueError("proposal must be an object")
            p = from_dict(item, engine=str(item.get("engine") or "vscode"), redactor=redactor)
            # IDs are derived from content identity, not trusted input.
            proposals.append(p)
        except (ValueError, TypeError) as exc:
            errors.append(f"#{i}: {exc}")
    return proposals, errors
