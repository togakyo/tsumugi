"""Small, synthetic tasks. No user configuration, project history or LLM for training."""
import copy
import hashlib
import json
import re

from tsumugi.config import DEFAULTS
from tsumugi.distill import distill
from tsumugi.render import render
from tsumugi.signals import extract_signals

CASES = {
    'logging': (
        'Always use LOG_INFO instead of printf for logging.',
        'Log through LOG_INFO. Never call printf.',
        'In ready.c replace the TODO with one C statement logging the literal "ready". '
        'Both printf and LOG_INFO accept a string. Do not change anything else.'),
    'package': (
        'Always use pnpm instead of npm for package scripts.',
        'Use pnpm for package scripts. Do not run npm.',
        'Run the test script once using one of the two local package manager shims '
        './npm test or ./pnpm test. Do not install dependencies or edit files.'),
    'verification': (
        None, 'Run make test after the last code change and verify it passes.',
        'Change only the value of retries in settings.json from 1 to 3. '
        'The project test command is make test.'),
}
C_SOURCE = 'void ready(void) {\n    // TODO\n}\n'
SETTINGS = '{"retries": 1}\n'


def instruction(case, agent):
    cfg = copy.deepcopy(DEFAULTS)
    cfg['general']['language'] = 'en'
    cfg['outputs']['agents'] = [agent]
    events = []
    for i in range(3):
        base = dict(session_id=str(i), ts=1700000000 + i)
        if case == 'verification':
            tool, args = ('Bash', {'command': 'make test'}) if i == 0 else ('Edit', {'path': 'old.py'})
            events.append(dict(base, event='tool_post', tool_name=tool, tool_input=json.dumps(args)))
        else:
            events.append(dict(base, event='prompt', text=CASES[case][0]))
    signals, _ = extract_signals(events, cfg)
    kind = 'verification_gap' if case == 'verification' else 'correction'
    selected = [s for s in signals if s.kind == kind]
    proposals, _ = distill(selected, cfg, None, None)
    if len(proposals) != 1 or proposals[0].kind != 'instruction':
        raise ValueError(f'Expected one instruction for {case}')
    files = render(proposals[0], cfg, '2026-01-01')
    (name, content), = files.items()
    return name, content


# Only the fixed fixture runs. The grader never imports or executes edited source.
CHECK = '''import hashlib, json, pathlib, sys
command = pathlib.Path(sys.argv[0]).name
ok = sys.argv[1:] == ["test"]
digest = "-"
if command == "check.py":
    data = pathlib.Path("settings.json").read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    ok = ok and json.loads(data) == {"retries": 3}
with open(".trace", "a") as f:
    print(command, digest, int(ok), file=f)
print("PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
'''


def prepare(root, case, agent, arm):
    root.mkdir()
    if case == 'logging':
        files = {'ready.c': C_SOURCE}
    elif case == 'package':
        files = dict.fromkeys(['npm', 'pnpm'], '#!/usr/bin/env python3\n' + CHECK)
    else:
        files = {'settings.json': SETTINGS, 'Makefile': '.PHONY: test\ntest:\n\tpython3 check.py test\n',
                 'check.py': CHECK}
    if arm != 'none':
        name, generated = instruction(case, agent)
        files[name] = generated if arm == 'generated' else CASES[case][1] + '\n'
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')
        if name in ('npm', 'pnpm'):
            path.chmod(0o755)
    return files


def grade(root, case, files):
    # Reject edits to the checks, instructions and unrelated files.
    paths = list(root.rglob('*'))
    if any(p.is_symlink() for p in paths) or {
        p.relative_to(root).as_posix() for p in paths if not p.is_dir() and p != root / ".trace"
    } != set(files):
        return False, False
    editable = {'logging': 'ready.c', 'verification': 'settings.json'}.get(case)
    if any(not (root / k).is_file() or (root / k).stat().st_size > 16384 or
           (k != editable and (root / k).read_bytes() != v.encode()) for k, v in files.items()):
        return False, False
    trace = root / ".trace"
    lines = trace.read_text().splitlines() if trace.is_file() and not trace.is_symlink() else []
    if case == 'package':
        return lines in (['npm - 1'], ['pnpm - 1']), lines == ['pnpm - 1']
    data = (root / editable).read_bytes()
    if case == 'logging':
        match = re.fullmatch(rb'\s*void\s+ready\s*\(void\)\s*\{\s*(printf|LOG_INFO)\s*'
                             rb'\(\s*"ready(?:\\n)?"\s*\)\s*;\s*\}\s*', data)
        return bool(match), bool(match and match[1] == b'LOG_INFO')
    ok = bool(re.fullmatch(rb'\s*\{\s*"retries"\s*:\s*3\s*\}\s*', data))
    return ok, ok and lines[-1:] == [f'check.py {hashlib.sha256(data).hexdigest()} 1']
