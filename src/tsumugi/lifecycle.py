"""Revision-bound reviews and conservative local write rollback."""
from __future__ import annotations

import hashlib
import json
import time
import uuid

from . import blocks
from .policy import safe_target
from .render import render


def revision(p, cfg):
    # Stable across dates, but covers the exact output paths and rendered content.
    payload = {'proposal': {k: v for k, v in p.to_dict().items() if k != 'confidence'},
               'files': render(p, cfg, 'REVISION')}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def state_for(store, repo, p, cfg):
    row = store.conn.execute('SELECT * FROM proposals WHERE repo=? AND fingerprint=?', (str(repo), p.fingerprint())).fetchone()
    result = dict(row) if row else {}
    rev = revision(p, cfg)
    if result.get('revision') != rev:
        # Legacy approvals were not tied to content. Rejection remains an identity-level veto.
        result['review_status'] = 'rejected' if result.get('review_status') == 'rejected' else 'pending'
        result['deploy_status'] = 'none'
    result['revision'] = rev
    return result


def sync(store, repo, p, cfg):
    rev = revision(p, cfg)
    store.upsert_proposal(p.fingerprint(), p.id, str(repo), p.kind, p.title, 'proposed')
    with store.conn:
        row = store.conn.execute('SELECT revision,review_status FROM proposals WHERE repo=? AND fingerprint=?', (str(repo),p.fingerprint())).fetchone()
        if row['revision'] != rev:
            store.conn.execute("UPDATE proposals SET revision=?, review_status=CASE WHEN review_status='rejected' THEN 'rejected' ELSE 'pending' END, deploy_status='none',status=CASE WHEN review_status='rejected' THEN 'rejected' ELSE 'proposed' END WHERE repo=? AND fingerprint=?", (rev,str(repo),p.fingerprint()))
            store.conn.execute('INSERT INTO audit(repo,ts,action,proposal_id,revision) VALUES (?,?,?,?,?)',(str(repo),time.time(),'revision',p.id,rev))
    return rev


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write_batch(store, repo, files, owners):
    """Preflight conflicts; journal only newly created files and appended blocks, compensate on errors."""
    pending = {}
    appends = {}  # AGENTS.md: the bytes before, so the block alone can be taken out again
    skipped = []
    for rel, content in files.items():
        target = safe_target(repo, rel)
        if blocks.is_block(rel):
            try:
                old = blocks.read(target)
            except ValueError:
                skipped.append(rel)
                continue
            found = blocks.state(old, content)
            if found == 'stale':
                skipped.append(rel)  # another version of this proposal is there: a person decides
            elif found == 'absent':
                appends[rel] = old
        elif target.exists():
            if not target.is_file() or target.read_bytes() != content.encode('utf-8'):
                skipped.append(rel)
        else:
            pending[rel] = content
    if skipped:
        return [], skipped, '', []
    if not pending and not appends:
        return list(files), [], '', []
    op = uuid.uuid4().hex
    created = []
    manifest = {rel: {'sha256': digest(content.encode('utf-8')), 'proposal': owners[rel]} for rel, content in pending.items()}
    for rel, old in appends.items():
        manifest[rel] = {'sha256': digest(files[rel].encode('utf-8')), 'proposal': owners[rel], 'block': blocks.owner(files[rel]),
                         'separator': blocks.separator(old or b'').decode(), 'created': old is None}
    with store.conn:
        store.conn.execute('INSERT INTO deployments VALUES (?,?,?,?,?)', (op,str(repo),time.time(),'writing',json.dumps(manifest)))
    try:
        for rel, content in pending.items():
            target = safe_target(repo, rel)
            target.parent.mkdir(parents=True, exist_ok=True)
            # Exclusive create: identical preexisting files must not be claimed by rollback.
            with target.open('x', encoding='utf-8', newline='') as fh:
                created.append(rel)
                fh.write(content)
        for rel, old in appends.items():
            blocks.replace(safe_target(repo, rel), old, blocks.appended(old, files[rel]))
            created.append(rel)
        with store.conn:
            store.conn.execute("UPDATE deployments SET status='applied' WHERE id=?",(op,))
    except Exception:
        # Only remove files we created and can still identify; keep changed files for manual recovery.
        remaining = {}
        for rel in created:
            try:
                target = safe_target(repo, rel)
                if manifest[rel].get('block'):
                    if not _take_out(target, manifest[rel]):
                        remaining[rel] = manifest[rel]
                elif target.is_file() and digest(target.read_bytes()) == manifest[rel]['sha256']:
                    target.unlink()
                elif target.exists():
                    remaining[rel] = manifest[rel]
            except (OSError, ValueError):
                remaining[rel] = manifest[rel]
        with store.conn:
            store.conn.execute('UPDATE deployments SET status=?,manifest=? WHERE id=?',('failed' if remaining else 'rolled_back',json.dumps(remaining),op))
        raise
    return list(files), [], op, created


def block_intact(target, info):
    """The appended block is still in the file exactly as written."""
    data = blocks.read(target)
    where = data is not None and blocks.span(data, info['block'])
    return bool(where) and digest(data[where[0]:where[1]]) == info['sha256']


def _take_out(target, info):
    """Remove only the block (and the blank line before it); delete the file if tsumugi created it."""
    data = blocks.read(target)
    if data is None or not block_intact(target, info):
        return False
    rest = blocks.removed(data, info['block'], info.get('separator', '').encode())
    if rest is None:
        return False
    if info.get('created') and not rest.strip():
        target.unlink()
    else:
        blocks.replace(target, data, rest)
    return True


def _committed_block(repo, rel, info):
    """A block already staged or committed belongs to Git history: undo leaves it to the user."""
    import subprocess
    begin = blocks.markers(info['block'])[0]
    for ref in (':', 'HEAD:'):
        proc = subprocess.run(['git', 'show', f'{ref}./{rel}'], cwd=repo, capture_output=True)
        if proc.returncode == 0 and begin in proc.stdout:
            return True
    return False


def history(store, repo):
    return {'deployments': [dict(r, manifest=json.loads(r["manifest"])) for r in store.conn.execute('SELECT id,ts,status,manifest FROM deployments WHERE repo=? ORDER BY ts DESC',(str(repo),))],
            'reviews': [dict(r) for r in store.conn.execute('SELECT ts,action,proposal_id,revision FROM audit WHERE repo=? ORDER BY ts DESC',(str(repo),))]}


def undo(store, repo, op):
    row = store.conn.execute('SELECT * FROM deployments WHERE id=? AND repo=?',(op,str(repo))).fetchone()
    if not row or row['status'] != 'applied':
        raise ValueError('unknown or non-applied local deployment')
    manifest = json.loads(row['manifest'])
    # Refuse the entire rollback if any generated file was changed or removed.
    for rel, info in manifest.items():
        target = safe_target(repo, rel)
        if info.get('block'):
            if not block_intact(target, info):
                raise ValueError(f'rollback conflict: {rel}')
        elif not target.is_file() or digest(target.read_bytes()) != info['sha256']:
            raise ValueError(f'rollback conflict: {rel}')
    # Refuse committed/staged files: do not undo version-controlled changes.
    import subprocess
    for rel, info in manifest.items():
        if info.get('block'):
            if _committed_block(repo, rel, info):
                raise ValueError(f'rollback conflict: the tsumugi block in {rel} is staged or committed; use git')
            continue  # the rest of the file is the user's; only the uncommitted block goes
        proc = subprocess.run(['git','ls-files','--error-unmatch','--',rel],cwd=repo,capture_output=True)
        if proc.returncode == 0:
            raise ValueError(f'rollback conflict: tracked file {rel}; use git')
        if proc.returncode != 1:
            raise ValueError('cannot verify git index')
    with store.conn:
        store.conn.execute("UPDATE deployments SET status='undoing' WHERE id=?",(op,))
    for rel, info in manifest.items():
        target = safe_target(repo, rel)
        if info.get('block'):
            if not _take_out(target, info):
                raise ValueError(f'rollback interrupted: {rel}; inspect history')
            continue
        if not target.is_file() or digest(target.read_bytes()) != info['sha256']:
            raise ValueError(f'rollback interrupted: {rel}; inspect history')
        target.unlink()
    with store.conn:
        store.conn.execute("UPDATE deployments SET status='rolled_back' WHERE id=?",(op,))
        for owner in {tuple(info['proposal']) for info in manifest.values()}:
            store.conn.execute("UPDATE proposals SET deploy_status='rolled_back' WHERE repo=? AND fingerprint=? AND revision=? AND deploy_status='applied'", (str(repo),*owner))
    return list(manifest)
