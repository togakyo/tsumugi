"""Create a local handoff from explicit notes and saved metadata only."""
from __future__ import annotations

from datetime import datetime
import hashlib
import tempfile
import os
from pathlib import Path
import re
import subprocess

from . import paths
from .store import Store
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


def _sections(repo, snapshot, cfg, goal, decisions, results, steps):
    if paths.git_root(repo) is None:
        raise ValueError("Git プロジェクトを指定してください。")
    overview = snapshot["overview"]
    redactor = Redactor(cfg)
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

    notes = "\n".join(lines) + "\n"
    lines = ["- " + _git_summary(repo),
                  f"- 記録 {overview['events']} 件 ／ 入力 {overview['prompts']} 件",
                  f"- 収集は{overview['health']}。{overview['advice']}",
                  f"- 提案 {overview['proposal_count']} 件、未承認 {overview['pending']} 件",
                  f"- 適用履歴のうち適用済み {sum(d['status'] == 'applied' for d in snapshot['history']['deployments'])} 件、"
                  f"未完了 {len(overview['incomplete'])} 件",
                  "", "## 確認候補（最大5件）", ""]
    candidates = [r for r in snapshot["proposals"] if r["priority"] != "参考情報"]
    for row in candidates[:5]:
        lines.append(f"- {row['priority']} · {clean(row['title'])} — `tsumugi show {row['id']}`")
    if not candidates:
        lines.append("確認候補なし。")
    lines.extend(["", "提案は未決定の候補です。対象フォルダで `git status --short -- .` と `tsumugi list` を確認してください。", ""])
    return notes, "\n".join(lines)


def handoff(repo: Path, *, goal="", decisions=(), results=(), steps=(), preview=False):
    service = ReadService(repo)
    with service.snapshot() as (store, cfg):
        notes, summary = _sections(repo, service.dashboard_locked(store, cfg), cfg, goal, decisions, results, steps)
        content = notes + "\n## 保存時の状態\n\n" + summary
        if preview:
            return content
        directory = paths.repo_work_dir(repo)
        for suffix in ("", datetime.now().strftime("-%Y%m%d-%H%M%S-%f")):
            target = directory / f"HANDOFF{suffix}.md"
            try:
                fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                continue
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(content)
            return str(target)
    raise ValueError("既存の引き継ぎファイルを保護しました。時間を置いて再実行してください。")


LIVE_NAME = 'HANDOFF.live.md'
_BOUNDARY = b'<!-- tsumugi:auto:v1 -->\n'


def _read_live(target):
    if target.is_symlink() or not target.is_file() or target.stat().st_size > 1024 * 1024:
        raise ValueError("自動引き継ぎファイルが見つからないか、安全に更新できません。")
    content = target.read_bytes()
    prefix, _, block = content.partition(_BOUNDARY)
    signature, _, generated = block.partition(b'\n')
    if content.count(_BOUNDARY) != 1 or signature != _signature(generated):
        raise ValueError("自動生成部分に変更があります。既存ファイルを退避してから --auto を再実行してください。")
    return content, prefix, generated


def _signature(data):
    return b'<!-- sha256:' + hashlib.sha256(data).hexdigest().encode() + b' -->'


def live(repo: Path, *, enable=False, goal="", decisions=(), results=(), steps=()):
    """Only the part after the marker belongs to tsumugi. Keep the user's bytes untouched."""
    service = ReadService(repo)
    key = 'handoff-auto:' + str(service.repo)
    with service.snapshot() as (store, cfg):
        if not enable and store.get_meta(key) != 'on':
            return None
        target = paths.repo_work_dir(service.repo) / LIVE_NAME
        old = None
        if not enable or target.exists() or target.is_symlink():
            old, prefix, generated = _read_live(target)
            if goal or decisions or results or steps:
                raise ValueError("既存のメモは保護されています。HANDOFF.live.md の上部を直接編集してください。")
        notes, summary = _sections(service.repo, service.dashboard_locked(store, cfg), cfg,
                                   goal, decisions, results, steps)
        body = summary.encode()
        if old is not None and generated.partition(b'\n\n')[2] == body:
            if enable:
                store.set_meta(key, 'on')
            return target
        if old is None:
            prefix = (notes + "\nここまでが手書き欄です。以下は自動更新されます。\n\n").encode()
        now = datetime.now().astimezone().isoformat(timespec='seconds')
        generated = f"## 自動更新 {now}\n\n".encode() + body
        content = prefix + _BOUNDARY + _signature(generated) + b'\n' + generated
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as tmp:
            temp = Path(tmp.name)
            try:
                tmp.write(content)
                tmp.flush()
                os.fsync(tmp.fileno())
                if old is None:
                    os.link(temp, target)
                else:
                    if _read_live(target)[0] != old:
                        raise ValueError("更新中にメモが編集されました。次回に再試行します。")
                    os.replace(temp, target)
            finally:
                temp.unlink(missing_ok=True)
        if enable:
            store.set_meta(key, 'on')
        return target


def stop_live(repo):
    with repo_lock(repo):
        store = Store()
        try:
            store.set_meta('handoff-auto:' + str(repo.resolve()), 'off')
        finally:
            store.close()


def refresh_live(repo, store=None):
    """A secondary update must not turn a completed CLI or dashboard action into a failure."""
    own = store is None
    try:
        if own:
            store = Store()
        if store.get_meta('handoff-auto:' + str(repo.resolve())) == 'on':
            live(repo)
    except Exception:
        return "HANDOFF.live.md を更新できませんでした。tsumugi handoff --auto で状態を確認してください。"
    finally:
        if own and store is not None:
            store.close()
    return ""
