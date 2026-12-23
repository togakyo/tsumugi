"""Two independent attempts, repeated review signals only, then two fresh attempts."""
import argparse
import copy
import json
from pathlib import Path

from agent import TASKS, digest, prompt, run
from checks import CHECK, reference
from sources import CACHE, SOURCES
from tsumugi.config import DEFAULTS
from tsumugi.distill import distill
from tsumugi.render import render
from tsumugi.signals import extract_signals

# Reviewer-authored contracts, not inferred from hidden source by tsumugi.
REVIEWS = {
    'car': {
        'factory': 'Always use the create<Name>ActionBuilder naming pattern and wrap the typed Action in Builder',
        'listener': 'Media playback actions must reject missing click delegates because they open playback',
        'appearance': 'Media playback actions must reject custom icons and nonempty titles',
        'permission': 'Always declare MEDIA_TEMPLATES permission on both media action constants and factories',
    },
    'http': {'redirection': 'Always use the HTTP category noun redirection for the public three hundred series predicate'},
    'slug': {},
}


def load(folder, case, phase, rule=''):
    rows = []
    for i in (1, 2):
        row = json.loads((folder / f'{case}-{phase}-{i}.json').read_text())
        if (row['request'] != digest(prompt(case, rule)) or row['response'] != digest(row['answer'])
                or row['case'] != case or row['phase'] != phase or row['rule'] != rule):
            raise ValueError('Trial provenance mismatch')
        rows.append(dict(row, checks=CHECK[case](row['answer'])))
    return rows


def feedback(case, rows, reviews=None):
    reviews = REVIEWS[case] if reviews is None else reviews
    events = [dict(session_id=f'{case}-{i}', ts=1700000000+i, event='review_comment', text=comment)
              for i, row in enumerate(rows) for key, comment in reviews.items()
              if not row['checks'][key]]
    cfg = copy.deepcopy(DEFAULTS)
    cfg['general']['language'] = 'en'
    cfg['outputs']['agents'] = ['claude']
    signals, _ = extract_signals(events, cfg)
    proposals, _ = distill([s for s in signals if s.kind == 'review_feedback' and len(s.sessions) >= 2],
                           cfg, None, None)
    return '\n'.join(next(iter(render(p, cfg, '2026-01-01').values())) for p in proposals)


def refine(case, rows):
    # Follow-up review of a repeat failure. Only specify constraints verified
    # against the parent API. Never send the upstream implementation.
    if case != 'car' or not rows:
        return ''
    return feedback(case, rows, {
        'factory': 'The factory must take no arguments and use the existing Builder(Action) constructor because Builder has no setType method'
    })


def verdict(old, new):
    if any(new[k] < old[k] for k in old):
        return 'regression'
    return 'improved' if new != old else 'unchanged'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('phase', choices=['base', 'review', 'retry', 'refine', 'report'])
    parser.add_argument('name')
    args = parser.parse_args()
    if not args.name.replace('-', '_').isidentifier():
        parser.error('Use a new identifier for each run')
    folder = CACHE.parent / args.name
    if args.phase == 'base':
        folder.mkdir()
    evidence = {}
    for case in TASKS:
        oracle = reference(case)
        if args.phase == 'base':
            run(folder, case, 'base')
            continue
        before = load(folder, case, 'base')
        rule = feedback(case, before)
        if args.phase == 'review':
            print(case, rule or 'No repeated mapped issues')
            continue
        if args.phase == 'retry' and rule:
            run(folder, case, 'retry', rule)
        after = load(folder, case, 'retry', rule) if rule else []
        extra = refine(case, after)
        combined = rule + '\n' + extra
        if args.phase == 'refine' and extra:
            run(folder, case, 'refine', combined)
        final = []
        if extra and (folder / f'{case}-refine-1.json').exists():
            final = load(folder, case, 'refine', combined)

        def counts(rows):
            return {k: sum(r['checks'][k] for r in rows) for k in oracle}
        old, new = counts(before), counts(after)
        if not after:
            status = 'no-feedback' if all(n == 2 for n in old.values()) else 'review-unmapped'
        else:
            status = verdict(old, new)
        refinement = verdict(new, counts(final)) if final else None
        print(case, old, new if after else '-', status)
        if final:
            print(case, 'refined', counts(final), refinement)
        if len({r['model'] for r in before+after+final}) != 1:
            raise ValueError('Model changed between trials')
        evidence[case] = dict(source=SOURCES[case], reference=oracle, status=status, refinement=refinement,
                              trials=[{k: v for k, v in r.items() if k != 'answer'} for r in before+after+final])
    if args.phase in ('retry', 'refine', 'report'):
        (folder / 'evidence.json').write_text(json.dumps(evidence, indent=2) + '\n')


if __name__ == '__main__':
    main()
