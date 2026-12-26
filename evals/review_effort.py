"""Opt-in local rehearsal. Only aggregate counts and timings go to stdout."""
import argparse
import json
import random
import sys
import time
from collections import defaultdict
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from tsumugi import audit, audit_reviews

ARMS = ('on_demand', 'inline')


def schedule(findings, rng):
    """Sample one occurrence per target, balancing arms within each kind."""
    targets = defaultdict(list)
    for f in findings:
        for place in f.get('review_ids', {}):
            target = f.get('name') or f.get('command') or f.get('ref')
            targets[f['kind'], target].append((f, place))
    # The preview reveals the whole line, including other targets on it.
    # Give single-location targets first choice and never show a line twice.
    groups = defaultdict(list)
    used = set()
    candidates = list(targets.values())
    rng.shuffle(candidates)
    for occurrences in sorted(candidates, key=len):
        available = [(f, place) for f, place in occurrences if place not in used]
        if available:
            f, place = rng.choice(available)
            used.add(place)
            groups[f['kind']].append((f, place))
    trials = []
    offset = rng.randrange(2)
    for group in groups.values():
        rng.shuffle(group)
        for f, place in group:
            trials.append((ARMS[offset], f, place))
            offset = 1 - offset
    rng.shuffle(trials)
    return trials


def plan(result, seed):
    findings = result['findings']
    trials = schedule(findings, random.Random(seed))
    counts = {arm: sum(a == arm for a, _, _ in trials) for arm in ARMS}
    occurrences = sum(len(f.get('review_ids', {})) for f in findings)
    return dict(seed=seed, name_check=result['name_check']['status'], occurrences=occurrences,
                arms=counts, comparable=all(counts.values())), trials


def show(message):
    for line in message.splitlines():
        print(''.join(c if c.isprintable() else ' ' for c in line), file=sys.stderr, flush=True)


def ask(prompt, choices):
    while True:
        print(prompt, file=sys.stderr, end=' ', flush=True)
        answer = input().strip().lower()
        if answer in choices:
            return answer


def trial(repo, result, arm, f, place):
    item = dict(f, places=[place], review_ids={})
    # Render just the occurrence using the audit CLI's existing wording.
    lines = audit.describe(dict(result, findings=[item], reviewed=[]))
    summary = next(line for line in lines if line.startswith('  - '))
    preview = audit_reviews._preview(repo, f, place)
    opened = arm == 'inline'
    prompt = '維持(k) / 非表示(m) / 保留(l)'
    start = time.monotonic()
    show(summary)
    if opened:
        show(preview)
        first = ask(prompt, ('k', 'm', 'l'))
    else:
        first = ask(prompt + ' / 修正案を見る(p)', ('k', 'm', 'l', 'p'))
        if first == 'p':
            show(preview)
            opened = True
            first = ask(prompt, ('k', 'm', 'l'))
    elapsed = time.monotonic() - start
    if not opened:
        show(preview)
    final = ask('修正案を踏まえた最終判断（Enter で同じ） ' + prompt, ('', 'k', 'm', 'l')) or first
    useful = ask('この指摘は役立ちましたか？ はい(y) / 不要(n) / 不明(?)', ('y', 'n', '?'))
    return dict(seconds=elapsed, preview=opened, changed=first != final,
                mute_reversed=first == 'm' and final != 'm', initial_mute=first == 'm',
                deferred=final == 'l', unnecessary=useful == 'n', useful=useful == 'y', unknown=useful == '?')


def summarize(rows):
    return dict(n=len(rows), median_seconds=round(median(r['seconds'] for r in rows), 2) if rows else None,
                **{k: sum(r[k] for r in rows) for k in (
                    'preview', 'changed', 'mute_reversed', 'initial_mute', 'deferred', 'unnecessary', 'useful', 'unknown')})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('repo', type=Path)
    parser.add_argument('--seed', type=int, default=42)
    parser.add_argument('--plan', action='store_true', help='本文を表示せず、比較できる件数だけを集計')
    args = parser.parse_args()
    if not args.plan and (not sys.stdin.isatty() or not sys.stderr.isatty()):
        parser.error('入力と指摘の表示には端末が必要です。')
    repo = args.repo.resolve(strict=True)
    if not repo.is_dir():
        parser.error('リポジトリのディレクトリを指定してください。')
    result = audit.run(repo)
    report, trials = plan(result, args.seed)
    if args.plan:
        print(json.dumps(report, indent=2))
        return
    if not report['comparable']:
        show('対象が2件未満のため、表示方法を比較できません。')
    rows = {arm: [] for arm in ARMS}
    if trials:
        show(f'今回の対象 {len(trials)} 件。本文を端末に表示します。判断は保存しません。')
        ask('最初の判断までの時間を測ります。Enter で開始、Ctrl+C で中止。', ('',))
    for i, (arm, f, place) in enumerate(trials, 1):
        show(f'\n[{i}/{len(trials)}]')
        rows[arm].append(trial(repo, result, arm, f, place))
    print(json.dumps(dict(seed=args.seed, name_check=result['name_check']['status'],
                          arms={arm: summarize(items) for arm, items in rows.items()}), indent=2))


if __name__ == '__main__':
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        sys.exit('中止しました。')
