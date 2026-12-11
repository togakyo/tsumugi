"""Render proposals into Copilot customization files and CI workflows."""
from __future__ import annotations

import json
import re
import time
from typing import Any

from .proposals import Proposal
from .textutil import short

_EDIT_MATCHER = ".*([Ee]dit|[Ww]rite|[Cc]reate|[Rr]eplace|[Pp]atch).*"  # JS-compatible (no inline flags)


def _q(value: str) -> str:
    """Quote a string for YAML (a JSON string is a valid YAML double-quoted scalar)."""
    return json.dumps(value, ensure_ascii=False)


def _provenance(p: Proposal, date: str) -> str:
    ev = ", ".join(p.evidence) or "-"
    return f"<!-- tsumugi {date}: {p.id} / engine={p.engine} / evidence={ev} / レビューしてからマージしてください -->"


def target_paths(p: Proposal, cfg: dict[str, Any]) -> list[str]:
    outputs = cfg.get('outputs', {})
    flag = {'instruction':'instructions','skill':'skills','prompt':'prompt_files','hook':'hooks','workflow':'workflows'}.get(p.kind)
    if flag and outputs.get(flag, True) is False:
        return []
    style = str(outputs.get("ci_style", "gh-aw"))
    if p.kind == "instruction":
        return [f".github/instructions/{p.slug}.instructions.md"]
    if p.kind == "skill":
        return [f".github/skills/{p.slug}/SKILL.md"]
    if p.kind == "prompt":
        return [f".github/prompts/{p.slug}.prompt.md"]
    if p.kind == "hook":
        return [f".github/hooks/tsumugi-{p.slug}.json"]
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


def render_skill(p: Proposal, date: str) -> str:
    description = short(f"{p.title}。{p.rationale}", 200).replace("\n", " ")
    return f"---\nname: {p.slug}\ndescription: {_q(description)}\n---\n{_provenance(p, date)}\n\n{p.content.strip()}\n"


def render_prompt(p: Proposal, date: str) -> str:
    return f"---\ndescription: {_q(p.title)}\nagent: agent\n---\n{_provenance(p, date)}\n\n{p.content.strip()}\n"


def render_hook(p: Proposal) -> str:
    entry: dict[str, Any] = {"type": "command", "command": p.hook["command"], "timeout": int(p.hook.get("timeout", 60))}
    if p.hook["event"] in ("postToolUse", "preToolUse"):
        entry["matcher"] = _EDIT_MATCHER
    return json.dumps({"version": 1, "hooks": {p.hook["event"]: [entry]}}, ensure_ascii=False, indent=2) + "\n"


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
    front = (
        "---\n"
        f"description: {_q(p.title)}\n"
        f"{on}"
        "permissions:\n  contents: read\n  pull-requests: read\n  issues: read\n"
        "  copilot-requests: write  # 組織課金のCopilotを使う場合。使えない環境では COPILOT_GITHUB_TOKEN を設定\n"
        "engine: copilot\n"
        "network:\n  allowed:\n    - defaults\n"
        f"{tools}{outputs}"
        "timeout-minutes: 20\n"
        "---\n"
    )
    body = (
        f"{_provenance(p, date)}\n"
        "<!-- gh aw compile で .lock.yml を生成してからコミットしてください -->\n\n"
        f"# {p.title}\n\n{_safe_task(wf['task'])}\n\n"
        "## 守ること\n- 秘密情報を出力しない\n- 許可されたコマンド以外を実行しない\n- 分からないことは推測せず、報告に「要確認」として書く\n"
    )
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
    return (
        f"# tsumugi {date}: {p.id} / evidence={', '.join(p.evidence)} / レビューしてからマージしてください\n"
        f"name: {_q('tsumugi: ' + p.title)}\n{on}{perms}"
        f"concurrency:\n  group: tsumugi-{p.slug}-${{{{ github.ref }}}}\n  cancel-in-progress: true\n"
        "jobs:\n  copilot:\n    runs-on: ubuntu-latest\n    timeout-minutes: 20\n    steps:\n"
        "      - uses: actions/checkout@v4\n        with:\n          fetch-depth: 0\n"
        "      - uses: actions/setup-node@v4\n        with:\n          node-version: \"22\"\n"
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
            files[path] = render_instruction(p, date)
        elif p.kind == "skill":
            files[path] = render_skill(p, date)
        elif p.kind == "prompt":
            files[path] = render_prompt(p, date)
        elif p.kind == "hook":
            files[path] = render_hook(p)
        elif p.kind == "workflow":
            files[path] = render_workflow_aw(p, date) if path.endswith(".md") else render_workflow_actions(p, date)
    return files
