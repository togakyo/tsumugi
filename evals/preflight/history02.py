"""preflight-02: the task check on repositories it was not tuned on. No model.

  sample        choose repositories from the metadata stale-04 saved and did not use; writes sample-02.json once
  freeze        write preflight-02.json once
  clone RUN     fetch the sample (network; ask the user first). Bare clones, so nothing is checked out or run
  run RUN       compare both detectors; write a sheet without saying which one warned
  report RUN    summarize once every label is filled in"""
import json
import math
import random
import shutil
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'stale')]
import history as first  # noqa: E402

SAMPLE, PLAN, RESULTS, ROOT = HERE / 'sample-02.json', HERE / 'preflight-02.json', first.RESULTS, first.ROOT
SIZE, MAX_DISK_KB, PER_OWNER, SEED = 60, 30_000, 1, 20261225
COMMITS_PER_REPO = 5  # labelled per repository, so that one project cannot decide the result
MIN_JUDGED, KEEP, NARROW = 10, 0.5, 0.2
SOURCES = ('evals/preflight/history02.py', 'evals/preflight/history.py', 'src/tsumugi/preflight.py',
           'src/tsumugi/insights.py', 'src/tsumugi/audit.py')


def save(path, data, new=False):
    with path.open('x' if new else 'w') as out:
        out.write(json.dumps(data, indent=2, ensure_ascii=False) + '\n')


def sample():
    import sample04
    base, now = sample04.base, datetime(2026, 12, 24, tzinfo=timezone.utc)
    meta = {r: m for r, m in map(json.loads, (sample04.CACHE / 'full.jsonl').read_text().splitlines()) if m}
    known = {r['repo'].lower() for r in json.loads(sample04.OUT.read_text())['repos']} | sample04.used()
    pool = sorted(m['nameWithOwner'] for m in meta.values() if base.qualifies(m, now, sample04.CRITERIA)
                  and m['nameWithOwner'].lower() not in known and m['diskUsage'] <= MAX_DISK_KB)
    by_name = {m['nameWithOwner']: m for m in meta.values()}
    random.Random(SEED).shuffle(pool)
    owners, chosen = Counter(), []
    for name in pool:
        owner = name.split('/')[0].lower()
        if len(chosen) == SIZE or owners[owner] >= PER_OWNER:
            continue
        owners[owner] += 1
        target = by_name[name]['defaultBranchRef']['target']
        chosen.append(dict(repo=name, sha=target['oid'], commits=target['history']['totalCount'],
                           disk_kb=by_name[name]['diskUsage']))
    save(SAMPLE, dict(source='metadata of stale-04, 2026-12-24, without its 120 repositories', pool=len(pool), seed=SEED,
                      max_disk_kb=MAX_DISK_KB, per_owner=PER_OWNER, disk_kb=sum(r['disk_kb'] for r in chosen),
                      repos=chosen), new=True)
    print(len(pool), 'in the pool,', len(chosen), 'chosen,', round(sum(r['disk_kb'] for r in chosen) / 1000), 'MB')


def plan():
    return dict(old=first.OLD, labels=first.LABELS, commits_per_repo=COMMITS_PER_REPO, seed=SEED,
                decisions=dict(min_judged=MIN_JUDGED, keep=KEEP, narrow=NARROW),
                sha256={p: first.digest(ROOT / p) for p in SOURCES},
                sample_sha256=first.digest(SAMPLE), plan_sha256=first.digest(HERE / 'preflight-02-plan.md'))


def frozen():
    if json.loads(PLAN.read_text()) != json.loads(json.dumps(plan())):
        raise ValueError('Inputs changed since freezing. Use a new study.')


def fetch(entry, repos, origin='https://github.com/'):
    dest = repos / entry['repo'].replace('/', '__')
    if dest.exists():
        return True
    part = dest.with_suffix('.part')
    env = dict(PATH=__import__('os').environ['PATH'], HOME=str(repos), GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null',
               GIT_TERMINAL_PROMPT='0', GIT_LFS_SKIP_SMUDGE='1')
    git = lambda *a: subprocess.run(['git', *a], cwd=part, env=env, check=True, capture_output=True, timeout=600)
    for _ in range(2):
        shutil.rmtree(part, ignore_errors=True)
        part.mkdir(parents=True)
        try:
            git('init', '-q', '--bare')
            git('fetch', '-q', '--no-tags', f'{origin}{entry["repo"]}', entry['sha'])
            git('update-ref', '--no-deref', 'HEAD', entry['sha'])
            part.rename(dest)
            return True
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            continue
    shutil.rmtree(part, ignore_errors=True)
    return False


def clone(folder):
    frozen()
    repos = json.loads(SAMPLE.read_text())['repos']
    with ThreadPoolExecutor(4) as pool:
        done = list(pool.map(lambda r: fetch(r, folder / 'repos'), repos))
    lost = [r['repo'] for r, ok in zip(repos, done) if not ok]
    save(folder / 'lost.json', lost)
    print(sum(done), 'fetched; unavailable:', lost)


def pick(rows, limit=COMMITS_PER_REPO, seed=SEED):
    """At most limit commits per repository, chosen without looking at which detector warned."""
    keep = set()
    for repo in sorted({r['repo'] for r in rows}):
        shas = sorted({r['sha'] for r in rows if r['repo'] == repo})
        keep |= {(repo, s) for s in random.Random(f'{seed}{repo}').sample(shas, min(limit, len(shas)))}
    return [r for r in rows if (r['repo'], r['sha']) in keep]


def run(folder):
    frozen()
    old = first.old_detector()
    repos = sorted(p for p in (folder / 'repos').iterdir() if p.suffix != '.part')
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda r: first.scan(r, old), repos))
    rows = [r for _, found, _ in results for r in found]
    picked = pick(rows)
    save(folder / 'raw.json', dict(counts=[c for c, _, _ in results], all_warnings={
        k: sum(k in r['by'] for r in rows) for k in ('old', 'new')}, rows=picked,
        references=[r for *_, x in results for r in x]), new=True)
    save(folder / 'sheet.json', [dict({k: v for k, v in r.items() if k != 'by'}, id=i, label='', note='')
                                 for i, r in enumerate(picked)], new=True)
    print(len(rows), 'warnings,', len(picked), 'to label')


def wilson(good, total, z=1.96):
    if not total:
        return None
    p, d = good / total, 1 + z * z / total
    mid, half = p + z * z / (2 * total), z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total))
    return [round((mid - half) / d, 3), round((mid + half) / d, 3)]


def verdict(rows, sheet, arm='new'):
    """Per commit: right when any warned line is right, wrong when every judged line is wrong."""
    commits = {}
    for r, s in zip(rows, sheet):
        if arm in r['by'] and s['label'] != 'uncertain':
            commits.setdefault((r['repo'], r['sha']), []).append(s['label'] == 'correct')
    good, total = sum(any(v) for v in commits.values()), len(commits)
    rate = good / total if total else 0
    choice = ('not measurable' if total < MIN_JUDGED else 'keep' if rate >= KEEP else
              'show as something to check' if rate >= NARROW else 'narrow to exact code names')
    return dict(correct_commits=good, judged_commits=total, interval=wilson(good, total), decision=choice)


def report(folder):
    frozen()
    raw, sheet = json.loads((folder / 'raw.json').read_text()), json.loads((folder / 'sheet.json').read_text())
    rows = raw['rows']
    summary = dict(first.summarize(rows, sheet, raw['references']), all_warnings=raw['all_warnings'],
                   commits={k: verdict(rows, sheet, k) for k in ('old', 'new')})
    keep = ('repo', 'sha', 'path', 'line', 'by')  # no upstream text
    save(folder / 'evidence.json', dict(
        plan_sha256=first.digest(PLAN), summary=summary, counts=raw['counts'],
        warnings=[dict({k: r[k] for k in keep}, label=s['label'], note=s['note']) for r, s in zip(rows, sheet)],
        references=[dict({k: r[k] for k in keep}, names=r['names']) for r in raw['references']]))
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    args = sys.argv[1:]
    if args == ['sample']:
        sample()
    elif args == ['freeze']:
        save(PLAN, plan(), new=True)
    elif len(args) == 2 and args[0] in ('clone', 'run', 'report') and args[1].isidentifier():
        {'clone': clone, 'run': run, 'report': report}[args[0]](RESULTS / args[1])
    else:
        sys.exit(__doc__)
