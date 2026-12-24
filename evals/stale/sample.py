"""stale-01 sample: public repositories with a root AGENTS.md or CLAUDE.md, chosen from metadata only.

Network: GitHub code search, GraphQL and REST through an authenticated gh CLI. Nothing is cloned and the
detector is never run here, so the choice cannot depend on what it would find. Writes sample.json once."""
import json
import random
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / 'sample.json'
SELECTED = '2026-12-23'
QUERIES = ('filename:AGENTS.md path:/', 'filename:CLAUDE.md path:/')
PAGES, PER_PAGE = 10, 100           # the first 1,000 results per query (the API maximum), in GitHub's order
RULES = ('AGENTS.md', 'CLAUDE.md')
CRITERIA = dict(
    fork=False, archived=False, template=False, license_required=True,
    max_disk_kb=50_000,              # full clones stay small
    min_stars=100,                   # used by others, so its rules are maintained
    pushed_within_days=90,           # still active
    min_commits=300,                 # enough history for code to change under the rules
    rule_age_days=180,               # the oldest root rule file is at least this old
)
SAMPLE, RESERVE = 20, 10            # reserves replace unavailable repositories, in order
SEED = 20261223
EXCLUDE = {'androidx/androidx'}     # the design case
ATTEMPTS = [
    '2026-12-23: 10 pages of 30 per query gave 594 repositories, 17 passing the metadata criteria and 12 with rules '
    'old enough, short of 20 plus 10 reserves. Before any clone or audit, the pool was widened to the API maximum '
    '(10 pages of 100). Criteria, seed and sizes unchanged; the first list was discarded.',
]
NAME = re.compile(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+')


def gh(*args):
    proc = subprocess.run(['gh', 'api', *args], capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f'gh api {args[0]} failed: {proc.stderr.strip()[:200]}')
    return proc.stdout


def search():
    found, pages = [], 0
    for query in QUERIES:
        for page in range(1, PAGES + 1):
            data = json.loads(gh('-X', 'GET', 'search/code', '-f', f'q={query}', '-f', f'per_page={PER_PAGE}',
                                 '-f', f'page={page}'))
            pages += 1
            found += [i['repository']['full_name'] for i in data['items'] if i['path'] in RULES]
            time.sleep(7)  # code search allows 10 requests a minute
            if len(data['items']) < PER_PAGE:
                break
    return list(dict.fromkeys(found)), pages


FIELDS = ('nameWithOwner isFork isArchived isTemplate isPrivate diskUsage stargazerCount pushedAt '
          'licenseInfo { spdxId } defaultBranchRef { name target { ... on Commit { oid history { totalCount } } } } '
          'agents: object(expression: "HEAD:AGENTS.md") { id } claude: object(expression: "HEAD:CLAUDE.md") { id }')


def metadata(repos):
    out = {}
    for start in range(0, len(repos), 40):
        batch = [r for r in repos[start:start + 40] if NAME.fullmatch(r)]
        query = 'query {' + ' '.join(
            f'r{i}: repository(owner: "{r.split("/")[0]}", name: "{r.split("/")[1]}") {{ {FIELDS} }}'
            for i, r in enumerate(batch)) + '}'
        proc = subprocess.run(['gh', 'api', 'graphql', '-f', f'query={query}'], capture_output=True, text=True,
                              timeout=120)
        data = json.loads(proc.stdout or '{}').get('data') or {}
        for i, r in enumerate(batch):
            if data.get(f'r{i}'):
                out[r] = data[f'r{i}']
    return out


def qualifies(m, now, criteria=CRITERIA):
    branch = m['defaultBranchRef']
    pushed = datetime.fromisoformat(m['pushedAt'].replace('Z', '+00:00'))
    return (not m['isFork'] and not m['isArchived'] and not m['isTemplate'] and not m['isPrivate']
            and m['licenseInfo'] is not None and m['licenseInfo']['spdxId'] not in (None, 'NOASSERTION')
            and m['diskUsage'] <= criteria['max_disk_kb'] and m['stargazerCount'] >= criteria['min_stars']
            and now - pushed <= timedelta(days=criteria['pushed_within_days'])
            and branch and branch['target'].get('history', {}).get('totalCount', 0) >= criteria['min_commits']
            and (m['agents'] or m['claude']))


def oldest(repo, branch, path):
    """Date of the oldest commit on the default branch that touched path."""
    head = subprocess.run(['gh', 'api', '-i', f'repos/{repo}/commits?path={path}&sha={branch}&per_page=1'],
                          capture_output=True, text=True, timeout=120).stdout
    last = re.search(r'[?&]page=(\d+)>; rel="last"', head)
    body = head.split('\r\n\r\n', 1)[-1] if '\r\n\r\n' in head else head.split('\n\n', 1)[-1]
    if last:
        body = gh(f'repos/{repo}/commits?path={path}&sha={branch}&per_page=1&page={last.group(1)}')
    rows = json.loads(body or '[]')
    return rows[0]['commit']['committer']['date'][:10] if rows else None


def main():
    if OUT.exists():
        sys.exit(f'{OUT.name} exists. The sample is chosen once; never rewrite it.')
    now = datetime.fromisoformat(SELECTED).replace(tzinfo=timezone.utc) + timedelta(days=1)
    me = gh('user', '--jq', '.login').strip().lower()
    pool, pages = search()
    own = [r for r in pool if r.split('/')[0].lower() == me or r.lower() in EXCLUDE]
    pool = [r for r in pool if r not in own]
    meta = metadata(pool)
    passed = sorted(r for r, m in meta.items() if qualifies(m, now))
    order = passed[:]
    random.Random(SEED).shuffle(order)
    chosen, too_new, checked = [], 0, 0
    for repo in order:
        if len(chosen) == SAMPLE + RESERVE:
            break
        m = meta[repo]
        branch = m['defaultBranchRef']['name']
        rules = [p for p, key in zip(RULES, ('agents', 'claude')) if m[key]]
        dates = [d for d in (oldest(repo, branch, p) for p in rules) if d]
        checked += 1
        if not dates or now - datetime.fromisoformat(min(dates)).replace(tzinfo=timezone.utc) < timedelta(
                days=CRITERIA['rule_age_days']):
            too_new += 1
            continue
        chosen.append(dict(repo=m['nameWithOwner'], branch=branch, sha=m['defaultBranchRef']['target']['oid'],
                           stars=m['stargazerCount'], disk_kb=m['diskUsage'], license=m['licenseInfo']['spdxId'],
                           commits=m['defaultBranchRef']['target']['history']['totalCount'], rules=rules,
                           rule_since=min(dates)))
    record = dict(selected=SELECTED, attempts=ATTEMPTS, queries=list(QUERIES), pages_per_query=PAGES, per_page=PER_PAGE,
                  criteria=CRITERIA, seed=SEED, sample_size=SAMPLE, reserves=RESERVE,
                  counts=dict(search_pages=pages, pool=len(pool) + len(own), excluded_own_or_design=len(own),
                              with_metadata=len(meta), passed_metadata=len(passed), age_checked=checked,
                              rule_too_new=too_new, chosen=len(chosen)),
                  repos=chosen)
    OUT.write_text(json.dumps(record, indent=2) + '\n')
    print(json.dumps(record['counts']))


if __name__ == '__main__':
    main()
