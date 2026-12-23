"""Structural agreement only. Never import or execute either side of a replay."""
import ast
import re
import textwrap

from sources import read


def car(text):
    code = re.sub(r'/\*.*?\*/|//[^\n]*', '', text, flags=re.S)
    compact = re.sub(r'\s+', '', code)
    validation = compact.partition('if(mType==TYPE_MEDIA_PLAYBACK)')[2].partition('returnnewAction(this)')[0]
    return {
        'type': 'TYPE_MEDIA_PLAYBACK=6|TYPE_STANDARD;' in compact,
        'name': 'caseTYPE_MEDIA_PLAYBACK:return"MEDIA_PLAYBACK";' in compact,
        'factory': 'createMediaPlaybackActionBuilder(){returnnewBuilder(newAction(TYPE_MEDIA_PLAYBACK));' in compact,
        'api': compact.count('@RequiresCarApi(8)') >= 2,
        'permission': compact.count('@RequiresPermission(MEDIA_TEMPLATES)') >= 2,
        'listener': 'if(mOnClickDelegate==null)' in validation and 'thrownewIllegalStateException(' in validation,
        'appearance': 'mIcon!=null' in validation and 'mTitle!=null' in validation
                      and '!TextUtils.isEmpty(mTitle.toString())' in validation,
    }


def python_tree(text):
    try:
        return ast.parse(textwrap.dedent(re.sub(r'\A```(?:python|py)?\n|\n```\s*\Z', '', text)))
    except (SyntaxError, ValueError, RecursionError):
        return ast.Module(body=[], type_ignores=[])


NAMES = ('informational', 'success', 'redirection', 'client_error', 'server_error')


def http(text):
    methods = {f.name: f for f in python_tree(text).body if isinstance(f, ast.FunctionDef)}
    checks = {}
    for i, name in enumerate(NAMES, 1):
        f = methods.get('is_' + name)
        expr = ''
        if f and any(isinstance(d, ast.Name) and d.id == 'property' for d in f.decorator_list):
            if isinstance(f.body[-1], ast.Return) and f.body[-1].value:
                expr = ast.unparse(f.body[-1].value).replace('self.value', 'self')
        checks[name] = expr in (f'{100*i} <= self <= {100*i+99}', f'{100*i} <= self < {100*i+100}',
                                f'self // 100 == {i}')
    return checks


def slug(text):
    funcs = [f for f in python_tree(text).body if isinstance(f, ast.FunctionDef) and f.name == 'slugify']
    f = funcs[0] if funcs else None
    body = ast.unparse(f) if f else ''
    doc = (ast.get_docstring(f) or '').lower() if f else ''
    return {
        'lazy': '@keep_lazy_text' in body,
        'unicode': all(word in body for word in ('NFKC', 'NFKD', 'allow_unicode=False')),
        'collapse': "re.sub('[-\\\\s]+', '-', value)" in body,
        'final_strip': bool(re.search(r"return .*\.strip\('(?:-_|_-)'\)", body)),
        'documentation': ('dash' in doc or 'hyphen' in doc) and 'underscore' in doc and 'trailing' in doc
                         and 'underscore' in doc.split('trailing')[-1],
    }


CHECK = {'car': car, 'http': http, 'slug': slug}


def reference(case):
    raw = read(case, 1)
    if case == 'http':
        raw = '\n'.join(raw.splitlines()[32:52])
    result = CHECK[case](raw)
    if not all(result.values()):
        raise ValueError(f'Invalid reference: {result}')
    return result
