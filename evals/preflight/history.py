"""preflight-01: does the task check hold up on real commit subjects? Offline, no model.

A commit subject stands in for the task, and the rule files at the commit's parent for the guidance.
  freeze        write preflight-01.json once, before any run
  run RUN       compare the detector before and after the wording change; write a sheet without saying which one warned
  report RUN    summarize once every label in the sheet is filled in
Clones left by stale-01 and stale-02 are read with Git only. Nothing in them runs. stale-04 clones are never read."""
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from tsumugi import audit, preflight  # noqa: E402

PLAN, RESULTS = HERE / 'preflight-01.json', ROOT / 'evals/results'
OLD = '829511e'  # the last revision before the wording change
RULES = re.compile(r'(?:AGENTS\.md|CLAUDE\.md|\.claude/CLAUDE\.md|GEMINI\.md|\.github/copilot-instructions\.md'
                   r'|\.github/instructions/.+\.instructions\.md|\.claude/rules/.+\.md)\Z')
LABELS = dict(correct='The commit retires, replaces or relaxes something this line tells agents to use or require.',
              false='The line still holds after the commit, or is about something else.',
              uncertain='The commit and the line do not settle it.')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git(repo, *args):
    return subprocess.run(['git', '-c', 'core.hooksPath=/dev/null', *args], cwd=repo, capture_output=True, text=True,
                          encoding='utf-8', errors='replace', check=True, timeout=120).stdout


def clones():
    return sorted(p for base in (RESULTS / 'stale01b/repos', RESULTS / 'stale02') for p in base.iterdir()
                  if (p / '.git').exists())


def plan():
    return dict(
        question='Do the added wordings find real conflicts without adding more false warnings?',
        task='Subject of each non-merge commit whose parent has a rule file, without a trailing (#number).',
        guidance='Rule files at the parent, as preflight reads them. Nested rule files are not read.',
        old=OLD, labels=LABELS, rules=RULES.pattern,
        reference='Independent of the detector: the subject and a rule line removed by the same commit share a '
                  'code-shaped name that no added rule line contains. Recall counts the lines warned about.',
        decisions='Fewer than 10 judged warnings: precision not measurable. Remove an added wording whose false '
                  'warnings are at least its correct ones.',
        limits='The labeller is the session that wrote the change and sees every warning, not which detector gave it. '
               'Subjects are shorter than real tasks. The repositories were used to develop the audit, not preflight.',
        repos={p.name: git(p, 'rev-parse', 'HEAD').strip() for p in clones()},
        sha256={str(p.relative_to(ROOT)): digest(p) for p in
                (Path(__file__).resolve(), ROOT / 'src/tsumugi/preflight.py', ROOT / 'src/tsumugi/insights.py',
                 ROOT / 'src/tsumugi/audit.py')})


def old_detector():
    source = subprocess.run(['git', 'show', f'{OLD}:src/tsumugi/preflight.py'], cwd=ROOT, capture_output=True,
                            check=True).stdout
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'old.py'
        path.write_bytes(source)
        spec = importlib.util.spec_from_file_location('tsumugi.preflight_old', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


def removed_names(repo, sha):
    """Code-shaped names on rule lines the commit removed and did not write again: {(path, line): names}."""
    out, path, number, added = {}, '', 0, []
    for line in git(repo, 'show', '--format=', '--no-ext-diff', '--no-textconv', '--no-renames', '--no-color', '-U0',
                    sha).splitlines():
        if line.startswith('--- '):
            path = line[6:] if line.startswith('--- a/') else ''
        elif line.startswith('@@'):
            number = int(re.match(r'@@ -(\d+)', line)[1])
        elif line.startswith('-') and RULES.match(path):
            if found := {n for n, p in audit.names(line[1:]) if n == p}:
                out[path, number] = found
            number += 1
        elif line.startswith('+') and not line.startswith('+++'):
            added.append(line)
    text = set(re.findall(r'\w+', '\n'.join(added)))
    return {k: v - text for k, v in out.items() if v - text}


def scan(repo, old):
    rows, refs, count = [], [], Counter()
    touched = set(git(repo, 'log', '--no-merges', '--format=%H', '--', '*.md').split())
    for entry in git(repo, 'log', '--no-merges', '--format=%H%x09%P%x09%s').splitlines():
        sha, parent, subject = entry.split('\t', 2)
        task = re.sub(r'\s*\(#\d+\)\s*$', '', subject).strip()[:preflight.MAX_TASK]
        count['commits'] += 1
        changes = {'old': bool(list(old._changes(task))), 'new': bool(list(preflight._changes(task)))}
        if not task or not (any(changes.values()) or sha in touched):
            continue
        try:
            files = [p for p in git(repo, 'ls-tree', '-r', '--name-only', '-z', parent).split('\0') if RULES.match(p)]
        except subprocess.CalledProcessError:
            count['no_parent'] += 1  # the edge of the shallow history
            continue
        if not files:
            continue
        for k, v in changes.items():
            count[f'{k}_subjects'] += v
        hits = {'old': set(), 'new': set()}
        texts = {p: git(repo, 'show', f'{parent}:{p}') for p in files} if any(changes.values()) else {}
        for path, text in texts.items():
            for k, module in (('old', old), ('new', preflight)):
                hits[k] |= {(path, h['line']) for h in module.conflicts(task, text)}
        for path, number in sorted(hits['old'] | hits['new']):
            rows.append(dict(repo=repo.name, sha=sha, path=path, line=number, task=task,
                             rule=texts[path].splitlines()[number - 1].strip(),
                             by=[k for k in hits if (path, number) in hits[k]]))
        if sha in touched:
            words = set(re.findall(r'\w+', task))
            for (path, number), found in removed_names(repo, sha).items():
                if shared := sorted(found & words):
                    refs.append(dict(repo=repo.name, sha=sha, path=path, line=number, names=shared, task=task,
                                     by=[k for k in hits if (path, number) in hits[k]]))
    return dict(repo=repo.name, **count), rows, refs


def run(folder):
    if json.loads(PLAN.read_text()) != json.loads(json.dumps(plan())):
        raise ValueError('Inputs changed since freezing. Use a new study.')
    folder.mkdir(parents=True)
    old = old_detector()
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda r: scan(r, old), clones()))
    rows = [r for _, found, _ in results for r in found]
    save = lambda name, data: (folder / name).write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n')
    save('raw.json', dict(counts=[c for c, _, _ in results], rows=rows, references=[r for *_, x in results for r in x]))
    save('sheet.json', [dict({k: v for k, v in r.items() if k != 'by'}, id=i, label='', note='') for i, r in enumerate(rows)])
    total = sum((Counter({k: v for k, v in c.items() if k != 'repo'}) for c, _, _ in results), Counter())
    print(dict(total), 'warnings to label', len(rows), 'references', sum(len(x) for *_, x in results))


def summarize(rows, sheet, references):
    if any(s['label'] not in LABELS for s in sheet) or [s['id'] for s in sheet] != list(range(len(rows))):
        raise ValueError('Label every warning first')
    out = {}
    for k in ('old', 'new'):
        mine = [(r, s['label']) for r, s in zip(rows, sheet) if k in r['by']]
        out[k] = dict(Counter(label for _, label in mine), warnings=len(mine),
                      commits=len({(r['repo'], r['sha']) for r, _ in mine}),
                      references_found=sum(k in r['by'] for r in references))
    return dict(out, references=len(references))


def report(folder):
    raw, sheet = json.loads((folder / 'raw.json').read_text()), json.loads((folder / 'sheet.json').read_text())
    summary = summarize(raw['rows'], sheet, raw['references'])
    keep = ('repo', 'sha', 'path', 'line', 'by')  # no upstream text
    evidence = dict(plan_sha256=digest(PLAN), summary=summary, counts=raw['counts'],
                    warnings=[dict({k: r[k] for k in keep}, label=s['label'], note=s['note'])
                              for r, s in zip(raw['rows'], sheet)],
                    references=[dict({k: r[k] for k in keep}, names=r['names']) for r in raw['references']])
    (folder / 'evidence.json').write_text(json.dumps(evidence, indent=2, ensure_ascii=False) + '\n')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    if sys.argv[1:] == ['freeze']:
        with PLAN.open('x') as f:
            f.write(json.dumps(plan(), indent=2, ensure_ascii=False) + '\n')
    elif len(sys.argv) == 3 and sys.argv[1] in ('run', 'report') and sys.argv[2].isidentifier():
        {'run': run, 'report': report}[sys.argv[1]](RESULTS / sys.argv[2])
    else:
        sys.exit(__doc__)
