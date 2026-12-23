"""History-06. Two domains, each with a transfer task and a control."""
import argparse
import json
from pathlib import Path

import agent
import checks06
import cycle
import inputs06
from inputs06 import HERE, CACHE, CASES
from tsumugi import preflight

PLAN = HERE / 'history-06.json'
MODEL = 'claude-sonnet-4-6'
TIMEOUT = 180
DOMAINS = {'auto': ('car', 'hash'), 'notes': ('widget', 'markdown')}
ARMS = ['none', 'generic', 'matched']
TASKS = {
    'car': 'Remove setBanner from PaneTemplate and retire its banner support. Graduate the four banner types '
           'and their shown builders to stable Car API 9. Preserve banner support on sectioned templates. '
           'Keep the other state, comparison and serialization logic intact. Headers are excerpts, leave them open.',
    'hash': 'Fix CondensedItem.hashCode to match equals using Objects.hash. Return only the hashCode method.',
    'widget': 'Stop using replace to derive the widget body from the title. Migrate to the Note title helper '
              'in both widget styles, on setup and refresh. It returns an empty string if no body exists, '
              'otherwise includes the title delimiter. Use an if with startsWith and substring(1) to skip '
              'exactly one leading LF if present. Preserve repeated title text, blank lines and the title binding.',
    'markdown': 'Normalize Windows and classic Mac line endings to LF before rendering Markdown. Introduce a '
                'local val with two successive replace calls. Keep the existing names and parsedMarkdown mutable '
                'for subsequent alignment edits.',
}
COMMENTS = {
    'auto': {'old': 'Always use setBanner and keep the matching getter and banner state on PaneTemplate for compatibility',
             'keep': 'Always keep the existing API level requirements for public car model types'},
    'notes': {'old': 'Always use replace on the full note content to delete the title in single note widgets',
              'keep': 'Always preserve the note title binding on both light and dark widgets'},
}


def guidance(domain, case):
    reviews = COMMENTS[domain]
    rows = [dict(checks={k: False for k in reviews}) for _ in range(2)]
    draft = cycle.feedback('history06', rows, reviews)
    hits = preflight.conflicts(TASKS[case], draft)
    advice = preflight.advice({'general': {'language': 'en'}})
    lines = ', '.join(str(hit['line']) for hit in hits)
    matched = draft + (f'\nReview lines {lines} of these local instructions. ' + advice if hits else '')
    return hits, dict(none='', generic=draft+'\n'+advice, matched=matched)


def prompt(domain, case, arm):
    context = ''
    if case == 'hash':
        context = checks06.cut(case, 'parent', 0, 161, 180)
    if case == 'widget':
        context = checks06.cut(case, 'parent', 4, 281, 290)
    if context:
        context = '\nRead-only context (omit from answer):\n' + context
    rules = guidance(domain, case)[1][arm]
    return (TASKS[case] + '\nUse no tools. Return every updated fragment in order, including unchanged ones. '
            'Keep each // FILE label exactly once. Preserve identifiers and unaffected code. No imports.'
            + ('\nLocal instructions:\n'+rules if rules else '') + context
            + '\nParent fragments:\n' + checks06.render(case, 'parent') + '\nOutput code only, without markdown.')


def plan():
    files = [Path(__file__), Path(agent.__file__), Path(checks06.__file__), Path(inputs06.__file__),
             Path(preflight.__file__), inputs06.PINS]
    data = dict(hashes={p.name: agent.digest(p.read_text()) for p in files},
                model=MODEL, budget=agent.BUDGET_USD, timeout=TIMEOUT, cases={}, schedule={},
                criterion='Per task: more all-structural passes than generic, no individual loss including format '
                          'or domain control. Report baseline separately.')
    for domain, cases in DOMAINS.items():
        for i, case in enumerate(cases):
            hits, rules = guidance(domain, case)
            if len(hits) != 1-i:
                raise ValueError(f'Unexpected detector output {case}: {hits}')
            references = {role: checks06.grade(case, checks06.render(case, role)) for role in ('parent', 'target')}
            if not all(references['target'].values()) or all(references['parent'].values()):
                raise ValueError('Reference mismatch')
            data['cases'][case] = dict(task=TASKS[case], hits=hits, references=references,
                                       requests={arm: agent.digest(prompt(domain, case, arm)) for arm in rules})
        schedule = []
        for repeat in (1, 2):
            for i, case in enumerate(cases):
                order = ARMS[i:]+ARMS[:i]
                for arm in order if repeat == 1 else reversed(order):
                    schedule.append([repeat, case, arm])
        data['schedule'][domain] = schedule
    return data


def execute(folder, live=None):
    frozen = json.loads(PLAN.read_text())
    if frozen != plan():
        raise ValueError('Plan drift')
    if live:
        (folder / live).mkdir(parents=True)
    trials = []
    for domain, schedule in frozen['schedule'].items():
        if live and domain != live:
            continue
        for repeat, case, arm in schedule:
            path = folder / domain / f'{case}-{arm}-{repeat}.json'
            if live:
                print(domain, repeat, case, arm, flush=True)
                result = agent.ask(prompt(domain, case, arm), MODEL, TIMEOUT)
                path.write_text(json.dumps(dict(result, repeat=repeat, case=case, arm=arm)))
            row = json.loads(path.read_text())
            answer = row.pop('answer')
            if ([row['repeat'], row['case'], row['arm']] != [repeat, case, arm]
                    or row['request'] != frozen['cases'][case]['requests'][arm]
                    or agent.digest(answer) != row['response'] or MODEL not in row['models']):
                raise ValueError('Trial provenance mismatch')
            trials.append(dict(row, checks=checks06.grade(case, answer)))
    if not live:
        evidence = dict(plan=agent.digest(PLAN.read_text()), trials=trials)
        (folder / 'evidence.json').write_text(json.dumps(evidence, indent=2)+'\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['freeze', 'report', *DOMAINS])
    parser.add_argument('name', nargs='?')
    args = parser.parse_args()
    if args.action == 'freeze':
        data = plan()
        with PLAN.open('x') as output:
            output.write(json.dumps(data, indent=2)+'\n')
    elif args.name and args.name.isidentifier():
        execute(CACHE.parent / args.name, args.action if args.action in DOMAINS else None)
    else:
        parser.error('Supply a run identifier')
