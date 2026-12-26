"""Orchestration: analyze → propose → apply (stage / write / PR)."""
from __future__ import annotations

import json
import re
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import blocks, inventory, paths
from .config import load_config
from .language import english, local, tr
from .distill import build_digest, distill
from .engines import make_engine
from .gitops import open_proposal_pr
from .inventory import Inventory
from .lifecycle import sync, state_for, write_batch
from .llmcache import LLMCache, next_quota_reset, pause_quota, quota_paused_until, resume_quota
from .policy import safe_target, write_new, executable_draft_issue
from .proposals import Proposal, load_proposals_file, schema_json
from .redact import Redactor
from .render import render, target_paths
from .report import PROPOSAL_LABEL, build_report
from .signals import Signal, extract_signals
from .store import Store


@dataclass
class Analysis:
    repo: Path
    cfg: dict[str, Any]
    inv: Inventory
    signals: list[Signal]
    stats: dict[str, Any]
    hints: dict[str, str] = field(default_factory=dict)


def analyze(repo: Path, store: Store, cfg: dict[str, Any] | None = None) -> Analysis:
    repo = Path(repo).resolve()
    cfg = cfg or load_config(repo)
    since = time.time() - float(cfg["analysis"]["lookback_days"]) * 86400
    events = store.events(str(repo), since)
    inv = inventory.scan(repo, cfg)
    signals, stats = extract_signals(events, cfg, inv)
    work = paths.repo_work_dir(repo)
    from .learning import hints_for, observations
    hints = hints_for(signals, observations(repo, store, cfg), cfg)
    from .decisions import poor_hints
    present = {s.id for s in signals}
    for sid, text in poor_hints(store, repo, cfg).items():
        if sid in present:
            hints[sid] = f"{hints[sid]} {text}" if hints.get(sid) else text
    from .recurrence import fill_missing
    # Deployments made before bases were recorded: use the analysis their proposals came from, before it is replaced.
    fill_missing(store, repo, cfg)
    (work / "signals.json").write_text(
        json.dumps({"generated": time.time(), "stats": stats, "signals": [s.to_dict() for s in signals]}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (work / "digest.md").write_text(build_digest(signals, stats, inv, repo.name, cfg, hints=hints), encoding="utf-8")
    (work / "proposal-schema.json").write_text(schema_json(cfg) + "\n", encoding="utf-8")
    return Analysis(repo, cfg, inv, signals, stats, hints)


def _previous_counts(repo: Path) -> dict[str, int] | None:
    path = paths.repo_work_dir(repo) / "previous-signals.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {str(k): int(v) for k, v in data.items()}
    except (ValueError, TypeError):
        return None


def rejected_signals(store: Store, repo: Path) -> set[str]:
    prefix = f"rejected-signal:{repo}:"
    rows = store.conn.execute("SELECT key FROM meta WHERE substr(key, 1, ?) = ?", (len(prefix), prefix)).fetchall()
    return {r[0][len(prefix):] for r in rows}


def propose(analysis: Analysis, store: Store, engine_kind: str | None = None,
            progress: Callable[..., None] | None = None,
            force: bool = False) -> tuple[list[Proposal], list[dict[str, Any]], str]:
    """force skips reuse of earlier LLM answers and retries Copilot during a recorded quota pause."""
    # A first event may arrive well before a pattern is detectable.
    if not analysis.signals and (engine_kind or analysis.cfg["engine"]["kind"]) != "vscode":
        return [], [], local(analysis.cfg, "未実行", "Not run")
    engine, kind = make_engine(analysis.cfg["engine"], engine_kind)
    if kind == "vscode":
        return [], [], "vscode"
    repo = str(analysis.repo)
    previous = store.proposals(repo)
    rejected = {p["fingerprint"] for p in previous if p["review_status"] == "rejected"}
    skip = rejected_signals(store, analysis.repo)
    signals = [s for s in analysis.signals if s.id not in skip]
    cache = LLMCache(store, repo, analysis.cfg["engine"]["cache_days"], force) if engine is not None else None
    copilot = getattr(engine, "name", "") == "copilot-cli"
    paused = quota_paused_until(store) if copilot and not force else 0.0
    proposals, log = distill(signals, analysis.cfg, analysis.inv, engine, rejected, progress, hints=analysis.hints,
                             cache=cache, quota_paused=bool(paused),
                             known_titles={p["fingerprint"]: p["title"] for p in previous})
    if copilot:
        if any(e.get("quota_hit") for e in log):
            paused = next_quota_reset(time.time())
            pause_quota(store, paused)
        elif any(e.get("called") and "llm_error" not in e for e in log):
            resume_quota(store)
        for entry in log:
            if entry.get("fallback_reason") == "copilot_monthly_quota":
                entry["retry_after"] = paused
    if cache is not None:
        cache.prune()
    sources = {p.engine for p in proposals}
    label = " + ".join(sorted(sources)) if sources else "none"
    proposals = carried_over(analysis, store, proposals) + proposals
    save_proposals(analysis.repo, proposals, label)
    for p in proposals:
        sync(store, analysis.repo, p, analysis.cfg)
    store.record_generation(repo, log)
    return proposals, log, label


_SIGNAL_ID = re.compile(r"s-[0-9a-f]{8,}")


def carried_over(analysis: Analysis, store: Store, fresh: list[Proposal]) -> list[Proposal]:
    """Saved proposals a new cycle must keep: those with no signal behind them (an initial design,
    hand-written ones) and accepted ones not yet applied. Rejected ones are dropped. Proposals made
    from signals are otherwise replaced by the current signals' proposals."""
    saved, _, saved_label = load_proposals(analysis.repo, analysis.cfg)
    new = {p.fingerprint() for p in fresh}
    keep = []
    for p in saved:
        if p.fingerprint() in new:
            continue
        state = state_for(store, analysis.repo, p, analysis.cfg)
        if state.get("review_status") == "rejected":
            continue
        from_signal = any(_SIGNAL_ID.fullmatch(str(e)) for e in p.evidence)
        if not from_signal or (state.get("review_status") == "accepted" and state.get("deploy_status") != "applied"):
            if (p.engine == "heuristic" and not from_signal and saved_label
                    and saved_label not in ("heuristic", "none") and " + " not in saved_label):
                p.engine = saved_label  # keep who wrote it, e.g. an initial design
            keep.append(p)
    return keep


def save_proposals(repo: Path, proposals: list[Proposal], engine_label: str) -> Path:
    path = paths.repo_work_dir(repo) / "proposals.json"
    payload = {"engine": engine_label, "generated": time.time(),
               "proposals": [dict(p.to_dict(), fingerprint=p.fingerprint()) for p in proposals]}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def load_proposals(repo: Path, cfg: dict[str, Any], path: Path | None = None) -> tuple[list[Proposal], list[str], str]:
    path = path or paths.repo_work_dir(repo) / "proposals.json"
    if not path.exists():
        return [], [tr("{0} がありません", "Missing file: {0}").format(path)], ""
    text = path.read_text(encoding="utf-8")
    proposals, errors = load_proposals_file(text, Redactor(cfg))
    try:
        engine = str(json.loads(text).get("engine") or "")
    except (ValueError, AttributeError):
        engine = ""
    if proposals and not engine:
        engine = proposals[0].engine
    for p in proposals:  # keep the label produced by the engine that wrote the file
        if p.engine in ("llm", "vscode") and engine and engine != "none" and " + " not in engine:
            p.engine = engine
    return proposals, errors, engine or "vscode"


def pr_body(analysis: Analysis, proposals: list[Proposal], engine_label: str) -> str:
    if english(analysis.cfg):
        rows = "\n".join(
            f"| {p.id} | {p.kind} | {', '.join(target_paths(p, analysis.cfg)) or 'Report only'} | {p.risk} | {p.title} |"
            for p in proposals
        )
        st = analysis.stats
        return (
            "tsumugi generated these drafts from Copilot activity. Review them before merging.\n\n"
            f"- Sessions {st.get('sessions', 0)} / Prompts {st.get('prompts', 0)} / Failures {st.get('failures', 0)}\n"
            f"- Engine: {engine_label}\n- Details: `{analysis.cfg['outputs']['report_path']}`\n\n"
            "| ID | Type | Output | Risk | Title |\n|---|---|---|---|---|\n" + rows +
            "\n\nRaw conversation logs stay local. Review hooks and workflows carefully because they run commands.\n"
        )
    rows = "\n".join(
        f"| {p.id} | {PROPOSAL_LABEL.get(p.kind, p.kind)} | {', '.join(target_paths(p, analysis.cfg)) or '（レポートのみ）'} | {p.risk} | {p.title} |"
        for p in proposals
    )
    st = analysis.stats
    return (
        "tsumugi が Copilot とのやり取りからハーネス改善の下書きを作りました。**すべて下書きです。** 内容を確認してから取り込んでください。\n\n"
        f"- データ: セッション {st.get('sessions', 0)} / プロンプト {st.get('prompts', 0)} / 失敗 {st.get('failures', 0)}\n"
        f"- エンジン: {engine_label}\n"
        f"- 詳細: `{analysis.cfg['outputs']['report_path']}`\n\n"
        "| ID | 種類 | 出力先 | リスク | タイトル |\n|---|---|---|---|---|\n" + rows + "\n\n"
        "会話ログそのものは開発者のPCから出ていません（マスク済みの要約のみ）。\n"
        "hooks とワークフローはコマンドを実行するので、特に注意してレビューしてください。\n"
    )


def report_only(analysis: Analysis, proposals: list[Proposal], engine_label: str) -> str:
    repo, cfg = analysis.repo, analysis.cfg
    report = build_report(repo.name, cfg, analysis.inv, analysis.signals, analysis.stats,
                          proposals, engine_label, _previous_counts(repo))
    target = paths.repo_work_dir(repo) / "HARNESS_REPORT.md"
    target.write_text(report, encoding="utf-8")
    return str(target)


def report_saved(analysis: Analysis, store: Store) -> str:
    repo = analysis.repo
    if not (paths.repo_work_dir(repo) / "proposals.json").exists():
        return report_only(analysis, [], local(analysis.cfg, "未実行", "Not run"))
    proposals, errors, label = load_proposals(repo, analysis.cfg)
    if errors:
        raise ValueError("; ".join(errors))
    visible = [p for p in proposals if store.proposal_status(p.fingerprint(), str(repo)) != "rejected"]
    return report_only(analysis, visible, label)


def apply(analysis: Analysis, store: Store, proposals: list[Proposal], engine_label: str,
          mode: str | None = None, *, ids: list[str] | None = None, publish: bool = False, require_approval: bool = True) -> dict[str, Any]:
    cfg, repo = analysis.cfg, analysis.repo
    mode = mode or str(cfg["outputs"].get("mode", "stage"))
    if mode not in ("stage", "write", "pr"):
        raise ValueError(f"unknown mode: {mode}")
    if publish and mode != "pr":
        raise ValueError("--publish requires --mode pr")
    if ids:
        missing = set(ids) - {p.id for p in proposals}
        if missing:
            raise ValueError("unknown proposal IDs: " + ", ".join(sorted(missing)))
        proposals = [p for p in proposals if p.id in ids]
    date = time.strftime("%Y-%m-%d")
    files: dict[str, str] = {}
    by_proposal: dict[str, set[str]] = {}
    selected = []
    blocked = {}
    report_rel = str(cfg["outputs"]["report_path"])
    safe_target(repo, report_rel)
    skipped_signals = rejected_signals(store, repo)
    for p in proposals:
        if store.proposal_status(p.fingerprint(), str(repo)) == "rejected" or skipped_signals.intersection(p.evidence):
            blocked[p.id] = "rejected"
            continue
        if mode != "stage" and p.kind in ("hook", "workflow"):
            blocked[p.id] = "executable proposal: stage and manually review"
            continue
        if mode != "stage" and require_approval and state_for(store, repo, p, cfg).get("review_status") != "accepted":
            blocked[p.id] = "current revision is not accepted; review with show then accept"
            continue
        issue = executable_draft_issue(p, cfg)
        if issue:
            blocked[p.id] = issue
            selected.append(p)
            by_proposal[p.fingerprint()] = set()
            continue
        rendered = render(p, cfg, date)
        for rel in rendered:
            safe_target(repo, rel)
            if rel == report_rel or (rel in files and not blocks.is_block(rel)):
                raise ValueError(f"output path collision: {rel}")
        for rel, content in rendered.items():
            if rel in files:  # several blocks for AGENTS.md
                if mode == "write":
                    raise ValueError(local(cfg, "{0} への追記は 1 回の適用につき 1 件です。--id で 1 件ずつ適用してください。",
                                           "Only one proposal per run can be appended to {0}. Apply them one at a time with --id.").format(rel))
                files[rel] += "\n" + content
            else:
                files[rel] = content
        by_proposal[p.fingerprint()] = set(rendered)
        selected.append(p)
    for p in selected:
        sync(store, repo, p, cfg)
    report_path = report_only(analysis, selected, engine_label)
    report = Path(report_path).read_text(encoding="utf-8")
    work = paths.repo_work_dir(repo)
    result: dict[str, Any] = {"mode": mode, "files": sorted(files), "report": report_path,
                              "blocked": blocked, "proposals": [p.id for p in selected]}
    completed: set[str] = set()
    if mode != 'stage' and require_approval and blocked:
        result.update(files=[], proposals=[], written=[], skipped=[], note=local(cfg, '承認・安全性チェックのためバッチ全体を中止', 'Batch stopped by approval or safety checks'))
        return result
    if mode == "write":
        owners = {rel: (p.fingerprint(), state_for(store, repo, p, cfg)["revision"]) for p in selected for rel in by_proposal[p.fingerprint()]}
        written, skipped, op, created = write_batch(store, repo, files, owners)
        completed = set(written)
        if created:
            from .recurrence import remember
            remember(store, repo, op, [p for p in selected if by_proposal[p.fingerprint()]])
        result.update(written=written, skipped=skipped, deployment_id=op, created=created)
    elif mode == "pr":
        if not files:
            result.update(pr="", note=local(cfg, "ファイルを伴う提案がないため、PRは作りませんでした。", "No files to propose. No PR created."))
        else:
            title = local(cfg, "tsumugi: ハーネス改善の提案 {0} 件（{1}）", "tsumugi: {0} harness proposals ({1})").format(len(selected), date)
            result.update(open_proposal_pr(repo, files, title,
                          "Generated drafts. Review all changes before merging. Raw evidence stays local.",
                          base=str(cfg["outputs"].get("pr_base", "")), push=publish,
                          draft=bool(cfg["outputs"].get("pr_draft", True))))
            completed = set(files)
    else:
        # Each run gets a new immutable-by-convention snapshot; never delete prior drafts.
        out_root = safe_target(work, "out")
        out_root.mkdir(parents=True, exist_ok=True)
        out = Path(tempfile.mkdtemp(prefix="run-", dir=out_root))
        for rel, content in {**files, report_rel: report}.items():
            # A draft named AGENTS.md would replace the real one if copied over the project.
            write_new(out, rel + ".tsumugi-append.md" if blocks.is_block(rel) else rel, content)
        completed = set(files)
        result["dir"] = str(out)
    status = {"stage": "staged", "write": "applied", "pr": "branch"}[mode]
    if mode == "pr" and result.get("pushed") == "yes":
        status = "pr" if result.get("pr") else "pushed"
    for p in selected:
        targets = by_proposal[p.fingerprint()]
        if targets and targets <= completed:
            store.upsert_proposal(p.fingerprint(), p.id, str(repo), p.kind, p.title, status)
    if analysis.stats["activity_events"]:
        (work / "previous-signals.json").write_text(json.dumps({s.id: s.count for s in analysis.signals}), encoding="utf-8")
    store.record_run(str(repo), {"mode": mode, "proposals": len(selected), "signals": len(analysis.signals), "engine": engine_label})
    return result


def run_cycle(repo: Path, store: Store, engine_kind: str | None = None, mode: str | None = None,
              progress: Callable[..., None] | None = None, force: bool = False) -> dict[str, Any]:
    analysis = analyze(repo, store)
    proposals, log, label = propose(analysis, store, engine_kind, progress, force)
    if label == "vscode":
        return {"handoff": True, "digest": str(paths.repo_work_dir(analysis.repo) / "digest.md"), "signals": len(analysis.signals)}
    if not analysis.signals:
        report = report_saved(analysis, store)
        # A due daemon cycle must still advance its prompt watermark.
        store.record_run(str(analysis.repo), {"mode": "report", "signals": 0, "proposals": 0, "engine": label})
        return {"mode": "report", "signals": 0, "proposals": [], "engine": label,
                "report": report}
    result = apply(analysis, store, proposals, label, mode or "stage")
    result.update(log=log, engine=label, signals=len(analysis.signals))
    return result
