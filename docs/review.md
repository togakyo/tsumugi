# Reviewing proposals and the dashboard

[← tsumugi](../README.md) · **English** | [日本語](review.ja.md)

## Reviewing and applying proposals

`tsumugi run` and the daemon save drafts to `.tsumugi/out/run-*/` every time (earlier drafts are kept). Files appear in your repository only when you explicitly apply an approved revision.

```bash
tsumugi list [--json]
tsumugi show <ID> [--json]
# Pass the revision shown by `show` to detect content that changed in between.
tsumugi accept <ID> --revision <SHA256>
tsumugi apply --id <ID> --mode write
tsumugi history
tsumugi undo <deployment-ID>
tsumugi revoke <ID> --revision <SHA256>
tsumugi reject <ID>
```

- **Priority.** Each proposal gets a priority (Recommended, Review, For reference) and a reason. Recommended means pending, low risk, target file not yet created, at least 3 occurrences of the related signal across at least 2 sessions, and confidence of 0.5 or more at generation. Hooks, workflows, high-risk proposals, proposals that change existing files and proposals that may duplicate or contradict existing rules go to Review. Observation-only items and rejected, applied or restricted proposals are For reference. Occurrences use the largest count among related signals, never a sum. Confidence is not a measured effect.
- **Approval and deployment are separate.** `accept` and `reject` record the review state per repository; approval does not authorize execution. `write` and `pr` require approval of the current revision. A change in content, target or output (other than the generation date) requires approval again. The CLI has no bypass option.
- **Safe writes.** `write` never overwrites a different existing file, and a batch containing pending, rejected or executable proposals, or a conflict with an existing file, is aborted as a whole. `--mode pr --id <ID>` creates a local branch and pushes or opens a PR only with an explicit `--publish`; it stops if the base already has a file with the same name. `write` and `pr` require `--id` (repeatable) or `--all`.
- **AGENTS.md is appended to, never rewritten.** Codex reads project instructions only from `AGENTS.md`, so an instruction for Codex is added at the end between `<!-- tsumugi:begin <ID> -->` and `<!-- tsumugi:end <ID> -->`. If another version of that block is already there, nothing is written. `undo` removes only the block and the blank line before it, and only while the block is unchanged and not staged or committed (otherwise use Git); an `AGENTS.md` that tsumugi created is deleted again. One block per `write` run: apply such proposals with one `--id` at a time. Staged drafts are named `AGENTS.md.tsumugi-append.md`, so copying a draft folder cannot replace your `AGENTS.md`.
- **Hooks and workflows stay drafts.** Commands that do not exactly match `[policy] allowed_commands`, or that contain shell syntax, are kept as proposals and no file is generated. Generating executable files for `ci_style = actions/both` is suspended pending a safety review. GH-AW output also needs manual review.
- **Undo.** `undo` removes only files created by `write` that are unchanged and untracked by Git. Identical pre-existing files, edited or tracked files, deployments by older versions and PRs or branches are out of scope; any conflict rejects the whole undo. A forced kill or OS failure is not fully transactional: check `writing`, `undoing` and `failed` entries in `history` and recover manually (`doctor` and the dashboard warn about them).
- **Revoke.** `revoke` returns the current revision to `pending` only if it is approved. Deployed files are not touched; use `undo` to remove them.
- **Reject with a reason.** `tsumugi reject <ID> --reason …` records why. With `covered` (existing rules already handle it), `unneeded` (not needed in this project) or `false-signal` (the signal was detected wrongly), its signal is not proposed again. With `poor`, only this version is rejected: the signal stays, and the next generation is told that the earlier proposal was insufficient, so an LLM proposes something different (rules would produce the same draft). Without `--reason` it behaves like `covered`.
- **Snooze.** `tsumugi snooze <ID> --days 14` moves the proposal, and any proposal from the same signal, to For reference until the date. It does not count as pending.
- **Restore.** `tsumugi restore <ID>` undoes a rejection or a snooze, even after the proposal has left the list and for rejections made before reasons were recorded. A restored signal is proposed again in the next cycle. `tsumugi list --rejected` shows what is rejected or snoozed, with a count by reason.
- **Existing rules.** Proposal details and `show` list possible duplicates or contradictions with AGENTS.md, CLAUDE.md, Copilot instructions, Claude rules and skills, and with the user-level instruction files that apply to every project (see [Guidance shared across projects](projects.md#guidance-shared-across-projects)). Lines are compared after removing bullets, punctuation and explicit positive or negative wording. Such proposals go to Review; existing rules are never changed.
- **Pre-evaluation.** Before you approve, proposal details and `show` say what the saved records suggest about the effect. The result is ⚠ Possibly low effect, △ Worth a closer look or ✓ No concerns found. It checks whether the output file is read by the agents whose sessions produced the evidence (by default tsumugi writes to `.github/`, which only Copilot reads; choose others under [Where files go](#where-files-go)), whether the problem has stopped occurring (not seen in at least 5 analyzed sessions and 7 days since it last occurred), whether agents that read the output already read the same guidance, how many tokens an always-loaded instruction adds, and whether its effect can be measured afterwards, using the last 14 days as the baseline. It also notes an earlier deployment for the same signal that showed no clear improvement. A proposal whose output its agents do not read, or whose problem stopped occurring, is not Recommended. `accept` repeats a ⚠ finding but never blocks approval. The agent of each session is inferred from the kind of record; sessions with an unknown agent are left out. Applied proposals are measured by recurrence instead.
- **Effect estimates.** `tsumugi effects` and the history view compare the post-edit verification rate and tool failure rate, with counts, over equal windows before and after the latest local deployment (up to 14 days each, bounded by the previous deployment). Sessions spanning the deployment and records without IDs are excluded. These are estimates affected by the work itself and by collection; causation is not determined.
- **Recurrence per proposal.** For each deployment in the last 90 days, `tsumugi effects` and the history view also check whether the signal behind the proposal occurred less often: the same correction or request per prompt, failures per run of the same command, approval requests per prompt, approve-or-continue prompts per prompt, or edited sessions without verification. Prompts that only approve or continue are left out of the per-prompt counts, so nudging the agent instead of correcting it does not look like an improvement. Windows are equal on both sides (up to 14 days) and sessions spanning the deployment are excluded. "✓ Improving" means the rate at least halved; "△ No clear improvement" suggests revising the wording or scope; fewer than 3 sessions or 3 counted prompts, runs or edited sessions on a side, or fewer than 2 occurrences before, is "Insufficient data". At deployment, tsumugi keeps only hashes of the signal's keywords and commands, so no conversation text outlives event retention. Proposals not derived from a signal, such as an initial design, are listed as not measured.

When there are no signals, `run` and `distill` keep the saved proposals. Proposals not derived from signals (such as an initial design) and approved proposals not yet applied carry over to the next cycle; only rejected proposals and outdated signal-derived ones are replaced.

## Where files go

Choose which agents instruction files and skills are written for in `.tsumugi/config.toml` (or the global config):

```toml
[outputs]
agents = ["claude", "codex"]   # one or more of copilot (default), claude, codex
```

| Agent | Instruction | Skill |
|---|---|---|
| `copilot` | `.github/instructions/<slug>.instructions.md` (`applyTo`) | `.github/skills/<slug>/SKILL.md` |
| `claude` | `.claude/rules/<slug>.md` (`paths` when scoped; otherwise it loads in every session) | `.claude/skills/<slug>/SKILL.md` |
| `codex` | a block appended to `AGENTS.md` (a scope is written out, since `AGENTS.md` has no `applyTo`) | `.agents/skills/<slug>/SKILL.md` |

Copilot CLI also reads `AGENTS.md`, `CLAUDE.md`, `.claude/skills/` and `.agents/skills/`. When `claude` or `codex` is chosen, no extra `.github/` copy is written for the same guidance: Copilot would only read it twice. Prompt files, hooks and workflows keep their own settings (`prompt_files`, `hook_style`, `ci_style`). Changing `agents` changes where a proposal is written, so its revision changes and it needs approval again. The pre-evaluation tells you when the agents in your records do not read a proposal's output.

## Local web dashboard

```bash
tsumugi dashboard                         # starts on a free port on 127.0.0.1 and opens a browser
tsumugi dashboard --no-open --port 8765   # open the URL yourself
tsumugi dashboard --all-projects          # choose from all registered projects
tsumugi dashboard --allow-write           # enable actions for the current project
```

Open the `http://127.0.0.1:<port>/#<token>` URL printed in the terminal in a browser on the same machine. Do not share the token. Stop with Ctrl+C. SSH port forwarding and public exposure are not supported.

- Opens on [Today's improvements](#todays-improvements). Shows saved event counts, the last record and analysis, the latest proposal generation by source, review status, proposals held back by the execution policy and incomplete deployment journals. Event counts are all-time database totals, not counts within the analysis window.
- Search proposals by title or ID, filter by priority, type and status, and see evidence, revisions, diffs of the files to be generated and conflicts with existing files. Existing files over 512 KB, or targets that are not regular files, are treated as conflicts without a diff.
- Collection status is Active (input recorded within seven days), No recent activity, Unconfirmed (no input ever recorded) or Needs attention (configuration warnings or incomplete deployments). The time of the last input is shown so that a quiet project is not mistaken for a broken one.
- Review the deployment and review history, hook configuration, and the handoff tab (recent work and handoff commands). **Refresh** reloads saved data; it does not analyze or ingest logs.
- **Read-only by default.** With an explicit `--allow-write` you can, after a confirmation dialog, approve instructions, skills and prompts, revoke approval, create new files from the approved revision and undo deployments from the history. Any proposal, including hooks, CI and findings, can be snoozed for 14 days or rejected with a reason, and the history tab lists rejected and snoozed proposals with a button to restore them. Hooks and CI stay drafts. Combined with `--all-projects`, every registered project can be changed.
- With `--all-projects`, only projects registered at startup can be chosen. Values sent by the client are never treated as paths, and proposals or IDs from other projects never mix.
- Every start generates a random token required as a Bearer header. The server binds to 127.0.0.1 only and checks Host and Origin, sends a CSP, `no-store` and frame denial, and serves a fixed set of static files. Actions additionally require the same origin, a CSRF token and explicit confirmation. The token lives only in the page's memory (it is removed from the URL fragment), so use the in-page **Refresh** instead of reloading; for a reload or another tab, open the original URL from the terminal again. This is not complete protection against malicious processes or browser extensions on the same machine.

## Today's improvements

```bash
tsumugi today          # or --json
```

The dashboard opens on this view. It reads saved data only: no ingestion, analysis or LLM requests.

- **The last seven days**: saved events and sessions, the verification rate after edits and the tool failure rate, next to the seven days before.
- **Up to three actions.** Open proposals (Recommended, or Review with related sessions) in priority order. Within a priority, proposals whose signal appears in sessions with records in the last seven days come first; the proposal list uses the same order. One slot is kept for upkeep: a deployed proposal with "△ No clear improvement", or rule files with possible contradictions, duplicates read by the same agent, deleted or moved references, or outdated commands. Long files and scopes for files yet to be created stay under Diagnostics. **Review** opens the proposal, the history or Diagnostics.
- **Recent results**: deployed proposals whose signal at least halved ("✓ Improving" in [recurrence](#reviewing-and-applying-proposals)). Descriptive; causes are not determined.
- With `--all-projects`, the home page lists up to five actions across projects, every project's first action before any project's second.

The order is a fixed rule, not a prediction: the likely benefit of a proposal is not estimated.

## Tendencies by agent

```bash
tsumugi agents                 # this project, over the analysis window (30 days by default)
tsumugi agents --all-projects  # counts added across registered projects; also --days N, --json
```

For each agent (Claude Code, Codex, Copilot; sessions whose agent the records do not show are listed as unknown): sessions and prompts, whether it was recorded by hooks or from its session logs, and four rates with their counts:

- **Verified after editing**: edited sessions with a build or test after the last edit.
- **Tool failure rate**: failed tool calls among all tool calls.
- **Repeated corrections**: prompts that repeat something an earlier session was already told (the first time does not count), among prompts with a task.
- **Approve-or-continue prompts**: prompts that only approve, nudge, ask to test or ask to commit.

A rate with fewer than 3 edited sessions, 10 tool calls or 5 prompts shows as insufficient data. It also shows whether tsumugi's output reaches each agent under the current [`[outputs] agents`](#where-files-go), with the setting to add if not. Tasks and recording differ between agents, so these are tendencies, not a ranking. The Diagnostics tab of the dashboard shows the same table for the project.

`--json` also gives weekly counts for each agent (`weeks`). For every week from Monday to Sunday: the number of requests (`prompts`) and how many of them only continue or approve (`continue`), ask to test or check (`verify`), or ask to commit and the like (`vcs`). A week cut short by the window, or still running, has `complete` set to `false`. To compare before and after applying an instruction, use a longer `--days` and only the complete weeks. Plain `tsumugi` shows the share of continue-or-approve requests by week in one line once two or more weeks have at least 10 requests.

## Rule health check

```bash
tsumugi audit          # or --json
```

Checks the guidance you already have (AGENTS.md, CLAUDE.md, `.github/copilot-instructions.md`, `.github/instructions/`, `.claude/rules/`, skills and prompts) and names a file and line for each finding. It never edits them.

- **Duplicates and possible contradictions**: the same rule in several places, or stated both ways. A copy only costs context when one agent reads both places; copies in files for different agents (AGENTS.md for Copilot and Codex, CLAUDE.md for Claude Code) are marked as possibly deliberate and left out of the estimated savings.
- **Deleted or moved files**: paths in backticks that git history shows were deleted or moved (with the new location), and broken markdown links. Paths that never existed are not judged, since rules often name files to create or paths inside a subfolder.
- **Rules naming code that no longer exists**: a name a rule tells agents to use (shaped like `create_session`, `MEDIA_TEMPLATES`, `setType` or `Builder(`, a naming pattern such as `create<Name>ActionBuilder`, or a single word in backticks) that no file outside the documentation contains any more and that left within the last 2,000 commits. The removing commit and date are shown. Names history never had (code to create) and names the rule forbids or replaces ("never", "instead of", "ではなく") are not judged. When code goes, the convention may have gone with it: read the removing commit before renaming the code in the rule or keeping the rule. Withdrawn conventions that name no code ("must require a listener") are not detected.
- **Scopes that match no files**: `applyTo` or `paths` patterns with no matching file, git-ignored files included.
- **Commands to review**: `make` targets missing from the Makefile and `npm`/`pnpm`/`yarn` scripts missing from package.json (skipped when the Makefile includes other files or uses pattern rules).
- **Context cost**: estimated tokens, with files loaded into every conversation flagged above about 2,000 tokens each or 5,000 in total; instructions without `applyTo` and skills without a `description`.

The harness report has a short version, and the dashboard shows it under Diagnostics.

### Review individual references

A missing code name, path or command may be an intentional example. The project maintainer decides whether the guidance still applies. These commands never edit rule files.

```bash
tsumugi audit                     # Find the ID for a particular line
tsumugi audit-review ID preview   # Show a known move or guidance if the replacement is unknown
tsumugi audit-review ID keep      # Confirm intentional guidance
tsumugi audit-review ID mute      # Hide without judging validity
tsumugi audit-review ID later     # Defer for seven days
tsumugi audit --reviewed          # List reviewed or deferred references still present
tsumugi audit-review ID restore   # Show again
```

Replace `ID` with the displayed value. Choose one of `keep`, `mute` or `later` to take this occurrence out of the active audit and Today queue. Only IDs, actions and times are saved per project under `audit-reviews/` in the local data directory. A unique line can move without losing a decision. Changed wording, heading hierarchy, preceding nonblank line, frontmatter or removal evidence prompts another review. Duplicate lines and decisions from older versions still depend on the original line number. The dashboard shows the CLI commands to use.

## Preflight

```bash
tsumugi preflight --task "Replace oldFactory with newFactory"
tsumugi preflight --stdin --json < task.txt
```

With `Always use oldFactory()` in AGENTS.md, the first command reports its path, line and change type. Review the affected rule and preserve unrelated constraints and safety requirements. A warning exits successfully. The detector recognizes some explicit English and Japanese requests to remove, replace or make a requirement optional. For removals and replacements, the task and the rule must share a code name such as `oldFactory`, `old-tools` or a word quoted alone in backticks. Rules written only in ordinary words are not reported, so no warning does not mean no conflict.

When pasting a PR description, put requested changes in prose or a checklist. Markdown quote lines, fenced code blocks and HTML comments are skipped, so changes mentioned only there can be missed. Inline code names are supported. Add `--explain` to see why a line matched without showing the task or rule text. The check distinguishes descriptions such as `Read the optional field` from requests such as `Make the field optional`.

Supply 1–4,096 characters. Use stdin to keep the task out of command history and process arguments. The check runs locally without saving the task, calling a model or editing rules. The CLI checks repository instruction files. [MCP](projects.md) checks approved instructions only. Both skip skills and lines longer than 500 characters. They cannot determine full meaning or whether a rule applies to the files you intend to edit.

After editing, inspect `name_check` in `tsumugi audit --json`. This separate name check includes long lines and checks up to 200 distinct names. A limit or failed lookup gives `partial`, reasons and an unchecked count. A `complete` result describes coverage of extracted names only. Dashboard summaries refresh in the background and reuse results for up to 60 seconds. The CLI runs a fresh audit.
