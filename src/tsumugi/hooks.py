"""Install / remove the capture hooks that feed tsumugi.

* workspace scope (default): ``.github/hooks/tsumugi-capture*.json`` in the repo, excluded from git
  via ``.git/info/exclude``. Loaded by Copilot CLI (run inside the repo), the VS Code Copilot harness
  and VS Code's Local harness (used for BYOK / local models such as Ollama).
* user scope: ``~/.copilot/hooks/tsumugi-capture.json`` for Copilot CLI in every repository.
* claude scope: Claude Code reads hooks from ``.claude/settings.local.json`` (personal, excluded from
  git). That file also holds the user's own settings, so tsumugi merges into it: it owns only the hook
  groups that run nothing but ``tsumugi capture`` and never touches anything else.
"""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

from . import paths
from .policy import safe_target, write_new
from .language import english, tr
from .templates import DISTILL_PROMPT_FILE, DISTILL_SKILL_FILE, DISTILL_PROMPT_EN, DISTILL_SKILL_EN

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

# Claude Code: PascalCase events with snake_case payloads, the format capture already understands.
CLAUDE_EVENTS = [
    "SessionStart", "UserPromptSubmit", "PostToolUse", "PostToolUseFailure", "PermissionRequest",
    "PreCompact", "Stop", "SubagentStop", "SessionEnd",
]
CLAUDE_SETTINGS = ".claude/settings.local.json"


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
    """Keep tsumugi's local files out of git via the repository's ``.git/info/exclude``.

    A project in a subdirectory of a git repository (one folder of a monorepo) gets entries
    anchored to that folder (``/004_comp/.tsumugi/``), written at the git root. Outside git
    there is nothing to exclude, and no ``.git`` directory is ever created.
    """
    root = paths.git_root(repo_root)
    if root is None:
        return
    prefix = paths.project_prefix(repo_root)
    if "\n" in prefix or "\r" in prefix:
        raise ValueError(tr('Git の除外設定に改行を含むフォルダ名は使えません。', 'Git exclusions cannot contain newlines in directory names.'))
    # Only the project name is literal. Keep globs in the hook filenames.
    prefix = "".join("\\" + ch if ch in "\\*?[]" else ch for ch in prefix)
    wanted = [f"/{prefix}/{e.lstrip('/')}" if prefix else e for e in (entries or EXCLUDES)]
    # Linked worktrees use the common Git directory for info/exclude.
    proc = subprocess.run(["git", "rev-parse", "--git-path", "info/exclude"], cwd=root,
                          capture_output=True, text=True)
    if proc.returncode or not proc.stdout.strip():
        raise ValueError(tr('Git の除外設定の場所を確認できません: {0}', 'Cannot locate Git exclusions for {0}').format(root))
    exclude = root / proc.stdout.rstrip("\n")
    exclude.parent.mkdir(parents=True, exist_ok=True)
    current = exclude.read_text(encoding="utf-8").splitlines() if exclude.exists() else []
    missing = [e for e in wanted if e not in current]
    if missing:
        with exclude.open("a", encoding="utf-8") as fh:
            if current and current[-1].strip():
                fh.write("\n")
            fh.write("# tsumugi (local only)\n" + "\n".join(missing) + "\n")


def _json_content(events):
    return json.dumps(hook_config(events), ensure_ascii=False, indent=2) + "\n"


DISTILL_FILES_EN = {
    ".github/prompts/tsumugi-distill.prompt.md": DISTILL_PROMPT_EN,
    ".github/skills/tsumugi-distill/SKILL.md": DISTILL_SKILL_EN,
}


def _workspace_contents(with_distill=True):
    files = {rel: _json_content(events) for rel, events in WORKSPACE_FILES.items()}
    if with_distill:
        files.update(DISTILL_FILES_EN if english() else DISTILL_FILES)
    return files


def _matches_capture_alias(existing: bytes, expected: str) -> bool:
    """Allow only an interpreter spelling change within the same bin directory."""
    python = Path(sys.executable)
    for name in ("python", "python3", f"python{sys.version_info.major}.{sys.version_info.minor}"):
        alias = python.with_name(name)
        alternate = expected.replace(shlex.quote(sys.executable) + " -m tsumugi capture",
                                     shlex.quote(str(alias)) + " -m tsumugi capture")
        if existing == alternate.encode("utf-8") and alias.is_file() and alias.samefile(python):
            return True
    return False


def _check_existing(root, files):
    missing = {}
    for rel, content in files.items():
        target = safe_target(root, rel)
        if not target.exists():
            missing[rel] = content
            continue
        if target.is_file():
            existing = target.read_bytes()
            if rel in DISTILL_FILES and existing in (DISTILL_FILES[rel].encode(), DISTILL_FILES_EN[rel].encode()):
                continue
            if existing == content.encode("utf-8") or _matches_capture_alias(existing, content):
                continue
        raise ValueError(f"existing hook/prompt differs: {target}; back up and review manually")
    return missing


def check_project_install(repo: Path, *, workspace: bool, claude: bool) -> list[str]:
    """Check all selected targets before either integration writes a file."""
    targets = [".tsumugi"]
    if workspace:
        files = _workspace_contents()
        _check_existing(repo, files)
        targets.extend(files)
    if claude:
        _read_claude_settings(safe_target(repo, CLAUDE_SETTINGS))
        targets.append(CLAUDE_SETTINGS)
    if paths.git_root(repo):
        # info/exclude cannot protect files already in the index.
        result = subprocess.run(["git", "--literal-pathspecs", "ls-files", "--", *targets],
                                cwd=repo, text=True, capture_output=True)
        if result.returncode:
            raise ValueError(tr('Git の追跡状態を確認できません。', 'Cannot check Git tracking status.'))
        if result.stdout:
            raise ValueError(tr('ローカル用のファイルが Git で追跡されています: {0}', 'Local files are tracked by Git: {0}').format(result.stdout.splitlines()[0]))
    return targets[1:]


def install_workspace(repo_root: Path, with_distill: bool = True) -> list[str]:
    files = _workspace_contents(with_distill)
    missing = _check_existing(repo_root, files)
    ensure_excludes(repo_root)
    for rel, content in missing.items():
        if not write_new(repo_root, rel, content):
            raise ValueError(f"existing hook/prompt differs: {rel}")
    return list(files)


def user_hook_path() -> Path:
    return paths.copilot_home() / "hooks" / "tsumugi-capture.json"


def install_user() -> Path:
    root = paths.copilot_home()
    rel = "hooks/tsumugi-capture.json"
    content = _json_content(USER_EVENTS)
    missing = _check_existing(root, {rel: content})
    if missing and not write_new(root, rel, content):
        raise ValueError("existing user hook differs")
    return user_hook_path()


def _is_capture_file(raw: bytes) -> bool:
    """A generated hook file from any installation (the interpreter path changes when a virtualenv moves)."""
    try:
        data = json.loads(raw)
    except ValueError:
        return False
    if not isinstance(data, dict) or set(data) != {"version", "hooks"} or not isinstance(data["hooks"], dict):
        return False
    known = {*COMMON_EVENTS, *COPILOT_EXTRA_EVENTS, *USER_EVENTS}
    return bool(data["hooks"]) and all(
        event in known and isinstance(entries, list) and _is_capture_group({"hooks": entries}, known)
        for event, entries in data["hooks"].items())


def uninstall(repo_root: Path | None, scope: str, dry_run: bool = False) -> list[str]:
    if scope == "claude":
        return uninstall_claude(repo_root, dry_run) if repo_root is not None else []
    groups = []
    if scope in ("workspace", "all") and repo_root is not None:
        groups.append((repo_root, _workspace_contents(), False))
    if scope in ("user", "all"):
        groups.append((paths.copilot_home(), {"hooks/tsumugi-capture.json": _json_content(USER_EVENTS)}, True))
    for root, files, _ in groups:
        ours = {rel for rel in files if rel.endswith("tsumugi-capture.json") or rel in WORKSPACE_FILES}
        same = {rel for rel in ours if (t := safe_target(root, rel)).is_file() and _is_capture_file(t.read_bytes())}
        _check_existing(root, {rel: content for rel, content in files.items() if rel not in same})
    removed = []
    for root, files, absolute in groups:
        for rel in files:
            target = safe_target(root, rel)
            if target.exists():
                if not dry_run:
                    target.unlink()
                removed.append(str(target) if absolute else rel)
    return removed


def claude_settings_path(repo_root: Path) -> Path:
    return repo_root / CLAUDE_SETTINGS


def _is_capture_group(group: object, events=CLAUDE_EVENTS) -> bool:
    """Recognize generated groups, leaving wrappers and customized hooks alone."""
    if not isinstance(group, dict) or set(group) != {"hooks"}:
        return False
    entries = group["hooks"]
    if not isinstance(entries, list) or len(entries) != 1 or not isinstance(entries[0], dict):
        return False
    hook = entries[0]
    if hook.get("type") != "command" or set(hook) - {"type", "command", "timeout"}:
        return False
    cmd = hook.get("command")
    suffix = " >/dev/null 2>&1 || true"
    if not isinstance(cmd, str) or not cmd.endswith(suffix):
        return False
    try:
        parts = shlex.split(cmd.removesuffix(suffix))
    except ValueError:
        return False
    if parts and parts[0].startswith("PYTHONPATH="):
        parts = parts[1:]
    return (len(parts) == 6 and Path(parts[0]).is_absolute()
            and parts[1:5] == ["-m", "tsumugi", "capture", "--event"] and parts[5] in events)


def _read_claude_settings(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        raise ValueError(tr(
            '{0} を JSON として読めません（{1}）。手で直してから再実行してください。',
            'Cannot parse {0} as JSON ({1}). Fix the file and try again.',
        ).format(path, exc)) from exc
    hooks = data.get("hooks", {}) if isinstance(data, dict) else None
    if not isinstance(hooks, dict) or not all(isinstance(v, list) for v in hooks.values()):
        raise ValueError(tr(
            '{0} の形が想定と違います（トップレベルと hooks はオブジェクト、各イベントは配列）。手で直してから再実行してください。',
            'Invalid structure in {0}. The root and hooks must be objects and each event must be an array.',
        ).format(path))
    return data


def _without_capture(hooks: dict) -> dict:
    """Drop tsumugi's capture groups; an event list emptied by that removal is dropped too."""
    out = {}
    for event, groups in hooks.items():
        kept = [g for g in groups if not _is_capture_group(g)]
        if kept or len(kept) == len(groups):
            out[event] = kept
    return out


def _write_settings(path: Path, data: dict) -> None:
    """Replace the file in one step, so a failure never leaves half-written settings."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def install_claude(repo_root: Path) -> Path:
    """Add (or refresh) the capture hooks in .claude/settings.local.json, keeping everything else."""
    safe_target(repo_root, CLAUDE_SETTINGS)
    path = claude_settings_path(repo_root)
    data = _read_claude_settings(path)
    hooks = _without_capture(data.get("hooks", {}))
    for event in CLAUDE_EVENTS:
        hooks.setdefault(event, []).append(
            {"hooks": [{"type": "command", "command": capture_command(event), "timeout": 10}]}
        )
    merged = {**data, "hooks": hooks}
    ensure_excludes(repo_root, [CLAUDE_SETTINGS])
    if not path.exists() or merged != data:
        _write_settings(path, merged)
    return path


def uninstall_claude(repo_root: Path, dry_run: bool = False) -> list[str]:
    path = claude_settings_path(repo_root)
    if not path.exists():
        return []
    safe_target(repo_root, CLAUDE_SETTINGS)
    data = _read_claude_settings(path)
    hooks = data.get("hooks", {})
    stripped = _without_capture(hooks)
    if stripped == hooks:
        return []
    if dry_run:
        return [CLAUDE_SETTINGS]
    rest = {k: v for k, v in data.items() if k != "hooks"}
    if stripped:
        rest["hooks"] = stripped
    if rest:
        _write_settings(path, rest)
    else:
        path.unlink()
    return [CLAUDE_SETTINGS]


def _python_of(command: str) -> str:
    return shlex.split(command.split(" -m tsumugi", 1)[0])[-1] if " -m tsumugi" in command else ""


def _claude_status(repo_root: Path) -> tuple[str, bool, str] | None:
    path = claude_settings_path(repo_root)
    uses_claude = (repo_root / ".claude").is_dir() or (repo_root / "CLAUDE.md").is_file()
    if not uses_claude:
        return None
    if not path.exists():
        return (str(path), False, "未設定")
    try:
        data = _read_claude_settings(path)
    except ValueError:
        return (str(path), True, "形式を読めません")
    commands = {}
    for event, groups in data.get("hooks", {}).items():
        for group in groups:
            if _is_capture_group(group):
                commands[event] = group["hooks"][0]["command"]
    if not commands:
        return (str(path), False, "未設定")
    try:
        python = _python_of(next(iter(commands.values())))
    except (ValueError, IndexError):
        return (str(path), True, "コマンド形式が不正です")
    if not python or not Path(python).exists():
        return (str(path), True, f"Pythonが見つかりません: {python}（tsumugi hooks install --scope claude で再設定）")
    missing = [e for e in CLAUDE_EVENTS if e not in commands]
    if missing:
        return (str(path), True, f"未設定のイベント: {', '.join(missing)}（tsumugi hooks install --scope claude で再設定）")
    return (str(path), True, "OK")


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
            python = _python_of(cmd)
        except (ValueError, TypeError, IndexError):
            rows.append((str(path), True, "コマンド形式が不正です"))
            continue
        ok = bool(python) and Path(python).exists()
        rows.append((str(path), True, "OK" if ok else f"Pythonが見つかりません: {python}（tsumugi hooks install で再設定）"))
    claude = _claude_status(repo_root) if repo_root is not None else None
    if claude:
        rows.append(claude)
    return rows
