"""Resident loop: ingest captured events often, run a proposal cycle when enough has changed."""
from __future__ import annotations

import fcntl
import json
import signal
import time
import traceback
from pathlib import Path
from typing import Any, Callable

from .language import tr
from . import paths
from .config import load_config
from .distill import cache_summary, quota_warning
from .ingest import ingest_all
from .pipeline import run_cycle
from .handoff import refresh_live
from .policy import repo_lock
from .store import Store


def is_due(store: Store, repo: str, cfg: dict[str, Any], now: float | None = None) -> tuple[bool, str]:
    now = now or time.time()
    dcfg = cfg.get("daemon", {})
    last = store.last_run(repo)
    last_ts = last["ts"] if last else 0.0
    if last and now - last_ts < float(dcfg.get("cycle_hours", 24)) * 3600:
        return False, tr('前回の実行から時間が経っていません', 'Waiting for the next cycle')
    new_prompts = store.count_events(repo, "prompt", since_ts=last_ts)
    need = int(dcfg.get("min_new_prompts", 10))
    if new_prompts < need:
        return False, tr('新しいプロンプト {0}/{1}', 'New prompts {0}/{1}').format(new_prompts, need)
    return True, tr('新しいプロンプト {0}', 'New prompts {0}').format(new_prompts)


def run_daemon(interval: float | None = None, once: bool = False, log: Callable[[str], None] = print) -> int:
    lock_file = open(paths.data_dir() / "daemon.lock", "w")
    try:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log(tr('tsumugi daemon は既に動いています。', 'tsumugi daemon is already running.'))
        lock_file.close()
        return 1
    stop = {"flag": False}

    def _stop(signum: int, _frame: Any) -> None:
        stop["flag"] = True

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    store = Store()
    log(tr('tsumugi daemon 開始（データ: {0}）', 'Starting tsumugi daemon (data: {0})').format(paths.data_dir()))
    while True:
        status: dict[str, Any] = {"ts": time.time(), "cycles": []}
        try:
            stats = ingest_all(store)
            status["ingest"] = stats
            if stats.get("inserted"):
                log(tr('取り込み: {0} 件', 'Imported: {0}').format(stats['inserted']))
            for repo in paths.load_registry():
                if not Path(repo).is_dir():
                    continue
                try:
                    cfg = load_config(Path(repo))
                    due, reason = is_due(store, repo, cfg)
                    if not due:
                        status["cycles"].append({"repo": repo, "ran": False, "reason": reason})
                        continue
                    log(tr('{0}: 提案サイクルを実行（{1}）', '{0}: running proposal cycle ({1})').format(repo, reason))
                    with repo_lock(Path(repo)):
                        result = run_cycle(Path(repo), store, mode="stage")
                    if usage := cache_summary(result.get("log", []), cfg):
                        log(f"{repo}: {usage}")
                    if warning := quota_warning(result.get("log", []), cfg):
                        result["warning"] = warning
                        log(f"{repo}: {warning}")
                    status["cycles"].append({"repo": repo, "ran": True, "result": {k: v for k, v in result.items() if k != "log"}})
                    log(tr(
                        '{0}: シグナル {1} 件 / 提案 {2} 件 / {3}',
                        '{0}: signals {1} / proposals {2} / {3}',
                    ).format(repo, result.get('signals'), len(result.get('proposals', [])), result.get('mode')))
                except Exception as exc:
                    status["cycles"].append({"repo": repo, "ran": False, "error": str(exc)})
                    log(tr('{0}: エラー: {1}', '{0}: error: {1}').format(repo, exc))
                finally:
                    warning = refresh_live(Path(repo), store)
                    if warning:
                        log(f"{repo}: {warning}")
        except Exception:  # noqa: BLE001 - keep the daemon alive
            status["error"] = traceback.format_exc()[-2000:]
            log(tr('エラー: ', 'Error: ') + status["error"])
        paths.status_path().write_text(json.dumps(status, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        if once or stop["flag"]:
            break
        wait = interval if interval is not None else float(load_config(None)["daemon"].get("ingest_interval_sec", 120))
        end = time.time() + wait
        while time.time() < end and not stop["flag"]:
            time.sleep(min(1.0, end - time.time()))
        if stop["flag"]:
            break
    lock_file.close()
    store.close()
    log(tr('tsumugi daemon 停止', 'tsumugi daemon stopped'))
    return 0
