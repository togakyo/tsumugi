"""Create a local handoff from explicit notes and saved metadata only."""
from __future__ import annotations

from datetime import datetime
import hashlib
import tempfile
import os
from pathlib import Path
import re
import subprocess

from .language import generation_summary, label, local, tr
from . import paths
from .store import Store
from .policy import repo_lock
from .redact import Redactor
from .service import ReadService


def _git_summary(repo: Path, cfg) -> str:
    def git(*args):
        return subprocess.run(
            ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", *args],
            cwd=repo, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=8,
        )

    try:
        head = git("rev-parse", "--short=12", "HEAD")
        status = git("status", "--porcelain=v1", "-z", "--no-renames", "--", ".")
    except (OSError, subprocess.TimeoutExpired):
        return local(cfg, 'Git の状態を取得できませんでした。', 'Could not read Git status.')
    if status.returncode:
        return local(cfg, 'Git の状態を取得できませんでした。', 'Could not read Git status.')
    commit = head.stdout.strip().decode("ascii", "replace") if not head.returncode else local(cfg, '未コミット', 'No commits')
    records = [p[:2] for p in status.stdout.split(b"\0") if p]
    untracked = records.count(b"??")
    return (local(
        cfg,
        'HEAD {0} ／ 対象フォルダの変更 {1} 件 ／ 未追跡 {2} 件（ディレクトリ単位を含む）',
        'HEAD {0} / Changes in scope {1} / Untracked {2} (including directories)',
    ).format(commit, len(records) - untracked, untracked))


def _sections(repo, snapshot, cfg, goal, decisions, results, steps):
    if paths.git_root(repo) is None:
        raise ValueError(local(cfg, 'Git プロジェクトを指定してください。', 'Choose a Git project.'))
    overview = snapshot["overview"]
    redactor = Redactor(cfg)
    now = datetime.now().astimezone()

    def clean(value):
        text = redactor.redact(str(value))[0]
        text = re.sub(r"https?://\S+", "[URL]", text, flags=re.I)
        return " ".join(text.split()).replace("<", "＜").replace(">", "＞")[:500]

    lines = [local(cfg, '# 引き継ぎ — {0}', '# Handoff — {0}').format(clean(repo.name)), "", now.isoformat(timespec="seconds"),
             "", local(cfg, '## 作業目的', '## Goal'), "", clean(goal) or local(cfg, '未記入', 'Not specified')]
    for title, notes in ((local(
        cfg,
        '決定事項',
        'Decisions',
    ), decisions), (local(cfg, '実施結果・失敗した方法', 'Results and failed approaches'), results), (local(cfg, '次の作業', 'Next steps'), steps)):
        lines.extend(["", "## " + title, ""])
        lines.extend("- " + clean(item) for item in notes or [local(cfg, '未記入', 'Not specified')])

    notes = "\n".join(lines) + "\n"
    lines = ["- " + _git_summary(repo, cfg),
                  local(cfg, '- 記録 {0} 件 ／ 入力 {1} 件', '- Events {0} / Prompts {1}').format(overview['events'], overview['prompts']),
                  local(cfg, '- 収集は{0}。{1}', '- Collection · {0}. {1}').format(label(overview['health'], cfg), label(overview['advice'], cfg)),
                  local(cfg, '- 提案 {0} 件、未承認 {1} 件', '- Proposals {0}, pending {1}').format(overview['proposal_count'], overview['pending']),
                  local(
                      cfg,
                      '- 適用履歴のうち適用済み {0} 件、未完了 {1} 件',
                      '- Deployments {0}, incomplete {1}',
                  ).format(sum((d['status'] == 'applied' for d in snapshot['history']['deployments'])), len(overview['incomplete']))]
    if overview.get("last_generation"):
        lines.append("- " + generation_summary(overview["last_generation"], cfg))
    lines.extend(["", local(cfg, '## 確認候補（最大5件）', '## Items to review (up to five)'), ""])
    candidates = [r for r in snapshot["proposals"] if r["priority"] != "参考情報"]
    for row in candidates[:5]:
        lines.append(f"- {label(row['priority'], cfg)} · {clean(row['title'])} — `tsumugi show {row['id']}`")
    if not candidates:
        lines.append(local(cfg, '確認候補なし。', 'No items to review.'))
    lines.extend(["", local(
        cfg,
        '提案は未決定の候補です。対象フォルダで `git status --short -- .` と `tsumugi list` を確認してください。',
        'These proposals are pending decisions. Check `git status --short -- .` and `tsumugi list` in the project.',
    ), ""])
    return notes, "\n".join(lines)


def handoff(repo: Path, *, goal="", decisions=(), results=(), steps=(), preview=False):
    service = ReadService(repo)
    with service.snapshot() as (store, cfg):
        notes, summary = _sections(repo, service.dashboard_locked(store, cfg), cfg, goal, decisions, results, steps)
        content = notes + local(cfg, '\n## 保存時の状態\n\n', '\n## Status at handoff\n\n') + summary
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
    raise ValueError(tr('既存の引き継ぎファイルを保護しました。時間を置いて再実行してください。', 'Existing handoff preserved. Try again later.'))


LIVE_NAME = 'HANDOFF.live.md'
_BOUNDARY = b'<!-- tsumugi:auto:v1 -->\n'


def _read_live(target):
    if target.is_symlink() or not target.is_file() or target.stat().st_size > 1024 * 1024:
        raise ValueError(tr('自動引き継ぎファイルが見つからないか、安全に更新できません。', 'Automatic handoff file is missing or cannot be updated safely.'))
    content = target.read_bytes()
    prefix, _, block = content.partition(_BOUNDARY)
    signature, _, generated = block.partition(b'\n')
    if content.count(_BOUNDARY) != 1 or signature != _signature(generated):
        raise ValueError(tr('自動生成部分に変更があります。既存ファイルを退避してから --auto を再実行してください。', 'Generated content was edited. Back up the file before running --auto again.'))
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
                raise ValueError(local(
                    cfg,
                    '既存のメモは保護されています。HANDOFF.live.md の上部を直接編集してください。',
                    'Existing notes are protected. Edit the top of HANDOFF.live.md directly.',
                ))
        notes, summary = _sections(service.repo, service.dashboard_locked(store, cfg), cfg,
                                   goal, decisions, results, steps)
        body = summary.encode()
        if old is not None and generated.partition(b'\n\n')[2] == body:
            if enable:
                store.set_meta(key, 'on')
            return target
        if old is None:
            prefix = (notes + local(cfg, '\nここまでが手書き欄です。以下は自動更新されます。\n\n', '\nEnd of manual notes. Content below updates automatically.\n\n')).encode()
        now = datetime.now().astimezone().isoformat(timespec='seconds')
        generated = local(cfg, '## 自動更新 {0}\n\n', '## Automatic update {0}\n\n').format(now).encode() + body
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
                        raise ValueError(local(cfg, '更新中にメモが編集されました。次回に再試行します。', 'Notes changed during the update. Will retry next time.'))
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
        return tr('HANDOFF.live.md を更新できませんでした。tsumugi handoff --auto で状態を確認してください。', 'Could not update HANDOFF.live.md. Run tsumugi handoff --auto.')
    finally:
        if own and store is not None:
            store.close()
    return ""
