# tsumugi

**English** | [日本語](README.ja.md)

[Pilot results](docs/benchmarks.md) · [Git history replay](docs/history-replay.md) · [Unseen change](docs/history-02.md) · [Stale rules](docs/stale-01.md) · [Agent handoff](docs/evaluation-handoff.md) · [Roadmap](docs/ROADMAP.md) · [Related tools and research (Japanese)](docs/research-2026-12.md)

**Say "go ahead" to your coding agent less.** tsumugi counts how often you were just the continue button for Claude Code or Codex, on your own machine, and proposes instructions to bring that down, one at a time.

```text
$ tsumugi
75% of your requests were one-liners like "go ahead".
██████████████████░░░░░░  12 of 16 · last 30 days · 4 sessions
```

(Shown with sample conversations.) Press `y` to set up, import past conversations, review a proposal and apply it. You can undo what you apply. Counting saves nothing, and nothing is sent out.

It also drafts instruction files, skills, hooks and CI workflows from repeated corrections, requests and failures.

Before changing an API, run `tsumugi preflight --task "Replace oldFactory with newFactory"` to find instructions that might conflict. After the change, run `tsumugi audit` to find rules pointing to removed code. In [712 public PRs](docs/preflight-03.md), a blinded reviewer judged 2 of 23 flagged lines in Japanese and 1 of 4 in English to be conflicts. This small sample contains false alarms and missed conflicts. The match is now narrower: on [776 further Japanese PRs](docs/preflight-04.md) false alarms fell from 12 lines to 3, but neither version found a real conflict. [Try the local checks](docs/review.md#preflight).

| When you keep… | tsumugi drafts |
|---|---|
| giving the same correction | an instruction file (`.github/instructions/`; for Claude Code `.claude/rules/`, for Codex a block in `AGENTS.md`) |
| making the same request | a skill (`.github/skills/`; for Claude Code `.claude/skills/`, for Codex `.agents/skills/`) |
| fixing the same failing command | a "use B instead of A" instruction |
| asking for the formatter | a hook |
| watching the agent run builds and tests by hand | a CI workflow |

Permission waits, missed verification, context pressure and leaked secrets become findings in the harness design report.

Choose which agents instruction files and skills are written for with `[outputs] agents` (set to the agents you choose during setup; see [Where files go](docs/review.md#where-files-go)).

```mermaid
flowchart LR
  A[Agent hooks and<br/>session logs] --> B[(Local SQLite<br/>masked)]
  B --> C[Signals<br/>rule-based]
  C --> D[Proposals<br/>rules / local LLM / Copilot CLI]
  D --> E[You review<br/>CLI or dashboard]
  E --> F[New files<br/>undoable]
```

## Quick start

Requires Python 3.10+ (Python 3.10 also uses tomli).

```bash
git clone https://github.com/togakyo/tsumugi.git && cd tsumugi
python3 -m venv ~/.venvs/tsumugi && ~/.venvs/tsumugi/bin/pip install .
mkdir -p ~/.local/bin && ln -sf ~/.venvs/tsumugi/bin/tsumugi ~/.local/bin/tsumugi
tsumugi demo                  # the whole loop on sample conversations
```

In your repository:

```bash
tsumugi                       # see where you are, set up, review, apply; writes nothing until you say yes
tsumugi undo <deployment-ID>  # take an applied instruction back
tsumugi uninstall             # stop collecting (saved records stay)
```

Plain `tsumugi` is enough for everyday use. Run it again after about two weeks: with enough records it shows before and after.

<details>
<summary>Individual commands</summary>

```bash
tsumugi setup                 # choose Claude Code, Copilot or both
tsumugi doctor                # are events arriving?
tsumugi run                   # analyze and draft proposals
tsumugi today                 # the last 7 days, up to three actions, recent results
tsumugi dashboard             # review in the browser (read-only), or use tsumugi list / show
tsumugi accept <ID> --revision <SHA256>
tsumugi apply --id <ID> --mode write    # write an accepted proposal
tsumugi audit                 # check existing rules for duplicates, stale references, removed code and length
tsumugi audit-review ID preview  # review before choosing keep, mute or later
tsumugi common                # rules and proposals your projects share
tsumugi agents                # how work with each agent differs, with counts
tsumugi mcp --show-config     # read-only MCP server for agents
```

</details>

To keep it running, see [Running in the background](docs/reference.md#running-in-the-background).

## Safe by default

- Conversations are masked before they are written and stay in a local SQLite database.
- Review and approve each proposal revision before applying it. Local writes create files or append a managed block to AGENTS.md. See [review and undo](docs/review.md) for limits.
- Hooks and CI workflows are only ever drafts.
- Sending data to an external LLM (Copilot CLI, remote APIs) stays off until you allow it in your global configuration.
- The dashboard is read-only unless started with `--allow-write`, listens on 127.0.0.1 only and needs a per-start token.

## Documentation

| Guide | Covers |
|---|---|
| [Reviewing proposals and the dashboard](docs/review.md) | Priorities, pre-evaluation, approval, apply, undo, reject, snooze, effect and recurrence, the web dashboard, today's improvements, rule health check, tendencies by agent |
| [Collecting conversations](docs/collection.md) | `setup` and `init`, VS Code and Claude Code hooks, importing Claude Code and Codex logs, monorepos, checking events |
| [LLM engines](docs/engines.md) | Rules, local LLMs, VS Code chat, Copilot CLI, external transmission, quota fallback |
| [Multiple projects and handoffs](docs/projects.md) | All-projects view, guidance shared across projects, reusing deployments, improvement trends, handoff files, the MCP server |
| [Reference](docs/reference.md) | Commands, language, configuration, background service, signals, data handling, CI, limitations |
| [Design](docs/DESIGN.md) · [Roadmap](docs/ROADMAP.md) | Design notes and plans (Japanese) |

## Language

The CLI follows your system language: Japanese, otherwise English. Setup saves that choice for the project. Add `--lang en` to any command, choose English in the dashboard header, or set `language = "en"` under `[general]` in `.tsumugi/config.toml`. See [Display language](docs/reference.md#display-language).

## Do generated instructions help?

In [18 synthetic trials](docs/benchmarks.md), Codex and Claude Code followed the project rule in 3 of 6 trials without instructions and 6 of 6 with either manual or generated instructions. Each condition ran once per task and agent.

In a [separate replay of three upstream changes](docs/history-replay.md), Claude Code matched 6 of 14 AndroidX checks initially and 13 after two rounds of feedback. One permission annotation still differed. These are same-task code checks.

On an [unseen AndroidX change](docs/history-02.md), generated guidance interfered with removing an obsolete API. In a [follow-up on the same task](docs/validation-03.md), the agent removed it in 3/3 trials with a warning, up from 0/3 previously. One model, one known task, no build verification.

In a [24-trial comparison on three new changes](docs/history-04.md), Claude Code and Codex passed both structural checks under all four conditions. Pointing to conflicting lines showed no advantage over a generic reminder. Three Claude Code answers added Markdown fences.

[AndroidX and Simplenote, 24 further trials](docs/history-06.md) tested changes across files. Targeted warnings met every car check twice, compared with once for generic reminders. Neither domain met the predeclared improvement criterion. A follow-up review found the widget grader penalized equivalent-looking syntax. [history-07](docs/history-07.md) repeated those prompts in 36 new sessions. It scored them with an independently reviewed rubric that separates retirement from syntax. Guidance retired the car banner state 6/6, against 1/3 without it, and the two kinds of warning tied. All 9 widget answers retired the old substitution, but none used the requested `if`.

[Follow-up audits](docs/validation-03.md) checked all extracted names in under 30 seconds in 16 of 17 previous repositories and all five additional ones. One hit the name limit and reported the unchecked count. In a [blind labelling study](docs/stale-03.md), the check flagged 6 of 8 stale references in repositories used to develop it, and 6 of 7 matched findings were right. The five held-out repositories contained no stale reference, so accuracy on new repositories remains unmeasured.

Run `make evidence` to summarize the published checks ([history-01](docs/history-evidence.json), [history-02](docs/history-02-evidence.json)) or `make eval` for offline tests. [Live evaluations](evals/README.md) call external CLIs directly and consume quota. Contributors can resume from the [shared handoff](docs/evaluation-handoff.md).

An optional [local rehearsal](evals/README.md#保守者の確認負担を測る任意オフライン) compares showing a suggested edit immediately with opening it on demand. [Only 5 of 22 projects](docs/review-continuity.md#表示方法を比較できる件数) had examples for both groups. We have no maintainer timings yet.

## Contribute an example

[Share three sentences in any language](CONTRIBUTING.md). Give one rule, a task that should trigger a warning and a similar task that should stay quiet. Run `make pairs` locally without a model account. These examples caught two missed Japanese warnings.

[Our latest format experiment](docs/history-05.md) found 5/6 code-only responses with an early instruction and 6/6 with the same sentence at the end. One differing answer was too little to change defaults.

## Development

```bash
make test        # standard-library unittest, e.g. make test PY=python3.12
make demo
```

License: MIT
