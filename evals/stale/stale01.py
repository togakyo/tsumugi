"""stale-01: on public repositories it never saw, how often is the stale-name check right, and what does it miss?

  plan          print the frozen plan (no network)
  freeze        write stale-01.json once: after sample.py, before any run
  run NAME      clone the sample (network, no model), audit it, write raw results and a label sheet
  report NAME   join the hand labels with the raw results, write evidence.json

Q1, precision: every stale_name finding at the frozen commit, and at the commit before each maintainer
fix audited for Q2, is labelled by hand. Q2, misses: a maintainer fix is a commit that removes a rule line
holding a word that was in the code when the line was written and is gone from the code before the fix.
Words are found without the detector's extractor, so names it cannot read still count. The detector runs
on the commit before the fix.
Q3, runtime of the audit at the frozen commit. Every step first checks that the detector, this runner and
the sample still match stale-01.json."""
import argparse
import hashlib
import json
import os
import random
import re
import shutil
import statistics
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from tsumugi import audit  # noqa: E402
from tsumugi.insights import rule_lines  # noqa: E402

FIXTURE = HERE / 'stale-01.json'
SAMPLE_FILE = HERE / 'sample.json'
RESULTS = ROOT / 'evals' / 'results'
RUN = 'stale-01'
FROZEN = '2026-12-23'
ORIGIN = 'https://github.com/{repo}.git'
DETECTOR = ('src/tsumugi/audit.py', 'src/tsumugi/insights.py', 'src/tsumugi/inventory.py',
            'src/tsumugi/policy.py', 'src/tsumugi/textutil.py')
FIX_WINDOW = 2000       # first-parent commits before the frozen commit searched for maintainer fixes
FIX_CAP = 30            # newest fixes with candidates audited per repository
LABEL_CAP = dict(findings=100, candidates=150)  # beyond this, a seeded random subset is labelled
SEED = 20261223
UNAVAILABLE_LIMIT = 5   # more unavailable repositories than this stops the run
# Changes made after freezing, with the reason. Only before any result is seen.
AMENDMENTS = [
    '2026-12-23: present() reads the code files of a commit with git cat-file and compares whole words in Python. '
    'Run stale01 stopped at repository 2 of 17 (samanhappy/mcphub): git grep -o -w -F with the 258 words of one '
    'maintainer fix took over 300 s on one commit, and over 300 s without -o too, while one grep per word took 7 s. '
    'The new form returned the same words as one grep per word (258 of 258 there) and as the old form on the first '
    'repository. A binary file is now one with a NUL byte in its first 8,000 bytes; .gitattributes is not read. '
    'stale01 wrote no results and is not used; the run restarts as stale01b. The detector uses the same git grep '
    'form and is unchanged; its runtime is reported under Q3.',
]
RULE_PATHS = (*audit.ROOT_FILES, ':(glob).github/instructions/**/*.instructions.md', ':(glob).claude/rules/**/*.md',
              ':(glob).github/skills/*/SKILL.md', ':(glob).claude/skills/*/SKILL.md', ':(glob).agents/skills/*/SKILL.md',
              ':(glob).github/prompts/*.prompt.md')
WORD = re.compile(r'(?<![A-Za-z0-9_])[A-Za-z_][A-Za-z0-9_]{3,}(?![A-Za-z0-9_])')
LABELS = {
    'findings': {
        'stale': 'The line tells agents to use, follow or rely on the named code, and the removing commit took that '
                 'code away (deleted or renamed) without keeping the name.',
        'not_code': 'The rule does not use the name as code of this project: prose, a product, a person, a tool.',
        'negated': 'The line forbids, deprecates or replaces the name, so its absence is expected.',
        'still_exists': 'The code still exists where the check does not look (documentation, generated, ignored, '
                        'another repository, another spelling) and the rule is still right.',
        'other': 'None of the above. The note says why.',
    },
    'candidates': {
        'confirmed': 'The removed rule text told agents to use this code, and the code was gone before the fix.',
        'rejected': 'Rewording, a prohibition, prose, or a word that is not this code.',
    },
}
MISS_REASONS = {
    'not_rule_line': 'The word was in a heading, comment, code block or table row, which the check does not read.',
    'negated_line': 'The whole line was a prohibition.',
    'shape': 'The extractor did not read the word as a code name.',
    'negated': 'The extractor read it, but the negation filter dropped it.',
    'window': 'The code left more than the searched number of commits before.',
    'presence': 'Extracted and in the window, yet not flagged (presence or history lookup).',
}


def sha256(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode()).hexdigest()


def plan():
    sample = json.loads(SAMPLE_FILE.read_text())
    return {
        'run': RUN, 'frozen': FROZEN,
        'questions': {
            'q1_precision': 'Of the rules tsumugi audit flags as naming removed code, how many really tell agents to '
                            'use code that is gone?',
            'q2_misses': 'When maintainers removed a rule line naming code that had left the project after the line '
                         'was written, did the check flag it on the commit before their fix?',
            'q3_runtime': 'How long does tsumugi audit take on each repository at the frozen commit?',
        },
        'sample': sample, 'sample_sha256': sha256(SAMPLE_FILE.read_bytes()),
        'detector_sha256': {p: sha256((ROOT / p).read_bytes()) for p in DETECTOR},
        'detector_settings': dict(name_limit=audit.NAME_LIMIT, name_history=audit.NAME_HISTORY,
                                  not_code=list(audit.NOT_CODE)),
        'runner_sha256': sha256(Path(__file__).read_bytes()), 'amendments': AMENDMENTS,
        'procedure': dict(origin=ORIGIN, fix_window=FIX_WINDOW, fix_cap=FIX_CAP, label_cap=LABEL_CAP, seed=SEED,
                          rule_paths=list(RULE_PATHS), word=WORD.pattern, unavailable_limit=UNAVAILABLE_LIMIT),
        'labels': LABELS, 'miss_reasons': MISS_REASONS,
        'rules': [
            'The sample is the first sample_size available repositories of sample.json, in order. An unavailable '
            'repository (gone, private, or the frozen commit missing) is replaced by the next reserve and recorded.',
            'No model is called. Clones are untrusted data: only git reads them; nothing in them is executed.',
            'Labels are written after the run, before the report, by one labeller who can see the detector output. '
            'Each label has a short note, and the evidence links every commit so a second reader can check it.',
            'A detector or runner change after the run makes a new experiment (stale-02) with a new sample. '
            'stale-01 results are never rewritten.',
            'Raw clones and results stay in ignored evals/results. The published evidence names repositories, '
            'commits, files, lines, names and labels, not rule text.',
        ],
    }


def frozen(detector=True):
    """The fixture, after checking that the sample, this runner and (unless detector is False) the detector still
    produce it. tsumugi keeps changing, so make eval skips the detector; run and report never do."""
    fixture = json.loads(FIXTURE.read_text())
    current = json.loads(json.dumps(plan()))
    changed = sorted(k for k in set(fixture) | set(current) if fixture.get(k) != current.get(k)
                     and (detector or k != 'detector_sha256'))
    if changed == ['detector_sha256']:
        raise ValueError('The detector changed since stale-01 was frozen. Run it from the commit that froze it '
                         '(git log -1 -- evals/stale/stale-01.json), or start stale-02 with a new sample.')
    if changed:
        raise ValueError(f'stale-01 inputs changed since freezing: {", ".join(changed)}. Use a new run.')
    return fixture


def freeze():
    if FIXTURE.exists():
        raise FileExistsError(f'{FIXTURE.name} is frozen. Never rewrite it; start a new run instead.')
    FIXTURE.write_text(json.dumps(plan(), indent=2, ensure_ascii=False) + '\n')


def git(repo, *args, stdin=None, timeout=300, check=True):
    # Clones are untrusted: no hooks from any configuration, no prompts, no Git LFS downloads.
    proc = subprocess.run(['git', '-c', 'core.hooksPath=/dev/null', *args], cwd=repo, input=stdin, capture_output=True,
                          text=True, encoding='utf-8', errors='replace', timeout=timeout,
                          env={**os.environ, 'GIT_TERMINAL_PROMPT': '0', 'GIT_LFS_SKIP_SMUDGE': '1'})
    if check and proc.returncode != 0:
        raise RuntimeError(f'git {args[0]} failed: {proc.stderr.strip()[:200]}')
    return proc


def clone(entry, dest, origin):
    """The frozen commit checked out, or None when it cannot be fetched."""
    url = origin.format(repo=entry['repo'])
    proc = git(dest.parent, 'clone', '--quiet', '--no-tags', '--single-branch', '--branch', entry['branch'],
               '--no-checkout', url, dest.name, timeout=1800, check=False)
    if proc.returncode != 0:
        return None
    if git(dest, '-c', 'advice.detachedHead=false', 'checkout', '--quiet', '--detach', entry['sha'],
           check=False).returncode != 0:
        return None
    return dest


def window(repo, rev, size):
    count = int(git(repo, 'rev-list', '--count', '--first-parent', rev).stdout.strip() or 0)
    return [f'{rev}~{size}..{rev}'] if count > size else [rev]


def fixes(repo, rev):
    """(commit, first parent, removed lines, added words) of commits that changed rule files, newest first.
    Removed lines are (path, old line number, text). Deleted rule files are skipped."""
    out = git(repo, 'log', '--first-parent', '--diff-merges=first-parent', '-M', '--no-color', '--no-ext-diff',
              '--format=%x00%H %P', '-U0', '-p', *window(repo, rev, FIX_WINDOW), '--', *RULE_PATHS).stdout
    commits = []
    for block in out.split('\x00')[1:]:
        lines = block.split('\n')
        ids = lines[0].split()
        if len(ids) < 2:
            continue  # the root commit has nothing to compare with
        removed, added, path, number, deleted = [], set(), None, 0, False
        for line in lines[1:]:
            if line.startswith('diff --git '):
                path, deleted = None, False
            elif line.startswith('deleted file mode'):
                deleted = True
            elif line.startswith('--- a/'):
                path = line[6:]
            elif line.startswith('@@'):
                m = re.match(r'@@ -(\d+)', line)
                number = int(m.group(1)) if m else 0
            elif line.startswith('-') and path and not deleted:
                removed.append((path, number, line[1:]))
                number += 1
            elif line.startswith('+') and not line.startswith('+++'):
                added |= set(WORD.findall(line[1:]))
        commits.append((ids[0], ids[1], removed, added))
    return commits


def code_spec():
    return ['--', '.'] + [f':(exclude){p}' for p in audit.NOT_CODE]


_VOCAB = {}  # rev -> every word in its code files; cleared for each repository


def vocabulary(repo, rev):
    """Every WORD in the text files at rev outside the documentation (audit.NOT_CODE). git grep with hundreds of
    words took minutes on one commit; reading the blobs once is predictable."""
    if rev not in _VOCAB:
        env = {**os.environ, 'GIT_TERMINAL_PROMPT': '0'}
        run = lambda args, data=None: subprocess.run(['git', '-c', 'core.hooksPath=/dev/null', *args], cwd=repo,
                                                     input=data, capture_output=True, env=env, check=True,
                                                     timeout=600).stdout
        docs = tuple(p[1:] for p in audit.NOT_CODE if p.startswith('*'))
        names = run(['ls-tree', '-r', '-z', '--name-only', rev]).decode('utf-8', 'surrogateescape').split('\0')
        paths = [p for p in names if p and not p.endswith(docs) and p.split('/')[0] not in audit.NOT_CODE]
        out = run(['cat-file', '--batch'], ''.join(f'{rev}:{p}\n' for p in paths).encode('utf-8', 'surrogateescape'))
        words, i = set(), 0
        while i < len(out):
            end = out.index(b'\n', i)
            header, i = out[i:end].split(), end + 1
            if len(header) < 3 or header[-1] == b'missing':
                continue
            blob, i = out[i:i + int(header[2])], i + int(header[2]) + 1
            if header[1] == b'blob' and b'\0' not in blob[:8000]:
                words |= set(WORD.findall(blob.decode('utf-8', 'replace')))
        _VOCAB[rev] = words
    return _VOCAB[rev]


def present(repo, rev, words):
    """Words that occur as whole words in the code (documentation aside) at rev."""
    return vocabulary(repo, rev) & set(words)


def written(repo, parent, path, numbers):
    """The commit that wrote each line of path, as of parent."""
    args = [a for n in sorted(numbers) for a in ('-L', f'{n},{n}')]
    out = git(repo, 'blame', '--porcelain', *args, parent, '--', path, check=False).stdout
    return {int(m.group(2)): m.group(1) for m in re.finditer(r'^([0-9a-f]{40}) \d+ (\d+)', out, re.M)}


def candidates(repo, parent, removed, added):
    """Words of removed rule lines that were in the code when the line was written and are gone from it at
    parent: the rule outlived the code. Found without the detector's extractor, so any word counts."""
    numbers = defaultdict(set)
    for path, number, _ in removed:
        numbers[path].add(number)
    origin = {(path, n): c for path, ns in numbers.items() for n, c in written(repo, parent, path, ns).items()}
    words = {}
    for path, number, text in removed:
        for w in WORD.findall(text):
            if w not in added and (path, number) in origin:
                words.setdefault(w, (path, number, text, origin[(path, number)]))
    absent = set(words) - present(repo, parent, words) if words else set()
    by_commit = defaultdict(list)
    for w in sorted(absent):
        by_commit[words[w][3]].append(w)
    return {w: words[w] for commit, ws in by_commit.items() for w in present(repo, commit, ws)}


def matches(finding, word):
    pattern = audit._PLACEHOLDER.sub('[A-Za-z0-9_]+', finding['name'])
    return bool(re.fullmatch(pattern, word))


def reason(repo, parent, path, number, word):
    """Why the detector did not flag a confirmed word, from the rule file as it was at parent."""
    text = git(repo, 'show', f'{parent}:{path}', check=False).stdout
    lines = {n: (neg, line) for n, _, neg, line in rule_lines(text)}
    if number not in lines:
        return 'not_rule_line'
    negative, line = lines[number]
    if negative:
        return 'negated_line'
    if not any(re.fullmatch(p, word) for _, p in audit.names(line, negation=False)):
        return 'shape'
    if not any(re.fullmatch(p, word) for _, p in audit.names(line)):
        return 'negated'
    edge = '[^A-Za-z0-9_]'
    touched = git(repo, 'log', '--format=%H', '-n', '1', '-G', f'(^|{edge}){word}({edge}|$)',
                  *window(repo, parent, audit.NAME_HISTORY), *code_spec(), check=False).stdout.strip()
    return 'presence' if touched else 'window'


def stale(result):
    return [f for f in result['findings'] if f['kind'] == 'stale_name']


def audit_repo(entry, repo):
    _VOCAB.clear()
    started = time.monotonic()
    head = stale(audit.run(repo))
    seconds = round(time.monotonic() - started, 2)
    found = [dict(f, at=entry['sha']) for f in head]
    cands, scanned, with_candidates = [], 0, 0
    for commit, parent, removed, added in fixes(repo, entry['sha']):
        scanned += 1
        words = candidates(repo, parent, removed, added)
        if not words:
            continue
        with_candidates += 1
        if with_candidates > FIX_CAP:
            continue
        tree = repo.parent / f'{repo.name}-at'
        git(repo, 'worktree', 'add', '--quiet', '--detach', str(tree), parent)
        try:
            before = stale(audit.run(tree))
        finally:
            git(repo, 'worktree', 'remove', '--force', str(tree))
        found += [dict(f, at=parent) for f in before]
        for word, (path, number, text, since) in sorted(words.items()):
            flagged = any(matches(f, word) for f in before)
            cands.append(dict(repo=entry['repo'], fix=commit, parent=parent, file=path, line=number, word=word,
                              written_in=since, text=text.strip()[:300], flagged=flagged,
                              reason=None if flagged else reason(repo, parent, path, number, word)))
    return dict(repo=entry['repo'], sha=entry['sha'], seconds=seconds, head_findings=len(head),
                fixes_scanned=scanned, fixes_with_candidates=with_candidates,
                fixes_capped=max(0, with_candidates - FIX_CAP)), found, cands


def subset(items, cap, salt):
    if len(items) <= cap:
        return sorted(items)
    return sorted(random.Random(f'{SEED}-{salt}').sample(sorted(items), cap))


def run(name, origin=ORIGIN, results=RESULTS):
    fixture = frozen()
    folder = results / name
    folder.mkdir(parents=True)
    (folder / 'repos').mkdir()
    repos, findings, cands, unavailable = [], {}, [], []
    sample = fixture['sample']
    total = min(sample['sample_size'], len(sample['repos']))
    for entry in sample['repos']:
        if len(repos) == total:
            break
        dest = folder / 'repos' / entry['repo'].replace('/', '__')
        print(f'{len(repos) + len(unavailable) + 1}/{len(sample["repos"])} {entry["repo"]}', flush=True)
        if clone(entry, dest, origin) is None:
            unavailable.append(entry['repo'])
            shutil.rmtree(dest, ignore_errors=True)
            if len(unavailable) > UNAVAILABLE_LIMIT:
                raise RuntimeError('Too many unavailable repositories; stopping for review')
            continue
        summary, found, more = audit_repo(entry, dest)
        repos.append(summary)
        for f in found:
            key = sha256(f'{entry["repo"]} {f["name"]} {f["removed_in"]}')[:12]
            findings.setdefault(key, dict(id=key, repo=entry['repo'], at=f['at'], name=f['name'], places=f['places'],
                                          removed_in=f['removed_in'], date=f['date']))
        cands += more
    for c in cands:
        c['id'] = sha256(f'{c["repo"]} {c["fix"]} {c["file"]} {c["line"]} {c["word"]}')[:12]
    write = lambda n, d: (folder / n).write_text(json.dumps(d, indent=2, ensure_ascii=False) + '\n')
    write('repos.json', dict(repos=repos, unavailable=unavailable))
    write('findings.json', list(findings.values()))
    write('candidates.json', cands)
    write('labels.json', {
        'findings': {k: dict(label=None, note='') for k in subset(findings, LABEL_CAP['findings'], 'findings')},
        'candidates': {c: dict(label=None, note='') for c in subset([c['id'] for c in cands],
                                                                     LABEL_CAP['candidates'], 'candidates')}})
    print(f'{len(repos)} repositories, {len(unavailable)} unavailable, {len(findings)} findings, '
          f'{len(cands)} candidates. Label {folder / "labels.json"}, then report.')


def report(name, results=RESULTS):
    fixture = frozen()
    folder = results / name
    load = lambda n: json.loads((folder / n).read_text())
    repos, findings, cands, labels = load('repos.json'), load('findings.json'), load('candidates.json'), load('labels.json')
    for kind in ('findings', 'candidates'):
        for key, value in labels[kind].items():
            if value['label'] not in LABELS[kind] or not value['note'].strip():
                raise ValueError(f'{kind} {key}: label it with one of {", ".join(LABELS[kind])} and a note')
    by_id = {c['id']: c for c in cands}
    f_labels = [labels['findings'][f['id']]['label'] for f in findings if f['id'] in labels['findings']]
    confirmed = [by_id[k] for k, v in labels['candidates'].items() if v['label'] == 'confirmed']
    seconds = [r['seconds'] for r in repos['repos']]
    summary = dict(
        repositories=len(repos['repos']), unavailable=repos['unavailable'],
        q1=dict(findings=len(findings), labelled=len(f_labels),
                labels={k: f_labels.count(k) for k in LABELS['findings']},
                precision=round(f_labels.count('stale') / len(f_labels), 3) if f_labels else None),
        q2=dict(candidates=len(cands), labelled=len(labels['candidates']), confirmed=len(confirmed),
                flagged=sum(c['flagged'] for c in confirmed),
                missed={r: sum(1 for c in confirmed if c['reason'] == r) for r in MISS_REASONS}),
        q3=dict(median_seconds=statistics.median(seconds) if seconds else None, max_seconds=max(seconds, default=None),
                over_30_seconds=sum(s > 30 for s in seconds)),
    )
    strip = lambda c: {k: v for k, v in c.items() if k != 'text'}
    evidence = dict(run=fixture['run'], sample_sha256=fixture['sample_sha256'],
                    detector_sha256=fixture['detector_sha256'], runner_sha256=fixture['runner_sha256'],
                    summary=summary, repos=repos['repos'],
                    findings=[dict(f, **labels['findings'].get(f['id'], {})) for f in findings],
                    candidates=[dict(strip(c), **labels['candidates'][c['id']]) for c in cands
                                if c['id'] in labels['candidates']])
    (folder / 'evidence.json').write_text(json.dumps(evidence, indent=2, ensure_ascii=False) + '\n')
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return evidence


def show():
    fixture = frozen()
    s = fixture['sample']
    used = min(s['sample_size'], len(s['repos']))
    print(f'{fixture["run"]} frozen {fixture["frozen"]}: {used} repositories + {len(s["repos"]) - used} reserves '
          f'(planned {s["sample_size"]} + {s["reserves"]}), chosen {s["selected"]} from {s["counts"]["pool"]} '
          f'search results')
    for i, r in enumerate(s['repos']):
        role = 'sample' if i < s['sample_size'] else 'reserve'
        print(f'  {role:7} {r["repo"]} {r["sha"][:10]} · {r["commits"]} commits · rules since {r["rule_since"]}')
    print('No model calls. A run clones these repositories (network) into ignored evals/results.')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('step', choices=['plan', 'freeze', 'run', 'report'])
    parser.add_argument('name', nargs='?')
    args = parser.parse_args()
    if args.step in ('run', 'report') and not (args.name and args.name.replace('-', '_').isidentifier()):
        parser.error('Give a new run name, e.g. stale01')
    {'plan': show, 'freeze': freeze, 'run': lambda: run(args.name), 'report': lambda: report(args.name)}[args.step]()


if __name__ == '__main__':
    main()
