"""Offline replay. Read pinned Git objects only, never execute upstream code or read user decisions."""
from collections import Counter
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import json
import os
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from tsumugi import audit, audit_reviews as reviews
from tsumugi.insights import rule_lines

BASE = ROOT / 'evals/results'


def git(repo, *args, data=None):
    return subprocess.run(['git', '-c', 'core.hooksPath=/dev/null', *args], cwd=repo, check=True,
                          input=data, capture_output=True, timeout=180).stdout


def sources():
    old = json.loads((ROOT / 'evals/preflight/preflight-01.json').read_text())['repos']
    for name, sha in old.items():
        repo = BASE / 'stale01b/repos' / name
        yield (repo if repo.exists() else BASE / 'stale02' / name), sha, True
    for obj in json.loads((ROOT / 'evals/preflight/sample-02.json').read_text())['repos']:
        yield BASE / 'preflight02/repos' / obj['repo'].replace('/', '__'), obj['sha'], False


def versions(repo, sha):
    rows = git(repo, 'log', '--no-merges', '--no-renames', '--format=', '--no-abbrev', '--raw',
               '--diff-filter=M', sha, '--', 'AGENTS.md', 'CLAUDE.md').decode().splitlines()
    pairs = [line.split()[2:4] for line in rows if line.startswith(':')]
    ids = sorted({i for pair in pairs for i in pair})
    with subprocess.Popen(['git', 'cat-file', '--batch'], cwd=repo, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE) as proc:
        texts = {}
        for oid in ids:
            proc.stdin.write((oid + '\n').encode())
            proc.stdin.flush()
            obj, kind, size = proc.stdout.readline().split()
            if kind != b'blob' or obj.decode() != oid or int(size) > 8_000_000:
                raise ValueError(repo.name)
            data = proc.stdout.read(int(size))
            if proc.stdout.read(1) != b'\n':
                raise ValueError('incomplete blob')
            if len(data) <= 512_000:
                texts[oid] = references(data.decode('utf8', 'replace'))
        proc.stdin.close()
    for a, b in pairs:
        if a in texts and b in texts:
            yield texts[a], texts[b]


@lru_cache(maxsize=20000)
def has_name(line):
    return bool(audit.names(line))


def references(text):
    lines = text.splitlines()
    counts = Counter(lines)
    anchors = reviews.anchors(lines)
    return {lines[n-1]: (n, anchors[n-1]) for n, _, neg, line in rule_lines(text, max_length=None)
            if not neg and counts[lines[n-1]] == 1 and has_name(line)}


def replay(repo, sha):
    counts = Counter()
    for before, after in versions(repo, sha):
        counts['edits'] += 1
        for line in before.keys() & after.keys():
            counts['shared'] += 1
            n, a = before[line]
            m, b = after[line]
            if n != m:
                counts['shifted'] += 1
                counts['retained'] += int(a == b)
            elif a != b:
                counts['context_changed'] += 1
    return counts


def exercise(repo):
    if git(repo, 'status', '--porcelain', '--untracked-files=all'):
        raise ValueError(f'dirty checkout: {repo.name}')
    result = audit.run(repo)
    files = audit.collect(repo)
    def insert_blank(f):
        text = f['text']
        pos = text.find('\n---', 3) if text.startswith('---\n') else -1
        offset = pos + 4 if pos >= 0 else 0
        return dict(f, text=text[:offset] + '\n' + text[offset:])

    shifted = [insert_blank(f) for f in files]
    c = Counter(partial=int(result['name_check']['status'] != 'complete'))
    for f in result['findings']:
        evidence = {k: v for k, v in f.items() if k not in ('places', 'review_ids')}
        for place, key in f.get('review_ids', {}).items():
            path, n = place.rsplit(':', 1)
            new = f'{path}:{int(n)+1}'
            item = dict(evidence, places=[new])
            pending, _ = reviews.apply_reviews(repo, shifted, [item])
            c['occurrences'] += 1
            c['preserved'] += int(pending[0]['review_ids'][new] == key)
            original = next(x['text'] for x in files if x['path'] == path)
            lines = original.splitlines()
            if original.startswith('---\n') and '\n---' in original[4:]:
                # Moving the opening delimiter off line one disables frontmatter.
                invalid = [dict(path=path, text='\n' + original)]
                pending, _ = reviews.apply_reviews(repo, invalid, [item])
                c['frontmatter'] += 1
                c['wrong_scope'] += int(pending[0]['review_ids'][new] == key)
            lines[int(n)-1] += ' changed'
            changed = [dict(path=path, text='\n'.join(lines))]
            pending, _ = reviews.apply_reviews(repo, changed, [dict(evidence, places=[place])])
            c['wrong'] += int(pending[0]['review_ids'][place] == key)
    return c


def measure(entry):
    repo, sha, checkout = entry
    if git(repo, 'rev-parse', 'HEAD').decode().strip() != sha:
        raise ValueError(f'wrong revision: {repo.name}')
    row = dict(repo=repo.name, history=dict(replay(repo, sha)))
    if checkout:
        row['audit'] = dict(exercise(repo))
    print(repo.name, file=sys.stderr, flush=True)
    return row


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(3) as pool:
        os.environ['TSUMUGI_HOME'] = tmp
        rows = list(pool.map(measure, sources()))
    print(json.dumps(rows, indent=2))
