"""Conservative filesystem and deployment boundaries for generated drafts."""
from pathlib import Path
from contextlib import contextmanager
import hashlib


def safe_target(root: Path, relative: str) -> Path:
    rel = Path(relative)
    if rel.is_absolute() or not rel.parts or any(x in ('..', '.git', '.tsumugi') for x in rel.parts):
        raise ValueError(f"unsafe output path: {relative}")
    root = root.resolve()
    target = root / rel
    for part in [target, *target.parents]:
        if part == root:
            break
        if part.is_symlink():
            raise ValueError(f"symlink output path: {relative}")
    return target


def write_new(root: Path, relative: str, content: str) -> bool:
    """Never overwrite existing content (even generated content)."""
    target = safe_target(root, relative)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with target.open('x', encoding='utf-8') as fh:
            fh.write(content)
    except FileExistsError:
        return target.is_file() and target.read_text(encoding='utf-8', errors='replace') == content
    return True


@contextmanager
def repo_lock(repo: Path):
    """Serialize mutating CLI and daemon operations for one repository."""
    import fcntl
    from . import paths
    name = hashlib.sha256(str(repo.resolve()).encode()).hexdigest()
    locks = paths.data_dir() / 'locks'
    locks.mkdir(parents=True, exist_ok=True)
    with (locks / (name + '.lock')).open('a') as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def executable_draft_issue(p, cfg):
    """Allow only exact globally approved simple commands; never an execution sandbox."""
    import re
    if p.kind not in ('hook', 'workflow'):
        return ''
    commands = [p.hook.get('command', '')] if p.kind == 'hook' else p.workflow.get('bash_allow', [])
    allowed = cfg.get('policy', {}).get('allowed_commands', [])
    for command in commands:
        if command not in allowed or not re.fullmatch(r'[A-Za-z0-9_./-]+(?: +[A-Za-z0-9_./=:-]+)*', command):
            return 'command not in trusted exact allowlist or contains shell syntax'
    if p.kind == 'workflow' and cfg['outputs'].get('ci_style') in ('actions', 'both'):
        return 'Actions draft disabled: command prefix grants and shell template require redesign'
    return ''
