"""Turn raw hook payloads (Copilot camelCase or VS Code snake_case) into common events."""
from __future__ import annotations

import json
import re
import time
from datetime import datetime
from typing import Any

# canonical event names used everywhere else
_CANON = {
    "sessionstart": "session_start",
    "userpromptsubmitted": "prompt",
    "userpromptsubmit": "prompt",
    "pretooluse": "tool_pre",
    "posttooluse": "tool_post",
    "posttoolusefailure": "tool_fail",
    "erroroccurred": "error",
    "permissionrequest": "permission",
    "precompact": "compact",
    "agentstop": "stop",
    "stop": "stop",
    "subagentstop": "subagent_stop",
    "sessionend": "session_end",
}

FAILURE_RESULT_TYPES = {"failure", "error", "denied", "rejected", "cancelled", "canceled", "timeout"}


def canon_event(name: str) -> str | None:
    return _CANON.get(re.sub(r"[^a-z]", "", (name or "").lower()))


def _get(payload: dict[str, Any], *keys: str, default: Any = None) -> Any:
    for key in keys:
        if key in payload and payload[key] is not None:
            return payload[key]
    return default


def parse_ts(value: Any) -> float:
    if isinstance(value, (int, float)):
        return float(value) / 1000.0 if value > 1e11 else float(value)
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        except ValueError:
            try:
                return parse_ts(float(value))
            except ValueError:
                pass
    return time.time()


def to_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        return str(value)


def _error_text(value: Any) -> str:
    if isinstance(value, dict):
        return to_text(value.get("message") or value.get("name") or value)
    return to_text(value)


def normalize_hook(event_name: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Return zero or more normalized events for one hook invocation."""
    name = event_name or str(payload.get("hook_event_name") or "")
    event = canon_event(name)
    if event is None:
        return []
    snake = "hook_event_name" in payload or "session_id" in payload
    base: dict[str, Any] = {
        "ts": parse_ts(_get(payload, "timestamp")),
        "session_id": to_text(_get(payload, "sessionId", "session_id", default="")),
        "cwd": to_text(_get(payload, "cwd", default="")),
        "source": "hook",
        "format": "snake" if snake else "camel",
        "event": event,
        "text": "",
        "tool_name": "",
        "tool_input": "",
        "tool_result": "",
        "result_type": "",
        "extra": {},
    }
    extra = base["extra"]
    for key_c, key_s in (("agentId", "agent_id"), ("agentType", "agent_type"), ("agentName", "agent_name")):
        val = _get(payload, key_c, key_s)
        if val:
            extra[key_s] = to_text(val)
    transcript = _get(payload, "transcriptPath", "transcript_path")
    if transcript:
        extra["transcript_path"] = to_text(transcript)

    out = [base]
    if event == "session_start":
        extra["start_source"] = to_text(_get(payload, "source", default=""))
        initial = _get(payload, "initialPrompt", "initial_prompt")
        if initial:
            prompt = dict(base, event="prompt", text=to_text(initial), extra={"initial": True})
            out.append(prompt)
    elif event == "prompt":
        base["text"] = to_text(_get(payload, "prompt", "user_prompt", default=""))
    elif event in ("tool_pre", "tool_post", "tool_fail", "permission"):
        base["tool_name"] = to_text(_get(payload, "toolName", "tool_name", default=""))
        base["tool_input"] = to_text(_get(payload, "toolArgs", "tool_input", "toolInput", "tool_args", default=""))
        result = _get(payload, "toolResult", "tool_result", "tool_response")
        if isinstance(result, dict):
            base["result_type"] = to_text(_get(result, "resultType", "result_type", "status", default="")).lower()
            base["tool_result"] = to_text(
                _get(result, "textResultForLlm", "text_result_for_llm", "output", "content", "text", default=result)
            )
        elif result is not None:
            base["tool_result"] = to_text(result)
        if event == "tool_fail":
            base["result_type"] = base["result_type"] or "failure"
            base["text"] = _error_text(_get(payload, "error", default=""))
        elif event == "tool_post" and not base["result_type"]:
            base["result_type"] = "success"
    elif event == "error":
        err = _get(payload, "error", default="")
        base["text"] = _error_text(err)
        if isinstance(err, dict) and err.get("name"):
            extra["error_name"] = to_text(err.get("name"))
        ctx = _get(payload, "errorContext", "error_context")
        if ctx:
            extra["error_context"] = to_text(ctx)
        if "recoverable" in payload:
            extra["recoverable"] = bool(payload.get("recoverable"))
    elif event == "compact":
        extra["trigger"] = to_text(_get(payload, "trigger", default=""))
    elif event == "stop":
        extra["stop_reason"] = to_text(_get(payload, "stopReason", "stop_reason", default=""))
    elif event == "subagent_stop":
        base["text"] = to_text(_get(payload, "response", "last_assistant_message", default=""))
    elif event == "session_end":
        extra["reason"] = to_text(_get(payload, "reason", default=""))
    return out


def is_failure(event: dict[str, Any]) -> bool:
    if event.get("event") in ("tool_fail", "error"):
        return True
    return event.get("event") == "tool_post" and str(event.get("result_type", "")).lower() in FAILURE_RESULT_TYPES
