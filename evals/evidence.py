"""Summarize the public history-01 checks without raw responses or credentials."""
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


if __name__ == '__main__':
    for case, phase, passed, total in published():
        print(f'{case:6} {phase:7} {passed}/{total}')
