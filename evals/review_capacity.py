"""Count possible review trials on the 22 cached continuity checkouts."""
import json
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor

from review_continuity import git, sources
from review_effort import audit, plan


def measure(entry):
    repo, sha, _ = entry
    if git(repo, 'rev-parse', 'HEAD').decode().strip() != sha:
        raise ValueError(f'wrong revision: {repo.name}')
    if git(repo, 'status', '--porcelain', '--untracked-files=all'):
        raise ValueError(f'dirty checkout: {repo.name}')
    report, _ = plan(audit.run(repo), 42)
    return dict(repo=repo.name, **report)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(3) as pool:
        os.environ['TSUMUGI_HOME'] = tmp
        rows = list(pool.map(measure, (entry for entry in sources() if entry[2])))
    print(json.dumps(rows, indent=2))
