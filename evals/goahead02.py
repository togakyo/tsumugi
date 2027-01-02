"""goahead-02: the share of go-ahead requests before and after an instruction, in two of the maintainer's projects.

  python evals/goahead02.py freeze              # pin the plan, before the instruction is applied
  python evals/goahead02.py export              # keep the countable fields of each request (repeat every two weeks)
  python evals/goahead02.py applied A 2027-01-04  # record the day the maintainer applied it
  python evals/goahead02.py score               # after the last day: write the public counts

No text is kept. Requests are classified by the code of one fixed commit, so the product may change meanwhile.
Until the end, only totals are shown."""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import time
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / 'evals/goahead-02.json'
EVIDENCE = ROOT / 'docs/goahead-02-evidence.json'
OUT = ROOT / 'evals/results/goahead02'
SETTINGS = dict(run='goahead-02', rules='786edef', planned=dict(A='2027-01-04', B='2027-01-18'), last='2027-02-14', days=28,
                minimum=30, minimum_model=10)
FILES = dict(runner_sha256='evals/goahead02.py', plan_sha256='docs/goahead-02.md')
STOP = re.compile(r"やめて|止めて|とめて|中止して|戻して|元に戻|取り消|取消|勝手に|頼んでいない|頼んでない|余計な"
                  r"|\b(?:stop|undo|revert|roll ?back)\b", re.I)


def midnight(day):
    return datetime.combine(date.fromisoformat(day), datetime.min.time()).timestamp()


# ---- Reading: one row per request or interruption, without its text ---------------------------------------

def _marks(path, source):
    """When each model answered, and when the person interrupted the agent."""
    from tsumugi.agentlogs import _jsonl
    from tsumugi.normalize import parse_ts
    models, stopped = [], []
    for rec in _jsonl(path):
        payload = rec.get('payload') if isinstance(rec.get('payload'), dict) else {}
        message = rec.get('message') if isinstance(rec.get('message'), dict) else {}
        ts = parse_ts(rec.get('timestamp'))
        model = message.get('model') if source == 'claude-code' else payload.get('model') if rec.get('type') == 'turn_context' else None
        if model and model != '<synthetic>':
            models.append((ts, str(model)))
        if source == 'claude-code' and rec.get('type') == 'user' and not rec.get('isSidechain'):
            content = message.get('content')
            parts = content if isinstance(content, list) else [dict(text=content)]
            if any(str(b.get('text') or '').startswith('[Request interrupted') for b in parts if isinstance(b, dict)):
                stopped.append(ts)
        elif source == 'codex' and rec.get('type') == 'event_msg' and payload.get('type') == 'turn_aborted':
            if payload.get('reason') in (None, 'interrupted'):
                stopped.append(ts)
    return models, stopped


def read(projects):
    from goahead import _scripted
    from tsumugi import agentlogs
    from tsumugi.signals import build_sessions
    home = agentlogs.codex_home()
    files = [('claude-code', p, agentlogs.parse_claude) for p in sorted((agentlogs.claude_home() / 'projects').glob('*/*.jsonl'))]
    files += [('codex', p, agentlogs.parse_codex) for d in ('sessions', 'archived_sessions') for p in sorted((home / d).rglob('*.jsonl'))]
    rows = {}
    for source, path, parse in files:
        session = parse(path)
        scripted = _scripted(path, source) if session else True
        if scripted is True:
            continue
        where = {}
        for turn in session.turns:
            cwd = Path(turn.cwd)
            where[turn.events[0]['ts']] = next((n for n, root in projects.items() if Path(root) in (cwd, *cwd.parents)), None)
        if not any(where.values()):
            continue
        models, stopped = _marks(path, source)
        started = min(where)

        def add(ts, name, kind, stop=False):
            before = [m for t, m in models if t <= ts]
            row = dict(project=name, ts=ts, started=started, source=source, kind=kind, stop=stop,
                       model=before[-1] if before else models[0][1] if models else 'unknown')
            key = hashlib.sha256(f'{name}|{ts:.3f}|{kind == "interrupt"}'.encode()).hexdigest()[:16]
            rows.setdefault(key, row)
        for found in build_sessions([dict(e, repo='') for t in session.turns for e in t.events]).values():
            for ts, text, kind in found.followups():
                if where.get(ts) and ts not in (scripted or ()) and not text.lstrip().startswith(('/', '<command-')):
                    add(ts, where[ts], kind or 'task', len(text) <= 200 and bool(STOP.search(text)))
        for ts in stopped:
            turns = [t for t in where if t <= ts]
            if turns and where[max(turns)]:
                add(ts, where[max(turns)], 'interrupt')
    return rows


def merge(saved, found):
    """Requests already kept stay as they are; their logs may be gone."""
    return {**found, **saved}


# ---- Comparing ---------------------------------------------------------------------------------------------

def tally(rows):
    requests = [r for r in rows if r['kind'] != 'interrupt']
    kinds = Counter(r['kind'] for r in requests)
    return dict(requests=len(requests), **{k: kinds[k] for k in ('continue', 'verify', 'vcs')},
                overreach=sum(r['stop'] for r in requests) + len(rows) - len(requests))


def periods(rows, applied, plan):
    start = date.fromisoformat(applied)
    days = min(plan['days'], (date.fromisoformat(plan['last']) - start).days + 1)
    a, b, c = (midnight((start + timedelta(days=n)).isoformat()) for n in (-days, 0, days))
    return dict(days=days, before=[r for r in rows if a <= r['ts'] < b],
                after=[r for r in rows if b <= r['ts'] < c and r['started'] >= b])


def decide(before, after, plan):
    if min(before['requests'], after['requests']) < plan['minimum'] or not before['continue']:
        return 'pending'
    fewer = 3 * after['continue'] * before['requests'] <= 2 * before['continue'] * after['requests']
    careful = after['overreach'] * before['requests'] <= before['overreach'] * after['requests']
    return 'met' if fewer and careful else 'not_met'


def overall(decisions):
    found = set(decisions)
    return 'pending' if 'pending' in found or len(decisions) < 2 else found.pop() if len(found) == 1 else 'mixed'


def compare(rows, applied, plan):
    projects = {}
    for name, day in sorted(applied.items()):
        cut = periods([r for r in rows if r['project'] == name], day, plan)
        models = {}
        for model in sorted({r['model'] for side in ('before', 'after') for r in cut[side]}):
            models[model] = {side: tally([r for r in cut[side] if r['model'] == model]) for side in ('before', 'after')}
        common = [m for m, t in models.items() if min(t['before']['requests'], t['after']['requests']) >= plan['minimum_model']]
        same = {side: tally([r for r in cut[side] if r['model'] in common]) for side in ('before', 'after')}
        projects[name] = dict(applied=day, days=cut['days'], all={s: tally(cut[s]) for s in ('before', 'after')}, models=models,
                              common_models=common, same_models=same, decision=decide(same['before'], same['after'], plan))
    control = {}
    first, *later = sorted(applied, key=applied.get)
    for name in later:  # not applied yet while the first project already was
        start, days = date.fromisoformat(applied[first]), (date.fromisoformat(applied[name]) - date.fromisoformat(applied[first])).days
        a, b, c = (midnight((start + timedelta(days=n)).isoformat()) for n in (-days, 0, days))
        mine = [r for r in rows if r['project'] == name]
        control[name] = dict(days=days, before=tally([r for r in mine if a <= r['ts'] < b]), after=tally([r for r in mine if b <= r['ts'] < c]))
    return dict(projects=projects, control=control, decision=overall([p['decision'] for p in projects.values()]))


# ---- Steps -------------------------------------------------------------------------------------------------

def _save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_suffix('.tmp')
    with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w', encoding='utf-8') as out:
        json.dump(data, out, ensure_ascii=False, indent=1)
    temporary.replace(path)


def _load(path, default=None):
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() or default is None else default


def frozen():
    plan = _load(PLAN)
    now = {k: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for k, name in FILES.items()}
    if any(plan[k] != v for k, v in {**SETTINGS, **now}.items()):
        raise SystemExit('The plan, its text or this runner changed since it was frozen.')
    return plan


def fixed_rules(commit, folder):
    """Import tsumugi and the log filters as they were at one commit."""
    archive = subprocess.run(['git', 'archive', commit, 'src', 'evals/goahead.py'], cwd=ROOT, capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(folder, filter='data')
    sys.path[:0] = [f'{folder}/src', f'{folder}/evals']


def totals(rows):
    """What may be seen before the end: how many requests each project has per week, not their kinds."""
    weeks = {}
    for r in rows:
        if r['kind'] != 'interrupt':
            day = date.fromtimestamp(r['ts'])
            weeks.setdefault(r['project'], Counter())[(day - timedelta(days=day.weekday())).isoformat()] += 1
    return {name: dict(sorted(w.items())) for name, w in sorted(weeks.items())}


def main(step='', *args):
    projects_path, rows_path = OUT / 'projects.json', OUT / 'rows.json'
    if step == 'freeze':
        if PLAN.exists():
            raise SystemExit('Already frozen.')
        PLAN.write_text(json.dumps(dict(SETTINGS, **{k: hashlib.sha256((ROOT / n).read_bytes()).hexdigest()
                                                     for k, n in FILES.items()}), indent=2) + '\n')
        return print(PLAN.relative_to(ROOT))
    plan = frozen()
    projects = _load(projects_path)  # {"A": {"path": …, "applied": null}, …}
    if step == 'export':
        with tempfile.TemporaryDirectory() as folder:
            fixed_rules(plan['rules'], folder)
            found = read({name: p['path'] for name, p in projects.items()})
        saved = _load(rows_path, dict(rows={}, exports=[]))
        rows = merge(saved['rows'], found)
        _save(rows_path, dict(rows=rows, exports=[*saved['exports'], time.strftime('%Y-%m-%d')]))
        return print(json.dumps(dict(added=len(rows) - len(saved['rows']), requests_per_week=totals(rows.values())), indent=2))
    if step == 'applied' and len(args) == 2 and args[0] in projects:
        date.fromisoformat(args[1])
        projects[args[0]]['applied'] = args[1]
        _save(projects_path, projects)
        return print(args[0], args[1])
    if step != 'score':
        raise SystemExit(__doc__)
    if date.today() <= date.fromisoformat(plan['last']):
        raise SystemExit(f'The comparison opens after {plan["last"]}.')
    applied = {name: p['applied'] for name, p in projects.items()}
    if not all(applied.values()):
        raise SystemExit('Record the day each project got the instruction first.')
    kept = _load(rows_path)
    if kept['exports'][-1] <= plan['last']:
        raise SystemExit('Run export once more first.')
    result = dict(run=plan['run'], **{k: plan[k] for k in FILES}, exports=kept['exports'],
                  **compare(list(kept['rows'].values()), applied, plan))
    EVIDENCE.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main(*sys.argv[1:])
