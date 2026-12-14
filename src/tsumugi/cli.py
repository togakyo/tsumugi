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

from . import __version__, hooks, paths
from .config import DEFAULT_CONFIG_TOML, load_config, repo_config_path
from .engines import make_engine
from .ingest import import_copilot_sessions, import_files, ingest_all
from .pipeline import analyze, apply, load_proposals, propose, report_saved, run_cycle
from .store import Store
from .lifecycle import state_for, sync, history, undo
from .templates import CI_REVIEW_MINER, SYSTEMD_UNIT


def _repo(args: argparse.Namespace) -> Path:
    root = Path(args.repo).resolve() if getattr(args, "repo", None) else paths.find_repo_root()
    if root is None:
        raise SystemExit("gitリポジトリの中で実行するか、--repo でリポジトリを指定してください。")
    return root


def _fmt_time(ts: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts)) if ts else "-"


def _print_progress(sig: Any, proposal: Any, entry: dict[str, Any]) -> None:
    note = f"（LLM失敗→規則ベース: {entry['llm_error'][:60]}）" if entry.get("llm_error") else ""
    print(f"  - {sig.kind:<19} → {proposal.kind:<11} {proposal.title[:48]} [{entry.get('engine')}] {note}")
    if entry.get("observation"):
        print(f"    {entry['observation']}")


def _print_result(result: dict[str, Any]) -> None:
    if result.get("handoff"):
        print("VS Codeで仕上げる準備ができました:")
        print(f"  1. VS Codeのチャットでモデル（ローカルLLMなど）を選び、/tsumugi-distill を実行")
        print(f"     （digest: {result['digest']}）")
        print("  2. .tsumugi/proposals.json ができたら `tsumugi apply`")
        return
    if result.get("mode") == "report":
        print("シグナルが0件のため、保存済みの提案と下書きは変更していません。")
        print(f"レポート: {result['report']}")
        return
    print(f"シグナル {result.get('signals', 0)} 件 → 提案 {len(result.get('proposals', []))} 件（エンジン: {result.get('engine', '-')}）")
    if result.get("mode") == "stage":
        print(f"下書き: {result.get('dir')}")
    elif result.get("mode") == "write":
        print("書き込み: " + (", ".join(result.get("written", [])) or "なし"))
        if result.get("deployment_id"):
            print(f"適用ID: {result['deployment_id']}（tsumugi undo {result['deployment_id']} で取消）")
        if result.get("skipped"):
            print("競合のためバッチ全体を中止: " + ", ".join(result["skipped"]))
    elif result.get("mode") == "pr":
        if result.get("pr"):
            print(f"ドラフトPR: {result['pr']}")
        elif result.get("note"):
            print(result["note"])
        else:
            print(f"ブランチ {result.get('branch')} を作成（push: {result.get('pushed')}） {result.get('pr_error', '')}")
    if result.get("note") and result.get("mode") == "write":
        print(result["note"])
    for pid, reason in result.get("blocked", {}).items():
        print(f"対象外: {pid}: {reason}")
    print(f"レポート: {result.get('report')}")


def _initialize(repo: Path, *, workspace: bool, claude: bool, user_hooks: bool = False,
                hook_style: str = "copilot") -> None:
    hooks.check_project_install(repo, workspace=workspace, claude=claude)
    paths.repo_work_dir(repo)
    cfg_path = repo_config_path(repo)
    load_config(repo)
    hooks.ensure_excludes(repo, [".tsumugi/"] if not workspace else None)
    if not cfg_path.exists():
        config = DEFAULT_CONFIG_TOML.replace('hook_style = "copilot"', f'hook_style = "{hook_style}"')
        with cfg_path.open("x", encoding="utf-8") as fh:
            fh.write(config)
    if workspace:
        for rel in hooks.install_workspace(repo):
            print(f"  設定済み: {rel}")
    if user_hooks:
        print(f"  作成: {hooks.install_user()}（Copilot CLI 全体）")
    if claude:
        hooks.install_claude(repo)
        print(f"  設定済み: {hooks.CLAUDE_SETTINGS}")
    paths.register_repo(repo)
    print(f"tsumugi を有効にしました: {repo}")
    print(f"  設定: {cfg_path}")


def cmd_setup(args: argparse.Namespace) -> int:
    from .diagnostics import check_capture
    from .policy import repo_lock

    repo = _repo(args)
    if not repo.is_dir() or paths.git_root(repo) is None:
        raise ValueError("setup には既存の Git リポジトリまたはそのサブフォルダを指定してください。")
    print(f"対象プロジェクト: {repo}")
    client = args.client
    if not client:
        if args.yes or args.dry_run:
            raise ValueError("--yes または --dry-run には --client が必要です。")
        print("収集用 hooks を追加するクライアントを選んでください。")
        try:
            choice = input("1. Claude Code   2. Copilot   3. 両方   Enter で中止 > ").strip()
        except (EOFError, KeyboardInterrupt):
            choice = ""
        if not choice:
            print("設定を中止しました。")
            return 0
        client = {"1": "claude-code", "2": "copilot", "3": "both"}.get(choice)
        if not client:
            raise ValueError("1、2、3 のいずれかを選んでください。")
    workspace, claude = client != "claude-code", client != "copilot"
    if (repo / ".tsumugi").is_symlink() or repo_config_path(repo).is_symlink():
        raise ValueError("シンボリックリンクの設定先は使用できません。")
    targets = hooks.check_project_install(repo, workspace=workspace, claude=claude)
    load_config(repo)
    config_note = "既存の設定を維持" if repo_config_path(repo).exists() else f"新規作成、hook_style = {client}"
    print(f"  .tsumugi/config.toml（{config_note}）")
    for rel in targets:
        print(f"  {rel}")
    print("プロジェクトを登録し、Git のローカル除外設定を更新します。")
    print("プロンプトやツールの記録をマスクして手元に保存します。既存の別の hooks は残ります。")
    if args.dry_run:
        print("プレビューのみ。変更していません。")
        return 0
    if not args.yes:
        try:
            confirm = input("この内容で設定しますか？ [y/N] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            confirm = ""
        if confirm not in ("y", "yes"):
            print("設定を中止しました。")
            return 0
    with repo_lock(repo):
        _initialize(repo, workspace=workspace, claude=claude, hook_style=client)
    check_capture(repo)
    print("[PASS] 一時環境で模擬イベントの収集・マスク・取り込みを確認しました。")
    print("対象フォルダで新しいセッションを開始し、入力後に tsumugi doctor で受信件数を確認してください。")
    return 0


def cmd_init(args: argparse.Namespace) -> int:
    _initialize(_repo(args), workspace=not args.no_hooks, claude=args.claude, user_hooks=args.user_hooks)
    print(
        "\n次の手順:\n"
        "  1. このリポジトリで Copilot（VS Code・Copilot CLI）や Claude Code を普段どおり使う（hooksが記録します）\n"
        "  2. `tsumugi status` で記録されているか確認\n"
        "  3. `tsumugi run` で提案を作る（下書きは .tsumugi/out/ に出ます）\n"
        "ローカルLLMを使う: .tsumugi/config.toml の [engine] model を設定（Ollamaなら `ollama list` の名前）\n"
        "VS Codeのチャットで仕上げる: `tsumugi distill --engine vscode` → チャットで /tsumugi-distill → `tsumugi apply`"
    )
    return 0


def cmd_hooks(args: argparse.Namespace) -> int:
    repo = paths.find_repo_root() if not args.repo else Path(args.repo).resolve()
    if args.action == "install":
        if args.scope in ("workspace", "all"):
            if repo is None:
                raise SystemExit("workspace スコープは git リポジトリの中で実行してください。")
            for rel in hooks.install_workspace(repo):
                print(f"作成: {rel}")
            paths.register_repo(repo)
        if args.scope in ("user", "all"):
            print(f"作成: {hooks.install_user()}")
        if args.scope == "claude":
            if repo is None:
                raise SystemExit("claude スコープは git リポジトリの中で実行してください。")
            hooks.install_claude(repo)
            paths.register_repo(repo)
            print(f"更新: {hooks.CLAUDE_SETTINGS}（tsumugi の記録用 hooks だけを足し、他の設定は残します）")
    elif args.action == "uninstall":
        for item in hooks.uninstall(repo, args.scope):
            print(f"削除: {item}")
    else:
        for location, installed, note in hooks.status(repo):
            print(f"{'✔' if installed else '·'} {location}: {note}")
    return 0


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
        raise SystemExit("--all-projects は --claude-code / --codex だけと組み合わせて使います。")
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
            print(f"{LABEL[source]}: 読んだ記録 {st.get('files', 0)} 件（変更のないものは除く）、"
                  f"対象のセッション {st.get('sessions', 0)} 件・ターン {st.get('turns', 0)} 件から "
                  f"{st.get('imported', 0)} 件を取り込み（hook で記録済みのため除外 {st.get('skipped_hooked', 0)} 件）")
            for r, n in sorted(st.get("by_repo", {}).items()):
                print(f"  {r}: 保存済み {n} 件")
    if args.copilot_sessions:
        stats = import_copilot_sessions(store, repo, args.since_days, args.include_unknown)
        print(f"Copilotセッション: {stats['sessions']} 件から {stats['imported']} 件を取り込み（対象外 {stats['skipped']}）")
    if args.files:
        n = import_files(store, repo, [Path(f) for f in args.files])
        print(f"ファイルから {n} 件を取り込み")
    return 0


def cmd_review_mine(args: argparse.Namespace) -> int:
    from .github_reviews import mine_reviews

    repo = _repo(args)
    paths.register_repo(repo)
    stats = mine_reviews(repo, Store(), args.since_days, args.max_prs)
    print(f"マージ済みPR {stats['prs']} 件 / コメント {stats['comments']} 件（新規 {stats['inserted']}）")
    return 0


def cmd_analyze(args: argparse.Namespace) -> int:
    repo = _repo(args)
    store = Store()
    ingest_all(store)
    analysis = analyze(repo, store)
    st = analysis.stats
    print(f"期間 {st['since'] or '-'} 〜 {st['until'] or '-'} / セッション {st['sessions']} / プロンプト {st['prompts']} / 失敗 {st['failures']}")
    for i, sig in enumerate(analysis.signals, 1):
        print(f"  S{i} [{sig.kind}] {sig.title}（{sig.count}回, 強さ {sig.strength:.1f}）")
        if sig.id in analysis.hints:
            print(f"    {analysis.hints[sig.id]}")
    print(f"digest: {paths.repo_work_dir(repo) / 'digest.md'}")
    return 0


def cmd_distill(args: argparse.Namespace) -> int:
    repo = _repo(args)
    store = Store()
    ingest_all(store)
    analysis = analyze(repo, store)
    proposals, _log, label = propose(analysis, store, args.engine, _print_progress)
    if label == "vscode":
        _print_result({"handoff": True, "digest": str(paths.repo_work_dir(repo) / "digest.md")})
        return 0
    if not analysis.signals:
        print("シグナルが0件のため、proposals.json は変更していません。")
        return 0
    print(f"提案 {len(proposals)} 件を {paths.repo_work_dir(repo) / 'proposals.json'} に保存（エンジン: {label}）")
    print("確認したら `tsumugi apply` で下書きを生成します。")
    return 0


def cmd_apply(args: argparse.Namespace) -> int:
    repo = _repo(args)
    store = Store()
    cfg = load_config(repo)
    proposals, errors, label = load_proposals(repo, cfg, Path(args.proposals) if args.proposals else None)
    for err in errors:
        print(f"読み飛ばし: {err}", file=sys.stderr)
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
        print(f"取り込み: {stats['inserted']} 件")
    result = run_cycle(repo, store, args.engine, "stage", _print_progress)
    _print_result(result)
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    repo = _repo(args)
    store = Store()
    cfg = load_config(repo)
    ingest_all(store)
    analysis = analyze(repo, store, cfg)
    print(f"レポート: {report_saved(analysis, store)}")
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
    if status == "rejected":
        path = paths.repo_work_dir(repo) / "proposals.json"
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except ValueError:
                data = []
            items = data.get("proposals", []) if isinstance(data, dict) else data
            for p in items if isinstance(items, list) else []:
                if isinstance(p, dict) and args.id in (p.get("id"), p.get("fingerprint")):
                    for sid in p.get("evidence", []):
                        store.set_meta(f"rejected-signal:{repo}:{sid}", "1")
                    n = n or 1
    print(f"{args.id}: {status}" if n else f"{args.id} が見つかりません")
    return 0 if n else 1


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
                print(f"読み込み不可: {project['name']}", file=sys.stderr)
        if args.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
        elif not rows:
            print("共有できる適用例はありません。")
        else:
            print("取り込み先のリポジトリで次のコマンドを実行すると内容を確認できます。")
            for row in rows:
                print(f"{row['name']} · {row['title']} · {row['trend']}\n  {row['preview']}")
        return 0
    if not args.source or not args.id:
        raise ValueError("--from と --id を指定してください。")
    repo = _repo(args)
    result = transfer(index, args.source, args.id, repo, args.add)
    if result['added']:
        warning = refresh_live(repo)
        if warning:
            print(warning, file=sys.stderr)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif result['added']:
        print(f"未承認の提案 {result['proposal']['id']} を {repo} に追加しました。")
    else:
        p = result['proposal']
        print(f"{repo} · {p['title']} ({p['kind']}, {p['risk']})")
        print("適用時の出力先:", *result['targets'])
        if p['apply_to']:
            print("対象:", p['apply_to'])
        print(p['content'])
        if result['matches']:
            print("既存ルールとの関係:", json.dumps(result['matches'], ensure_ascii=False))
        print("固有情報や手順を確認し、未承認の提案として追加する場合のみ実行してください。")
        print(shlex.join(['tsumugi', 'examples', '--from', args.source, '--id', args.id,
                          '--repo', str(repo), '--add', result['token']]))
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    if args.all_projects:
        if args.repo:
            raise ValueError("--repo と --all-projects は同時に指定できません。")
        from .service import ProjectIndex
        data = ProjectIndex().overview()
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return 0
        print(f"登録プロジェクト {len(data['projects'])} 件（保存済みデータ）")
        for project in data["projects"]:
            print(f"[{project['health']}] {project['repo']}  未承認 {project.get('pending', '—')}  "
                  f"最終記録 {_fmt_time(project.get('last_event'))}")
            if project['health'] != '受信済み':
                print("  " + project["advice"])
        for row in data["recommended"] + data["review"]:
            print(f"{row['priority']}  {row['name']}  {row['id']}  {row['title']}")
        return 0
    if args.json:
        raise ValueError("status --json には --all-projects が必要です。")
    store = Store()
    ingest_all(store)
    repo = paths.find_repo_root() if not args.repo else Path(args.repo).resolve()
    print(f"tsumugi {__version__}")
    print(f"データ: {paths.data_dir()}（全イベント {store.count_events()} 件 / 最終 {_fmt_time(store.last_event_ts())}）")
    registry = paths.load_registry()
    print("登録リポジトリ: " + (", ".join(registry) or "なし（tsumugi init を実行）"))
    if repo is not None:
        r = str(repo)
        registered = r in registry
        print(f"このリポジトリ: {r}{'' if registered else '（未登録: tsumugi init）'}")
        print(f"  プロンプト {store.count_events(r, 'prompt')} / ツール {store.count_events(r, 'tool_post') + store.count_events(r, 'tool_fail')}"
              f" / 承認要求 {store.count_events(r, 'permission')} / 最終記録 {_fmt_time(store.last_event_ts(r))}")
        last = store.last_run(r)
        print(f"  前回の提案サイクル: {_fmt_time(last['ts']) if last else '未実行'}")
    print("hooks:")
    for location, installed, note in hooks.status(repo):
        print(f"  {'✔' if installed else '·'} {location}: {note}")
    cfg = load_config(repo)
    ecfg = cfg["engine"]
    engine, kind = make_engine(ecfg)
    detail = ""
    if kind == "openai" and engine is not None and ecfg.get("model"):
        from .engines import OpenAICompatEngine

        ok, info = OpenAICompatEngine(ecfg).ping()
        detail = f"{ecfg['base_url']} model={ecfg['model']} → {'接続OK' if ok else '接続できません: ' + info}"
    elif ecfg.get("kind") == "copilot-cli" and engine is not None:
        ok, info = engine.ping()
        detail = info
    print(f"エンジン: 設定={ecfg.get('kind')} / 実際={kind} {detail}")
    if paths.status_path().exists():
        st = json.loads(paths.status_path().read_text(encoding="utf-8"))
        print(f"daemon: 最終ループ {_fmt_time(st.get('ts', 0))}")
    if paths.error_log_path().exists():
        tail = paths.error_log_path().read_text(encoding="utf-8").strip().splitlines()[-2:]
        if tail:
            print("最近のエラー（errors.log）:\n  " + "\n  ".join(t[:160] for t in tail))
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    from .service import ReadService
    rows = ReadService(_repo(args)).list()
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        for r in rows:
            print(f"{r['id']} [{r['priority']}] [{r['kind']}/{r['risk']}] {r['review_status']}/{r['deploy_status']} {r['title']}")
        if not rows:
            print("提案はありません。tsumugi run を実行してください。")
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    from .service import ReadService
    data = ReadService(_repo(args)).show(args.id)
    issue, diffs = data['policy_issue'], data['diffs']
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print(f"{data['priority']} — {data['reason']}（最大 {data['occurrences']} 件、{data['session_count']} セッション）")
        print(f"{data['id']} [{data['kind']}/{data['risk']}] {data['title']}\n根拠: {data['rationale']}\nシグナル: {', '.join(data['evidence'])}\n状態: {data['review_status']}/{data['deploy_status']}\nリビジョン: {data['revision']}\n{data['content']}")
        for hit in data['matches']:
            print(f"{hit['kind']} · {hit['path']}")
        if data['conflicts']:
            print("既存ファイルとの競合: " + ", ".join(data['conflicts']))
        if issue:
            print(f"実行ファイル生成保留: {issue}")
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
    print("取消: " + ", ".join(undo(Store(), repo, args.id)))
    return 0


def cmd_clean(args: argparse.Namespace) -> int:
    repo = _repo(args)
    days = args.days if args.days is not None else load_config(repo)["retention"]["event_days"]
    if type(days) is not int or not 1 <= days <= 3650:
        raise ValueError("retention days must be between 1 and 3650")
    count = Store().prune_events(str(repo), time.time() - days * 86400, execute=args.execute)
    print(f"{'削除' if args.execute else '削除対象（プレビュー）'}: {count} 件 / {days} 日以前のDBイベント")
    print("対象外: inbox、元のCopilotログ、生成済みレポート、下書き、バックアップ。物理的な完全消去ではありません。")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    repo = _repo(args)
    cfg = load_config(repo)
    print("[PASS] 設定ファイルの検証")
    git_top = paths.git_root(repo)
    prefix = paths.project_prefix(repo)
    where = f"{repo}（git リポジトリ {git_top} の {prefix}/）" if prefix else str(repo)
    print(f"[{'PASS' if git_top else 'WARN'}] Git: {where}")
    rows = hooks.status(repo)
    for location, installed, note in rows:
        level = "INFO" if not installed else ("PASS" if note == "OK" else "WARN")
        print(f"[{level}] {location}: {note}")
    if not any(installed and note == "OK" for _, installed, note in rows):
        print("[WARN] 有効な収集hook設定を確認できません。tsumugi hooks status で確認してください。")
    if args.self_test:
        from .diagnostics import check_capture
        check_capture(repo)
        print("[PASS] 一時環境で模擬イベントの収集・マスク・SQLite への取り込みを確認しました。")
        print("[INFO] Claude Code / Copilot からの実際の受信は通常の tsumugi doctor で確認してください。")
        return 0
    store = Store()
    ingest_all(store)
    print(f"[PASS] SQLite: {store.path}")
    count = store.count_events(str(repo))
    print(f"[{'PASS' if count else 'WARN'}] 収集済みイベント: {count} / 最終 {_fmt_time(store.last_event_ts(str(repo)))}")
    received = store.count_events(str(repo), source="hook")
    prompts = store.count_events(str(repo), "prompt", source="hook")
    from .agentlogs import EVENT_SOURCE

    from_logs = sum(store.count_events(str(repo), source=s) for s in EVENT_SOURCE.values())
    level = "PASS" if received else ("INFO" if from_logs else "WARN")
    print(f"[{level}] hook経由の受信: {received} 件（うちプロンプト {prompts} 件）")
    if not received and from_logs:
        print("  会話記録からの取り込みで収集しています（下を参照）。")
    elif not received:
        print("  → tsumugi doctor --self-test で収集経路を確認し、Claude Code または Copilot で作業後に再確認してください。")
    elif not prompts:
        print("[INFO] hook経由のプロンプトは未確認です。入力後に受信件数を確認してください。")
    _doctor_agent_logs(store, repo, cfg)
    for deployment in history(store, repo)['deployments']:
        if deployment['status'] in ('writing','undoing','failed'):
            print(f"[WARN] 未完了の適用台帳: {deployment['id']} ({deployment['status']})。history と実ファイルを確認してください。")
    from .engines import external_allowed, local_endpoint
    e = cfg['engine']
    print(f"[INFO] 外部LLM送信: {'許可' if external_allowed(e) else '禁止（既定）'}")
    if e['kind'] == 'copilot-cli' or not local_endpoint(str(e['base_url'])):
        print("[INFO] 外部エンジンの接続確認は行いません。")
    elif e.get('model'):
        from .engines import OpenAICompatEngine
        ok, detail = OpenAICompatEngine(e).ping()
        print(f"[{'PASS' if ok else 'WARN'}] ローカルLLM: {detail}")
    return 0


def _doctor_agent_logs(store: Store, repo: Path, cfg: dict) -> None:
    """Imported agent logs, and turns in them that hooks could not deliver (parent-folder sessions)."""
    from .agentlogs import EVENT_SOURCE, LABEL, SOURCES, pending_turns

    enabled = set(cfg["collect"]["agent_logs"])
    for source in SOURCES:
        if source in enabled:
            n = store.count_events(str(repo), source=EVENT_SOURCE[source])
            print(f"[{'PASS' if n else 'INFO'}] {LABEL[source]} の記録からの取り込み: {n} 件")
    missing = [s for s in SOURCES if s not in enabled]
    if not missing:
        return
    found = pending_turns(str(repo), missing, cfg["analysis"]["lookback_days"], store=store)
    for source, info in found.items():
        if not info["turns"]:
            continue
        where = "、".join(sorted(info["cwds"])[:3]) or "-"
        print(f"[WARN] {LABEL[source]} の記録に、このプロジェクトで作業したターンが {info['turns']} 件"
              f"（{info['sessions']} セッション）ありますが、取り込んでいません。作業フォルダ: {where}")
        if source == "codex":
            print("  tsumugi は Codex の hooks に対応していないため、Codex の作業は記録からだけ取り込めます。")
        else:
            print("  hooks はセッションを起動したフォルダの設定から読み込まれるため、親フォルダで起動したセッションからは届きません。")
        print(f"  → tsumugi import --{source}。常に取り込むなら .tsumugi/config.toml の [collect] に "
              f'agent_logs = ["{source}"] を書きます。')


def cmd_config_check(args: argparse.Namespace) -> int:
    load_config(_repo(args))
    print("[PASS] グローバル・リポジトリ設定の検証")
    return 0


def cmd_effects(args):
    from .service import ReadService
    data = ReadService(_repo(args)).effects()
    if args.json:
        print(json.dumps(data, ensure_ascii=False))
    elif not data:
        print("比較できる直近のローカル適用はありません。")
    else:
        print(f"適用 {data['deployment']} 前後各 {data['seconds']} 秒（参考値）")
        def rate(count, total):
            return f"{count / total:.0%}（{count}/{total}）" if total else "記録なし"

        for key, title in [('before', '適用前'), ('after', '適用後')]:
            item = data[key]
            print(f"{title} 編集後の検証率 {rate(item['verified'], item['edited'])}、"
                  f"ツール失敗率 {rate(item['failures'], item['calls'])}")
    return 0


def cmd_dashboard(args: argparse.Namespace) -> int:
    from .dashboard import serve
    if args.all_projects:
        if args.repo:
            raise ValueError("--repo と --all-projects は同時に指定できません。")
        return serve(None, args.port, not args.no_open, all_projects=True, allow_write=args.allow_write)
    return serve(_repo(args), args.port, not args.no_open, allow_write=args.allow_write)


def cmd_handoff(args: argparse.Namespace) -> int:
    from .handoff import handoff, live, stop_live
    repo = _repo(args)
    notes = dict(goal=args.goal, decisions=args.decision, results=args.result, steps=args.steps)
    if args.stop_auto:
        if any(notes.values()):
            raise ValueError("停止とメモの指定は同時にできません。")
        stop_live(repo)
        print("引き継ぎの自動更新を停止しました。ファイルはそのまま残ります。")
    elif args.auto:
        print(live(repo, enable=True, **notes))
    else:
        print(handoff(repo, preview=args.stdout, **notes))
    return 0


def cmd_daemon(args: argparse.Namespace) -> int:
    from .daemon import run_daemon

    return run_daemon(args.interval, args.once)


LAUNCHD_LABEL = "io.github.togakyo.tsumugi"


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
        print("launchd は macOS 用です。Linux では tsumugi systemd install を使います。")
        return 1
    target = Path.home() / "Library" / "LaunchAgents" / f"{LAUNCHD_LABEL}.plist"
    if target.exists() and target.read_bytes() != plist and not args.force:
        print(f"内容の違うファイルが既にあります: {target}（確認してから --force で上書き）")
        return 1
    paths.data_dir().mkdir(parents=True, exist_ok=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(plist)
    domain = f"gui/{os.getuid()}"
    print(f"作成: {target}")
    print(f"有効化: launchctl bootstrap {domain} {shlex.quote(str(target))}")
    print(f"状態:   launchctl print {domain}/{LAUNCHD_LABEL}")
    print(f"ログ:   tail -f {shlex.quote(str(paths.data_dir() / 'daemon.log'))}")
    print(f"停止:   launchctl bootout {domain}/{LAUNCHD_LABEL}")
    print("作り直したときは、いったん停止してから有効化し直します。")
    return 0


def cmd_systemd(args: argparse.Namespace) -> int:
    if args.action == "install" and sys.platform == "darwin":
        print("macOS には systemd がありません。tsumugi launchd install を使います。")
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
    print(f"作成: {target}")
    print("有効化: systemctl --user daemon-reload && systemctl --user enable --now tsumugi")
    print("ログ:   journalctl --user -u tsumugi -f")
    return 0


def cmd_ci(args: argparse.Namespace) -> int:
    repo = _repo(args)
    target = repo / ".github" / "workflows" / "tsumugi-review-miner.yml"
    if target.exists() and not args.force:
        print(f"既にあります: {target}（上書きは --force）")
        return 1
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(CI_REVIEW_MINER, encoding="utf-8")
    print(f"作成: {target}")
    print("pip install の URL と secrets.COPILOT_GITHUB_TOKEN を設定してからコミットしてください。")
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    from .demo import run_demo

    return run_demo(args)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tsumugi", description="Copilotとのやり取りを集めて、ハーネス（指示・スキル・hooks・CI）の改善案を作る")
    parser.add_argument("--version", action="version", version=f"tsumugi {__version__}")
    sub = parser.add_subparsers(dest="cmd", metavar="<command>")

    def add(name: str, func: Any, help_text: str, repo: bool = True) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=help_text, description=help_text)
        if repo:
            p.add_argument("--repo", help="対象リポジトリ（既定: カレントディレクトリのリポジトリ）")
        p.set_defaults(func=func)
        return p

    p = add("setup", cmd_setup, "クライアントを選んで収集を設定し、模擬イベントで確認")
    p.add_argument("--client", choices=["claude-code", "copilot", "both"], help="追加する収集用 hooks")
    action = p.add_mutually_exclusive_group()
    action.add_argument("--dry-run", action="store_true", help="変更予定だけを表示（--client が必要）")
    action.add_argument("--yes", action="store_true", help="確認を省略（--client が必要）")

    p = add("init", cmd_init, "このリポジトリで有効にする（設定・収集hooks・VS Code用プロンプト）")
    p.add_argument("--no-hooks", action="store_true", help="収集hooksを入れない（CIなど）")
    p.add_argument("--user-hooks", action="store_true", help="~/.copilot/hooks にも入れる（Copilot CLI 全体）")
    p.add_argument("--claude", action="store_true", help="Claude Code の記録用 hooks を .claude/settings.local.json に入れる")

    p = add("hooks", cmd_hooks, "収集hooksの設定・削除・確認")
    p.add_argument("action", choices=["install", "uninstall", "status"])
    p.add_argument("--scope", choices=["workspace", "user", "all", "claude"], default="workspace",
                   help="workspace / user / all は Copilot 用。claude は .claude/settings.local.json（all には含めない）")

    p = add("capture", cmd_capture, "（hooksから呼ばれる）イベントを1件記録", repo=False)
    p.add_argument("--event", required=True)

    add("ingest", cmd_ingest, "記録済みイベントをストアに取り込む", repo=False)

    p = add("import", cmd_import, "過去の会話を取り込む（Claude Code・Codex・Copilot CLIの記録、エクスポートファイル）")
    p.add_argument("files", nargs="*", help="VS Codeのチャットエクスポート(JSON)、--share のMarkdownなど")
    p.add_argument("--claude-code", action="store_true",
                   help="~/.claude/projects から、このプロジェクトで作業したターンを取り込む（親フォルダで起動したセッションを含む）")
    p.add_argument("--codex", action="store_true", help="~/.codex/sessions から同様に取り込む")
    p.add_argument("--all-projects", action="store_true", help="--claude-code / --codex を登録済みの全プロジェクトに対して行う")
    p.add_argument("--force", action="store_true", help="前回から変わっていない記録も読み直す")
    p.add_argument("--copilot-sessions", action="store_true", help="~/.copilot/session-state から取り込む（実験的）")
    p.add_argument("--since-days", type=int, default=30)
    p.add_argument("--include-unknown", action="store_true", help="作業ディレクトリが不明なセッションも含める")

    p = add("review-mine", cmd_review_mine, "マージ済みPRのレビューコメントを取り込む（gh が必要）")
    p.add_argument("--since-days", type=int, default=30)
    p.add_argument("--max-prs", type=int, default=40)

    add("analyze", cmd_analyze, "シグナルを抽出して digest を作る")

    p = add("distill", cmd_distill, "シグナルから提案を作る")
    p.add_argument("--engine", choices=["auto", "openai", "copilot-cli", "heuristic", "vscode"])

    p = add("apply", cmd_apply, "提案（.tsumugi/proposals.json）から下書き・PR・レポートを作る")
    p.add_argument("--mode", choices=["stage", "write", "pr"])
    selection = p.add_mutually_exclusive_group()
    selection.add_argument("--id", action="append", help="対象の提案ID（複数指定可）")
    selection.add_argument("--all", action="store_true", help="すべての提案を対象にする")
    p.add_argument("--publish", action="store_true", help="PRモードでリモートへのpushを明示的に許可")
    p.add_argument("--proposals", help="提案ファイル（既定: .tsumugi/proposals.json）")

    p = add("run", cmd_run, "取り込み→分析→提案→下書き→レポートを1回実行")
    p.add_argument("--engine", choices=["auto", "openai", "copilot-cli", "heuristic", "vscode"])
    p.add_argument("--mode", choices=["stage"])

    add("report", cmd_report, "ハーネス設計レポートだけを作り直す")

    p = add("reject", lambda a: _mark(a, "rejected"), "提案を却下（次回以降は出さない）")
    p.add_argument("id")
    p = add("accept", lambda a: _mark(a, "accepted"), "提案を採用済みにする")
    p.add_argument("id")

    p.add_argument("--revision", help="showで確認したリビジョン（変更された場合は拒否）")

    p = add("revoke", lambda a: _mark(a, "pending"), "現リビジョンの承認を取り消す（適用済みファイルは変更しない）")
    p.add_argument("id")
    p.add_argument("--revision", help="確認したリビジョン")

    p = add("list", cmd_list, "提案と状態を一覧表示")
    p.add_argument("--json", action="store_true")
    p = add("show", cmd_show, "提案の根拠と差分を表示")
    p.add_argument("id")
    p.add_argument("--json", action="store_true")
    add("history", cmd_history, "レビューとローカル適用履歴を表示（JSON）")
    p = add("undo", cmd_undo, "ローカル適用を取り消す（未追跡・未編集の新規ファイルのみ）")
    p.add_argument("id")
    p = add("clean", cmd_clean, "古いDBイベントを整理（既定はプレビュー）")
    p.add_argument("--days", type=int)
    p.add_argument("--execute", action="store_true")
    add("config-check", cmd_config_check, "設定の構文・型・範囲を検証（外部接続なし）")
    p = add("doctor", cmd_doctor, "収集・設定・ローカル接続を診断")
    p.add_argument("--self-test", action="store_true", help="一時環境で模擬イベントの収集から取り込みまでを確認")
    p = add("examples", cmd_examples, "登録プロジェクトの適用例を一覧表示、確認、未承認で取り込み")
    p.add_argument("--from", dest="source", help="一覧に表示された共有元のキー")
    p.add_argument("--id", help="共有元の提案 ID")
    p.add_argument("--add", help="プレビューの確認コードを指定して追加")
    p.add_argument("--json", action="store_true", help="JSON で表示")
    p = add("status", cmd_status, "記録・hooks・エンジン・常駐の状態を確認")
    p.add_argument("--all-projects", action="store_true", help="登録プロジェクト全体の保存済み状況を表示")
    p.add_argument("--json", action="store_true", help="全プロジェクトの状況を JSON で表示")

    p = add("handoff", cmd_handoff, "他のエージェント向けに .tsumugi/HANDOFF.md を作成")
    p.add_argument("--goal", default="", help="作業目的")
    p.add_argument("--decision", action="append", help="決定事項（複数指定可）")
    p.add_argument("--result", action="append", help="実施結果や失敗した方法（複数指定可）")
    p.add_argument("--next", dest="steps", action="append", help="次の作業（複数指定可）")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--stdout", action="store_true", help="ファイルを書かずにプレビュー")
    mode.add_argument("--auto", action="store_true", help="HANDOFF.live.md の自動更新を開始・再開・手動更新")
    mode.add_argument("--stop-auto", action="store_true", help="メモを残したまま自動更新を停止")

    p = add("effects", cmd_effects, "直近のローカル適用前後の検証・失敗件数を比較")
    p.add_argument("--json", action="store_true")
    p = add("dashboard", cmd_dashboard, "改善提案・差分・履歴をローカルブラウザで確認（既定は閲覧専用）")
    p.add_argument("--all-projects", action="store_true", help="全登録プロジェクトを一覧から選択")
    p.add_argument("--port", type=int, default=0, help="ポート（既定: 自動割当）")
    p.add_argument("--allow-write", action="store_true", help="ローカルで承認・承認取消・新規作成・適用取消を有効化")
    p.add_argument("--no-open", action="store_true", help="ブラウザを自動で開かない")

    p = add("daemon", cmd_daemon, "常駐して定期的に取り込み・提案する", repo=False)
    p.add_argument("--once", action="store_true", help="1回だけ回して終了")
    p.add_argument("--interval", type=float, help="取り込み間隔（秒）")

    p = add("systemd", cmd_systemd, "systemd ユーザーサービスを作る", repo=False)
    p.add_argument("action", choices=["install", "print"])

    p = add("launchd", cmd_launchd, "macOS の LaunchAgent を作る（常駐）", repo=False)
    p.add_argument("action", choices=["install", "print"])
    p.add_argument("--force", action="store_true", help="内容の違う既存の plist を上書きする")

    p = add("ci", cmd_ci, "GitHub側で常駐させるワークフロー（レビュー指摘の収集）を作る")
    p.add_argument("action", choices=["scaffold"])
    p.add_argument("--force", action="store_true")

    p = add("demo", cmd_demo, "サンプルの会話データで一連の流れを試す", repo=False)
    p.add_argument("--engine", choices=["auto", "openai", "copilot-cli", "heuristic", "vscode"], default="heuristic")
    p.add_argument("--model", help="ローカルLLMのモデル名（engine=openai のとき）")
    p.add_argument("--base-url", help="OpenAI互換APIのURL（既定: http://localhost:11434/v1）")
    p.add_argument("--dir", help="デモ用ディレクトリ（既定: 一時ディレクトリ）")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    try:
        if args.cmd in {"init", "analyze", "distill", "apply", "run", "report", "reject", "accept", "revoke", "undo", "clean"}:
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
