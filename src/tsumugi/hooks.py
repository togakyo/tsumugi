"""Install / remove the capture hooks that feed tsumugi.

* workspace scope (default): ``.github/hooks/tsumugi-capture*.json`` in the repo, excluded from git
  via ``.git/info/exclude``. Loaded by Copilot CLI (run inside the repo), the VS Code Copilot harness
  and VS Code's Local harness (used for BYOK / local models such as Ollama).
* user scope: ``~/.copilot/hooks/tsumugi-capture.json`` for Copilot CLI in every repository.
"""
from __future__ import annotations

import json
import shlex
import sys
from pathlib import Path

from . import paths
from .policy import safe_target, write_new
from .templates import DISTILL_PROMPT_FILE, DISTILL_SKILL_FILE

# PascalCase events are understood by the VS Code Local harness and, in "VS Code compatible"
# form (snake_case payloads), by the Copilot runtime as well.
COMMON_EVENTS = ["SessionStart", "UserPromptSubmit", "PostToolUse", "PreCompact", "Stop", "SubagentStop"]
# Copilot-runtime-only events (camelCase payloads). Kept in a separate file so that a harness that
# does not know them cannot invalidate the common file.
COPILOT_EXTRA_EVENTS = ["postToolUseFailure", "errorOccurred", "permissionRequest", "sessionEnd"]
USER_EVENTS = [
    "sessionStart", "userPromptSubmitted", "postToolUse", "postToolUseFailure", "errorOccurred",
    "permissionRequest", "preCompact", "agentStop", "subagentStop", "sessionEnd",
]

WORKSPACE_FILES = {
    ".github/hooks/tsumugi-capture.json": COMMON_EVENTS,
    ".github/hooks/tsumugi-capture-copilot.json": COPILOT_EXTRA_EVENTS,
}
DISTILL_FILES = {
    ".github/prompts/tsumugi-distill.prompt.md": DISTILL_PROMPT_FILE,
    ".github/skills/tsumugi-distill/SKILL.md": DISTILL_SKILL_FILE,
}
EXCLUDES = [".tsumugi/", ".github/hooks/tsumugi-capture*.json", ".github/prompts/tsumugi-distill.prompt.md", ".github/skills/tsumugi-distill/"]


def capture_command(event: str) -> str:
    package_parent = str(Path(__file__).resolve().parent.parent)
    python = shlex.quote(sys.executable)
    return (
        f"PYTHONPATH={shlex.quote(package_parent)}${{PYTHONPATH:+:$PYTHONPATH}} "
        f"{python} -m tsumugi capture --event {event} >/dev/null 2>&1 || true"
    )


def hook_config(events: list[str]) -> dict:
    return {
        "version": 1,
        "hooks": {e: [{"type": "command", "command": capture_command(e), "timeout": 10}] for e in events},
    }


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def ensure_excludes(repo_root: Path, entries: list[str] | None = None) -> None:
    git_dir = repo_root / ".git"
    if git_dir.is_file():  # worktree or submodule: ".git" is a file pointing elsewhere
        text = git_dir.read_text(encoding="utf-8").strip()
        if text.startswith("gitdir:"):
            git_dir = (repo_root / text.split(":", 1)[1].strip()).resolve()
    exclude = git_dir / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    current = exclude.read_text(encoding="utf-8").splitlines() if exclude.exists() else []
    missing = [e for e in (entries or EXCLUDES) if e not in current]
    if missing:
        with exclude.open("a", encoding="utf-8") as fh:
            if current and current[-1].strip():
                fh.write("\n")
            fh.write("# tsumugi (local only)\n" + "\n".join(missing) + "\n")


def _json_content(events):
    return json.dumps(hook_config(events), ensure_ascii=False, indent=2) + "\n"


def _workspace_contents(with_distill=True):
    files = {rel: _json_content(events) for rel, events in WORKSPACE_FILES.items()}
    if with_distill:
        files.update(DISTILL_FILES)
    return files


def _check_existing(root, files):
    for rel, content in files.items():
        target = safe_target(root, rel)
        if target.exists() and (not target.is_file() or target.read_bytes() != content.encode('utf-8')):
            raise ValueError(f"existing hook/prompt differs: {target}; back up and review manually")


def install_workspace(repo_root: Path, with_distill: bool = True) -> list[str]:
    files = _workspace_contents(with_distill)
    _check_existing(repo_root, files)
    ensure_excludes(repo_root)
    for rel, content in files.items():
        if not write_new(repo_root, rel, content):
            raise ValueError(f"existing hook/prompt differs: {rel}")
    return list(files)


def user_hook_path() -> Path:
    return paths.copilot_home() / "hooks" / "tsumugi-capture.json"


def install_user() -> Path:
    root = paths.copilot_home()
    rel = "hooks/tsumugi-capture.json"
    content = _json_content(USER_EVENTS)
    _check_existing(root, {rel: content})
    if not write_new(root, rel, content):
        raise ValueError("existing user hook differs")
    return user_hook_path()


def uninstall(repo_root: Path | None, scope: str) -> list[str]:
    groups = []
    if scope in ("workspace", "all") and repo_root is not None:
        groups.append((repo_root, _workspace_contents(), False))
    if scope in ("user", "all"):
        groups.append((paths.copilot_home(), {"hooks/tsumugi-capture.json": _json_content(USER_EVENTS)}, True))
    for root, files, _ in groups:
        _check_existing(root, files)
    removed = []
    for root, files, absolute in groups:
        for rel in files:
            target = safe_target(root, rel)
            if target.exists():
                target.unlink()
                removed.append(str(target) if absolute else rel)
    return removed


def status(repo_root: Path | None) -> list[tuple[str, bool, str]]:
    """Return (location, installed, note) entries."""
    rows = []
    candidates = []
    if repo_root is not None:
        candidates += [repo_root / rel for rel in WORKSPACE_FILES]
    candidates.append(user_hook_path())
    for path in candidates:
        if not path.exists():
            rows.append((str(path), False, "未設定"))
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            cmd = next(iter(data.get("hooks", {}).values()))[0]["command"]
        except (ValueError, StopIteration, KeyError, IndexError, TypeError, AttributeError, OSError):
            rows.append((str(path), True, "形式を読めません"))
            continue
        try:
            python = shlex.split(cmd.split(" -m tsumugi", 1)[0])[-1] if " -m tsumugi" in cmd else ""
        except (ValueError, TypeError, IndexError):
            rows.append((str(path), True, "コマンド形式が不正です"))
            continue
        ok = bool(python) and Path(python).exists()
        rows.append((str(path), True, "OK" if ok else f"Pythonが見つかりません: {python}（tsumugi hooks install で再設定）"))
    return rows
