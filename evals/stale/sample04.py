"""stale-04 sample: new public repositories with a root AGENTS.md or CLAUDE.md, chosen from metadata only.

Network: GitHub code search, GraphQL and REST through an authenticated gh CLI. Ask the user before running it.
Nothing is cloned and no detector runs here. Search pages are kept in ignored evals/results/sample04, and so are
the answers about each repository, so an interrupted run resumes. Writes sample-04.json once."""
import json
import random
import re
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import sample as base  # noqa: E402

OUT = HERE / 'sample-04.json'
CACHE = HERE.parent / 'results' / 'sample04'
# One query returns at most 1,000 results, so each file name is searched by file size in bytes.
SIZES = ('0..999', '1000..1999', '2000..2999', '3000..4999', '5000..7999', '8000..11999', '12000..19999', '>=20000')
CRITERIA = dict(base.CRITERIA, max_disk_kb=100_000, min_stars=20, min_commits=200, rule_age_days=120)
PER_OWNER = 2
SAMPLE, RESERVE = 100, 20
SEED = 20261224
WORKERS = 4
# Counting commits is slow, so it is asked only about repositories that pass every other check.
LIGHT = base.FIELDS.replace(' target { ... on Commit { oid history { totalCount } } }', '')
GONE = {'NOT_FOUND', 'FORBIDDEN'}   # deleted, renamed away or closed to us: a real answer, not a failure
MAX_UNANSWERED = 0.01               # stop rather than choose from a pool with more unexplained gaps than this


def used():
    """Repositories of earlier studies, which the detector was developed on."""
    first = [r['repo'] for r in json.loads((HERE / 'sample.json').read_text())['repos']]
    return {r.lower() for r in [*first, *json.loads((HERE / 'stale-02.json').read_text())['sample'], *base.EXCLUDE]}


def search(cache=CACHE, pause=7):
    cache.mkdir(parents=True, exist_ok=True)
    found, pages = [], 0
    for q, query in enumerate(base.QUERIES):
        for s, size in enumerate(SIZES):
            for page in range(1, base.PAGES + 1):
                saved = cache / f'{q}-{s}-{page}.json'
                if not saved.exists():
                    data = json.loads(base.gh('-X', 'GET', 'search/code', '-f', f'q={query} size:{size}',
                                              '-f', f'per_page={base.PER_PAGE}', '-f', f'page={page}'))
                    saved.write_text(json.dumps([[i['repository']['full_name'], i['path']] for i in data['items']]))
                    time.sleep(pause)  # code search allows 10 requests a minute
                items = json.loads(saved.read_text())
                pages += 1
                found += [repo for repo, path in items if path in base.RULES]
                if len(items) < base.PER_PAGE:
                    break
    return list(dict.fromkeys(found)), pages


def ask(batch, fields):
    """One GraphQL request: (answers with None for gone repositories, repositories that got no answer)."""
    query = 'query {' + ' '.join(
        f'r{i}: repository(owner: "{r.split("/")[0]}", name: "{r.split("/")[1]}") {{ {fields} }}'
        for i, r in enumerate(batch)) + '}'
    try:
        proc = subprocess.run(['gh', 'api', 'graphql', '-f', f'query={query}'], capture_output=True, text=True,
                              timeout=45)
        reply = json.loads(proc.stdout or '{}')
    except (subprocess.TimeoutExpired, json.JSONDecodeError):
        return {}, batch
    if 'rate limit' in (proc.stderr + json.dumps(reply.get('errors') or [])).lower():
        raise RuntimeError('GitHub rate limit reached. Run again later; saved answers are kept.')
    data = reply.get('data') or {}
    failed, gone = set(), set()
    for error in reply.get('errors') or []:
        path = error.get('path') or [None]
        (gone if error.get('type') in GONE and len(path) == 1 else failed).add(path[0])
    done = {}
    for i, repo in enumerate(batch):
        key = f'r{i}'
        if key in failed:
            continue
        if data.get(key):
            done[repo] = data[key]
        elif key in gone:
            done[repo] = None
    return done, [r for r in batch if r not in done]


def fetch(repos, fields, saved, size, asker=ask, pause=5):
    """Answers for repos, kept in saved. Failed batches are split and retried; what still fails is returned."""
    known = dict(json.loads(line) for line in saved.read_text().splitlines()) if saved.exists() else {}
    left = [r for r in repos if r not in known]
    with ThreadPoolExecutor(WORKERS) as pool, saved.open('a') as out:
        for attempt, width in enumerate((size, max(1, size // 5), 1)):
            if not left:
                break
            if attempt:
                time.sleep(pause)
            missed = []
            for done, failed in pool.map(lambda b: asker(b, fields),
                                         [left[i:i + width] for i in range(0, len(left), width)]):
                for repo, node in done.items():
                    known[repo] = node
                    out.write(json.dumps([repo, node]) + '\n')
                out.flush()
                missed += failed
            left = missed
    return {r: known[r] for r in repos if known.get(r)}, left


def metadata(repos, now, cache=CACHE, asker=ask, pause=5):
    """Full metadata of the repositories that may qualify, and counts that account for every other one."""
    named = [r for r in repos if base.NAME.fullmatch(r)]
    light, lost = fetch(named, LIGHT, cache / 'light.jsonl', 40, asker, pause)
    likely = []
    for repo, m in light.items():
        if not m['defaultBranchRef'] or not m['pushedAt']:
            continue  # an empty repository
        m['defaultBranchRef']['target'] = dict(history=dict(totalCount=CRITERIA['min_commits']))
        if base.qualifies(m, now, CRITERIA):
            likely.append(repo)
    full, lost_full = fetch(likely, base.FIELDS, cache / 'full.jsonl', 5, asker, pause)
    counts = dict(asked=len(named), with_metadata=len(light), unanswered=len(lost), passed_before_commits=len(likely),
                  unanswered_commits=len(lost_full))
    if len(lost) > MAX_UNANSWERED * len(named) or len(lost_full) > MAX_UNANSWERED * len(likely):
        raise RuntimeError(f'Too many repositories got no answer; run again to retry them: {counts}')
    return full, counts


def oldest(repo, branch, path, tries=3, pause=3):
    """base.oldest, but a failed request is retried and then stops the run instead of passing as "no rule"."""
    url = f'repos/{repo}/commits?path={path}&sha={branch}&per_page=1'
    for attempt in range(tries):
        try:
            head = base.gh('-i', url).replace('\r\n', '\n')
            last = re.search(r'[?&]page=(\d+)>; rel="last"', head)
            rows = json.loads(base.gh(f'{url}&page={last.group(1)}') if last else head.split('\n\n', 1)[1])
            return rows[0]['commit']['committer']['date'][:10] if rows else None
        except (RuntimeError, subprocess.TimeoutExpired, json.JSONDecodeError):
            if attempt == tries - 1:
                raise RuntimeError(f'Could not read the history of {path} in {repo}; run again to retry.') from None
            time.sleep(pause)


def choose(meta, now, oldest=oldest):
    """The first SAMPLE + RESERVE repositories in a fixed random order that pass every check."""
    order = sorted(r for r, m in meta.items() if base.qualifies(m, now, CRITERIA))
    counts = Counter(passed_metadata=len(order))
    random.Random(SEED).shuffle(order)
    chosen, owners, dated = [], Counter(), {}

    def dates_of(repo):
        m = meta[repo]
        return [d for d in (oldest(repo, m['defaultBranchRef']['name'], p)
                            for p, key in zip(base.RULES, ('agents', 'claude')) if m[key]) if d]

    for i, repo in enumerate(order):
        if len(chosen) == SAMPLE + RESERVE:
            break
        if i % 24 == 0:  # look ahead in parallel; the order of the checks stays the same
            with ThreadPoolExecutor(WORKERS) as pool:
                dated.update(zip(order[i:i + 24], pool.map(dates_of, order[i:i + 24])))
        owner = repo.split('/')[0].lower()
        if owners[owner] >= PER_OWNER:
            counts['owner_cap'] += 1
            continue
        m = meta[repo]
        branch = m['defaultBranchRef']['name']
        rules = [p for p, key in zip(base.RULES, ('agents', 'claude')) if m[key]]
        dates = dated[repo]
        counts['age_checked'] += 1
        if not dates or now - datetime.fromisoformat(min(dates)).replace(tzinfo=timezone.utc) < timedelta(
                days=CRITERIA['rule_age_days']):
            counts['rule_too_new'] += 1
            continue
        owners[owner] += 1
        chosen.append(dict(repo=m['nameWithOwner'], branch=branch, sha=m['defaultBranchRef']['target']['oid'],
                           stars=m['stargazerCount'], disk_kb=m['diskUsage'], license=m['licenseInfo']['spdxId'],
                           commits=m['defaultBranchRef']['target']['history']['totalCount'], rules=rules,
                           rule_since=min(dates)))
    return chosen, dict(counts, chosen=len(chosen))


def main():
    if OUT.exists():
        sys.exit(f'{OUT.name} exists. The sample is chosen once; never rewrite it.')
    now = datetime.now(timezone.utc)
    me = base.gh('user', '--jq', '.login').strip().lower()
    found, pages = search()
    pool = [r for r in found if r.split('/')[0].lower() != me and r.lower() not in used()]
    meta, asked = metadata(pool, now)
    chosen, counts = choose(meta, now)
    disk = sum(r['disk_kb'] for r in chosen[:SAMPLE])
    record = dict(selected=now.date().isoformat(), queries=list(base.QUERIES), sizes=list(SIZES),
                  pages_per_query=base.PAGES, per_page=base.PER_PAGE, criteria=CRITERIA, per_owner=PER_OWNER, seed=SEED,
                  sample_size=SAMPLE, reserves=RESERVE, disk_kb=disk,
                  counts=dict(search_pages=pages, found=len(found), excluded=len(found) - len(pool),
                              **asked, **counts), repos=chosen)
    OUT.write_text(json.dumps(record, indent=2) + '\n')
    print(json.dumps(dict(record['counts'], disk_mb=round(disk / 1000)), indent=2))


if __name__ == '__main__':
    main()
