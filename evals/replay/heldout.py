"""history-02: does guidance frozen from history-01 carry over to unseen upstream changes?

Three conditions on the same task, model and parent excerpts: no guidance, the reviewer's comments as
written, and the tsumugi draft history-01 actually sent. One transfer case where the guidance is partly
aligned with and partly contradicted by the upstream change, and one unrelated control.

  plan            print the frozen schedule, digests and budget (no network, no model)
  freeze          write history-02.json once, before any attempt
  run NAME        live: one fresh Claude Code session per scheduled cell (consumes quota)
  report NAME     rescore saved answers with the frozen grader, write evidence.json

Every step first rebuilds the plan from code, pinned sources and the published history-01 rule, and
stops unless it equals history-02.json. A changed task, grader, guidance or source needs a new run."""
import argparse
import json
from pathlib import Path

import agent
from agent import compose, digest
from heldout_checks import CHECK, RELATION, reference
from sources import CACHE, SOURCES, read

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FIXTURE = HERE / 'history-02.json'
RESULTS = CACHE.parent
RUN = 'history-02'
FROZEN = '2026-12-23'
MODEL = 'sonnet'
TRIALS = 3
CONDITIONS = ('none', 'review', 'tsumugi')
TIMEOUT = 240  # seconds per CLI session; history-01 keeps agent.TIMEOUT
# Changes made after freezing, with the reason. Only before any answer is scored.
AMENDMENTS = [
    '2026-12-23: timeout_seconds 90 -> 240. Run heldout01 stopped at session 3 of 18 when the CLI hit 90 s; '
    'session 2 had taken 84 s. Answers return every excerpt, so they are longer than in history-01. '
    'heldout01 was not scored and its two answers are not used.',
    '2026-12-23: grader v2. Review of heldout02 found that listener_presence accepted only '
    'Objects.equals(a == null, b == null), and failed the equivalent (a == null) == (b == null) that 8 of 9 '
    'equality answers used. The check now accepts both forms. All conditions were rescored; the v1 scores are '
    'kept next to the v2 scores.',
]
GRADER_V1 = 'd65aea66652f72e1a225c7ba40cc004e5f1ab0608ce235e76052d79c7f222d60'

CASES = {
    'media_row': dict(
        role='transfer',
        task=('Media apps should also be able to show the MEDIA_PLAYBACK standard action as a row end action, '
              'where a click listener is optional. Expose it as a standard Action constant like the other standard '
              'actions instead of the builder factory, and update the checks in build(). '
              'Return every excerpt after your change, in the same order, separated by lines containing only ..., '
              'no imports. Leave out code you remove.'),
        spans=[(151, 154), (190, 199), (224, 224), (399, 404), (575, 588)]),
    'equality': dict(
        role='control',
        task=('Fix Action.equals and hashCode so that actions with a different icon, background color or flags are '
              'not equal, and equal actions always have equal hash codes. Keep comparing only whether a click '
              'listener is present. Return only the updated methods, no imports.'),
        spans=[(235, 243), (372, 395)]),
}


def guidance():
    """The tsumugi draft sent in history-01's last car phase, and the same comments without the draft."""
    published = json.loads((ROOT / 'docs' / 'history-evidence.json').read_text())
    rules = {t['rule'] for t in published['car']['trials'] if t['phase'] == 'refine'}
    if len(rules) != 1:
        raise ValueError('history-01 has no single refined car rule')
    draft = rules.pop()
    comments = [line[2:] for line in draft.splitlines() if line.startswith('- ') and not line.startswith('- 「')]
    return {'none': '', 'review': '\n'.join('- ' + c for c in comments), 'tsumugi': draft}


def schedule():
    """Every trial runs each case once per condition; the order rotates so each condition takes each place."""
    cells = []
    for trial in range(1, TRIALS + 1):
        shift = (trial - 1) % len(CONDITIONS)
        for case in CASES:
            for condition in CONDITIONS[shift:] + CONDITIONS[:shift]:
                cells.append([case, condition, trial])
    return cells


def prompt(case, condition, text=None):
    spec = CASES[case]
    return compose(spec['task'], read(case, 0), spec['spans'], (text or guidance())[condition])


def plan():
    """Everything a result depends on. Needs the pinned sources in evals/results/sources."""
    text = guidance()
    pins = json.loads((HERE / 'pins.json').read_text())
    return {
        'run': RUN, 'frozen': FROZEN,
        'question': ('Does guidance from repeated history-01 reviews help on an unseen change in the same project, '
                     'and does it hurt where the upstream contract changed or where it does not apply?'),
        'model': MODEL, 'budget_usd_per_session': agent.BUDGET_USD, 'timeout_seconds': TIMEOUT,
        'amendments': AMENDMENTS,
        'trials': TRIALS, 'conditions': list(CONDITIONS), 'schedule': schedule(),
        'guidance': text, 'guidance_source': 'docs/history-evidence.json: car, phase refine, rule',
        'grader_sha256': digest((HERE / 'heldout_checks.py').read_text()),
        'cases': {case: dict(spec, source=list(SOURCES[case]),
                             sha256=[pins[SOURCES[case][2]], pins[SOURCES[case][3]]],
                             relation=RELATION[case], parent=reference(case, 0), target=reference(case, 1),
                             requests={c: digest(prompt(case, c, text)) for c in CONDITIONS})
                  for case, spec in CASES.items()},
    }


def _jsonable(value):
    return json.loads(json.dumps(value))


def frozen():
    """The fixture, after checking that code, guidance, grader and sources still produce it."""
    fixture = json.loads(FIXTURE.read_text())
    current = _jsonable(plan())
    changed = sorted(k for k in set(fixture) | set(current) if fixture.get(k) != current.get(k))
    if changed:
        raise ValueError(f'history-02 inputs changed since freezing: {", ".join(changed)}. Use a new run.')
    return fixture


def freeze():
    if FIXTURE.exists():
        raise FileExistsError(f'{FIXTURE.name} is frozen. Never rewrite it; start a new run instead.')
    FIXTURE.write_text(json.dumps(plan(), indent=2, ensure_ascii=False) + '\n')


def run(name, ask=None):
    ask = ask or agent.ask
    fixture = frozen()
    folder = RESULTS / name
    folder.mkdir(parents=True)  # a new folder per run: never mix attempts
    for position, (case, condition, trial) in enumerate(fixture['schedule'], 1):
        request = prompt(case, condition, fixture['guidance'])
        if digest(request) != fixture['cases'][case]['requests'][condition]:
            raise ValueError('Request changed')
        dest = folder / f'{case}-{condition}-{trial}.json'
        print(f'{position}/{len(fixture["schedule"])} {dest.name}', flush=True)
        result = ask(request, fixture['model'], timeout=fixture['timeout_seconds'])
        dest.write_text(json.dumps(dict(result, case=case, condition=condition, trial=trial, position=position,
                                        model=fixture['model'], run=fixture['run']), indent=2))


def primary(models, alias):
    """The models a trial reports, minus helpers the CLI may call on the side."""
    return sorted(m for m in models if alias in m)


def compare(base, other):
    """Per check, never a total: a single lower check is a regression."""
    if any(other[k] < base[k] for k in base):
        return 'regression'
    return 'improved' if other != base else 'unchanged'


def score(name):
    fixture = frozen()
    folder = RESULTS / name
    trials, missing = [], []
    for case, condition, trial in fixture['schedule']:
        path = folder / f'{case}-{condition}-{trial}.json'
        if not path.exists():
            missing.append(path.name)
            continue
        row = json.loads(path.read_text())
        if (row['request'] != fixture['cases'][case]['requests'][condition] or row['response'] != digest(row['answer'])
                or (row['case'], row['condition'], row['trial']) != (case, condition, trial)):
            raise ValueError(f'Trial provenance mismatch: {path.name}')
        trials.append(dict({k: v for k, v in row.items() if k != 'answer'}, checks=CHECK[case](row['answer'])))
    if missing:
        raise ValueError(f'Incomplete run, {len(missing)} missing: {", ".join(missing[:3])}')
    models = {tuple(primary(t['models'], fixture['model'])) for t in trials}
    if len(models) != 1 or not next(iter(models)):
        raise ValueError(f'Model changed or unknown between trials: {sorted(models)}')
    summary = {}
    for case, spec in fixture['cases'].items():
        counts = {c: {k: sum(t['checks'][k] for t in trials if t['case'] == case and t['condition'] == c)
                      for k in spec['relation']} for c in fixture['conditions']}
        summary[case] = dict(counts=counts, versus_none={c: compare(counts['none'], counts[c])
                                                         for c in fixture['conditions'] if c != 'none'})
    return dict(run=fixture['run'], grader_sha256=fixture['grader_sha256'], models=list(next(iter(models))),
                cost_usd=round(sum(t.get('cost') or 0 for t in trials), 4), summary=summary, trials=trials)


def report(name):
    evidence = score(name)
    (RESULTS / name / 'evidence.json').write_text(json.dumps(evidence, indent=2) + '\n')
    fixture = json.loads(FIXTURE.read_text())
    for case, result in evidence['summary'].items():
        relation = fixture['cases'][case]['relation']
        print(f'{case} ({fixture["cases"][case]["role"]}), of {fixture["trials"]} per cell')
        print('  ' + 'check'.ljust(20) + 'guidance'.ljust(10) + ''.join(c.ljust(9) for c in fixture['conditions']))
        for check, says in relation.items():
            print('  ' + check.ljust(20) + says.ljust(10)
                  + ''.join(str(result['counts'][c][check]).ljust(9) for c in fixture['conditions']))
        print('  versus none: ' + ', '.join(f'{c} {v}' for c, v in result['versus_none'].items()))
    print(f'models {", ".join(evidence["models"])} · reported cost USD {evidence["cost_usd"]}')


def show():
    fixture = frozen()
    cells = fixture['schedule']
    print(f'{fixture["run"]} frozen {fixture["frozen"]} · model {fixture["model"]} · {len(cells)} sessions · '
          f'at most USD {float(fixture["budget_usd_per_session"]) * len(cells):.2f} by CLI budget settings')
    for case, spec in fixture['cases'].items():
        print(f'{case} ({spec["role"]}) {spec["source"][0]}@{spec["source"][3][:12]} parent {spec["source"][2][:12]}')
        for condition, request in spec['requests'].items():
            print(f'  {condition:8} request {request[:16]}')
    print('order:', ' '.join(f'{c[0][:5]}/{c[1]}' for c in cells[:len(CASES) * len(CONDITIONS)]), '…')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('step', choices=['plan', 'freeze', 'run', 'report'])
    parser.add_argument('name', nargs='?')
    args = parser.parse_args()
    if args.step in ('run', 'report') and not (args.name and args.name.replace('-', '_').isidentifier()):
        parser.error('Give a new run name, e.g. heldout01')
    {'plan': show, 'freeze': freeze}.get(args.step, lambda: None)()
    if args.step == 'run':
        run(args.name)
    elif args.step == 'report':
        report(args.name)


if __name__ == '__main__':
    main()
