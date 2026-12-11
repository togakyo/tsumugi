"""Locations of tsumugi's data, registry and per-repo work directories."""
from __future__ import annotations

import json
import os
from pathlib import Path


def data_dir() -> Path:
    base = os.environ.get("TSUMUGI_HOME")
    if base:
        path = Path(base)
    else:
        xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
        path = Path(xdg) / "tsumugi"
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
    return data_dir() / "repos.json"


def error_log_path() -> Path:
    return data_dir() / "errors.log"


def status_path() -> Path:
    return data_dir() / "daemon-status.json"


def copilot_home() -> Path:
    return Path(os.environ.get("COPILOT_HOME") or (Path.home() / ".copilot"))


def find_repo_root(start: Path | str | None = None) -> Path | None:
    current = Path(start or os.getcwd()).resolve()
    for candidate in [current, *current.parents]:
        if (candidate / ".git").exists():
            return candidate
    return None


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
