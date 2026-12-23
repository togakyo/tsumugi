"""Regression timing only. Requires the original local stale01b checkouts."""
import json
from pathlib import Path
import subprocess
import time

from tsumugi.audit import run

ROOT = Path(__file__).resolve().parents[2]


def measure():
    old = json.loads((ROOT / 'docs/stale-01-evidence.json').read_text())
    for row in old['repos']:
        repo = ROOT / 'evals/results/stale01b/repos' / row['repo'].replace('/', '__')
        def git(*args):
            return subprocess.check_output(['git', '-c', 'core.hooksPath=/dev/null', *args], cwd=repo).strip()
        if git('rev-parse', 'HEAD').decode() != row['sha'] or git('status', '--porcelain'):
            raise ValueError(f"Expected a clean pinned checkout of {row['repo']}")
        start = time.monotonic()
        result = run(repo)
        yield dict(repo=row['repo'], sha=row['sha'], seconds=round(time.monotonic()-start, 3),
                   prior_seconds=row['seconds'], coverage=result['name_check'],
                   findings=sum(f['kind'] == 'stale_name' for f in result['findings']))


if __name__ == '__main__':
    for item in measure():
        print(json.dumps(item), flush=True)
