"""Project-local observations. Never put free-form historical text in prompts."""
import json
import re

from .language import local
from . import insights
from .examples import candidates, improved, intact, trend
from .lifecycle import history, revision
from .pipeline import rejected_signals
from .service import ReadService

DIMENSIONS = {'context', 'cost', 'verification', 'tools', 'hitl', 'safety', 'observability'}


def _basis(p):
    return dict(signals=[s for s in p.evidence if re.fullmatch(r's-[0-9a-f]{8,}', s)],
                dimensions=sorted(DIMENSIONS.intersection(p.dimensions)))


def observations(repo, store, cfg):
    """Refresh the latest equal-window measurement; retain earlier snapshots."""
    ops = history(store, repo)['deployments']
    if not ops:
        return []
    key = 'observations:' + str(repo)
    saved = store.get_meta(key, '{}')
    records = json.loads(saved)
    service = ReadService(repo)
    try:
        proposals = service._proposals(cfg)
    except (ValueError, OSError):
        return []  # A broken proposal file must not block analysis or feed stale hints.
    current = {p.fingerprint(): p for p in proposals}
    latest = ops[0]
    if latest['status'] == 'applied' and latest['id'] not in records:
        for p, _, op, owner in candidates(service, store, cfg, [latest], proposals):
            if all(e['proposal'] == owner for e in op['manifest'].values()):
                records[op['id']] = _basis(p)
    states = {r['fingerprint']: r for r in store.proposals(str(repo))}
    vetoes = rejected_signals(store, repo)
    if not records:
        return []
    retained = {}
    results = []
    for op in ops:
        item = records.get(op['id'])
        manifest = op['manifest']
        if not item or op['status'] != 'applied' or not manifest:
            continue
        owner = next(iter(manifest.values()))['proposal']
        fp, rev = owner
        row = states.get(fp)
        if (not row or row['kind'] not in ('instruction', 'skill', 'prompt')
                or row['revision'] != rev or row['review_status'] != 'accepted'
                or row['deploy_status'] != 'applied' or vetoes.intersection(item['signals'])
                or (fp in current and revision(current[fp], cfg) != rev)):
            continue
        try:
            if not all(intact(repo, rel, entry, owner) for rel, entry in manifest.items()):
                continue
        except (ValueError, OSError):
            continue
        if op is latest:
            measurement = insights.measurements(store, repo, cfg, ops)
            item.pop('rates', None)
            if improved(measurement):
                item['rates'] = measurement
        if 'rates' in item:
            results.append(dict(item, kind=row['kind'], id=row['id']))
        if op is latest or 'rates' in item:
            retained[op['id']] = item
        if len(retained) >= 50:
            break
    encoded = json.dumps(retained, sort_keys=True)
    if encoded != saved:
        store.set_meta(key, encoded)
    return results


def hints_for(signals, records, cfg=None):
    hints = {}
    for sig in signals:
        exact = next((r for r in records if sig.id in r['signals']), None)
        related = exact or next((r for r in records if set(sig.dimensions).intersection(r['dimensions'])), None)
        if related:
            scope = local(cfg, '同じシグナル', 'Same signal') if exact else local(cfg, '共通の観点', 'Shared dimension')
            hints[sig.id] = (local(
                cfg,
                '{0}で適用済みの {1}（{2}） · {3}。因果関係は未確認。既存ルールとの重複を避ける。',
                '{0} · Previously applied {1} ({2}) · {3}. Causality is unconfirmed. Avoid duplicating existing rules.',
            ).format(scope, related['kind'], related['id'], trend(related['rates'], cfg)))
    return hints
