# Collecting conversations

[← tsumugi](../README.md) · **English** | [日本語](collection.ja.md)

## Setting up collection

```bash
cd ~/work/your-repo
tsumugi init
```

`init` creates the files below. All of them are added to `.git/info/exclude`, so **they never enter git** and do not affect your team.

| File | Purpose |
|---|---|
| `.tsumugi/config.toml` | Settings for this repository |
| `.github/hooks/tsumugi-capture.json` | Collection hooks (format shared by VS Code's Local and Copilot harnesses and Copilot CLI) |
| `.github/hooks/tsumugi-capture-copilot.json` | Copilot runtime-only events (failures, errors, permission requests, session end) |
| `.github/prompts/tsumugi-distill.prompt.md` / `.github/skills/tsumugi-distill/SKILL.md` | `/tsumugi-distill`, used to finish proposals in VS Code chat |

Then use your agents as usual and check that events are recorded with `tsumugi status`.

**If you use Claude Code, or want to see what will be added first,** run `tsumugi setup` instead of `init`. Choose Claude Code, Copilot or both, review the targets and files it lists, and type `y` to save the settings and test collection in a temporary environment. Press Enter to cancel.

```bash
tsumugi setup --client claude-code --dry-run  # show planned changes only
tsumugi setup --client claude-code            # confirm and configure
tsumugi doctor                                # after typing in a new session, confirm real events arrive
```

- `--client` accepts `claude-code`, `copilot` or `both`. For automation, combine `--client` with `--yes`. When registering part of a monorepo for the first time, pass the subfolder with `--repo`.
- It adds the selected collection hooks and sets `hook_style` in a new configuration to match. An existing `config.toml` and the settings of clients you did not choose are left alone.
- It stops if a personal output path is tracked by Git or conflicts with an existing file. It never adds user-wide hooks or background services.

## VS Code hooks (important)

- In VS Code, hooks follow the selected **harness**. BYOK local models work as-is with the **Local harness** (scheduled for removal in February 2027). With the **Copilot harness** they need `chat.agentHost.byokModels.enabled` (experimental).
- To work with either harness, tsumugi installs the shared PascalCase events in one file and the Copilot-only events in another. Events delivered twice are deduplicated on ingestion.
- Hooks are a preview feature in VS Code. If nothing is recorded, check workspace trust, `chat.useHooks` and organization policies (`ChatHooks`, BYOK policies).
- To record Copilot CLI in every repository, use `tsumugi init --user-hooks`. It installs into `~/.copilot/hooks/` and records only conversations inside registered repositories.

## Claude Code

Claude Code hooks are captured in tsumugi's format too (PascalCase event names, snake_case payloads). `tsumugi init --claude` (or `tsumugi hooks install --scope claude` once registered) adds recording hooks to `.claude/settings.local.json`. tsumugi adds only a block of hooks that run `tsumugi capture`; your other settings and hooks are untouched. Reinstalling replaces the command, and `hooks uninstall --scope claude` removes it. If the JSON is broken it stops without rewriting. The file is added to `.git/info/exclude`, so it never enters git.

- The inventory also counts `CLAUDE.md`, `AGENTS.md`, `.claude/rules/` (with `paths:` as the scope), `.claude/skills/` and hooks in `.claude/settings.json`.
- To write instruction files and skills for Claude Code (`.claude/rules/`, `.claude/skills/`), add `"claude"` to `[outputs] agents`; for Codex (`AGENTS.md`, `.agents/skills/`), add `"codex"`. See [Where files go](review.md#where-files-go).
- For hook proposals aimed at Claude Code, set `[outputs] hook_style = "claude-code"` (or `"both"`) in `.tsumugi/config.toml`. Drafts go to `.tsumugi/out/run-*/.claude/hooks/tsumugi-<slug>.hook.md`: a JSON fragment to merge into `.claude/settings.json` by hand, with steps. tsumugi never rewrites the settings file.
- When the repository is under your home directory, masking turns file paths into `~/…` before saving. Scope inference (`applyTo`) from edit history converts these back to relative paths.

- Claude Code also passes its own messages, such as background task results (`<task-notification>`), to hooks as prompts. tsumugi saves them as `notice` and leaves them out of prompt counts, corrections and repeated requests. Those saved as prompts by earlier versions are reclassified once, the first time the new version runs. Their text is unchanged.

## Sessions started in a parent folder, and Codex

If you open a folder containing several projects in VS Code and start an agent there, its working directory is that parent folder. Claude Code reads `.claude/settings*.json` only from the folder it started in, so the project's collection hooks do not run. tsumugi does not support Codex hooks. Both kinds of work can be imported from the agents' own session logs.

```bash
tsumugi import --claude-code --codex                  # this project only
tsumugi import --claude-code --codex --all-projects   # all registered projects
```

To import them continuously, add this to `.tsumugi/config.toml`. Every `run`, `daemon` cycle and `doctor` rereads only logs that changed.

```toml
[collect]
agent_logs = ["claude-code", "codex"]
```

- Logs are assigned turn by turn (a prompt and the work until the next prompt). Paths touched by tool calls (file paths, commands, Codex's `workdir`) are counted separately for registered projects, other git repositories and folders directly under the start folder. A turn is saved only when a registered project has the most. A turn without tool calls is included only if it happened inside a registered project.
- Paths inside written content (the body of `Write`, the before/after strings of `Edit`) and paths containing `bin` (executed programs) are not counted.
- Claude Code sessions already recorded by hooks are skipped so work is not counted twice. Subagent sessions, such as Codex approval reviews, are excluded too.
- For long-running commands where Codex returns a process ID, the exit code is confirmed via `write_stdin` in the same conversation and recorded once in the turn that started the command. Intermediate output does not count as successful verification.
- The same masking and truncation as hooks are applied before saving. Session log formats are not public APIs; unreadable records are skipped.
- `tsumugi doctor` warns, with counts and working folders, when logs not yet imported contain turns for this project.

You can also import with `tsumugi import --copilot-sessions` (history from `~/.copilot/session-state`, experimental), `tsumugi import FILE…` (VS Code chat exports or `copilot --share` Markdown) and `tsumugi review-mine` (review comments on merged PRs, requires `gh`).

## Subfolders of a monorepo

A subfolder inside a git repository, such as one folder per competition, can be registered as its own project.

```bash
tsumugi init --claude --no-hooks --repo ~/work/kaggle/004_my-comp
```

- `.tsumugi/` and the collection hooks go inside that folder. Exclusions are written to the repository's top-level `.git/info/exclude`, limited to that folder (such as `/004_my-comp/.tsumugi/`). No `.git` is created in the subfolder.
- Commands such as `tsumugi run` inside a registered folder target that folder (the innermost registered project). Records are assigned by the same rule.
- `tsumugi dashboard` starts from a Git root or a registered subfolder and never shows the parent project's proposals.
- The inventory looks at that folder's `CLAUDE.md`, `.claude/` and so on. In PR mode, files are placed under that folder on the branch.

## Checking that events arrive

1. `tsumugi doctor --self-test` collects synthetic events with the current Python and project settings, and checks masking before storage and ingestion into SQLite. It copies the registration into a temporary environment, so your inbox and database are unchanged. It runs no commands from the configuration and never connects to an LLM.
2. After working with an agent, check that "events received through hooks" increases in `tsumugi doctor`. Imports and self-tests are not included in this count. If it stays at 0, check the working folder and where `tsumugi hooks status` says hooks are installed.

The report shows the number of hook events in the analysis window. With no events, it keeps the findings that can be derived from files and marks the rest "not evaluated".
