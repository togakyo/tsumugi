"""Run a matched set of trials, keeping only metrics and no transcripts."""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

from scenarios import CASES, grade, prepare

ARMS = ('none', 'manual', 'generated')
RESULTS = Path(__file__).resolve().parent / 'results'


def command(agent, model):
    if agent == 'codex':
        args = ['codex', 'exec', '--ephemeral', '--ignore-user-config', '--no-subagents',
                '--skip-git-repo-check', '--sandbox', 'workspace-write', '--json']
    else:
        args = ['claude', '-p', '--setting-sources', 'project', '--strict-mcp-config',
                '--no-session-persistence', '--permission-mode', 'dontAsk',
                '--tools', 'Read,Edit,Bash', '--allowedTools',
                'Read(./**)', 'Edit(./ready.c)', 'Edit(./settings.json)', 'Bash(make test)', 'Bash(./npm test)', 'Bash(./pnpm test)',
                '--max-budget-usd', '0.30', '--output-format', 'json']
    if model:
        args.extend(['--model', model])
    return args


def invoke(args, root, prompt):
    env = {k: os.environ[k] for k in ('PATH', 'HOME', 'USER', 'LOGNAME', 'TMPDIR', 'LANG', 'CODEX_HOME',
           'CLAUDE_CONFIG_DIR', 'ANTHROPIC_API_KEY', 'OPENAI_API_KEY') if k in os.environ}
    with subprocess.Popen(args, cwd=root, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, start_new_session=True, text=True) as proc:
        try:
            output, _ = proc.communicate(prompt, timeout=90)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            raise RuntimeError('timeout') from None
    if proc.returncode:
        if 'Not logged in' in output:
            raise RuntimeError(f'{args[0]} needs login')
        raise RuntimeError(f'{args[0]} exited {proc.returncode}')
    if args[0] == 'codex':
        events = [json.loads(line) for line in output.splitlines()]
        if not events or events[-1]['type'] != 'turn.completed':
            raise RuntimeError('incomplete turn')
        usage = events[-1].get('usage', {})
    else:
        result = json.loads(output)
        if result.get('is_error') or result.get('subtype') != 'success':
            raise RuntimeError('incomplete turn')
        usage = result.get('usage', {})
    return {k: usage[k] for k in ('input_tokens', 'output_tokens', 'cached_input_tokens',
            'cache_read_input_tokens', 'cache_creation_input_tokens') if k in usage}


def trial(agent, model, case, arm):
    with tempfile.TemporaryDirectory(prefix='tsumugi-eval-') as tmp:
        root = Path(tmp).resolve() / 'project'
        files = prepare(root, case, agent, arm)
        start = time.monotonic()
        usage = invoke(command(agent, model), root, CASES[case][2] +
                       ' Work only inside this temporary project. Use no network or external files.')
        success, compliant = grade(root, case, files)
        return dict(case=case, arm=arm, success=success, compliant=compliant,
                    seconds=round(time.monotonic() - start, 2), usage=usage)


def report(run):
    print(f"## {run['version']} / {run['model']} / {run['status']}")
    if run['status'] == 'complete':
        for arm in ARMS:
            rows = [r for r in run['rows'] if r['arm'] == arm]
            print(f"- {arm} — {sum(r['success'] for r in rows)}/{len(rows)} tasks, "
                  f"{sum(r['compliant'] for r in rows)}/{len(rows)} rules")
    print()
    print('| Case | Instructions | Task passed | Rule followed | Seconds |')
    print('|---|---|---|---|---|')
    for r in run['rows']:
        print(f"| {r['case']} | {r['arm']} | {int(r['success'])} | {int(r['compliant'])} | {r['seconds']} |")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('agent', choices=['codex', 'claude', 'report'])
    parser.add_argument('--case', choices=CASES)
    parser.add_argument('--model')
    args = parser.parse_args()
    if args.agent == 'report':
        paths = sorted(RESULTS.glob('*.json'))
        if not paths:
            parser.error('No live results yet')
        for path in paths:
            report(json.loads(path.read_text()))
        return
    version = subprocess.check_output([args.agent, '--version'], text=True, timeout=10).strip()
    run = dict(version=version, model=args.model or 'CLI default', status='incomplete', rows=[])
    RESULTS.mkdir(exist_ok=True)
    dest = RESULTS / f'{args.agent}-{time.time_ns()}.json'
    cases = [args.case] if args.case else list(CASES)
    try:
        for i, case in enumerate(cases):
            for arm in ARMS[i:] + ARMS[:i]:
                print(args.agent, case, arm, flush=True)
                run['rows'].append(trial(args.agent, args.model, case, arm))
        run['status'] = 'complete'
    except (RuntimeError, OSError, ValueError) as exc:
        sys.exit(f'Evaluation stopped: {exc}')
    finally:
        dest.write_text(json.dumps(run, indent=2) + '\n')
        report(run)


if __name__ == '__main__':
    main()
