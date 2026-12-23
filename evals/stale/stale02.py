"""Fresh coverage and latency check. Never execute upstream code or load its settings."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

from tsumugi import audit

HERE = Path(__file__).resolve().parent
PLAN = HERE / 'stale-02.json'
ROOT = HERE.parents[1]
SAMPLE = {
    'anthropics/claude-code': 'c0b4966359f4063b7c3fbf190e8fa3aa31c10c60',
    'openai/openai-python': '3e432ed070623e8b2ea7e131d06b297ca0d36b73',
    'openai/openai-node': '79577b85875523abc2e9f7d01a013f385da47820',
    'modelcontextprotocol/python-sdk': '528341bdd3b0a60b68823050865b18243e6c49ac',
    'cli/cli': '18686526c8ca92e83c2bbc20cfe17987b2b98fb5',
}


def plan():
    paths = [Path(__file__), *(ROOT / 'src/tsumugi' / (name + '.py')
                               for name in ['audit', 'policy', 'insights', 'inventory', 'textutil'])]
    return dict(sample=SAMPLE, depth=2001, hashes={str(p.resolve().relative_to(ROOT)):
                hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},
                question='Does each audit finish below 30 seconds and check all extracted names?',
                scope='One run per revision. Record failures and incomplete coverage. No precision claims.')


def git(repo, *args):
    return subprocess.check_output(['git', '-c', 'core.hooksPath=/dev/null', *args],
                                   cwd=repo, timeout=240, stderr=subprocess.PIPE).strip()


def run(folder):
    fixture = json.loads(PLAN.read_text())
    if fixture != plan():
        raise ValueError('Changed experiment. Use the frozen source revision.')
    folder.mkdir(parents=True)
    # Do not inherit checkout filters, prompts, credential helpers or user hooks.
    env = {k: os.environ[k] for k in ('PATH', 'TMPDIR', 'LANG') if k in os.environ}
    os.environ.clear()
    os.environ.update(env, HOME=str(folder), GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
                      GIT_TERMINAL_PROMPT='0', GIT_LFS_SKIP_SMUDGE='1')
    rows = []
    for name, sha in SAMPLE.items():
        repo = folder / name.replace('/', '__')
        repo.mkdir()
        row = dict(repo=name, sha=sha)
        try:
            git(repo, 'init', '-q')
            git(repo, 'fetch', '--no-tags', '--depth=2001', 'https://github.com/' + name + '.git', sha)
            git(repo, 'checkout', '--detach', '-q', sha)
            if git(repo, 'rev-parse', 'HEAD').decode() != sha or git(repo, 'status', '--porcelain'):
                raise ValueError('Wrong revision or dirty checkout')
            start = time.monotonic()
            result = audit.run(repo)
            row.update(seconds=round(time.monotonic()-start, 3), coverage=result['name_check'],
                       findings=sum(f['kind'] == 'stale_name' for f in result['findings']))
        except (subprocess.SubprocessError, OSError) as exc:
            row['error'] = type(exc).__name__
        rows.append(row)
        print(row, flush=True)
        (folder / 'evidence.json').write_text(json.dumps(rows, indent=2) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('name')
    args = parser.parse_args()
    if not args.name.isidentifier():
        parser.error('Expected a run identifier')
    run(HERE.parent / 'results' / args.name)
