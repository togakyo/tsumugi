"""stale-03: independent labels for the stale-name check.

Candidates are found without the detector. A candidate is any word of three or more characters, in any line of a
rule file at the frozen commit, that is absent from the code now but was in the code when that line was written
(git blame). A labeller who cannot see any detector output labels every candidate. Only then does `reveal` run the
detector and report recall, precision and misses by cause. Two sets are reported separately: stale-02's five
revisions, which the current detector was never tuned on, and stale-01's 17, which motivated its last changes.

  plan          print the frozen plan (no network)
  freeze        write stale-03.json once, before any sheet exists
  sheet NAME    build the candidate sheet and an empty label sheet from the pinned clones (no network)
  reveal NAME   with every label filled in: run the detector, compare, write evidence.json

The clones come from the stale-02 run (evals/results/stale02) and the stale-01 run (evals/results/stale01b/repos).
Only Git reads them; nothing in them is executed."""
import argparse
import hashlib
import json
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import stale01  # noqa: E402  (vocabulary and blame helpers, frozen with stale-01)
from tsumugi import audit  # noqa: E402
from tsumugi.insights import rule_lines  # noqa: E402

PLAN = HERE / 'stale-03.json'
RESULTS = ROOT / 'evals' / 'results'
DETECTOR = ('src/tsumugi/audit.py', 'src/tsumugi/insights.py', 'src/tsumugi/inventory.py', 'src/tsumugi/policy.py',
            'src/tsumugi/textutil.py')
WORD = re.compile(r'(?<![A-Za-z0-9_])[A-Za-z_][A-Za-z0-9_]{2,}(?![A-Za-z0-9_])')
LABELS = {
    'stale': 'The line tells agents to use, follow or rely on this code of the project, and the code is gone at the '
             'frozen commit: removed, or renamed without keeping the name.',
    'prohibited': 'The line forbids, deprecates or replaces it, so its absence is expected.',
    'not_reference': 'Not a reference to the project\'s code: prose, a heading, an example or placeholder, a tool, '
                     'a product or another project, even though the word once appeared in the code.',
    'still_exists': 'The code still exists where the presence check does not look (documentation, generated files, '
                    'another spelling), and the line is still right.',
    'uncertain': 'Cannot be decided from the repository. The note says what is missing.',
}
CAUSES = {
    'not_rule_line': 'The line is a heading, comment, code block, table row or quote, which the check does not read.',
    'negated_line': 'The whole line reads as a prohibition.',
    'shape': 'The extractor does not read the word as a code name.',
    'negated': 'The extractor reads it, but the negation filter drops it.',
    'limit': 'The name is beyond the 200 names the check judges.',
    'window': 'The code left more than 2,000 commits before the frozen commit.',
    'presence': 'Extracted, within the limit and the window, yet not flagged.',
}


def sets():
    stale02 = json.loads((HERE / 'stale-02.json').read_text())['sample']
    stale01_repos = json.loads((HERE / 'sample.json').read_text())['repos'][:17]
    return {'heldout': {r: dict(sha=s, clone=f'evals/results/stale02/{r.replace("/", "__")}') for r, s in stale02.items()},
            'development': {r['repo']: dict(sha=r['sha'], clone=f'evals/results/stale01b/repos/{r["repo"].replace("/", "__")}')
                            for r in stale01_repos}}


def sha(path):
    return hashlib.sha256((ROOT / path).read_bytes()).hexdigest()


def plan():
    return dict(
        run='stale-03', frozen='2026-12-23',
        question='Labelled without seeing the detector, which rule references name code that is gone, and how many '
                 'does the stale-name check flag?',
        sets=sets(), word=WORD.pattern, labels=LABELS, causes=CAUSES,
        detector_sha256={p: sha(p) for p in DETECTOR},
        runner_sha256={p: sha(p) for p in ('evals/stale/stale03.py', 'evals/stale/stale01.py')},
        rules=[
            'The labeller sees the candidate sheet, the task definitions and the pinned clones. The labeller never runs '
            'tsumugi audit, and never reads detector output: no evidence, findings, labels or candidates files from '
            'earlier runs, docs/stale-01*, docs/stale-02*, docs/validation-03.md or docs/audit-timing.json.',
            'Every candidate gets one label and a note. uncertain is counted apart from the others.',
            'reveal runs only when every label is filled. Findings that match no candidate are listed for a '
            'second labelling pass, which can see the detector output; they are reported apart from the blind labels.',
            'Recall is flagged stale candidates over stale candidates. Precision is flagged candidates labelled stale '
            'over flagged candidates. Both are reported per set; the sets are never pooled.',
            'A detector change after reveal makes a new study. stale-03 is never rewritten.',
        ])


def frozen(detector=True):
    data = json.loads(PLAN.read_text())
    current = json.loads(json.dumps(plan()))
    changed = sorted(k for k in set(data) | set(current) if data.get(k) != current.get(k)
                     and (detector or k != 'detector_sha256'))
    if changed:
        raise ValueError(f'stale-03 inputs changed since freezing: {", ".join(changed)}. Use a new study.')
    return data


def freeze():
    with PLAN.open('x') as output:
        output.write(json.dumps(plan(), indent=2, ensure_ascii=False) + '\n')


def checkout(repo, expected):
    head = subprocess.run(['git', '-c', 'core.hooksPath=/dev/null', 'rev-parse', 'HEAD'], cwd=repo,
                          capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(['git', '-c', 'core.hooksPath=/dev/null', 'status', '--porcelain', '--untracked-files=no'],
                           cwd=repo, capture_output=True, text=True).stdout.strip()
    if head != expected or dirty:
        raise ValueError(f'{repo.name} is not a clean checkout of {expected}')


def candidates(repo):
    """(path, line, word, written_in, text) for words absent from the code at HEAD that were in it when their
    rule-file line was written."""
    stale01._VOCAB.clear()
    now = stale01.vocabulary(repo, 'HEAD')
    out = []
    for f in audit.collect(repo):
        lines = f['text'].splitlines()
        absent = {n: sorted({w for w in WORD.findall(line) if w not in now}) for n, line in enumerate(lines, 1)}
        absent = {n: ws for n, ws in absent.items() if ws}
        origin = stale01.written(repo, 'HEAD', f['path'], set(absent)) if absent else {}
        for n, words in absent.items():
            if n in origin:
                then = stale01.vocabulary(repo, origin[n])
                out += [(f['path'], n, w, origin[n], lines[n - 1]) for w in words if w in then]
    return out


def ident(*parts):
    return hashlib.sha256(' '.join(map(str, parts)).encode()).hexdigest()[:12]


def sheet(name, results=RESULTS):
    data = frozen()
    folder = results / name
    folder.mkdir(parents=True)
    rows = []
    for group, repos in data['sets'].items():
        for repo, spec in repos.items():
            clone = (ROOT / spec['clone']).resolve()
            checkout(clone, spec['sha'])
            for path, line, word, written, text in candidates(clone):
                rows.append(dict(id=ident(group, repo, path, line, word), set=group, repo=repo, sha=spec['sha'],
                                 clone=spec['clone'], file=path, line=line, word=word, written_in=written,
                                 text=text.strip()[:400]))
    (folder / 'sheet.json').write_text(json.dumps(dict(labels=data['labels'], candidates=rows), indent=2,
                                                   ensure_ascii=False) + '\n')
    (folder / 'labels.json').write_text(json.dumps({r['id']: dict(label=None, note='') for r in rows}, indent=2) + '\n')
    return rows


def judged(repo):
    """The names the detector judges, in its own order and limit, and the rule lines it reads."""
    lines = [(f['path'], number, line) for f in audit.collect(repo)
             for number, _, negative, line in rule_lines(f['text'], max_length=None) if not negative]
    names = []
    for _, _, line in sorted(lines, key=lambda item: len(item[2]) > 500):
        for name, _ in audit.names(line):
            if name not in names:
                names.append(name)
    return set(names[:audit.NAME_LIMIT])


def cause(repo, row, checked):
    text = (repo / row['file']).read_text(encoding='utf-8', errors='replace')
    read = {n: (negative, line) for n, _, negative, line in rule_lines(text, max_length=None)}
    if row['line'] not in read:
        return 'not_rule_line'
    negative, line = read[row['line']]
    if negative:
        return 'negated_line'
    match = lambda pairs: [n for n, p in pairs if re.fullmatch(p, row['word'])]
    if not match(audit.names(line, negation=False)):
        return 'shape'
    named = match(audit.names(line))
    if not named:
        return 'negated'
    if not set(named) & checked:
        return 'limit'
    edge = '[^A-Za-z0-9_]'
    span = stale01.window(repo, 'HEAD', audit.NAME_HISTORY)
    touched = stale01.git(repo, 'log', '--format=%H', '-n', '1', '-G', f'(^|{edge}){row["word"]}({edge}|$)', *span,
                          *stale01.code_spec(), check=False).stdout.strip()
    return 'presence' if touched else 'window'


def reveal(name, results=RESULTS):
    data = frozen()
    folder = results / name
    rows = json.loads((folder / 'sheet.json').read_text())['candidates']
    labels = json.loads((folder / 'labels.json').read_text())
    for row in rows:
        value = labels.get(row['id'], {})
        if value.get('label') not in LABELS or not str(value.get('note', '')).strip():
            raise ValueError(f'Label {row["id"]} with one of {", ".join(LABELS)} and a note before reveal')
    by_repo = defaultdict(list)
    for row in rows:
        by_repo[(row['set'], row['repo'])].append(row)
    findings, coverage = [], {}
    for group, repos in data['sets'].items():
        for repo, spec in repos.items():
            clone = (ROOT / spec['clone']).resolve()
            checkout(clone, spec['sha'])
            result = audit.run(clone)
            coverage[repo] = result['name_check']
            flagged = [f for f in result['findings'] if f['kind'] == 'stale_name']
            checked = judged(clone)
            mine = by_repo[(group, repo)]
            for f in flagged:
                pattern = audit._PLACEHOLDER.sub('[A-Za-z0-9_]+', f['name'])
                hits = [r['id'] for r in mine if re.fullmatch(pattern, r['word']) and f"{r['file']}:{r['line']}" in f['places']]
                findings.append(dict(set=group, repo=repo, name=f['name'], places=f['places'], removed_in=f['removed_in'],
                                     candidates=hits))
            hit = {i for f in findings if f['repo'] == repo for i in f['candidates']}
            for row in mine:
                row['flagged'] = row['id'] in hit
                row['label'], row['note'] = labels[row['id']]['label'], labels[row['id']]['note']
                row['cause'] = None if row['flagged'] or row['label'] != 'stale' else cause(clone, row, checked)
    summary = {}
    for group in data['sets']:
        mine = [r for r in rows if r['set'] == group]
        stale = [r for r in mine if r['label'] == 'stale']
        matched = [f for f in findings if f['set'] == group and f['candidates']]
        good = [f for f in matched if any(labels[i]['label'] == 'stale' for i in f['candidates'])]
        summary[group] = dict(
            candidates=len(mine), labels={k: sum(r['label'] == k for r in mine) for k in LABELS},
            stale=len(stale), flagged_stale=sum(r['flagged'] for r in stale),
            recall=round(sum(r['flagged'] for r in stale) / len(stale), 3) if stale else None,
            findings=sum(f['set'] == group for f in findings), findings_matched=len(matched),
            precision=round(len(good) / len(matched), 3) if matched else None,
            unmatched_findings=sum(f['set'] == group and not f['candidates'] for f in findings),
            missed={c: sum(r['cause'] == c for r in stale) for c in CAUSES})
    evidence = dict(run=data['run'], detector_sha256=data['detector_sha256'], runner_sha256=data['runner_sha256'],
                    summary=summary, coverage=coverage, findings=findings,
                    candidates=[{k: v for k, v in r.items() if k not in ('text', 'clone')} for r in rows])
    (folder / 'evidence.json').write_text(json.dumps(evidence, indent=2, ensure_ascii=False) + '\n')
    return evidence


def show():
    data = plan()
    for group, repos in data['sets'].items():
        print(f'{group}: {len(repos)} revisions')
        for repo, spec in repos.items():
            print(f"  {repo} {spec['sha'][:10]}")
    print('Labels:', ', '.join(data['labels']), '· No network, no model.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('step', choices=['plan', 'freeze', 'sheet', 'reveal'])
    parser.add_argument('name', nargs='?')
    args = parser.parse_args()
    if args.step in ('sheet', 'reveal') and not (args.name and args.name.isidentifier()):
        parser.error('Give a new run name, e.g. stale03')
    {'plan': show, 'freeze': freeze, 'sheet': lambda: sheet(args.name),
     'reveal': lambda: print(json.dumps(reveal(args.name)['summary'], indent=2))}[args.step]()
