# tsumugi

**English** | [日本語](README.ja.md)

**Say "go ahead" to your coding agent less.** tsumugi looks at your conversations with Claude Code or Codex, on your own machine, and shows how often you were just the continue button. Then it proposes instructions to bring that number down, one at a time.

```text
$ tsumugi
75% of your requests were one-liners like "go ahead".
██████████████████░░░░░░  12 of 16 · last 30 days · 4 sessions
```

This output comes from sample conversations. If you only look at your share, nothing is saved and nothing leaves your machine.

tsumugi then asks whether to set itself up. Answer `y` and it imports your past conversations and shows proposals one by one. Only the proposals you answer `y` to are written to your instruction files, and you can undo them.

## Quick start

Requires Python 3.10+ (Python 3.10 also uses tomli).

```bash
git clone https://github.com/togakyo/tsumugi.git && cd tsumugi
python3 -m venv ~/.venvs/tsumugi && ~/.venvs/tsumugi/bin/pip install .
mkdir -p ~/.local/bin && ln -sf ~/.venvs/tsumugi/bin/tsumugi ~/.local/bin/tsumugi
tsumugi demo                  # from sample conversations to finished drafts
```

Then run it in your own repository:

```bash
tsumugi                       # see your share, set up, review, apply; writes nothing until you agree to set up
tsumugi undo <deployment-ID>  # take back an instruction you applied
tsumugi uninstall             # stop collecting (saved records stay)
```

Plain `tsumugi` is all you need day to day. Run it again after about two weeks and, if there are enough records, it compares before and after.

<details>
<summary>Individual commands</summary>

```bash
tsumugi setup                 # choose Claude Code, Copilot or both
tsumugi doctor                # check that records are arriving
tsumugi run                   # analyze and draft proposals
tsumugi today                 # the last 7 days, up to three next actions, recent results
tsumugi dashboard             # review in the browser (read-only), or use tsumugi list / show
tsumugi accept <ID> --revision <SHA256>
tsumugi apply --id <ID> --mode write    # write an accepted proposal
tsumugi preflight --task "…"  # find instructions that may conflict with a task you are about to give
tsumugi audit                 # check existing rules for duplicates, stale references, removed code and length
tsumugi audit-review ID preview  # look at the lines, then choose keep, mute or later
tsumugi common                # rules and proposals your projects share
tsumugi agents                # how work with each agent differs, with counts
tsumugi mcp --show-config     # read-only MCP server that agents can consult while working
```

</details>

To have it analyze on a schedule, see [Running in the background](docs/reference.md#running-in-the-background).

## What it can propose

"Go ahead" is one pattern. tsumugi also drafts from other things that keep coming up in your conversations.

| When you keep… | tsumugi drafts |
|---|---|
| saying "go ahead" | an instruction to work through to a natural stopping point without asking |
| giving the same correction | an instruction file |
| making the same request | a skill |
| seeing a command fail and fixing it with another one | a "use B instead of A" instruction |
| asking for the formatter | a hook |
| watching the agent run builds and tests by hand | a CI workflow |

Permission waits, missed verification, context pressure and leaked secrets are reported as findings in the harness design report.

Instructions and skills go where the agents you chose during setup will read them. To change that later, edit `[outputs] agents` ([Where files go](docs/review.md#where-files-go)).

| Agent | Instructions | Skills |
|---|---|---|
| Claude Code | `.claude/rules/` | `.claude/skills/` |
| Codex | appended to `AGENTS.md` | `.agents/skills/` |
| GitHub Copilot | `.github/instructions/` | `.github/skills/` |

```mermaid
flowchart LR
  A[Agent hooks and<br/>session logs] --> B[(Local SQLite<br/>masked)]
  B --> C[Signals<br/>rule-based]
  C --> D[Proposals<br/>rules / local LLM / Copilot CLI]
  D --> E[You review<br/>CLI or dashboard]
  E --> F[Instructions and skills<br/>undoable]
```

## Find outdated instructions

When a design changes, yesterday's instructions can get in the way of today's work.

```bash
tsumugi preflight --task "Replace oldFactory with newFactory"   # before: lines that may conflict
tsumugi audit                                                   # after: rules pointing to removed code
```

Neither command edits your instructions. `preflight` warns when the task and an instruction share something like a code name. It raises false alarms and misses real conflicts, so no warning does not mean no conflict ([how to use it](docs/review.md#preflight)).

## Safe by default

- Secrets are masked before a conversation is written to disk, and conversations are saved only in a local SQLite database.
- Only proposals you approve are applied, and a proposal that changes after approval needs approving again. Local writes create new files or append a managed block to AGENTS.md. See [the review guide](docs/review.md) for when an undo is possible.
- Hooks and CI workflows are only ever drafts.
- Sending data to an external LLM (Copilot CLI, remote APIs) stays off until you allow it in your global configuration.
- The dashboard is read-only unless started with `--allow-write`. It listens on 127.0.0.1 only and requires a token that changes at every start.

## Do generated instructions help?

We have not yet measured whether you really end up saying "go ahead" less.

On synthetic tasks, agents followed project rules more often when they had instructions. On a task where the design had changed, an old instruction blocked a change that was needed. These are all small experiments and do not show the effect on real projects.

| Question | Result | Limits |
|---|---|---|
| Do agents follow rules more often with instructions? ([18 synthetic trials](docs/benchmarks.md)) | Codex and Claude Code combined: 3/6 without instructions, 6/6 with either manual or generated ones | One trial per task, condition and agent |
| Does feedback bring the code closer to the original change? ([replay of three open-source changes](docs/history-replay.md)) | On the car code, Claude Code went from 6 of 14 matching checks to 13 after two rounds of feedback | Static comparison on the same task. One permission annotation still differed |
| Do old instructions get in the way? ([an AndroidX change](docs/history-02.md), [retried with a warning](docs/validation-03.md)) | The obsolete API was removed in 0/3 trials with generated instructions alone, 3/3 with a conflict warning added | One model, one known task, builds not verified |
| Is pointing to the conflicting line better than a generic reminder? ([24 trials](docs/history-04.md), [24 more](docs/history-06.md), [36 with a corrected rubric](docs/history-07.md)) | None of the three met the improvement criterion set in advance. On the car task in the 36-session study, both kinds of reminder retired the old state in 6/6, against 1/3 without instructions | In the second study the grader mistook a difference in syntax for a failure. In the third, none of the 9 widget answers used the requested `if` |
| Are `preflight` warnings right? ([712 public PRs](docs/preflight-03.md), [776 other Japanese PRs](docs/preflight-04.md)) | In the 712, 2 of 23 flagged lines in Japanese and 1 of 4 in English were real conflicts. After the match was narrowed, false alarms in the 776 fell from 12 lines to 3 | In the 776, there were no correct warnings before or after narrowing |
| Does `audit` find stale references? ([blind labelling](docs/stale-03.md), [timing](docs/validation-03.md)) | In the repositories used to develop it, it flagged 6 of 8 stale references, and 6 of the 7 findings that matched a candidate were right. It checked every name within 30 seconds in 16 of 17 earlier repositories and all 5 added ones | The 5 held-out repositories had no stale references, so accuracy on new repositories is unmeasured. The remaining repository hit the name limit and reports how many were left unchecked |
| Where should "code only" go in a prompt? ([12 trials](docs/history-05.md)) | 5/6 right after the task, 6/6 at the end | A difference of one, so the default stays as it is |

We have not measured how long maintainers take to judge a suggested audit edit either. You can [compare showing the edit at once with opening it on demand](evals/README.md#保守者の確認負担を測る任意オフライン) on your own machine, though only [5 of 22 projects](docs/review-continuity.md#表示方法を比較できる件数) had cases for both.

`make evidence` summarizes the published records ([history-01](docs/history-evidence.json), [history-02](docs/history-02-evidence.json)), and `make eval` runs the offline tests. [Live evaluations](evals/README.md) call external CLIs directly and consume quota.

## Documentation

| Guide | Covers |
|---|---|
| [Reviewing proposals and the dashboard](docs/review.md) | Priorities, pre-evaluation, approval, apply, undo, reject, snooze, effect and recurrence, the web dashboard, today's improvements, rule health check, tendencies by agent |
| [Collecting conversations](docs/collection.md) | `setup` and `init`, VS Code and Claude Code hooks, importing Claude Code and Codex logs, monorepos, checking events |
| [LLM engines](docs/engines.md) | Rules, local LLMs, VS Code chat, Copilot CLI, external transmission, quota fallback |
| [Multiple projects and handoffs](docs/projects.md) | All-projects view, guidance shared across projects, reusing deployments, improvement trends, handoff files, the MCP server |
| [Reference](docs/reference.md) | Commands, language, configuration, background service, signals, data handling, CI, limitations |
| [Design](docs/DESIGN.md) · [Roadmap](docs/ROADMAP.md) | Design notes and plans (Japanese) |
| [Related tools and research](docs/research-2026-12.md) · [Stale rules](docs/stale-01.md) | The survey (Japanese) and experiment behind the current direction |

## Language

tsumugi follows your system language: Japanese on a Japanese system, English everywhere else. Setup saves that choice for the project. To switch to English ([details](docs/reference.md#display-language)):

- add `--lang en` to a command
- choose English at the top right of the dashboard
- set `language = "en"` under `[general]` in `.tsumugi/config.toml`

## Contribute three sentences

We are collecting `preflight` examples [in any language](CONTRIBUTING.md#share-a-pair): one instruction, one task that should trigger a warning and one that should not. `make pairs` checks them without a model account. Examples like these led to fixes for two missed warnings caused by spaces in Japanese text.

## Development

```bash
make test        # standard-library unittest, e.g. make test PY=python3.12
make demo
```

To pick up evaluation or improvement work, start from the [shared handoff](docs/evaluation-handoff.md).

License: MIT
