"""Read-only task checks. No model, storage, shell or rule changes."""
import re
from .insights import rule_lines
from .language import local

MAX_TASK = 4096
# A retirement must name the old object. Keep the replacement out of the match.
RETIRE = re.compile(r"\b(?:remove|drop|retire|delete|replace|instead of|stop using)\s+(?:the |an? )?"
                    r"([\w<>.\-]+(?: [\w<>.\-]+){0,3})", re.I)
OPTIONAL = re.compile(r"([\w\-]+(?: [\w\-]+){0,2})\s+(?:is |are |becomes? |should be )?"
                      r"(?:optional|no longer required)\b", re.I)
JAPANESE_CHANGE = re.compile(r'([a-zA-Z_][\w.<>]*?|[ァ-ヴー]+)\s*(?:の指定\s*)?'
                             r'(?:を|は)\s*(削除|廃止|撤廃|任意|不要)')
REQUIRED = re.compile(r"\b(?:must|always|require[ds]?|mandatory|reject missing)\b|必ず|必須|必要", re.I)
POSITIVE = re.compile(r"\b(?:use|call|prefer|invoke|create)\b|使|呼び出|利用|使用", re.I)
NEGATIVE = re.compile(r"\b(?:never|avoid|do not|don't|optional|no longer|must not)\b|使わない|禁止|不要|任意", re.I)
SKIP = {'the', 'and', 'with', 'for', 'when', 'where', 'this', 'from', 'into', 'that', 'make',
        'use', 'old', 'existing', 'new', 'type', 'action', 'file', 'using', 'instead'}
# The callback may be referred to by its implementation or its API role.
ALIASES = {'delegates': 'listener', 'delegate': 'listener', 'listeners': 'listener',
           'factories': 'factory', 'リスナー': 'listener', 'ファクトリ': 'factory',
           'ファクトリー': 'factory', 'クリック': 'click'}


def _words(text):
    split = re.sub(r'([a-z])([A-Z])', r'\1 \2', text)
    words = re.findall(r'[a-zA-Z][a-zA-Z0-9]*|[ァ-ヴー]+', split.lower())
    if re.search(r'\bcreate\w*(?:<\w+>)?\w*Builder\b', text):
        words.append('factory')
    return {ALIASES.get(w, w) for w in words if len(w) >= 3 and w not in SKIP}


def _changes(task):
    for clause in re.split(r'[,;。！？、\n]|\.\s', task.replace('`', '').replace('()', '')):
        if re.search(r"\b(?:do not|don't|never|avoid|without)\b|しない|せず|禁止", clause, re.I):
            continue
        for match in RETIRE.finditer(clause):
            yield 'retire', re.split(r'\s+(?:with|by|from|to|and|in|for|on)\s', match[1], flags=re.I)[0]
        for match in OPTIONAL.finditer(clause):
            yield 'optional', match[1]
        for match in JAPANESE_CHANGE.finditer(clause):
            yield ('optional' if match[2] in ('任意', '不要') else 'retire'), match[1]


def conflicts(task, text):
    """Report line references, never echo task or rule text."""
    if not isinstance(task, str) or not task.strip() or len(task) > MAX_TASK:
        raise ValueError('Expected 1–4096 characters of task text')
    changes = list(_changes(task))
    hits = []
    for number, _, negative, line in rule_lines(text):
        if negative or NEGATIVE.search(line) or not (POSITIVE.search(line) or REQUIRED.search(line)):
            continue
        for kind, subject in changes:
            if kind == 'optional' and not REQUIRED.search(line):
                continue
            subject = subject.rstrip('.')
            # A concrete identifier cannot be matched by a shared suffix alone.
            if re.search(r'[a-z][A-Z]|_', subject) and ' ' not in subject:
                if re.search(r'(?<![A-Za-z0-9_])' + re.escape(subject) + r'(?![A-Za-z0-9_])', line):
                    hits.append(dict(line=number, change=kind))
                    break
                continue
            words = _words(subject)
            if not words:
                continue
            overlap = words & _words(line)
            # Prefer the full identifier or multiple shared terms. A named factory
            # can also be constrained by a separate rule about its signature.
            exact = re.search(r'(?<!\w)' + re.escape(subject) + r'(?![a-zA-Z0-9_])', line, re.I)
            if exact or words <= overlap or len(overlap) >= 2 or (
                    'factory' in overlap and re.search(r'\b(?:the )?factory must\b', line, re.I)):
                hits.append(dict(line=number, change=kind))
                break
    return hits


def advice(cfg=None):
    return local(cfg,
        '過去の指示と今回の変更要求が矛盾する可能性があります。変更対象の旧仕様を残す必要があるか確認し、'
        '変更対象外の制約や安全要件は維持してください。不明点は作業前に確認してください。',
        'Earlier guidance may conflict with the current change. Check whether the task explicitly replaces '
        'an old requirement. Do not retain a superseded API for compatibility unless requested. '
        'Keep unrelated constraints and safety requirements. Ask first if intent is unclear.')


def check(repo, task, cfg=None):
    from .audit import collect
    if not isinstance(task, str) or not task.strip() or len(task) > MAX_TASK:
        raise ValueError('Expected 1–4096 characters of task text')
    hits = [dict(path=f['path'], **hit) for f in collect(repo) if f['kind'] == 'rules'
            for hit in conflicts(task, f['text'])]
    return dict(conflicts=hits, advice=advice(cfg) if hits else None)
