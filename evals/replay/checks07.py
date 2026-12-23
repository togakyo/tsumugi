"""history-07 rubric. Response validity, retirement, the requested syntax and modelled behaviour are scored
separately. Every check is True, False or None (cannot be decided: review by hand).

Text checks on inert fragments. Upstream and generated code are never executed. Behaviour is decided only for
a few recognised statement forms, by modelling them in Python against the task's examples. history-06 keeps
its own frozen grader (checks06.py); this module never rescores published results."""
import re

import checks06
from inputs06 import CASES

LABEL = re.compile(r'(?m)^[ \t]*// FILE (\w+)[ \t]*\r?$')
FENCE = re.compile(r'(?m)^[ \t]*```[^\n]*\n?')
TOKEN = re.compile(r'"(?:\\.|[^"\\\n])*"|//[^\n]*|/\*.*?\*/|\w+|\S', re.S)
LF = '"\\n"'

# The task's contract for the widget body, as (note content, title, expected body). Repeated title text,
# a title-only note, consecutive blank lines and the title inside the body.
EXAMPLES = [('T\nT', 'T', 'T'), ('T', 'T', ''), ('T\n\n\nB', 'T', '\n\nB'), ('Plan\nPlan the trip', 'Plan', 'Plan the trip')]
MAX_TITLE_LINE_CHARS = 1000  # larger than any example: the limit plays no part here


# Fragment labels in order, as checks06.blocks yields them; fixed here so grading needs no source files.
LABELS = dict(car=['PaneTemplate', 'Banner', 'BannerBuilder', 'BannerElement', 'BannerSection', 'BannerStyle',
                   'StyleBuilder', 'SectionedItemTemplate'],
              widget=[n[:-5] for n in CASES['widget'][3][:4]], hash=['CondensedItem'], markdown=['Preview'])


def expected(case):
    return LABELS[case]


def split(case, text):
    """(validity, fragments). Fragments is None when a label repeats with different code: which one the answer
    means cannot be decided, so nothing is extracted from it."""
    fences = bool(FENCE.search(text))
    clean = FENCE.sub('', text)
    chunks = LABEL.split(clean)
    labels, bodies = chunks[1::2], [c.strip() for c in chunks[2::2]]
    seen = {}
    ambiguous = False
    for label, body in zip(labels, bodies):
        if label in seen and joined(seen[label]) != joined(body):
            ambiguous = True
        seen.setdefault(label, body)
    validity = dict(leading=not chunks[0].strip(), fences=not fences, labels=labels == expected(case),
                    unambiguous=not ambiguous, nonempty=all(bodies))
    return validity, None if ambiguous else seen


def joined(code):
    """Tokens without comments or whitespace; string literals keep their content."""
    return ''.join(t for t in TOKEN.findall(code) if not t.startswith(('//', '/*')))


def java_trim(text):
    start, end = 0, len(text)
    while start < end and ord(text[start]) <= 32:
        start += 1
    while end > start and ord(text[end - 1]) <= 32:
        end -= 1
    return text[start:end]


def after_title(content):
    """Note.getContentAfterTitleLine at the history-06 target, modelled in Python."""
    trimmed = java_trim(content)
    end = trimmed.find('\n')
    return trimmed[end:] if -1 < end < MAX_TITLE_LINE_CHARS else ''


def strip(count):
    def body(content, title):
        text = after_title(content)
        return text[count:] if text.startswith('\n') else text
    return body


def retained(content, title):
    """The parent's global substitution."""
    rest = content.replace(title, '')
    index = rest.find('\n') + 1
    return rest[index if index < len(rest) else 0:]


def normal(code):
    text = joined(code).replace('Note.NEW_LINE', LF)
    return text.replace(LF + '.length()', '1')


HELPER = r'(?:(\w+)\.)?getContentAfterTitleLine\(\);'
FORMS = [  # (name, pattern). The substring count is read from the last captured group.
    ('if', r'Stringcontent=' + HELPER + r'if\(content\.startsWith\("\\n"\)\)(?:\{content=content\.substring\((\d+)\);\}'
           r'|content=content\.substring\((\d+)\);)'),
    ('ternary', r'String(\w+)=' + HELPER + r'Stringcontent=\1\.startsWith\("\\n"\)\?\1\.substring\((\d+)\):\1;'),
    ('ternary', r'Stringcontent=' + HELPER + r'content=content\.startsWith\("\\n"\)\?content\.substring\((\d+)\):content;'),
    ('retained', r'StringcontentWithoutTitle=(\w+)\.getContent\(\)\.replace\(title,""\);intindexOfNewline='
                 r'contentWithoutTitle\.indexOf\("\\n"\)\+1;Stringcontent=contentWithoutTitle\.substring\('
                 r'indexOfNewline<contentWithoutTitle\.length\(\)\?indexOfNewline:0\);'),
]


def behaviour(text):
    """Whether the fragment's body derivation meets every example, or None if its form is not recognised."""
    rest = re.sub(r'Stringtitle=(?:\w+\.)?getTitle\(\);', '', text, count=1)
    for name, pattern in FORMS:
        match = re.fullmatch(pattern, rest)
        if match:
            if name == 'retained':
                model = retained
            else:
                model = strip(int(next(g for g in reversed(match.groups()) if g)))
            return all(model(content, title) == body for content, title, body in EXAMPLES)
    return None


def location(code, receiver):
    text = normal(code)
    helper = re.findall(r'(?:(\w+)\.)?getContentAfterTitleLine\(\)', text)
    return dict(
        retired='.replace(' not in text and '.getContent()' not in text,
        migrated=bool(helper) and all(r == receiver for r in helper),
        title=f'Stringtitle={receiver}.getTitle();' in text,
        syntax=bool(re.search(r'if\((\w+)\.startsWith\("\\n"\)\)(?:\{\1=\1\.substring\(1\);\}|\1=\1\.substring\(1\);)', text)),
        behaviour=behaviour(text))


def combine(values):
    values = list(values)
    if False in values:
        return False
    return None if None in values else True


WIDGET = ('retired', 'migrated', 'title', 'syntax', 'behaviour')
KEYS = dict(widget=WIDGET, car=('retired', 'graduated', 'api9', 'section', 'fields'),
            hash=('indexable', 'presence', 'fields'), markdown=('normalized', 'parser', 'generator'))


def widget(parts):
    rows = []
    for name in CASES['widget'][3][:4]:
        receiver = 'note' if 'ConfigureActivity' in name else 'updatedNote'
        code = parts.get(name[:-5])
        rows.append(location(code, receiver) if code else dict.fromkeys(WIDGET, False))
    return {key: combine(row[key] for row in rows) for key in WIDGET}


def grade(case, text):
    """{'valid': bool, 'validity': {...}, 'checks': {...}}. Checks are None when the response is ambiguous."""
    validity, parts = split(case, text)
    if parts is None:
        checks = dict.fromkeys(KEYS[case])
    elif case == 'widget':
        checks = widget(parts)
    else:  # structure as frozen in history-06, on fragments that are no longer ambiguous
        checks = getattr(checks06, {'hash': 'hash_code'}.get(case, case))({k: checks06.compact(v) for k, v in parts.items()})
    return dict(valid=all(validity.values()), validity=validity, checks=checks)
