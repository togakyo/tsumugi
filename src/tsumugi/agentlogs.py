"""Import Claude Code and Codex session logs, one turn at a time, into registered projects.

Hooks only run for the folder an agent was started in. When it is started in a parent
folder (a VS Code workspace that holds several projects), the project's hooks never load,
and even hooks installed for that folder report a ``cwd`` outside every registered
project. The agents' own logs are read instead. Each turn (a user prompt and the work up
to the next prompt) goes to the registered project it worked in: the folder the turn ran
in when that is inside a project, otherwise the project whose paths its tool calls name
most often. Turns that name no registered project are not stored.

The log formats are not stable APIs. Unknown records are skipped instead of raising.
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator

from . import paths
from .normalize import parse_ts, to_text

SOURCES = ("claude-code", "codex")
EVENT_SOURCE = {"claude-code": "claude-code-log", "codex": "codex-log"}
LABEL = {"claude-code": "Claude Code", "codex": "Codex"}


def claude_home() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or (Path.home() / ".claude"))


def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))


@dataclass
class Turn:
    cwd: str
    events: list[dict[str, Any]] = field(default_factory=list)
    refs: list[tuple[str, str]] = field(default_factory=list)  # (working folder, paths and commands) per tool call


@dataclass
class Session:
    id: str
    turns: list[Turn] = field(default_factory=list)


def _event(source: str, session_id: str, ts: Any, cwd: str, kind: str, **fields: Any) -> dict[str, Any]:
    ev = {
        "ts": parse_ts(ts), "session_id": session_id, "cwd": cwd,
        "source": EVENT_SOURCE[source], "format": source, "event": kind,
        "text": "", "tool_name": "", "tool_input": "", "tool_result": "", "result_type": "", "extra": {},
    }
    ev.update(fields)
    return ev


def _blocks_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return "\n".join(p for p in parts if p)
    if isinstance(value, dict) and isinstance(value.get("text"), str):
        return value["text"]
    return ""


def _jsonl(path: Path) -> Iterator[dict[str, Any]]:
    try:
        fh = open(path, encoding="utf-8", errors="replace")
    except OSError:
        return
    with fh:
        for line in fh:
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if isinstance(obj, dict):
                yield obj


# ---- Claude Code ---------------------------------------------------------

# Context the client adds to a prompt (open file, reminders): not what the person typed.
_CLAUDE_WRAPPERS = re.compile(r"<(ide_[a-z_]+|system-reminder)>.*?</\1>\s*", re.S)


def _claude_prompt(rec: dict[str, Any]) -> str | None:
    """The text a person typed, or None for tool results, reminders and notifications."""
    if rec.get("isMeta") or rec.get("isCompactSummary") or rec.get("isVisibleInTranscriptOnly"):
        return None
    origin = rec.get("origin")
    if isinstance(origin, dict) and origin.get("kind") not in (None, "human"):
        return None
    content = (rec.get("message") or {}).get("content")
    if isinstance(content, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
            return None
        content = "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    if not isinstance(content, str):
        return None
    text = _CLAUDE_WRAPPERS.sub("", content).strip()
    if not text or text.startswith(("[Request interrupted", "<local-command", "Caveat:")):
        return None
    return text


def parse_claude(path: Path) -> Session | None:
    session = Session(id=path.stem)
    turn: Turn | None = None
    pending: dict[str, dict[str, Any]] = {}
    for rec in _jsonl(path):
        if rec.get("isSidechain"):
            continue
        kind = rec.get("type")
        session.id = str(rec.get("sessionId") or session.id)
        cwd = str(rec.get("cwd") or (turn.cwd if turn else ""))
        ts = rec.get("timestamp")
        if kind == "system" and rec.get("subtype") == "compact_boundary" and turn:
            turn.events.append(_event("claude-code", session.id, ts, cwd, "compact"))
            continue
        message = rec.get("message")
        if kind not in ("user", "assistant") or not isinstance(message, dict):
            continue
        if kind == "user":
            prompt = _claude_prompt(rec)
            if prompt is not None:
                turn = Turn(cwd=cwd)
                session.turns.append(turn)
                turn.events.append(_event("claude-code", session.id, ts, cwd, "prompt", text=prompt))
                continue
            content = message.get("content")
            for block in content if isinstance(content, list) else []:
                if not isinstance(block, dict) or block.get("type") != "tool_result":
                    continue
                call = pending.pop(str(block.get("tool_use_id")), None)
                if call is None or turn is None:
                    continue
                failed = bool(block.get("is_error"))
                result = _blocks_text(block.get("content"))
                turn.events.append(_event(
                    "claude-code", session.id, call["ts"], call["cwd"], "tool_fail" if failed else "tool_post",
                    tool_name=call["name"], tool_input=call["input"], tool_result=result,
                    result_type="failure" if failed else "success", text=result if failed else "",
                ))
            continue
        if turn is None:
            continue
        texts = []
        for block in message.get("content") if isinstance(message.get("content"), list) else []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text" and block.get("text"):
                texts.append(str(block["text"]))
            elif block.get("type") == "tool_use":
                tool_input = to_text(block.get("input") or {})
                pending[str(block.get("id"))] = {"ts": ts, "cwd": cwd, "name": str(block.get("name") or ""),
                                                 "input": tool_input}
                turn.refs.append((cwd, path_fields(block.get("input"))))
        if texts:
            turn.events.append(_event("claude-code", session.id, ts, cwd, "assistant", text="\n".join(texts)))
    return session if session.turns else None


# ---- Codex ---------------------------------------------------------------

_JS_STRING = r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'|`(?:[^`\\]|\\.)*`'
_JS_CMD = re.compile(r"\bcmd\s*:\s*(" + _JS_STRING + ")", re.S)
# a stored helper called with one command: eval(load("sh"))("git status")
_JS_CALL_TEMPLATE = re.compile(r"\)\s*\(\s*(" + _JS_STRING + r")\s*[,)]", re.S)
# ["ls", "git status"].map(cmd => tools.exec_command({cmd})), or a stored helper: eval(load("batch"))(["ls", …])
_JS_CMD_ARRAY = re.compile(r"\[((?:\s*(?:" + _JS_STRING + r")\s*,?)+)\]\s*\.map\(|"
                           r"\)\s*\(\s*\[((?:\s*(?:" + _JS_STRING + r")\s*,?)+)\]\s*\)", re.S)
_JS_STRING_RE = re.compile(_JS_STRING, re.S)
_JS_STORE = re.compile(r"\bstore\(\s*(" + _JS_STRING + r")\s*,\s*(" + _JS_STRING + r")\s*\)", re.S)
_JS_WORKDIR = re.compile(r"\bworkdir\s*:\s*(?:(" + _JS_STRING + r")|load\(\s*(" + _JS_STRING + r")\s*\))", re.S)


def _js_literal(literal: str) -> str:
    quote, body = literal[0], literal[1:-1]
    if quote == '"':
        try:
            return str(json.loads(literal))
        except ValueError:
            return body
    return re.sub(r"\\(.)", r"\1", body)


_JS_LOAD = re.compile(r"\bload\(\s*(" + _JS_STRING + r")\s*\)", re.S)


def _codex_workdir(code: str, stored: dict[str, str]) -> str:
    """The folder a call runs its commands in: workdir in the call or in a stored helper it loads."""
    for text in [code] + [stored.get(_js_literal(m.group(1)), "") for m in _JS_LOAD.finditer(code)]:
        m = _JS_WORKDIR.search(text)
        if m:
            return _js_literal(m.group(1)) if m.group(1) else stored.get(_js_literal(m.group(2)), "")
    return ""


def _join_dir(cwd: str, workdir: str) -> str:
    workdir = workdir.strip()
    if workdir.startswith("~/"):
        workdir = str(Path.home()) + workdir[1:]
    if not workdir or "\n" in workdir:
        return cwd
    return os.path.normpath(os.path.join(cwd, workdir)) if cwd or workdir.startswith("/") else cwd


def codex_commands(code: str) -> list[str]:
    """Shell commands inside the JavaScript a Codex ``exec`` call runs (best effort)."""
    found = [(m.start(), _js_literal(m.group(1))) for m in _JS_CMD.finditer(code)]
    found += [(m.start(), _js_literal(m.group(1))) for m in _JS_CALL_TEMPLATE.finditer(code)]
    if "exec_command" in code or "load(" in code:
        for m in _JS_CMD_ARRAY.finditer(code):
            group = 1 if m.group(1) is not None else 2
            found += [(m.start(group) + s.start(), _js_literal(s.group(0)))
                      for s in _JS_STRING_RE.finditer(m.group(group))]
    return [cmd.strip() for _, cmd in sorted(found) if cmd.strip()]


_CODEX_WRAPPER = re.compile(r"^\s*Script (completed|failed)[^\n]*\n(?:Wall time[^\n]*\n)?(?:Output:[ \t]*\n?)?")


@dataclass
class _ExecResult:
    failed: bool | None
    output: str
    running: int | None = None
    explicit: bool = False


def _exec_records(obj: Any) -> list[_ExecResult]:
    if isinstance(obj, dict):
        if type(obj.get("exit_code")) is int:
            return [_ExecResult(obj["exit_code"] != 0, to_text(obj.get("output", "")), explicit=True)]
        if type(obj.get("session_id")) is int:
            return [_ExecResult(None, "", running=obj["session_id"])]
        return [r for v in obj.values() for r in _exec_records(v)]
    if isinstance(obj, list):
        return [r for v in obj for r in _exec_records(v)]
    return []


def codex_results(output: str) -> tuple[list[_ExecResult], str]:
    """Separate process results from the completion of the JS wrapper itself."""
    m = _CODEX_WRAPPER.match(output)
    body = output[m.end():] if m else output
    found: list[_ExecResult] = []
    decoder = json.JSONDecoder()
    scan = body[:262144]
    i = scan.find("{")
    while i != -1:
        try:
            obj, end = decoder.raw_decode(scan, i)
        except ValueError:
            i = scan.find("{", i + 1)
            continue
        found += _exec_records(obj)
        i = scan.find("{", end)
    if found:
        return found, body
    # A truncated process handle must never fall through to the plain-text success heuristic.
    if '"wall_time_seconds"' in body and '"session_id"' in body:
        return [_ExecResult(None, "")], body
    if running := re.search(r"(?im)^Process running with session ID (\d{1,18})\b", body):
        return [_ExecResult(None, "", running=int(running[1]))], body
    if exited := re.search(r"(?im)^Process exited with code (-?\d{1,10})\b", body):
        return [_ExecResult(int(exited[1]) != 0, body.partition("Output:\n")[2] or body, explicit=True)], body
    head = body.lstrip()[:200].lower()
    failed = bool(m and m.group(1) == "failed") or head.startswith(("error", "failed")) or "\nerror:" in head
    return [_ExecResult(failed, body)], body


_JS_POLL = re.compile(r"""write_stdin\s*\(\s*\{[^{}]*?["']?session_id["']?\s*:\s*(\d{1,18})\b""")
_HELPER_POLL = re.compile(r"eval\(\s*load\(\s*(" + _JS_STRING + r")\s*\)\s*\)\s*\(\s*(\d{1,18})\s*[,)]")


def _poll_ids(code: str, stored: dict[str, str]) -> list[int]:
    """Recognize literal IDs and calls to stored polling helpers without evaluating JS."""
    ids = [(m.start(), int(m[1])) for m in _JS_POLL.finditer(code)]
    for m in _HELPER_POLL.finditer(code):
        if "write_stdin" in stored.get(_js_literal(m[1]), ""):
            ids.append((m.start(), int(m[2])))
    return [sid for _, sid in sorted(ids)]


@dataclass
class _CodexCall:
    turn: Turn
    ts: Any
    cwd: str
    name: str
    tool_input: str
    poll_id: int | None = None


def _codex_subagent(meta: dict[str, Any]) -> bool:
    source = meta.get("source")
    return (isinstance(source, dict) and "subagent" in source) or meta.get("thread_source") not in (None, "user")


def _codex_user_text(payload: dict[str, Any]) -> str:
    """What the person typed in a user message item; context Codex adds (<environment_context> …) is left out."""
    parts = []
    for block in payload.get("content") or []:
        text = block.get("text") if isinstance(block, dict) else None
        if isinstance(text, str) and text.strip() and not text.lstrip().startswith(("<", "# AGENTS.md")):
            parts.append(text.strip())
    return "\n".join(parts)


def _is_codex_user_item(rec: dict[str, Any]) -> bool:
    payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
    return rec.get("type") == "response_item" and payload.get("type") == "message" and payload.get("role") == "user"


def _codex_answer(rec: dict[str, Any]) -> str:
    """What the agent said in an assistant message item."""
    payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
    if rec.get("type") != "response_item" or payload.get("type") != "message" or payload.get("role") != "assistant":
        return ""
    return _blocks_text(payload.get("content")).strip()


def parse_codex(path: Path) -> Session | None:
    session = Session(id=path.stem)
    turn: Turn | None = None
    cwd = ""
    pending: dict[str, list[_CodexCall]] = {}
    running: dict[int, _CodexCall] = {}
    stored: dict[str, str] = {}  # values the session keeps with store("name", …)
    records = list(_jsonl(path))
    # Prompts are user message items in every version seen; some versions also send user_message events.
    items = any(_is_codex_user_item(r) and _codex_user_text(r["payload"]) for r in records)
    answers = any(map(_codex_answer, records))  # newer versions send few or no agent_message events
    for rec in records:
        kind = rec.get("type")
        payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else {}
        ts = rec.get("timestamp")
        ptype = payload.get("type")
        if kind == "session_meta":
            if _codex_subagent(payload):
                return None  # approval reviewers and other helpers, not the person's session
            session.id = str(payload.get("id") or session.id)
            cwd = str(payload.get("cwd") or cwd)
        elif kind == "turn_context":
            cwd = str(payload.get("cwd") or cwd)
        elif (items and _is_codex_user_item(rec)) or (not items and kind == "event_msg" and ptype == "user_message"):
            text = _codex_user_text(payload) if items else str(payload.get("message") or "").strip()
            if text:
                turn = Turn(cwd=cwd)
                session.turns.append(turn)
                turn.events.append(_event("codex", session.id, ts, cwd, "prompt", text=text))
        elif turn is None:
            continue
        elif answers and (text := _codex_answer(rec)):
            turn.events.append(_event("codex", session.id, ts, cwd, "assistant", text=text))
        elif not answers and kind == "event_msg" and ptype == "agent_message" and payload.get("message"):
            turn.events.append(_event("codex", session.id, ts, cwd, "assistant", text=str(payload["message"])))
        elif kind == "event_msg" and ptype == "context_compacted":
            turn.events.append(_event("codex", session.id, ts, cwd, "compact"))
        elif kind == "event_msg" and ptype == "patch_apply_end":
            changed = sorted(str(p) for p in (payload.get("changes") or {}))
            ok = payload.get("success") is not False
            tool_input = to_text({"paths": changed})
            turn.refs.append((cwd, "\n".join(changed)))
            turn.events.append(_event(
                "codex", session.id, ts, cwd, "tool_post" if ok else "tool_fail", tool_name="apply_patch",
                tool_input=tool_input, tool_result=str(payload.get("stdout") or payload.get("stderr") or ""),
                result_type="success" if ok else "failure", text="" if ok else str(payload.get("stderr") or ""),
            ))
        elif kind == "response_item" and ptype in ("custom_tool_call", "function_call", "local_shell_call"):
            name = str(payload.get("name") or ("shell" if ptype == "local_shell_call" else ""))
            if payload.get("namespace"):
                name = f"{payload['namespace']}__{name}"
            raw = payload.get("input") if ptype == "custom_tool_call" else payload.get("arguments")
            if ptype == "local_shell_call":
                raw = (payload.get("action") or {}).get("command")
            raw = raw if isinstance(raw, str) else to_text(raw or {})
            commands = codex_commands(raw) if ptype == "custom_tool_call" else []
            polls = []
            if ptype == "custom_tool_call":
                stored.update((_js_literal(m.group(1)), _js_literal(m.group(2))) for m in _JS_STORE.finditer(raw))
                workdir = _codex_workdir(raw, stored)
                polls = _poll_ids(raw, stored)
            else:
                args = json_load(raw)
                workdir = str(args.get("workdir") or "") if isinstance(args, dict) else ""
                if name.endswith("write_stdin"):
                    if not isinstance(args, dict) or type(args.get("session_id")) is not int:
                        continue
                    polls = [args["session_id"]]
            call_cwd = _join_dir(cwd, workdir)
            if polls:
                # Never guess the ordering of a mixed batch of starts and polls.
                if not commands:
                    pending[str(payload.get("call_id"))] = [
                        _CodexCall(turn, ts, call_cwd, name, "", sid) for sid in polls
                    ]
                continue
            if ptype == "custom_tool_call" and not commands and ("apply_patch" in raw or "*** Begin Patch" in raw or "write_stdin" in raw):
                continue  # edits arrive as patch_apply_end; unknown polls have no attributable command
            if commands:
                calls = [("exec_command", to_text({"command": c})) for c in commands]
            elif ptype == "custom_tool_call":
                calls = [(name, to_text({"code": raw}))]
            else:
                calls = [(name, raw)]
            pending[str(payload.get("call_id"))] = [
                _CodexCall(turn, ts, call_cwd, tool, args_text) for tool, args_text in calls
            ]
            if commands:
                turn.refs.append((call_cwd, "\n".join(commands)))
            elif ptype == "custom_tool_call":
                turn.refs.append((call_cwd, raw[:_MAX_REF]))
            else:
                turn.refs.append((call_cwd, path_fields(json_load(raw))))
        elif kind == "response_item" and ptype in ("custom_tool_call_output", "function_call_output",
                                                   "local_shell_call_output"):
            calls = pending.pop(str(payload.get("call_id")), None)
            if not calls:
                continue
            output = _blocks_text(payload.get("output"))
            if not output and isinstance(payload.get("output"), (dict, list)):
                output = to_text(payload.get("output"))
            results, body = codex_results(output)
            if len(results) != len(calls):
                if any(r.failed is None for r in results) or any(c.poll_id is not None for c in calls):
                    continue
                results = [_ExecResult(any(r.failed for r in results), body)] * len(calls)
            for call, result in zip(calls, results):
                poll = call.poll_id
                if poll is not None:
                    if not result.explicit or poll not in running:
                        continue  # intermediate, missing or duplicate poll
                    call = running.pop(poll)
                elif result.failed is None:
                    if result.running is not None:
                        running[result.running] = call
                    continue
                call.turn.events.append(_event(
                    "codex", session.id, call.ts, call.cwd, "tool_fail" if result.failed else "tool_post",
                    tool_name=call.name, tool_input=call.tool_input, tool_result=result.output,
                    result_type="failure" if result.failed else "success", text=result.output if result.failed else "",
                    extra={"codex_process": poll} if poll is not None else {},
                ))
    return session if session.turns else None


# ---- which project a turn belongs to -------------------------------------

_PATH_KEYS = ("command", "cmd", "file_path", "filePath", "path", "paths", "notebook_path", "workdir", "cwd",
              "directory", "dir")
_TOKEN_SPLIT = re.compile(r"[\s\"'`;|&()<>{}\[\],=\\$]+")
_MAX_REF = 4000


def json_load(raw: str) -> Any:
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return raw


def path_fields(value: Any) -> str:
    """The paths and commands in a tool input; file contents and edit text are left out."""
    if isinstance(value, dict):
        out = []
        for key in _PATH_KEYS:
            item = value.get(key)
            if isinstance(item, str):
                out.append(item)
            elif isinstance(item, list):
                out += [v for v in item if isinstance(v, str)]
        return "\n".join(out)[:_MAX_REF]
    if isinstance(value, list):
        return "\n".join(v for v in value if isinstance(v, str))[:_MAX_REF]
    return value[:_MAX_REF] if isinstance(value, str) else ""


def _inside(path: str, root: str) -> bool:
    return bool(path) and (path == root or path.startswith(root.rstrip(os.sep) + os.sep))


class Attributor:
    """Decides which registered project a turn worked in.

    Every path a turn's tool calls name is counted for the place it belongs to: a registered
    project, another git repository, or a folder directly inside the folder the agent ran in.
    The folder each tool call ran in counts once. The turn belongs to a registered project only
    when that project is named at least as often as any other place, so work on an unregistered
    repository that merely mentions a registered one (running its tests against it, for
    example) is not attributed. Programs (paths with a ``bin`` folder) are not counted. A turn
    without tool calls belongs to the project it ran in, if any.
    """

    def __init__(self, roots: Iterable[str]):
        self.roots = sorted({str(r).rstrip(os.sep) for r in roots if r}, key=len, reverse=True)
        self.home = str(Path.home())
        self._units: dict[str, str] = {}
        self._children: dict[str, set[str]] = {}

    def _children_of(self, cwd: str) -> set[str]:
        if cwd not in self._children:
            try:
                self._children[cwd] = {e.name for e in os.scandir(cwd) if e.is_dir()} if cwd else set()
            except OSError:
                self._children[cwd] = set()
        return self._children[cwd]

    def _resolve(self, token: str, cwd: str) -> str:
        token = token.rstrip(".:")
        if token.startswith("~/"):
            return self.home + token[1:]
        if token.startswith("/"):
            return token
        if cwd and token.split("/", 1)[0] in self._children_of(cwd):
            return os.path.join(cwd, token)
        return ""

    def unit(self, path: str, cwd: str = "") -> str:
        """The registered project, git repository or workspace folder that holds ``path`` ('' if none)."""
        path = os.path.normpath(path)
        for root in self.roots:
            if _inside(path, root):
                return root
        if cwd and _inside(path, cwd) and path != cwd and not self._git_unit(cwd):
            # a folder in the workspace (not itself under version control) the agent ran in
            child = os.path.join(cwd, path[len(cwd.rstrip(os.sep)) + 1:].split(os.sep, 1)[0])
            repo = self._git_unit(path)
            return repo if repo and _inside(repo, child) else child
        return self._git_unit(path)

    def _git_unit(self, path: str) -> str:
        current = path
        seen = []
        while True:
            if current in self._units:
                found = self._units[current]
                break
            seen.append(current)
            if os.path.exists(os.path.join(current, ".git")):
                found = current
                break
            parent = os.path.dirname(current)
            if parent == current:
                found = ""
                break
            current = parent
        if found and (found == self.home or found == os.sep):
            found = ""  # a home directory under version control is not a project
        for item in seen:
            self._units[item] = found
        return found

    def votes(self, turn: Turn) -> dict[str, int]:
        counts: dict[str, int] = {}
        for cwd, text in turn.refs:
            names = [cwd] if cwd else []
            names += [self._resolve(t, cwd) for t in _TOKEN_SPLIT.split(text) if t]
            for name in names:
                if name and "bin" not in name.split(os.sep):
                    unit = self.unit(name, turn.cwd)
                    if unit:
                        counts[unit] = counts.get(unit, 0) + 1
        return counts

    def __call__(self, turn: Turn) -> str:
        counts = self.votes(turn)
        if not counts:
            return next((r for r in self.roots if _inside(turn.cwd, r)), "")  # longest first
        mine = {u: n for u, n in counts.items() if u in self.roots}
        if not mine:
            return ""
        best = max(mine, key=lambda r: (mine[r], len(r)))
        others = max((n for u, n in counts.items() if u not in self.roots), default=0)
        return best if mine[best] >= others else ""


def attribute(turn: Turn, roots: Iterable[str]) -> str:
    """The registered project a turn worked in, or ''."""
    return Attributor(roots)(turn)


# ---- import ---------------------------------------------------------------

def log_files(source: str, since_ts: float) -> list[Path]:
    if source == "claude-code":
        base = claude_home() / "projects"
        files = base.glob("*/*.jsonl") if base.is_dir() else []  # subagent logs sit one level deeper
    else:
        base = codex_home() / "sessions"
        files = base.rglob("rollout-*.jsonl") if base.is_dir() else []
    out = []
    for path in files:
        try:
            if path.is_file() and path.stat().st_mtime >= since_ts:
                out.append(path)
        except OSError:
            continue
    return sorted(out)


def parse(source: str, path: Path) -> Session | None:
    return parse_claude(path) if source == "claude-code" else parse_codex(path)


def configured_targets() -> dict[str, set[str]]:
    """Registered projects and the log sources their config enables (collect.agent_logs)."""
    from .config import load_config

    out: dict[str, set[str]] = {}
    for repo in paths.load_registry():
        try:
            cfg = load_config(Path(repo))
        except (OSError, ValueError):
            continue
        sources = set(cfg.get("collect", {}).get("agent_logs") or []) & set(SOURCES)
        if sources:
            out[repo] = sources
    return out


def scan(source: str, roots: Iterable[str], since_ts: float) -> Iterator[tuple[Path, Session, list[tuple[str, Turn]]]]:
    """Each log with its turns and the project each turn belongs to ('' when none)."""
    attr = Attributor(roots)
    for path in log_files(source, since_ts):
        session = parse(source, path)
        if session is not None:
            yield path, session, [(attr(t), t) for t in session.turns]


def _hooked(store: Any, session_id: str) -> bool:
    return store is not None and store.conn.execute(
        "SELECT 1 FROM events WHERE session_id = ? AND source = 'hook' LIMIT 1", (session_id,)).fetchone() is not None


def pending_turns(repo: str, sources: Iterable[str], since_days: int = 30,
                  store: Any = None) -> dict[str, dict[str, Any]]:
    """For diagnosis: turns in each source's logs that belong to ``repo`` (nothing is stored).

    With ``store``, Claude Code sessions that hooks already recorded are left out.
    """
    roots = set(paths.load_registry()) | {repo}
    since_ts = time.time() - since_days * 86400
    out: dict[str, dict[str, Any]] = {}
    for source in sources:
        info = {"sessions": 0, "turns": 0, "cwds": set()}
        for _, session, turns in scan(source, roots, since_ts):
            if source == "claude-code" and _hooked(store, session.id):
                continue
            mine = [t for root, t in turns if root == repo]
            if mine:
                info["sessions"] += 1
                info["turns"] += len(mine)
                info["cwds"].update(t.cwd for t in mine if t.cwd)
        out[source] = info
    return out


def import_agent_logs(store: Any, targets: dict[str, set[str]], since_days: int = 30,
                      force: bool = False) -> dict[str, dict[str, Any]]:
    """Store the turns that belong to each target project, for the sources it enables.

    Claude Code sessions that hooks already recorded are skipped. A log is read again only
    when it changed; events already stored are not added twice.
    """
    from .capture import sanitize
    from .config import load_config
    from .redact import Redactor

    targets = {str(Path(r).resolve()): set(s) for r, s in targets.items() if s}
    attr = Attributor(set(paths.load_registry()) | set(targets))
    since_ts = time.time() - since_days * 86400
    stats: dict[str, dict[str, Any]] = {}
    redactors: dict[str, tuple[dict[str, Any], Redactor]] = {}
    for source in SOURCES:
        wanted = sorted(r for r, s in targets.items() if source in s)
        if not wanted:
            continue
        st = stats.setdefault(source, {"files": 0, "sessions": 0, "turns": 0, "imported": 0,
                                       "skipped_hooked": 0, "by_repo": {}})
        stamp_targets = "|".join(wanted)
        for path in log_files(source, since_ts):
            try:
                info = path.stat()
            except OSError:
                continue
            key = f"agentlog:{source}:{path}"
            stamp = f"{info.st_size}:{int(info.st_mtime)}:{stamp_targets}"
            if source == "codex":
                stamp += ":process-results-v2"
            if not force and store.get_meta(key) == stamp:
                continue
            st["files"] += 1
            session = parse(source, path)
            if session is None:
                store.set_meta(key, stamp)
                continue
            if source == "claude-code" and _hooked(store, session.id):
                st["skipped_hooked"] += 1
                store.set_meta(key, stamp)
                continue
            events: list[dict[str, Any]] = []
            counted = False
            for turn in session.turns:
                root = attr(turn)
                if root not in wanted:
                    continue
                if root not in redactors:
                    cfg = load_config(Path(root))
                    redactors[root] = (cfg, Redactor(cfg))
                cfg, redactor = redactors[root]
                st["turns"] += 1
                counted = True
                for ev in turn.events:
                    ev = dict(ev, repo=root, extra=dict(ev.get("extra") or {}))
                    events.append(sanitize(ev, cfg, redactor))
            if counted:
                st["sessions"] += 1
            st["imported"] += store.insert_events(events)
            store.set_meta(key, stamp)
        for repo in wanted:  # everything stored from this source, not just this run
            st["by_repo"][repo] = store.count_events(repo, source=EVENT_SOURCE[source])
    return stats
