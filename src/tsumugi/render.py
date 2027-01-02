"""Render proposals into Copilot / Claude Code / Codex customization files and CI workflows."""
from __future__ import annotations

import json
import re
import time
from typing import Any

from . import blocks
from .proposals import Proposal
from .textutil import short

_EDIT_MATCHER = ".*([Ee]dit|[Ww]rite|[Cc]reate|[Rr]eplace|[Pp]atch).*"  # JS-compatible (no inline flags)

# 提案の hook イベント（Copilot の名前）→ Claude Code のイベント。
# errorOccurred に相当するイベントは Claude Code にないので、下書きを作らない。
_CLAUDE_EVENTS = {
    "sessionStart": "SessionStart",
    "userPromptSubmitted": "UserPromptSubmit",
    "preToolUse": "PreToolUse",
    "postToolUse": "PostToolUse",
    "agentStop": "Stop",
    "sessionEnd": "SessionEnd",
}
_CLAUDE_EDIT_MATCHER = "Edit|Write|MultiEdit|NotebookEdit"


def _q(value: str) -> str:
    """Quote a string for YAML (a JSON string is a valid YAML double-quoted scalar)."""
    return json.dumps(value, ensure_ascii=False)


def draft_text(p, ja, en):
    # Switching the UI language must never change an approved file.
    return en if p.language == 'en' else ja


def _provenance(p: Proposal, date: str) -> str:
    ev = ", ".join(p.evidence) or "-"
    return draft_text(p, '<!-- tsumugi {0}: {1} / engine={2} / evidence={3} / レビューしてからマージしてください -->', '<!-- tsumugi {0}: {1} / engine={2} / evidence={3} / Review before merging -->').format(date, p.id, p.engine, ev)


GLOBAL = ("", "**", "**/*", "*")


def _globs(p: Proposal) -> list[str]:
    """applyTo patterns, or none when any of them covers every file."""
    parts = [g.strip() for g in (p.apply_to or "").split(",")]
    return [] if any(g in GLOBAL for g in parts) else parts


def target_paths(p: Proposal, cfg: dict[str, Any]) -> list[str]:
    outputs = cfg.get('outputs', {})
    flag = {'instruction':'instructions','skill':'skills','prompt':'prompt_files','hook':'hooks','workflow':'workflows'}.get(p.kind)
    if flag and outputs.get(flag, True) is False:
        return []
    style = str(outputs.get("ci_style", "gh-aw"))
    agents = outputs.get("agents", ["copilot"])
    if p.kind == "instruction":
        # Copilot also reads AGENTS.md, so with Codex a second Copilot copy would only duplicate it.
        paths = [f".claude/rules/{p.slug}.md"] if "claude" in agents else []
        if "codex" in agents:
            paths.append("AGENTS.md")
        elif "copilot" in agents:
            paths.insert(0, f".github/instructions/{p.slug}.instructions.md")
        return paths
    if p.kind == "skill":
        # Copilot also reads .claude/skills and .agents/skills.
        paths = [f".claude/skills/{p.slug}/SKILL.md"] if "claude" in agents else []
        if "codex" in agents:
            paths.append(f".agents/skills/{p.slug}/SKILL.md")
        if not paths and "copilot" in agents:
            paths.append(f".github/skills/{p.slug}/SKILL.md")
        return paths
    if p.kind == "prompt":
        return [f".github/prompts/{p.slug}.prompt.md"]
    if p.kind == "hook":
        hook_style = str(outputs.get("hook_style", "copilot"))
        paths = []
        if hook_style in ("copilot", "both"):
            paths.append(f".github/hooks/tsumugi-{p.slug}.json")
        if hook_style in ("claude-code", "both") and p.hook.get("event") in _CLAUDE_EVENTS:
            paths.append(f".claude/hooks/tsumugi-{p.slug}.hook.md")
        return paths
    if p.kind == "workflow":
        paths = []
        if style in ("gh-aw", "both"):
            paths.append(f".github/workflows/tsumugi-{p.slug}.md")
        if style in ("actions", "both"):
            paths.append(f".github/workflows/tsumugi-{p.slug}.yml")
        return paths
    return []


def render_instruction(p: Proposal, date: str) -> str:
    return (
        f"---\napplyTo: {_q(p.apply_to or '**')}\ndescription: {_q(p.title)}\n---\n"
        f"{_provenance(p, date)}\n\n{p.content.strip()}\n"
    )


def render_claude_rule(p: Proposal, date: str) -> str:
    """A Claude Code rule: without paths it loads in every session, like CLAUDE.md."""
    globs = _globs(p)
    head = "---\npaths:\n" + "".join(f"  - {_q(g)}\n" for g in globs) + "---\n" if globs else ""
    return f"{head}{_provenance(p, date)}\n\n{p.content.strip()}\n"


def render_agents_block(p: Proposal, date: str) -> str:
    """Appended to AGENTS.md between markers; AGENTS.md has no applyTo, so a scope is written out."""
    globs = _globs(p)
    scope = draft_text(p, '対象のファイル: {0}', 'Applies to: {0}').format(", ".join(f"`{g}`" for g in globs)) if globs else ""
    return blocks.wrap(p.id, "\n\n".join(x for x in (_provenance(p, date), scope, p.content.strip()) if x))


def _task_description(p: Proposal) -> str:
    if p.title_is_example:
        return draft_text(
            p,
            '似た作業では今回の依頼の対象と出力形式に従う。過去の依頼例「{0}」',
            'For similar tasks, use the inputs and format of the current request. Past request example “{0}”',
        ).format(short(p.title, 100))
    if p.kind == "skill":
        return short(f"{p.title}。{p.rationale}", 200).replace("\n", " ")
    return p.title


def render_skill(p: Proposal, date: str) -> str:
    description = _task_description(p)
    return f"---\nname: {p.slug}\ndescription: {_q(description)}\n---\n{_provenance(p, date)}\n\n{p.content.strip()}\n"


def render_prompt(p: Proposal, date: str) -> str:
    return f"---\ndescription: {_q(_task_description(p))}\nagent: agent\n---\n{_provenance(p, date)}\n\n{p.content.strip()}\n"


def render_hook(p: Proposal) -> str:
    entry: dict[str, Any] = {"type": "command", "command": p.hook["command"], "timeout": int(p.hook.get("timeout", 60))}
    if p.hook["event"] in ("postToolUse", "preToolUse"):
        entry["matcher"] = _EDIT_MATCHER
    return json.dumps({"version": 1, "hooks": {p.hook["event"]: [entry]}}, ensure_ascii=False, indent=2) + "\n"


def _fence(text: str) -> str:
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    return "`" * max(3, longest + 1)


def render_claude_hook(p: Proposal, date: str) -> str:
    """A Claude Code hook as a draft for a person to merge, never a live settings file.

    Claude Code runs hooks from .claude/settings*.json. tsumugi does not edit those
    files: it writes Markdown with the snippet and the steps, so copying the staged
    draft into the work tree cannot switch a hook on by itself.
    """
    event = _CLAUDE_EVENTS[p.hook["event"]]
    timeout = int(p.hook.get("timeout", 60))
    group: dict[str, Any] = {}
    if event in ("PreToolUse", "PostToolUse"):
        group["matcher"] = _CLAUDE_EDIT_MATCHER
    group["hooks"] = [{"type": "command", "command": p.hook["command"], "timeout": timeout}]
    snippet = json.dumps({"hooks": {event: [group]}}, ensure_ascii=False, indent=2)
    fence = _fence(snippet)

    lines = [_provenance(p, date), "", draft_text(p, '# hook の下書き（Claude Code）: {0}', '# Claude Code hook draft: {0}').format(p.title), ""]
    for part in (p.rationale, p.content):
        if part and part.strip():
            lines += [part.strip(), ""]
    lines += [
        draft_text(p, 'このファイルを置いても hook は動きません。内容とコマンドを確認してから、下の `hooks` を手でマージしてください。', 'This draft is inactive. Review the command before manually merging the hooks below.'),
        "",
        draft_text(p, '1. チームで共有するなら `.claude/settings.json`、自分だけなら `.claude/settings.local.json` を開く。', '1. Open `.claude/settings.json` for shared settings or `.claude/settings.local.json` for personal settings.'),
        draft_text(p, '2. `hooks.{0}` の配列がなければ作り、下の要素を追加する（既存の要素は残す）。', '2. Create the `hooks.{0}` array if needed and append the entry below. Keep existing entries.').format(event),
        draft_text(p, '3. Claude Code を起動し直してから、`/hooks` で登録されたことを確かめる。', '3. Restart Claude Code and verify registration with `/hooks`.'),
        "",
        draft_text(p, '- イベント: `{0}`（Copilot の `{1}` に相当）', '- Event: `{0}` (Copilot equivalent: `{1}`)').format(event, p.hook['event']),
    ]
    if "matcher" in group:
        lines.append(draft_text(p, '- 対象のツール: `{0}`（ファイルを編集するツール）', '- Target tools: `{0}` (file edits)').format(group['matcher']))
    lines += [
        draft_text(p, '- コマンド: `{0}`（tsumugi は実行も検証もしていません）', '- Command: `{0}` (not run or verified by tsumugi)').format(p.hook['command']),
        draft_text(p, '- タイムアウト: {0} 秒', '- Timeout: {0} seconds').format(timeout),
        "",
        f"{fence}json",
        snippet,
        fence,
        "",
        draft_text(p, 'コマンドが終了コード 2 を返すと、イベントによっては Claude Code の動作が止まります（PreToolUse ではツールの実行、Stop では作業の終了がブロックされる）。', 'Exit code 2 may block tool use on PreToolUse or prevent completion on Stop.'),
    ]
    return "\n".join(lines) + "\n"


def _safe_task(task: str) -> str:
    # never let generated text reach the Actions expression engine
    return task.replace("${{", "$ {{").strip()


def render_workflow_aw(p: Proposal, date: str) -> str:
    wf = p.workflow
    if wf["trigger"] == "pull_request":
        on = "on:\n  pull_request:\n    types: [opened, synchronize, reopened]\n  workflow_dispatch:\n"
    elif wf["trigger"] == "schedule":
        on = f"on:\n  schedule: {wf.get('schedule', 'daily')}\n  workflow_dispatch:\n"
    else:
        on = "on:\n  workflow_dispatch:\n"
    tools = "tools:\n  github:\n    toolsets: [pull_requests, issues]\n"
    if wf.get("bash_allow"):
        tools += "  bash: [" + ", ".join(_q(c) for c in wf["bash_allow"]) + "]\n"
    if wf["output"] == "pull_request":
        tools += "  edit:\n"
        outputs = 'safe-outputs:\n  create-pull-request:\n    draft: true\n    title-prefix: "[tsumugi] "\n'
    elif wf["output"] == "issue":
        outputs = 'safe-outputs:\n  create-issue:\n    title-prefix: "[tsumugi] "\n    labels: [tsumugi]\n    max: 1\n'
    else:
        outputs = "safe-outputs:\n  add-comment:\n    max: 1\n"
    billing = draft_text(p, "組織課金のCopilotを使う場合。使えない環境では COPILOT_GITHUB_TOKEN を設定",
                         "For organization billing. Otherwise set COPILOT_GITHUB_TOKEN.")
    front = (
        "---\n"
        f"description: {_q(p.title)}\n"
        f"{on}"
        "permissions:\n  contents: read\n  pull-requests: read\n  issues: read\n"
        f"  copilot-requests: write  # {billing}\n"
        "engine: copilot\n"
        "network:\n  allowed:\n    - defaults\n"
        f"{tools}{outputs}"
        "timeout-minutes: 20\n"
        "---\n"
    )
    compile_note = draft_text(p, "gh aw compile で .lock.yml を生成してからコミットしてください",
                              "Run gh aw compile to generate .lock.yml before committing.")
    rules = draft_text(
        p,
        "## 守ること\n- 秘密情報を出力しない\n- 許可されたコマンド以外を実行しない\n- 分からないことは推測せず、報告に「要確認」として書く\n",
        "## Constraints\n- Never disclose secrets.\n- Run only allowed commands.\n"
        "- Flag uncertain details for review instead of guessing.\n",
    )
    body = (f"{_provenance(p, date)}\n<!-- {compile_note} -->\n\n"
            f"# {p.title}\n\n{_safe_task(wf['task'])}\n\n{rules}")
    return front + body


def render_workflow_actions(p: Proposal, date: str) -> str:
    wf = p.workflow
    if wf["trigger"] == "pull_request":
        on = "on:\n  pull_request:\n    types: [opened, synchronize, reopened]\n  workflow_dispatch:\n"
    elif wf["trigger"] == "schedule":
        cron = "17 0 * * 1-5" if wf.get("schedule") == "daily" else "17 0 * * 1"
        on = f"on:\n  schedule:\n    - cron: \"{cron}\"\n  workflow_dispatch:\n"
    else:
        on = "on:\n  workflow_dispatch:\n"
    output = wf["output"] if wf["output"] in ("comment", "issue") else "comment"
    perms = "permissions:\n  contents: read\n" + ("  pull-requests: write\n" if output == "comment" else "  issues: write\n")
    heads = sorted({re.split(r"\s+", c.strip())[0] for c in wf.get("bash_allow", []) if c.strip()})
    allow = ", ".join(["read"] + [f"shell({h}:*)" for h in heads])
    task = "\n".join("          " + line if line else "" for line in _safe_task(wf["task"]).splitlines())
    if output == "comment":
        post = (
            "      - name: Post result\n"
            "        if: github.event_name == 'pull_request'\n"
            "        env:\n          GH_TOKEN: ${{ github.token }}\n"
            '        run: gh pr comment "${{ github.event.pull_request.number }}" --body-file "$RUNNER_TEMP/result.md"\n'
        )
    else:
        post = (
            "      - name: Open issue\n"
            "        env:\n          GH_TOKEN: ${{ github.token }}\n"
            f'        run: gh issue create --title {_q("[tsumugi] " + p.title)} --body-file "$RUNNER_TEMP/result.md"\n'
        )
    review = draft_text(p, "レビューしてからマージしてください", "Review before merging")
    return (
        f"# tsumugi {date}: {p.id} / evidence={', '.join(p.evidence)} / {review}\n"
        f"name: {_q('tsumugi: ' + p.title)}\n{on}{perms}"
        f"concurrency:\n  group: tsumugi-{p.slug}-${{{{ github.ref }}}}\n  cancel-in-progress: true\n"
        "jobs:\n  copilot:\n    runs-on: ubuntu-latest\n    timeout-minutes: 20\n    steps:\n"
        "      - uses: actions/checkout@v7\n        with:\n          fetch-depth: 0\n"
        "      - uses: actions/setup-node@v7\n        with:\n          node-version: \"22\"\n          package-manager-cache: false\n"
        "      - name: Install Copilot CLI\n        run: npm install -g @github/copilot\n"
        "      - name: Run Copilot\n"
        "        env:\n          COPILOT_GITHUB_TOKEN: ${{ secrets.COPILOT_GITHUB_TOKEN }}\n"
        "        run: |\n"
        "          cat > \"$RUNNER_TEMP/task.md\" <<'TSUMUGI_TASK'\n"
        f"{task}\n"
        "          TSUMUGI_TASK\n"
        "          copilot -p \"$(cat \"$RUNNER_TEMP/task.md\")\" -s --no-ask-user \\\n"
        f"            --allow-tool='{allow}' --deny-tool='write, shell(git push)' > \"$RUNNER_TEMP/result.md\"\n"
        f"{post}"
    )


def render(p: Proposal, cfg: dict[str, Any], date: str | None = None) -> dict[str, str]:
    date = date or time.strftime("%Y-%m-%d")
    files: dict[str, str] = {}
    for path in target_paths(p, cfg):
        if p.kind == "instruction":
            files[path] = (render_agents_block(p, date) if blocks.is_block(path) else
                           render_claude_rule(p, date) if path.startswith(".claude/rules/") else render_instruction(p, date))
        elif p.kind == "skill":
            files[path] = render_skill(p, date)
        elif p.kind == "prompt":
            files[path] = render_prompt(p, date)
        elif p.kind == "hook":
            files[path] = render_hook(p) if path.endswith(".json") else render_claude_hook(p, date)
        elif p.kind == "workflow":
            files[path] = render_workflow_aw(p, date) if path.endswith(".md") else render_workflow_actions(p, date)
    return files
