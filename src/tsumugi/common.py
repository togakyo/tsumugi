"""Guidance that several registered projects share: candidates for each agent's user-level instructions.

Read-only. tsumugi never edits rule files, in a project or in the home folder: it lists what is shared,
where, and where a person could keep it once. Only rule text and proposal text are compared (the same text
the dashboard already shows); conversations and session IDs are never read here."""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from . import audit, paths
from .agentlogs import claude_home, codex_home
from .insights import rule_lines
from .language import local
from .policy import safe_target
from .textutil import is_verification, norm

# Signals about how the person works, not about one project's build, tools or files.
KINDS = ("correction", "review_feedback", "permission_friction", "verification_gap")
GLOBAL = ("", "**", "**/*", "*")
AGENTS = {"claude": "Claude Code", "codex": "Codex", "copilot": "Copilot CLI"}
LIMIT = 5
_BULLET = re.compile(r"^(?:[-*+] |\d+[.)] )")
_FILE = re.compile(r"(?:\.{1,2}/)?[\w.-]+(?:/[\w.-]+)+/?|[\w-]+\.(?:md|txt|json|toml|ya?ml|py|js|ts|tsx|jsx|c|cc|cpp|h|hpp"
                   r"|rs|go|java|kt|rb|sh|cmake|mk)\b")
REASONS = {
    "scope": ("一部のファイルだけが対象", "applies to some files only"),
    "path": ("プロジェクト内のファイルやフォルダを参照", "refers to files or folders in the project"),
    "command": ("プロジェクトの make ターゲットや npm スクリプトを参照", "refers to the project's make targets or npm scripts"),
    "name": ("プロジェクト名を含む", "mentions the project name"),
    "environment": ("ビルドやツールの失敗など、プロジェクトの環境から生まれた提案", "comes from the project's build or tool environment"),
    "differs": ("プロジェクトによって逆の指示", "projects say the opposite"),
}


def _read(path: Path) -> str | None:
    try:
        if not path.is_file() or path.stat().st_size > 512_000:
            return None
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _glob(base: Path, pattern: str) -> list[Path]:
    try:
        return sorted(p for p in base.glob(pattern) if p.is_file()) if base.is_dir() else []
    except OSError:
        return []


def display(path: Path) -> str:
    try:
        return "~/" + path.relative_to(Path.home()).as_posix()
    except ValueError:
        return str(path)


def _codex_file() -> Path:
    """Codex reads AGENTS.override.md in its home folder when it is not empty, otherwise AGENTS.md."""
    override = codex_home() / "AGENTS.override.md"
    return override if (_read(override) or "").strip() else codex_home() / "AGENTS.md"


def user_files() -> list[tuple[str, Path]]:
    """Each agent's user-level instruction files, which apply to every project."""
    claude, copilot = claude_home(), paths.copilot_home()
    return ([("claude", claude / "CLAUDE.md")] + [("claude", p) for p in _glob(claude / "rules", "**/*.md")]
            + [("codex", _codex_file())]
            + [("copilot", copilot / "copilot-instructions.md")]
            + [("copilot", p) for p in _glob(copilot / "instructions", "**/*.instructions.md")])


def user_rules() -> dict[str, set[tuple[str, str]]]:
    """Rule key -> {(agent, file)} for the rules already kept at user level."""
    index: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for agent, path in user_files():
        text = _read(path)
        for _, key, _, _ in rule_lines(text or ""):
            index[key].add((agent, display(path)))
    return index


def destinations() -> list[dict[str, Any]]:
    claude, copilot = claude_home(), paths.copilot_home()
    return [dict(agent="claude", label=AGENTS["claude"], paths=[display(claude / "CLAUDE.md"), display(claude / "rules") + "/"]),
            dict(agent="codex", label=AGENTS["codex"], paths=[display(_codex_file())]),
            dict(agent="copilot", label=AGENTS["copilot"],
                 paths=[display(copilot / "copilot-instructions.md"), display(copilot / "instructions") + "/"])]


def _exists(repo: Path, ref: str) -> bool:
    ref = ref.rstrip(",.:;)」。、").lstrip("(「").removeprefix("./").rstrip("/")
    if not ref or re.search(r"://|^[/~$-]|[*?\[\]{}<>]", ref):
        return False
    try:
        return safe_target(repo, ref).exists()
    except (OSError, ValueError):
        return False


def _inspect(repo: Path, text: str, patterns, targets, scripts) -> tuple[list[str], list[str]]:
    """Reasons the text belongs to this project, and the build or test commands it quotes.

    Build and test commands differ between projects but the habit behind them may not, so they are
    reported for a person to generalise rather than excluding the rule."""
    reasons, commands = set(), []
    name = repo.name
    if len(name) >= 3 and re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", text, re.I):
        reasons.add("name")
    spans = [s.strip() for s in audit._CODE.findall(text)]
    refs = set(audit._LINK.findall(text))
    for span in spans:
        if is_verification(span, patterns):
            commands.append(span)
            continue
        refs.update(span.split())
        m = audit._COMMAND.match(span)
        if m:
            tool, args = m.group(1), m.group(2).split()
            if tool == "make" and targets is not None and any(a in targets for a in args if not a.startswith("-")):
                reasons.add("command")
            elif tool != "make" and scripts is not None and any(a in scripts for a in args[:2]):
                reasons.add("command")
    prose = audit._CODE.sub(" ", text)
    refs.update(_FILE.findall(prose))
    if any(_exists(repo, ref) for ref in refs):
        reasons.add("path")
    return sorted(reasons), list(dict.fromkeys(commands))


def gather(repo: Path, cfg: dict[str, Any], proposals, rows, signals) -> dict[str, Any]:
    """One project's rule lines and live instruction proposals, each with reasons it may be project-specific."""
    repo = Path(repo)
    patterns = cfg["analysis"]["verify_patterns"]
    targets, scripts = audit._makefile_targets(repo), audit._scripts(repo)
    rules = []
    for f in audit.collect(repo):
        if f["kind"] != "rules":
            continue
        for number, key, negative, line in rule_lines(f["text"]):
            text = _BULLET.sub("", line)
            reasons, commands = _inspect(repo, text, patterns, targets, scripts)
            if not f["always"]:
                reasons.append("scope")
            rules.append(dict(key=key, negative=negative, text=text, path=f["path"], line=number,
                              reasons=reasons, commands=commands))
    by_id = {r["id"]: r for r in rows}
    items = []
    for p in proposals:
        row = by_id.get(p.id)
        if (p.kind != "instruction" or not row or row["vetoed"] or row["snoozed_until"]
                or row["review_status"] == "rejected"):
            continue
        lines = [(key, negative, _BULLET.sub("", line)) for _, key, negative, line in rule_lines(p.content)]
        if not lines:
            continue
        reasons, commands = _inspect(repo, p.content, patterns, targets, scripts)
        if (p.apply_to or "").strip() not in GLOBAL:
            reasons.append("scope")
        if not {signals.get(sid, {}).get("kind") for sid in p.evidence} & set(KINDS):
            reasons.append("environment")
        items.append(dict(group=",".join(sorted(p.evidence)) or p.id, id=p.id, title=p.title,
                          lines=[t for _, _, t in lines], keys=[(k, n) for k, n, _ in lines], content=norm(p.content),
                          status="applied" if row["deploy_status"] == "applied" else row["review_status"],
                          targets=row["targets"], reasons=reasons, commands=commands))
    return dict(rules=rules, proposals=items)


def _group(title, lines, source):
    return dict(title=title, lines=lines, source=source, keys=set(), polarity=defaultdict(set), places={}, contents=set(),
                reasons=set(), commands=[], targets=set())


def _place(group, project):
    return group["places"].setdefault(project["key"], dict(project=project["key"], name=project["name"],
                                                           repo=project["repo"], proposal=None, rules=[]))


def merge(projects: list[dict[str, Any]], total: int, user=None) -> dict[str, Any]:
    """Shared guidance across projects. A proposal and the rule lines with the same text are one item."""
    user = user_rules() if user is None else user
    groups: dict[str, dict] = {}
    for project in projects:
        for item in project["proposals"]:
            g = groups.setdefault("p:" + item["group"], _group(item["title"], item["lines"], project["name"]))
            for key, negative in item["keys"]:
                g["keys"].add(key)
                g["polarity"][key].add(negative)
            g["contents"].add(item["content"])
            g["reasons"].update(item["reasons"])
            g["commands"] += item["commands"]
            g["targets"].update(item["targets"])
            _place(g, project)["proposal"] = dict(id=item["id"], status=item["status"])
    owner = {}
    for g in groups.values():
        for key in g["keys"]:
            owner.setdefault(key, g)
    for project in projects:
        for rule in project["rules"]:
            g = owner.get(rule["key"]) or groups.setdefault("r:" + rule["key"],
                                                            _group(rule["text"], [rule["text"]], project["name"]))
            g["keys"].add(rule["key"])
            g["polarity"][rule["key"]].add(rule["negative"])
            g["reasons"].update(rule["reasons"])
            g["commands"] += rule["commands"]
            _place(g, project)["rules"].append(f"{rule['path']}:{rule['line']}")
    candidates, excluded = [], []
    for g in groups.values():
        places = sorted(g["places"].values(), key=lambda p: p["name"])
        if len(places) < 2:
            continue
        reasons = set(g["reasons"])
        if any(len(v) > 1 for v in g["polarity"].values()):
            reasons.add("differs")
        promoted = sorted({hit for key in g["keys"] for hit in user.get(key, ())})
        notes = (["varies"] if len(g["contents"]) > 1 else []) + (["commands"] if g["commands"] else [])
        item = dict(title=g["title"], lines=g["lines"][:5], source=g["source"], count=len(places), places=places, notes=notes,
                    commands=list(dict.fromkeys(g["commands"]))[:3],
                    promoted=[dict(agent=a, label=AGENTS[a], path=p) for a, p in promoted])
        # Already kept at user level for some agents: copies those agents read can go, and matching proposals
        # can be rejected. Copies only other agents read still make it a candidate for those agents.
        agents = {a for a, _ in promoted}
        read = lambda rel: bool(agents & audit.readers(rel))
        proposal_read = any(read(t) for t in g["targets"])
        item["redundant"] = [dict(project=p["project"], name=p["name"], place=loc)
                             for p in places for loc in p["rules"] if read(loc.rsplit(":", 1)[0])]
        item["covered"] = [dict(project=p["project"], name=p["name"], repo=p["repo"], id=p["proposal"]["id"])
                           for p in places if p["proposal"] and p["proposal"]["status"] == "pending" and proposal_read]
        left = any(not read(loc.rsplit(":", 1)[0]) for p in places for loc in p["rules"]) or (
            not proposal_read and any(p["proposal"] for p in places))
        cleanup = bool(item["redundant"] or item["covered"])
        if agents and not left:
            if cleanup:
                candidates.append(item)
        elif reasons and not cleanup:
            excluded.append(dict(title=g["title"], count=len(places), reasons=sorted(reasons),
                                 projects=[p["name"] for p in places]))
        else:
            candidates.append(item)
    candidates.sort(key=lambda c: (bool(c["promoted"]), -c["count"], c["title"]))
    excluded.sort(key=lambda c: (-c["count"], c["title"]))
    return dict(projects=total, candidates=candidates, excluded=excluded, destinations=destinations())


STATUS = {"pending": ("未承認", "pending"), "accepted": ("承認済み", "approved"), "applied": ("適用済み", "applied")}


def where(place: dict[str, Any], cfg=None) -> str:
    parts = []
    if place["proposal"]:
        parts.append(local(cfg, "提案 {0}・{1}", "proposal {0}, {1}").format(
            place["proposal"]["id"], local(cfg, *STATUS.get(place["proposal"]["status"], (place["proposal"]["status"],) * 2))))
    parts += place["rules"][:3] + (["…"] if len(place["rules"]) > 3 else [])
    return place["name"] + local(cfg, "（{0}）", " ({0})").format(", ".join(parts))


def describe(result: dict[str, Any], cfg=None) -> list[str]:
    lines = [local(cfg, "プロジェクト共通の候補（登録 {0} プロジェクト・保存済みデータ）",
                   "Shared across projects ({0} registered, saved data)").format(result["projects"])]
    if result["projects"] < 2:
        return lines + [local(cfg, "  登録プロジェクトが2件以上になると、共通する指示や提案を表示します。",
                              "  Register two or more projects to see guidance they share.")]
    for n, c in enumerate(result["candidates"], 1):
        lines.append(f"{n}. {c['title']}")
        lines += [f"   - {line}" for line in c["lines"] if c["lines"] != [c["title"]]]
        lines.append(local(cfg, "   {0}/{1} プロジェクト: {2}", "   {0} of {1} projects: {2}").format(
            c["count"], result["projects"], ", ".join(where(p, cfg) for p in c["places"])))
        if "varies" in c["notes"]:
            lines.append(local(cfg, "   ⚠ 文面はプロジェクトごとに異なります（上は {0} の文面）。",
                               "   ⚠ The wording differs between projects (shown: {0}).").format(c["source"]))
        if c["commands"]:
            lines.append(local(cfg, "   ⚠ ビルド・テストのコマンドを含みます（{0}）。共通の指示にするときは、どのプロジェクトにも当てはまる書き方にしてください。",
                               "   ⚠ Quotes build or test commands ({0}). Word it so that it fits every project before sharing it.").format(
                ", ".join(f"`{x}`" for x in c["commands"])))
        if c["promoted"]:
            lines.append(local(cfg, "   ✓ ユーザー共通の指示に記載済み: {0}", "   ✓ Already in user-level instructions: {0}").format(
                ", ".join(f"{p['label']} {p['path']}" for p in c["promoted"])))
            for r in c["redundant"]:
                lines.append(local(cfg, "     削除できる重複: {0} {1}", "     Duplicate you can remove: {0} {1}").format(r["name"], r["place"]))
            for p in c["covered"]:
                lines.append(local(cfg, "     却下できる提案: tsumugi reject {0} --reason covered --repo {1}",
                                   "     Proposal you can reject: tsumugi reject {0} --reason covered --repo {1}").format(p["id"], p["repo"]))
    if not result["candidates"]:
        lines.append(local(cfg, "  複数のプロジェクトに共通する指示や提案はありません。", "  No guidance is shared by several projects."))
    if result["excluded"]:
        lines.append(local(cfg, "プロジェクト固有の内容を含むため除外: {0} 件（--json で理由を確認できます）",
                           "Left out as project-specific: {0} (see --json for reasons)").format(len(result["excluded"])))
    lines.append(local(cfg, "ユーザー共通の指示ファイル（すべてのプロジェクトで読み込まれます）",
                       "User-level instruction files (loaded in every project)"))
    width = max(len(d["label"]) for d in result["destinations"])
    lines += [f"  {d['label']:<{width}}  " + " · ".join(d["paths"]) for d in result["destinations"]]
    lines.append(local(cfg, "tsumugi はこれらのファイルもプロジェクトのルールファイルも変更しません。内容を確認して手で追加し、"
                            "各プロジェクトに残る同じ提案は `tsumugi reject ID --reason covered` で却下できます。",
                       "tsumugi never edits these files or project rule files. Review and add the text by hand; then reject "
                       "the same proposal in each project with `tsumugi reject ID --reason covered`."))
    return lines
