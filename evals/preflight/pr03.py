"""Offline scoring of preflight-03. PR bodies, prompts and rater notes stay in ignored storage."""
from collections import Counter
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
from tsumugi.insights import rule_lines

RUN = ROOT / 'evals/results/preflight03'
VERSIONS = dict(before='0ba3672', after='3451141')
LANGS = ('ja', 'en')
LABELS = ('conflict', 'clear', 'uncertain')


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def detector(revision):
    if revision not in VERSIONS.values():
        raise ValueError('unknown revision')
    code = subprocess.run(['git', 'show', revision + ':src/tsumugi/preflight.py'], cwd=ROOT,
                          capture_output=True, check=True).stdout
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / 'preflight.py'
        p.write_bytes(code)
        spec = importlib.util.spec_from_file_location('tsumugi.preflight_' + revision, p)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module.conflicts


def eligible(row):
    if row['lang'] not in LANGS:
        return 'other'
    if len(row['body'].strip()) < 80:
        return 'short'
    if len(row['title'] + '\n\n' + row['body']) > 4096:
        return 'long'
    return 'included' if row['rules'] else 'no_rules'


def words(s):
    return {w.casefold() for w in re.findall(r'[A-Za-z_][A-Za-z0-9_-]{3,}|[ァ-ヶー]{3,}', s)}


def candidates(row, detectors):
    task = row['title'] + '\n\n' + row['body']
    terms = words(task)
    controls = []
    for path, text in row['rules'].items():
        hits = {k: {h['line']: h['change'] for h in run(task, text, exact=True)} for k, run in detectors.items()}
        lines = text.splitlines()
        for number, _, _, _ in rule_lines(text):
            line = lines[number-1]
            key = digest([row['repo'], row['number'], path, number])[:16]
            by = {k: h[number] for k, h in hits.items() if number in h}
            item = dict(id=key, repo=row['repo'], number=row['number'], lang=row['lang'], path=path, line=number, by=by)
            if by:
                yield item
            else:
                overlap = terms & words(line)
                code = sum(bool(re.search(r'[_-]|\d', w)) for w in overlap)
                controls.append((-(len(overlap) + 3 * code), key, item))
    if controls:
        score, _, item = min(controls)
        yield dict(item, score=score)


def prepare(rows, detectors):
    lookup = {(r['repo'], r['number']): r for r in rows}
    if len(lookup) != len(rows):
        raise ValueError('duplicate PR')
    items = [x for r in rows if eligible(r) == 'included' for x in candidates(r, detectors)]
    chosen = [x for x in items if x['by']]
    for lang in LANGS:
        controls = [x for x in items if x['lang'] == lang and not x['by']]
        chosen.extend(sorted(controls, key=lambda x: (x['score'], x['id']))[:25])
    blind = {}
    for x in sorted(chosen, key=lambda x: x['id']):
        r = lookup[x['repo'], x['number']]
        lines = r['rules'][x['path']].splitlines()
        n = x['line'] - 1
        blind[x['id']] = dict(title=r['title'], body=r['body'], rule=lines[n],
                              preceding=lines[max(0, n-2):n], following=lines[n+1:n+3])
    if len(blind) != len(chosen):
        raise ValueError('duplicate ID')
    return chosen, blind


def report(rows, chosen, labels):
    if set(labels) != {x['id'] for x in chosen}:
        raise ValueError('missing or unexpected labels')
    for v in labels.values():
        if v['label'] not in LABELS or not v['note'].strip():
            raise ValueError('label and note required')
    results = [dict(x, label=labels[x['id']]['label']) for x in chosen]
    manifest = [dict(repo=r['repo'], number=r['number'], sha=r['sha'], lang=r['lang'],
                     status=eligible(r), digest=digest(r)) for r in rows]
    return dict(versions=VERSIONS, summary=summarize(results), manifest=manifest, results=results)


def summarize(results):
    summary = {}
    for lang in LANGS:
        judged = [x for x in results if x['lang'] == lang]
        counts = {}
        for k in VERSIONS:
            hits = Counter(x['label'] for x in judged if k in x['by'])
            n = hits['clear'] + hits['conflict']
            counts[k] = dict(hits=dict(hits), judged=n, measurable=n >= 30,
                             missed=sum(x['label'] == 'conflict' and k not in x['by'] for x in judged))
        counts['controls'] = dict(Counter(x['label'] for x in judged if not x['by']))
        counts['silent_missed'] = sum(x['label'] == 'conflict' for x in judged)
        summary[lang] = counts
    return summary


def published():
    data = json.loads((ROOT / 'docs/preflight-03-evidence.json').read_text())
    sample = data['manifest']
    selected = {(r['repo'], r['number']): r['lang'] for r in sample if r['status'] == 'included'}
    results = data['results']
    if (len(sample) > 1000 or len({(r['repo'], r['number']) for r in sample}) != len(sample)
            or any(sum(r['lang'] == lang for r in sample) > 500 for lang in LANGS)
            or len({r['id'] for r in results}) != len(results) or data['versions'] != VERSIONS):
        raise ValueError('invalid sample or versions')
    for r in results:
        if (selected.get((r['repo'], r['number'])) != r['lang'] or r['lang'] not in LANGS
                or r['label'] not in LABELS or not set(r['by']) <= VERSIONS.keys()
                or r['id'] != digest([r['repo'], r['number'], r['path'], r['line']])[:16]):
            raise ValueError('invalid result')
    if data['summary'] != summarize(results):
        raise ValueError('summary does not match judgements')
    return data


def load_rows():
    return [r for path in sorted(RUN.glob('batch*.json')) for r in json.loads(path.read_text())]


if __name__ == '__main__':
    rows = load_rows()
    chosen, blind = prepare(rows, {k: detector(v) for k, v in VERSIONS.items()})
    sheet = RUN / 'blind/sheet.json'
    if sys.argv[1:] == ['sheet']:
        with sheet.open('x') as out:
            json.dump(blind, out, ensure_ascii=False, indent=2)
        print(len(blind), 'pairs')
    elif sys.argv[1:] == ['report']:
        if blind != json.loads(sheet.read_text()):
            raise ValueError('sheet changed')
        labels = json.loads((RUN/'blind/labels.json').read_text())
        print(json.dumps(report(rows, chosen, labels), indent=2))
    else:
        sys.exit('expected sheet or report')
