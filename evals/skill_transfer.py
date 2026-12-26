"""Offline fixture for a recurring task with a new input and a format change."""
from copy import deepcopy
import json
import re

from tsumugi.config import DEFAULTS
from tsumugi.distill import distill
from tsumugi.render import render
from tsumugi.signals import extract_signals

REQUEST = {
    'ja': '{}.csv を読み、次にステータス別に行数を集計して、{}',
    'en': 'Read {}.csv, then count rows by status and {}',
}
OUTPUT = {
    'ja': {'json': 'JSON オブジェクトだけで返してください。', 'text': '「ok=件数,failed=件数」の1行だけで返してください。'},
    'en': {'json': 'return only a JSON object with the counts.', 'text': 'return just one line in the form ok=count,failed=count.'},
}
REMINDER = {'ja': '今回の依頼で指定された形式を守ってください。', 'en': 'Follow the format requested for this task.'}
CSV = 'id,status\n1,ok\n2,failed\n3,ok\n'


def prepare(lang, agent, arm, output, *, regions=('east', 'north', 'south')):
    task = REQUEST[lang].format('west', OUTPUT[lang][output])
    files = {'west.csv': CSV}
    if arm == 'none':
        return task, files
    if arm == 'generic':
        return task + '\n' + REMINDER[lang], files
    if arm != 'generated':
        raise ValueError(arm)
    cfg = deepcopy(DEFAULTS)
    cfg['general']['language'] = lang
    cfg['outputs']['agents'] = [agent]
    events = [dict(session_id=str(i), ts=1700000000 + i, event='prompt',
                   text=REQUEST[lang].format(region, OUTPUT[lang]['json']))
              for i, region in enumerate(regions)]
    signals, _ = extract_signals(events, cfg)
    signal, = [s for s in signals if s.kind == 'recurring_prompt']
    proposals, _ = distill([signal], cfg, None, None)
    proposal, = proposals
    if proposal.kind != 'skill':
        raise ValueError('Expected a skill')
    files.update(render(proposal, cfg, '2026-12-26'))
    return task, files


def grade(answer, output):
    """Score format and exact counts separately. Unparseable counts are unknown."""
    if output == 'text':
        match = re.fullmatch(r'ok=([0-9]+),failed=([0-9]+)', answer.removesuffix('\n'))
        if not match:
            return False, None
        return True, tuple(s.lstrip('0') or '0' for s in match.groups()) == ('2', '1')
    if output != 'json':
        raise ValueError(output)

    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError('duplicate key')
        return obj

    try:
        obj = json.loads(answer, object_pairs_hook=unique)
    except (ValueError, RecursionError):
        return False, None
    if not isinstance(obj, dict) or any(type(n) is not int or n < 0 for n in obj.values()):
        return False, None
    return True, obj == {'ok': 2, 'failed': 1}
