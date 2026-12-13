"""Locations of tsumugi's data, registry and per-repo work directories."""
from __future__ import annotations

import json
import os
from pathlib import Path


def _data_path() -> Path:
    base = os.environ.get("TSUMUGI_HOME")
    if base:
        return Path(base)
    xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(xdg) / "tsumugi"


def data_dir() -> Path:
    path = _data_path()
    if not path.exists():
        path.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(path, 0o700)  # conversations stay private to this user
        except OSError:
            pass
    return path


def config_dir() -> Path:
    base = os.environ.get("TSUMUGI_CONFIG_HOME")
    if base:
        return Path(base)
    xdg = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(xdg) / "tsumugi"


def inbox_dir() -> Path:
    path = data_dir() / "inbox"
    path.mkdir(parents=True, exist_ok=True)
    return path


def db_path() -> Path:
    return data_dir() / "tsumugi.db"


def registry_path() -> Path:
    return _data_path() / "repos.json"


def error_log_path() -> Path:
    return data_dir() / "errors.log"


def status_path() -> Path:
    return data_dir() / "daemon-status.json"


def copilot_home() -> Path:
    return Path(os.environ.get("COPILOT_HOME") or (Path.home() / ".copilot"))


def git_root(start: Path | str | None = None) -> Path | None:
    """The top of the git repository containing ``start`` (a ``.git`` directory or file), or None."""
    current = Path(start or os.getcwd()).resolve()
    for candidate in [current, *current.parents]:
        if (candidate / ".git").exists():
            return candidate
    return None


def find_repo_root(start: Path | str | None = None) -> Path | None:
    """The project to work on.

    A registered project that contains ``start`` wins (longest match). It may be a subdirectory
    of a git repository, such as one competition folder in a monorepo. Otherwise the git root,
    unless that is the home directory: a home kept under version control (dotfiles) is not a
    project, and a workspace folder inside it must not lead to registering the whole home.
    """
    current = Path(start or os.getcwd()).resolve()
    registered = repo_for_cwd(str(current), load_registry())
    if registered:
        return Path(registered)
    root = git_root(current)
    return None if root is not None and root == Path.home().resolve() else root


def project_prefix(project: Path | str) -> str:
    """Path of the project relative to its git root ('' at the root or outside git)."""
    project = Path(project).resolve()
    root = git_root(project)
    if root is None or root == project:
        return ""
    return project.relative_to(root).as_posix()


def repo_work_dir(repo_root: Path) -> Path:
    path = Path(repo_root) / ".tsumugi"
    if path.is_symlink():
        raise ValueError(f"symlink work directory: {path}")
    path.mkdir(parents=True, exist_ok=True)
    for name in ('config.toml','signals.json','digest.md','proposal-schema.json','proposals.json','previous-signals.json','HARNESS_REPORT.md','out'):
        if (path / name).is_symlink():
            raise ValueError(f"symlink work file: {path / name}")
    return path


def load_registry() -> list[str]:
    path = registry_path()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [str(p) for p in data.get("repos", []) if isinstance(p, str)]


def _save_registry(repos: list[str]) -> None:
    data_dir()
    path = registry_path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"repos": sorted(set(repos))}, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def register_repo(repo_root: Path) -> None:
    repos = load_registry()
    root = str(Path(repo_root).resolve())
    if root not in repos:
        repos.append(root)
        _save_registry(repos)


def unregister_repo(repo_root: Path) -> None:
    root = str(Path(repo_root).resolve())
    _save_registry([r for r in load_registry() if r != root])


def repo_for_cwd(cwd: str, registry: list[str]) -> str:
    """Return the registered repo that contains ``cwd`` (longest match), or ''."""
    if not cwd:
        return ""
    try:
        resolved = str(Path(cwd).resolve())
    except OSError:
        resolved = cwd
    best = ""
    for root in registry:
        if resolved == root or resolved.startswith(root.rstrip(os.sep) + os.sep):
            if len(root) > len(best):
                best = root
    return best
