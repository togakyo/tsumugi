"""Why a project has nothing to show yet, and the one command that helps. Counts only."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from . import paths
from .language import local

TEXT = {
    "setup": ("このプロジェクトはまだ設定していません。", "This project is not set up yet.", "tsumugi"),
    "logs": ("手元に、取り込んでいない会話があります（直近 {days} 日・依頼 {turns} 件）。",
             "Conversations on this machine are not imported yet (last {days} days, {turns} requests).", "tsumugi import {flags}"),
    "waiting": ("取り込みを待っている記録があります。", "Captured records are waiting to be imported.", "tsumugi"),
    "empty": ("まだ記録がありません。このフォルダで新しいセッションを始めて、何か依頼してください。",
              "No records yet. Start a new agent session in this folder and ask for something.", "tsumugi doctor"),
    "analyze": ("前回の分析より後の記録があります。", "There are records newer than the last analysis.", "tsumugi"),
    "quiet": ("いま判断が必要な提案はありません。", "No proposal needs a decision right now.", ""),
}


def untouched(repo: Path | str) -> bool:
    """Never registered, analyzed or recorded. Checked without creating any file."""
    repo = Path(repo)
    if str(repo) in paths.load_registry() or (repo / ".tsumugi").exists():
        return False
    db = paths.registry_path().with_name("tsumugi.db")
    if not db.exists():
        return True
    from .store import Store
    store = Store(db)
    try:
        return not store.count_events(str(repo))
    finally:
        store.close()


def of(store, repo: Path | str) -> dict[str, Any]:
    """The state of a project with nothing else to show, from saved data only."""
    from .ingest import waiting
    repo = str(repo)
    if repo not in paths.load_registry() and not store.count_events(repo):
        return {"kind": "setup"}
    if waiting(store, repo, grace=0):
        return {"kind": "waiting"}
    if not store.count_events(repo):
        return {"kind": "empty"}
    run = store.last_run(repo)
    return {"kind": "analyze" if not run or store.last_event_ts(repo) > run["ts"] else "quiet"}


def with_logs(state: dict[str, Any], repo: Path | str, days: int = 30) -> dict[str, Any]:
    """An empty project may still have past conversations. Reads the agents' own logs, so only the CLI asks."""
    if state["kind"] != "empty":
        return state
    from .agentlogs import SOURCES, pending_turns
    found = {s: i["turns"] for s, i in pending_turns(str(repo), SOURCES, days).items() if i["turns"]}
    if not found:
        return state
    return {"kind": "logs", "days": days, "turns": sum(found.values()), "sources": sorted(found)}


def lines(state: dict[str, Any], cfg=None) -> list[str]:
    ja, en, command = TEXT[state["kind"]]
    values = dict(state, flags=" ".join(f"--{s}" for s in state.get("sources", [])))
    out = [local(cfg, ja, en).format(**values)]
    if command:
        out.append(local(cfg, "→ 次は {0}", "→ Next: {0}").format(command.format(**values)))
    return out
