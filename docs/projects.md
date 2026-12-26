# Multiple projects and handoffs

[← tsumugi](../README.md) · **English** | [日本語](projects.ja.md)

```bash
tsumugi dashboard --all-projects
tsumugi status --all-projects [--json]
```

The overview reads saved data only and never ingests. A broken project does not hide the others. The dashboard lists up to five actions across projects (see [Today's improvements](review.md#todays-improvements)); Guidance that several projects share is listed in [its own section](#guidance-shared-across-projects). `status --all-projects` lists up to five Recommended proposals and up to five pending Review proposals with related sessions.

## Guidance shared across projects

```bash
tsumugi common [--json]
```

Lists rules and proposals that two or more registered projects have in common, as candidates for each agent's user-level instructions, which apply to every project. The dashboard shows the first five under the Collection panel. Nothing is written: tsumugi never edits these files or project rule files.

| User-level file | Agent |
|---|---|
| `~/.claude/CLAUDE.md`, `~/.claude/rules/*.md` | Claude Code |
| `~/.codex/AGENTS.md` (`AGENTS.override.md` instead when it has content) | Codex |
| `~/.copilot/copilot-instructions.md`, `~/.copilot/instructions/**/*.instructions.md` | Copilot CLI |

- **Compared**: lines of the always-loaded rule files (the same lines the [rule health check](review.md#rule-health-check) reads) and live instruction proposals. A proposal is matched across projects by the signal behind it; a rule line by its text. A proposal and rule lines with the same text are one item. Rejected and snoozed proposals do not count.
- **Left out as project-specific** (counted; `--json` gives the reason): guidance for some files only (`applyTo`/`paths`, or a proposal's scope); text that refers to files or folders in a project, its make targets or npm scripts, or the project's name; proposals from tool failures or a project's commands; projects that say the opposite.
- **Kept with a note**: quoted build and test commands. The habit may be shared while the commands differ, so word it to fit every project before adding it.
- **Already at user level**: an item found in a user-level file lists the copies the same agent reads in each project, which you can remove, and pending proposals you can reject with `tsumugi reject ID --reason covered`. Copies that only other agents read keep it a candidate for those agents. Once nothing is left in the projects, the item disappears.
- Only the text is compared, so a reworded rule is a different rule. Review each candidate: it applies to every project once it is at user level.
- `CLAUDE_CONFIG_DIR`, `CODEX_HOME` and `COPILOT_HOME` move the files above.

## Reusing a deployment in another project

1. Find deployments with `tsumugi examples` or `tsumugi dashboard --all-projects`. The CLI list and previews support `--json`.
2. In the **destination** registered repository, run the listed `tsumugi examples --from <source key> --id <proposal ID>`. Check the text, scope, target and possible duplicates or contradictions with existing rules. Project-specific names or commands may remain.
3. Only if you want it, run the command ending in `--add` from the preview. It adds a pending, medium-risk proposal to the destination's `.tsumugi/proposals.json`. The original evidence, approval and conversation history are not copied. Adjust it, then approve and apply it as usual.

Listed are low-risk instructions, skills and prompts in the current proposals whose approved revision is deployed and whose output files still match. When the signal behind a proposal was recorded at deployment, its trend is that signal's recurrence, the same figures as in the history view and Recent results. Otherwise, for the latest single deployment, the verification rate is compared when there are at least three editing sessions on each side, and the failure rate when there are at least ten tool calls on each side. "Improving" is shown when at least one comparable metric improved and none got worse. Causation is not determined.

## Feeding improvement trends into new proposals

When the latest single deployment meets the conditions above, analysis in `tsumugi analyze`, `distill` and `run` attaches a "deployment history (reference)" note to related signals in the same project. See it in the terminal and in `.tsumugi/digest.md`.

- A case for the same signal is preferred; otherwise the latest case sharing a dimension such as verification or tools is used. Related candidates are generated first, for both rules and LLMs. Approval and deployment are never automated.
- The VS Code digest and the LLM input get the proposal type, ID, before/after counts and a caveat. Past proposal text and conversations are never copied in, and nothing is shared with other projects automatically.
- Up to 50 mappings and measurements, including the one being measured, are kept in local SQLite. A case is dropped when it no longer shows improvement, and on the next analysis after an undo, a revoked approval or a change to the target file.

## Handing off to another agent

```bash
tsumugi handoff --goal "Compare option 2" --decision "No paid plans" --result "Option 2 on hold" --next "Re-measure the baseline" --stdout
tsumugi handoff --goal …   # saves to .tsumugi/HANDOFF.md (a timestamped name if it exists)
```

- Goal, decisions, results and next steps contain only what you pass (nothing is inferred from conversations). Decisions and the like can be given several times. Text is masked and URLs are hidden.
- Added automatically: the Git HEAD and the number of changes in the project folder (no file names), collection status, proposal counts, the latest proposal generation by source and up to five proposals to review.
- **Recent work**, from the saved records of the last 14 days: the last session's time, agent and counts of prompts and edits, sessions per agent in the last 24 hours, the files the agent edited (up to 10, newest first), the last test or build (passed, failed, edited afterwards, or none after the last edit) and commands whose last run failed. Only paths, command names (masked, first line, up to 80 characters), counts and times are used: never prompts, answers, error output or session IDs. The dashboard's Handoff tab shows the same section.
- An existing `HANDOFF.md` is never overwritten and symlinks are not followed. The file mode is 600 (owner only). Do not pass secrets as arguments, and review the content before sharing it.

## Keeping one handoff file for every agent

Run this once in the project folder. The setting is stored per project on this machine.

```bash
tsumugi handoff --auto --goal "Stabilize verification" --decision "Stay within the free tier" --next "Review the comparison"
```

Tell the next agent: "Read `.tsumugi/HANDOFF.live.md` before you start."

- You can edit the notes section at the top directly. Handwritten notes are not masked, so keep secrets out. Do not edit below the automatic-update marker.
- Git state, event and prompt counts, collection status, proposal and deployment status, recent work and items to review are updated after CLI analysis, generation, review, deployment and undo, after successful dashboard actions, and on each daemon cycle. Nothing is written when nothing changed.
- `tsumugi handoff --auto` updates immediately; `tsumugi handoff --stop-auto` stops updates and keeps the file.
- If the generated part was modified, tsumugi warns instead of overwriting. Save what you need elsewhere, then run `--auto` again. A failed update never reverses an approval or deployment.

## Letting agents ask tsumugi (MCP)

`tsumugi mcp` is a read-only MCP server over stdio. Agents can consult it while they work instead of reading files you point them to. Print the settings for your agents with:

```bash
tsumugi mcp --show-config   # claude mcp add …, a [mcp_servers.tsumugi] table for Codex, an entry for Copilot CLI
```

It uses the Python running the command (and `PYTHONPATH` when tsumugi runs from a source tree). tsumugi does not edit the agents' settings files.

| Tool | Returns |
|---|---|
| `get_project_context` | Collection status, proposal counts, the last seven days of edits, checks and tool failures, which agents tsumugi's outputs reach |
| `get_handoff` | Your handwritten notes in `HANDOFF.live.md`, and the recent work from the handoff |
| `get_verification_status` | Builds and tests that passed in this project, the last check after editing, commands whose last run failed |
| `get_common_mistakes` | Commands that keep failing and what worked instead, commands that keep waiting for approval, sessions that ended without a check |
| `get_approved_rules` | Instructions and skills you approved, with their text and target files |
| `check_task_conflicts` | Compare required `task` (1–4,096 characters) with approved instructions. Returns proposal IDs, line numbers, change types and advice |

- Only counts, rates, command names, the files the agent edited, your own handoff notes and approved proposals are returned. Prompts, answers, error output, session IDs and pending proposals are not: nobody has reviewed those.
- They read saved records and never import. If captured events are still waiting, for example because the daemon is stopped, the result gives their count and latest time and says it may be out of date (the first line of `summary` in `get_handoff`, `not_imported` in the other tools built from records). The handoff, today's improvements and the dashboard show it too. Run `tsumugi ingest` to import them. Events that only just arrived (within 10 minutes by default) are not reported.
- All tools are read-only. The task is checked locally without storage or a model call.
- The project is the registered project containing the folder the agent started the server in. When the agent works from a parent folder, tools take `project`, a registered project's folder name; a path is never accepted.
- Both MCP revisions are supported: 2026-07-28 (`server/discover`) and the earlier `initialize` handshake (2025-11-25, 2025-06-18, 2025-03-26).
