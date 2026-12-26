"""``tsumugi`` with no arguments: see how things are, then set up, review and apply without other commands.

Nothing is written before a yes. Without a terminal it only prints. Each step reuses the code behind the
separate commands, including the revision check between showing a proposal and applying it."""
from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from . import mirror, paths, state
from .config import load_config
from .language import label, tr

LIMIT = 3
KINDS = ("instruction", "skill", "prompt")


def ask(question: str) -> str | None:
    """None when the person leaves (Ctrl-C, Ctrl-D)."""
    try:
        return input(question).strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return None


def _yes(question: str) -> bool:
    return ask(question) in ("y", "yes", "はい")


def run(repo: Path, interactive: bool) -> int:
    registered = str(repo) in paths.load_registry()
    if not registered:
        measured, sources = mirror.from_logs(repo)
        print("\n".join(mirror.lines(measured)))
        print()
        if not interactive:
            print(tr("何も保存していません。端末で tsumugi を実行すると、ここから設定できます。",
                     "Nothing was saved. Run tsumugi in a terminal to set it up from here."))
            return 0
        if not _set_up(repo, sources):
            return 0
    elif not interactive:
        from .service import ReadService
        service = ReadService(repo)
        with service.snapshot() as (store, _):
            measured = mirror.saved(store, repo)
        print("\n".join(mirror.lines(measured)))
        print()
        rows = _candidates(service)
        if rows:
            print(tr("確認できる提案が {0} 件あります。端末で tsumugi を実行してください。",
                     "{0} proposal(s) to review. Run tsumugi in a terminal.").format(len(rows)))
        else:
            with service.snapshot() as (store, _):
                current = state.of(store, repo)
            print("\n".join(state.lines(state.with_logs(current, repo))))
        return 0
    return _review(repo, show_mirror=registered)


def _set_up(repo: Path, sources: dict[str, int]) -> bool:
    """Choose the clients from the logs, show every change, and ask once."""
    from . import hooks
    from .cli import _initialize
    from .config import repo_config_path
    from .diagnostics import check_capture
    from .policy import repo_lock
    if paths.git_root(repo) is None:
        raise ValueError(tr("Git リポジトリの中で実行してください。", "Run inside a Git repository."))
    claude, codex = "claude-code" in sources, "codex" in sources
    if not claude and not codex:
        answer = ask(tr("使っているエージェントは？  1 Claude Code  2 Codex  3 GitHub Copilot  Enter で終了 > ",
                        "Which agent do you use?  1 Claude Code  2 Codex  3 GitHub Copilot  Enter to quit > "))
        if answer not in ("1", "2", "3"):
            return False
        claude, codex = answer == "1", answer == "2"
    workspace = not claude and not codex
    if (repo / ".tsumugi").is_symlink() or repo_config_path(repo).is_symlink():
        raise ValueError(tr("シンボリックリンクの設定先は使用できません。", "Configuration paths cannot be symbolic links."))
    targets = hooks.check_project_install(repo, workspace=workspace, claude=claude)
    names = [n for n, on in (("Claude Code", claude), ("Codex", codex), ("GitHub Copilot", workspace)) if on]
    print(tr("これを減らす設定を始めますか？（{0} 向け）", "Set up tsumugi to bring that down? (for {0})").format(" · ".join(names)))
    turns = sum(sources.values())
    if turns:
        print(tr("  ・直近 30 日の依頼 {0} 件と作業の記録を、秘密情報を伏せてこの端末に保存します",
                 "  - Save {0} requests from the last 30 days and the work records on this machine, with secrets masked").format(turns))
    print(tr("  ・書き込むファイル: {0}（どちらも Git には入りません）" if len(targets) == 1 else "  ・書き込むファイル: {0}（Git には入りません）",
             "  - Files written: {0} (kept out of Git)").format(", ".join([".tsumugi/", *targets])))
    print(tr("  ・外部には送信しません。やめるときは tsumugi uninstall", "  - Nothing is sent out. To stop: tsumugi uninstall"))
    if not _yes("[y/N] > "):
        print(tr("何も変更していません。", "Nothing was changed."))
        return False
    agents = [a for a, on in (("claude", claude), ("codex", codex), ("copilot", workspace)) if on]
    with repo_lock(repo):
        _initialize(repo, workspace=workspace, claude=claude, hook_style="claude-code" if claude else "copilot",
                    agents=agents, agent_logs=["codex"] if codex else [], quiet=True)
    if claude or workspace:
        check_capture(repo)
    if sources:
        from .agentlogs import import_agent_logs
        from .store import Store
        store = Store()
        try:
            import_agent_logs(store, {str(repo): set(sources)}, mirror.DAYS)
        finally:
            store.close()
    print(tr("✓ 設定しました", "✓ Set up"))
    return True


def _candidates(service) -> list[dict[str, Any]]:
    """What a person can decide here, the "go ahead" proposal first and then by the usual priority."""
    from .service import _signals
    from .today import OPEN
    signals = _signals(service.repo)
    rows = [r for r in service.list() if r["kind"] in KINDS and r["priority"] in OPEN and not r["vetoed"]
            and not r["existing"] and not r["policy_issue"] and not r["snoozed_until"] and r["deploy_status"] != "applied"
            and r["review_status"] in ("pending", "accepted")]
    return sorted(rows, key=lambda r: not any(signals.get(s, {}).get("kind") == "routine_followup" for s in _evidence(service, r)))


def _evidence(service, row) -> list[str]:
    cfg = load_config(service.repo)
    return next((list(p.evidence) for p in service._proposals(cfg) if p.id == row["id"]), [])


def _results(service) -> list[str]:
    """Before and after for each applied proposal that has enough data to compare."""
    from .recurrence import METRICS, UNITS, VERDICTS
    out = []
    for item in service.recurrence():
        if item["verdict"] not in ("improving", "not_improving"):
            continue
        a, b, unit = item["before"], item["after"], tr(*UNITS[item["before"]["unit"]])
        out.append(f"{tr(*VERDICTS[item['verdict']])} · {item['title']}: {tr(*METRICS[item['signal']])} "
                   f"{a['count']}/{a['base']} → {b['count']}/{b['base']} {unit}")
    return out


def _review(repo: Path, show_mirror: bool) -> int:
    from .ingest import ingest_all
    from .pipeline import run_cycle
    from .policy import repo_lock
    from .service import ReadService
    from .store import Store
    store = Store()
    try:
        ingest_all(store)
        if show_mirror:
            print("\n".join(mirror.lines(mirror.saved(store, repo))))
        with repo_lock(repo):
            run_cycle(repo, store, None, "stage")
    finally:
        store.close()
    service = ReadService(repo)
    if results := _results(service):
        print("\n" + "\n".join(results))
    rows = _candidates(service)
    print()
    if not rows:
        with service.snapshot() as (store, _):
            print("\n".join(state.lines(state.with_logs(state.of(store, repo), repo))))
        return 0
    applied = 0
    for n, row in enumerate(rows[:LIMIT], 1):
        outcome = _decide(service, row["id"], n, min(len(rows), LIMIT))
        if outcome == "quit":
            break
        applied += outcome == "applied"
    if applied:
        print(tr("2 週間ほど使ってから tsumugi を実行すると、適用の前後を比べられます。",
                 "Run tsumugi again in about two weeks to compare before and after."))
    if len(rows) > LIMIT:
        print(tr("残り {0} 件は、次に tsumugi を実行したときに確認できます。", "{0} more next time you run tsumugi.").format(len(rows) - LIMIT))
    return 0


def _show(data: dict[str, Any], n: int, total: int) -> None:
    print("─" * 60)
    print(f"{n}/{total}  {data['title']}")
    print(tr("理由: {0}", "Why: {0}").format(data["rationale"]))
    print()
    print("\n".join("  │ " + line for line in data["content"].strip().splitlines()))
    print()
    print(tr("書き込む場所: {0}", "Written to: {0}").format(", ".join(data["diffs"])))
    from .evaluate import lines
    checks = [c for c in data["evaluation"]["checks"] if c["level"] in ("low", "check")]
    if checks:
        print("\n".join(lines(dict(data["evaluation"], checks=checks))[1:]))
    if data["conflicts"]:
        print(tr("⚠ 既存のファイルと重なるため、このままでは書き込めません: {0}", "⚠ Cannot be written over existing files: {0}").format(
            ", ".join(data["conflicts"])))


def _decide(service, pid: str, n: int, total: int) -> str:
    from .actions import perform
    data = service.show(pid)
    _show(data, n, total)
    while True:
        answer = ask(tr("[y] 使う  [e] 直す  [d] 差分  [l] あとで  [n] 使わない  [q] 終了 > ",
                        "[y] use  [e] edit  [d] diff  [l] later  [n] never  [q] quit > "))
        if answer is None or answer == "q":
            return "quit"
        if answer == "d":
            print("\n".join(data["diffs"].values()))
        elif answer == "e":
            try:
                changed = _edit(service, pid, data["revision"])
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                print(str(exc))
                continue
            if changed:
                data = service.show(pid)
                _show(data, n, total)
            else:
                print(tr("変更はありません。", "No change."))
        elif answer in ("y", "l", "n"):
            try:
                if answer == "l":
                    perform(service, "snooze", pid, data["revision"])
                    print(tr("2 週間後にまた表示します。", "It will come back in two weeks."))
                    return "later"
                if answer == "n":
                    perform(service, "reject:unneeded", pid, data["revision"])
                    print(tr("もう提案しません。戻すには tsumugi restore {0}", "It will not be proposed again. To undo: tsumugi restore {0}").format(pid))
                    return "never"
                if data["review_status"] == "pending":
                    perform(service, "accept", pid, data["revision"])
                try:
                    op = perform(service, "apply", pid, data["revision"])["deployment"]
                except (ValueError, OSError):
                    perform(service, "revoke", pid, data["revision"])
                    raise
            except (ValueError, OSError) as exc:
                print(tr("書き込めませんでした（{0}）。ファイルは変わっていません。", "Not written ({0}). No file was changed.").format(label(str(exc))))
                return "failed"
            print(tr("✓ 書き込みました: {0}", "✓ Written: {0}").format(", ".join(data["diffs"])))
            print(tr("  戻すには tsumugi undo {0}", "  To undo: tsumugi undo {0}").format(op))
            return "applied"
        else:
            print(tr("y・e・d・l・n・q のどれかを入力してください。", "Type y, e, d, l, n or q."))


def _edit(service, pid: str, revision: str) -> bool:
    """Open the text in the editor Git would use and save it back as a new revision."""
    from .lifecycle import state_for, sync
    from .pipeline import load_proposals, save_proposals
    cfg = load_config(service.repo)
    proposals, errors, engine = load_proposals(service.repo, cfg)
    target = next((p for p in proposals if p.id == pid), None)
    if errors or target is None:
        raise ValueError("; ".join(errors) or pid)
    editor = subprocess.run(["git", "var", "GIT_EDITOR"], cwd=service.repo, capture_output=True, text=True).stdout.strip() \
        or os.environ.get("EDITOR") or "vi"
    with tempfile.TemporaryDirectory(prefix="tsumugi-edit-") as tmp:
        path = Path(tmp) / "proposal.md"
        path.write_text(target.content, encoding="utf-8")
        subprocess.run(["sh", "-c", f'{editor} "$1"', "sh", str(path)], check=True)
        text = path.read_text(encoding="utf-8")
    if not text.strip() or text == target.content:
        return False
    with service.snapshot() as (store, _):
        if state_for(store, service.repo, target, cfg)["revision"] != revision:
            raise ValueError("stale proposal")
        target.content = text
        save_proposals(service.repo, proposals, engine)
        sync(store, service.repo, target, cfg)
    return True
