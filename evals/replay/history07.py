"""history-07. The history-06 tasks, prompts, model and settings, unchanged, on new sessions scored with the
independently reviewed rubric (checks07). Only the grader and the number of repeats differ from history-06.

  plan        print the plan and the digests it would freeze (no network, no model)
  freeze      write history-07.json once, before any inference
  auto NAME   live: the car domain, one fresh Claude Code session per scheduled cell (consumes quota)
  notes NAME  live: the notes domain
  blind NAME  export every response with an undecided check, without its arm or repeat, for a reviewer
  report NAME score saved responses with checks07 (primary) and checks06 (grader comparison), write evidence.json

Every step first rebuilds the plan from code, sources, fixtures and the rubric and stops unless it equals
history-07.json. Needs the history-06 sources (make domains-fetch). Never executes upstream or generated code."""
import argparse
import hashlib
import json
import random
from pathlib import Path

import agent
import checks06
import checks07
import history06
import inputs06
from inputs06 import CACHE
from tsumugi import preflight

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PLAN = HERE / 'history-07.json'
FIXTURES = HERE / 'history-07-fixtures.json'
RUBRIC = ROOT / 'docs' / 'history-07-rubric.md'
REPEATS = 3
SEED = 20261223
FROZEN = [Path(checks07.__file__), Path(checks06.__file__), Path(inputs06.__file__), FIXTURES, RUBRIC,
          Path(__file__), Path(history06.__file__), Path(agent.__file__), Path(preflight.__file__), inputs06.PINS,
          history06.PLAN]
PRIMARY = dict(widget=['retired', 'migrated', 'title', 'behaviour'], car=list(checks07.KEYS['car']),
               hash=list(checks07.KEYS['hash']), markdown=list(checks07.KEYS['markdown']))
OUTCOME = {
    'decided': '2026-12-23, by the maintainer, before any history-07 inference.',
    'primary': 'A response passes when every primary check of its task is True. None counts as not passed. '
               'Invalid responses are scored; nothing is dropped.',
    'none': 'Secondary: a reviewer who cannot see the arm or repeat resolves each None check from the exported '
            'response (blind step). Resolved counts are reported next to, never instead of, the automatic ones.',
    'separate': 'syntax and each validity check are reported separately, over all responses and over valid responses.',
    'criterion': 'Per task: matched has more primary passes than generic, no check or validity count is lower than '
                 'generic, and the domain control is not lower. The none arm is reported separately.',
    'graders': 'checks06 scores of the same responses are reported for comparison of the graders, not as a result.',
}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def schedule(cases):
    cells = []
    for repeat in range(1, REPEATS + 1):
        for i, case in enumerate(cases):
            order = history06.ARMS[i:] + history06.ARMS[:i]
            for arm in order if repeat % 2 else reversed(order):
                cells.append([repeat, case, arm])
    return cells


def plan():
    frozen06 = json.loads(history06.PLAN.read_text())
    fixtures = json.loads(FIXTURES.read_text())['fixtures']
    if any(checks07.grade(f['case'], f['answer']) != f['expected'] for f in fixtures):
        raise ValueError('A rubric fixture no longer scores as expected')
    cases = {}
    for domain, names in history06.DOMAINS.items():
        for case in names:
            requests = {arm: agent.digest(history06.prompt(domain, case, arm)) for arm in history06.ARMS}
            if requests != frozen06['cases'][case]['requests']:
                raise ValueError('history-06 prompts no longer reproduce; use the revision that froze history-07')
            references = {role: checks07.grade(case, checks06.render(case, role)) for role in ('parent', 'target')}
            if not references['target']['valid'] or not all(references['target']['checks'].values()) \
                    or all(references['parent']['checks'].values()):
                raise ValueError(f'Reference mismatch in {case}')
            cases[case] = dict(domain=domain, task=history06.TASKS[case], requests=requests, primary=PRIMARY[case],
                               references=references)
    return dict(run='history-07', model=history06.MODEL, budget=agent.BUDGET_USD, timeout=history06.TIMEOUT,
                repeats=REPEATS, arms=history06.ARMS, seed=SEED, outcome=OUTCOME,
                hashes={str(p.relative_to(ROOT)): sha(p) for p in FROZEN},
                schedule={domain: schedule(names) for domain, names in history06.DOMAINS.items()}, cases=cases)


def frozen():
    data = json.loads(PLAN.read_text())
    current = json.loads(json.dumps(plan()))
    changed = sorted(k for k in set(data) | set(current) if data.get(k) != current.get(k))
    if changed:
        raise ValueError(f'history-07 inputs changed since freezing: {", ".join(changed)}. Use a new run.')
    return data


def freeze():
    with PLAN.open('x') as output:
        output.write(json.dumps(plan(), indent=2, ensure_ascii=False) + '\n')


def collect(sessions, live=None, ask=None):
    """Run the live cells of one domain, then return every saved trial with its answer, after provenance checks."""
    data = frozen()
    if live:
        (sessions / live).mkdir(parents=True)
    trials = []
    for domain, cells in data['schedule'].items():
        if live and domain != live:
            continue
        for repeat, case, arm in cells:
            path = sessions / domain / f'{case}-{arm}-{repeat}.json'
            if live:
                print(domain, repeat, case, arm, flush=True)
                result = (ask or agent.ask)(history06.prompt(domain, case, arm), data['model'], data['timeout'])
                path.write_text(json.dumps(dict(result, repeat=repeat, case=case, arm=arm)))
            row = json.loads(path.read_text())
            if ([row['repeat'], row['case'], row['arm']] != [repeat, case, arm]
                    or row['request'] != data['cases'][case]['requests'][arm]
                    or agent.digest(row['answer']) != row['response'] or data['model'] not in row['models']):
                raise ValueError('Trial provenance mismatch')
            trials.append(row)
    return data, trials


def blind(folder):
    """Responses with any None check, shuffled, without arm or repeat, plus an empty label sheet."""
    data, trials = collect(folder)
    items = []
    for row in trials:
        graded = checks07.grade(row['case'], row['answer'])
        undecided = [k for k, v in graded['checks'].items() if v is None]
        if undecided:
            items.append(dict(id=row['response'][:12], case=row['case'], undecided=undecided,
                              task=data['cases'][row['case']]['task'], answer=row['answer']))
    random.Random(SEED).shuffle(items)
    (folder / 'blind.json').write_text(json.dumps(items, indent=2, ensure_ascii=False) + '\n')
    labels = {i['id']: dict(dict.fromkeys(i['undecided']), note='') for i in items}
    (folder / 'blind-labels.json').write_text(json.dumps(labels, indent=2) + '\n')
    return items


def resolved(row, checks, labels):
    """Checks with each None replaced by the blind reviewer's label, or None if a label is missing."""
    label = labels.get(row['response'][:12], {})
    out = {}
    for key, value in checks.items():
        if value is None:
            value = label.get(key)
            if value not in (True, False) or not label.get('note', '').strip():
                return None
        out[key] = value
    return out


def summarise(data, scored):
    summary = {}
    for case, spec in data['cases'].items():
        summary[case] = {}
        for arm in data['arms']:
            rows = [r for r in scored if r['case'] == case and r['arm'] == arm]
            valid = [r for r in rows if r['valid']]
            count = lambda group, key: sum(all(r['checks'][k] is True for k in spec['primary']) for r in group) \
                if key == 'primary' else sum(r['checks'][key] is True for r in group)
            summary[case][arm] = dict(
                n=len(rows), valid=len(valid),
                primary=count(rows, 'primary'), primary_valid=count(valid, 'primary'),
                checks={k: dict(true=sum(r['checks'][k] is True for r in rows), false=sum(r['checks'][k] is False for r in rows),
                                none=sum(r['checks'][k] is None for r in rows)) for k in checks07.KEYS[case]},
                validity={k: sum(r['validity'][k] for r in rows) for k in rows[0]['validity']} if rows else {},
                resolved=(sum(all(r['resolved'][k] for k in spec['primary']) for r in rows)
                          if rows and all(r['resolved'] is not None for r in rows) else None),
                checks06=dict(structural=sum(all(v for k, v in r['checks06'].items() if k != 'format') for r in rows),
                              format=sum(r['checks06']['format'] for r in rows)))
    return summary


def verdicts(data, summary):
    out = {}
    for domain, cases in history06.DOMAINS.items():
        task, control = cases
        g, m = summary[task]['generic'], summary[task]['matched']
        losses = [k for k in m['checks'] if m['checks'][k]['true'] < g['checks'][k]['true']]
        losses += [f'validity/{k}' for k in m['validity'] if m['validity'][k] < g['validity'][k]]
        control_lower = summary[control]['matched']['primary'] < summary[control]['generic']['primary']
        out[domain] = dict(improved=m['primary'] > g['primary'] and not losses and not control_lower,
                           losses=losses, control_lower=control_lower)
    return out


def report(folder):
    data, trials = collect(folder)
    labels_path = folder / 'blind-labels.json'
    labels = json.loads(labels_path.read_text()) if labels_path.exists() else {}
    scored = []
    for row in trials:
        graded = checks07.grade(row['case'], row['answer'])
        scored.append(dict({k: v for k, v in row.items() if k != 'answer'}, valid=graded['valid'],
                           validity=graded['validity'], checks=graded['checks'],
                           resolved=resolved(row, graded['checks'], labels),
                           checks06=checks06.grade(row['case'], row['answer'])))
    summary = summarise(data, scored)
    evidence = dict(plan=agent.digest(PLAN.read_text()), summary=summary, verdicts=verdicts(data, summary), trials=scored)
    (folder / 'evidence.json').write_text(json.dumps(evidence, indent=2) + '\n')
    return evidence


def show():
    data = plan()
    print(f"history-07: {data['model']}, ${data['budget']} and {data['timeout']} s per session, {data['repeats']} repeats")
    for domain, cells in data['schedule'].items():
        print(f'  {domain}: {len(cells)} sessions, cap ${len(cells) * float(data["budget"]):.2f}')
    for case, spec in data['cases'].items():
        print(f"  {case:9} primary: {', '.join(spec['primary'])}")
    print('  Prompts are history-06\'s, unchanged. Freezes:', ', '.join(data['hashes']))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['plan', 'freeze', 'auto', 'notes', 'blind', 'report'])
    parser.add_argument('name', nargs='?')
    args = parser.parse_args()
    if args.action == 'plan':
        show()
    elif args.action == 'freeze':
        freeze()
    elif not (args.name and args.name.isidentifier()):
        parser.error('Supply a new run identifier')
    elif args.action in ('auto', 'notes'):
        collect(CACHE.parent / args.name, args.action)
    elif args.action == 'blind':
        blind(CACHE.parent / args.name)
    else:
        print(json.dumps(report(CACHE.parent / args.name)['verdicts'], indent=2))
