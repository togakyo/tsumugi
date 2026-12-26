"""Local decisions about individual references. Never write to the worktree."""
from __future__ import annotations

import hashlib
import json
import re
import time
from collections import Counter
from typing import NamedTuple

from . import blocks, paths
from .language import tr
from .policy import repo_lock

ACTIONS = ('preview', 'keep', 'mute', 'later', 'restore')
WEEK = 7 * 86400


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _path(repo):
    return paths.registry_path().parent / 'audit-reviews' / (_digest(str(repo)) + '.json')


def _load(repo):
    try:
        data = _path(repo).read_bytes()
    except FileNotFoundError:
        return None, {}
    decisions = json.loads(data)
    if not isinstance(decisions, dict) or any(
        not isinstance(d, dict) or d.get('action') not in ('keep', 'mute', 'later')
        or type(d.get('time')) not in (int, float) for d in decisions.values()
    ):
        raise ValueError(tr('監査の判定記録が壊れています。', 'Invalid audit review records.'))
    return data, decisions


class Anchor(NamedTuple):
    section: tuple[str, ...]
    previous: str
    line: str
    position: int | None
    frontmatter: str


def anchors(lines):
    """A unique line can move within a section. Identical copies need their own positions."""
    counts = Counter(lines)
    metadata = ''
    if lines and lines[0] == '---' and '---' in lines[1:]:
        metadata = _digest(lines[:lines.index('---', 1) + 1])
    sections = {}
    previous = ''
    result = []
    for n, line in enumerate(lines, 1):
        heading = re.match(r'^[ ]{0,3}(#{1,6})\s+', line)
        if heading:
            level = len(heading[1])
            sections = {k: v for k, v in sections.items() if k < level}
            sections[level] = line
        result.append(Anchor(tuple(sections.values()), previous, line, n if counts[line] > 1 else None, metadata))
        if line.strip():
            previous = line
    return result


def apply_reviews(repo, files, findings):
    """Keep grouped name findings, but review each occurrence separately."""
    _, decisions = _load(repo)
    texts = {f['path']: f['text'] for f in files}
    lines = {}
    pending, reviewed = [], []
    now = time.time()
    for f in findings:
        if f['kind'] not in ('stale_name', 'dead_path', 'stale_command'):
            pending.append(f)
            continue
        evidence = {k: v for k, v in f.items() if k != 'places'}
        active = {}
        for place in f['places']:
            path, number = place.rsplit(':', 1)
            if path not in lines:
                lines[path] = anchors(texts[path].splitlines())
            anchor = lines[path][int(number) - 1]
            key = _digest([str(repo), path, anchor, evidence])[:16]
            # Decisions made before anchors only identify the original location.
            legacy = _digest([str(repo), place, anchor.line, evidence])[:16]
            if key not in decisions and legacy in decisions:
                key = legacy
            decision = decisions.get(key)
            if decision and (decision['action'] != 'later' or now < decision['time'] + WEEK):
                reviewed.append(dict(**evidence, places=[place], review_ids={place: key}, **decision))
            else:
                active[place] = key
        if active:
            pending.append(dict(**evidence, places=list(active), review_ids=active))
    return pending, reviewed


def review(repo, key, action):
    from .audit import run
    repo = repo.resolve()
    if action not in ACTIONS:
        raise ValueError(action)
    result = run(repo)
    for f in result['findings'] + result['reviewed']:
        for place, current in f.get('review_ids', {}).items():
            if key == current:
                if action == 'preview':
                    return _preview(repo, f, place)
                with repo_lock(repo):
                    original, decisions = _load(repo)
                    if action == 'restore':
                        decisions.pop(key, None)
                    else:
                        decisions[key] = dict(action=action, time=int(time.time()))
                    target = _path(repo)
                    paths.data_dir()
                    target.parent.mkdir(mode=0o700, exist_ok=True)
                    blocks.replace(target, original, json.dumps(decisions).encode())
                return f'{place} [{key}] {action}' + ('  → tsumugi audit --reviewed' if action != 'restore' else '')
    raise ValueError(tr('現在の指摘に該当しません。tsumugi audit を再実行してください。',
                        'No matching current finding. Run tsumugi audit again.'))


def _preview(repo, f, place):
    from .audit import _read
    path, number = place.rsplit(':', 1)
    lines = (_read(repo, path) or '').splitlines()
    line = lines[int(number) - 1] if len(lines) >= int(number) else ''
    # A preview is the only operation that shows the full source line.
    line = ''.join(c if c.isprintable() else ' ' for c in line)
    heading = tr('修正案（未適用）', 'Suggested edit (not applied)')
    if f.get('moved_to') and (repo / f['moved_to']).exists():
        return f"{heading} {place}\n- {f['ref']}\n+ {f['moved_to']}"
    name = f.get('name') or f.get('command') or f.get('ref')
    evidence = f"\ngit show {f['removed_in']}" if f.get('removed_in') else ''
    return f'{heading} {place}{evidence}\n  {line}\n' + tr(
        '「{0}」の代替先は未確認です。説明用の例ならその旨を明記し、手順を廃止した場合は該当の指示を削除してください。',
        'No confirmed replacement for “{0}”. Mark an illustrative example as such, or remove the instruction if the procedure was retired.'
    ).format(name)
