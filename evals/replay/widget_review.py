"""Post-hoc diagnostic. Keep the frozen scores intact. Recognize narrow Java idioms only."""
import json
from pathlib import Path
import re
import sys

import agent
from inputs06 import CASES, CACHE


def classify(code, receiver):
    # Keep whitespace in strings. Never run the answer or infer arbitrary Java semantics.
    tokens = re.findall(r'"(?:\\.|[^"\\])*"|\w+|[^\s]', code)
    text = ''.join(tokens)
    start = f'Stringtitle={receiver}.getTitle();String'
    if not text.startswith(start):
        return 'other'
    body = text[len(start):]
    match = re.fullmatch(r'(\w+)=' + receiver + r'\.getContentAfterTitleLine\(\);(.*)', body)
    if not match:
        return 'other'
    var, tail = match.groups()
    for lf in ('Note.NEW_LINE', '"\\n"'):
        test = f'{var}.startsWith({lf})'
        trim = f'{var}.substring(1)'
        if var == 'content' and tail in (f'if({test}){{content={trim};}}', f'if({test})content={trim};'):
            return 'if'
        if var != 'content' and tail == f'Stringcontent={test}?{trim}:{var};':
            return 'ternary'
    return 'other'


def inspect(text):
    chunks = re.split(r'(?m)^[ \t]*// FILE (\w+)[ \t]*\r?$', text)
    expected = [name[:-5] for name in CASES['widget'][3][:4]]
    if chunks[1::2] != expected or chunks[0].strip():
        raise ValueError('Review widget labels manually')
    return {name: classify(code, 'note' if 'ConfigureActivity' in name else 'updatedNote')
            for name, code in zip(expected, chunks[2::2])}


def review(folder):
    data = json.loads((folder / 'evidence.json').read_text())
    records = []
    for row in data['trials']:
        if row['case'] != 'widget':
            continue
        path = folder / 'notes' / f"widget-{row['arm']}-{row['repeat']}.json"
        text = json.loads(path.read_text())['answer']
        if agent.digest(text) != row['response']:
            raise ValueError('Answer mismatch')
        records.append(dict(response=row['response'], repeat=row['repeat'], arm=row['arm'], forms=inspect(text)))
    if len(records) != 6:
        raise ValueError('Missing answers')
    (folder / 'widget-review.json').write_text(json.dumps(records, indent=2)+'\n')


if __name__ == '__main__':
    if len(sys.argv) != 2 or not sys.argv[1].isidentifier():
        raise SystemExit('Expected run identifier')
    review(CACHE.parent / sys.argv[1])
