"""Bilingual development cases. These are not a precision sample."""
import json
from pathlib import Path
from collections import Counter
from tsumugi.preflight import conflicts

RULES = {'ja': '必ずoldFactoryを使う\nリスナーは必須です', 'en': 'Always use oldFactory()\nA listener is required\nAlways read the API guide'}
LINES = {'retire': 1, 'optional': 2}


def cases():
    for lang, name, task, kind in json.loads(Path(__file__).with_name('tasks-03.json').read_text()):
        expected = [dict(line=LINES[kind], change=kind)] if kind else []
        yield lang, name, expected, conflicts(task, RULES[lang], exact=True)


if __name__ == '__main__':
    for language in RULES:
        counts = Counter()
        for lang, name, expected, actual in cases():
            if lang == language:
                counts['cases'] += 1
                counts['correct'] += expected == actual
                counts['missed'] += sum(h not in actual for h in expected)
                counts['extra'] += sum(h not in expected for h in actual)
                if actual != expected:
                    print(lang, name, expected, actual)
        print(language, dict(counts))
