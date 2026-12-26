# Reference

[← tsumugi](../README.md) · **English** | [日本語](reference.ja.md)

## Commands

| Command | What it does |
|---|---|
| `tsumugi setup [--client …] [--dry-run] [--yes]` | Choose a client, configure collection and verify it |
| `tsumugi init [--user-hooks] [--no-hooks] [--claude]` | Register the repository and add settings, collection hooks and `/tsumugi-distill` |
| `tsumugi status [--all-projects] [--json]` | Event counts, hooks, engine connection, daemon and the latest generation; `--all-projects` shows saved status across projects |
| `tsumugi doctor [--self-test]` | Diagnose real event counts and settings; `--self-test` checks synthetic events in a temporary environment |
| `tsumugi run [--engine …] [--force]` | Ingest → analyze → propose → stage drafts → report, once |
| `tsumugi analyze` | Extract signals and write `.tsumugi/digest.md` only |
| `tsumugi distill [--engine …] [--force]` | Save proposals to `.tsumugi/proposals.json`; `--force` asks the LLM again instead of reusing answers |
| `tsumugi apply [--mode stage\|write\|pr] [--id ID… / --all] [--publish] [--proposals FILE]` | Stage drafts, create new files or open a PR, and write the report |
| `tsumugi report` | Rebuild the report only |
| `tsumugi list [--json]` / `show <ID> [--json]` | List proposals / show evidence, pre-evaluation, diffs and revision |
| `tsumugi accept <ID> [--revision …]` / `revoke <ID> [--revision …]` | Approve / revoke approval |
| `tsumugi reject <ID> [--reason covered\|unneeded\|false-signal\|poor]` | Reject; `poor` keeps the signal and asks for a different proposal |
| `tsumugi snooze <ID> [--days N]` / `restore <ID>` / `list --rejected` | Snooze / undo a rejection or snooze / list rejected and snoozed proposals |
| `tsumugi history` / `undo <deployment-ID>` | Review and deployment history / remove files a deployment created |
| `tsumugi today [--json]` | Today's improvements: the last seven days, up to three actions and recent results (saved data only) |
| `tsumugi preflight (--task TEXT or --stdin) [--json]` | Locate [possible conflicts](review.md#preflight) between a task and local instructions |
| `tsumugi audit [--json]` | Rule health check: duplicates, contradictions, deleted files, names of removed code, outdated commands, context cost (read-only) |
| `tsumugi effects [--json]` | Verification and failure rates around the latest deployment, and recurrence per deployed proposal |
| `tsumugi dashboard [--all-projects] [--allow-write] [--port N] [--no-open]` | Local web dashboard |
| `tsumugi agents [--days N] [--all-projects] [--json]` | Tendencies by agent: verification after editing, tool failures, repeated corrections and approve-or-continue prompts, with counts (read-only) |
| `tsumugi mcp [--show-config]` | Read-only MCP server over stdio for agents; `--show-config` prints settings for Claude Code, Codex and Copilot CLI |
| `tsumugi common [--json]` | Rules and proposals that several registered projects share, and where each agent's user-level instructions live (read-only) |
| `tsumugi examples [--from KEY --id ID [--add TOKEN]] [--json]` | List, preview or import deployments from other projects |
| `tsumugi handoff [--goal …] [--decision …] [--result …] [--next …] [--stdout \| --auto \| --stop-auto]` | Create or keep updating a handoff file |
| `tsumugi import --claude-code --codex [--all-projects]` / `--copilot-sessions` / `FILE…` | Import session logs or exports |
| `tsumugi review-mine [--since-days N]` | Import review comments from merged PRs (requires `gh`) |
| `tsumugi` | No arguments: shows the share of one-liners like "go ahead", then sets up, imports, reviews and applies. Prints only when there is no terminal |
| `tsumugi uninstall [--repo PATH] [--dry-run\|--yes]` | Stop collecting: removes hooks from every project, the user-wide hook and the background service. Saved records and applied files stay. `--repo` limits it to one project |
| `tsumugi hooks install\|uninstall\|status [--scope workspace\|user\|all\|claude]` | Manage collection hooks (`claude` is `.claude/settings.local.json`, not included in `all`) |
| `tsumugi daemon [--once]` / `systemd install` / `launchd install` | Run in the background (systemd on Linux, launchd on macOS) |
| `tsumugi clean [--days N] [--execute]` | Prune old events (preview by default) |
| `tsumugi config-check` | Validate configuration syntax, types and ranges offline |
| `tsumugi ci scaffold` | Workflow template that collects review feedback weekly on GitHub and opens PRs |
| `tsumugi demo [--engine …] [--model …]` | Try it with sample data |

`--lang ja|en` works with every command, and `--repo PATH` (default: the repository of the current directory) with every command that targets a repository.

## Display language

The display follows your system language: Japanese, otherwise English (or set `TSUMUGI_LANG=ja` or `en`). Setup saves the language in `.tsumugi/config.toml`, which is used from then on. To change it, pick **English** in the dashboard header, or add `--lang en` to a command. `tsumugi --lang en --help` lists every command in English; `--lang ja` switches back.

```bash
tsumugi dashboard --lang en
tsumugi dashboard --all-projects --lang ja
tsumugi run --lang en
tsumugi handoff --lang en --stdout
```

To keep English for a project, edit the existing `[general]` section in `.tsumugi/config.toml`. The all-projects view uses the global configuration. Passing `--lang en` to the first `init` or `setup` records English in the new configuration. The dashboard's language menu affects only the open page.

```toml
[general]
language = "en"  # ja | en
```

Saved proposals, conversations, handwritten notes and diffs keep their original text. New proposals record the language they were generated in, so switching the interface never changes approved output. Installed VS Code prompts are not overwritten.

## Configuration

Settings live in each repository's `.tsumugi/config.toml` and in a user-managed global configuration (`~/.config/tsumugi/config.toml`, or `$TSUMUGI_CONFIG_HOME/config.toml`). Permission for external transmission (`allow_external`), `copilot_binary`, `api_key_env` and `[policy]` take effect only from the global configuration.

Example that allows an external OpenAI-compatible service:

```toml
[engine]
kind = "openai"
base_url = "https://your-approved-service.example/v1"
allow_external = true
api_key_env = "APPROVED_LLM_TOKEN"

[policy]
allowed_commands = ["cmake --build build", "ctest --test-dir build"]
```

For local use, keep `allow_external = false`. Exact command matching is not a sandbox and does not check what build scripts do. It cannot fully prevent retransmission by proxies or services, or work in untrusted repositories. Always review generated text and commands.

- **Validation.** A broken configuration stops with an error instead of falling back to defaults. Types, allowed values, ranges and custom regular expressions of known settings are checked (`tsumugi config-check`). Hook entry points swallow exceptions and log the error, so events may not be collected while the configuration is invalid.
- **Retention.** `tsumugi clean` previews how many events older than 90 days (`[retention] event_days`) would be deleted; `--execute` deletes them. After an explicit deletion, older events of the same repository are not re-imported. It never deletes automatically, vacuums SQLite, or removes original conversation history, the inbox, reports, drafts or backups.
- **Upgrading.** Stop the daemon and back up the data directory and `.tsumugi/` before upgrading. New SQLite columns and tables are migrated automatically. Approvals from versions before v0.2.1 are not tied to content and need review again.

## Running in the background

Linux (systemd):

```bash
tsumugi systemd install
systemctl --user daemon-reload && systemctl --user enable --now tsumugi
journalctl --user -u tsumugi -f
```

macOS (launchd):

```bash
tsumugi launchd install       # creates ~/Library/LaunchAgents/io.github.togakyo.tsumugi.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/io.github.togakyo.tsumugi.plist
tail -f ~/.local/share/tsumugi/daemon.log
```

Stop it with `launchctl bootout gui/$(id -u)/io.github.togakyo.tsumugi`. If it exits abnormally it restarts after 30 seconds. An existing plist with different content is not overwritten; check it, then add `--force`.

The daemon ingests records every two minutes. For a repository whose last cycle was 24 or more hours ago and that has at least 10 new prompts, it runs a proposal cycle (configurable under `[daemon]`). Daemon cycles only stage drafts; they never apply files.

## What it detects (signals)

| Signal | How it is detected | Typical proposal |
|---|---|---|
| Repeated correction | Sentences containing phrases like "not X but Y", "never", "always" or "don't", grouped by shared identifiers and words (2+ times) | Instruction file (`applyTo` inferred from edit history); a hook for formatter requests |
| Existing instruction not working | A correction above overlaps an existing instruction | A narrower, targeted instruction |
| Repeated request | Similar prompts 3+ times across 2+ sessions | Skill |
| Tool failure | The same command or error fails 2+ times; the different command that then succeeded is recorded | "Use B instead of A" instruction |
| Permission wait | Permission requests for the same operation 3+ times | "A person does this" for risky operations (`git push`), an allowlist for safe ones |
| Missed verification | Sessions with no successful build or test after the last edit. Command heads are matched against `verify_patterns`; `make kit-check`, `python -m unittest` and `python test_*.py` also count. `make -n test` and `echo "make test"` do not | "Always verify after changes" instruction |
| Repeated command | The agent runs the same build or test by hand. Setup steps (`cd … &&`, `mkdir -p … &&`), wrappers (`timeout 60`, `nohup`), options that only change how something runs, and redirects are ignored when grouping. One-off scripts such as `python - <<EOF` or `bash -c` are not counted | CI workflow |
| Context pressure | Context compaction or long sessions | Finding (split tasks, make skills) |
| Secrets | Tokens and keys found by masking before storage (email addresses, IP addresses and values that are plain words are masked but not counted) | Finding |
| Review feedback | The same point repeated in PR review comments | Instruction file |
| Approve-or-continue prompts | At least 5 prompts, 10% of all, across 2+ sessions that only approve or nudge ("OK", "continue", "go ahead"), only ask to test or build, or only ask to commit or push. They are typical of a tired user or an accepted AI-suggested prompt, and are not treated as requests (no skill) or corrections | "Keep going without asking" instruction: ask only before hard-to-undo steps, test unasked, commit when tests pass |

The harness design report also scores seven dimensions: context, tools and permissions, verification, human in the loop, cost, observability and safety (configurable). Sample: [examples/HARNESS_REPORT.sample.md](examples/HARNESS_REPORT.sample.md) (from an older version; hook and CI files are now held back as drafts). Details: [DESIGN.md](DESIGN.md) (Japanese).

## How data is handled

- Storage: `~/.local/share/tsumugi/` (SQLite and the hook inbox) and each repository's `.tsumugi/` (digest, proposals, drafts and reports). Neither enters git.
- Masking: GitHub, OpenAI, AWS and Slack tokens, private keys, JWTs, credentials in URLs, assignments such as `password=`, email addresses and home directory paths are masked **before anything is written to disk**. Add organization-specific patterns under `[redact] extra_patterns`. Masking does not guarantee confidentiality.
- Tool output is truncated to 1,200 characters by default. With `store_tool_results = "metadata"` only the length is kept.
- Only conversations inside registered repositories are collected. Imports from session logs also save only turns worked in registered projects; other turns are read but not stored.
- The LLM receives only masked excerpts and signal summaries.

## Working with CI

- Generated CI workflows use the [GitHub Agentic Workflows](https://github.github.com/gh-aw/) format by default (`.github/workflows/tsumugi-*.md`). Permissions are read-only; writes go through safe-outputs. Run `gh aw compile` to produce `.lock.yml` before committing.
- Where gh-aw is not available, set `ci_style = "actions"`. That produces a regular Actions YAML calling Copilot CLI directly and needs `secrets.COPILOT_GITHUB_TOKEN`.
- The workflow from `tsumugi ci scaffold` collects review feedback from merged PRs weekly on GitHub and proposes instruction files in a draft PR (a GitHub-hosted counterpart to the daemon).

## Known limitations and verification

- Hook event formats differ by harness and are a preview in VS Code. tsumugi accepts both camelCase and snake_case, but future changes could cause missed events.
- Hooks do not include response text. A transcript is read for reference only when its path is provided (the format is not a public API).
- Hooks are loaded only from the folder the agent was started in. For sessions started in a parent folder, import session logs instead.
- Rule-based drafts quote the developer's wording as-is; rewriting it as an instruction is left to the LLM or a person.
- An AI-suggested prompt you accept looks exactly like one you typed: hooks and session logs carry only the text. tsumugi therefore judges by content, setting aside prompts that only approve, continue, test or commit. A suggested prompt with real content is treated as your own request.
- Non-interactive options of the `copilot-cli` engine may change between Copilot CLI versions.
- Linux and macOS only (hook commands assume `sh`). On Windows, use WSL.

Automated tests cover HTTP authentication, Host/Origin checks, rejected actions, diffs, states and history in the dashboard server, subfolder isolation, setup, collecting synthetic events, keeping proposals and the Copilot quota fallback. Where Claude Code CLI is installed, `make test-claude` checks collection from the real client (stopping at a local hook before any model call). Dashboard rendering and clicks have been checked in headless Chrome against an isolated environment with sample data; they are not part of the automated tests. Mobile layout, real events from Copilot and VS Code, external LLMs and real GitHub PRs are not verified.

## Related tools

- **Copilot Dreaming (GitHub, preview)** updates memory from past sessions and review feedback and proposes instruction and skill changes as PRs. It requires syncing session history to GitHub, a supported plan and model, and consumes credits per run. tsumugi runs locally and also covers CI, hooks and the harness design report, so the two can be used together.
- **Hermes Agent (Nous Research)**: tsumugi borrows its idea of a learning loop that turns experience into skills (signal → skill, run periodically). Rather than running a resident agent with shell access, tsumugi focuses on growing the harness around the agents you already use.
- **kaizen-cli** is an open-source tool (Rust, AGPL) that collects sessions from several coding agents and produces retrospectives. tsumugi specializes in generating customization files and CI for Copilot and Claude Code.
