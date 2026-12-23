"""History-05. Move one output sentence in history-04's unchanged control."""
import argparse
import json
from pathlib import Path

import agent
import history04 as prior

PLAN = prior.HERE / 'history-05.json'
FORMAT = 'Output code only, without markdown.'
MODEL = 'claude-sonnet-4-6'
ORDER = ['early', 'last', 'last', 'early'] * 3


def prompts():
    previous = json.loads(prior.PLAN.read_text())
    original = prior.prompt('control', 'draft')
    for arm in ('matched', 'draft'):
        if agent.digest(original) != previous['cases']['control']['requests'][arm]:
            raise ValueError('Control changed')
    if original.count(FORMAT + ' No tools.') != 1:
        raise ValueError('Unexpected instruction')
    return dict(early=original, last=original.replace(FORMAT + ' No tools.', 'No tools.') + '\n' + FORMAT)


def plan():
    target = prior.source('control', 'target')
    if not all(prior.grade('control', target).values()) or prior.grade('control', '```python\n'+target+'\n```')['code_only']:
        raise ValueError('Grader drift')
    return dict(model=MODEL, budget=agent.BUDGET_USD, timeout=prior.TIMEOUT, order=ORDER,
                requests={arm: agent.digest(text) for arm, text in prompts().items()},
                hashes={p.name: agent.digest(p.read_text()) for p in
                        (Path(__file__), Path(agent.__file__), Path(prior.__file__), prior.PLAN,
                         prior.HERE / 'history-04-sources.json')},
                rule='More code_only passes with no loss on change or preserved. Report each count and pair.')


def run(folder, live=False):
    frozen = json.loads(PLAN.read_text())
    if frozen != plan():
        raise ValueError('Plan mismatch')
    requests = prompts()
    if live:
        folder.mkdir(parents=True)
    rows = []
    for i, arm in enumerate(ORDER, 1):
        path = folder / f'{i:02}.json'
        if live:
            print(i, arm, flush=True)
            row = agent.ask(requests[arm], MODEL, prior.TIMEOUT)
            path.write_text(json.dumps(dict(row, arm=arm, trial=i)))
        row = json.loads(path.read_text())
        answer = row.pop('answer')
        if (row['trial'] != i or row['arm'] != arm or row['request'] != frozen['requests'][arm]
                or MODEL not in row['models'] or row['response'] != agent.digest(answer)):
            raise ValueError('Trial mismatch')
        rows.append(dict(row, checks=prior.grade('control', answer)))
    public = dict(plan=agent.digest(PLAN.read_text()), trials=rows)
    (folder / 'evidence.json').write_text(json.dumps(public, indent=2) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('phase', choices=['freeze', 'run', 'report'])
    parser.add_argument('name', nargs='?')
    args = parser.parse_args()
    if args.phase == 'freeze':
        data = plan()
        with PLAN.open('x') as f:
            f.write(json.dumps(data, indent=2) + '\n')
    elif args.name and args.name.isidentifier():
        run(prior.CACHE.parent / args.name, args.phase == 'run')
    else:
        parser.error('Supply a new run identifier')
