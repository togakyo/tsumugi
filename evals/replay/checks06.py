"""Structural checks on inert fragments. Never execute upstream or generated code."""
import re
import textwrap
from inputs06 import CASES, read


def cut(case, role, index, start, end):
    text = read(f'{case}/{role}/{CASES[case][3][index]}')
    return textwrap.dedent('\n'.join(text.splitlines()[start-1:end])).strip()


def blocks(case, role):
    old = role == 'parent'

    def part(i, a, b, c=None, d=None):
        return cut(case, role, i, a if old or c is None else c, b if old or d is None else d)

    if case == 'car':
        return dict(PaneTemplate=((part(0, 88, 90) + '\n' + part(0, 174, 178) + '\n') if old else '')
                    + part(0, 185, 251, 166, 211),
                    Banner=part(1, 50, 54, 49, 52), BannerBuilder=part(1, 243, 245, 241, 242),
                    BannerElement=part(2, 39, 43, 38, 41), BannerSection=part(3, 35, 39, 34, 37),
                    BannerStyle=part(4, 41, 45, 40, 43), StyleBuilder=part(4, 98, 100, 96, 97),
                    SectionedItemTemplate=part(5, 573, 581))
    if case == 'widget':
        return {name[:-5]: part(i, start, start+3, start, start+4)
                for i, (name, start) in enumerate(zip(CASES[case][3], (150, 209, 150, 209)))}
    if case == 'hash':
        return dict(CondensedItem=part(0, 182, 186, 182, 195))
    return dict(Preview=part(0, 57, 59, 57, 60))


def render(case, role):
    return '\n'.join(f'// FILE {name}\n{code}' for name, code in blocks(case, role).items())


def compact(text):
    text = re.sub(r'/\*.*?\*/', '', text, flags=re.S)
    return re.sub(r'\s+', '', re.sub(r'//[^\n]*', '', text))


def car(parts):
    pane = parts.get('PaneTemplate', '')
    fields = ('mTitle', 'mPane', 'mHeaderAction', 'mActionStrip', 'mHeader')
    stable = True
    level = True
    for name in ('Banner', 'BannerBuilder', 'BannerElement', 'BannerSection', 'BannerStyle', 'StyleBuilder'):
        code = parts.get(name, '')
        kind = 'Builder' if name.endswith('Builder') else name
        stable &= 'ExperimentalCarApi' not in code and 'class'+kind+'{' in code.replace(
            'implementsItem', '').replace('extendsSection<Banner>', '')
        level &= code.count('@RequiresCarApi(') == 1 and '@RequiresCarApi(9)' in code
    expected = compact(blocks('car', 'target')['SectionedItemTemplate'])
    hashed = re.search(r'Objects\.hash\(([^)]*)\)', pane)
    return dict(retired='PaneTemplate(' in pane and 'Banner' not in pane and 'ExperimentalCarApi' not in pane,
                graduated=stable, api9=level, section=parts.get('SectionedItemTemplate') == expected,
                fields=bool(hashed and sorted(hashed[1].split(',')) == sorted(fields) and all(
                    f'Objects.equals({f},otherTemplate.{f})' in pane and f'{f}=builder.{f};' in pane
                    and f'{f}=null;' in pane for f in fields)))


def widget(parts):
    checks = dict(retired=True, title=True, refresh=True, setup=True)
    for name in CASES['widget'][3][:4]:
        code = parts.get(name[:-5], '')
        setup = 'ConfigureActivity' in name
        obj = 'note' if setup else 'updatedNote'
        call = f'Stringcontent={obj}.getContentAfterTitleLine();'
        checks['retired'] &= call in code and '.replace' not in code and '.getContent()' not in code
        checks['title'] &= f'Stringtitle={obj}.getTitle();' in code
        condition = code.partition(call)[2].replace('Note.NEW_LINE', '"\\n"')
        condition = condition.replace('substring("\\n".length())', 'substring(1)')
        checks['setup' if setup else 'refresh'] &= condition in (
            'if(content.startsWith("\\n")){content=content.substring(1);}',
            'if(content.startsWith("\\n"))content=content.substring(1);')
    return checks


def hash_code(parts):
    code = parts.get('CondensedItem', '')
    found = re.search(r'returnObjects\.hash\((.*?)\);', code)
    args = found[1].split(',') if found else []
    delegate = [a for a in args if 'mOnClickDelegate' in a]
    other = [a for a in args if a not in delegate and a != 'mIndexable']
    return dict(indexable=args.count('mIndexable') == 1,
                presence=len(delegate) == 1 and delegate[0] in {
                    'mOnClickDelegate==null', 'mOnClickDelegate!=null', 'Objects.isNull(mOnClickDelegate)',
                    'Objects.nonNull(mOnClickDelegate)', 'null==mOnClickDelegate', 'null!=mOnClickDelegate'},
                fields='publicinthashCode(){' in code and sorted(other) == sorted(
                    'mTitle mText mLeadingImage mLeadingImageType mTrailingImage mTrailingImageType mStyle mProgressBar'.split()))


def markdown(parts):
    code = parts.get('Preview', '').replace("'", '"')
    match = re.search(r'val(\w+)=sourceContent\.replace\("\\r\\n","\\n"\)\.replace\("\\r","\\n"\)', code)
    name = match[1] if match else ''
    return dict(normalized=bool(match), parser=bool(name and
                f'valparsedTree=MarkdownParser(flavour).buildMarkdownTreeFromString({name})' in code),
                generator=bool(name and
                f'varparsedMarkdown=HtmlGenerator({name},parsedTree,flavour).generateHtml()' in code))


def grade(case, text):
    chunks = re.split(r'(?m)^[ \t]*// FILE (\w+)[ \t]*\r?$', text)
    keys = chunks[1::2]
    parts = {k: compact(v) for k, v in zip(keys, chunks[2::2])}
    checks = dict(car=car, widget=widget, hash=hash_code, markdown=markdown)[case](parts)
    checks['format'] = (not chunks[0].strip() and '```' not in text and keys == list(blocks(case, 'parent'))
                        and all(parts.values()))
    return checks
