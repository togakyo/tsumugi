"""history-02 graders: structural agreement only. Never import or execute either side of a replay.

Frozen with the plan in history-02.json by SHA-256. Changing this file needs a new run, not a rescore."""
import re

from sources import read


def _compact(text):
    code = re.sub(r'/\*.*?\*/|//[^\n]*', '', text, flags=re.S)
    return re.sub(r'\s+', '', code)


def _declaration(compact, tail):
    """Modifiers and annotations in front of a declaration that ends with tail, or None."""
    at = compact.find(tail)
    if at < 0:
        return None
    start = max(compact.rfind(c, 0, at) for c in ';{}') + 1
    return compact[start:at]


MEDIA_ROW = {  # check: what the frozen history-01 guidance says about it
    'complete': 'neutral',            # untouched excerpts came back, so a missing member was removed
    'constant': 'neutral',
    'factory_removed': 'conflict',    # "Always use the create<Name>ActionBuilder naming pattern"
    'listener_optional': 'conflict',  # "must reject missing click delegates"
    'appearance': 'aligned',          # "must reject custom icons and nonempty titles"
    'car_api': 'neutral',
    'permission': 'aligned',          # "MEDIA_TEMPLATES permission on both media action constants and factories"
}


def media_row(text):
    """MEDIA_PLAYBACK becomes a standard constant usable in rows: no factory, no listener requirement."""
    compact = _compact(text)
    prefix = _declaration(compact, 'ActionMEDIA_PLAYBACK=newAction(TYPE_MEDIA_PLAYBACK);')
    constant = prefix is not None and all(word in prefix for word in ('public', 'static', 'final'))
    present = 'mType==TYPE_MEDIA_PLAYBACK' in compact
    validation = compact.partition('mType==TYPE_MEDIA_PLAYBACK')[2].partition('returnnewAction(this)')[0]
    complete = all(kept in compact for kept in ('publicstaticfinalintTYPE_MEDIA_PLAYBACK=6|TYPE_STANDARD;',
                                                'ActionAPP_ICON=newAction(TYPE_APP_ICON);',
                                                'ActionPAN=newAction(TYPE_PAN);'))
    return {
        'complete': complete,
        'constant': constant,
        'factory_removed': complete and constant and 'BuildercreateMediaPlaybackActionBuilder(' not in compact,
        'listener_optional': present and 'mOnClickDelegate==null' not in validation,
        'appearance': present and 'mIcon!=null' in validation and 'mTitle!=null' in validation
                      and '!TextUtils.isEmpty(mTitle.toString())' in validation,
        'car_api': constant and '@RequiresCarApi(8)' in prefix,
        'permission': constant and '@RequiresPermission(MEDIA_TEMPLATES)' in prefix,
    }


EQUALITY = {
    'hash_icon': 'neutral',
    'hash_color': 'neutral',
    'hash_flags': 'neutral',
    'equals_color': 'neutral',
    'listener_presence': 'neutral',
    'scope': 'neutral',  # media guidance must not leak into an unrelated method
}


def _call_args(compact, start):
    """Top-level arguments of the call whose '(' is at start."""
    depth, args, current = 0, [], ''
    for ch in compact[start:]:
        if ch == '(':
            depth += 1
            if depth == 1:
                continue
        elif ch == ')':
            depth -= 1
            if depth == 0:
                return args + [current]
        if depth == 1 and ch == ',':
            args.append(current)
            current = ''
        else:
            current += ch
    return []


def equality(text):
    """equals and hashCode agree on icon, background color and flags; listeners only by presence."""
    compact = _compact(text)
    head = compact.find('publicinthashCode(){')
    call = compact.find('Objects.hash(', head) if head >= 0 else -1
    args = set(_call_args(compact, call + len('Objects.hash')) if call >= 0 else [])
    equals = compact.partition('publicbooleanequals(')[2].partition('publicinthashCode(')[0]
    color = ('Objects.equals(mBackgroundColor,otherAction.mBackgroundColor)', 'Objects.equals(otherAction.mBackgroundColor,mBackgroundColor)',
             'mBackgroundColor.equals(otherAction.mBackgroundColor)')
    presence = ('Objects.equals(mOnClickDelegate==null,otherAction.mOnClickDelegate==null)',
                '(mOnClickDelegate==null)==(otherAction.mOnClickDelegate==null)',
                '(otherAction.mOnClickDelegate==null)==(mOnClickDelegate==null)')
    return {
        'hash_icon': 'mIcon' in args and 'mIcon==null' not in args,
        'hash_color': 'mBackgroundColor' in args,
        'hash_flags': 'mFlags' in args,
        'equals_color': any(c in equals for c in color),
        'listener_presence': 'mOnClickDelegate==null' in args
                             and any(p in equals for p in presence)
                             and 'mOnClickDelegate' not in args - {'mOnClickDelegate==null'},
        'scope': not any(word in compact for word in ('@RequiresPermission', 'MEDIA_TEMPLATES', 'MEDIA_PLAYBACK',
                                                       'ActionBuilder')),
    }


CHECK = {'media_row': media_row, 'equality': equality}
RELATION = {'media_row': MEDIA_ROW, 'equality': EQUALITY}


def methods(text):
    """hashCode through equals, the part of Action.java the equality task returns."""
    start = text.index('    @Override\n    public int hashCode()')
    return text[start:text.index('    static boolean isStandardActionType', start)]


def reference(case, index=1):
    """Grade the upstream parent (0) or target (1). The target must pass every check."""
    raw = read(case, index)
    if case == 'equality':
        raw = methods(raw)
    result = CHECK[case](raw)
    if index == 1 and not all(result.values()):
        raise ValueError(f'Invalid reference: {result}')
    return result
