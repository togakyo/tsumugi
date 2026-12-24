"""stale-04 sample: new public repositories with a root AGENTS.md or CLAUDE.md, chosen from metadata only.

Network: GitHub code search, GraphQL and REST through an authenticated gh CLI. Ask the user before running it.
Nothing is cloned and no detector runs here. Search pages are kept in ignored evals/results/sample04, so an
interrupted search resumes. Writes sample-04.json once."""
import json
import random
import sys
import time
from collections import Counter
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


def choose(meta, now, oldest=base.oldest):
    """The first SAMPLE + RESERVE repositories in a fixed random order that pass every check."""
    order = sorted(r for r, m in meta.items() if base.qualifies(m, now, CRITERIA))
    counts = Counter(passed_metadata=len(order))
    random.Random(SEED).shuffle(order)
    chosen, owners = [], Counter()
    for repo in order:
        if len(chosen) == SAMPLE + RESERVE:
            break
        owner = repo.split('/')[0].lower()
        if owners[owner] >= PER_OWNER:
            counts['owner_cap'] += 1
            continue
        m = meta[repo]
        branch = m['defaultBranchRef']['name']
        rules = [p for p, key in zip(base.RULES, ('agents', 'claude')) if m[key]]
        dates = [d for d in (oldest(repo, branch, p) for p in rules) if d]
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
    meta = base.metadata(pool)
    chosen, counts = choose(meta, now)
    disk = sum(r['disk_kb'] for r in chosen[:SAMPLE])
    record = dict(selected=now.date().isoformat(), queries=list(base.QUERIES), sizes=list(SIZES),
                  pages_per_query=base.PAGES, per_page=base.PER_PAGE, criteria=CRITERIA, per_owner=PER_OWNER, seed=SEED,
                  sample_size=SAMPLE, reserves=RESERVE, disk_kb=disk,
                  counts=dict(search_pages=pages, found=len(found), excluded=len(found) - len(pool),
                              with_metadata=len(meta), **counts), repos=chosen)
    OUT.write_text(json.dumps(record, indent=2) + '\n')
    print(json.dumps(dict(record['counts'], disk_mb=round(disk / 1000)), indent=2))


if __name__ == '__main__':
    main()
