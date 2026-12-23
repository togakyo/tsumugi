"""Local review hints and descriptive measurements around the latest deployment."""
from collections import defaultdict
import re
import time

from .inventory import read_frontmatter
from .policy import safe_target
from .signals import build_sessions
from .textutil import norm, is_verification


def rule_lines(text, *, max_length=500):
    """(line number, key, negative, line) for literal rules and explicit opposites. Skip code and comments."""
    _, body = read_frontmatter(text)
    start = text.find(body) if body else -1
    offset = text[:start].count('\n') if start > 0 else 0
    fenced = comment = False
    for number, line in enumerate(body.splitlines(), offset + 1):
        line = line.strip()
        if comment or '<!--' in line:
            comment = '-->' not in line
            continue
        if line.startswith(('```', '~~~')):
            fenced = not fenced
            continue
        if fenced or line.startswith(('#', '>', '|')):
            continue  # headings, quotes and table rows are not rules
        rule = norm(re.sub(r'^(?:[-*+] |\d+[.)] )', '', line).strip('。.! `'))
        if len(rule) < 5 or (max_length is not None and len(rule) > max_length):
            continue
        negative = bool(re.search(r"^(?:never |do not |don't )|(?:禁止|しないでください|しないこと|しない)$", rule))
        key = re.sub(r"^(?:always |never |do not |don't |必ず)|(?:しないでください|してください|しないこと|すること|しない|する|禁止)$", "", rule)
        key = key.replace('`', '').strip()
        if len(key) >= 3:
            yield number, key, negative, line


def _rules(text):
    for _, key, negative, _ in rule_lines(text):
        yield key, negative


def rule_index(repo):
    index = defaultdict(list)
    files = [repo / p for p in ('AGENTS.md', 'CLAUDE.md', '.github/copilot-instructions.md')]
    for directory, pattern in (('.github/instructions', '**/*.instructions.md'), ('.claude/rules', '**/*.md'),
                               ('.github/skills', '*/SKILL.md'), ('.claude/skills', '*/SKILL.md'),
                               ('.agents/skills', '*/SKILL.md')):
        try:
            files.extend(safe_target(repo, directory).glob(pattern))
        except ValueError:
            continue
    for path in files:
        rel = path.relative_to(repo).as_posix()
        try:
            target = safe_target(repo, rel)
            if not target.is_file() or target.stat().st_size > 512_000:
                continue
            for key, negative in _rules(target.read_text(encoding='utf-8')):
                index[key].append((rel, negative))
        except (OSError, ValueError):
            continue
    # User-level instructions apply to every project, so a proposal they already cover is not new either.
    from .common import display, user_files  # imported here: common builds on this module
    for _, path in user_files():
        try:
            if path.is_file() and path.stat().st_size <= 512_000:
                for key, negative in _rules(path.read_text(encoding='utf-8', errors='replace')):
                    index[key].append((display(path), negative))
        except OSError:
            continue
    return index


def matches(proposal, index):
    if proposal.kind not in ('instruction', 'skill', 'prompt'):
        return []
    hits = {(negative != opposite, rel) for key, negative in _rules(proposal.content)
            for rel, opposite in index.get(key, [])}
    return [dict(kind='矛盾候補' if conflict else '重複候補', path=path)
            for conflict, path in sorted(hits, reverse=True)[:10]]


def _rates(events, patterns):
    sessions = build_sessions(events)
    edited = verified = 0
    for session in sessions.values():
        if session.edits:
            edited += 1
            last = session.edits[-1][0]
            verified += any(ok and ts >= last and is_verification(cmd, patterns)
                            for ts, cmd, ok in session.commands)
    tools = [e for e in events if e['event'] in ('tool_post', 'tool_fail')]
    from .normalize import is_failure
    return dict(edited=edited, verified=verified, calls=len(tools), failures=sum(map(is_failure, tools)))


def measurements(store, repo, cfg, deployments):
    if not deployments or deployments[0]['status'] != 'applied':
        return None
    latest = deployments[0]
    pivot = latest['ts']
    window = min(14 * 86400, time.time() - pivot)
    if len(deployments) > 1:
        window = min(window, pivot - deployments[1]['ts'])
    if window <= 0:
        return None
    from .signals import _legacy_start
    events = [e for e in store.events(str(repo), pivot-window) if e['ts'] < pivot+window and not _legacy_start(e)]
    before = [e for e in events if e['ts'] < pivot]
    after = [e for e in events if e['ts'] >= pivot]
    shared = {e['session_id'] for e in before} & {e['session_id'] for e in after}
    def rates(rows):
        return _rates([e for e in rows if e['session_id'] and e['session_id'] not in shared],
                      cfg['analysis']['verify_patterns'])
    return dict(deployment=latest['id'], ts=pivot, seconds=int(window), before=rates(before), after=rates(after))
