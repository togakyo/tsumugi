"""Command-line interface."""
from __future__ import annotations

import argparse
import json
import os
import plistlib
import shlex
import sys
import time
from pathlib import Path
from typing import Any

from .language import display, generation_summary, label, override, system_language, tr
from . import __version__, hooks, paths, state
from .config import DEFAULT_CONFIG_TOML, configured_language, load_config, repo_config_path
from .engines import make_engine
from .distill import cache_summary, quota_warning
from .ingest import import_copilot_sessions, import_files, ingest_all
from .pipeline import analyze, apply, load_proposals, propose, report_saved, run_cycle
from .store import Store
from .lifecycle import state_for, sync, history, undo
from .templates import CI_REVIEW_MINER, SYSTEMD_UNIT
from .uninstall import LAUNCHD_LABEL


def _repo(args: argparse.Namespace) -> Path:
    root = Path(args.repo).resolve() if getattr(args, "repo", None) else paths.find_repo_root()
    if root is None:
        raise SystemExit(tr('gitリポジトリの中で実行するか、--repo でリポジトリを指定してください。', 'Run inside a Git repository or specify --repo.'))
    return root


def _fmt_time(ts: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts)) if ts else "-"


def _print_progress(sig: Any, proposal: Any, entry: dict[str, Any]) -> None:
    note = tr('（LLM失敗→規則ベース: {0}）', '(LLM failed, using rules instead · {0})').format(entry['llm_error'][:60]) if entry.get("llm_error") else ""
    if entry.get("fallback_reason"):
        note = ""  # The cycle summary reports the quota warning once, including skipped proposals.
    if entry.get("cache") == "hit" and "proposal" in entry:
        note = tr('（前回の結果を再利用）', '(reused)')
    print(f"  - {sig.kind:<19} → {proposal.kind:<11} {proposal.title[:48]} [{entry.get('engine')}] {note}")
    if entry.get("observation"):
        print(f"    {entry['observation']}")


def _print_result(result: dict[str, Any]) -> None:
    if usage := cache_summary(result.get("log", [])):
        print(usage)
    if warning := quota_warning(result.get("log", [])):
        print(warning, file=sys.stderr)
    if result.get("handoff"):
        print(tr('VS Codeで仕上げる準備ができました:', 'Ready for VS Code'))
        print(tr('  1. VS Codeのチャットでモデル（ローカルLLMなど）を選び、/tsumugi-distill を実行', '  1. Choose a model in VS Code Chat and run /tsumugi-distill.'))
        print(f"     （digest: {result['digest']}）")
        print(tr('  2. .tsumugi/proposals.json ができたら `tsumugi apply`', '  2. Once .tsumugi/proposals.json is ready, run tsumugi apply.'))
        return
    if result.get("mode") == "report":
        print(tr('シグナルが0件のため、保存済みの提案と下書きは変更していません。', 'No signals. Saved proposals and drafts are unchanged.'))
        print(tr('レポート: {0}', 'Report: {0}').format(result['report']))
        return
    print(tr(
        'シグナル {0} 件 → 提案 {1} 件（エンジン: {2}）',
        'Signals {0} → Proposals {1} (engine: {2})',
    ).format(result.get('signals', 0), len(result.get('proposals', [])), result.get('engine', '-')))
    if result.get("mode") == "stage":
        print(tr('下書き: {0}', 'Drafts: {0}').format(result.get('dir')))
    elif result.get("mode") == "write":
        print(tr('書き込み: ', 'Written: ') + (", ".join(result.get("written", [])) or tr('なし', 'none')))
        if result.get("deployment_id"):
            print(tr('適用ID: {0}（tsumugi undo {1} で取消）', 'Deployment {0} (undo with tsumugi undo {1})').format(result['deployment_id'], result['deployment_id']))
        if result.get("skipped"):
            print(tr('競合のためバッチ全体を中止: ', 'Batch stopped due to conflicts: ') + ", ".join(result["skipped"]))
    elif result.get("mode") == "pr":
        if result.get("pr"):
            print(tr('ドラフトPR: {0}', 'Draft PR: {0}').format(result['pr']))
        elif result.get("note"):
            print(result["note"])
        else:
            print(tr(
                'ブランチ {0} を作成（push: {1}） {2}',
                'Created branch {0} (push: {1}) {2}',
            ).format(result.get('branch'), result.get('pushed'), result.get('pr_error', '')))
    if result.get("note") and result.get("mode") == "write":
        print(result["note"])
    for pid, reason in result.get("blocked", {}).items():
        print(tr('対象外: {0}: {1}', 'Skipped {0}: {1}').format(pid, reason))
    print(tr('レポート: {0}', 'Report: {0}').format(result.get('report')))


def _output_agents(cfg: dict[str, Any], agents: list[str]) -> list[str]:
    """Who generated files must reach: the clients just chosen, plus any the user configured globally."""
    chosen = cfg["outputs"]["agents"]
    return agents if chosen == ["copilot"] else [*chosen, *(a for a in agents if a not in chosen)]


def _initialize(repo: Path, *, workspace: bool, claude: bool, user_hooks: bool = False, hook_style: str = "copilot",
                agents: list[str] | None = None, agent_logs: list[str] | None = None, quiet: bool = False) -> None:
    def say(text: str) -> None:
        if not quiet:
            print(text)

    if agents is None:
        agents = [a for a, on in (("copilot", workspace or not claude), ("claude", claude)) if on]
    hooks.check_project_install(repo, workspace=workspace, claude=claude)
    paths.repo_work_dir(repo)
    cfg_path = repo_config_path(repo)
    cfg = load_config(repo)
    hooks.ensure_excludes(repo, [".tsumugi/"] if not workspace else None)
    if not cfg_path.exists():
        config = DEFAULT_CONFIG_TOML.replace('hook_style = "copilot"', f'hook_style = "{hook_style}"')
        if cfg["general"]["language"] == "en":
            config = config.replace('language = "ja"', 'language = "en"', 1)
        config = config.replace('agents = ["copilot"]', f"agents = {json.dumps(_output_agents(cfg, agents))}", 1)
        if agent_logs:
            config = config.replace("agent_logs = []", f"agent_logs = {json.dumps(agent_logs)}", 1)
        with cfg_path.open("x", encoding="utf-8") as fh:
            fh.write(config)
    elif missing := [a for a in agents if a not in cfg["outputs"]["agents"]]:
        say(tr('⚠ 今の設定では、提案が {0} に届きません。.tsumugi/config.toml の [outputs] を agents = {1} に変えてください（自動では変更しません）。',
               '⚠ With the current settings, proposals do not reach {0}. Set agents = {1} under [outputs] in .tsumugi/config.toml (not changed automatically).').format(
            ", ".join(missing), json.dumps([*cfg["outputs"]["agents"], *missing])))
    if workspace:
        for rel in hooks.install_workspace(repo):
            say(tr('  設定済み: {0}', '  Configured: {0}').format(rel))
    if user_hooks:
        say(tr('  作成: {0}（Copilot CLI 全体）', '  Created: {0} (all Copilot CLI projects)').format(hooks.install_user()))
    if claude:
        hooks.install_claude(repo)
        say(tr('  設定済み: {0}', '  Configured: {0}').format(hooks.CLAUDE_SETTINGS))
    paths.register_repo(repo)
    say(tr('tsumugi を有効にしました: {0}', 'Enabled tsumugi in {0}').format(repo))
    say(tr('  設定: {0}', '  Settings: {0}').format(cfg_path))


def cmd_setup(args: argparse.Namespace) -> int:
    from .diagnostics import check_capture
    from .policy import repo_lock

    repo = _repo(args)
    if not repo.is_dir() or paths.git_root(repo) is None:
        raise ValueError(tr('setup には既存の Git リポジトリまたはそのサブフォルダを指定してください。', 'Setup requires an existing Git repository or a subdirectory.'))
    print(tr('対象プロジェクト: {0}', 'Project: {0}').format(repo))
    client = args.client
    if not client:
        if args.yes or args.dry_run:
            raise ValueError(tr('--yes または --dry-run には --client が必要です。', '--yes and --dry-run require --client.'))
        print(tr('収集用 hooks を追加するクライアントを選んでください。', 'Choose a client for collection hooks.'))
        try:
            choice = input(tr('1. Claude Code   2. Copilot   3. 両方   Enter で中止 > ', '1. Claude Code   2. Copilot   3. Both   Enter to cancel > ')).strip()
        except (EOFError, KeyboardInterrupt):
            choice = ""
        if not choice:
            print(tr('設定を中止しました。', 'Setup canceled.'))
            return 0
        client = {"1": "claude-code", "2": "copilot", "3": "both"}.get(choice)
        if not client:
            raise ValueError(tr('1、2、3 のいずれかを選んでください。', 'Choose 1, 2 or 3.'))
    workspace, claude = client != "claude-code", client != "copilot"
    if (repo / ".tsumugi").is_symlink() or repo_config_path(repo).is_symlink():
        raise ValueError(tr('シンボリックリンクの設定先は使用できません。', 'Configuration paths cannot be symbolic links.'))
    targets = hooks.check_project_install(repo, workspace=workspace, claude=claude)
    load_config(repo)
    config_note = tr(
        '既存の設定を維持',
        'Keep existing settings',
    ) if repo_config_path(repo).exists() else tr('新規作成、hook_style = {0}', 'Create with hook_style = {0}').format(client)
    print(f"  .tsumugi/config.toml（{config_note}）")
    for rel in targets:
        print(f"  {rel}")
    print(tr('プロジェクトを登録し、Git のローカル除外設定を更新します。', 'Register the project and update local Git exclusions.'))
    print(tr('プロンプトやツールの記録をマスクして手元に保存します。既存の別の hooks は残ります。', 'Masked prompts and tool records stay on this device. Other hooks are preserved.'))
    if args.dry_run:
        print(tr('プレビューのみ。変更していません。', 'Preview only. No changes made.'))
        return 0
    if not args.yes:
        try:
            confirm = input(tr('この内容で設定しますか？ [y/N] ', 'Apply these settings? [y/N] ')).strip().lower()
        except (EOFError, KeyboardInterrupt):
            confirm = ""
        if confirm not in ("y", "yes"):
            print(tr('設定を中止しました。', 'Setup canceled.'))
            return 0
    with repo_lock(repo):
        _initialize(repo, workspace=workspace, claude=claude, hook_style=client)
    check_capture(repo)
    print(tr('[PASS] 一時環境で模擬イベントの収集・マスク・取り込みを確認しました。', '[PASS] Verified collection, masking and ingestion with synthetic events.'))
    print(tr('対象フォルダで新しいセッションを開始し、入力後に tsumugi doctor で受信件数を確認してください。', 'Start a new session in the project, enter a prompt, then run tsumugi doctor.'))
    current = state.with_logs({"kind": "empty"}, repo)
    if current["kind"] == "logs":
        print("\n".join(state.lines(current)))
    return 0


def cmd_init(args: argparse.Namespace) -> int:
    _initialize(_repo(args), workspace=not args.no_hooks, claude=args.claude, user_hooks=args.user_hooks)
    print(
        tr(
            '\n'
            '次の手順:\n'
            '  1. このリポジトリで Copilot（VS Code・Copilot CLI）や Claude Code を普段どおり使う（hooksが記録します）\n'
            '  2. `tsumugi status` で記録されているか確認\n'
            '  3. `tsumugi run` で提案を作る（下書きは .tsumugi/out/ に出ます）\n'
            'ローカルLLMを使う: .tsumugi/config.toml の [engine] model を設定（Ollamaなら `ollama list` の名前）\n'
            'VS Codeのチャットで仕上げる: `tsumugi distill --engine vscode` → チャットで /tsumugi-distill → `tsumugi apply`',
            '\nNext steps\n  1. Use Copilot in this repository.\n  2. Run tsumugi doctor and tsumugi run.',
        )
    )
    return 0


def cmd_hooks(args: argparse.Namespace) -> int:
    repo = paths.find_repo_root() if not args.repo else Path(args.repo).resolve()
    if args.action == "install":
        if args.scope in ("workspace", "all"):
            if repo is None:
                raise SystemExit(tr('workspace スコープは git リポジトリの中で実行してください。', 'Run workspace scope inside a Git repository.'))
            for rel in hooks.install_workspace(repo):
                print(tr('作成: {0}', 'Created: {0}').format(rel))
            paths.register_repo(repo)
        if args.scope in ("user", "all"):
            print(tr('作成: {0}', 'Created: {0}').format(hooks.install_user()))
        if args.scope == "claude":
            if repo is None:
                raise SystemExit(tr('claude スコープは git リポジトリの中で実行してください。', 'Run Claude scope inside a Git repository.'))
            hooks.install_claude(repo)
            paths.register_repo(repo)
            print(tr('更新: {0}（tsumugi の記録用 hooks だけを足し、他の設定は残します）', 'Updated {0}. Added only the tsumugi collection hooks.').format(hooks.CLAUDE_SETTINGS))
    elif args.action == "uninstall":
        removed = hooks.uninstall(repo, args.scope)
        for item in removed:
            print(tr('削除: {0}', 'Removed: {0}').format(item))
        if not removed:
            print(tr('この範囲（{0}）に、削除する hooks はありませんでした。', 'No hooks to remove in this scope ({0}).').format(args.scope))
        left = [location for location, installed, _ in hooks.status(repo) if installed]
        for location in left:
            print(tr('⚠ まだ記録しています: {0}', '⚠ Still collecting: {0}').format(location))
        if left:
            print(tr('→ まとめて外すには tsumugi uninstall', '→ To remove all of them: tsumugi uninstall'))
    else:
        for location, installed, note in hooks.status(repo):
            print(f"{'✔' if installed else '·'} {location}: {label(note)}")
    return 0


def cmd_uninstall(args: argparse.Namespace) -> int:
    from .home import ask
    from .uninstall import run
    repo = _repo(args) if args.repo else None
    plan = run(repo, dry_run=True)
    if not plan["removed"] and not plan["failed"] and not plan["projects"]:
        print(tr('外すものはありません。', 'Nothing to remove.'))
        return 0
    print(tr('収集をやめて、次を外します。', 'Stop collecting and remove:'))
    for item in plan["removed"] or [tr('（hooks と常駐はありません。登録だけを外します）', '(no hooks or service; only the registration)')]:
        print(f"  {item}")
    for item in plan["failed"]:
        print(f"  ⚠ {item}")
    if args.dry_run:
        print(tr('プレビューのみ。変更していません。', 'Preview only. No changes made.'))
        return 0
    if not args.yes and ask("[y/N] > ") not in ("y", "yes"):
        print(tr('何も変更していません。', 'Nothing was changed.'))
        return 0
    done = run(repo)
    print(tr('✓ {0} 個を外しました。', '✓ Removed {0}.').format(len(done["removed"])))
    for item in done["failed"]:
        print(tr('⚠ 外せませんでした: {0}', '⚠ Not removed: {0}').format(item), file=sys.stderr)
    print(tr('残っているもの（不要なら自分で削除できます）:', 'Still on disk (delete them yourself if unwanted):'))
    print(tr('  保存した会話の記録: {0}', '  Saved conversation records: {0}').format(done["data"]))
    for item in done["kept"]:
        print(tr('  設定と下書き: {0}', '  Settings and drafts: {0}').format(item))
    print(tr('  適用した指示とスキル: tsumugi undo で取り消せます。MCP に登録した場合は、登録したツールで外してください。',
             '  Applied instructions and skills: use tsumugi undo. If you added the MCP server, remove it in that tool.'))
    return 1 if done["failed"] else 0


def cmd_capture(args: argparse.Namespace) -> int:
    from .capture import capture_main

    return capture_main(args.event)


def cmd_ingest(args: argparse.Namespace) -> int:
    store = Store()
    print(json.dumps(ingest_all(store), ensure_ascii=False))
    return 0


def cmd_import(args: argparse.Namespace) -> int:
    sources = [s for s, on in (("claude-code", args.claude_code), ("codex", args.codex)) if on]
    if args.all_projects and (not sources or args.files or args.copilot_sessions):
        raise SystemExit(tr('--all-projects は --claude-code / --codex だけと組み合わせて使います。', '--all-projects requires --claude-code or --codex.'))
    repo = None
    if not args.all_projects:  # the folder it runs in is not registered as a side effect
        repo = _repo(args)
        paths.register_repo(repo)
    store = Store()
    if sources:
        from .agentlogs import LABEL, import_agent_logs

        repos = paths.load_registry() if args.all_projects else [str(repo)]
        stats = import_agent_logs(store, {r: set(sources) for r in repos}, args.since_days, force=args.force)
        for source in sources:
            st = stats.get(source, {})
            print(tr(
                '{0}: 読んだ記録 {1} 件（変更のないものは除く）、対象のセッション {2} 件・ターン {3} 件から {4} 件を取り込み（hook で記録済みのため除外 {5} 件）',
                '{0}: {1} changed logs, {2} sessions, {3} turns, {4} imported, {5} already captured by hooks',
            ).format(LABEL[source], st.get('files', 0), st.get('sessions', 0), st.get('turns', 0), st.get('imported', 0), st.get('skipped_hooked', 0)))
            for r, n in sorted(st.get("by_repo", {}).items()):
                print(tr('  {0}: 保存済み {1} 件', '  {0}: {1} saved').format(r, n))
    if args.copilot_sessions:
        stats = import_copilot_sessions(store, repo, args.since_days, args.include_unknown)
        print(tr(
            'Copilotセッション: {0} 件から {1} 件を取り込み（対象外 {2}）',
            'Copilot sessions {0}, imported {1}, skipped {2}',
        ).format(stats['sessions'], stats['imported'], stats['skipped']))
    if args.files:
        n = import_files(store, repo, [Path(f) for f in args.files])
        print(tr('ファイルから {0} 件を取り込み', 'Imported {0} records from files').format(n))
    return 0


def cmd_review_mine(args: argparse.Namespace) -> int:
    from .github_reviews import mine_reviews

    repo = _repo(args)
    paths.register_repo(repo)
    stats = mine_reviews(repo, Store(), args.since_days, args.max_prs)
    print(tr('マージ済みPR {0} 件 / コメント {1} 件（新規 {2}）', 'Merged PRs {0} / Comments {1} (new {2})').format(stats['prs'], stats['comments'], stats['inserted']))
    return 0


def cmd_analyze(args: argparse.Namespace) -> int:
    repo = _repo(args)
    store = Store()
    ingest_all(store)
    analysis = analyze(repo, store)
    st = analysis.stats
    print(tr(
        '期間 {0} 〜 {1} / セッション {2} / プロンプト {3} / 失敗 {4}',
        'Period {0} to {1} / Sessions {2} / Prompts {3} / Failures {4}',
    ).format(st['since'] or '-', st['until'] or '-', st['sessions'], st['prompts'], st['failures']))
    for i, sig in enumerate(analysis.signals, 1):
        print(tr(
            '  S{0} [{1}] {2}（{3}回, 強さ {4:.1f}）',
            '  S{0} [{1}] {2} ({3} occurrences, strength {4:.1f})',
        ).format(i, sig.kind, sig.title, sig.count, sig.strength))
        if sig.id in analysis.hints:
            print(f"    {analysis.hints[sig.id]}")
    print(f"digest: {paths.repo_work_dir(repo) / 'digest.md'}")
    return 0


def cmd_distill(args: argparse.Namespace) -> int:
    repo = _repo(args)
    store = Store()
    ingest_all(store)
    analysis = analyze(repo, store)
    proposals, log, label = propose(analysis, store, args.engine, _print_progress, args.force)
    if usage := cache_summary(log):
        print(usage)
    if warning := quota_warning(log):
        print(warning, file=sys.stderr)
    if label == "vscode":
        _print_result({"handoff": True, "digest": str(paths.repo_work_dir(repo) / "digest.md")})
        return 0
    if not analysis.signals:
        print(tr('シグナルが0件のため、proposals.json は変更していません。', 'No signals. proposals.json is unchanged.'))
        return 0
    print(tr(
        '提案 {0} 件を {1} に保存（エンジン: {2}）',
        'Saved {0} proposals to {1} (engine: {2})',
    ).format(len(proposals), paths.repo_work_dir(repo) / 'proposals.json', label))
    print(tr('確認したら `tsumugi apply` で下書きを生成します。', 'Review the proposals, then run tsumugi apply to create drafts.'))
    return 0


def cmd_apply(args: argparse.Namespace) -> int:
    repo = _repo(args)
    store = Store()
    cfg = load_config(repo)
    proposals, errors, label = load_proposals(repo, cfg, Path(args.proposals) if args.proposals else None)
    for err in errors:
        print(tr('読み飛ばし: {0}', 'Skipped: {0}').format(err), file=sys.stderr)
    analysis = analyze(repo, store, cfg)
    mode = args.mode or "stage"
    if errors:
        return 1
    if mode != "stage" and not (args.id or args.all):
        raise ValueError("write/pr requires --id or --all")
    result = apply(analysis, store, proposals, label, mode, ids=args.id, publish=args.publish, require_approval=True)
    result.update(signals=len(analysis.signals), engine=label)
    _print_result(result)
    return 1 if result.get("blocked") or result.get("skipped") else 0


def cmd_run(args: argparse.Namespace) -> int:
    repo = _repo(args)
    store = Store()
    stats = ingest_all(store)
    if stats.get("inserted"):
        print(tr('取り込み: {0} 件', 'Imported: {0}').format(stats['inserted']))
    result = run_cycle(repo, store, args.engine, "stage", _print_progress, args.force)
    _print_result(result)
    if not result.get("signals"):
        print("\n".join(state.lines(state.with_logs(state.of(store, repo), repo))))
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    repo = _repo(args)
    store = Store()
    cfg = load_config(repo)
    ingest_all(store)
    analysis = analyze(repo, store, cfg)
    print(tr('レポート: {0}', 'Report: {0}').format(report_saved(analysis, store)))
    return 0


def _mark(args: argparse.Namespace, status: str) -> int:
    repo = _repo(args)
    store = Store()
    cfg = load_config(repo)
    proposals, errors, _ = load_proposals(repo, cfg)
    if errors:
        raise ValueError("; ".join(errors))
    matches = [p for p in proposals if args.id in (p.id, p.fingerprint())]
    if len(matches) != 1:
        raise ValueError("proposal must exist uniquely in the current proposals.json")
    if getattr(args, 'revision', None) and state_for(store, repo, matches[0], cfg)['revision'] != args.revision:
        raise ValueError('proposal revision changed; review again')
    if status == "pending" and state_for(store, repo, matches[0], cfg).get("review_status") != "accepted":
        raise ValueError("only a currently accepted proposal can be revoked; rejection is a separate veto")
    sync(store, repo, matches[0], cfg)
    n = store.set_status_by_id(args.id, status, str(repo))
    print(f"{args.id}: {status}" if n else tr('{0} が見つかりません', 'Could not find {0}').format(args.id))
    if n and status == "accepted":
        _warn_low_effect(repo, store, cfg, matches[0].id)
    return 0 if n else 1


def _warn_low_effect(repo: Path, store: Store, cfg: dict[str, Any], pid: str) -> None:
    """Approval stays the user's call; only repeat what the pre-evaluation found. main() already holds the lock."""
    from .evaluate import lines
    from .service import ReadService
    try:
        row = next((r for r in ReadService(repo)._rows(store, cfg) if r['id'] == pid), None)
    except (ValueError, OSError):
        return
    evaluation = row and row.get('evaluation')
    if evaluation and evaluation['verdict'] == 'low':
        for line in lines(dict(evaluation, checks=[c for c in evaluation['checks'] if c['level'] == 'low'])):
            print(line)
        print(tr('  詳しくは tsumugi show {0}。承認を取り消すには tsumugi revoke {0}',
                 '  Details: tsumugi show {0}. To withdraw the approval, run tsumugi revoke {0}').format(pid))


def _current(args: argparse.Namespace):
    repo = _repo(args)
    cfg = load_config(repo)
    proposals, errors, _ = load_proposals(repo, cfg)
    if errors:
        raise ValueError("; ".join(errors))
    matches = [p for p in proposals if args.id in (p.id, p.fingerprint())]
    if len(matches) != 1:
        raise ValueError("proposal must exist uniquely in the current proposals.json")
    return repo, cfg, matches[0], proposals


def cmd_reject(args: argparse.Namespace) -> int:
    from .decisions import reason_label, reject
    repo, cfg, p, _ = _current(args)
    reject(Store(), repo, p, cfg, args.reason or "")
    print(f"{p.id}: rejected" + (f" · {reason_label(args.reason)}" if args.reason else ""))
    if args.reason == "poor":
        print(tr('次回の distill・run で同じシグナルから作り直します（規則ベースでは同じ下書きになるため、別の提案には LLM が必要です）。',
                 'The next distill or run regenerates it from the same signal. Rules produce the same draft, so a different one needs an LLM.'))
    else:
        print(tr('同じシグナルは次回から提案しません。取り消すには tsumugi restore {0}',
                 'Its signal will not be proposed again. To undo, run tsumugi restore {0}').format(p.id))
    return 0


def cmd_snooze(args: argparse.Namespace) -> int:
    from .decisions import snooze
    repo, cfg, p, _ = _current(args)
    record = snooze(Store(), repo, p, cfg, args.days)
    print(tr('{0}: {1} まで保留（取り消すには tsumugi restore {0}）', '{0}: snoozed until {1} (to undo, run tsumugi restore {0})').format(
        p.id, _fmt_time(record['until'])))
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    from .decisions import restore
    repo = _repo(args)
    cfg = load_config(repo)
    proposals, _, _ = load_proposals(repo, cfg)
    record = restore(Store(), repo, args.id, proposals)
    listed = any(args.id in (p.id, p.fingerprint()) for p in proposals)
    print(tr('{0}: 未承認に戻しました', '{0}: back to pending').format(record['id']) if record['action'] == 'rejected'
          else tr('{0}: 保留を解除しました', '{0}: no longer snoozed').format(record['id']))
    if record['action'] == 'rejected' and not listed:
        print(tr('一覧にはないため、次回の distill・run で再び提案されます。', 'It is no longer listed; the next distill or run proposes it again.'))
    return 0


def cmd_examples(args: argparse.Namespace) -> int:
    from .service import ProjectIndex
    from .examples import transfer
    from .handoff import refresh_live

    index = ProjectIndex()
    if args.source is None and args.id is None and args.add is None and not args.repo:
        overview = index.overview()
        rows = overview['examples']
        for project in overview['projects']:
            if not project['available']:
                print(tr('読み込み不可: {0}', 'Cannot read {0}').format(project['name']), file=sys.stderr)
        if args.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
        elif not rows:
            print(tr('共有できる適用例はありません。', 'No reusable examples available.'))
        else:
            print(tr('取り込み先のリポジトリで次のコマンドを実行すると内容を確認できます。', 'Run the following command in the destination repository to preview each example.'))
            for row in rows:
                print(f"{row['name']} · {row['title']} · {row['trend']}\n  {row['preview']}")
        return 0
    if not args.source or not args.id:
        raise ValueError(tr('--from と --id を指定してください。', 'Specify both --from and --id.'))
    repo = _repo(args)
    result = transfer(index, args.source, args.id, repo, args.add)
    if result['added']:
        warning = refresh_live(repo)
        if warning:
            print(warning, file=sys.stderr)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif result['added']:
        print(tr('未承認の提案 {0} を {1} に追加しました。', 'Added pending proposal {0} to {1}.').format(result['proposal']['id'], repo))
    else:
        p = result['proposal']
        print(f"{repo} · {p['title']} ({p['kind']}, {p['risk']})")
        print(tr('適用時の出力先:', 'Output files:'), *result['targets'])
        if p['apply_to']:
            print(tr('対象:', 'Scope:'), p['apply_to'])
        print(p['content'])
        if result['matches']:
            print(tr('既存ルールとの関係:', 'Existing rule matches:'), json.dumps(result['matches'], ensure_ascii=False))
        print(tr('固有情報や手順を確認し、未承認の提案として追加する場合のみ実行してください。', 'Check for project-specific information and procedures. Run only to add a pending proposal.'))
        print(shlex.join(['tsumugi', 'examples', *(['--lang', args.lang] if args.lang else []), '--from', args.source, '--id', args.id,
                          '--repo', str(repo), '--add', result['token']]))
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    if args.all_projects:
        if args.repo:
            raise ValueError(tr('--repo と --all-projects は同時に指定できません。', 'Choose either --repo or --all-projects.'))
        from .service import ProjectIndex
        data = ProjectIndex().overview()
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return 0
        print(tr('登録プロジェクト {0} 件（保存済みデータ）', 'Registered projects: {0} (saved data)').format(len(data['projects'])))
        for project in data["projects"]:
            print(tr(
                '[{0}] {1}  未承認 {2}  最終記録 {3}',
                '[{0}] {1}  Pending {2}  Last event {3}',
            ).format(label(project['health']), project['repo'], project.get('pending', '—'), _fmt_time(project.get('last_event'))))
            if project['health'] != '受信済み':
                print("  " + label(project["advice"]))
            if project.get("last_generation"):
                print("  " + generation_summary(project["last_generation"]))
        for row in data["recommended"] + data["review"]:
            print(f"{label(row['priority'])}  {row['name']}  {row['id']}  {row['title']}")
        return 0
    if args.json:
        raise ValueError(tr('status --json には --all-projects が必要です。', 'status --json requires --all-projects.'))
    store = Store()
    ingest_all(store)
    repo = paths.find_repo_root() if not args.repo else Path(args.repo).resolve()
    print(f"tsumugi {__version__}")
    print(tr(
        'データ: {0}（全イベント {1} 件 / 最終 {2}）',
        'Data: {0} (events {1}, latest {2})',
    ).format(paths.data_dir(), store.count_events(), _fmt_time(store.last_event_ts())))
    registry = paths.load_registry()
    print(tr('登録リポジトリ: ', 'Registered repositories: ') + (", ".join(registry) or tr('なし（tsumugi init を実行）', 'none (run tsumugi init)')))
    if repo is not None:
        r = str(repo)
        registered = r in registry
        print(tr('このリポジトリ: {0}{1}', 'Current repository: {0}{1}').format(r, '' if registered else tr('（未登録: tsumugi init）', ' (unregistered, run tsumugi init)')))
        print(tr(
            '  プロンプト {0} / ツール {1} / 承認要求 {2} / 最終記録 {3}',
            '  Prompts {0} / Tools {1} / Permission requests {2} / Last event {3}',
        ).format(store.count_events(r, 'prompt'), store.count_events(r, 'tool_post') + store.count_events(r, 'tool_fail'), store.count_events(r, 'permission'), _fmt_time(store.last_event_ts(r))))
        last = store.last_run(r)
        print(tr('  前回の提案サイクル: {0}', '  Last proposal cycle: {0}').format(_fmt_time(last['ts']) if last else tr('未実行', 'Never')))
        if generation := store.last_generation(r):
            print("  " + generation_summary(generation))
        print("\n".join("  " + line for line in state.lines(state.with_logs(state.of(store, repo), repo))))
    print("hooks:")
    for location, installed, note in hooks.status(repo):
        print(f"  {'✔' if installed else '·'} {location}: {label(note)}")
    cfg = load_config(repo)
    ecfg = cfg["engine"]
    engine, kind = make_engine(ecfg)
    detail = ""
    if kind == "openai" and engine is not None and ecfg.get("model"):
        from .engines import OpenAICompatEngine

        ok, info = OpenAICompatEngine(ecfg).ping()
        detail = f"{ecfg['base_url']} model={ecfg['model']} → {tr('接続OK','Connected') if ok else tr('接続できません: ','Connection failed: ') + info}"
    elif ecfg.get("kind") == "copilot-cli" and engine is not None:
        ok, info = engine.ping()
        detail = info
    print(tr('エンジン: 設定={0} / 実際={1} {2}', 'Engine: configured={0} / active={1} {2}').format(ecfg.get('kind'), kind, detail))
    if paths.status_path().exists():
        st = json.loads(paths.status_path().read_text(encoding="utf-8"))
        print(tr('daemon: 最終ループ {0}', 'Daemon: last cycle {0}').format(_fmt_time(st.get('ts', 0))))
    if paths.error_log_path().exists():
        tail = paths.error_log_path().read_text(encoding="utf-8").strip().splitlines()[-2:]
        if tail:
            print(tr('最近のエラー（errors.log）:\n  ', 'Recent errors (errors.log):\n  ') + "\n  ".join(t[:160] for t in tail))
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    from .service import ReadService
    if args.rejected:
        return _list_decisions(args, ReadService(_repo(args)))
    rows = ReadService(_repo(args)).list()
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        for r in rows:
            print(f"{r['id']} [{label(r['priority'])}] [{r['kind']}/{r['risk']}] {r['review_status']}/{r['deploy_status']} {r['title']}")
        if not rows:
            print(tr('提案はありません。tsumugi run を実行してください。', 'No proposals. Run tsumugi run.'))
    return 0


def _list_decisions(args: argparse.Namespace, service) -> int:
    from collections import Counter
    from .decisions import reason_label
    rows = service.decisions()
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    if not rows:
        print(tr('却下・保留中の提案はありません。', 'No rejected or snoozed proposals.'))
        return 0
    for r in rows:
        state = (tr('却下', 'Rejected') + ' · ' + reason_label(r['reason']) if r['action'] == 'rejected'
                 else tr('保留（{0} まで）', 'Snoozed until {0}').format(_fmt_time(r['until'])))
        print(f"{r['id']} [{state}] [{r['kind']}] {r['title']}")
    reasons = Counter(r['reason'] for r in rows if r['action'] == 'rejected')
    if reasons:
        print(tr('却下の理由: ', 'Rejection reasons: ') + ' · '.join(f"{reason_label(k)} {v}" for k, v in reasons.most_common()))
    print(tr('取り消すには tsumugi restore <ID>', 'To undo, run tsumugi restore <ID>'))
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    from .service import ReadService
    data = ReadService(_repo(args)).show(args.id)
    issue, diffs = data['policy_issue'], data['diffs']
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print(tr(
            '{0} — {1}（最大 {2} 件、{3} セッション）',
            '{0} — {1} (up to {2} records, {3} sessions)',
        ).format(label(data['priority']), label(data['reason']), data['occurrences'], data['session_count']))
        from .evaluate import lines
        for line in lines(data['evaluation']):
            print(line)
        print(tr(
            '{0} [{1}/{2}] {3}\n根拠: {4}\nシグナル: {5}\n状態: {6}/{7}\nリビジョン: {8}\n{9}',
            '{0} [{1}/{2}] {3}\nRationale: {4}\nSignals: {5}\nStatus: {6}/{7}\nRevision: {8}\n{9}',
        ).format(data['id'], data['kind'], data['risk'], data['title'], data['rationale'], ', '.join(data['evidence']), data['review_status'], data['deploy_status'], data['revision'], data['content']))
        for hit in data['matches']:
            print(f"{label(hit['kind'])} · {hit['path']}")
        if data['conflicts']:
            print(tr('既存ファイルとの競合: ', 'Existing file conflicts: ') + ", ".join(data['conflicts']))
        if issue:
            print(tr('実行ファイル生成保留: {0}', 'Executable generation blocked: {0}').format(issue))
        for diff in diffs.values():
            print(diff)
    return 0


def cmd_history(args: argparse.Namespace) -> int:
    repo = _repo(args)
    from .service import ReadService
    print(json.dumps(ReadService(repo).history(), ensure_ascii=False, indent=2))
    return 0


def cmd_undo(args: argparse.Namespace) -> int:
    repo = _repo(args)
    print(tr('取消: ', 'Undone: ') + ", ".join(undo(Store(), repo, args.id)))
    return 0


def cmd_clean(args: argparse.Namespace) -> int:
    repo = _repo(args)
    days = args.days if args.days is not None else load_config(repo)["retention"]["event_days"]
    if type(days) is not int or not 1 <= days <= 3650:
        raise ValueError("retention days must be between 1 and 3650")
    count = Store().prune_events(str(repo), time.time() - days * 86400, execute=args.execute)
    print(tr(
        '{0}: {1} 件 / {2} 日以前のDBイベント',
        '{0}: {1} database events older than {2} days',
    ).format(tr('削除','Deleted') if args.execute else tr('削除対象（プレビュー）','Preview'), count, days))
    print(tr('対象外: inbox、元のCopilotログ、生成済みレポート、下書き、バックアップ。物理的な完全消去ではありません。', 'Excluded: inbox, original Copilot logs, generated reports and drafts.'))
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    repo = _repo(args)
    cfg = load_config(repo)
    print(tr('[PASS] 設定ファイルの検証', '[PASS] Configuration validated'))
    git_top = paths.git_root(repo)
    prefix = paths.project_prefix(repo)
    where = tr('{0}（git リポジトリ {1} の {2}/）', '{0} ({2}/ in Git repository {1})').format(repo, git_top, prefix) if prefix else str(repo)
    print(f"[{'PASS' if git_top else 'WARN'}] Git: {where}")
    rows = hooks.status(repo)
    for location, installed, note in rows:
        level = "INFO" if not installed else ("PASS" if note == "OK" else "WARN")
        print(f"[{level}] {location}: {label(note)}")
    if not any(installed and note == "OK" for _, installed, note in rows):
        print(tr('[WARN] 有効な収集hook設定を確認できません。tsumugi hooks status で確認してください。', '[WARN] No active collection hooks found. Run tsumugi setup.'))
    if args.self_test:
        from .diagnostics import check_capture
        check_capture(repo)
        print(tr('[PASS] 一時環境で模擬イベントの収集・マスク・SQLite への取り込みを確認しました。', '[PASS] Verified collection, masking and SQLite ingestion with synthetic events.'))
        print(tr('[INFO] Claude Code / Copilot からの実際の受信は通常の tsumugi doctor で確認してください。', '[INFO] This does not verify live events from Claude Code or Copilot.'))
        return 0
    store = Store()
    ingest_all(store)
    print(f"[PASS] SQLite: {store.path}")
    count = store.count_events(str(repo))
    print(tr(
        '[{0}] 収集済みイベント: {1} / 最終 {2}',
        '[{0}] Saved events: {1} / Last event {2}',
    ).format('PASS' if count else 'WARN', count, _fmt_time(store.last_event_ts(str(repo)))))
    received = store.count_events(str(repo), source="hook")
    prompts = store.count_events(str(repo), "prompt", source="hook")
    from .agentlogs import EVENT_SOURCE

    from_logs = sum(store.count_events(str(repo), source=s) for s in EVENT_SOURCE.values())
    level = "PASS" if received else ("INFO" if from_logs else "WARN")
    print(tr('[{0}] hook経由の受信: {1} 件（うちプロンプト {2} 件）', '[{0}] Hook events: {1} (prompts {2})').format(level, received, prompts))
    if not received and from_logs:
        print(tr('  会話記録からの取り込みで収集しています（下を参照）。', '  Collecting from conversation logs (see below).'))
    elif not received:
        print(tr('  → tsumugi doctor --self-test で収集経路を確認し、Claude Code または Copilot で作業後に再確認してください。', '  → Run tsumugi doctor --self-test to verify collection.'))
    elif not prompts:
        print(tr('[INFO] hook経由のプロンプトは未確認です。入力後に受信件数を確認してください。', '[INFO] No prompt received through hooks. Check again after sending a prompt.'))
    _doctor_agent_logs(store, repo, cfg)
    for deployment in history(store, repo)['deployments']:
        if deployment['status'] in ('writing','undoing','failed'):
            print(tr(
                '[WARN] 未完了の適用台帳: {0} ({1})。history と実ファイルを確認してください。',
                '[WARN] Incomplete deployment {0} ({1}). Check history and files.',
            ).format(deployment['id'], deployment['status']))
    from .engines import external_allowed, local_endpoint
    e = cfg['engine']
    print(tr('[INFO] 外部LLM送信: {0}', '[INFO] External LLM access: {0}').format(tr('許可', 'Allowed') if external_allowed(e) else tr('禁止（既定）', 'Disabled by default')))
    if e['kind'] == 'copilot-cli' or not local_endpoint(str(e['base_url'])):
        print(tr('[INFO] 外部エンジンの接続確認は行いません。', '[INFO] Skipping external engine connection check.'))
    elif e.get('model'):
        from .engines import OpenAICompatEngine
        ok, detail = OpenAICompatEngine(e).ping()
        print(tr('[{0}] ローカルLLM: {1}', '[{0}] Local LLM: {1}').format('PASS' if ok else 'WARN', detail))
    return 0


def _doctor_agent_logs(store: Store, repo: Path, cfg: dict) -> None:
    """Imported agent logs, and turns in them that hooks could not deliver (parent-folder sessions)."""
    from .agentlogs import EVENT_SOURCE, LABEL, SOURCES, pending_turns

    enabled = set(cfg["collect"]["agent_logs"])
    for source in SOURCES:
        if source in enabled:
            n = store.count_events(str(repo), source=EVENT_SOURCE[source])
            print(tr('[{0}] {1} の記録からの取り込み: {2} 件', '[{0}] Imported from {1} logs: {2}').format('PASS' if n else 'INFO', LABEL[source], n))
    missing = [s for s in SOURCES if s not in enabled]
    if not missing:
        return
    found = pending_turns(str(repo), missing, cfg["analysis"]["lookback_days"], store=store)
    for source, info in found.items():
        if not info["turns"]:
            continue
        where = "、".join(sorted(info["cwds"])[:3]) or "-"
        print(tr(
            '[WARN] {0} の記録に、このプロジェクトで作業したターンが {1} 件（{2} セッション）ありますが、取り込んでいません。作業フォルダ: {3}',
            '[WARN] {0} has {1} unimported turns across {2} sessions for this project. Working directory: {3}',
        ).format(LABEL[source], info['turns'], info['sessions'], where))
        if source == "codex":
            print(tr('  tsumugi は Codex の hooks に対応していないため、Codex の作業は記録からだけ取り込めます。', '  Use log import for Codex. Codex hooks are not supported.'))
        else:
            print(tr(
                '  hooks はセッションを起動したフォルダの設定から読み込まれるため、親フォルダで起動したセッションからは届きません。',
                '  Hooks load from the session launch directory. Check the parent project as well.',
            ))
        print(tr(
            '  → tsumugi import --{0}。常に取り込むなら .tsumugi/config.toml の [collect] に agent_logs = ["{1}"] を書きます。',
            '  → tsumugi import --{0}. To enable automatic imports, set agent_logs = ["{1}"] under [collect] in .tsumugi/config.toml.',
        ).format(source, source))


def cmd_config_check(args: argparse.Namespace) -> int:
    load_config(_repo(args))
    print(tr('[PASS] グローバル・リポジトリ設定の検証', '[PASS] Global and repository configuration validated.'))
    return 0


def cmd_effects(args):
    from .recurrence import describe
    from .service import ReadService
    service = ReadService(_repo(args))
    data, items = service.effects(), service.recurrence()
    if args.json:
        print(json.dumps(dict(data or {}, proposals=items), ensure_ascii=False))
        return 0
    if not data and not items:
        print(tr('比較できる直近のローカル適用はありません。', 'No recent local deployment to compare.'))
        return 0
    if data:
        print(tr('適用 {0} 前後各 {1} 秒（参考値）', 'Deployment {0} · {1} seconds on each side (descriptive only)').format(data['deployment'], data['seconds']))

        def rate(count, total):
            return f"{count / total:.0%}（{count}/{total}）" if total else tr('記録なし', 'No records')

        for key, title in [('before', tr('適用前', 'Before')), ('after', tr('適用後', 'After'))]:
            item = data[key]
            print(tr(
                '{0} 編集後の検証率 {1}、ツール失敗率 {2}',
                '{0} verification after edits {1}, tool failure rate {2}',
            ).format(title, rate(item['verified'], item['edited']), rate(item['failures'], item['calls'])))
    if items:
        print(tr('提案ごとの再発（直近90日の適用。参考値で、因果関係は判定しません）',
                 'Recurrence per proposal (deployments in the last 90 days; descriptive, causation not determined)'))
        for item in items:
            lines = describe(item)
            print("  " + lines[0])
            for line in lines[1:]:
                print("    " + line)
    return 0


def cmd_preflight(args: argparse.Namespace) -> int:
    from .preflight import check, MAX_TASK, REASONS
    task = args.task if args.task is not None else sys.stdin.read(MAX_TASK + 1)
    result = check(_repo(args), task, explain=args.explain)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif result["conflicts"]:
        print(result["advice"])
        for hit in result["conflicts"]:
            reason = (tr("削除・置換", "Removal or replacement") if hit['change'] == 'retire'
                      else tr("必須から任意への変更", "Requirement made optional"))
            if args.explain:
                reason += " · " + tr(*REASONS[hit['reason']])
            print(f"  {hit['path']}:{hit['line']} · {reason}")
    else:
        print(tr("明示的な削除・置換・任意化に対する矛盾候補はありません。",
                 "No potential conflicts found for explicit removals, replacements or optional requirements."))
    return 0


def cmd_audit_review(args: argparse.Namespace) -> int:
    from .audit_reviews import review
    print(review(_repo(args), args.id, args.action))
    return 0


def cmd_audit(args: argparse.Namespace) -> int:
    from .audit import describe
    from .service import ReadService
    result = ReadService(_repo(args)).audit()
    if args.reviewed:
        if args.json:
            print(json.dumps(result['reviewed'], ensure_ascii=False, indent=2))
        else:
            print(tr('判定済み・保留中の参照', 'Reviewed and deferred references'))
            for f in result['reviewed']:
                place, key = next(iter(f['review_ids'].items()))
                name = f.get('name') or f.get('ref') or f.get('command')
                print(f"{place} → {name} [{f['action']}]  tsumugi audit-review {key} restore")
        return 0
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("\n".join(describe(result)))
    return 0


def cmd_today(args: argparse.Namespace) -> int:
    from .service import ReadService
    from .today import describe
    result = ReadService(_repo(args)).today()
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        if "state" in result:
            result["state"] = state.with_logs(result["state"], _repo(args))
        print("\n".join(describe(result)))
    return 0


def cmd_agents(args: argparse.Namespace) -> int:
    from .agentstats import describe
    from .service import ProjectIndex, ReadService
    if args.days is not None and not 1 <= args.days <= 3650:
        raise ValueError(tr('--days は 1〜3650 で指定してください。', '--days must be between 1 and 3650.'))
    if args.all_projects:
        if args.repo:
            raise ValueError(tr('--all-projects と --repo は同時に指定できません。', 'Use either --all-projects or --repo.'))
        result = ProjectIndex().agents(args.days)
    else:
        result = ReadService(_repo(args)).agents(args.days)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("\n".join(describe(result)))
    return 0


def cmd_mcp(args: argparse.Namespace) -> int:
    from .mcp import client_config, serve
    if not args.show_config:
        # stdout belongs to the protocol: nothing else may be printed from here on.
        return serve(Path(args.repo) if args.repo else Path.cwd())
    c = client_config()
    env_flags = "".join(f" --env {k}={shlex.quote(v)}" for k, v in c["env"].items())
    toml_env = ("env = { " + ", ".join(f'{k} = {json.dumps(v)}' for k, v in c["env"].items()) + " }\n") if c["env"] else ""
    copilot = {"type": "local", "command": c["command"], "args": c["args"], **({"env": c["env"]} if c["env"] else {}), "tools": ["*"]}
    print(tr('tsumugi の MCP サーバー（読み取り専用）を登録する設定です。どのプロジェクトか分からないときは、ツールに project（登録名）を渡します。',
             "Settings to register tsumugi's read-only MCP server. When it cannot tell the project, tools take project (a registered name)."))
    print("\n" + tr('Claude Code（全プロジェクト）:', 'Claude Code (all projects):'))
    # The name goes first: --env takes any number of values and would swallow a name placed after it.
    print(f"  claude mcp add tsumugi --scope user{env_flags} -- {shlex.quote(c['command'])} {' '.join(c['args'])}")
    print("\n" + tr('Codex（~/.codex/config.toml に追記）:', 'Codex (add to ~/.codex/config.toml):'))
    print(f"[mcp_servers.tsumugi]\ncommand = {json.dumps(c['command'])}\nargs = {json.dumps(c['args'])}\n{toml_env}", end="")
    print("\n" + tr('Copilot CLI（~/.copilot/mcp-config.json の mcpServers に追加）:', 'Copilot CLI (add under mcpServers in ~/.copilot/mcp-config.json):'))
    print(json.dumps({"tsumugi": copilot}, ensure_ascii=False, indent=2))
    print("\n" + tr('tsumugi はこれらのファイルを書き換えません。', 'tsumugi does not edit these files.'))
    return 0


def cmd_common(args: argparse.Namespace) -> int:
    from .common import describe
    from .service import ProjectIndex
    result = ProjectIndex().common()
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("\n".join(describe(result)))
    return 0


def cmd_dashboard(args: argparse.Namespace) -> int:
    from .dashboard import serve
    if args.all_projects:
        if args.repo:
            raise ValueError(tr('--repo と --all-projects は同時に指定できません。', 'Choose either --repo or --all-projects.'))
        return serve(None, args.port, not args.no_open, all_projects=True, allow_write=args.allow_write)
    return serve(_repo(args), args.port, not args.no_open, allow_write=args.allow_write)


def cmd_handoff(args: argparse.Namespace) -> int:
    from .handoff import handoff, live, stop_live
    repo = _repo(args)
    notes = dict(goal=args.goal, decisions=args.decision, results=args.result, steps=args.steps)
    if args.stop_auto:
        if any(notes.values()):
            raise ValueError(tr('停止とメモの指定は同時にできません。', 'Cannot stop automatic updates and add notes together.'))
        stop_live(repo)
        print(tr('引き継ぎの自動更新を停止しました。ファイルはそのまま残ります。', 'Automatic handoff updates stopped. Existing files were kept.'))
    elif args.auto:
        print(live(repo, enable=True, **notes))
    else:
        print(handoff(repo, preview=args.stdout, **notes))
    return 0


def cmd_daemon(args: argparse.Namespace) -> int:
    from .daemon import run_daemon

    return run_daemon(args.interval, args.once)




def launchd_plist() -> bytes:
    """A per-user LaunchAgent equivalent to the systemd unit (restart on failure after 30 s)."""
    env = {"PYTHONPATH": str(Path(__file__).resolve().parent.parent), "PYTHONUNBUFFERED": "1"}
    # launchd starts agents with a minimal PATH; keep the caller's so engines such as
    # ollama or the Copilot CLI and git resolve the same way as in the shell.
    if os.environ.get("PATH"):
        env["PATH"] = os.environ["PATH"]
    if os.environ.get("TSUMUGI_HOME"):
        env["TSUMUGI_HOME"] = os.environ["TSUMUGI_HOME"]
    log = str(paths.data_dir() / "daemon.log")
    return plistlib.dumps({
        "Label": LAUNCHD_LABEL,
        "ProgramArguments": [sys.executable, "-m", "tsumugi", "daemon"],
        "EnvironmentVariables": env,
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "ThrottleInterval": 30,
        "ProcessType": "Background",
        "StandardOutPath": log,
        "StandardErrorPath": log,
    })


def cmd_launchd(args: argparse.Namespace) -> int:
    plist = launchd_plist()
    if args.action == "print":
        sys.stdout.write(plist.decode("utf-8"))
        return 0
    if sys.platform != "darwin":
        print(tr('launchd は macOS 用です。Linux では tsumugi systemd install を使います。', 'launchd requires macOS. Use tsumugi systemd on Linux.'))
        return 1
    target = Path.home() / "Library" / "LaunchAgents" / f"{LAUNCHD_LABEL}.plist"
    if target.exists() and target.read_bytes() != plist and not args.force:
        print(tr('内容の違うファイルが既にあります: {0}（確認してから --force で上書き）', 'Different file already exists at {0}. Review before overwriting with --force.').format(target))
        return 1
    paths.data_dir().mkdir(parents=True, exist_ok=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(plist)
    domain = f"gui/{os.getuid()}"
    print(tr('作成: {0}', 'Created: {0}').format(target))
    print(tr('有効化: launchctl bootstrap {0} {1}', 'Enable: launchctl bootstrap {0} {1}').format(domain, shlex.quote(str(target))))
    print(tr('状態:   launchctl print {0}/{1}', 'Status: launchctl print {0}/{1}').format(domain, LAUNCHD_LABEL))
    print(tr('ログ:   tail -f {0}', 'Logs: tail -f {0}').format(shlex.quote(str(paths.data_dir() / 'daemon.log'))))
    print(tr('停止:   launchctl bootout {0}/{1}', 'Stop: launchctl bootout {0}/{1}').format(domain, LAUNCHD_LABEL))
    print(tr('作り直したときは、いったん停止してから有効化し直します。', 'After recreating the file, stop and enable the service again.'))
    return 0


def cmd_systemd(args: argparse.Namespace) -> int:
    if args.action == "install" and sys.platform == "darwin":
        print(tr('macOS には systemd がありません。tsumugi launchd install を使います。', 'Use tsumugi launchd on macOS.'))
        return 1
    package_parent = str(Path(__file__).resolve().parent.parent)
    unit = SYSTEMD_UNIT.format(
        exec_start=f"{shlex.quote(sys.executable)} -m tsumugi daemon",
        env_lines=f"Environment=PYTHONPATH={package_parent}\n" + (f"Environment=TSUMUGI_HOME={os.environ['TSUMUGI_HOME']}\n" if os.environ.get("TSUMUGI_HOME") else ""),
    )
    if args.action == "print":
        print(unit)
        return 0
    target = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user" / "tsumugi.service"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(unit, encoding="utf-8")
    print(tr('作成: {0}', 'Created: {0}').format(target))
    print(tr(
        '有効化: systemctl --user daemon-reload && systemctl --user enable --now tsumugi',
        'Enable: systemctl --user daemon-reload && systemctl --user enable --now tsumugi',
    ))
    print(tr('ログ:   journalctl --user -u tsumugi -f', 'Logs: journalctl --user -u tsumugi -f'))
    return 0


def cmd_ci(args: argparse.Namespace) -> int:
    repo = _repo(args)
    target = repo / ".github" / "workflows" / "tsumugi-review-miner.yml"
    if target.exists() and not args.force:
        print(tr('既にあります: {0}（上書きは --force）', 'Already exists: {0} (overwrite with --force)').format(target))
        return 1
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(CI_REVIEW_MINER, encoding="utf-8")
    print(tr('作成: {0}', 'Created: {0}').format(target))
    print(tr(
        'pip install の URL と secrets.COPILOT_GITHUB_TOKEN を設定してからコミットしてください。',
        'Configure the pip install URL and secrets.COPILOT_GITHUB_TOKEN before committing.',
    ))
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    from .demo import run_demo

    return run_demo(args)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tsumugi", description=tr(
        'AI への「進めて」を減らす。はじめは引数なしの tsumugi だけで足ります（現状の表示・設定・提案の確認・適用）。',
        'Say "go ahead" to your agent less. Start with plain "tsumugi": it shows, sets up, reviews and applies.',
    ))
    parser.add_argument("--lang", choices=["ja", "en"], help="日本語 / English")
    parser.add_argument("--version", action="version", version=f"tsumugi {__version__}")
    sub = parser.add_subparsers(dest="cmd", metavar="<command>")

    def add(name: str, func: Any, help_text: str, repo: bool = True) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=help_text, description=help_text)
        p.add_argument("--lang", choices=["ja", "en"], help="日本語 / English", default=argparse.SUPPRESS)
        if repo:
            p.add_argument("--repo", help=tr('対象リポジトリ（既定: カレントディレクトリのリポジトリ）', 'Target repository (default: current repository)'))
        p.set_defaults(func=func)
        return p

    p = add("setup", cmd_setup, tr('クライアントを選んで収集を設定し、模擬イベントで確認', 'Choose a client, configure collection and verify with synthetic events'))
    p.add_argument("--client", choices=["claude-code", "copilot", "both"], help=tr('追加する収集用 hooks', 'Client for collection hooks'))
    action = p.add_mutually_exclusive_group()
    action.add_argument("--dry-run", action="store_true", help=tr('変更予定だけを表示（--client が必要）', 'Preview changes (requires --client)'))
    action.add_argument("--yes", action="store_true", help=tr('確認を省略（--client が必要）', 'Skip confirmation (requires --client)'))

    p = add("init", cmd_init, tr('このリポジトリで有効にする（設定・収集hooks・VS Code用プロンプト）', 'Initialize settings, hooks and VS Code prompts'))
    p.add_argument("--no-hooks", action="store_true", help=tr('収集hooksを入れない（CIなど）', 'Skip collection hooks'))
    p.add_argument("--user-hooks", action="store_true", help=tr(
        '~/.copilot/hooks にも入れる（Copilot CLI 全体）',
        'Also install in ~/.copilot/hooks for all Copilot CLI projects',
    ))
    p.add_argument("--claude", action="store_true", help=tr(
        'Claude Code の記録用 hooks を .claude/settings.local.json に入れる',
        'Install Claude Code hooks in .claude/settings.local.json',
    ))

    p = add("hooks", cmd_hooks, tr('収集hooksの設定・削除・確認', 'Manage collection hooks'))
    p.add_argument("action", choices=["install", "uninstall", "status"])
    p.add_argument("--scope", choices=["workspace", "user", "all", "claude"], default="workspace",
                   help=tr(
                       'workspace / user / all は Copilot 用。claude は .claude/settings.local.json（all には含めない）',
                       'workspace, user and all apply to Copilot. Use claude for Claude Code.',
                   ))

    p = add("uninstall", cmd_uninstall, tr('収集をやめる（全プロジェクトの hooks と常駐を外す。保存した記録は残す）',
                                          'Stop collecting: remove hooks from every project and the service, keep saved data'))
    action = p.add_mutually_exclusive_group()
    action.add_argument("--dry-run", action="store_true", help=tr('外すものだけを表示', 'Preview what would be removed'))
    action.add_argument("--yes", action="store_true", help=tr('確認を省略', 'Skip confirmation'))

    p = add("capture", cmd_capture, tr('（hooksから呼ばれる）イベントを1件記録', 'Record one event from a hook'), repo=False)
    p.add_argument("--event", required=True)

    add("ingest", cmd_ingest, tr('記録済みイベントをストアに取り込む', 'Ingest saved events into the database'), repo=False)

    p = add("import", cmd_import, tr('過去の会話を取り込む（Claude Code・Codex・Copilot CLIの記録、エクスポートファイル）', 'Import conversation logs from Claude Code, Codex or Copilot'))
    p.add_argument("files", nargs="*", help=tr('VS Codeのチャットエクスポート(JSON)、--share のMarkdownなど', 'VS Code JSON export or Markdown from --share'))
    p.add_argument("--claude-code", action="store_true",
                   help=tr('~/.claude/projects から、このプロジェクトで作業したターンを取り込む（親フォルダで起動したセッションを含む）', 'Import project turns from ~/.claude/projects'))
    p.add_argument("--codex", action="store_true", help=tr('~/.codex/sessions から同様に取り込む', 'Import project turns from ~/.codex/sessions'))
    p.add_argument("--all-projects", action="store_true", help=tr(
        '--claude-code / --codex を登録済みの全プロジェクトに対して行う',
        'Import Claude Code or Codex logs for all registered projects',
    ))
    p.add_argument("--force", action="store_true", help=tr('前回から変わっていない記録も読み直す', 'Reread unchanged logs'))
    p.add_argument("--copilot-sessions", action="store_true", help=tr('~/.copilot/session-state から取り込む（実験的）', 'Import ~/.copilot/session-state (experimental)'))
    p.add_argument("--since-days", type=int, default=30)
    p.add_argument("--include-unknown", action="store_true", help=tr('作業ディレクトリが不明なセッションも含める', 'Include sessions with an unknown working directory'))

    p = add("review-mine", cmd_review_mine, tr('マージ済みPRのレビューコメントを取り込む（gh が必要）', 'Import review comments from merged PRs (requires gh)'))
    p.add_argument("--since-days", type=int, default=30)
    p.add_argument("--max-prs", type=int, default=40)

    add("analyze", cmd_analyze, tr('シグナルを抽出して digest を作る', 'Extract signals and create a digest'))

    p = add("distill", cmd_distill, tr('シグナルから提案を作る', 'Generate proposals from signals'))
    p.add_argument("--engine", choices=["auto", "openai", "copilot-cli", "heuristic", "vscode"])
    p.add_argument("--force", action="store_true", help=tr('前回の LLM 結果を再利用せず、Copilot の利用枠超過による停止中でも問い合わせる', 'Ask the LLM again instead of reusing earlier answers, even while Copilot is paused after a quota error'))

    p = add("apply", cmd_apply, tr('提案（.tsumugi/proposals.json）から下書き・PR・レポートを作る', 'Stage or deploy proposals from .tsumugi/proposals.json'))
    p.add_argument("--mode", choices=["stage", "write", "pr"])
    selection = p.add_mutually_exclusive_group()
    selection.add_argument("--id", action="append", help=tr('対象の提案ID（複数指定可）', 'Proposal ID (repeatable)'))
    selection.add_argument("--all", action="store_true", help=tr('すべての提案を対象にする', 'Include all proposals'))
    p.add_argument("--publish", action="store_true", help=tr('PRモードでリモートへのpushを明示的に許可', 'Explicitly allow pushing in PR mode'))
    p.add_argument("--proposals", help=tr('提案ファイル（既定: .tsumugi/proposals.json）', 'Proposal file (default: .tsumugi/proposals.json)'))

    p = add("run", cmd_run, tr('取り込み→分析→提案→下書き→レポートを1回実行', 'Run ingestion, analysis, proposal generation, staging and reporting once'))
    p.add_argument("--engine", choices=["auto", "openai", "copilot-cli", "heuristic", "vscode"])
    p.add_argument("--force", action="store_true", help=tr('前回の LLM 結果を再利用せず、Copilot の利用枠超過による停止中でも問い合わせる', 'Ask the LLM again instead of reusing earlier answers, even while Copilot is paused after a quota error'))
    p.add_argument("--mode", choices=["stage"])

    add("report", cmd_report, tr('ハーネス設計レポートだけを作り直す', 'Rebuild the harness report'))

    p = add("reject", cmd_reject, tr('提案を却下（理由が poor 以外なら同じシグナルを次回以降出さない）', 'Reject a proposal; unless the reason is poor, its signal is not proposed again'))
    p.add_argument("id")
    p.add_argument("--reason", choices=["covered", "unneeded", "false-signal", "poor"], help=tr(
        'covered=既存の指示で対応済み / unneeded=このプロジェクトでは不要 / false-signal=シグナルの検出が誤り / poor=内容が不十分で作り直す',
        'covered=already handled by existing rules / unneeded=not needed here / false-signal=the signal is wrong / poor=regenerate it'))
    p = add("snooze", cmd_snooze, tr('提案をあとで検討する（期間中は参考情報に回す）', 'Snooze a proposal; it stays For reference until then'))
    p.add_argument("id")
    p.add_argument("--days", type=int, default=14, help=tr('保留する日数（1〜365、既定 14）', 'Days to snooze (1-365, default 14)'))
    p = add("restore", cmd_restore, tr('却下または保留を取り消す（一覧から消えた提案も可）', 'Undo a rejection or snooze, even for proposals no longer listed'))
    p.add_argument("id")
    p = add("accept", lambda a: _mark(a, "accepted"), tr('提案を採用済みにする', 'Approve a proposal'))
    p.add_argument("id")

    p.add_argument("--revision", help=tr('showで確認したリビジョン（変更された場合は拒否）', 'Revision reviewed with show (reject if changed)'))

    p = add("revoke", lambda a: _mark(a, "pending"), tr('現リビジョンの承認を取り消す（適用済みファイルは変更しない）', 'Revoke approval without modifying deployed files'))
    p.add_argument("id")
    p.add_argument("--revision", help=tr('確認したリビジョン', 'Reviewed revision'))

    p = add("list", cmd_list, tr('提案と状態を一覧表示', 'List proposals and status'))
    p.add_argument("--json", action="store_true")
    p.add_argument("--rejected", action="store_true", help=tr('却下・保留中の提案と理由を表示', 'Show rejected and snoozed proposals with reasons'))
    p = add("show", cmd_show, tr('提案の根拠と差分を表示', 'Show proposal evidence and diffs'))
    p.add_argument("id")
    p.add_argument("--json", action="store_true")
    add("history", cmd_history, tr('レビューとローカル適用履歴を表示（JSON）', 'Show reviews and deployment history as JSON'))
    p = add("undo", cmd_undo, tr('ローカル適用を取り消す（未追跡・未編集の新規ファイルのみ）', 'Undo deployment of new, unchanged, untracked files'))
    p.add_argument("id")
    p = add("clean", cmd_clean, tr('古いDBイベントを整理（既定はプレビュー）', 'Prune old database events (preview by default)'))
    p.add_argument("--days", type=int)
    p.add_argument("--execute", action="store_true")
    add("config-check", cmd_config_check, tr('設定の構文・型・範囲を検証（外部接続なし）', 'Validate configuration offline'))
    p = add("doctor", cmd_doctor, tr('収集・設定・ローカル接続を診断', 'Check collection, configuration and local connectivity'))
    p.add_argument("--self-test", action="store_true", help=tr(
        '一時環境で模擬イベントの収集から取り込みまでを確認',
        'Test capture and ingestion with synthetic events in a temporary environment',
    ))
    p = add("examples", cmd_examples, tr('登録プロジェクトの適用例を一覧表示、確認、未承認で取り込み', 'List, preview or import examples as pending proposals'))
    p.add_argument("--from", dest="source", help=tr('一覧に表示された共有元のキー', 'Source project key from the list'))
    p.add_argument("--id", help=tr('共有元の提案 ID', 'Source proposal ID'))
    p.add_argument("--add", help=tr('プレビューの確認コードを指定して追加', 'Confirmation code from the preview'))
    p.add_argument("--json", action="store_true", help=tr('JSON で表示', 'Output JSON'))
    p = add("status", cmd_status, tr('記録・hooks・エンジン・常駐の状態を確認', 'Check records, hooks, engine and daemon'))
    p.add_argument("--all-projects", action="store_true", help=tr('登録プロジェクト全体の保存済み状況を表示', 'Show saved status across registered projects'))
    p.add_argument("--json", action="store_true", help=tr('全プロジェクトの状況を JSON で表示', 'Show all project statuses as JSON'))

    p = add("handoff", cmd_handoff, tr('他のエージェント向けに .tsumugi/HANDOFF.md を作成', 'Create .tsumugi/HANDOFF.md for another agent'))
    p.add_argument("--goal", default="", help=tr('作業目的', 'Goal'))
    p.add_argument("--decision", action="append", help=tr('決定事項（複数指定可）', 'Decision (repeatable)'))
    p.add_argument("--result", action="append", help=tr('実施結果や失敗した方法（複数指定可）', 'Result or failed approach (repeatable)'))
    p.add_argument("--next", dest="steps", action="append", help=tr('次の作業（複数指定可）', 'Next step (repeatable)'))
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--stdout", action="store_true", help=tr('ファイルを書かずにプレビュー', 'Preview without writing'))
    mode.add_argument("--auto", action="store_true", help=tr('HANDOFF.live.md の自動更新を開始・再開・手動更新', 'Start, resume or refresh HANDOFF.live.md'))
    mode.add_argument("--stop-auto", action="store_true", help=tr('メモを残したまま自動更新を停止', 'Stop automatic updates and keep notes'))

    p = add("today", cmd_today, tr('今日の改善: 直近7日間の状況と、先に確認したい提案・整理・改善成果（保存済みデータのみ）',
                                    "Today's improvements: last 7 days, what to review first, and recent results (saved data only)"))
    p.add_argument("--json", action="store_true")
    p = add("common", cmd_common, tr('複数の登録プロジェクトに共通する指示・提案と、ユーザー共通の指示ファイルの場所を表示（変更はしない）',
                                      'Show guidance shared by several registered projects and where user-level instructions live (read-only)'),
            repo=False)
    p.add_argument("--json", action="store_true")
    p = add("preflight", cmd_preflight, tr("作業依頼と既存の指示の矛盾候補を表示（読み取り専用）",
                                           "Check a task for possible conflicts with repository instructions"))
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--task", help=tr("作業内容", "Task description"))
    group.add_argument("--stdin", action="store_true", help=tr("標準入力から作業内容を読む", "Read task from stdin"))
    p.add_argument("--json", action="store_true")
    p.add_argument("--explain", action="store_true", help=tr("本文を表示せず照合理由を示す", "Explain matches without showing task or rule text"))
    p = add("audit", cmd_audit, tr('既存の指示・スキルの重複・矛盾・古い参照・長さを点検（変更はしない）',
                                    'Check existing rules and skills for duplicates, contradictions, stale references and length (read-only)'))
    p.add_argument("--json", action="store_true")
    p.add_argument("--reviewed", action="store_true", help=tr("判定済み・保留中の参照を表示", "List reviewed and deferred references"))
    from .audit_reviews import ACTIONS
    p = add("audit-review", cmd_audit_review, tr("参照の修正案を確認、またはこのプロジェクトの判断を保存",
                                               "Preview a reference edit or record a project decision"))
    p.add_argument("id")
    p.add_argument("action", choices=ACTIONS)
    p = add("mcp", cmd_mcp, tr('読み取り専用の MCP サーバーを stdio で起動（エージェントが作業中に参照）',
                                'Run a read-only MCP server over stdio for agents to consult while they work'))
    p.add_argument("--show-config", action="store_true", help=tr('Claude Code・Codex・Copilot CLI への登録設定を表示', 'Print settings to register it in Claude Code, Codex and Copilot CLI'))
    p = add("agents", cmd_agents, tr('エージェント別の傾向（検証率・失敗率・同じ指摘の繰り返しなど、件数つき）',
                                      'Tendencies by agent: verification, failures, repeated corrections, with counts'))
    p.add_argument("--days", type=int, help=tr('集計する日数（既定は分析期間）', 'Days to include (default: the analysis window)'))
    p.add_argument("--all-projects", action="store_true", help=tr('登録した全プロジェクトの合計', 'Totals across registered projects'))
    p.add_argument("--json", action="store_true")
    p = add("effects", cmd_effects, tr('直近のローカル適用前後の検証・失敗件数を比較', 'Compare verification and failure counts before and after deployment'))
    p.add_argument("--json", action="store_true")
    p = add("dashboard", cmd_dashboard, tr('改善提案・差分・履歴をローカルブラウザで確認（既定は閲覧専用）', 'View proposals, diffs and history locally (read-only by default)'))
    p.add_argument("--all-projects", action="store_true", help=tr('全登録プロジェクトを一覧から選択', 'Browse all registered projects'))
    p.add_argument("--port", type=int, default=0, help=tr('ポート（既定: 自動割当）', 'Port (default: automatic)'))
    p.add_argument("--allow-write", action="store_true", help=tr('ローカルで承認・承認取消・新規作成・適用取消を有効化', 'Enable local approval, revocation, file creation and rollback'))
    p.add_argument("--no-open", action="store_true", help=tr('ブラウザを自動で開かない', 'Do not open a browser'))

    p = add("daemon", cmd_daemon, tr('常駐して定期的に取り込み・提案する', 'Periodically ingest records and propose changes'), repo=False)
    p.add_argument("--once", action="store_true", help=tr('1回だけ回して終了', 'Run once and exit'))
    p.add_argument("--interval", type=float, help=tr('取り込み間隔（秒）', 'Ingestion interval in seconds'))

    p = add("systemd", cmd_systemd, tr('systemd ユーザーサービスを作る', 'Create a systemd user service'), repo=False)
    p.add_argument("action", choices=["install", "print"])

    p = add("launchd", cmd_launchd, tr('macOS の LaunchAgent を作る（常駐）', 'Create a macOS LaunchAgent'), repo=False)
    p.add_argument("action", choices=["install", "print"])
    p.add_argument("--force", action="store_true", help=tr('内容の違う既存の plist を上書きする', 'Overwrite an existing plist with different content'))

    p = add("ci", cmd_ci, tr('GitHub側で常駐させるワークフロー（レビュー指摘の収集）を作る', 'Create a GitHub workflow to collect review feedback'))
    p.add_argument("action", choices=["scaffold"])
    p.add_argument("--force", action="store_true")

    p = add("demo", cmd_demo, tr('サンプルの会話データで一連の流れを試す', 'Try the workflow with sample conversations'), repo=False)
    p.add_argument("--engine", choices=["auto", "openai", "copilot-cli", "heuristic", "vscode"], default="heuristic")
    p.add_argument("--model", help=tr('ローカルLLMのモデル名（engine=openai のとき）', 'Local model name for the OpenAI engine'))
    p.add_argument("--base-url", help=tr('OpenAI互換APIのURL（既定: http://localhost:11434/v1）', 'OpenAI-compatible API URL (default: http://localhost:11434/v1)'))
    p.add_argument("--dir", help=tr('デモ用ディレクトリ（既定: 一時ディレクトリ）', 'Demo directory (default: temporary directory)'))
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # Resolve language before argparse prints help, even for "dashboard --lang en --help".
    early = argparse.ArgumentParser(prog="tsumugi", add_help=False, allow_abbrev=False)
    early.add_argument("--lang", choices=["ja", "en"])
    early.add_argument("--repo")
    early.add_argument("--all-projects", action="store_true")
    options, _ = early.parse_known_args(argv)
    language, unset = options.lang, None
    if not language and argv[:1] == ["capture"]:
        language = "ja"
    if not language:
        try:
            root = None
            if not options.all_projects:
                root = Path(options.repo).resolve() if options.repo else paths.find_repo_root()
            language = configured_language(root)
            if not language:
                language = unset = system_language()
        except (OSError, ValueError, RuntimeError):
            language = system_language()  # Keep help and config diagnostics accessible.
    setting = override.set(options.lang or unset)
    ui = display.set(language)
    try:
        return _main(argv)
    finally:
        display.reset(ui)
        override.reset(setting)


def _main(argv):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        repo = paths.find_repo_root()
        if repo is None:
            parser.print_help()
            return 0
        from .home import run
        try:
            return run(repo, sys.stdin.isatty() and sys.stdout.isatty())
        except (ValueError, RuntimeError, OSError) as exc:
            print(f"tsumugi: {exc}", file=sys.stderr)
            return 1
    try:
        if args.cmd in {"run", "today"} and not getattr(args, "json", False) and state.untouched(_repo(args)):
            print("\n".join(state.lines({"kind": "setup"})))
            return 1 if args.cmd == "run" else 0
        if args.cmd in {"init", "analyze", "distill", "apply", "run", "report", "reject", "accept", "revoke", "undo", "clean",
                        "snooze", "restore"}:
            from .policy import repo_lock
            repo = _repo(args)
            with repo_lock(repo):
                code = int(args.func(args) or 0)
            if not code and args.cmd not in {"init", "clean"}:
                from .handoff import refresh_live
                warning = refresh_live(repo)
                if warning:
                    print(warning, file=sys.stderr)
            return code
        return int(args.func(args) or 0)
    except (ValueError, RuntimeError, OSError) as exc:
        print(f"tsumugi: {exc}", file=sys.stderr)
        return 1
