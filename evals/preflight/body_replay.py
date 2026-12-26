"""Local proxy study. Commit bodies associated with PR numbers are not original PR descriptions."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from review_continuity import git, sources
from tsumugi.preflight import conflicts, MAX_TASK

PATHS = ('AGENTS.md', 'CLAUDE.md', '.claude/CLAUDE.md', 'GEMINI.md', '.github/copilot-instructions.md')


def bodies(repo, sha):
    data = git(repo, 'log', '--no-merges', '--format=%H%x00%P%x00%s%x00%b%x00', sha)
    fields = data.decode(errors='replace').split('\0')
    for i in range(0, len(fields)-1, 4):
        commit, parent, title, body = fields[i:i+4]
        task = title + '\n\n' + body.strip()
        if parent and re.search(r'\(#\d+\)\s*$', title) and len(body.strip()) >= 80 and len(task) <= MAX_TASK:
            yield commit.strip(), parent, task


def replay(entry):
    repo, sha, _ = entry
    counts = Counter()
    hits = []
    with subprocess.Popen(['git', 'cat-file', '--batch'], cwd=repo, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        for commit, parent, task in bodies(repo, sha):
            counts['eligible'] += 1
            files = []
            for path in PATHS:
                proc.stdin.write(f'{parent}:{path}\n'.encode())
                proc.stdin.flush()
                header = proc.stdout.readline().split()
                if header[-1] == b'missing':
                    continue
                _, kind, size = header
                if int(size) > 8_000_000:
                    raise ValueError('unexpected large object')
                content = proc.stdout.read(int(size))
                if proc.stdout.read(1) != b'\n':
                    raise ValueError('incomplete object')
                if kind == b'blob' and len(content) <= 512000:
                    files.append((path, content.decode(errors='replace')))
            if not files:
                continue
            counts['checked'] += 1
            counts['kana'] += int(bool(re.search('[ぁ-んァ-ヶ]', task)))
            for path, text in files:
                hits.extend(dict(commit=commit, path=path, **h) for h in conflicts(task, text, exact=True))
        proc.stdin.close()
    return dict(repo=repo.name, counts=dict(counts), hits=hits)


if __name__ == '__main__':
    with ThreadPoolExecutor(3) as pool:
        print(json.dumps(list(pool.map(replay, sources())), indent=2))
