"""Rule health check: duplicated, contradictory, dead and costly guidance, and rules naming code that is gone.

Read-only. Rule files are never edited; every finding names a file and line to review by hand."""
from __future__ import annotations

import json
import math
import os
import stat
import time
import re
import subprocess
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from .insights import rule_lines
from .inventory import frontmatter_list, read_frontmatter
from .language import local
from .policy import safe_target

ROOT_FILES = ("AGENTS.md", "CLAUDE.md", ".claude/CLAUDE.md", "GEMINI.md", ".github/copilot-instructions.md")
FILE_LIMIT = 2000   # estimated tokens for one always-loaded file
TOTAL_LIMIT = 5000  # estimated tokens loaded into every conversation
HELPERS = ("tsumugi-distill",)  # tsumugi's own local helper files


def tokens(text: str) -> int:
    """A rough estimate: about four ASCII characters, or one Japanese character, per token."""
    ascii_chars = sum(c.isascii() for c in text)
    return math.ceil(ascii_chars / 4) + len(text) - ascii_chars


def readers(path: str) -> set[str]:
    """Which agents load a file. Repeating a rule for agents that never read each other's files can be deliberate.
    Copilot CLI also reads CLAUDE.md, AGENTS.md, .claude/skills and .agents/skills; Codex reads AGENTS.md and
    .agents/skills; Claude Code reads CLAUDE.md and everything under .claude/."""
    if path in ("CLAUDE.md", ".claude/CLAUDE.md") or path.startswith(".claude/skills/"):
        return {"claude", "copilot"}
    if path.startswith(".claude/"):
        return {"claude"}
    if path.startswith(".github/") or path == "GEMINI.md":
        return {"copilot"}
    if path == "AGENTS.md":
        return {"copilot", "codex"}
    if path.startswith(".agents/skills/"):
        return {"codex", "copilot"}
    return {path}


def _read(repo: Path, rel: str) -> str | None:
    try:
        target = safe_target(repo, rel)
        if not target.is_file() or target.stat().st_size > 512_000:
            return None
        return target.read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        return None


def _glob_files(repo: Path, directory: str, pattern: str) -> list[str]:
    try:
        base = safe_target(repo, directory)
    except ValueError:
        return []
    return sorted(p.relative_to(repo).as_posix() for p in base.glob(pattern) if p.is_file()) if base.is_dir() else []


def collect(repo: Path) -> list[dict[str, Any]]:
    """Rule, skill and prompt files, with whether each is loaded into every conversation."""
    files = []

    def add(rel, kind, always, scope=None, key=""):
        text = _read(repo, rel)
        if text is not None and not any(h in rel for h in HELPERS):
            files.append(dict(path=rel, kind=kind, always=always, scope=scope or [], scope_key=key, text=text))

    for rel in ROOT_FILES:
        add(rel, "rules", True)
    for directory, pattern, key in ((".github/instructions", "**/*.instructions.md", "applyTo"),
                                    (".claude/rules", "**/*.md", "paths")):
        for rel in _glob_files(repo, directory, pattern):
            text = _read(repo, rel) or ""
            scope = frontmatter_list(text, key)
            # A Claude rule without paths always loads; an instruction file needs applyTo to apply by itself.
            always = (key == "paths" and not scope) or any(s in ("**", "**/*", "*") for s in scope)
            add(rel, "rules", always, scope, key)
    for directory in (".github/skills", ".claude/skills", ".agents/skills"):
        for rel in _glob_files(repo, directory, "*/SKILL.md"):
            add(rel, "skill", False)
    for rel in _glob_files(repo, ".github/prompts", "*.prompt.md"):
        add(rel, "prompt", False)
    return files


def _repo_files(repo: Path) -> list[str] | None:
    try:
        proc = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=repo,
                              capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return proc.stdout.splitlines()[:200_000] if proc.returncode == 0 else None


def _glob(pattern: str) -> re.Pattern:
    p, i, out = pattern.strip().removeprefix("./"), 0, ""
    while i < len(p):
        if p.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif p.startswith("**", i):
            out, i = out + ".*", i + 2
        elif p[i] == "*":
            out, i = out + "[^/]*", i + 1
        elif p[i] == "?":
            out, i = out + "[^/]", i + 1
        elif p[i] == "{" and "}" in p[i:]:
            end = p.index("}", i)
            out, i = out + "(?:" + "|".join(re.escape(x) for x in p[i + 1:end].split(",")) + ")", end + 1
        else:
            out, i = out + re.escape(p[i]), i + 1
    return re.compile(out + r"\Z")


_LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
_CODE = re.compile(r"`([^`\n]+)`")
_PATHLIKE = re.compile(r"(?:\.{1,2}/)?[\w.-]+(?:/[\w.@-]+)*/?")
_COMMAND = re.compile(r"^(?:\$\s*)?(make|npm|pnpm|yarn)\s+(.+)$")


def _lines(text: str):
    """(line number, text, inside a code block) for every line, frontmatter included in the numbering."""
    fenced = False
    for number, line in enumerate(text.splitlines(), 1):
        if line.strip().startswith(("```", "~~~")):
            fenced = not fenced
            continue
        yield number, line, fenced


def _blocks(text: str):
    """(the last line of text before it, language, [(line number, line)]) for each fenced code block."""
    before, language, block = "", "", None
    for number, line in enumerate(text.splitlines(), 1):
        if line.strip().startswith(("```", "~~~")):
            if block is None:
                language, block = line.strip().strip("`~").strip().lower(), []
            else:
                yield before, language, block
                before, block = "", None
        elif block is not None:
            block.append((number, line))
        elif line.strip():
            before = line


# A folder alone on its line in a directory map: "│   ├── storage/   # File-based persistence".
_FOLDER = re.compile(r"([\s│├└─|`+-]*)((?:[\w.@-]+/)+)(?:\s*$|\s+(?:#|//|—|–|<-|←)|\s{2,})")


def _map_folders(text: str):
    """(line number, path from the map's root, the map's first folder) for folders drawn in code blocks."""
    for _, _, block in _blocks(text):
        parents: list[tuple[int, str]] = []
        for number, line in block:
            m = _FOLDER.match(line)
            if not m:
                continue
            while parents and parents[-1][0] >= len(m.group(1)):
                parents.pop()
            path = (parents[-1][1] if parents else "") + m.group(2).removeprefix("./")
            parents.append((len(m.group(1)), path))
            yield number, path, parents[0][1]


def _gone_folders(repo: Path, rel: str, text: str, history):
    """Folders a directory map still shows although history deleted or moved everything in them. The map may start
    with the project's own folder. Only the outermost missing folder is reported."""
    deleted, renamed = history
    base = (repo / rel).parent
    gone: tuple[str, ...] = ()
    for number, path, root in _map_folders(text):
        options = [path] + ([path[len(root):]] if path != root and not (repo / root).exists() else [])
        if any((folder / option).exists() for folder in (repo, base) for option in options):
            continue
        for option in options:
            if any(old.startswith(option) for old in (*deleted, *renamed)):
                if not (gone and option.startswith(gone)):
                    gone += (option,)
                    yield number, option, ""
                break


def _history(repo: Path) -> tuple[set[str], dict[str, str]]:
    """Paths deleted from, or renamed in, recent history, relative to the project folder."""
    try:
        proc = subprocess.run(["git", "log", "--all", "-M", "-n", "2000", "--diff-filter=DR", "--name-status",
                               "--format=", "--relative"], cwd=repo, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return set(), {}
    deleted, renamed = set(), {}
    for line in proc.stdout.splitlines()[:200_000] if proc.returncode == 0 else []:
        parts = line.split("\t")
        if parts[0] == "D" and len(parts) == 2:
            deleted.add(parts[1])
        elif parts[0].startswith("R") and len(parts) == 3:
            renamed.setdefault(parts[1], parts[2])  # newest first
    return deleted, renamed


def _path_refs(repo: Path, rel: str, text: str, history):
    """Broken links, and code-quoted paths that git history shows were deleted or moved. A quoted path that
    never existed is usually relative to a subfolder or a file the agent should create, so it is not judged."""
    deleted, renamed = history
    for number, line, fenced in _lines(text):
        if fenced:
            continue
        candidates = [(m.group(1), True) for m in _LINK.finditer(line)]
        candidates += [(m.group(1).strip(), False) for m in _CODE.finditer(line)]
        for ref, link in candidates:
            if re.match(r"^[a-z][a-z0-9+.-]*:|^#|^~|^/|\$|[*?\[\]{}<> ]", ref):
                continue  # URLs, anchors, absolute or home paths, variables, globs, prose
            ref = ref.split("#", 1)[0]
            if not ref or not _PATHLIKE.fullmatch(ref):
                continue
            if (repo / ref).exists() or ((repo / rel).parent / ref).exists():
                continue
            key = ref.removeprefix("./").rstrip("/")
            moved = renamed.get(key, "")
            if link or moved or key in deleted or (ref.endswith("/") and any(d.startswith(key + "/") for d in deleted)):
                yield number, ref, moved


def _ignored(repo: Path, refs: list[str]) -> set[str]:
    """Paths git ignores are generated or local (build/, .tsumugi/ ...): a mention cannot prove them dead."""
    if not refs:
        return set()
    try:
        proc = subprocess.run(["git", "check-ignore", "--no-index", "--stdin"], cwd=repo, input="\n".join(refs),
                              capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return set()
    return set(proc.stdout.splitlines())


def _on_disk(repo: Path, pattern: str) -> bool:
    """Git-ignored files still count. Search only under the pattern's literal directory, so the walk stays small."""
    pattern = pattern.strip().removeprefix("./")
    literal = re.split(r"[*?\[{]", pattern, maxsplit=1)[0].rsplit("/", 1)[0] if "/" in pattern else ""
    if not literal or "{" in pattern or not (repo / literal).is_dir():
        return False
    try:
        return next(iter(repo.glob(pattern)), None) is not None
    except (OSError, ValueError):
        return False


def _makefile_targets(repo: Path) -> set[str] | None:
    for name in ("GNUmakefile", "makefile", "Makefile"):
        text = _read(repo, name)
        if text is None:
            continue
        if re.search(r"^\s*-?include\b|^[^#\s][^:=]*%[^:=]*:", text, re.M):
            return None  # included or pattern rules: targets cannot be listed reliably
        targets = set()
        for m in re.finditer(r"^([^\s:#=][^:=]*?)\s*::?(?!=)", text, re.M):
            targets.update(m.group(1).split())
        return targets
    return None


def _scripts(repo: Path) -> set[str] | None:
    text = _read(repo, "package.json")
    try:
        data = json.loads(text) if text else None
    except ValueError:
        return None
    return set((data.get("scripts") or {}).keys()) if isinstance(data, dict) else None


def _stale_commands(repo: Path, text: str, targets, scripts):
    for number, line, fenced in _lines(text):
        commands = [line.strip()] if fenced else [m.group(1).strip() for m in _CODE.finditer(line)]
        for command in commands:
            command = re.split(r"\s+#|\s*(?:&&|\|\||;|\|)\s*", command, maxsplit=1)[0].strip()
            m = _COMMAND.match(command)
            if not m:
                continue
            tool, args = m.group(1), m.group(2).split()
            if tool == "make" and targets is not None:
                if any(a.startswith("-C") or a in ("-f", "--file") for a in args):
                    continue
                goals = [a for a in args if not a.startswith("-") and "=" not in a]
                missing = [g for g in goals if g not in targets]
                if goals and missing:
                    yield number, command, f"make:{missing[0]}"
            elif tool in ("npm", "pnpm", "yarn") and scripts is not None:
                name = args[1] if len(args) > 1 and args[0] in ("run", "run-script") else (
                    args[0] if args and args[0] in ("test", "start") else "")
                if name and name not in scripts:
                    yield number, command, f"script:{name}"


_URLISH = re.compile(r"[a-z][a-z0-9+.-]*://\S+")
_PATHISH = re.compile(r"[\w.@~-]*(?:/[\w.@*~-]+)+/?")
# An identifier, or a naming pattern such as create<Name>ActionBuilder or test_{module}.
_NAME = re.compile(r"(?<![A-Za-z0-9_$])[A-Za-z_][A-Za-z0-9_]*(?:(?:<[A-Za-z][A-Za-z0-9]*>(?=[A-Za-z0-9_])"
                   r"|\{[A-Za-z][A-Za-z0-9_]*\})[A-Za-z0-9_]*)*(?![A-Za-z0-9_])")
_PLACEHOLDER = re.compile(r"<[A-Za-z][A-Za-z0-9]*>|\{[A-Za-z][A-Za-z0-9_]*\}")
_CLAUSE = re.compile(r"[;:,.!?、。]")
# A name the rule forbids or replaces is meant to be absent: never, instead of, ではなく ...
_NEGATED_BEFORE = re.compile(r"(?:^|\s)(?:no|not|never|avoid|without|instead\s+of|rather\s+than|replace[sd]?|deprecated|"
                             r"removed?|legacy|old|don't|doesn't|cannot|can't)(?=\s|$)", re.I)
_NEGATED_AFTER = re.compile(r"^\W*(?:\S+\s+){0,3}?(?:deprecated|removed|obsolete|legacy|gone|not|never|no\s+longer)\b|"
                            r"ではなく|代わり|禁止|ない|避け|廃止|非推奨|不要", re.I)
NAME_LIMIT = 200      # names judged per audit
NAME_HISTORY = 2000   # recent commits searched for the removal
# Documentation may still mention removed code, and tsumugi's own records quote the rules.
NOT_CODE = ("*.md", "*.mdx", "*.markdown", "*.rst", "*.adoc", ".tsumugi")


def _shaped(token: str, call: bool) -> bool:
    """Code-shaped words only: a pattern, snake or CONSTANT case, camelCase, two humps, or a call such as Builder(."""
    if _PLACEHOLDER.search(token):
        return True
    return len(token) >= 4 and bool("_" in token.strip("_") or re.match(r"[a-z]+[0-9]*[A-Z]", token)
                                    or re.match(r"[A-Z][a-z0-9]+[A-Z][a-z0-9]", token) or call)


def names(line: str, negation: bool = True) -> list[tuple[str, str]]:
    """(name, extended regex) for the code a rule line tells agents to use, in order. Single identifiers in
    backticks count whatever their shape. Paths, URLs and, unless negation is False, names the line forbids or
    replaces are left out."""
    masked = _URLISH.sub(lambda m: " " * len(m.group()), line)
    masked = _PATHISH.sub(lambda m: " " * len(m.group()), masked)
    found = []
    for m in _CODE.finditer(masked):
        span = m.group(1).strip().removesuffix("()")
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{2,}", span):
            found.append((m.start(), m.end(), span))
            masked = masked[:m.start()] + " " * (m.end() - m.start()) + masked[m.end():]
    found += [(m.start(), m.end(), m.group()) for m in _NAME.finditer(masked)
              if _shaped(m.group(), masked[m.end():m.end() + 1] == "(")]
    found.sort()
    out = []
    for i, (start, end, name) in enumerate(found):
        before = _CLAUSE.split(line[found[i - 1][1] if i else 0:start])[-1].split()[-4:]
        after = _CLAUSE.split(line[end:found[i + 1][0] if i + 1 < len(found) else len(line)])[0]
        if negation and (_NEGATED_BEFORE.search(" ".join(before)) or _NEGATED_AFTER.search(after)):
            continue
        out.append((name, _PLACEHOLDER.sub("[A-Za-z0-9_]+", name)))
    return out


_COMMENT = re.compile(r"/\*.*?(?:\*/|$)|(?:^|(?<=\s))(?://|#(?=\s|$)|\*(?=\s)|<!--).*")
_BAD_EXAMPLE = re.compile(r"\b(?:never|not|don't|avoid|bad|wrong|incorrect|old|before|legacy|deprecated|removed)\b|"
                          r"❌|✗|🚫|ではなく|禁止|ない|避け|廃止|非推奨|悪い|誤り|旧", re.I)


# Shell blocks mostly name other tools' tasks, flags and placeholders; a diff also shows the code it removes.
_NOT_SAMPLES = re.compile(r"(?:diff|patch|bash|sh|shell|zsh|fish|console|shellsession|shell-session|terminal|powershell|"
                          r"pwsh|ps1|bat|cmd)\b")


def _sample_names(text: str):
    """(line number, name) for code-shaped names in sample code. Comments are prose and are not read. Code under
    a comment or a sentence that presents it as a bad or old example is meant to differ from the project."""
    for before, language, block in _blocks(text):
        if _NOT_SAMPLES.match(language):
            continue
        bad = bool(_BAD_EXAMPLE.search(before))
        for number, line in block:
            if _FOLDER.match(line) or line.lstrip().startswith("$ "):
                continue
            comment = " ".join(m.group() for m in _COMMENT.finditer(line))
            code = _COMMENT.sub(" ", line).replace("`", " ")
            marked = bool(_BAD_EXAMPLE.search(comment))
            if comment and not code.strip():
                bad = marked  # a comment on its own line introduces the code below it
            if bad or marked:
                continue
            for name, pattern in names(code, negation=False):
                if name == pattern:
                    yield number, name


def _code_pathspec() -> list[str]:
    return ["--", "."] + [f":(exclude){p}" for p in NOT_CODE]


def _git(repo: Path, args: list[str], timeout: int, stdin: str | None = None):
    try:
        proc = subprocess.run(["git", *args], cwd=repo, input=stdin, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return proc


def _present(repo: Path, patterns: dict[str, str]) -> set[str] | None:
    """Scan each working file once. An incomplete scan cannot prove a name absent."""
    if not patterns:
        return set()
    deadline = time.monotonic() + 30
    proc = _git(repo, ["ls-files", "-z", "--cached", "--others", "--exclude-standard",
                       *_code_pathspec()], 30)
    if proc is None or proc.returncode or "\ufffd" in proc.stdout:
        return None
    exact = {n.encode(): n for n, p in patterns.items() if n == p}
    templates = {n: re.compile(p.encode()) for n, p in patterns.items() if n != p}
    found = set()
    for rel in proc.stdout.split("\0"):
        if not rel:
            continue
        if time.monotonic() >= deadline:
            return None
        try:
            path = safe_target(repo, rel)
            if not stat.S_ISREG(path.lstat().st_mode):
                continue
            with open(path, 'rb', opener=lambda name, flags: os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK)) as f:
                tail = b''
                while data := f.read(256 * 1024):
                    if f.tell() == len(data) and b'\0' in data[:8000]:
                        break
                    if time.monotonic() >= deadline:
                        return None
                    # Carry the last word across block boundaries, without making a
                    # large encoded asset an unbounded buffer.
                    block = tail + data
                    tail = b''
                    if len(data) == 256 * 1024:
                        start = len(block)
                        while start and block[start-1] in b'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_':
                            start -= 1
                        tail = block[start:]
                        if len(tail) > 1024 * 1024:
                            return None
                        block = block[:start]
                    words = set(re.findall(rb'[A-Za-z0-9_]+', block))
                    found.update(exact[w] for w in exact.keys() & words)
                    for n, rx in templates.items():
                        if n not in found and any(rx.fullmatch(w) for w in words):
                            found.add(n)
                if tail:
                    found.update(n for n, p in patterns.items() if re.fullmatch(p.encode(), tail))
        except FileNotFoundError:
            continue  # deleted locally
        except ValueError:
            continue  # symlinks and private directories
        except OSError:
            return None
        if len(found) == len(patterns):
            break
    return found


def _removed(repo: Path, patterns: dict[str, str]) -> dict[str, tuple[str, str]] | None:
    """For names gone from the files: the newest recent commit that changed a line naming them. It removed them,
    unless it also added some, which leaves only uncommitted changes ("", ""). A name no recent commit
    touched never existed there, or left long ago, and is not judged."""
    if not patterns:
        return {}
    count = _git(repo, ["rev-list", "--count", "--first-parent", "HEAD"], 30)  # HEAD~N follows first parents
    if count is None or count.returncode != 0:
        return None
    since = [f"HEAD~{NAME_HISTORY}..HEAD"] if int(count.stdout.strip() or 0) > NAME_HISTORY else ["HEAD"]
    edge = "[^A-Za-z0-9_]"
    proc = _git(repo, ["log", "--no-color", "--no-ext-diff", "--no-textconv", "--date=short", "--format=%x00%h%x09%cd",
                       "-U0", "-p", "-G", f"(^|{edge})({'|'.join(patterns.values())})({edge}|$)", *since,
                       *_code_pathspec()], 60)
    if proc is None or proc.returncode != 0:
        return None
    literals = {n for n, p in patterns.items() if n == p}
    templates = {n: re.compile(p) for n, p in patterns.items() if n != p}
    result: dict[str, tuple[str, str]] = {}
    header, hunk, signs = ("", ""), False, defaultdict(set)

    def close():
        for name, seen in signs.items():
            result.setdefault(name, ("", "") if "+" in seen else header)
        signs.clear()

    for line in proc.stdout.split("\n"):
        if line.startswith("\x00"):
            close()
            commit, _, date = line[1:].partition("\t")
            header, hunk = (commit, date), False
        elif line.startswith("diff --git "):
            hunk = False
        elif line.startswith("@@"):
            hunk = True
        elif hunk and line[:1] in ("+", "-"):
            tokens = set(re.findall(r'[A-Za-z0-9_]+', line[1:]))
            for name in literals & tokens:
                signs[name].add(line[0])
            for name, rx in templates.items():
                if name not in result and any(rx.fullmatch(w) for w in tokens):
                    signs[name].add(line[0])
    close()
    return result


def _stale_names(repo: Path, files: list[dict[str, Any]]):
    places = defaultdict(list)
    patterns = {}
    unique = set()
    lines = [(f["path"], number, line) for f in files
             for number, _, negative, line in rule_lines(f["text"], max_length=None) if not negative]
    found = [(path, number, name, pattern) for path, number, line in sorted(lines, key=lambda item: len(item[2]) > 500)
             for name, pattern in names(line)]
    ruled = {name for _, _, name, _ in found}
    # Sample code comes last, so that it cannot push a rule's names over the limit.
    found += [(f["path"], number, name, name) for f in files for number, name in _sample_names(f["text"])]
    for path, number, name, pattern in found:
        unique.add(name)
        if name not in patterns and len(patterns) >= NAME_LIMIT:
            continue
        patterns.setdefault(name, pattern)
        place = f"{path}:{number}"
        if place not in places[name]:
            places[name].append(place)
    reasons = ['limit'] if len(unique) > len(patterns) else []
    present = _present(repo, patterns)
    removed = {}
    checked = 0
    if present is None:
        reasons.append('working_tree')
    else:
        # Two searches: a slow one for sample code cannot cost the findings of the rules themselves.
        absent = {n: p for n, p in patterns.items() if n not in present}
        groups = [{n: p for n, p in absent.items() if (n in ruled) == rule} for rule in (True, False)]
        checked = len(present)
        with ThreadPoolExecutor(2) as pool:
            for group, history in zip(groups, pool.map(lambda group: _removed(repo, group), groups)):
                if history is None:
                    reasons.append('history')
                else:
                    removed.update(history)
                    checked += len(group)
        reasons = list(dict.fromkeys(reasons))
    findings = [dict(kind="stale_name", name=n, places=places[n], removed_in=commit, date=date)
                for n, (commit, date) in removed.items()]
    return findings, dict(status='partial' if reasons else 'complete', reasons=reasons,
                          checked=checked, total=len(unique), unchecked=len(unique)-checked)


def coverage(result, cfg=None):
    info = result['name_check']
    if info['status'] == 'complete':
        return ''
    reasons = {'limit': ('件数上限', 'name limit'), 'working_tree': ('ファイル照合未完了', 'working tree scan incomplete'),
               'history': ('Git 履歴の照合未完了', 'Git history lookup incomplete')}
    return local(cfg, '⚠ コード名の検査は一部未完了（{0}/{1} 件を確認）。{2}',
                 '⚠ Incomplete code name check ({0}/{1} checked). {2}').format(
        info['checked'], info['total'], ', '.join(local(cfg, *reasons[k]) for k in info['reasons']))


def run(repo: Path, *, quick=False) -> dict[str, Any]:
    repo = Path(repo).resolve()
    files = collect(repo)
    findings: list[dict[str, Any]] = []
    rules = [f for f in files if f["kind"] == "rules"]
    index = defaultdict(list)
    for f in rules:
        for number, key, negative, line in rule_lines(f["text"]):
            text = re.sub(r"^(?:[-*+] |\d+[.)] )", "", line)
            index[key].append(dict(path=f["path"], line=number, negative=negative, text=text))
    savings = 0
    for key, hits in index.items():
        places = {(h["path"], h["line"]) for h in hits}
        if len(places) < 2:
            continue
        where = [f"{h['path']}:{h['line']}" for h in hits]
        seen, extra, shared = set(), 0, False
        for h in hits:  # a copy costs context only if an agent that read an earlier one reads it too
            if seen & readers(h["path"]):
                shared, extra = True, extra + tokens(h["text"])
            seen |= readers(h["path"])
        cross = not shared
        if {h["negative"] for h in hits} == {True, False}:
            findings.append(dict(kind="conflict", rule=hits[0]["text"], places=where, cross_agent=cross))
            continue
        savings += extra
        findings.append(dict(kind="duplicate", rule=hits[0]["text"], places=where, cross_agent=cross, tokens=extra))
    if quick:
        return dict(findings=findings, savings=savings, name_check=dict(status='pending'))
    listed = _repo_files(repo)
    targets, scripts = _makefile_targets(repo), _scripts(repo)
    history = _history(repo)
    dead = [(f["path"], number, ref, moved) for f in files
            for find in (_path_refs, _gone_folders) for number, ref, moved in find(repo, f["path"], f["text"], history)]
    ignored = _ignored(repo, sorted({ref for _, _, ref, _ in dead}))
    findings += [dict(kind="dead_path", places=[f"{path}:{number}"], ref=ref, moved_to=moved)
                 for path, number, ref, moved in dead if ref not in ignored]
    stale, name_check = _stale_names(repo, files)
    findings += stale
    for f in files:
        for number, command, missing in _stale_commands(repo, f["text"], targets, scripts):
            findings.append(dict(kind="stale_command", places=[f"{f['path']}:{number}"], command=command, missing=missing))
        if f["scope"] and listed is not None:
            for pattern in f["scope"]:
                if pattern not in ("**", "**/*", "*") and not any(_glob(pattern).match(x) for x in listed) \
                        and not _on_disk(repo, pattern):
                    findings.append(dict(kind="dead_scope", places=[f["path"]], pattern=pattern, key=f["scope_key"]))
        if f["kind"] == "rules" and f["scope_key"] == "applyTo" and not f["scope"]:
            findings.append(dict(kind="no_scope", places=[f["path"]]))
        if f["kind"] == "skill" and not read_frontmatter(f["text"])[0].get("description"):
            findings.append(dict(kind="no_description", places=[f["path"]]))
        size = tokens(read_frontmatter(f["text"])[1])
        f["tokens"] = size
        if f["always"] and size > FILE_LIMIT:
            findings.append(dict(kind="long", places=[f["path"]], tokens=size))
    always = sum(f["tokens"] for f in files if f["always"])
    order = ["conflict", "duplicate", "dead_path", "stale_name", "dead_scope", "stale_command", "long", "no_scope", "no_description"]
    findings.sort(key=lambda x: (order.index(x["kind"]), x.get("cross_agent", False), x["places"][0]))
    from .audit_reviews import apply_reviews
    findings, reviewed = apply_reviews(repo, files, findings)
    return dict(name_check=name_check, reviewed=reviewed, rules=len(rules), skills=sum(f["kind"] == "skill" for f in files),
                prompts=sum(f["kind"] == "prompt" for f in files),
                always=[f["path"] for f in files if f["always"]], tokens=sum(f["tokens"] for f in files),
                always_tokens=always, over_budget=always > TOTAL_LIMIT, savings=savings, findings=findings,
                files=[dict(path=f["path"], kind=f["kind"], always=f["always"], tokens=f["tokens"]) for f in files])


TITLES = {
    "conflict": ("矛盾候補", "Possible contradictions"), "duplicate": ("重複", "Duplicates"),
    "dead_path": ("削除・移動されたファイルやリンク切れの参照", "References to deleted or moved files and broken links"),
    "stale_name": ("要確認のコード名", "Code names to review"),
    "dead_scope": ("一致するファイルがない適用範囲", "Scopes that match no files"),
    "stale_command": ("要確認のコマンド", "Commands to review"),
    "long": ("常に読み込まれる長い指示", "Long always-loaded guidance"),
    "no_scope": ("applyTo がない指示", "Instructions without applyTo"),
    "no_description": ("description がないスキル", "Skills without a description"),
}


def describe(result: dict[str, Any], cfg=None) -> list[str]:
    lines = [local(cfg, "ルール健康診断", "Rule health check"),
             local(cfg, "  指示 {0} ファイル（常に読み込まれるもの {1}）· スキル {2} · プロンプト {3}",
                   "  Instructions {0} files ({1} always loaded) · Skills {2} · Prompts {3}").format(
                 result["rules"], len(result["always"]), result["skills"], result["prompts"]),
             local(cfg, "  推定トークン数 {0:,}（常に読み込まれる分 {1:,}）", "  Estimated tokens {0:,} ({1:,} always loaded)").format(
                 result["tokens"], result["always_tokens"])]
    if result["over_budget"]:
        lines.append(local(cfg, "  ⚠ 常に読み込まれる指示が {0:,} トークンを超えています。applyTo で対象を絞るか、手順はスキルに分けてください。",
                           "  ⚠ Always-loaded guidance exceeds {0:,} tokens. Narrow it with applyTo or move procedures into skills.").format(TOTAL_LIMIT))
    groups = defaultdict(list)
    for f in result["findings"]:
        groups[f["kind"]].append(f)
    for kind, items in groups.items():
        lines.append(f"⚠ {local(cfg, *TITLES[kind])} {len(items)}" + local(cfg, " 件", ""))
        for f in items[:10]:
            where = ", ".join(f["places"][:4]) + (" …" if len(f["places"]) > 4 else "")
            if kind in ("conflict", "duplicate"):
                note = local(cfg, "（別のエージェント向けのファイル間。意図的なら問題なし）", " (files for different agents; fine if deliberate)") if f["cross_agent"] else ""
                lines.append(f"  - {f['rule'][:70]} — {where}{note}")
            elif kind == "dead_path":
                moved = local(cfg, "（{0} に移動）", " (moved to {0})").format(f["moved_to"]) if f.get("moved_to") else ""
                lines.append(f"  - {where} → {f['ref']}{moved}")
            elif kind == "stale_name":
                when = (local(cfg, "（{0} · {1} で削除）", " (removed in {0} · {1})").format(f["removed_in"], f["date"])
                        if f["removed_in"] else local(cfg, "（未コミットの変更で削除）", " (removed by uncommitted changes)"))
                lines.append(f"  - {where} → {f['name']}{when}")
            elif kind == "dead_scope":
                lines.append(f"  - {where} · {f['key']}: {f['pattern']}" + local(
                    cfg, "（これから作るファイル向けなら問題なし）", " (fine if the files are yet to be created)"))
            elif kind == "stale_command":
                lines.append(f"  - {where} → `{f['command']}`")
            elif kind == "long":
                lines.append(local(cfg, "  - {0} · 約 {1:,} トークン", "  - {0} · about {1:,} tokens").format(where, f["tokens"]))
            else:
                lines.append(f"  - {where}")
            for place, key in list(f.get("review_ids", {}).items())[:4]:
                lines.append(f"    {place}  tsumugi audit-review {key} preview")
            if len(f.get("review_ids", {})) > 4:
                lines.append(local(cfg, "    --json で全件の ID を表示", "    Use --json for all review IDs"))
        if len(items) > 10:
            lines.append(local(cfg, "  ほか {0} 件（--json で全件）", "  and {0} more (--json lists all)").format(len(items) - 10))
    if result.get("reviewed"):
        lines.append(local(cfg, "  判定済み・保留中 {0} 件（tsumugi audit --reviewed）",
                           "  {0} reviewed or deferred (tsumugi audit --reviewed)").format(len(result["reviewed"])))
    if message := coverage(result, cfg):
        lines.append(message)
    elif not result["findings"] and not result.get("reviewed") and not result["over_budget"]:
        lines.append(local(cfg, "✓ 問題は見つかりませんでした。", "✓ No problems found."))
    advice = []
    if result["savings"]:
        advice.append(local(cfg, "重複している指示を1か所にまとめると、約 {0:,} トークン減らせます。",
                            "Keeping each duplicated rule in one place saves about {0:,} tokens.").format(result["savings"]))
    if "conflict" in groups:
        advice.append(local(cfg, "矛盾候補はどちらが正しいか確認し、片方を直してください。",
                            "For each possible contradiction, decide which rule is right and fix the other."))
    if any("review_ids" in f for f in result["findings"]):
        advice.append(local(cfg, "プロジェクトの意図に合わせて判断してください。tsumugi audit-review ID の後に "
                                 "preview（修正案）・keep（維持）・mute（非表示）・later（7日保留）を指定できます。",
                            "Decide based on project intent. Use tsumugi audit-review ID followed by "
                            "preview, keep, mute or later (defer for 7 days)."))
    if "stale_name" in groups:
        advice.append(local(cfg, "コードが消えた規則は、名前だけでなく規約そのものが撤回された可能性があります。"
                                 "名前を書き換える前に、削除したコミットを読んで規則を残すか決めてください。",
                            "When the code a rule names is gone, the convention itself may have been withdrawn. "
                            "Read the commit that removed it before renaming the code in the rule or keeping the rule."))
    if "dead_scope" in groups:
        advice.append(local(cfg, "適用範囲が今後作るファイル向けか確認してください。",
                            "Check whether the scope is intended for future files."))
    if advice:
        lines += [local(cfg, "推奨", "Recommended")] + [f"  - {a}" for a in advice]
    if result["findings"]:
        lines.append(local(cfg, "tsumugi はルールファイルを変更しません。必要な場合だけ手で修正してください。",
                           "tsumugi never edits rule files. Edit by hand if needed."))
    return lines
