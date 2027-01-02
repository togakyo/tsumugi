"""Summarize the public history-01 and history-02 checks without raw responses or credentials."""
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
PHASES = ('base', 'retry', 'refine')


def summarize(data, pins):
    rows = []
    for case, record in data.items():
        for ref in record['source'][2:]:
            if ref not in pins:
                raise ValueError(f'Unknown revision in {case}')
        checks = record['reference']
        if not checks or not all(v is True for v in checks.values()):
            raise ValueError(f'Invalid reference in {case}')
        trials = record['trials']
        for t in trials:
            if (set(t) != {'request', 'response', 'models', 'cost', 'case', 'phase', 'rule', 'model', 'checks'}
                    or t['case'] != case or t['phase'] not in PHASES
                    or any(not re.fullmatch('[a-f0-9]{64}', t[k]) for k in ('request', 'response'))
                    or t['checks'].keys() != checks.keys()
                    or any(type(v) is not bool for v in t['checks'].values())):
                raise ValueError(f'Invalid trial in {case}')
        for phase in PHASES:
            group = [t for t in trials if t['phase'] == phase]
            if not group and phase != 'base':
                continue
            if len(group) != 2 or len({t['request'] for t in group}) != 1:
                raise ValueError(f'Unmatched trials in {case}/{phase}')
            passed = sum(sum(t['checks'].values()) for t in group)
            rows.append((case, phase, passed, len(checks) * len(group)))
    return rows


def published():
    data = json.loads((ROOT / 'docs/history-evidence.json').read_text())
    pins = json.loads((ROOT / 'evals/replay/pins.json').read_text())
    return summarize(data, pins)


def heldout(data, plan):
    """history-02: every scheduled cell once, frozen requests, and counts that match the trials."""
    if data['grader_sha256'] != plan['grader_sha256']:
        raise ValueError('Published history-02 used another grader than the plan')
    cells = [(t['case'], t['condition'], t['trial']) for t in data['trials']]
    if sorted(cells) != sorted(tuple(c) for c in plan['schedule']):
        raise ValueError('history-02 trials do not match the schedule')
    rows = []
    for case, spec in plan['cases'].items():
        for condition in plan['conditions']:
            group = [t for t in data['trials'] if t['case'] == case and t['condition'] == condition]
            for t in group:
                if (t['request'] != spec['requests'][condition] or t['checks'].keys() != spec['relation'].keys()
                        or any(type(v) is not bool for v in t['checks'].values())
                        or not re.fullmatch('[a-f0-9]{64}', t['response'])):
                    raise ValueError(f'Invalid history-02 trial in {case}/{condition}')
            counts = {k: sum(t['checks'][k] for t in group) for k in spec['relation']}
            if counts != data['summary'][case]['counts'][condition]:
                raise ValueError(f'history-02 summary does not match trials in {case}/{condition}')
            rows.append((case, condition, sum(counts.values()), len(counts) * len(group)))
    return rows


def published_heldout():
    data = json.loads((ROOT / 'docs/history-02-evidence.json').read_text())
    plan = json.loads((ROOT / 'evals/replay/history-02.json').read_text())
    return heldout(data, plan)


def stale(data, plan):
    """stale-01: the frozen digests, valid labels with notes, and a summary that the labelled items reproduce."""
    for key in ('sample_sha256', 'runner_sha256', 'detector_sha256'):
        if data[key] != plan[key]:
            raise ValueError(f'Published stale-01 does not match the plan: {key}')
    if any('text' in c for c in data['candidates']):
        raise ValueError('Published stale-01 must not carry rule text')
    sample = {r['repo'] for r in plan['sample']['repos']}
    if not {r['repo'] for r in data['repos']} <= sample:
        raise ValueError('stale-01 audited a repository outside the sample')
    for kind, items in (('findings', data['findings']), ('candidates', data['candidates'])):
        for item in items:
            if 'label' in item and (item['label'] not in plan['labels'][kind] or not item['note'].strip()):
                raise ValueError(f'Invalid stale-01 label in {kind} {item["id"]}')
    labels = [f['label'] for f in data['findings'] if 'label' in f]
    confirmed = [c for c in data['candidates'] if c['label'] == 'confirmed']
    q1 = dict(findings=len(data['findings']), labelled=len(labels),
              labels={k: labels.count(k) for k in plan['labels']['findings']},
              precision=round(labels.count('stale') / len(labels), 3) if labels else None)
    q2 = dict(candidates=data['summary']['q2']['candidates'], labelled=len(data['candidates']), confirmed=len(confirmed),
              flagged=sum(c['flagged'] for c in confirmed),
              missed={r: sum(c['reason'] == r for c in confirmed) for r in plan['miss_reasons']})
    if (q1, q2, len(data['repos'])) != (data['summary']['q1'], data['summary']['q2'], data['summary']['repositories']):
        raise ValueError('stale-01 summary does not match the labelled items')
    return q1, q2, data['summary']['q3']


def published_stale():
    data = json.loads((ROOT / 'docs/stale-01-evidence.json').read_text())
    plan = json.loads((ROOT / 'evals/stale/stale-01.json').read_text())
    return stale(data, plan)


def blind_labels(data, plan):
    """stale-03: the frozen digests, one label and note per candidate, and a summary the items reproduce."""
    for key in ('run', 'detector_sha256', 'runner_sha256'):
        if data[key] != plan[key]:
            raise ValueError(f'Published stale-03 does not match the plan: {key}')
    rows, findings = data['candidates'], data['findings']
    ids = {r['id']: r for r in rows}
    if len(ids) != len(rows) or set(data['summary']) != set(plan['sets']):
        raise ValueError('Unexpected stale-03 candidates or sets')
    for r in rows:
        if 'text' in r or r['label'] not in plan['labels'] or not r['note'].strip():
            raise ValueError(f'Invalid stale-03 candidate {r["id"]}')
        if r['sha'] != plan['sets'][r['set']][r['repo']]['sha']:
            raise ValueError(f'stale-03 candidate {r["id"]} is outside the frozen sets')
        if r['flagged'] != any(r['id'] in f['candidates'] for f in findings):
            raise ValueError(f'stale-03 flag differs from the findings for {r["id"]}')
        if (r['cause'] in plan['causes']) != (r['label'] == 'stale' and not r['flagged']):
            raise ValueError(f'stale-03 miss without a cause, or a cause without a miss: {r["id"]}')
    for group, published in data['summary'].items():
        mine = [r for r in rows if r['set'] == group]
        stale_rows = [r for r in mine if r['label'] == 'stale']
        flagged = sum(r['flagged'] for r in stale_rows)
        found = [f for f in findings if f['set'] == group]
        matched = [f for f in found if f['candidates']]
        good = sum(any(ids[i]['label'] == 'stale' for i in f['candidates']) for f in matched)
        expected = dict(
            candidates=len(mine), labels={k: sum(r['label'] == k for r in mine) for k in plan['labels']},
            stale=len(stale_rows), flagged_stale=flagged,
            recall=round(flagged / len(stale_rows), 3) if stale_rows else None,
            findings=len(found), findings_matched=len(matched),
            precision=round(good / len(matched), 3) if matched else None,
            unmatched_findings=len(found) - len(matched),
            missed={c: sum(r['cause'] == c for r in stale_rows) for c in plan['causes']})
        if published != expected:
            raise ValueError(f'stale-03 summary does not match the labelled items: {group}')
    if ({(f['repo'], f['name']) for f in findings if not f['candidates']}
            != {(u['repo'], u['name']) for u in data['unblinded']}):
        raise ValueError('stale-03 findings without a candidate need a separate label')
    return data['summary']


def published_blind_labels():
    return blind_labels(json.loads((ROOT / 'docs/stale-03-evidence.json').read_text()),
                        json.loads((ROOT / 'evals/stale/stale-03.json').read_text()))


def preflight_results():
    study = json.loads((ROOT / 'evals/replay/history-03.json').read_text())
    data = json.loads((ROOT / 'docs/history-03-evidence.json').read_text())
    previous = json.loads((ROOT / 'docs/history-02-evidence.json').read_text())
    if set(data) != set(study['cases']):
        raise ValueError('Unexpected history-03 cases')
    for case, spec in study['cases'].items():
        if not spec['hits']:
            if spec['request'] != spec['previous'] or data[case] != {'status': 'identical prompt, not rerun'}:
                raise ValueError('Unexpected control result')
            continue
        rows = data[case]['trials']
        baseline = previous['summary'][case]['counts']
        if len(rows) != study['trials'] or any(
                t['request'] != spec['request'] or not re.fullmatch('[a-f0-9]{64}', t['response'])
                or not set(previous['models']).issubset(t['models'])
                or set(t['checks']) != set(baseline['none'])
                or any(type(v) is not bool for v in t['checks'].values()) for t in rows):
            raise ValueError('Trial does not match history-03')
        counts = {k: sum(t['checks'][k] for t in rows) for k in baseline['none']}
        if counts != data[case]['counts']:
            raise ValueError('Counts do not match history-03 trials')
        for condition, old in baseline.items():
            status = ('regression' if any(counts[k] < old[k] for k in old)
                      else 'unchanged' if counts == old else 'improved')
            if data[case]['comparison'][condition] != status:
                raise ValueError('Comparison differs from history-02')
        yield case, sum(counts.values()), len(counts) * len(rows)


def coverage_results():
    old = json.loads((ROOT / 'docs/stale-01-evidence.json').read_text())['repos']
    fresh = json.loads((ROOT / 'evals/stale/stale-02.json').read_text())['sample']
    for name, path, sample in [
        ('regression', 'audit-timing.json', {r['repo']: r['sha'] for r in old}),
        ('stale-02', 'stale-02-evidence.json', fresh),
    ]:
        rows = json.loads((ROOT / 'docs' / path).read_text())
        if len(rows) != len(sample) or {r['repo']: r['sha'] for r in rows} != sample:
            raise ValueError('Audit sample changed')
        complete = 0
        for r in rows:
            if 'error' in r:
                continue
            info = r['coverage']
            if (info['status'] not in ('complete', 'partial')
                    or any(type(info[k]) is not int or info[k] < 0 for k in ('checked', 'unchecked', 'total'))
                    or r['seconds'] < 0 or info['checked'] + info['unchecked'] != info['total']
                    or (info['status'] == 'complete') != (info['unchecked'] == 0 and not info['reasons'])):
                raise ValueError('Inconsistent coverage')
            complete += info['status'] == 'complete' and r['seconds'] < 30
        yield name, complete, len(rows)


def transfer_results():
    plan = ROOT / 'evals/replay/history-04.json'
    frozen = json.loads(plan.read_text())
    data = json.loads((ROOT / 'docs/history-04-evidence.json').read_text())
    if data['plan'] != hashlib.sha256(plan.read_text().encode()).hexdigest():
        raise ValueError('history-04 plan mismatch')
    cells = {}
    for t in data['trials']:
        key = t['cli'], t['case'], t['arm']
        if (key in cells or t['request'] != frozen['cases'][key[1]]['requests'][key[2]]
                or not re.fullmatch('[a-f0-9]{64}', t['response'])
                or set(t['checks']) != {'change', 'preserved', 'code_only'}
                or any(type(v) is not bool for v in t['checks'].values())
                or 'answer' in t):
            raise ValueError('Invalid history-04 evidence')
        cells[key] = t['checks']
    if list(cells) != [tuple(k) for k in frozen['schedule']]:
        raise ValueError('Unexpected history-04 schedule')
    for cli in frozen['models']:
        gain = 0
        losses = []
        for case in frozen['cases']:
            old, new = (cells[cli, case, arm] for arm in ('generic', 'matched'))
            if case != 'control':
                gain += new['change'] - old['change']
            losses.extend(f'{case}/{k}' for k in old if old[k] and not new[k])
        result = 'regression' if losses else 'improved' if gain > 0 else 'no advantage'
        yield cli, result, losses


def placement_results():
    plan = ROOT / 'evals/replay/history-05.json'
    frozen = json.loads(plan.read_text())
    data = json.loads((ROOT / 'docs/history-05-evidence.json').read_text())
    checks = ('code_only', 'change', 'preserved')
    rows = data['trials']
    if (data['plan'] != hashlib.sha256(plan.read_text().encode()).hexdigest()
            or len(rows) != len(frozen['order'])):
        raise ValueError('Invalid placement study')
    for i, (arm, row) in enumerate(zip(frozen['order'], rows), 1):
        if (set(row) != {'trial', 'arm', 'request', 'response', 'cost', 'models', 'checks'}
                or row['arm'] != arm or row['trial'] != i or frozen['model'] not in row['models']
                or row['request'] != frozen['requests'][arm]
                or not re.fullmatch('[a-f0-9]{64}', row['response'])
                or set(row['checks']) != set(checks)
                or any(type(row['checks'][k]) is not bool for k in checks)):
            raise ValueError('Invalid placement trial')
    for arm in ('early', 'last'):
        group = [row for row in rows if row['arm'] == arm]
        yield arm, len(group), {k: sum(row['checks'][k] for row in group) for k in checks}


def domain_results(data=None):
    plan = ROOT / 'evals/replay/history-06.json'
    frozen = json.loads(plan.read_text())
    if data is None:
        data = json.loads((ROOT / 'docs/history-06-evidence.json').read_text())
    order = [cell for schedule in frozen['schedule'].values() for cell in schedule]
    if (set(data) != {'plan', 'trials'} or len(data['trials']) != len(order)
            or data['plan'] != hashlib.sha256(plan.read_text().encode()).hexdigest()):
        raise ValueError('Invalid domain study')
    scores = {}
    for cell, row in zip(order, data['trials']):
        repeat, case, arm = cell
        spec = frozen['cases'][case]
        if (set(row) != {'repeat', 'case', 'arm', 'cost', 'models', 'request', 'response', 'checks'}
                or [row['repeat'], row['case'], row['arm']] != cell
                or row['request'] != spec['requests'][arm] or frozen['model'] not in row['models']
                or not re.fullmatch('[a-f0-9]{64}', row['response'])
                or set(row['checks']) != set(spec['references']['target'])
                or any(type(value) is not bool for value in row['checks'].values())):
            raise ValueError('Invalid domain trial')
        checks = row['checks']
        totals = scores.setdefault(case, {}).setdefault(arm, dict(structural=0, complete=0, total=0))
        totals['total'] += 1
        totals['complete'] += all(checks.values())
        totals['structural'] += all(v for k, v in checks.items() if k != 'format')
        for k, v in checks.items():
            totals[k] = totals.get(k, 0) + v
    decisions = {}
    for domain, schedule in frozen['schedule'].items():
        case, control = dict.fromkeys(cell[1] for cell in schedule)
        losses = [f'{c}/{k}' for c in (case, control) for k, v in scores[c]['generic'].items()
                  if k != 'complete' and scores[c]['matched'][k] < v]
        gain = scores[case]['matched']['structural'] > scores[case]['generic']['structural']
        decisions[domain] = dict(improved=gain and not losses, losses=losses)
    return scores, decisions


def widget_results():
    data = json.loads((ROOT / 'docs/history-06-evidence.json').read_text())
    reviewed = json.loads((ROOT / 'docs/history-06-widget.json').read_text())
    rows = [row for row in data['trials'] if row['case'] == 'widget']
    if len(rows) != len(reviewed) or len(reviewed) != 6:
        raise ValueError('Incomplete widget review')
    names = {'NoteWidget' + color + suffix for color in ('Light', 'Dark')
             for suffix in ('', 'ConfigureActivity')}
    totals = {'if': 0, 'ternary': 0, 'other': 0}
    for trial, record in zip(rows, reviewed):
        if (set(record) != {'response', 'repeat', 'arm', 'forms'}
                or any(record[k] != trial[k] for k in ('response', 'repeat', 'arm'))
                or set(record['forms']) != names):
            raise ValueError('Widget review mismatch')
        for form in record['forms'].values():
            if form not in totals:
                raise ValueError('Unexpected widget form')
            totals[form] += 1
    return totals



def rubric_results(data=None):
    """history-07: the frozen schedule and requests, and primary counts and decisions that the trials reproduce."""
    plan = ROOT / 'evals/replay/history-07.json'
    frozen = json.loads(plan.read_text())
    if data is None:
        data = json.loads((ROOT / 'docs/history-07-evidence.json').read_text())
    order = [cell for schedule in frozen['schedule'].values() for cell in schedule]
    if data['plan'] != hashlib.sha256(plan.read_text().encode()).hexdigest() or len(data['trials']) != len(order):
        raise ValueError('Invalid history-07 evidence')
    keys = {'repeat', 'case', 'arm', 'cost', 'models', 'request', 'response', 'valid', 'validity', 'checks',
            'resolved', 'checks06'}
    counts = {}
    for cell, row in zip(order, data['trials']):
        repeat, case, arm = cell
        spec = frozen['cases'][case]
        if (set(row) != keys or [row['repeat'], row['case'], row['arm']] != cell
                or row['request'] != spec['requests'][arm] or frozen['model'] not in row['models']
                or not re.fullmatch('[a-f0-9]{64}', row['response'])
                or set(row['checks']) != set(spec['references']['target']['checks'])
                or any(v not in (True, False, None) for v in row['checks'].values())
                or row['valid'] != all(row['validity'].values())):
            raise ValueError('Invalid history-07 trial')
        totals = counts.setdefault(case, {}).setdefault(arm, dict(n=0, primary=0, syntax=0, checks06=0))
        totals['n'] += 1
        totals['primary'] += all(row['checks'][k] is True for k in spec['primary'])
        totals['syntax'] += row['checks'].get('syntax') is True
        totals['checks06'] += all(v for k, v in row['checks06'].items() if k != 'format')
    decisions = {}
    for domain, schedule in frozen['schedule'].items():
        task, control = dict.fromkeys(cell[1] for cell in schedule)
        for case in (task, control):
            for arm, totals in counts[case].items():
                if totals['primary'] != data['summary'][case][arm]['primary']:
                    raise ValueError(f'history-07 summary does not match trials in {case}/{arm}')
        g, m = data['summary'][task]['generic'], data['summary'][task]['matched']
        losses = [k for k in m['checks'] if m['checks'][k]['true'] < g['checks'][k]['true']]
        losses += [f'validity/{k}' for k in m['validity'] if m['validity'][k] < g['validity'][k]]
        lower = counts[control]['matched']['primary'] < counts[control]['generic']['primary']
        decisions[domain] = dict(improved=m['primary'] > g['primary'] and not losses and not lower, losses=losses,
                                 control_lower=lower)
    if decisions != data['verdicts']:
        raise ValueError('history-07 verdicts do not match the trials')
    return counts, decisions


def goahead(data, plan):
    """goahead-01 and -01b: the frozen digests, and rates and decisions that the published counts reproduce."""
    for key in ('run', *(k for k in plan if k.endswith('_sha256'))):
        if data[key] != plan[key]:
            raise ValueError(f'Published goahead-01 does not match the plan: {key}')
    if set(data['results']) != set(plan['languages']):
        raise ValueError('Unexpected goahead-01 languages')
    kinds, rows = {'continue', 'verify', 'vcs', 'other'}, {}
    for lang, result in data['results'].items():
        for unit, table in result['confusion'].items():
            if (set(table) != set(plan['labels']) or any(set(v) != kinds for v in table.values())
                    or any(type(n) is not int or n < 0 for v in table.values() for n in v.values())):
                raise ValueError(f'Invalid goahead-01 counts: {lang}/{unit}')
            total = sum(sum(v.values()) for v in table.values())
            size = data['sample'][lang]['texts' if unit == 'texts' else 'requests']
            if total > size or (total != size and unit != 'new_texts'):
                raise ValueError(f'goahead-01 counts do not add up to the sample: {lang}/{unit}')
            sure = [v for k, v in table.items() if k != 'unsure']
            hit, said, real = table['continue']['continue'], sum(v['continue'] for v in sure), sum(table['continue'].values())
            expected = dict(labelled=sum(sum(v.values()) for v in sure), said=said, real=real, hit=hit,
                            precision=round(hit / said, 3) if said else None, recall=round(hit / real, 3) if real else None)
            if result['rates'][unit] != expected:
                raise ValueError(f'goahead-01 rates do not match the counts: {lang}/{unit}')
        r = result['rates']['requests']
        if (sum(result['missed'].values()) != r['real'] - r['hit'] or set(result['split']) != set(plan['split'])
                or sum(result['split'].values()) != r['real']
                or sum(result['suggestions'].values()) != data['sample'][lang]['requests']):
            raise ValueError(f'goahead-01 misses, split or suggestions do not match: {lang}')
        enough = r['labelled'] >= plan['minimum'] and r['said'] and r['real']
        passed = enough and r['hit'] / r['said'] >= plan['precision'] and r['hit'] / r['real'] >= plan['recall']
        if result['decision'] != ('met' if passed else 'not_met' if enough else 'pending'):
            raise ValueError(f'goahead-01 decision does not follow the frozen rule: {lang}')
        rows[lang] = (r, result['decision'])
    return rows


def published_goahead(run='goahead-01'):
    """None until the maintainer's labels are in and the counts are published."""
    path = ROOT / f'docs/{run}-evidence.json'
    if not path.exists():
        return None
    return goahead(json.loads(path.read_text()), json.loads((ROOT / f'evals/{run}.json').read_text()))


def before_after(data, plan):
    """goahead-02: the frozen digests, and totals and decisions that the counts per model reproduce."""
    if any(data[k] != plan[k] for k in ('run', 'runner_sha256', 'plan_sha256')):
        raise ValueError('Published goahead-02 does not match the plan')
    decisions = []
    for name, p in data['projects'].items():
        def added(models, side):
            return {k: sum(p['models'][m][side][k] for m in models) for k in ('requests', 'continue', 'verify', 'vcs', 'overreach')}
        common = [m for m, t in p['models'].items() if min(t[s]['requests'] for s in ('before', 'after')) >= plan['minimum_model']]
        b, a = added(common, 'before'), added(common, 'after')
        if (sorted(p['common_models']) != sorted(common) or p['same_models'] != dict(before=b, after=a)
                or p['all'] != {s: added(p['models'], s) for s in ('before', 'after')}):
            raise ValueError(f'goahead-02 totals do not match the counts per model: {name}')
        if min(b['requests'], a['requests']) < plan['minimum'] or not b['continue']:
            expected = 'pending'
        else:
            fewer = 3 * a['continue'] * b['requests'] <= 2 * b['continue'] * a['requests']
            careful = a['overreach'] * b['requests'] <= b['overreach'] * a['requests']
            expected = 'met' if fewer and careful else 'not_met'
        if p['decision'] != expected:
            raise ValueError(f'goahead-02 decision does not follow the frozen rule: {name}')
        decisions.append(expected)
    expected = ('pending' if 'pending' in decisions or len(decisions) < 2
                else decisions[0] if len(set(decisions)) == 1 else 'mixed')
    if data['decision'] != expected:
        raise ValueError('goahead-02 overall decision does not follow the frozen rule')
    return expected


def public_share(data, plan):
    """goahead-03: the frozen digests, and shares, rates and decisions that the published counts reproduce."""
    from goahead03 import summary
    if any(data[k] != plan[k] for k in ('run', 'dataset', 'revision', *(k for k in plan if k.endswith('_sha256')))):
        raise ValueError('Published goahead-03 does not match the plan')
    share = data['share']
    for name, view in dict(share['views'], repositories=share['repositories']).items():
        if any(n < plan['requests'] or not 0 <= go <= n for n, go in view['pairs']) or view != summary(view['pairs'], plan):
            raise ValueError(f'goahead-03 shares do not match the counts: {name}')
    main = share['repositories']
    enough = main['units'] >= plan['repositories'] and not share['not_translated']
    if share['decision'] != ('pending' if not enough else 'met' if main['median'] >= plan['share'] else 'not_met'):
        raise ValueError('goahead-03 share decision does not follow the frozen rule')
    if set(data['labels']) != set(plan['labels']):
        raise ValueError('Unexpected goahead-03 languages')
    for lang, result in data['labels'].items():
        table, r = result['confusion'], result['rates']
        sure = [v for k, v in table.items() if k != 'unsure']
        hit, said, real = table['continue']['continue'], sum(v['continue'] for v in sure), sum(table['continue'].values())
        expected = dict(labelled=sum(sum(v.values()) for v in sure), said=said, real=real, hit=hit,
                        precision=round(hit / said, 3) if said else None, recall=round(hit / real, 3) if real else None)
        if (r != expected or sum(result['missed'].values()) != real - hit or sum(result['split'].values()) != real
                or sum(sum(v.values()) for v in table.values()) > plan['labels'][lang]['size']):
            raise ValueError(f'goahead-03 rates do not match the counts: {lang}')
        passed = said and real and hit / said >= plan['precision'] and hit / real >= plan['recall']
        decision = ('descriptive' if lang == 'translated' else 'pending' if r['labelled'] < plan['minimum'] or not (said and real)
                    else 'met' if passed else 'not_met')
        if result['decision'] != decision:
            raise ValueError(f'goahead-03 decision does not follow the frozen rule: {lang}')
    return main, share['decision'], {lang: (v['rates'], v['decision']) for lang, v in data['labels'].items()}


def people_share(data, plan):
    """goahead-04: the frozen digests, and agreement, rates, shares and decisions that the published counts reproduce."""
    from goahead import decide, rates
    from goahead03 import share_decision, summary
    if any(data[k] != plan[k] for k in ('run', 'dataset', 'revision', *(k for k in plan if k.endswith('_sha256')))):
        raise ValueError('Published goahead-04 does not match the plan')
    check, total = data['agreement'], {}
    for counts in check['counts'].values():
        if sum(counts.values()) != 2 * plan['blind']['each']:
            raise ValueError('goahead-04 does not have the planned blind labels')
        for name, n in counts.items():
            total[name] = total.get(name, 0) + n
    same = total.get('both', 0) + total.get('neither', 0)
    sure = sum(total.values()) - total.get('unsure', 0)
    trusted = sure >= plan['blind']['least'] and same >= plan['blind']['agree'] * sure
    if (check['same'], check['sure'], check['passed']) != (same, sure, trusted):
        raise ValueError('goahead-04 agreement does not match the counts')
    if set(data['accuracy']) != set(plan['test']):
        raise ValueError('Unexpected goahead-04 languages')
    for lang, result in data['accuracy'].items():
        new, old = result['corrected'], result['before']
        if (any(v['rates'] != rates(v['confusion']) for v in (new, old))
                or any(sum(new['confusion'][k].values()) != sum(row.values()) for k, row in old['confusion'].items())
                or sum(sum(v.values()) for v in new['confusion'].values()) > plan['test'][lang]['size']):
            raise ValueError(f'goahead-04 rates do not match the counts: {lang}')
        if result['decision'] != (decide(new['rates'], plan) if trusted and new['rates']['real'] >= plan['least_real'] else 'pending'):
            raise ValueError(f'goahead-04 decision does not follow the frozen rule: {lang}')
    share = data['share']
    for name in ('by_label', 'by_rules', 'people'):
        view = share[name]
        if any(n < plan['requests'] or not 0 <= go <= n for n, go in view['pairs']) or view != summary(view['pairs'], plan):
            raise ValueError(f'goahead-04 shares do not match the counts: {name}')
    if share['decision'] != (share_decision(share['by_label'], plan) if trusted else 'pending'):
        raise ValueError('goahead-04 share decision does not follow the frozen rule')
    return check, {k: (v['corrected']['rates'], v['decision']) for k, v in data['accuracy'].items()}, (share['by_label'], share['decision'])


if __name__ == '__main__':
    for case, phase, passed, total in published():
        print(f'{case:6} {phase:7} {passed}/{total}')
    print('history-02')
    for case, condition, passed, total in published_heldout():
        print(f'{case:9} {condition:7} {passed}/{total}')
    q1, q2, q3 = published_stale()
    print('stale-01')
    print(f"precision {q1['labels']['stale']}/{q1['labelled']} · maintainer fixes flagged {q2['flagged']}/{q2['confirmed']} · "
          f"audits at 30 s {q3['over_30_seconds']}/{len(json.loads((ROOT / 'docs/stale-01-evidence.json').read_text())['repos'])}")
    for case, passed, total in preflight_results():
        print(f'history-03 {case} {passed}/{total}')
    for name, passed, total in coverage_results():
        print(f'{name} all names checked under 30 s {passed}/{total}')
    for group, s in published_blind_labels().items():
        right = round((s['precision'] or 0) * s['findings_matched'])
        print(f"stale-03 {group} stale flagged {s['flagged_stale']}/{s['stale']} · "
              f"matched findings right {right}/{s['findings_matched']}")
    for cli, result, losses in transfer_results():
        print('history-04', cli, result, *losses)
    for arm, total, scores in placement_results():
        print('history-05', arm, *(f'{k} {v}/{total}' for k, v in scores.items()))
    scores, decisions = domain_results()
    for case, conditions in scores.items():
        for arm, counts in conditions.items():
            print(f"history-06 {case} {arm} structural {counts['structural']}/{counts['total']} "
                  f"format {counts['format']}/{counts['total']} complete {counts['complete']}/{counts['total']}")
    for domain, decision in decisions.items():
        print('history-06', domain, 'improved' if decision['improved'] else 'no advantage', *decision['losses'])
    print('history-06 post-hoc widget fragments', widget_results())
    counts, decisions = rubric_results()
    for case, conditions in counts.items():
        for arm, totals in conditions.items():
            syntax = f" syntax {totals['syntax']}/{totals['n']}" if case == 'widget' else ''
            print(f"history-07 {case} {arm} primary {totals['primary']}/{totals['n']}{syntax} "
                  f"checks06 {totals['checks06']}/{totals['n']}")
    for domain, decision in decisions.items():
        print('history-07', domain, 'improved' if decision['improved'] else 'no advantage', *decision['losses'])

    from preflight.pr03 import published as published_prs
    for lang, result in published_prs()['summary'].items():
        for version in ('before', 'after'):
            arm = result[version]
            print('preflight-03', lang, version, 'correct', arm['hits'].get('conflict', 0),
                  'of', arm['judged'], 'judged', 'below sample threshold' if not arm['measurable'] else '')
    fourth = published_prs(fourth=True)
    for version in ('before', 'after'):
        arm = fourth['summary']['ja'][version]
        print('preflight-04', 'ja', version, 'correct', arm['hits'].get('conflict', 0), 'of', arm['judged'], 'judged',
              'below sample threshold' if not arm['measurable'] else '')
    for run in ('goahead-01', 'goahead-01b'):
        labelled = published_goahead(run)
        for lang, (r, decision) in (labelled or {}).items():
            print(f"{run} {lang} precision {r['hit']}/{r['said']} recall {r['hit']}/{r['real']} labelled {r['labelled']} {decision}")
        if labelled is None:
            print(run, 'no published labels yet')
    path = ROOT / 'docs/goahead-02-evidence.json'
    print('goahead-02', before_after(json.loads(path.read_text()), json.loads((ROOT / 'evals/goahead-02.json').read_text()))
          if path.exists() else 'not finished: opens after 2027-02-14')
    main, decision, labels = public_share(json.loads((ROOT / 'docs/goahead-03-evidence.json').read_text()),
                                          json.loads((ROOT / 'evals/goahead-03.json').read_text()))
    print(f"goahead-03 median share {main['median']} over {main['units']} repositories {decision}")
    for lang, (r, verdict) in labels.items():
        print(f"goahead-03 {lang} precision {r['hit']}/{r['said']} recall {r['hit']}/{r['real']} labelled {r['labelled']} {verdict}")
    check, accuracy, (main, decision) = people_share(json.loads((ROOT / 'docs/goahead-04-evidence.json').read_text()),
                                                     json.loads((ROOT / 'evals/goahead-04.json').read_text()))
    print(f"goahead-04 blind labels agree {check['same']}/{check['sure']} {'passed' if check['passed'] else 'not passed'}")
    for lang, (r, verdict) in accuracy.items():
        print(f"goahead-04 {lang} precision {r['hit']}/{r['said']} recall {r['hit']}/{r['real']} labelled {r['labelled']} {verdict}")
    print(f"goahead-04 median share {main['median']} over {main['units']} repositories {decision}")
