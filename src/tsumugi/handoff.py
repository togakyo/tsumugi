"""Create a local handoff from explicit notes and saved metadata only."""
from __future__ import annotations

from datetime import datetime
import os
from pathlib import Path
import re
import subprocess

from . import paths
from .config import load_config
from .policy import repo_lock
from .redact import Redactor
from .service import ReadService


def _git_summary(repo: Path) -> str:
    def git(*args):
        return subprocess.run(
            ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", *args],
            cwd=repo, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=8,
        )

    try:
        head = git("rev-parse", "--short=12", "HEAD")
        status = git("status", "--porcelain=v1", "-z", "--no-renames", "--", ".")
    except (OSError, subprocess.TimeoutExpired):
        return "Git の状態を取得できませんでした。"
    if status.returncode:
        return "Git の状態を取得できませんでした。"
    commit = head.stdout.strip().decode("ascii", "replace") if not head.returncode else "未コミット"
    records = [p[:2] for p in status.stdout.split(b"\0") if p]
    untracked = records.count(b"??")
    return (f"HEAD {commit} ／ 対象フォルダの変更 {len(records) - untracked} 件 ／ "
            f"未追跡 {untracked} 件（ディレクトリ単位を含む）")


def handoff(repo: Path, *, goal="", decisions=(), results=(), steps=(), preview=False):
    if paths.git_root(repo) is None:
        raise ValueError("Git プロジェクトを指定してください。")
    snapshot = ReadService(repo).dashboard()
    overview = snapshot["overview"]
    redactor = Redactor(load_config(repo))
    now = datetime.now().astimezone()

    def clean(value):
        text = redactor.redact(str(value))[0]
        text = re.sub(r"https?://\S+", "[URL]", text, flags=re.I)
        return " ".join(text.split()).replace("<", "＜").replace(">", "＞")[:500]

    lines = [f"# 引き継ぎ — {clean(repo.name)}", "", now.isoformat(timespec="seconds"),
             "", "## 作業目的", "", clean(goal) or "未記入"]
    for title, notes in (("決定事項", decisions), ("実施結果・失敗した方法", results), ("次の作業", steps)):
        lines.extend(["", "## " + title, ""])
        lines.extend("- " + clean(item) for item in notes or ["未記入"])

    lines.extend(["", "## 保存時の状態", "", "- " + _git_summary(repo),
                  f"- 収集は{overview['health']}。{overview['advice']}",
                  f"- 提案 {overview['proposal_count']} 件、未承認 {overview['pending']} 件",
                  f"- 適用履歴のうち適用済み {sum(d['status'] == 'applied' for d in snapshot['history']['deployments'])} 件、"
                  f"未完了 {len(overview['incomplete'])} 件",
                  "", "## 確認候補（最大5件）", ""])
    candidates = [r for r in snapshot["proposals"] if r["priority"] != "参考情報"]
    for row in candidates[:5]:
        lines.append(f"- {row['priority']} · {clean(row['title'])} — `tsumugi show {row['id']}`")
    if not candidates:
        lines.append("確認候補なし。")
    lines.extend(["", "提案は未決定の候補です。対象フォルダで `git status --short -- .` と `tsumugi list` を確認してください。", ""])
    content = "\n".join(lines)
    if preview:
        return content
    with repo_lock(repo):
        directory = paths.repo_work_dir(repo)
        for suffix in ("", now.strftime("-%Y%m%d-%H%M%S-%f")):
            target = directory / f"HANDOFF{suffix}.md"
            try:
                fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                continue
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(content)
            return str(target)
    raise ValueError("既存の引き継ぎファイルを保護しました。時間を置いて再実行してください。")
