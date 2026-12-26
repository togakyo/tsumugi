"""A read-only MCP server over stdio, so an agent can consult tsumugi while it works.

Only aggregates and human-approved guidance leave it: counts, rates, command names, the files the agent
edited, the user's own handoff notes, and approved proposals. Never prompts, answers, error output, session
IDs or pending proposals, which nobody has reviewed. Nothing is written: no ingestion, analysis or approval.

Speaks both MCP eras: 2026-07-28 (server/discover, protocol version in each request's _meta) and the
earlier initialize handshake (2025-11-25 and before). One JSON-RPC message per line; stdout carries
nothing else."""
from __future__ import annotations

import json
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any, Callable, TextIO

from . import __version__, paths
from .language import local

MODERN = "2026-07-28"
LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26")
SUPPORTED = (MODERN, *LEGACY)
VERSION_KEY = "io.modelcontextprotocol/protocolVersion"
INSTRUCTIONS = ("tsumugi keeps read-only summaries of how work in this project goes. Call get_handoff when you "
                "resume work, get_verification_status before you finish, get_common_mistakes when a command fails, "
                "check_task_conflicts before changing an API, and get_approved_rules for approved rules. Pass project when the server cannot tell "
                "which registered project you mean.")


class ToolError(ValueError):
    """Shown to the model as a tool result with isError, so it can correct the call."""


def _projects() -> list[Path]:
    return [Path(p) for p in paths.load_registry()]


def resolve(name: str | None, start: Path) -> Path:
    """Only registered projects, by name or by the folder the server started in. A client value is never a path."""
    registered = _projects()
    names = sorted(p.name for p in registered)
    if name:
        found = [p for p in registered if p.name == name]
        if len(found) == 1:
            return found[0]
        raise ToolError(("Several registered projects are named {0}." if found else
                         "No registered project is named {0}. Registered: {1}").format(name, ", ".join(names) or "none"))
    start = start.resolve()
    inside = [p for p in registered if start == p or p in start.parents]
    if inside:
        return max(inside, key=lambda p: len(p.parts))
    raise ToolError("The server did not start inside a registered project. Pass project, one of: " + (", ".join(names) or "none"))


SCHEMA = {"type": "object", "additionalProperties": False, "properties": {
    "project": {"type": "string", "description": "Registered project name (folder name). Omit inside a project."}}}


def project_context(service, store, cfg) -> dict[str, Any]:
    from .agentstats import reached
    from .language import generation_summary, label
    from .today import activity
    snapshot = service.dashboard_locked(store, cfg)
    o, rows = snapshot["overview"], snapshot["proposals"]
    a = activity(store, service.repo, cfg)
    return dict(project=service.repo.name, collection=dict(status=label(o["health"], cfg), advice=label(o["advice"], cfg)),
                events=o["events"], prompts=o["prompts"],
                proposals=dict(total=len(rows), pending=o["pending"], accepted=o["accepted"],
                               applied=sum(r["deploy_status"] == "applied" for r in rows)),
                last_generation=generation_summary(o["last_generation"], cfg) if o.get("last_generation") else None,
                last_seven_days=dict(sessions=a["sessions"], edited_sessions=a["current"]["edited"],
                                     verified_after_editing=a["current"]["verified"], tool_calls=a["current"]["calls"],
                                     tool_failures=a["current"]["failures"]),
                outputs_reach=sorted(reached(cfg)),
                other_projects=sorted(p.name for p in _projects() if p != service.repo))


def handoff(service, store, cfg) -> dict[str, Any]:
    from .handoff import LIVE_NAME, _BOUNDARY, _read_live
    from .worklog import lines, recent
    notes = None
    target = paths.repo_work_dir(service.repo) / LIVE_NAME
    if target.exists():
        try:
            notes = _read_live(target)[1].decode("utf-8", "replace").strip()  # what the user wrote for the next agent
        except ValueError:
            notes = None
    work = recent(store, service.repo, cfg)
    return dict(project=service.repo.name, notes=notes, recent_work=work, summary=[line[2:] for line in lines(work, cfg)],
                notes_hint=None if notes else local(cfg, "手書きの引き継ぎはありません（tsumugi handoff --auto で作れます）。",
                                                    "No handwritten handoff notes (create them with tsumugi handoff --auto)."))


def verification(service, store, cfg) -> dict[str, Any]:
    from .signals import _legacy_start, build_sessions
    from .textutil import command_example, is_verification
    from .worklog import recent
    patterns = cfg["analysis"]["verify_patterns"]
    since = time.time() - cfg["analysis"]["lookback_days"] * 86400
    events = [e for e in store.events(str(service.repo), since) if not _legacy_start(e)]
    used: Counter[str] = Counter()
    for s in build_sessions(events).values():
        for _, cmd, ok in s.commands:
            if ok and is_verification(cmd, patterns) and (example := command_example(cmd)):
                used[example] += 1
    work = recent(store, service.repo, cfg)
    return dict(project=service.repo.name, days=cfg["analysis"]["lookback_days"],
                checks_that_passed=[dict(command=c, runs=n) for c, n in used.most_common(5)],
                last_check=work.get("verification"), commands_that_last_failed=work.get("failing", []),
                counts_as_verification=list(patterns))


def common_mistakes(service, store, cfg) -> dict[str, Any]:
    """Failing commands and what worked next, approval waits and missed checks: commands and counts only.
    Corrections and requests are the user's words; approved ones are in get_approved_rules."""
    from .pipeline import rejected_signals
    from .service import _signals
    try:
        signals = _signals(service.repo)
    except ValueError:
        signals = {}
    vetoed = rejected_signals(store, service.repo)
    failures, approvals, gaps, words = [], [], None, 0
    for sid, s in signals.items():
        data = s.get("data") or {}
        if sid in vetoed:
            continue
        if s.get("kind") == "tool_failure":
            failures.append(dict(command=data.get("command_head") or data.get("tool") or "", failures=s.get("count", 0),
                                 sessions=len(s.get("sessions") or []), worked_instead=data.get("recovered_with") or None))
        elif s.get("kind") == "permission_friction":
            approvals.append(dict(command=data.get("key", ""), requests=s.get("count", 0), risky=bool(data.get("risky"))))
        elif s.get("kind") == "verification_gap":
            gaps = dict(sessions_without_check=s.get("count", 0))
        elif s.get("kind") in ("correction", "review_feedback", "recurring_prompt"):
            words += 1
    return dict(project=service.repo.name, failing_commands=failures, approval_requests=approvals, verification_gaps=gaps,
                repeated_corrections_or_requests=words,
                note=local(cfg, "指摘や依頼の文面は返しません。承認済みのものは get_approved_rules で確認できます。",
                           "The wording of corrections and requests is not returned; approved ones are in get_approved_rules."))


def approved_rules(service, store, cfg) -> dict[str, Any]:
    rows = {r["id"]: r for r in service._rows(store, cfg)}
    rules = []
    for p in service._proposals(cfg):
        r = rows.get(p.id)
        if not r or r["vetoed"] or not (r["review_status"] == "accepted" or r["deploy_status"] == "applied"):
            continue
        rules.append(dict(id=p.id, kind=p.kind, title=p.title, content=p.content, apply_to=p.apply_to or None,
                          status="applied" if r["deploy_status"] == "applied" else "approved", files=r["targets"]))
    return dict(project=service.repo.name, rules=rules,
                note=local(cfg, "利用者が承認した提案だけです。適用済みのものはファイルにも書かれています。",
                           "Only proposals the user approved. Applied ones are also in the listed files."))


def task_conflicts(service, store, cfg, task):
    from .preflight import conflicts, advice
    approved = approved_rules(service, store, cfg)
    hits = [dict(id=r['id'], **hit) for r in approved['rules'] if r['kind'] == 'instruction'
            for hit in conflicts(task, r['content'], exact=True)]
    return dict(project=service.repo.name, conflicts=hits, advice=advice(cfg) if hits else None,
                scope='approved instructions only')


TOOLS: dict[str, tuple[str, str, Callable[..., dict[str, Any]]]] = {
    "get_project_context": ("Project context", "Collection status, proposal counts, the last seven days of edits, checks and "
                            "tool failures, and which agents tsumugi's outputs reach. Counts only.", project_context),
    "get_handoff": ("Handoff", "The user's handoff notes and the last session's recent work: files the agent edited, the last "
                    "test or build and commands that last failed. Use it when you resume work.", handoff),
    "get_verification_status": ("Verification status", "Builds and tests that passed in this project, the last check after "
                                "editing, and commands whose last run failed.", verification),
    "get_common_mistakes": ("Common mistakes", "Commands that keep failing (and what worked instead), commands that keep "
                            "waiting for approval, and sessions that ended without a check. Commands and counts only.",
                            common_mistakes),
    "get_approved_rules": ("Approved rules", "Instructions and skills the user reviewed and approved, with their text and "
                           "target files. Pending proposals are not included.", approved_rules),
    "check_task_conflicts": ("Task conflicts", "Check explicit replacements, removals and optional requirements "
                             "against approved instructions. Returns IDs and line numbers only.", task_conflicts),
}


# Built from saved events. get_handoff says it in its summary, next to the last session.
FROM_RECORDS = {"get_project_context", "get_verification_status", "get_common_mistakes"}


def _tool_list() -> list[dict[str, Any]]:
    from .preflight import MAX_TASK
    task_schema = dict(SCHEMA, required=['task'], properties=dict(SCHEMA['properties'],
                       task=dict(type='string', minLength=1, maxLength=MAX_TASK)))
    return [dict(name=name, title=title, description=description,
                 inputSchema=task_schema if name == 'check_task_conflicts' else SCHEMA,
                 annotations=dict(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False))
            for name, (title, description, _) in TOOLS.items()]


def call(name: str, arguments: dict[str, Any], start: Path) -> dict[str, Any]:
    from .ingest import waiting
    from .service import ReadService
    extra = {}
    if name == 'check_task_conflicts':
        from .preflight import MAX_TASK
        arguments = arguments.copy()
        task = arguments.pop('task', None)
        if not isinstance(task, str) or not task.strip() or len(task) > MAX_TASK:
            raise ToolError('Expected 1–4096 characters of task text')
        extra['task'] = task
    if set(arguments) - {"project"} or not isinstance(arguments.get("project", ""), str):
        raise ToolError("Only an optional project name (string) is accepted.")
    service = ReadService(resolve(arguments.get("project"), start))
    with service.snapshot() as (store, cfg):
        data = TOOLS[name][2](service, store, cfg, **extra)
        if name in FROM_RECORDS and (missing := waiting(store, service.repo)):
            data["not_imported"] = dict(missing, note=local(
                cfg, "未取り込みの記録があり、この結果は古い可能性があります。利用者に tsumugi ingest の実行を依頼してください。",
                "Captured events are not imported yet, so this result may be out of date. Ask the user to run tsumugi ingest."))
        return data


def _error(mid: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
    error = dict(code=code, message=message)
    if data is not None:
        error["data"] = data
    return dict(jsonrpc="2.0", id=mid, error=error)


def handle(message: Any, start: Path) -> dict[str, Any] | None:
    """One JSON-RPC message in, at most one response out (none for notifications)."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        return _error(message.get("id") if isinstance(message, dict) else None, -32600, "Invalid Request")
    method, mid, params = message["method"], message.get("id"), message.get("params") or {}
    if "id" not in message:
        return None  # notifications/initialized and the like
    if not isinstance(params, dict):
        return _error(mid, -32602, "Invalid params")
    requested = (params.get("_meta") or {}).get(VERSION_KEY) if isinstance(params.get("_meta"), dict) else None
    if requested is not None and requested not in SUPPORTED:
        return _error(mid, -32022, "Unsupported protocol version", dict(supported=list(SUPPORTED), requested=requested))
    server = dict(name="tsumugi", title="tsumugi", version=__version__)
    if method == "server/discover":
        result = dict(supportedVersions=list(SUPPORTED), capabilities=dict(tools={}), instructions=INSTRUCTIONS,
                      ttlMs=3_600_000, cacheScope="public", _meta={"io.modelcontextprotocol/serverInfo": server})
    elif method == "initialize":
        version = params.get("protocolVersion")
        result = dict(protocolVersion=version if version in LEGACY else LEGACY[0],
                      capabilities=dict(tools=dict(listChanged=False)), serverInfo=server, instructions=INSTRUCTIONS)
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = dict(tools=_tool_list(), ttlMs=3_600_000, cacheScope="public")
    elif method == "tools/call":
        name, arguments = params.get("name"), params.get("arguments") or {}
        if name not in TOOLS or not isinstance(arguments, dict):
            return _error(mid, -32602, f"Unknown tool: {name}" if name not in TOOLS else "Invalid arguments")
        try:
            data = call(name, arguments, start)
            result = dict(content=[dict(type="text", text=json.dumps(data, ensure_ascii=False))], structuredContent=data,
                          isError=False)
        except ToolError as exc:
            result = dict(content=[dict(type="text", text=str(exc))], isError=True)
        except (ValueError, OSError, RuntimeError) as exc:  # a broken project must not stop the server
            result = dict(content=[dict(type="text", text=f"tsumugi could not read this project: {exc}")], isError=True)
    else:
        return _error(mid, -32601, f"Method not found: {method}")
    return dict(jsonrpc="2.0", id=mid, result=dict(resultType="complete", **result))


def serve(start: Path, stdin: TextIO = sys.stdin, stdout: TextIO = sys.stdout) -> int:
    for line in stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except ValueError:
            response = _error(None, -32700, "Parse error")
        else:
            response = handle(message, start)
        if response is not None:
            stdout.write(json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n")
            stdout.flush()
    return 0


def client_config(start: Path | None = None) -> dict[str, Any]:
    """How to register this server: the same Python that runs now, plus PYTHONPATH when run from a source tree."""
    import site
    package = Path(__file__).resolve().parent
    command, args = sys.executable, ["-m", "tsumugi", "mcp"]
    installed = [Path(p).resolve() for p in site.getsitepackages() + [site.getusersitepackages()]]
    env = {} if any(d in package.parents for d in installed) else {"PYTHONPATH": str(package.parent)}
    return dict(command=command, args=args, env=env)
