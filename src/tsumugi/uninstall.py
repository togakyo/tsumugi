"""Stop collecting: remove capture hooks and the background service. Saved data and applied files stay."""
from __future__ import annotations

import os
import plistlib
import subprocess
import sys
from pathlib import Path
from typing import Any

from . import hooks, paths

LAUNCHD_LABEL = "io.github.togakyo.tsumugi"


def _services() -> list[tuple[Path, list[str]]]:
    """Service files that are recognizably tsumugi's, with the command that stops each one."""
    found = []
    plist = Path.home() / "Library" / "LaunchAgents" / f"{LAUNCHD_LABEL}.plist"
    try:
        if plist.is_file() and plistlib.loads(plist.read_bytes()).get("Label") == LAUNCHD_LABEL:
            found.append((plist, ["launchctl", "bootout", f"gui/{os.getuid()}/{LAUNCHD_LABEL}"]))
    except (OSError, ValueError, AttributeError, plistlib.InvalidFileException):
        pass
    unit = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user" / "tsumugi.service"
    try:
        if unit.is_file() and "-m tsumugi daemon" in unit.read_text(encoding="utf-8"):
            found.append((unit, ["systemctl", "--user", "disable", "--now", "tsumugi"]))
    except (OSError, ValueError):
        pass
    return found


def _stop(command: list[str]) -> bool:
    """False when it could not be stopped. A service that was not running counts as stopped."""
    if command[0] == "launchctl" and sys.platform != "darwin":
        return True
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=20)
        if done.returncode == 0 or command[0] != "launchctl":
            return done.returncode == 0
        return subprocess.run(["launchctl", "print", command[-1]], capture_output=True, timeout=20).returncode != 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def run(repo: Path | None = None, dry_run: bool = False) -> dict[str, Any]:
    """One project, or with no repo everything: every registered project, the user-wide hook and the service.

    A hook file edited by hand is reported and left alone; the rest is still removed."""
    removed, failed = [], []
    projects = [Path(repo)] if repo else [Path(r) for r in paths.load_registry()]
    for project in projects:
        clean = True
        for scope in ("workspace", "claude"):
            if not project.is_dir():
                continue
            try:
                removed += [str(project / rel) for rel in hooks.uninstall(project, scope, dry_run=dry_run)]
            except (ValueError, OSError) as exc:
                clean = False
                failed.append(str(exc))
        if clean and not dry_run:
            paths.unregister_repo(project)
    if repo is None:
        try:
            removed += hooks.uninstall(None, "user", dry_run=dry_run)
        except (ValueError, OSError) as exc:
            failed.append(str(exc))
        for path, command in _services():
            if not dry_run:
                if not _stop(command):
                    failed.append(f"{path}: {' '.join(command)}")
                    continue
                path.unlink(missing_ok=True)
            removed.append(str(path))
    kept = [str(p / ".tsumugi") for p in projects if (p / ".tsumugi").is_dir()]
    return dict(projects=[str(p) for p in projects], removed=removed, failed=failed, kept=kept,
                data=str(paths.registry_path().parent))
