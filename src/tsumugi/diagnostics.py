"""Isolated capture checks. Never execute commands from a project's hook settings."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from .language import tr
from . import paths
from .store import Store


def check_capture(repo: Path) -> None:
    registry = paths.load_registry()
    if str(repo) not in registry:
        raise ValueError(tr('未登録のプロジェクトです。対象フォルダで tsumugi init を実行してください。', 'Unregistered project. Run tsumugi init in the project.'))
    with tempfile.TemporaryDirectory(prefix="tsumugi-check-") as tmp:
        home = Path(tmp)
        (home / "repos.json").write_text(json.dumps({"repos": registry}), encoding="utf-8")
        env = {**os.environ, "TSUMUGI_HOME": tmp, "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
               "TSUMUGI_CONFIG_HOME": str(paths.config_dir().resolve())}
        marker = "ghp_" + "X" * 32
        payload = json.dumps({"hook_event_name": "UserPromptSubmit", "cwd": str(repo),
                              "session_id": "tsumugi-check", "prompt": marker})

        def run(*args: str, stdin: str = "") -> None:
            try:
                subprocess.run([sys.executable, "-m", "tsumugi", *args], input=stdin, text=True,
                               capture_output=True, check=True, timeout=10, cwd=home, env=env)
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
                raise RuntimeError(tr('セルフテストで {0} に失敗しました。', 'Self-test failed at {0}.').format(args[0])) from exc

        run("capture", "--event", "UserPromptSubmit", stdin=payload)
        # capture intentionally exits successfully even on failure. Check its output.
        inbox = list((home / "inbox").glob("*.jsonl"))
        if not inbox:
            raise RuntimeError(tr('テストイベントが inbox に届きませんでした。', 'The test event did not reach the inbox.'))
        if any(marker in file.read_text(encoding="utf-8") for file in inbox):
            raise RuntimeError(tr('inbox への記録前にテスト文字列をマスクできませんでした。', 'The test value was not masked before writing to the inbox.'))
        run("ingest")
        store = Store(home / "tsumugi.db")
        try:
            events = store.events(str(repo))
            if len(events) != 1 or events[0]["event"] != "prompt" or not events[0]["extra"].get("redactions"):
                raise RuntimeError(tr('マスク済みのテストイベントを対象プロジェクトの SQLite で確認できません。', 'No masked test event was found in the project database.'))
        finally:
            store.close()
