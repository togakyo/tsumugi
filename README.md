# tsumugi

**English** | [日本語](README.ja.md)

[Pilot results](docs/benchmarks.md) · [Git history replay](docs/history-replay.md) · [Unseen change](docs/history-02.md) · [Stale rules](docs/stale-01.md) · [Agent handoff](docs/evaluation-handoff.md) · [Roadmap](docs/ROADMAP.md)

tsumugi watches how you work with coding agents (Claude Code, GitHub Copilot, Codex) on your own machine. It turns repeated corrections, requests and failures into drafts you review: instruction files, skills, hooks, CI workflows and a harness design report.

| When you keep… | tsumugi drafts |
|---|---|
| giving the same correction | an instruction file (`.github/instructions/`; for Claude Code `.claude/rules/`, for Codex a block in `AGENTS.md`) |
| making the same request | a skill (`.github/skills/`; for Claude Code `.claude/skills/`, for Codex `.agents/skills/`) |
| fixing the same failing command | a "use B instead of A" instruction |
| asking for the formatter | a hook |
| watching the agent run builds and tests by hand | a CI workflow |

Permission waits, missed verification, context pressure and leaked secrets become findings in the harness design report.

Choose which agents instruction files and skills are written for with `[outputs] agents` (default `["copilot"]`; see [Where files go](docs/review.md#where-files-go)).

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
tsumugi setup                 # choose Claude Code, Copilot or both; shows the changes first
tsumugi doctor                # after working with your agent: are events arriving?
tsumugi run                   # analyze and draft proposals
tsumugi today                 # what to look at first: the last 7 days, up to three actions, recent results
tsumugi dashboard             # review in the browser (read-only), or use tsumugi list / show
tsumugi accept <ID> --revision <SHA256>
tsumugi apply --id <ID> --mode write    # create the new files
tsumugi undo <deployment-ID>            # take them back
tsumugi audit                 # check your existing rules for duplicates, stale references, removed code and length
tsumugi common                # rules and proposals your projects share, for your user-level instructions
tsumugi agents                # how work with Claude Code, Codex and Copilot differs, with counts
tsumugi mcp --show-config     # let agents ask tsumugi while they work (read-only MCP server)
```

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

The CLI, dashboard and generated content default to Japanese. Add `--lang en` to any command, choose English in the dashboard header, or set `language = "en"` under `[general]` in `.tsumugi/config.toml`. See [Display language](docs/reference.md#display-language).

## Do generated instructions help?

In [18 synthetic trials](docs/benchmarks.md), Codex and Claude Code followed the project rule in 3 of 6 trials without instructions and 6 of 6 with either manual or generated instructions. Each condition ran once per task and agent.

In a [separate replay of three upstream changes](docs/history-replay.md), Claude Code matched 6 of 14 AndroidX checks initially and 13 after two rounds of feedback. One permission annotation still differed. These are same-task code checks.

On an [unseen AndroidX change](docs/history-02.md), the same guidance added nothing where it was right: the baseline already passed those checks. It caused regressions where upstream had withdrawn the convention. Every guided trial kept a builder factory the task said to replace. Without guidance, two of three trials removed it. An unrelated control was unaffected. Three trials per condition, one model. `tsumugi audit` now flags a rule once the code it names is gone: replayed offline on the same AndroidX history, it flags the factory rule from the removing commit on and nothing else. It cannot warn during the change that withdraws the code, and it misses withdrawn conventions that name no code. On [17 public repositories it was not designed on](docs/stale-01.md), 9 of its 11 findings were really stale, and it flagged 5 of 11 stale references before maintainers fixed them. In 3 repositories its name lookup timed out and it reported nothing, which is the next fix.

Run `make evidence` to summarize the published checks ([history-01](docs/history-evidence.json), [history-02](docs/history-02-evidence.json)) or `make eval` for offline tests. [Live evaluations](evals/README.md) call external CLIs directly and consume quota. Contributors can resume from the [shared handoff](docs/evaluation-handoff.md).

## Development

```bash
make test        # standard-library unittest, e.g. make test PY=python3.12
make demo
```

License: MIT
