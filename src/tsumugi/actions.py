"""Explicit local dashboard actions using the CLI's revision and deployment journal."""
from . import blocks, decisions
from .lifecycle import sync, undo, write_batch
from .render import render
from .pipeline import rejected_signals
from .policy import safe_target
from .service import _signals
from .insights import rule_index


def perform(service, action, pid, revision):
    repo = service.repo
    with service.snapshot() as (store, cfg):
        if action == 'undo':
            return {'removed': undo(store, repo, pid)}
        if action == 'restore':
            return {'restored': decisions.restore(store, repo, pid, service._proposals(cfg))['id']}
        if action == 'snooze' or action.startswith('reject:'):
            return _decide(service, store, cfg, action, pid, revision)
        if action not in ('accept', 'revoke', 'apply'):
            raise ValueError('unknown action')
        p = next((p for p in service._proposals(cfg) if p.id == pid), None)
        if p is None or p.kind not in ('instruction', 'skill', 'prompt'):
            raise ValueError('unsupported proposal')
        row = service._row(store, cfg, p, rejected_signals(store, repo), _signals(repo), rule_index(repo))
        if revision != row['revision'] or row['vetoed'] or row['policy_issue']:
            raise ValueError('stale proposal')
        required = 'pending' if action == 'accept' else 'accepted'
        if row['review_status'] != required:
            raise ValueError('review state changed')
        if action == 'revoke':
            store.set_status_by_id(p.fingerprint(), 'pending', str(repo))
            return {'status': 'pending'}
        files = render(p, cfg)
        if not files or row['existing'] or row['deploy_status'] == 'applied':
            raise ValueError('no new target')
        for rel in files:
            if rel == cfg['outputs']['report_path'] or (not blocks.is_block(rel) and safe_target(repo, rel).exists()):
                raise ValueError('conflict')
        if action == 'accept':
            sync(store, repo, p, cfg)
            store.set_status_by_id(p.fingerprint(), 'accepted', str(repo))
            return {'status': 'accepted'}
        owners = {rel: (p.fingerprint(), revision) for rel in files}
        _, skipped, op, created = write_batch(store, repo, files, owners)
        if skipped or not created:
            raise ValueError('write conflict')
        store.upsert_proposal(p.fingerprint(), p.id, str(repo), p.kind, p.title, 'applied')
        from .recurrence import remember
        remember(store, repo, op, [p])
        return {'deployment': op}


def _decide(service, store, cfg, action, pid, revision):
    """Snooze or reject with a reason. Any kind can be declined, including hooks, workflows and findings."""
    repo = service.repo
    p = next((p for p in service._proposals(cfg) if p.id == pid), None)
    if p is None:
        raise ValueError('unknown proposal')
    row = service._row(store, cfg, p, rejected_signals(store, repo), _signals(repo), rule_index(repo),
                       decisions.snoozes(store, repo))
    if (revision != row['revision'] or row['vetoed'] or row['deploy_status'] == 'applied'
            or row['review_status'] == 'rejected'):
        raise ValueError('stale proposal')
    if action == 'snooze':
        if row['review_status'] != 'pending' or row['snoozed_until']:
            raise ValueError('only a pending proposal can be snoozed')
        return {'snoozed_until': decisions.snooze(store, repo, p, cfg, 14)['until']}
    reason = action.split(':', 1)[1]
    if reason not in decisions.REASONS:
        raise ValueError('unknown reason')
    decisions.reject(store, repo, p, cfg, reason)
    return {'status': 'rejected'}
