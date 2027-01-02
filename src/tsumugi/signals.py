"""Signal extraction: patterns in collected events that point to harness improvements.

Everything here is deterministic. A (possibly small, local) LLM is only used later to
turn a single signal into polished text, so the heavy lifting never depends on it.
"""
from __future__ import annotations

import re
import time
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .language import local
from .inventory import Inventory
from .normalize import is_failure
from .textutil import (
    cluster_keywords,
    command_example,
    command_from_tool_input,
    containment,
    directive_sentences,
    error_signature,
    followup_kind,
    glob_for,
    keywords,
    norm,
    paths_from_tool_input,
    sentences,
    is_inline_script,
    is_make_preview,
    is_vague_request,
    is_verification,
    find_check,
    shell_head,
    shingles,
    short,
    stable_id,
    STEP_MARKERS,
)

EDIT_TOOL = re.compile(r"(edit|write|create|replace|insert|patch|str_replace)", re.IGNORECASE)
SHELL_TOOL = re.compile(r"(bash|shell|terminal|powershell|command|exec|run_in|run_command)", re.IGNORECASE)
RISKY_HEADS = re.compile(
    r"^(git push|git reset|git clean|rm|sudo|curl|wget|scp|ssh|docker|kubectl|npm publish|gh pr merge|gh release|dd|chmod|chown|mv)\b"
)


RECENT_CHECKS = 7 * 86400  # before the newest record


@dataclass
class Signal:
    id: str
    kind: str
    title: str
    summary: str
    count: int
    sessions: list[str]
    evidence: list[dict[str, Any]]
    targets: list[str] = field(default_factory=list)
    dimensions: list[str] = field(default_factory=list)
    strength: float = 0.0
    data: dict[str, Any] = field(default_factory=dict)

    # Used only during local drafting. Never extend the saved or model-facing examples.
    file_task: dict[str, Any] | None = field(default=None, repr=False)

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result.pop("file_task")
        return result


@dataclass
class Session:
    id: str
    prompts: list[tuple[float, str]] = field(default_factory=list)
    assistant: list[tuple[float, str]] = field(default_factory=list)
    edits: list[tuple[float, str]] = field(default_factory=list)
    edit_count: int = 0
    commands: list[tuple[float, str, bool]] = field(default_factory=list)
    failures: list[dict[str, Any]] = field(default_factory=list)
    permissions: list[dict[str, Any]] = field(default_factory=list)
    compacts: int = 0
    repo: str = ""
    background: set[tuple[float, str]] = field(default_factory=set)  # started, result not recorded

    def followups(self) -> list[tuple[float, str, str]]:
        """Each prompt with its followup_kind, judged with what the agent last said since the prompt before it."""
        out, since = [], float("-inf")
        for ts, text in self.prompts:
            said = [t for t_ts, t in self.assistant if since < t_ts <= ts]
            out.append((ts, text, followup_kind(text, said[-1] if said else "")))
            since = ts
        return out


_BUILD_LIKE = re.compile(r"(--build|\bmake\b(?!\s+(test|check))|\bninja\b|\bbuild\b)")


def order_build_first(commands: list[str]) -> list[str]:
    """Build commands before test commands (cmake --build → ctest)."""
    return sorted(commands, key=lambda c: (0 if _BUILD_LIKE.search(c) and "test" not in c.split()[0] else 1, c))


def _iso(ts: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))


def _repo_prefixes(repo: str) -> list[str]:
    """Spellings of the repo root that may appear in stored tool input.

    Tool input is redacted before it is stored (``redact.Redactor`` turns the home
    directory into ``~``), but the ``repo`` field is kept as-is. A repository under the
    home directory therefore shows up as ``~/…`` inside paths.
    """
    root = repo.rstrip("/")
    prefixes = [root]
    home = str(Path.home()).rstrip("/")
    if len(home) > 1 and (root == home or root.startswith(home + "/")):
        prefixes.append("~" + root[len(home):])
    return prefixes


def _rel(path: str, repo: str) -> str:
    if not repo:
        return path
    for prefix in _repo_prefixes(repo):
        if path.startswith(prefix + "/"):
            return path[len(prefix) + 1:]
    return path


def _outside_repo(path: str) -> bool:
    """A path that _rel() could not make repo-relative (absolute, ~/…, or ../…)."""
    return path.startswith(("/", "~")) or path == ".." or path.startswith("../")


def _is_shell(event: dict[str, Any]) -> bool:
    return bool(SHELL_TOOL.search(event.get("tool_name") or ""))


def _legacy_start(ev: dict[str, Any]) -> bool:
    """Old Codex imports stored the process handle itself as a successful tool result."""
    if ev.get("source") != "codex-log" or ev.get("event") != "tool_post" or "codex_process" in (ev.get("extra") or {}):
        return False
    result = (ev.get("tool_result") or "").lstrip()
    if result.startswith("Process running with session ID "):
        return True
    # A script can print progress before the result, and storage may truncate its tail.
    return (('"wall_time_seconds"' in result or result.startswith("{"))
            and bool(re.search(r'"session_id"\s*:\s*\d+', result))
            and not re.search(r'"exit_code"\s*:\s*-?\d+', result))


_BACKGROUND = re.compile(r'"run_in_background":\s*true|"backgroundTaskId":\s*"|\ACommand running in background')
_EDITED = re.compile(r"\A(?:File created successfully at: |The file )(\S+)")


def _result_path(ev: dict[str, Any]) -> list[str]:
    """Older records cut the tool input before the file name. Some results repeat it."""
    m = _EDITED.match(ev.get("tool_result") or "")
    return [m[1]] if m and "/" in m[1] else []


def checks(sess: Session, patterns: list[str]) -> list[tuple[float, str, str, str]]:
    """Builds and tests of a session: (time, step, passed | failed | unknown, folder of a preceding cd)."""
    out = []
    for ts, cmd, ok in sess.commands:
        if found := find_check(cmd, ok, patterns, (ts, cmd) in sess.background):
            out.append((ts, *found))
    return out


def verified_after_edit(sess: Session, patterns: list[str]) -> bool:
    """A build or test ran after the last edit and is not known to have failed."""
    last_edit = max((ts for ts, _ in sess.edits), default=0.0)
    return any(ts >= last_edit and outcome != "failed" for ts, _, outcome, _ in checks(sess, patterns))


def passed_checks(sessions: dict[str, Session], patterns: list[str]) -> dict[str, tuple[int, float]]:
    """Commands that are safe to repeat: how often each passed and when last. A check that ran in a subfolder keeps
    its cd; one from outside the project is left out."""
    used: dict[str, tuple[int, float]] = {}
    for sess in sessions.values():
        for ts, step, outcome, folder in checks(sess, patterns):
            example = command_example(step) if outcome == "passed" else ""
            if not example:
                continue
            if folder and folder not in (".", "./") and folder.rstrip("/") not in _repo_prefixes(sess.repo):
                folder = _rel(folder.rstrip("/"), sess.repo).removeprefix("./")
                if _outside_repo(folder) or not re.fullmatch(r"[A-Za-z0-9_./+-]{1,80}", folder):
                    continue
                example = f"cd {folder} && {example}"
            count, last = used.get(example, (0, 0.0))
            used[example] = (count + 1, max(last, ts))
    return used


def build_sessions(events: list[dict[str, Any]]) -> dict[str, Session]:
    sessions: dict[str, Session] = {}
    for ev in events:
        if _legacy_start(ev):
            continue
        sid = ev.get("session_id") or f"anon:{ev.get('cwd', '')}:{int(float(ev.get('ts', 0)) // 3600)}"
        sess = sessions.setdefault(sid, Session(id=sid, repo=ev.get("repo") or ""))
        ts = float(ev.get("ts") or 0)
        kind = ev.get("event")
        if kind == "prompt" and ev.get("text"):
            sess.prompts.append((ts, ev["text"]))
        elif kind in ("assistant", "subagent_stop") and ev.get("text"):
            sess.assistant.append((ts, ev["text"]))
        elif kind == "compact":
            sess.compacts += 1
        elif kind == "permission":
            cmd = command_from_tool_input(ev.get("tool_input", "")) if _is_shell(ev) else ""
            sess.permissions.append({"ts": ts, "tool": ev.get("tool_name", ""), "command": cmd})
        if kind in ("tool_post", "tool_fail"):
            tool = ev.get("tool_name") or ""
            failed = is_failure(ev)
            if _is_shell(ev):
                cmd = command_from_tool_input(ev.get("tool_input", ""))
                if cmd:
                    sess.commands.append((ts, cmd, not failed))
                    if _BACKGROUND.search(ev.get("tool_input") or "") or _BACKGROUND.search(ev.get("tool_result") or ""):
                        sess.background.add((ts, cmd))
            elif EDIT_TOOL.search(tool) and not failed:
                sess.edit_count += 1
                for p in paths_from_tool_input(ev.get("tool_input", "")) or _result_path(ev) or [""]:
                    sess.edits.append((ts, _rel(p, ev.get("repo", ""))))
        if is_failure(ev):
            cmd = command_from_tool_input(ev.get("tool_input", "")) if _is_shell(ev) else ""
            sess.failures.append({
                "ts": ts,
                "tool": ev.get("tool_name") or ("agent" if kind == "error" else ""),
                "command": cmd,
                "error": ev.get("text") or ev.get("tool_result") or "",
                "context": (ev.get("extra") or {}).get("error_context", ""),
            })
    for sess in sessions.values():
        for seq in (sess.prompts, sess.assistant, sess.edits, sess.commands):
            seq.sort(key=lambda x: x[0])
    return sessions


def compute_stats(events: list[dict[str, Any]], sessions: dict[str, Session]) -> dict[str, Any]:
    counts = Counter(e.get("event") for e in events)
    ts_values = [float(e.get("ts") or 0) for e in events if e.get("ts")]
    return {
        "events": len(events),
        "activity_events": len(events) - counts["session_start"] - counts["session_end"],
        "hook_events": sum(e.get("source") == "hook" for e in events),
        "log_events": sum(str(e.get("source", "")).endswith("-log") for e in events),
        "sessions": len(sessions),
        "prompts": counts.get("prompt", 0),
        "tool_calls": counts["tool_post"] + counts["tool_fail"] - sum(map(_legacy_start, events)),
        "failures": sum(len(s.failures) for s in sessions.values()),
        "permissions": counts.get("permission", 0),
        "compacts": counts.get("compact", 0),
        "edits": sum(s.edit_count for s in sessions.values()),
        "assistant_turns": counts.get("assistant", 0),
        "redactions": sum(int((e.get("extra") or {}).get("redactions", 0)) for e in events),
        "formats": dict(Counter(e.get("format", "") for e in events)),
        "since": _iso(min(ts_values)) if ts_values else "",
        "until": _iso(max(ts_values)) if ts_values else "",
    }


def _previous_assistant(sess: Session, ts: float) -> str:
    before = [t for (t_ts, t) in sess.assistant if t_ts < ts]
    return short(before[-1], 100) if before else ""


def _edit_globs(sessions: dict[str, Session], session_ids: set[str]) -> list[str]:
    counter: Counter[str] = Counter()
    for sid in session_ids:
        for _, path in sessions[sid].edits:
            # リポジトリ外の編集から applyTo を作らない（glob_for は先頭の / を剥がしてしまう）
            if path and not _outside_repo(path):
                counter[glob_for(path)] += 1
    return [g for g, _ in counter.most_common(2)]


def _covering_instruction(rule: str, inv: Inventory | None) -> str:
    if inv is None:
        return ""
    rule_kw = keywords(rule)
    rule_sh = shingles(rule)
    for path, text in inv.instruction_texts():
        for line in text.splitlines():
            if len(line.strip()) < 4:
                continue
            line_kw = keywords(line)
            strong = {w for w in rule_kw & line_kw if len(w) >= 2}
            if (strong and len(strong) >= max(1, len(rule_kw) // 2)) or containment(rule_sh, shingles(line)) >= 0.6:
                return path
    return ""


def _directive_items(sessions: dict[str, Session]) -> list[tuple[str, str, float]]:
    items = []
    for sess in sessions.values():
        for ts, text in sess.prompts:
            if text.lstrip().startswith("/tsumugi") or followup_kind(text) == "continue":
                continue
            for sent in directive_sentences(text):
                items.append((sent, sess.id, ts))
    return items


def correction_signals(sessions: dict[str, Session], cfg: dict[str, Any], inv: Inventory | None) -> list[Signal]:
    items = _directive_items(sessions)
    texts = [i[0] for i in items]
    out = []
    for members in cluster_keywords([keywords(t) for t in texts], threshold=0.5, mode="overlap"):
        if len(members) < 2:
            continue
        rep_idx = min(members, key=lambda i: (-len(keywords(texts[i])), len(texts[i])))
        rule = texts[rep_idx]
        sids = {items[i][1] for i in members}
        evidence = []
        for i in members[:6]:
            sent, sid, ts = items[i]
            ev = {"session": sid[:12], "time": _iso(ts), "text": short(sent, 160)}
            prev = _previous_assistant(sessions[sid], ts)
            if prev:
                ev["after"] = prev
            evidence.append(ev)
        covered = _covering_instruction(rule, inv)
        variants = list(dict.fromkeys(short(texts[i], 120) for i in members))[:5]
        summary = local(cfg, '同じ趣旨の指摘が {0} 回（{1} セッション）。', 'Similar feedback occurred {0} times across {1} sessions.').format(len(members), len(sids))
        if covered:
            summary += local(cfg, ' {0} に関連する記述があるのに繰り返されています（指示が効いていない可能性）。', ' It persists despite guidance in {0}.').format(covered)
        out.append(Signal(
            id=stable_id("correction", norm(rule), prefix="s-"),
            kind="correction",
            title=short(rule, 60),
            summary=summary,
            count=len(members),
            sessions=sorted(sids),
            evidence=evidence,
            targets=_edit_globs(sessions, sids) or ["**"],
            dimensions=["context"],
            strength=len(members) * 1.5 + len(sids) + (1.0 if covered else 0.0),
            data={"rule": rule, "variants": variants, "covered_by": covered},
        ))
    return out


_DATA_FILE = re.compile(
    r"(?<![a-z0-9_.-])([a-z0-9_-][a-z0-9_.-]*)\.(csv|tsv|jsonl?|xlsx|xml|ya?ml|txt|log)(?![a-z0-9_-]|\.[a-z0-9])",
    re.ASCII | re.IGNORECASE,
)


def _file_task(requests: list[str]) -> dict[str, Any] | None:
    """Compare full requests before truncating or sampling the displayed examples."""
    template = None
    names = set()
    titles = set()
    for text in requests:
        matches = list(_DATA_FILE.finditer(text))
        if len(matches) != 1:
            return None
        match = matches[0]
        candidate = text[:match.start(1)] + '[file]' + text[match.end(1):]
        if template is not None and candidate != template:
            return None
        template = candidate
        names.add(match[1].lower())
        title = short(text, 60)
        if not title.endswith("…"):
            titles.add(title)
    if template is None:
        return None
    return dict(title=short(template, 60), slug=f"{match[2].lower()}-task-{stable_id(template)}",
                varies=len(names) > 1, titles=titles)


def recurring_prompt_signals(sessions: dict[str, Session], cfg: dict[str, Any]) -> list[Signal]:
    acfg = cfg["analysis"]
    items = []
    for sess in sessions.values():
        for ts, text in sess.prompts:
            if text.lstrip().startswith(("/tsumugi", "<command-")) or followup_kind(text):
                continue  # approvals and routine follow-ups are not requests worth a skill
            sents = sentences(text)
            directives = directive_sentences(text)
            if sents and len(directives) * 2 >= len(sents):
                continue  # mostly a correction, handled elsewhere
            items.append((text, sess.id, ts))
    texts = [i[0] for i in items]
    out = []
    for members in cluster_keywords([keywords(t) for t in texts], threshold=0.45, mode="jaccard"):
        sids = {items[i][1] for i in members}
        if len(members) < int(acfg["min_cluster_size"]) or len(sids) < int(acfg["min_sessions"]):
            continue
        requests = [texts[i] for i in members]
        rep = min(requests, key=len)
        multi_step = any(STEP_MARKERS.search(t) or len(t) > 160 for t in requests)
        data = {"examples": list(dict.fromkeys(short(t, 160) for t in requests))[:5], "multi_step": multi_step}
        summary = local(
            cfg,
            '似た依頼が {0} 回（{1} セッション）。スキル化すると毎回の説明が要らなくなります。',
            'Similar requests occurred {0} times across {1} sessions. A skill could reduce repeated explanations.',
        )
        if not multi_step and all(map(is_vague_request, requests)):
            data["report_only"] = True
            summary = local(
                cfg,
                '似た依頼が {0} 回（{1} セッション）。具体的な手順や条件が読み取れないため、スキルの下書きは見送りました。',
                'Similar requests occurred {0} times across {1} sessions. They state no procedure or condition, so no skill was drafted.',
            )
        out.append(Signal(
            id=stable_id("recurring", norm(rep), prefix="s-"),
            file_task=_file_task(requests),
            kind="recurring_prompt",
            title=short(rep, 60),
            summary=summary.format(len(members), len(sids)),
            count=len(members),
            sessions=sorted(sids),
            evidence=[{"session": items[i][1][:12], "time": _iso(items[i][2]), "text": short(texts[i], 160)} for i in members[:6]],
            targets=_edit_globs(sessions, sids),
            dimensions=["context", "cost"],
            strength=len(members) * 1.2 + len(sids),
            data=data,
        ))
    return out


def tool_failure_signals(sessions: dict[str, Session], cfg: dict[str, Any]) -> list[Signal]:
    verify = [p.lower() for p in cfg["analysis"]["verify_patterns"]]
    ignore = [p.lower() for p in cfg["analysis"]["ignore_commands"]]
    groups: dict[tuple[str, str, str], list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    for sess in sessions.values():
        for failure in sess.failures:
            head = shell_head(failure["command"], 2) if failure["command"] else ""
            key = (failure["tool"] or "?", head, error_signature(failure["error"], 60))
            groups[key].append((sess.id, failure))
    out = []
    for (tool, head, sig), members in groups.items():
        if len(members) < 2:
            continue
        recoveries: Counter[str] = Counter()
        for sid, failure in members:
            for ts, cmd, ok in sessions[sid].commands:
                if ok and failure["ts"] < ts <= failure["ts"] + 600:
                    rec_head = command_example(cmd)
                    if rec_head and shell_head(cmd, 2) != head and not any(rec_head.startswith(i) for i in ignore):
                        recoveries[rec_head] += 1
                        break
        recovered, rec_count = (recoveries.most_common(1)[0] if recoveries else ("", 0))
        sample = short(members[0][1]["error"], 120)
        sids = {sid for sid, _ in members}
        is_verify = is_verification(head, verify) or (bool(recovered) and is_verification(recovered, verify))
        label = f"`{head}`" if head else local(cfg, 'ツール {0}', 'Tool {0}').format(tool)
        summary = local(
            cfg,
            '{0} が {1} 回失敗（{2} セッション）。エラー例: {3}',
            '{0} failed {1} times across {2} sessions. Example: {3}',
        ).format(label, len(members), len(sids), sample)
        if recovered:
            summary += local(cfg, ' 直後に `{0}` で成功したケースが {1} 回あります。', ' The next command `{0}` succeeded {1} times.').format(recovered, rec_count)
        dims = ["tools"] + (["verification"] if is_verify else [])
        if tool == "agent":
            dims = ["observability", "cost"]
        out.append(Signal(
            id=stable_id("failure", tool, head, sig, prefix="s-"),
            kind="tool_failure",
            title=short(local(cfg, '{0} が繰り返し失敗: {1}', 'Repeated failure of {0}: {1}').format(label, sample), 70),
            summary=summary,
            count=len(members),
            sessions=sorted(sids),
            evidence=[{"session": sid[:12], "time": _iso(f["ts"]), "text": short(f"{f['command'] or f['tool']} → {f['error']}", 160)} for sid, f in members[:5]],
            dimensions=dims,
            strength=len(members) * 1.2 + (1.5 if recovered else 0.0),
            data={"tool": tool, "command_head": head, "error_sample": sample, "recovered_with": recovered, "recovered_count": rec_count},
        ))
    return out


def permission_signals(sessions: dict[str, Session], cfg: dict[str, Any]) -> list[Signal]:
    groups: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    for sess in sessions.values():
        for perm in sess.permissions:
            head = shell_head(perm["command"], 2) if perm["command"] else ""
            groups[head or perm["tool"] or "?"].append((sess.id, perm))
    out = []
    threshold = max(2, int(cfg["analysis"]["min_cluster_size"]))
    for key, members in groups.items():
        if len(members) < threshold:
            continue
        risky = bool(RISKY_HEADS.match(key))
        sids = {sid for sid, _ in members}
        advice = (
            local(cfg, '危険度が高い操作です。承認を残すか、明示的に禁止して人が実行する運用を指示に書きましょう。', 'High risk. Keep approval enabled or reserve the action for a person.')
            if risky else
            local(cfg, '安全な操作なら事前許可（許可リスト）に入れて、承認待ちの中断を減らせます。', 'For safe actions, consider an allowlist to reduce interruptions.')
        )
        out.append(Signal(
            id=stable_id("permission", key, prefix="s-"),
            kind="permission_friction",
            title=local(cfg, '`{0}` の承認要求が {1} 回', '{1} approval requests for `{0}`').format(key, len(members)),
            summary=local(
                cfg,
                '`{0}` の実行許可を {1} 回求められました（{2} セッション）。{3}',
                'Permission requested for `{0}` {1} times across {2} sessions. {3}',
            ).format(key, len(members), len(sids), advice),
            count=len(members),
            sessions=sorted(sids),
            evidence=[{"session": sid[:12], "time": _iso(p["ts"]), "text": short(p["command"] or p["tool"], 120)} for sid, p in members[:5]],
            dimensions=["tools", "hitl"],
            strength=len(members) * 0.8 + (1.0 if risky else 0.0),
            data={"key": key, "risky": risky, "recommendation": "deny_or_keep" if risky else "allow"},
        ))
    return out


def verification_gap_signals(sessions: dict[str, Session], cfg: dict[str, Any]) -> list[Signal]:
    verify = [p.lower() for p in cfg["analysis"]["verify_patterns"]]
    edited = [s for s in sessions.values() if s.edit_count > 0]
    gaps = []
    for sess in edited:
        if not verified_after_edit(sess, verify):
            gaps.append(sess)
    if len(gaps) < int(cfg["analysis"]["min_sessions"]):
        return []
    # Prefer what the project runs now. A command from an abandoned workflow only stands in, marked for review.
    used = passed_checks(sessions, verify)
    newest = max(ts for s in sessions.values() for seq in (s.prompts, s.edits, s.commands) for ts, *_ in seq)
    current = {c: v for c, v in used.items() if v[1] >= newest - RECENT_CHECKS}
    stale = {"verify_stale": True} if used and not current else {}
    suggested = sorted(current or used, key=lambda c: (-used[c][0], -used[c][1], c))[:3]
    return [Signal(
        id=stable_id("verification-gap", prefix="s-"),
        kind="verification_gap",
        title=local(cfg, '変更の後にビルド/テストが走っていないセッション {0}/{1}', 'Sessions missing a build or test after edits: {0}/{1}').format(len(gaps), len(edited)),
        summary=(
            local(
                cfg,
                'ファイルを編集したセッション {0} 件のうち {1} 件で、最後の編集の後にビルドやテストが実行されていません。終了時の自動チェックやCIでの検証を検討してください。',
                'Of {0} sessions with edits, {1} lacked a build or test after the final edit. Consider an end-of-session check or CI.',
            ).format(len(edited), len(gaps))
        ),
        count=len(gaps),
        sessions=sorted(s.id for s in gaps),
        evidence=[{"session": s.id[:12], "time": _iso(max(ts for ts, _ in s.edits)), "text": short(", ".join(sorted({p for _, p in s.edits if p})) or local(
            cfg,
            '(編集)',
            '(edit)',
        ), 120)} for s in gaps[:5]],
        targets=[],
        dimensions=["verification"],
        strength=len(gaps) * 1.3,
        data={"edited_sessions": len(edited), "gap_sessions": len(gaps), "verify_commands": order_build_first(suggested), **stale},
    )]


def context_pressure_signals(sessions: dict[str, Session], cfg: dict[str, Any]) -> list[Signal]:
    limit = int(cfg["analysis"].get("long_session_prompts", 15))
    compacted = [s for s in sessions.values() if s.compacts]
    long_sessions = [s for s in sessions.values() if len(s.prompts) >= limit]
    if not compacted and not long_sessions:
        return []
    total = sum(s.compacts for s in compacted)
    sids = sorted({s.id for s in compacted + long_sessions})
    return [Signal(
        id=stable_id("context-pressure", prefix="s-"),
        kind="context_pressure",
        title=local(cfg, 'コンテキスト圧縮 {0} 回 / 長いセッション {1} 件', 'Context compactions {0} / Long sessions {1}').format(total, len(long_sessions)),
        summary=(
            local(
                cfg,
                '会話が長くなり文脈の圧縮が起きています。タスクの分割、繰り返し説明している内容のスキル化、常に読み込まれる指示ファイルの肥大化を確認してください。',
                'Long conversations may trigger compaction. Split tasks, turn repeated instructions into skills and review the size of always-loaded files.',
            )
        ),
        count=total + len(long_sessions),
        sessions=sids,
        evidence=[{"session": s.id[:12], "time": _iso(s.prompts[0][0]) if s.prompts else "", "text": local(
            cfg,
            'プロンプト {0} 回 / 圧縮 {1} 回',
            'Prompts {0} / Compactions {1}',
        ).format(len(s.prompts), s.compacts)} for s in (compacted + long_sessions)[:5]],
        dimensions=["context", "cost"],
        strength=total * 1.0 + len(long_sessions) * 1.5,
        data={"compactions": total, "long_sessions": len(long_sessions)},
    )]


def command_signals(sessions: dict[str, Session], cfg: dict[str, Any]) -> list[Signal]:
    acfg = cfg["analysis"]
    verify = [p.lower() for p in acfg["verify_patterns"]]
    ignore = [p.lower() for p in acfg["ignore_commands"]]
    groups: dict[str, list[tuple[str, float, str]]] = defaultdict(list)
    for sess in sessions.values():
        for ts, cmd, ok in sess.commands:
            head = shell_head(cmd, 2)
            if not ok or not head or is_inline_script(cmd) or any(head == i or head.startswith(i + " ") for i in ignore):
                continue
            if head.startswith("make ") and is_make_preview(cmd):
                continue
            if head == "uv run":
                head = shell_head(cmd, 3)
            groups[head].append((sess.id, ts, cmd))
    verify_groups, other, observations = [], [], []
    for head, members in groups.items():
        sids = {m[0] for m in members}
        if len(members) < int(acfg["min_cluster_size"]) or len(sids) < int(acfg["min_sessions"]):
            continue
        examples = {command_example(m[2]) for m in members}
        if len(examples) != 1 or "" in examples:
            observations.append(Signal(
                id=stable_id("observed-command", head, prefix="s-"),
                kind="command_recurrence",
                title=local(cfg, '繰り返しの操作（{0} 回）: {1}', 'Repeated action ({0} times): {1}').format(len(members), head),
                summary=local(
                    cfg,
                    '{0} セッションで観測。対象や引数を一意に決められないため、実行手順の生成を見送りました。',
                    'Observed in {0} sessions. The target or arguments were ambiguous, so no procedure was generated.',
                ).format(len(sids)),
                count=len(members), sessions=sorted(sids), evidence=[],
                dimensions=["cost"], strength=len(members) * 0.4 + len(sids) * 0.5,
                data={"commands": [], "is_verify": False, "report_only": True},
            ))
            continue
        example = examples.pop()
        entry = (head, example, members, sids)
        (verify_groups if is_verification(example, verify) else other).append(entry)
    out = []
    if verify_groups:
        commands = order_build_first([e[1] for e in verify_groups])
        members = [m for e in verify_groups for m in e[2]]
        sids = set().union(*(e[3] for e in verify_groups))
        out.append(Signal(
            id=stable_id("commands-verify", *sorted(commands), prefix="s-"),
            kind="command_recurrence",
            title=short(local(cfg, 'ビルド/テストをエージェントが毎回手で実行: ', 'Repeated manual build or test: ') + ", ".join(f"`{c}`" for c in commands), 80),
            summary=(
                local(
                    cfg,
                    '{0} が合計 {1} 回（{2} セッション）実行されています。CIで自動実行すれば、エージェントの往復とレビュー前の確認漏れを減らせます。',
                    '{0} ran {1} times across {2} sessions. CI can reduce agent interactions and missed checks.',
                ).format(', '.join(commands), len(members), len(sids))
            ),
            count=len(members),
            sessions=sorted(sids),
            evidence=[{"session": m[0][:12], "time": _iso(m[1]), "text": short(m[2], 120)} for m in members[:5]],
            dimensions=["verification", "cost"],
            strength=len(members) * 0.5 + len(sids),
            data={"commands": commands, "is_verify": True},
        ))
    for head, example, members, sids in other:
        out.append(Signal(
            id=stable_id("commands", head, prefix="s-"),
            kind="command_recurrence",
            title=local(cfg, '`{0}` をエージェントが繰り返し実行（{1} 回）', 'Agent ran `{0}` repeatedly ({1} times)').format(example, len(members)),
            summary=local(
                cfg,
                '`{0}` が {1} 回（{2} セッション）実行されています。手順としてスキルにまとめる候補です。',
                '`{0}` ran {1} times across {2} sessions. Consider documenting the steps as a skill.',
            ).format(example, len(members), len(sids)),
            count=len(members),
            sessions=sorted(sids),
            evidence=[{"session": m[0][:12], "time": _iso(m[1]), "text": short(m[2], 120)} for m in members[:5]],
            dimensions=["cost"],
            strength=len(members) * 0.4 + len(sids) * 0.5,
            data={"commands": [example], "is_verify": False},
        ))
    return out + observations


def review_feedback_signals(events: list[dict[str, Any]], cfg: dict[str, Any]) -> list[Signal]:
    items = []
    for ev in events:
        if ev.get("event") == "review_comment":
            for sent in directive_sentences(ev.get("text", "")) or [ev.get("text", "")[:200]]:
                items.append((sent, ev.get("session_id", ""), float(ev.get("ts") or 0), (ev.get("extra") or {}).get("path", "")))
    texts = [i[0] for i in items]
    out = []
    for members in cluster_keywords([keywords(t) for t in texts], threshold=0.5, mode="overlap"):
        if len(members) < 2:
            continue
        rule = min((texts[i] for i in members), key=len)
        files = Counter(glob_for(items[i][3]) for i in members if items[i][3])
        prs = sorted({items[i][1] for i in members})
        out.append(Signal(
            id=stable_id("review", norm(rule), prefix="s-"),
            kind="review_feedback",
            title=short(rule, 60),
            summary=local(
                cfg,
                'レビューで同じ趣旨の指摘が {0} 回（{1} PR）。指示ファイルにしておくとエージェントもレビューも先回りできます。',
                'Similar feedback occurred {0} times across {1} PRs. Add an instruction to address it earlier.',
            ).format(len(members), len(prs)),
            count=len(members),
            sessions=prs,
            evidence=[{"session": items[i][1], "time": _iso(items[i][2]), "text": short(texts[i], 160)} for i in members[:5]],
            targets=[g for g, _ in files.most_common(2)] or ["**"],
            dimensions=["context", "hitl"],
            strength=len(members) * 1.4 + len(prs),
            data={"rule": rule, "variants": list(dict.fromkeys(short(texts[i], 120) for i in members))[:5], "covered_by": ""},
        ))
    return out


def followup_signals(sessions: dict[str, Session], cfg: dict[str, Any]) -> list[Signal]:
    """Many prompts that only approve, nudge on, ask for a test or a commit: the agent stops too often."""
    items = [(kind, sess.id, ts, text) for sess in sessions.values() for ts, text, kind in sess.followups()]
    items = [item for item in items if item[0]]
    prompts = sum(len(sess.prompts) for sess in sessions.values())
    sids = {item[1] for item in items}
    if (len(items) < max(5, int(cfg["analysis"]["min_cluster_size"])) or len(sids) < int(cfg["analysis"]["min_sessions"])
            or len(items) * 10 < prompts):
        return []
    counts = Counter(item[0] for item in items)
    examples = [short(t, 60) for t, _ in Counter(item[3].strip() for item in items).most_common(4)]
    return [Signal(
        id=stable_id("routine-followup", prefix="s-"),
        kind="routine_followup",
        title=local(cfg, '確認・継続だけの指示が {0} 回（{1} セッション）', 'Prompts that only approve or continue: {0} in {1} sessions').format(len(items), len(sids)),
        summary=local(
            cfg,
            'プロンプト {0} 件のうち {1} 件が「{2}」のような続行・承認・定型の指示でした（続行 {3} 件・テストや確認 {4} 件・コミットなど {5} 件）。エージェントが確認のために止まりすぎている可能性があります。',
            '{1} of {0} prompts were like "{2}": approving, continuing or routine (continue {3}, test or check {4}, commit and the like {5}). The agent may be stopping too often to ask.',
        ).format(prompts, len(items), examples[0], counts["continue"], counts["verify"], counts["vcs"]),
        count=len(items),
        sessions=sorted(sids),
        evidence=[{"session": sid[:12], "time": _iso(ts), "text": short(text, 80)} for _, sid, ts, text in items[:5]],
        dimensions=["hitl", "cost"],
        strength=len(items) * 0.3 + len(sids) * 0.5,
        data={"continue": counts["continue"], "verify": counts["verify"], "vcs": counts["vcs"],
              "prompts": prompts, "examples": examples},
    )]


def _secret_hits(event: dict[str, Any]) -> int:
    """Masked credentials in an event; emails and addresses are masked too but are not secrets.
    Events stored before the kinds were recorded only have the total."""
    extra = event.get("extra") or {}
    return int(extra.get("secrets", extra.get("redactions", 0)))


def secret_signals(events: list[dict[str, Any]], cfg=None) -> list[Signal]:
    hits = [(e, _secret_hits(e)) for e in events]
    hits = [(e, n) for e, n in hits if n]
    if not hits:
        return []
    total = sum(n for _, n in hits)
    sids = sorted({e.get("session_id", "") for e, _ in hits})
    return [Signal(
        id=stable_id("secrets", prefix="s-"),
        kind="secret_exposure",
        title=local(cfg, '会話やツール出力に秘密情報らしき文字列 {0} 件（保存前にマスク済み）', 'Potential secrets in conversations or tool output: {0} (masked before storage)').format(total),
        summary=local(
            cfg,
            'トークンや鍵がプロンプトやツール出力に現れています。秘密情報を貼らない運用、出力しない指示、hooksでの検査を検討してください。',
            'Tokens or keys appeared in prompts or tool output. Avoid pasting secrets, prevent disclosure and consider hook checks.',
        ),
        count=total,
        sessions=sids,
        evidence=[{"session": (e.get("session_id") or "")[:12], "time": _iso(float(e.get("ts") or 0)), "text": local(
            cfg,
            '{0} に {1} 件',
            '{0}: {1}',
        ).format(e.get('event'), n)} for e, n in hits[:5]],
        dimensions=["safety"],
        strength=2.0 + total,
        data={"redactions": total},
    )]


def extract_signals(events: list[dict[str, Any]], cfg: dict[str, Any], inv: Inventory | None = None) -> tuple[list[Signal], dict[str, Any]]:
    sessions = build_sessions(events)
    stats = compute_stats(events, sessions)
    signals: list[Signal] = []
    signals += correction_signals(sessions, cfg, inv)
    signals += recurring_prompt_signals(sessions, cfg)
    signals += tool_failure_signals(sessions, cfg)
    signals += permission_signals(sessions, cfg)
    signals += verification_gap_signals(sessions, cfg)
    signals += context_pressure_signals(sessions, cfg)
    signals += command_signals(sessions, cfg)
    signals += review_feedback_signals(events, cfg)
    signals += secret_signals(events, cfg)
    signals += followup_signals(sessions, cfg)
    signals.sort(key=lambda s: s.strength, reverse=True)
    # Observations cannot become a proposal. Frequent ones must not push out signals that can.
    actionable = [s for s in signals if not s.data.get("report_only")]
    observed = [s for s in signals if s.data.get("report_only")]
    acfg = cfg["analysis"]
    return actionable[: int(acfg.get("max_signals", 12))] + observed[: int(acfg.get("max_observations", 5))], stats
