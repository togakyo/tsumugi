"""Read-only task checks. No model, storage, shell or rule changes."""
import re
from .insights import rule_lines
from .language import local

MAX_TASK = 4096
# A retirement must name the old object. Keep the replacement out of the match.
RETIRE = re.compile(r"(?<!find and )(?<!search and )(?<![\w/-])(?:remove|drop|retire|delete|replace|deprecate|"
                    r"get rid of|(?:migrate|switch|move) (?:away )?from|instead of|stop using)\s+(?:the |an? )?"
                    r"([\w<>./\-]+(?:'s)?(?: [\w<>./\-]+(?:'s)?){0,3})(?![\w{\[])", re.I)
OPTIONAL = re.compile(r"([\w\-]+(?: [\w\-]+){0,2})\s+(?:is |are |becomes? |should be )?"
                      r"(?:optional|no longer required)\b", re.I)
_JA_NAME = r'([a-zA-Z_][a-zA-Z0-9_.<>]*|[ァ-ヴー]+)\s*(?:の指定\s*)?'
JAPANESE_CHANGE = re.compile(_JA_NAME + r'(?:を|は)\s*(削除|廃止|撤廃|任意|不要)')
# "A を B に置き換える" and "A から B に移行する" retire A. A negated verb does not, nor does "A を使わない関数".
JAPANESE_RETIRE = re.compile(_JA_NAME + r'(?:を\s*(?:[^をは]{1,60}?[にへ]\s*)?(?:置き換え|置換|差し替え|リネーム)(?!な|ず)'
                             r'|から\s*[^をは]{1,60}?[にへ]\s*(?:移行|切り替え|乗り換え)(?!な|ず)'
                             r'|(?:を|は)\s*(?:やめ(?!な|ず)|非推奨に|使わない(?:よう|でくだ|こと|\s*$)))')
REQUIRED = re.compile(r"\b(?:must|always|require[ds]?|mandatory|reject missing)\b|必ず|必須|必要", re.I)
POSITIVE = re.compile(r"\b(?:use|call|prefer|invoke|create)\b|使|呼び出|利用|使用", re.I)
NEGATIVE = re.compile(r"\b(?:never|avoid|do not|don't|optional|no longer|must not)\b|使わない|禁止|不要|任意", re.I)
SKIP = {'add', 'all', 'every', 'unused', 'the', 'and', 'with', 'for', 'when', 'where', 'this', 'from', 'into', 'that', 'make',
        'use', 'old', 'existing', 'new', 'type', 'action', 'file', 'using', 'instead'}
COMPOUND = re.compile(r'\w[/.\-]\w|\d')
JOINED = re.compile(r'\w+(?:[/_.\-]+\w+)+')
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


def _literal(name, line):
    return re.search(r'(?<![A-Za-z0-9_-])' + re.escape(name.removesuffix("'s")) + r'(?![A-Za-z0-9_-])', line, re.I)


def _name_reason(subject, line):
    """A shared Katakana noun needs evidence that the instruction actually names it."""
    for token in subject.split():
        token = token.strip('.').removesuffix("'s")
        if not _words(token):
            continue
        if re.fullmatch(r'[ァ-ヴー]+', token):
            name = re.escape(token)
            if re.search(r'`' + name + r'`|「' + name + r'」', line):
                return 'quoted'
            if re.search(r'(?<![一-龯々ァ-ヴーA-Za-z0-9_])' + name +
                         r'\s*を\s*(?:使う|使い|使って|使用|利用|呼び出|採用)', line):
                return 'object'
        elif re.search(r'[a-z][A-Z]|\w[_/.\-]\w', token) and _literal(token, line):
            return 'identifier'
        elif re.fullmatch(r'[A-Za-z][\w-]*', token) and re.search(r'`' + re.escape(token) + r'(?:\(\))?`', line, re.I):
            return 'quoted'
    return None


REASONS = {
    'quoted': ('規則で引用された名前と一致', 'Matches a name quoted in the rule'),
    'object': ('規則が使用を指示する対象と一致', 'Matches the object the rule says to use'),
    'identifier': ('コード名またはパスと一致', 'Matches a code name or path'),
    'required': ('必須条件に関する語と一致', 'Matches terms in a requirement'),
}


# An adjective in "read the optional field" does not relax a requirement.
_OPTIONAL_CHANGE = re.compile(
    r"\b(?:make(?:s)?\s+(?:the\s+)?([\w-]+(?: [\w-]+){0,2}?)\s+(?:an? )?optional"
    r"|([\w-]+(?: [\w-]+){0,2}?)\s+(?:(?:is|are|becomes?|should be|will be)\s+(?:now )?optional"
    r"|(?:(?:is|are) )?no longer required)"
    r"|([\w-]+)\s+optional(?=\s*$))\b", re.I)
_FENCE = re.compile(r' {0,3}(`{3,}|~{3,})')


def _task_text(task):
    """Ignore Markdown examples, quotations and hidden template instructions. Keep task lists."""
    visible = []
    fence = ''
    for line in re.sub(r'<!--.*?(?:-->|\Z)', ' ', task, flags=re.S).splitlines():
        if fence:
            end = line.strip()
            if len(end) >= len(fence) and not end.strip(fence[0]):
                fence = ''
        elif match := _FENCE.match(line):
            fence = match[1]
        elif not line.lstrip().startswith('>'):
            visible.append(line)
    return '\n'.join(visible)


def _changes(task, *, exact=False):
    if exact:
        task = _task_text(task)
    for clause in re.split(r'[,;。！？、\n]|\.\s|\s(?:->|=>|→)\s', task.replace('`', '').replace('()', '')):
        clause = clause.replace('使用しない', '使わない')  # a retirement, not a negated change
        if re.search(r"\b(?:do not|don't|never|avoid|without)\b|しない|せず|禁止", clause, re.I):
            continue
        if exact:
            clause = re.sub(r'「([ァ-ヴー]+)」', r'\1', clause)
            # Keep a separate, affirmative change in the same sentence visible.
            clause = re.sub(r"\b(?:does not|did not|doesn['’]t|didn['’]t|don’t|must not|will not|won['’]t)\s+"
                            r"(?:remove|drop|retire|delete|replace|deprecate|get rid of|stop using|make)\b",
                            " ", clause, flags=re.I)
            clause = re.sub(r"(?:削除|廃止|撤廃|置換|任意に|不要に)(?:しません|する必要(?:は|が)?(?:ない|ありません))",
                            " ", clause)
        for match in RETIRE.finditer(clause):
            yield 'retire', re.split(r'\s+(?:with|by|from|to|and|in|for|on)\s', match[1], flags=re.I)[0]
        for match in (_OPTIONAL_CHANGE if exact else OPTIONAL).finditer(clause):
            yield 'optional', next(group for group in match.groups() if group)
        for match in JAPANESE_CHANGE.finditer(clause):
            yield ('optional' if match[2] in ('任意', '不要') else 'retire'), match[1]
        for match in JAPANESE_RETIRE.finditer(clause):
            yield 'retire', match[1]


def conflicts(task, text, exact=False, *, explain=False):
    """Report line references, never echo task or rule text. With exact, as in the CLI and the MCP server, a retired
    object must share a code name with the rule. The published replays use the broad match, so it stays the default."""
    if not isinstance(task, str) or not task.strip() or len(task) > MAX_TASK:
        raise ValueError('Expected 1–4096 characters of task text')
    changes = list(_changes(task, exact=exact))
    hits = []
    for number, _, negative, line in rule_lines(text):
        if negative or NEGATIVE.search(line) or not (POSITIVE.search(line) or REQUIRED.search(line)):
            continue
        for kind, subject in changes:
            if kind == 'optional' and not REQUIRED.search(line):
                continue
            subject = subject.rstrip('.')
            if exact and kind == 'retire':
                reason = _name_reason(subject, line)
                if reason:
                    hits.append(dict(line=number, change=kind))
                    if explain:
                        hits[-1]['reason'] = reason
                    break
                continue
            # A concrete identifier cannot be matched by a shared suffix alone.
            if re.search(r'[a-z][A-Z]|_', subject) and ' ' not in subject:
                if re.search(r'(?<![A-Za-z0-9_])' + re.escape(subject) + r'(?![A-Za-z0-9_])', line):
                    hits.append(dict(line=number, change=kind))
                    break
                continue
            words = _words(subject)
            if not words:
                continue
            # A path, hyphenated name or version is one name. Its parts alone prove nothing.
            tokens = [t for t in subject.split() if _words(t)]
            if not all(_literal(t, line) for t in subject.split() if COMPOUND.search(t)):
                continue
            if any(re.search(r'[a-z][A-Z]|_' + (r'|[/.\-]' if len(tokens) == 1 else ''), t) and _literal(t, line)
                   for t in tokens):
                hits.append(dict(line=number, change=kind))
                break
            # Nor does an ordinary word inside a longer name in the rule, such as a path or a constant.
            overlap = words & _words(JOINED.sub(' ', line) if len(words) == 1 and len(tokens) == 1 else line)
            # Prefer the full identifier or multiple shared terms. A named factory
            # can also be constrained by a separate rule about its signature.
            phrase = len(tokens) > 1 and re.search(
                r'(?<!\w)' + re.escape(subject) + r'(?![a-zA-Z0-9_])', line, re.I)
            if phrase or words <= overlap or len(overlap) >= 2 or (
                    'factory' in overlap and re.search(r'\b(?:the )?factory must\b', line, re.I)):
                hits.append(dict(line=number, change=kind))
                break
    if explain:
        for hit in hits:
            if hit['change'] == 'optional':
                hit['reason'] = 'required'
    return hits


def advice(cfg=None):
    return local(cfg,
        '過去の指示と今回の変更要求が矛盾する可能性があります。変更対象の旧仕様を残す必要があるか確認し、'
        '変更対象外の制約や安全要件は維持してください。不明点は作業前に確認してください。',
        'Earlier guidance may conflict with the current change. Check whether the task explicitly replaces '
        'an old requirement. Do not retain a superseded API for compatibility unless requested. '
        'Keep unrelated constraints and safety requirements. Ask first if intent is unclear.')


def check(repo, task, cfg=None, *, explain=False):
    from .audit import collect
    if not isinstance(task, str) or not task.strip() or len(task) > MAX_TASK:
        raise ValueError('Expected 1–4096 characters of task text')
    hits = [dict(path=f['path'], **hit) for f in collect(repo) if f['kind'] == 'rules'
            for hit in conflicts(task, f['text'], exact=True, explain=explain)]
    return dict(conflicts=hits, advice=advice(cfg) if hits else None)
