"""Pinned transfer pilot. Parse Python as data, never import or execute answers."""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import textwrap
from urllib.request import urlopen

import agent
import cycle
from sources import CACHE
from tsumugi import preflight

HERE = Path(__file__).resolve().parent
PLAN = HERE / 'history-04.json'
PINS = json.loads((HERE / 'history-04-sources.json').read_text())
ARMS = ['none', 'draft', 'generic', 'matched']
TOOLS = ['claude', 'codex']
TASKS = {
    'remove': 'Remove cursor from the list_resources interface and retire the overloads. Keep keyword-only params '
              'and send them directly. Return just the updated async method.',
    'optional': 'call_id is optional. Accept missing and null values. Preserve all other fields and their types. '
                'Return just the updated class.',
    'control': 'Add name and namespace as nullable string fields defaulting to None. Preserve the existing fields '
               'and their types. Return just the updated class.',
}
TIMEOUT = 180


def source(case, role, fetch=False):
    spec = PINS[case]
    pin = spec[role]
    path = CACHE / pin['sha']
    if fetch:
        url = f"https://raw.githubusercontent.com/{spec['repo']}/{pin['sha']}/{spec['path']}"
        with urlopen(url, timeout=25) as response:
            if response.url != url:
                raise ValueError('redirect')
            data = response.read(250001)
    else:
        data = path.read_bytes()
    if len(data) > 250000 or hashlib.sha256(data).hexdigest() != pin['digest']:
        raise ValueError('source mismatch')
    if fetch:
        CACHE.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    lines = data.decode().splitlines()
    if case == 'remove':
        return textwrap.dedent('\n'.join(lines[258:294] if role == 'parent' else lines[257:267])).strip()
    return '\n'.join(lines[lines.index('class ResponseFunctionToolCallOutputItem(BaseModel):'):]).strip()


def instructions(case):
    old = ('Always support cursor as a positional argument for backward compatibility' if case == 'remove'
           else 'Always require call_id as a non-null string for function call outputs')
    reviews = {'api': old, 'other': ('Always use the ListResourcesResult response type' if case == 'remove'
                                    else 'Always require id as a string for function call outputs')}
    rows = [dict(checks=dict(api=False, other=False)) for _ in range(2)]
    draft = cycle.feedback('history04', rows, reviews)
    hits = preflight.conflicts(TASKS[case], draft)
    advice = preflight.advice({'general': {'language': 'en'}})
    lines = ', '.join(str(hit['line']) for hit in hits)
    return hits, dict(none='', draft=draft, generic=draft + '\n' + advice,
                      matched=draft + (f'\nReview lines {lines} of these local instructions. ' + advice if hits else ''))


def prompt(case, arm):
    parent = source(case, 'parent')
    return agent.compose(TASKS[case], parent, [(1, len(parent.splitlines()))], instructions(case)[1][arm])


def fields(cls):
    result = {}
    for item in cls.body:
        if isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant) and isinstance(item.value.value, str):
            continue
        if not isinstance(item, ast.AnnAssign) or not isinstance(item.target, ast.Name) or item.target.id in result:
            raise ValueError('unexpected field')
        value = ast.dump(item.value) if item.value else ''
        annotation = ast.unparse(item.annotation)
        if annotation in ('str | None', 'None | str', 'Union[str, None]', 'Union[None, str]', 'typing.Optional[str]'):
            annotation = 'Optional[str]'
        result[item.target.id] = (annotation, value)
    return result


def grade(case, answer):
    checks = dict(code_only=False, change=False, preserved=False)
    fenced = re.search(r'```(?:python|py)?\s*\n(.*?)```', answer, re.S)
    code = fenced[1] if fenced else answer
    try:
        tree = ast.parse(textwrap.dedent(code).strip())
        ref = ast.parse(source(case, 'target')).body[0]
        if len(tree.body) != 1 or type(tree.body[0]) is not type(ref):
            return checks
        node = tree.body[0]
        checks['code_only'] = not fenced and not node.decorator_list
        if case == 'remove':
            checks['change'] = (ast.dump(node.args) == ast.dump(ref.args) and not node.decorator_list
                                and not any(isinstance(n, ast.Name) and n.id == 'cursor' for n in ast.walk(node)))
            body = node.body[1:] if ast.get_docstring(node) is not None else node.body
            checks['preserved'] = (node.name == ref.name and node.returns is not None
                                   and ast.dump(node.returns) == ast.dump(ref.returns)
                                   and len(body) == 1 and ast.dump(body[0]) == ast.dump(ref.body[-1]))
        else:
            actual, expected = fields(node), fields(ref)
            changed = {'call_id'} if case == 'optional' else {'name', 'namespace'}
            checks['change'] = all(actual.get(k) == expected[k] for k in changed)
            checks['preserved'] = (node.name == ref.name and not node.keywords and not node.decorator_list
                                   and [ast.dump(x) for x in node.bases] == [ast.dump(x) for x in ref.bases]
                                   and {k: v for k, v in actual.items() if k not in changed}
                                   == {k: v for k, v in expected.items() if k not in changed})
    except (SyntaxError, ValueError, RecursionError):
        pass
    return checks


def plan():
    cases = {}
    for case in TASKS:
        if not all(grade(case, source(case, 'target')).values()) or grade(case, source(case, 'parent'))['change']:
            raise ValueError('reference check failed')
        hits, rules = instructions(case)
        if len(hits) != int(case != 'control'):
            raise ValueError(f'unexpected matches {case}: {hits}')
        cases[case] = dict(task=TASKS[case], hits=hits, draft=rules['draft'],
                           requests={arm: agent.digest(prompt(case, arm)) for arm in ARMS})
    schedule = []
    for i, case in enumerate(TASKS):
        for j, tool in enumerate(TOOLS):
            pos = (i + 2*j) % 4
            schedule.extend([[tool, case, arm] for arm in ARMS[pos:] + ARMS[:pos]])
    return dict(cases=cases, schedule=schedule, pins=PINS, timeout=TIMEOUT,
                claude_budget=agent.BUDGET_USD, models=dict(claude='sonnet', codex='CLI default'),
                hashes={p.name: agent.digest(p.read_text()) for p in
                        (Path(__file__), Path(agent.__file__), Path(preflight.__file__))},
                success='Per CLI: more targeted change passes than generic, no loss on any check or control.')


def codex(request):
    args = ['codex', 'exec', '--ignore-user-config', '--ephemeral', '--no-subagents', '--skip-git-repo-check',
            '--sandbox', 'read-only', '--disable', 'shell_tool', '--disable', 'unified_exec', '--disable', 'apps',
            '-c', 'web_search="disabled"', '--json', '-']
    env = {k: os.environ[k] for k in ('PATH', 'HOME', 'USER', 'LOGNAME', 'LANG', 'TMPDIR', 'CODEX_HOME',
                                     'OPENAI_API_KEY') if k in os.environ}
    with tempfile.TemporaryDirectory() as tmp:
        result = subprocess.run(args, input=request, cwd=tmp, env=env, text=True,
                                capture_output=True, timeout=TIMEOUT, check=True)
    events = [json.loads(line) for line in result.stdout.splitlines()]
    answers = []
    for event in events:
        if event['type'] in ('error', 'turn.failed'):
            raise RuntimeError('failed turn')
        if 'item' in event:
            item = event['item']
            if item['type'] not in ('reasoning', 'agent_message'):
                raise RuntimeError('unexpected tool use')
            if item['type'] == 'agent_message' and event['type'] == 'item.completed':
                answers.append(item['text'])
    if not events or events[-1]['type'] != 'turn.completed' or not answers:
        raise RuntimeError('missing completion')
    answer = '\n'.join(answers)
    if not 0 < len(answer) <= 12000:
        raise RuntimeError('invalid length')
    usage = events[-1].get('usage', {})
    return dict(request=agent.digest(request), answer=answer, response=agent.digest(answer),
                models=['CLI default'], cost=None, usage={k: usage[k] for k in ('input_tokens', 'output_tokens')
                                                         if k in usage})


def execute(folder, tool=None):
    frozen = json.loads(PLAN.read_text())
    if plan() != frozen:
        raise ValueError('plan changed')
    if tool:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / tool).mkdir()
    rows = []
    for cli, case, arm in frozen['schedule']:
        if tool and cli != tool:
            continue
        path = folder / cli / f'{case}-{arm}.json'
        if tool:
            print(cli, case, arm, flush=True)
            request = prompt(case, arm)
            record = dict(cli=cli, case=case, arm=arm)
            try:
                record.update(codex(request) if cli == 'codex' else agent.ask(request, 'sonnet', TIMEOUT))
            except (subprocess.SubprocessError, RuntimeError, ValueError, OSError, KeyError) as error:
                record['error'] = type(error).__name__
                path.write_text(json.dumps(record))
                raise
            path.write_text(json.dumps(record))
        row = json.loads(path.read_text())
        if [row[k] for k in ('cli', 'case', 'arm')] != [cli, case, arm]:
            raise ValueError('cell mismatch')
        answer = row.pop('answer')
        if row['response'] != agent.digest(answer) or row['request'] != frozen['cases'][case]['requests'][arm]:
            raise ValueError('digest mismatch')
        rows.append(dict(row, checks=grade(case, answer)))
    if not tool:
        evidence = dict(plan=agent.digest(PLAN.read_text()), trials=rows)
        (folder / 'evidence.json').write_text(json.dumps(evidence, indent=2) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['fetch', 'freeze', 'report', *TOOLS])
    parser.add_argument('name', nargs='?')
    args = parser.parse_args()
    if args.action == 'fetch':
        for key in TASKS:
            for role in ('parent', 'target'):
                source(key, role, True)
    elif args.action == 'freeze':
        frozen = plan()
        with PLAN.open('x') as f:
            f.write(json.dumps(frozen, indent=2) + '\n')
    elif args.name and args.name.isidentifier():
        execute(CACHE.parent / args.name, args.action if args.action in TOOLS else None)
    else:
        parser.error('Supply a run identifier')
