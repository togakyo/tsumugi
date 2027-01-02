"""goahead-01: compare followup_kind with the maintainer's own labels. Only counts leave evals/results/.

  PYTHONPATH=src python evals/followups.py goahead count    # frame sizes only
  PYTHONPATH=src python evals/followups.py goahead freeze   # pin the plan, before sampling
  PYTHONPATH=src python evals/followups.py goahead sample   # draw the private sample once
  PYTHONPATH=src python evals/followups.py goahead label    # the maintainer labels, resumable
  PYTHONPATH=src python evals/followups.py goahead score    # write the public counts

Prompt text is read from local logs and stays in evals/results/goahead01/. The labelling screen never shows
what the classifier said."""
from __future__ import annotations

import hashlib
import json
import os
import random
import re
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import datetime
from pathlib import Path

from tsumugi import agentlogs, paths, textutil
from tsumugi.normalize import parse_ts
from tsumugi.redact import redact_text

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / 'evals/goahead-01.json'
EVIDENCE = ROOT / 'docs/goahead-01-evidence.json'
OUT = ROOT / 'evals/results/goahead01'
SETTINGS = dict(
    run='goahead-01', seed=20270102, before='2027-01-02', max_length=80, sample=250, split_sample=60,
    minimum=200, precision=0.8, recall=0.7, languages=['ja', 'en'],
    labels=['continue', 'verify', 'vcs', 'other', 'unsure'], split=['keep', 'avoidable', 'unsure'])
FILES = dict(detector_sha256='src/tsumugi/textutil.py', runner_sha256='evals/goahead.py', plan_sha256='docs/goahead-01.md')
_JA = re.compile(r'[぀-ヿ㐀-鿿]')
_IDE = re.compile(r'\A# Context from my IDE setup:.*?^## My request for Codex:\s*', re.S | re.M)


def language(text):
    return 'ja' if _JA.search(text) else 'en' if re.search('[A-Za-z]', text) else 'none'


def typed(text):
    """What the person typed. The classifier still gets the text tsumugi would store."""
    return textutil.typed_text(_IDE.sub('', text)).strip()


# ---- Reading the records: each row is dict(source, session, ts, text, context) --------------------------

def _from_turns(source, session):
    previous = ''
    for turn in session.turns:
        for event in turn.events:
            if event['event'] == 'prompt':
                yield dict(source=source, session=session.id, ts=float(event['ts'] or 0), text=event['text'], context=previous)
                previous = ''
            elif event['event'] == 'assistant':
                previous = event['text']


def _scripted(path, source):
    """Times of the prompts a script sent (an SDK entry point), or True for a whole codex exec session.

    promptSource is no help: the VS Code extension marks what the person typed as "sdk" too."""
    times = set()
    for rec in agentlogs._jsonl(path):
        if source == 'claude-code' and rec.get('type') == 'user' and str(rec.get('entrypoint') or '').startswith('sdk'):
            times.add(float(parse_ts(rec.get('timestamp'))))
        elif source == 'codex' and rec.get('type') == 'session_meta':
            meta = rec.get('payload') or {}
            return meta.get('source') == 'exec' or 'exec' in str(meta.get('originator') or '')
    return times


def _codex_answers(path):
    """Newer Codex versions log answers only as message items, which the product's parser does not read."""
    for rec in agentlogs._jsonl(path):
        item = rec.get('payload') if isinstance(rec.get('payload'), dict) else {}
        if rec.get('type') == 'response_item' and item.get('type') == 'message' and item.get('role') == 'assistant':
            if text := agentlogs._blocks_text(item.get('content')):
                yield float(parse_ts(rec.get('timestamp'))), text


def _with_answers(rows, answers):
    """Fill in the last answer between the previous prompt and this one, where the parser found none."""
    since = 0.0
    for row in rows:
        between = [text for ts, text in answers if since <= ts <= row['ts']]
        yield row if row['context'] or not between else dict(row, context=between[-1])
        since = row['ts']


def _logs(seen):
    """Typed prompts from the agents' own logs. Every session read is added to seen, scripted ones too."""
    home = agentlogs.codex_home()
    files = [('claude-code', p, agentlogs.parse_claude) for p in sorted((agentlogs.claude_home() / 'projects').glob('*/*.jsonl'))]
    files += [('codex', p, agentlogs.parse_codex) for d in ('sessions', 'archived_sessions') for p in sorted((home / d).rglob('*.jsonl'))]
    for source, path, parse in files:
        if session := parse(path):
            seen.add(session.id)
            scripted = _scripted(path, source)
            if scripted is not True:
                mine = _from_turns(source, session)
                if source == 'codex':
                    mine = _with_answers(mine, list(_codex_answers(path)))
                yield from (r for r in mine if not scripted or r['ts'] not in scripted)


def _snapshot(path):
    copy = sqlite3.connect(':memory:')
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as source:
        source.backup(copy)
    return closing(copy)


def _copilot(seen):
    path = paths.copilot_home() / 'session-store.db'
    if not path.exists():
        return
    with _snapshot(path) as db:
        previous = {}
        for sid, text, answer, ts in db.execute(
                'SELECT session_id, user_message, assistant_response, timestamp FROM turns ORDER BY session_id, turn_index'):
            seen.add(sid)
            if text:
                utc = ts + '+00:00' if re.fullmatch(r'[\d-]{10} [\d:]{8}', ts or '') else ts  # SQLite's datetime('now')
                yield dict(source='copilot', session=sid, ts=float(parse_ts(utc)), text=text, context=previous.get(sid, ''))
            previous[sid] = answer or ''


def _saved():
    path = paths.registry_path().with_name('tsumugi.db')
    if not path.exists():
        return
    with _snapshot(path) as db:
        previous = {}
        for sid, event, text, ts in db.execute(
                "SELECT session_id, event, text, ts FROM events WHERE event IN ('prompt', 'assistant') ORDER BY ts"):
            if event == 'prompt' and textutil.typed_text(text):
                yield dict(source='saved', session=sid, ts=float(ts or 0), text=text, context=previous.pop(sid, ''))
            elif event == 'assistant':
                previous[sid] = text or ''


def collect():
    """Every typed prompt once. Saved events only fill in sessions whose own log is gone."""
    seen = set()
    rows = [*_logs(seen), *_copilot(seen)]
    return rows + [r for r in _saved() if r['session'] not in seen]


def frame(rows, plan):
    """The requests the sample is drawn from, and how many were left out and why."""
    end = datetime.strptime(plan['before'], '%Y-%m-%d').timestamp()
    kept, seen, out = [], set(), Counter()
    for row in sorted(rows, key=lambda r: (r['ts'], r['session'], r['text'])):
        text = typed(row['text'])
        key = (int(row['ts']), text)  # a resumed or forked session repeats earlier prompts
        if not text or row['text'].lstrip().startswith(('/', '<command-')):
            out['command'] += 1
        elif not row['ts'] or row['ts'] >= end:
            out['outside_period'] += 1
        elif key in seen:
            out['duplicate'] += 1
        elif len(text) > plan['max_length']:
            out['long'] += 1
        elif language(text) not in plan['languages']:
            out['no_language'] += 1
        else:
            kept.append(dict(row, typed=text, language=language(text)))
        seen.add(key)
    return kept, dict(out)


def _tail(text, limit=600):
    text = (text or '').strip()
    return text if len(text) <= limit else '…' + text[-limit:]


def draw(rows, plan):
    rng, chosen = random.Random(plan['seed']), []
    for lang in plan['languages']:
        mine = [r for r in rows if r['language'] == lang]
        chosen += rng.sample(mine, min(plan['sample'], len(mine)))
    rng.shuffle(chosen)
    # Mask credentials as the product does before it stores or classifies anything; keep only the end of an answer.
    return [dict(id=n, source=r['source'], language=r['language'], text=redact_text(r['text']), typed=redact_text(r['typed']),
                 context=_tail(redact_text(r['context']))) for n, r in enumerate(chosen)]


# ---- Labels ----------------------------------------------------------------------------------------------

def text_key(row):
    return hashlib.sha256(textutil.norm(row['typed']).encode()).hexdigest()[:16]


def groups(sample):
    """Identical texts get one label, so the maintainer answers each only once."""
    found = {}
    for row in sample:
        found.setdefault(text_key(row), []).append(row)
    return found


def split_ids(sample, kinds, plan):
    """The approvals to sort into keep and avoidable: these depend on what the agent had just said."""
    mine = [r['id'] for r in sample if kinds.get(text_key(r)) == 'continue']
    return sorted(random.Random(plan['seed']).sample(mine, min(plan['split_sample'], len(mine))))


KIND_HELP = ('1 続行・承認だけ  2 検証の依頼だけ  3 コミットなどの依頼だけ  4 それ以外  5 判断できない\n'
             'c 直前の AI の発言を見る  b 1つ戻る  q 保存して終える')
SPLIT_HELP = '1 残したい承認  2 減らせる一言  3 判断できない\nb 1つ戻る  q 保存して終える'


def _save(path, data):
    temporary = path.with_suffix('.tmp')
    with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w', encoding='utf-8') as out:
        json.dump(data, out, ensure_ascii=False, indent=1)
    temporary.replace(path)


def _clean(text):
    return re.sub(r'[\x00-\x08\x0b-\x1f\x7f-\x9f]', ' ', text)  # a stored escape sequence must not drive the terminal


def ask(items, answers, choices, show, help_text, save, read=input, write=print):
    """One key per item, saved after each. Returns False when the maintainer stopped before the end."""
    todo = [key for key in items if key not in answers]
    at = items.index(todo[0]) if todo else len(items)
    while at < len(items):
        key = items[at]
        write(f'\n[{at + 1}/{len(items)}] ' + show(key) + '\n' + help_text)
        while True:
            reply = read('> ').strip().lower()
            if reply == 'q':
                return False
            if reply == 'b' and at:
                at -= 1
                break
            if reply == 'c':
                write(show(key, True))
            elif reply.isdigit() and 1 <= int(reply) <= len(choices):
                answers[key] = choices[int(reply) - 1]
                save()
                at += 1
                break
            else:
                write('番号を入力してください。')
    return True


def label(plan, sample, path, read=input, write=print):
    data = json.loads(path.read_text(encoding='utf-8')) if path.exists() else dict(kinds={}, split={})
    found = groups(sample)

    def save():
        _save(path, data)

    def kind_text(key, context=False):
        row = found[key][0]
        if context:
            return '--- 直前の AI の発言（末尾）---\n' + (_clean(row['context']) or '（なし）')
        return '依頼: ' + _clean(row['typed'])
    if not ask(list(found), data['kinds'], plan['labels'], kind_text, KIND_HELP, save, read, write):
        return False
    by_id = {str(r['id']): r for r in sample}
    chosen = [str(i) for i in split_ids(sample, data['kinds'], plan)]
    data['split'] = {k: v for k, v in data['split'].items() if k in chosen}
    if chosen:
        write('\nここからは、続行・承認とした依頼を「残したい承認」と「減らせる一言」に分けます。')

    def split_text(key, context=False):
        row = by_id[key]
        return ('--- 直前の AI の発言（末尾）---\n' + (_clean(row['context']) or '（なし）')
                + '\n--- 依頼 ---\n' + _clean(row['typed']))
    return ask(chosen, data['split'], plan['split'], split_text, SPLIT_HELP, save, read, write)


# ---- Score -----------------------------------------------------------------------------------------------

def missed_because(text):
    """Why the rules did not call this a plain approval."""
    normalized, words = textutil.norm(text), textutil.keywords(text)
    if len(text.strip()) > 80:
        return 'length'
    if textutil._REFUSAL.search(normalized):
        return 'refusal_word'
    if not words:
        return 'no_keyword'
    if words - textutil._ACK - textutil._VERIFY - textutil._VCS - textutil._FILLER:
        return 'unknown_word'
    return 'other_kind'


def rates(confusion):
    """Precision and recall for "continue". confusion[label][prediction] is a count; unsure is left out."""
    sure = {k: v for k, v in confusion.items() if k != 'unsure'}
    hit = sure['continue']['continue']
    said, real = sum(v['continue'] for v in sure.values()), sum(sure['continue'].values())
    return dict(labelled=sum(sum(v.values()) for v in sure.values()), said=said, real=real, hit=hit,
                precision=round(hit / said, 3) if said else None, recall=round(hit / real, 3) if real else None)


def decide(result, plan):
    if result['labelled'] < plan['minimum'] or result['precision'] is None or result['recall'] is None:
        return 'pending'
    met = result['hit'] >= plan['precision'] * result['said'] and result['hit'] >= plan['recall'] * result['real']
    return 'met' if met else 'not_met'


def score(plan, sample, labels):
    found = groups(sample)
    if set(labels['kinds']) != set(found):
        raise SystemExit('Labels are not complete. Run "label" again.')
    chosen = split_ids(sample, labels['kinds'], plan)
    if set(labels['split']) != {str(i) for i in chosen}:
        raise SystemExit('The keep or avoidable labels are not complete. Run "label" again.')
    kinds = ('continue', 'verify', 'vcs', 'other')
    by_id, out = {r['id']: r for r in sample}, {}
    for lang in plan['languages']:
        tables = {}
        missed = Counter()
        for unit in ('requests', 'texts'):
            table = {t: dict.fromkeys(kinds, 0) for t in plan['labels']}
            rows = [r for r in sample if r['language'] == lang]
            if unit == 'texts':
                rows = list({text_key(r): r for r in rows}.values())
            for row in rows:
                truth, said = labels['kinds'][text_key(row)], textutil.followup_kind(row['text']) or 'other'
                table[truth][said] += 1
                if unit == 'requests' and truth == 'continue' and said != 'continue':
                    missed[missed_because(row['text'])] += 1
            tables[unit] = table
        split = Counter(labels['split'][str(i)] for i in chosen if by_id[i]['language'] == lang)
        result = {unit: rates(table) for unit, table in tables.items()}
        out[lang] = dict(confusion=tables, rates=result, missed=dict(sorted(missed.items())),
                         split={k: split[k] for k in plan['split']}, decision=decide(result['requests'], plan))
    return out


# ---- Steps -----------------------------------------------------------------------------------------------

def digests():
    return {key: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for key, name in FILES.items()}


def frozen():
    plan = json.loads(PLAN.read_text(encoding='utf-8'))
    changed = [FILES[k] for k, v in digests().items() if plan[k] != v]
    if changed or any(plan[k] != v for k, v in SETTINGS.items()):
        raise SystemExit('Changed since the plan was frozen: ' + ', '.join(changed or ['settings']))
    return plan


def counts(rows):
    return {lang: dict(requests=len(mine), texts=len(groups(mine)), sources=dict(sorted(Counter(r['source'] for r in mine).items())))
            for lang in SETTINGS['languages'] for mine in [[r for r in rows if r['language'] == lang]]}


def main(step):
    if step == 'count':
        rows, left_out = frame(collect(), SETTINGS)
        return print(json.dumps(dict(frame=counts(rows), left_out=left_out), indent=2))
    if step == 'freeze':
        if PLAN.exists() or OUT.exists():
            raise SystemExit('Already frozen or sampled.')
        PLAN.write_text(json.dumps(dict(SETTINGS, **digests()), indent=2) + '\n')
        return print(PLAN.relative_to(ROOT))
    plan, sample_path, labels_path = frozen(), OUT / 'sample.json', OUT / 'labels.json'
    if step == 'sample':
        if sample_path.exists():
            raise SystemExit('The sample is drawn once.')
        rows, left_out = frame(collect(), plan)
        chosen = draw(rows, plan)
        OUT.mkdir(parents=True, mode=0o700)
        _save(sample_path, dict(rows=chosen, frame=counts(rows), left_out=left_out))
        return print(json.dumps(dict(frame=counts(rows), left_out=left_out, sample=counts(chosen)), indent=2))
    if step not in ('label', 'score'):
        raise SystemExit(__doc__)
    saved = json.loads(sample_path.read_text(encoding='utf-8'))
    if step == 'label':
        done = label(plan, saved['rows'], labels_path)
        return print('\nすべて終わりました。' if done else '\n保存しました。同じコマンドで続きから始められます。')
    result = dict(run=plan['run'], **{k: plan[k] for k in FILES}, frame=saved['frame'], left_out=saved['left_out'],
                  sample=counts(saved['rows']), results=score(plan, saved['rows'], json.loads(labels_path.read_text(encoding='utf-8'))))
    EVIDENCE.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result['results'], indent=2))
