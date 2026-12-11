"""Revision-bound reviews and conservative local write rollback."""
from __future__ import annotations

import hashlib
import json
import time
import uuid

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
    """Preflight conflicts; journal only newly created files, compensate on errors."""
    pending = {}
    skipped = []
    for rel, content in files.items():
        target = safe_target(repo, rel)
        if target.exists():
            if not target.is_file() or target.read_bytes() != content.encode('utf-8'):
                skipped.append(rel)
        else:
            pending[rel] = content
    if skipped:
        return [], skipped, '', []
    if not pending:
        return list(files), [], '', []
    op = uuid.uuid4().hex
    created = []
    manifest = {rel: {'sha256': digest(content.encode('utf-8')), 'proposal': owners[rel]} for rel, content in pending.items()}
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
        with store.conn:
            store.conn.execute("UPDATE deployments SET status='applied' WHERE id=?",(op,))
    except Exception:
        # Only remove files we created and can still identify; keep changed files for manual recovery.
        remaining = {}
        for rel in created:
            try:
                target = safe_target(repo, rel)
                if target.is_file() and digest(target.read_bytes()) == manifest[rel]['sha256']:
                    target.unlink()
                elif target.exists():
                    remaining[rel] = manifest[rel]
            except (OSError, ValueError):
                remaining[rel] = manifest[rel]
        with store.conn:
            store.conn.execute('UPDATE deployments SET status=?,manifest=? WHERE id=?',('failed' if remaining else 'rolled_back',json.dumps(remaining),op))
        raise
    return list(files), [], op, created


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
        if not target.is_file() or digest(target.read_bytes()) != info['sha256']:
            raise ValueError(f'rollback conflict: {rel}')
    # Refuse committed/staged files: do not undo version-controlled changes.
    import subprocess
    for rel in manifest:
        proc = subprocess.run(['git','ls-files','--error-unmatch','--',rel],cwd=repo,capture_output=True)
        if proc.returncode == 0:
            raise ValueError(f'rollback conflict: tracked file {rel}; use git')
        if proc.returncode != 1:
            raise ValueError('cannot verify git index')
    with store.conn:
        store.conn.execute("UPDATE deployments SET status='undoing' WHERE id=?",(op,))
    for rel in manifest:
        target = safe_target(repo, rel)
        if not target.is_file() or digest(target.read_bytes()) != manifest[rel]['sha256']:
            raise ValueError(f'rollback interrupted: {rel}; inspect history')
        target.unlink()
    with store.conn:
        store.conn.execute("UPDATE deployments SET status='rolled_back' WHERE id=?",(op,))
        for owner in {tuple(info['proposal']) for info in manifest.values()}:
            store.conn.execute("UPDATE proposals SET deploy_status='rolled_back' WHERE repo=? AND fingerprint=? AND revision=? AND deploy_status='applied'", (str(repo),*owner))
    return list(manifest)
