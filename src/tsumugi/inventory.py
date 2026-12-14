"""Inventory of the harness that already exists in a repository."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .language import local


def read_frontmatter(text: str) -> tuple[dict[str, str], str]:
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end == -1:
        return {}, text
    meta: dict[str, str] = {}
    for line in text[3:end].splitlines():
        m = re.match(r"^\s*([A-Za-z_][\w-]*)\s*:\s*(.*)$", line)
        if m:
            meta[m.group(1)] = m.group(2).strip().strip("'\"")
    body = text[end + 4:].lstrip("\n")
    return meta, body


def frontmatter_list(text: str, key: str) -> list[str]:
    """Read a list from frontmatter: a YAML block list, ``[a, b]`` or ``a, b``.

    read_frontmatter() keeps only single-line values, so a block list such as the
    ``paths:`` of a Claude Code rule would come back empty.
    """
    if not text.startswith("---"):
        return []
    end = text.find("\n---", 3)
    if end == -1:
        return []
    lines = text[3:end].splitlines()
    values: list[str] = []
    for i, line in enumerate(lines):
        m = re.match(rf"^{re.escape(key)}\s*:\s*(.*)$", line)
        if not m:
            continue
        inline = m.group(1).strip()
        if inline:
            values = inline.strip("[]").split(",")
        else:
            for item in lines[i + 1:]:
                im = re.match(r"^\s*-\s*(.+)$", item)
                if im:
                    values.append(im.group(1))
                elif item.strip():
                    break
        break
    return [v.strip().strip("'\"") for v in values if v.strip().strip("'\"")]


def _is_capture_command(command: str) -> bool:
    return "tsumugi" in command and "capture" in command


def _claude_settings_hooks(path: Path, rel_path: str, shared: bool) -> list[dict[str, Any]]:
    """Hooks in a Claude Code settings file, split into team hooks and tsumugi capture.

    One settings file can hold both, so the split is per command, not per file.
    settings.local.json is personal: only its tsumugi capture hooks are reported.
    """
    try:
        hooks = json.loads(_read(path)).get("hooks") or {}
    except (ValueError, AttributeError):
        return []
    if not isinstance(hooks, dict):
        return []
    team: set[str] = set()
    capture: set[str] = set()
    for event, groups in hooks.items():
        for group in groups if isinstance(groups, list) else []:
            for hook in (group.get("hooks") or []) if isinstance(group, dict) else []:
                command = str(hook.get("command", "")) if isinstance(hook, dict) else ""
                (capture if _is_capture_command(command) else team).add(event)
    entries = []
    if shared and team:
        entries.append({"path": rel_path, "events": sorted(team), "tsumugi": False})
    if capture:
        entries.append({"path": rel_path, "events": sorted(capture), "tsumugi": True})
    return entries


@dataclass
class Inventory:
    repo: str
    copilot_instructions: dict[str, Any] | None = None
    agents_md: list[str] = field(default_factory=list)
    agents_md_texts: dict[str, str] = field(default_factory=dict)
    instructions: list[dict[str, Any]] = field(default_factory=list)
    skills: list[dict[str, Any]] = field(default_factory=list)
    prompts: list[dict[str, Any]] = field(default_factory=list)
    agents: list[dict[str, Any]] = field(default_factory=list)
    hooks: list[dict[str, Any]] = field(default_factory=list)
    workflows: list[dict[str, Any]] = field(default_factory=list)
    mcp: list[str] = field(default_factory=list)
    warnings: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def instruction_texts(self) -> list[tuple[str, str]]:
        out = []
        if self.copilot_instructions:
            out.append((self.copilot_instructions["path"], self.copilot_instructions.get("text", "")))
        out.extend((i["path"], i.get("text", "")) for i in self.instructions)
        out.extend((name, self.agents_md_texts.get(name, "")) for name in self.agents_md)
        return out

    @property
    def has_capture_hooks(self) -> bool:
        return any(h.get("tsumugi") for h in self.hooks)

    @property
    def copilot_workflows(self) -> list[dict[str, Any]]:
        return [w for w in self.workflows if w.get("uses_copilot")]


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def scan(repo_root: Path, cfg=None) -> Inventory:
    root = Path(repo_root)
    inv = Inventory(repo=str(root))
    rel = lambda p: str(p.relative_to(root))  # noqa: E731

    ci = root / ".github" / "copilot-instructions.md"
    if ci.is_file():
        text = _read(ci)
        inv.copilot_instructions = {"path": rel(ci), "lines": text.count("\n") + 1, "chars": len(text), "text": text}
        if len(text) > 12000 or text.count("\n") > 300:
            inv.warnings.append({"dimension": "context", "message": local(
                cfg,
                '{0} が長大です（{1}文字）。長い指示は守られにくくなります。',
                '{0} is long ({1} characters). Shorter guidance is easier to follow.',
            ).format(rel(ci), len(text))})
    for name in ("AGENTS.md", "CLAUDE.md", ".claude/CLAUDE.md", "GEMINI.md"):
        if (root / name).is_file():
            inv.agents_md.append(name)
            inv.agents_md_texts[name] = _read(root / name)

    # Claude Code のルール。paths がなければ常に読み込まれる（applyTo なしの警告は出さない）
    for path in sorted((root / ".claude" / "rules").glob("**/*.md")):
        text = _read(path)
        _, body = read_frontmatter(text)
        globs = frontmatter_list(text, "paths")
        inv.instructions.append({"path": rel(path), "apply_to": ", ".join(globs), "chars": len(body), "text": body})

    for path in sorted((root / ".github" / "instructions").glob("**/*.instructions.md")):
        text = _read(path)
        meta, body = read_frontmatter(text)
        inv.instructions.append({"path": rel(path), "apply_to": meta.get("applyTo", ""), "chars": len(body), "text": body})
        if not meta.get("applyTo"):
            inv.warnings.append({"dimension": "context", "message": local(
                cfg,
                '{0} に applyTo がありません（どのファイルに効くか不明確）。',
                '{0} has no applyTo scope.',
            ).format(rel(path))})

    for skills_dir in (".github/skills", ".claude/skills", ".agents/skills"):
        for path in sorted((root / skills_dir).glob("*/SKILL.md")):
            if path.parent.name == "tsumugi-distill":
                continue  # tsumugi's own local helper, not part of the team harness
            meta, _ = read_frontmatter(_read(path))
            inv.skills.append({"path": rel(path), "name": meta.get("name", path.parent.name), "description": meta.get("description", "")})
            if not meta.get("description"):
                inv.warnings.append({"dimension": "context", "message": local(
                    cfg,
                    '{0} に description がありません（いつ使うかをモデルが判断できない）。',
                    '{0} has no description to guide selection.',
                ).format(rel(path))})

    for path in sorted((root / ".github" / "prompts").glob("*.prompt.md")):
        if path.name == "tsumugi-distill.prompt.md":
            continue
        meta, _ = read_frontmatter(_read(path))
        inv.prompts.append({"path": rel(path), "description": meta.get("description", "")})
    for path in sorted((root / ".github" / "agents").glob("*.md")):
        meta, _ = read_frontmatter(_read(path))
        inv.agents.append({"path": rel(path), "description": meta.get("description", ""), "tools": meta.get("tools", "")})

    for path in sorted((root / ".github" / "hooks").glob("*.json")):
        text = _read(path)
        try:
            data = json.loads(text)
            events = sorted((data.get("hooks") or {}).keys())
        except (ValueError, AttributeError):
            events = []
        inv.hooks.append({"path": rel(path), "events": events, "tsumugi": "tsumugi" in text and "capture" in text})
    for name, shared in ((".claude/settings.json", True), (".claude/settings.local.json", False)):
        if (root / name).is_file():
            inv.hooks.extend(_claude_settings_hooks(root / name, name, shared))

    wf_dir = root / ".github" / "workflows"
    for path in sorted(list(wf_dir.glob("*.yml")) + list(wf_dir.glob("*.yaml")) + list(wf_dir.glob("*.md"))):
        if path.name.endswith(".lock.yml"):
            continue
        text = _read(path)
        is_aw = path.suffix == ".md"
        if is_aw and not (text.startswith("---") and re.search(r"^on:", text, re.MULTILINE)):
            continue  # a plain markdown file, not an agentic workflow
        uses_copilot = bool(re.search(r"@github/copilot|\bcopilot\s+-p\b|engine:\s*copilot|copilot-requests", text)) or (is_aw and "engine:" not in text)
        inv.workflows.append({
            "path": rel(path),
            "kind": "gh-aw" if is_aw else "actions",
            "uses_copilot": uses_copilot,
            "has_timeout": "timeout-minutes" in text,
            "runs_tests": bool(re.search(r"ctest|make (test|check)|pytest|gtest|cmake --build|ninja|colcon test|bazel test|npm test|cargo test", text)),
        })
        if uses_copilot and "timeout-minutes" not in text:
            inv.warnings.append({"dimension": "cost", "message": local(
                cfg,
                '{0} はCopilotを使うのに timeout-minutes がありません。',
                '{0} uses Copilot without timeout-minutes.',
            ).format(rel(path))})

    for mcp in (".vscode/mcp.json", ".github/copilot/mcp.json", ".copilot/mcp-config.json", ".mcp.json"):
        if (root / mcp).is_file():
            inv.mcp.append(mcp)

    if not inv.copilot_instructions and not inv.instructions and not inv.agents_md:
        inv.warnings.append({"dimension": "context", "message": local(cfg, 'リポジトリ用の指示ファイルがありません。', 'No repository instructions found.')})
    if not any(not h.get("tsumugi") for h in inv.hooks):
        inv.warnings.append({"dimension": "observability", "message": local(
            cfg,
            'チームで共有するhooksがありません（危険な操作の検査や監査ログがない）。',
            'No shared hooks for checks or audit logs.',
        )})
    return inv


def summary_text(inv: Inventory, max_chars: int = 1500, cfg=None) -> str:
    lines = []
    if inv.copilot_instructions:
        ci = inv.copilot_instructions
        lines.append(local(cfg, '- {0}（{1}行）', '- {0} ({1} lines)').format(ci['path'], ci['lines']))
    for name in inv.agents_md:
        lines.append(f"- {name}")
    for item in inv.instructions:
        lines.append(local(cfg, '- {0}（applyTo: {1}）', '- {0} (applyTo: {1})').format(item['path'], item['apply_to'] or local(cfg, 'なし', 'none')))
    for item in inv.skills:
        lines.append(f"- skill {item['name']}: {item['description'][:60]}")
    for item in inv.hooks:
        if not item.get("tsumugi"):
            lines.append(f"- hook {item['path']}: {', '.join(item['events'])}")
    for item in inv.workflows:
        tag = local(cfg, 'Copilot使用', 'Uses Copilot') if item["uses_copilot"] else local(cfg, '通常', 'Standard')
        lines.append(f"- workflow {item['path']}（{item['kind']}, {tag}）")
    text = "\n".join(lines) or local(cfg, '- （ハーネス関連ファイルなし）', '- No harness files found')
    if inv.copilot_instructions:
        excerpt = inv.copilot_instructions.get("text", "")[:600]
        text += local(cfg, '\n\n既存の copilot-instructions.md（冒頭）:\n', '\nFirst lines of copilot-instructions.md:\n') + excerpt
    return text[:max_chars]
