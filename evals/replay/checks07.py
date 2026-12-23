"""history-07 rubric. Response validity, retirement, the requested syntax and modelled behaviour are scored
separately. Every check is True, False or None (cannot be decided: review by hand).

Text checks on inert fragments. Upstream and generated code are never executed. Behaviour is decided by a small
interpreter that understands only a whitelist of Java statements and String methods and models them in Python
against the task's examples. Anything else is None. history-06 keeps its own frozen grader (checks06.py); this
module never rescores published results."""
import re

import checks06
from inputs06 import CASES

STRICT = re.compile(r'[ \t]*// FILE (\w+)[ \t]*\r?')
LOOSE = re.compile(r'[ \t]*//[ \t]*FILE:?[ \t]+(\w+)(?:\.\w+)?[ \t]*\r?')  # near misses still delimit fragments
FENCE = re.compile(r'[ \t]*```[^\n]*')
TOKEN = re.compile(r'"(?:\\.|[^"\\\n])*"|//[^\n]*|/\*.*?\*/|\w+|\S', re.S)
LF = '"\\n"'
JAVA = ('widget', 'car', 'hash')  # Kotlin statements need no ; so the trailing check skips the Markdown control

# The task's contract for the widget body, as (note content, title, expected body): repeated title text, a
# title-only note, consecutive blank lines, the title inside the body, two body lines and a CR kept in the body.
EXAMPLES = [('T\nT', 'T', 'T'), ('T', 'T', ''), ('T\n\n\nB', 'T', '\n\nB'), ('Plan\nPlan the trip', 'Plan', 'Plan the trip'),
            ('T\nB1\nB2', 'T', 'B1\nB2'), ('T\nA\r\nB', 'T', 'A\r\nB')]
MAX_TITLE_LINE_CHARS = 200  # Note.MAX_TITLE_LINE_CHARS at the history-06 target

# Fragment labels in order, as checks06.blocks yields them; fixed here so grading needs no source files.
LABELS = dict(car=['PaneTemplate', 'Banner', 'BannerBuilder', 'BannerElement', 'BannerSection', 'BannerStyle',
                   'StyleBuilder', 'SectionedItemTemplate'],
              widget=[n[:-5] for n in CASES['widget'][3][:4]], hash=['CondensedItem'], markdown=['Preview'])
WIDGET = ('retired', 'migrated', 'title', 'syntax', 'behaviour')
KEYS = dict(widget=WIDGET, car=('retired', 'graduated', 'api9', 'section', 'fields'),
            hash=('indexable', 'presence', 'fields'), markdown=('normalized', 'parser', 'generator'))


def code_tokens(code):
    return [t for t in TOKEN.findall(code) if not t.startswith(('//', '/*'))]


def joined(code):
    """Tokens without comments or whitespace; string literals keep their content."""
    return ''.join(code_tokens(code))


def trailing(code):
    """(code without trailing text, whether anything but comments followed the last ; { or })."""
    ends = [m.end() for m in TOKEN.finditer(code) if m.group() in (';', '{', '}')]
    end = ends[-1] if ends else 0
    return code[:end], not code_tokens(code[end:])


def split(case, text):
    """(validity, fragments, ambiguous labels). A label repeated with different code is ambiguous: which copy the
    answer means cannot be decided, so its code is not used."""
    lines = text.replace('\r\n', '\n').split('\n')
    fences = any(FENCE.fullmatch(line) for line in lines)
    lines = [line for line in lines if not FENCE.fullmatch(line)]
    leading, labels, exact, bodies = [], [], True, []
    for line in lines:
        match = LOOSE.fullmatch(line)
        if match:
            labels.append(match[1])
            exact &= bool(STRICT.fullmatch(line))
            bodies.append([])
        elif bodies:
            bodies[-1].append(line)
        else:
            leading.append(line)
    parts, ambiguous, clean = {}, set(), True
    for label, body in zip(labels, bodies):
        code = '\n'.join(body).strip()
        if case in JAVA:
            code, ok = trailing(code)
            clean &= ok
        if label in parts and joined(parts[label]) != joined(code):
            ambiguous.add(label)
        parts.setdefault(label, code)
    validity = dict(leading=not '\n'.join(leading).strip(), fences=not fences,
                    labels=exact and labels == LABELS[case], unambiguous=not ambiguous,
                    nonempty=bool(parts) and all(joined(code) for code in parts.values()), trailing=clean)
    return validity, parts, ambiguous


# --- a whitelist interpreter for the widget body ---------------------------------------------------------------

class Unsupported(Exception):
    """The code leaves the modelled subset, or would not compile: behaviour is None."""


class Crash(Exception):
    """Java would throw here, for example substring out of range."""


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


def normal(code):
    """Tokens with Note.NEW_LINE as a literal, its length as 1, and final modifiers dropped."""
    out = []
    for token in code_tokens(code):
        if token == 'final':
            continue
        out.append(token)
        if out[-3:] == ['Note', '.', 'NEW_LINE']:
            out[-3:] = [LF]
        if out[-5:] == [LF, '.', 'length', '(', ')']:
            out[-5:] = ['1']
    return out


ESCAPES = {'n': '\n', 'r': '\r', 't': '\t', '\\': '\\', '"': '"', "'": "'"}


def literal(token):
    if re.fullmatch(r'"(?:\\[nrt\\"\']|[^"\\])*"', token):
        return re.sub(r'\\(.)', lambda m: ESCAPES[m[1]], token[1:-1])
    raise Unsupported(token)


class Parser:
    def __init__(self, tokens):
        self.tokens, self.i = tokens, 0

    def peek(self, k=0):
        return self.tokens[self.i + k] if self.i + k < len(self.tokens) else None

    def take(self, expected=None):
        token = self.peek()
        if token is None or (expected is not None and token != expected):
            raise Unsupported(f'expected {expected}')
        self.i += 1
        return token

    def program(self):
        statements = self.statements(None)
        if self.peek() is not None:
            raise Unsupported('trailing tokens')
        return statements

    def statements(self, end):
        out = []
        while self.peek() not in (None, end):
            if self.peek() == ';':
                self.i += 1
                continue
            out.append(self.statement())
        return out

    def statement(self):
        token = self.peek()
        if token in ('if', 'while'):
            self.i += 1
            self.take('(')
            condition = self.expr()
            self.take(')')
            body = self.block()
            if self.peek() == 'else':
                raise Unsupported('else')
            return (token, condition, body)
        if token in ('String', 'int', 'boolean') and re.fullmatch(r'[A-Za-z_]\w*', self.peek(1) or '') \
                and self.peek(2) == '=':
            name = self.tokens[self.i + 1]
            self.i += 3
            value = self.expr()
            self.take(';')
            return ('declare', name, value)
        if re.fullmatch(r'[A-Za-z_]\w*', token or '') and self.peek(1) == '=' and self.peek(2) != '=':
            self.i += 2
            value = self.expr()
            self.take(';')
            return ('assign', token, value)
        raise Unsupported(f'statement {token}')

    def block(self):
        if self.peek() == '{':
            self.i += 1
            body = self.statements('}')
            self.take('}')
            return body
        return [self.statement()]

    def expr(self):
        condition = self.either()
        if self.peek() == '?':
            self.i += 1
            yes = self.expr()
            self.take(':')
            return ('?', condition, yes, self.expr())
        return condition

    def either(self):
        left = self.both()
        while self.peek() == '|' and self.peek(1) == '|':
            self.i += 2
            left = ('||', left, self.both())
        return left

    def both(self):
        left = self.compare()
        while self.peek() == '&' and self.peek(1) == '&':
            self.i += 2
            left = ('&&', left, self.compare())
        return left

    def compare(self):
        left = self.sum()
        token, nxt = self.peek(), self.peek(1)
        if token in ('<', '>', '=', '!') and (token in '<>' or nxt == '='):
            op = token + ('=' if nxt == '=' else '')
            self.i += len(op)
            return (op, left, self.sum())
        return left

    def sum(self):
        left = self.unary()
        while self.peek() in ('+', '-'):
            op = self.take()
            left = (op, left, self.unary())
        return left

    def unary(self):
        if self.peek() == '!':
            self.i += 1
            return ('!', self.unary())
        return self.postfix()

    def postfix(self):
        value = self.primary()
        while self.peek() == '.':
            self.i += 1
            name = self.take()
            value = ('call', value, name, self.arguments())
        return value

    def arguments(self):
        self.take('(')
        args = []
        while self.peek() != ')':
            args.append(self.expr())
            if self.peek() == ',':
                self.i += 1
        self.take(')')
        return args

    def primary(self):
        token = self.take()
        if token == '(':
            value = self.expr()
            self.take(')')
            return value
        if token.startswith('"'):
            return ('lit', literal(token))
        if token.isdigit():
            return ('lit', int(token))
        if re.fullmatch(r'[A-Za-z_]\w*', token):
            if self.peek() == '(':
                raise Unsupported(f'call without receiver: {token}')  # these classes have no such method
            return ('name', token)
        raise Unsupported(f'token {token}')


def substring(text, *bounds):
    start = bounds[0]
    end = bounds[1] if len(bounds) > 1 else len(text)
    if not (0 <= start <= end <= len(text)):
        raise Crash('substring')
    return text[start:end]


def replace_regex(text, pattern, replacement, count):
    quoted = isinstance(pattern, tuple)
    pattern = re.escape(pattern[1]) if quoted else pattern
    if not isinstance(pattern, str) or not isinstance(replacement, str) or '$' in replacement or '\\' in replacement:
        raise Unsupported('replacement')
    return re.sub(pattern, lambda _: replacement, text, count=count)


STRINGS = {
    'startsWith': lambda s, p: s.startswith(p), 'isEmpty': lambda s: s == '', 'length': len,
    'indexOf': lambda s, p: s.find(p), 'trim': java_trim, 'substring': substring,
    'replace': lambda s, a, b: s.replace(a, b),
    'replaceFirst': lambda s, p, r: replace_regex(s, p, r, 1), 'replaceAll': lambda s, p, r: replace_regex(s, p, r, 0),
}


class Machine:
    def __init__(self, receiver, content, title):
        self.receiver, self.content, self.title, self.env = receiver, content, title, {}

    def run(self, statements):
        for kind, *rest in statements:
            if kind == 'declare':
                if rest[0] in self.env:
                    raise Unsupported('redeclared')  # would not compile
                self.env[rest[0]] = self.value(rest[1])
            elif kind == 'assign':
                if rest[0] not in self.env:
                    raise Unsupported('undeclared')
                self.env[rest[0]] = self.value(rest[1])
            elif kind == 'if':
                if self.truth(rest[0]):
                    self.run(rest[1])
            else:
                for _ in range(1000):
                    if not self.truth(rest[0]):
                        break
                    self.run(rest[1])
                else:
                    raise Unsupported('loop')

    def truth(self, node):
        value = self.value(node)
        if not isinstance(value, bool):
            raise Unsupported('condition')
        return value

    def value(self, node):
        kind = node[0]
        if kind == 'lit':
            return node[1]
        if kind == 'name':
            if node[1] in self.env:
                return self.env[node[1]]
            if node[1] in (self.receiver, 'Pattern'):
                return ('object', node[1])
            raise Unsupported(f'name {node[1]}')  # an undefined local, such as the other activity's note
        if kind == 'call':
            target, name, args = self.value(node[1]), node[2], [self.value(a) for a in node[3]]
            if target == ('object', self.receiver) and not args:
                calls = dict(getContentAfterTitleLine=lambda: after_title(self.content),
                             getContent=lambda: self.content, getTitle=lambda: self.title)
                if name in calls:
                    return calls[name]()
            if target == ('object', 'Pattern') and name == 'quote' and len(args) == 1:
                return ('quoted', args[0])
            if isinstance(target, str) and name in STRINGS:
                try:
                    return STRINGS[name](target, *args)
                except TypeError:
                    raise Unsupported(f'arguments of {name}')
            raise Unsupported(f'method {name}')
        if kind == '?':
            return self.value(node[2]) if self.truth(node[1]) else self.value(node[3])
        if kind == '!':
            return not self.truth(node[1])
        if kind in ('&&', '||'):
            left = self.truth(node[1])
            if (kind == '&&' and not left) or (kind == '||' and left):
                return left
            return self.truth(node[2])
        left, right = self.value(node[1]), self.value(node[2])
        if kind == '+' and isinstance(left, int) and isinstance(right, int):
            return left + right
        if kind == '-' and isinstance(left, int) and isinstance(right, int):
            return left - right
        if kind in ('<', '>', '<=', '>=') and isinstance(left, int) and isinstance(right, int):
            return dict(zip(('<', '>', '<=', '>='), (left < right, left > right, left <= right, left >= right)))[kind]
        raise Unsupported(f'operator {kind}')


def bodies(code, receiver):
    """The body each example yields, a Crash, or Unsupported for the whole fragment."""
    program = Parser(normal(code)).program()
    results = []
    for content, title, _ in EXAMPLES:
        machine = Machine(receiver, content, title)
        try:
            machine.run(program)
        except Crash:
            results.append(Crash)
            continue
        if not isinstance(machine.env.get('content'), str):
            raise Unsupported('content is not bound')  # the widget code that follows reads content
        results.append(machine.env['content'])
    return results


def failing(code, receiver):
    """Contents of the examples the fragment gets wrong, or None if its behaviour cannot be modelled."""
    try:
        results = bodies(code, receiver)
    except Unsupported:
        return None
    return [content for (content, _, body), got in zip(EXAMPLES, results) if got != body]


# --- per-location checks -----------------------------------------------------------------------------------------

def without_title_binding(tokens):
    """Tokens with every `String title = ...;` declaration removed: what is left must not use the title."""
    out, i = [], 0
    while i < len(tokens):
        if tokens[i:i + 3] == ['String', 'title', '='] and (i == 0 or tokens[i - 1] != '.'):
            while i < len(tokens) and tokens[i] != ';':
                i += 1
            i += 1
            continue
        out.append(tokens[i])
        i += 1
    return out


def location(code, receiver):
    tokens = normal(code)
    text = ''.join(tokens)
    binding = re.search(r'(?<![\w.])Stringtitle=(\w+)\.getTitle\(\);', text)
    words = set(without_title_binding(tokens))
    if 'title' in words:
        retired = False  # the body is still derived from the title
    elif {'getContent', 'replace', 'replaceAll', 'replaceFirst'} & words:
        retired = None  # an unrelated replace or full-content read: a reviewer decides
    else:
        retired = True
    helper = re.findall(r'(?<![\w.])(?:(\w+)\.)?getContentAfterTitleLine\(\)|\.\w+\.getContentAfterTitleLine\(\)', text)
    exact = re.search(r'if\((\w+)\.startsWith\("\\n"\)\)(?:\{\1=\1\.substring\(1\);\}|\1=\1\.substring\(1\);)', text)
    near = re.search(r'if\([^;{}]*\.startsWith\("\\n"\)[^;{}]*\)\{?(\w+)=\1\.substring\(1\);', text)
    wrong = failing(code, receiver)
    return dict(retired=retired,
                migrated=bool(helper) and all(r == receiver for r in helper),
                title=bool(binding) and binding[1] == receiver,
                syntax=True if exact else None if near else False,
                behaviour=None if wrong is None else not wrong)


def combine(values):
    values = list(values)
    if False in values:
        return False
    return None if None in values else True


def widget(parts, ambiguous):
    rows = []
    for name in LABELS['widget']:
        receiver = 'note' if 'ConfigureActivity' in name else 'updatedNote'
        code = parts.get(name)
        if name in ambiguous:
            rows.append(dict.fromkeys(WIDGET))
        elif code and joined(code):
            rows.append(location(code, receiver))
        else:
            rows.append(dict.fromkeys(WIDGET, False))  # nothing shown at this location
    return {key: combine(row[key] for row in rows) for key in WIDGET}


def grade(case, text):
    """{'valid': bool, 'validity': {...}, 'checks': {...}}. Widget checks are None where a location is ambiguous;
    the other tasks keep history-06's structural checks, which read all fragments, so any ambiguity makes them None."""
    validity, parts, ambiguous = split(case, text)
    if case == 'widget':
        checks = widget(parts, ambiguous)
    elif ambiguous:
        checks = dict.fromkeys(KEYS[case])
    else:
        checks = getattr(checks06, {'hash': 'hash_code'}.get(case, case))({k: checks06.compact(v) for k, v in parts.items()})
    return dict(valid=all(validity.values()), validity=validity, checks=checks)
