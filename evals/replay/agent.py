"""Bounded, tool-free generation. Treat all responses as text."""
import hashlib
import json
import os
import subprocess
import tempfile

from sources import read

TASKS = {
    'car': ('Add the standard MEDIA_PLAYBACK action for media apps at Car API 8. '
            'Expose a builder factory, wire up type and name, and validate the action in build(). '
            'Return only new Java fragments, separated by blank lines, no imports.',
            [(74, 82), (102, 102), (131, 133), (295, 301), (523, 535)]),
    'http': ('Add five read-only is_* properties for the HTTP status classes to this integer enum. '
             'Return just the new Python methods with decorators.', [(26, 38)]),
    'slug': ('Update slugify so boundary dashes and underscores are stripped as well as whitespace. '
             'Return the entire Python function including decorator and docstring.', [(393, 407)]),
}


BUDGET_USD = '0.30'  # per CLI session
TIMEOUT = 90  # seconds per CLI session


def compose(task, parent, spans, rule=''):
    """The one prompt format for every replay: task, optional guidance, then parent excerpts only."""
    lines = parent.splitlines()
    excerpts = '\n...\n'.join('\n'.join(lines[a-1:b]) for a, b in spans)
    return (task + '\nOutput code only, without markdown. No tools.\n'
            + ('Local instructions:\n' + rule + '\n' if rule else '')
            + 'Parent file excerpts:\n' + excerpts)


def prompt(case, rule=''):
    task, spans = TASKS[case]
    return compose(task, read(case, 0), spans, rule)


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def generate(case, rule, model):
    return ask(prompt(case, rule), model)


def ask(request, model, timeout=TIMEOUT):
    """One fresh, tool-free Claude Code session in an empty folder."""
    args = ['claude', '-p', '--model', model, '--tools', '', '--strict-mcp-config',
            '--setting-sources', 'project', '--no-session-persistence',
            '--max-budget-usd', BUDGET_USD, '--output-format', 'json']
    env = {k: os.environ[k] for k in ('PATH', 'HOME', 'USER', 'LOGNAME', 'LANG', 'TMPDIR',
           'CLAUDE_CONFIG_DIR', 'ANTHROPIC_API_KEY') if k in os.environ}
    with tempfile.TemporaryDirectory() as tmp:
        result = subprocess.run(args, input=request, cwd=tmp, env=env, text=True,
                                capture_output=True, timeout=timeout, check=True)
    data = json.loads(result.stdout)
    if data.get('is_error') or data.get('subtype') != 'success' or not 0 < len(data['result']) <= 12000:
        raise RuntimeError('invalid CLI response')
    return dict(request=digest(request), answer=data['result'], response=digest(data['result']),
                models=list(data.get('modelUsage', {})), cost=data.get('total_cost_usd'))


def run(folder, case, phase, rule='', model='sonnet'):
    for i in (1, 2):
        dest = folder / f'{case}-{phase}-{i}.json'
        if dest.exists():
            raise FileExistsError(dest)
        print(dest.name, flush=True)
        result = generate(case, rule, model)
        dest.write_text(json.dumps(dict(result, case=case, phase=phase, rule=rule, model=model), indent=2))
