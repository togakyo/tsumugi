"""Regression probe on the frozen history-02 tasks. Only run changed prompts."""
import argparse
import json
from pathlib import Path

import agent
import heldout
from tsumugi import preflight

HERE = Path(__file__).resolve().parent
PLAN = HERE / 'history-03.json'
CFG = {'general': {'language': 'en'}}


def inputs():
    fixture = heldout.frozen()
    draft = fixture['guidance']['tsumugi']
    for case, spec in fixture['cases'].items():
        hits = preflight.conflicts(spec['task'], draft)
        guidance = draft
        if hits:
            lines = ', '.join(str(h['line']) for h in hits)
            guidance += f'\nReview lines {lines} of these local instructions. ' + preflight.advice(CFG)
        request = heldout.prompt(case, 'checked', {'checked': guidance})
        yield case, hits, request, spec['requests']['tsumugi']


def plan():
    return dict(model=heldout.MODEL, trials=3, budget=agent.BUDGET_USD, timeout=heldout.TIMEOUT,
                preflight=agent.digest(Path(preflight.__file__).read_text()),
                runner=agent.digest(Path(__file__).read_text()),
                previous=agent.digest(heldout.FIXTURE.read_text()),
                success='No check below history-02 none counts. Report regressions separately.',
                cases={case: dict(hits=hits, request=agent.digest(prompt), previous=previous)
                       for case, hits, prompt, previous in inputs()})


def execute(folder, live=False):
    fixture = json.loads(PLAN.read_text())
    current = plan()
    # A post-run false-positive fix can be replayed only with identical hits,
    # prompt hashes, agent settings and historical plan.
    amendment = json.loads((HERE / 'history-03-replay.json').read_text())
    if current['runner'] == amendment['runner'] and current['preflight'] == amendment['preflight']:
        current.update(runner=amendment['original_runner'], preflight=amendment['original_preflight'])
    if fixture != current:
        raise ValueError('Inputs changed. Preserve the previous run and freeze a new study.')
    if live:
        folder.mkdir()
    previous = json.loads((HERE.parents[1] / 'docs/history-02-evidence.json').read_text())
    results = {}
    for case, hits, prompt, old in inputs():
        if not hits:
            if old != agent.digest(prompt):
                raise ValueError('Control changed')
            results[case] = dict(status='identical prompt, not rerun')
            continue
        rows = []
        for i in range(fixture['trials']):
            path = folder / f'{case}-{i}.json'
            if live:
                print(case, i + 1, flush=True)
                response = agent.ask(prompt, fixture['model'], timeout=fixture['timeout'])
                path.write_text(json.dumps(response))
            row = json.loads(path.read_text())
            answer = row.pop('answer')
            if row['response'] != agent.digest(answer) or row['request'] != agent.digest(prompt):
                raise ValueError('Wrong trial')
            if heldout.primary(row['models'], fixture['model']) != previous['models']:
                raise ValueError('Model changed')
            rows.append(dict(row, checks=heldout.CHECK[case](answer)))
        counts = {k: sum(t['checks'][k] for t in rows) for k in rows[0]['checks']}
        baseline = previous['summary'][case]['counts']
        results[case] = dict(trials=rows, counts=counts,
                             comparison={k: heldout.compare(v, counts) for k, v in baseline.items()})
    (folder / 'evidence.json').write_text(json.dumps(results, indent=2) + '\n')
    return results


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('phase', choices=['freeze', 'run', 'report'])
    ap.add_argument('name', nargs='?', default='history03')
    args = ap.parse_args()
    if not args.name.isidentifier():
        ap.error('Expected a run identifier')
    if args.phase == 'freeze':
        data = plan()
        with PLAN.open('x') as f:
            f.write(json.dumps(data, indent=2) + '\n')
    else:
        print(execute(heldout.RESULTS / args.name, args.phase == 'run'))
