---
name: run-tsumugi
description: Run, start, drive and screenshot tsumugi — its CLI (status, distill, handoff) and its local web dashboard — in an isolated sandbox with sample projects, or run its tests. Use when asked to launch the dashboard, check a dashboard/CLI change in the real app, take screenshots in Japanese or English, or reproduce Copilot quota fallback.
---

tsumugi is a Python CLI plus a local dashboard (stdlib HTTP server + static JS). Agents drive it in three steps:
`sandbox.sh` builds an isolated data/config home with two registered sample repos and generated proposals;
`dashboard.sh` starts the dashboard in the background; `browser.mjs` drives headless Chrome over the
DevTools protocol (commands on stdin) and saves screenshots. All paths are relative to the repo root.
Verified on macOS (darwin, Apple silicon) with Homebrew Python 3.12, Node 25 and Google Chrome.

## Prerequisites

- Python ≥ 3.10. The system `python3` here is 3.9 and fails (no `tomllib`, `X | None` errors) — use `python3.12`.
- Node ≥ 22 (built-in `WebSocket`), Google Chrome. Other browsers: set `CHROME=/path/to/chrome`.
- No `pip install` needed: everything runs from `src/` via `PYTHONPATH` (`tsumugi` is not on `PATH`).

## Sandbox (always do this first)

Never point a run at the user's real data: without the variables below, `ingest_all` reads the real
`~/.claude`, `~/.codex`, `~/.copilot` logs and writes to `~/.local/share/tsumugi`.

```bash
SB=/path/to/an/empty/dir      # e.g. under the session scratchpad
.claude/skills/run-tsumugi/sandbox.sh "$SB"
. "$SB/env.sh"                # sets TSUMUGI_HOME, TSUMUGI_CONFIG_HOME, COPILOT_HOME, CLAUDE_CONFIG_DIR, CODEX_HOME, PYTHONPATH, PY, SB
```

It prints `status --all-projects`. Expected: `media-player` · `規則ベース 11 件`, and `web-console` ·
`Copilot CLI 1 件 · 規則ベース 10 件 · Copilot 月間利用枠超過でシグナル 10 件を規則ベースで処理`.
web-console uses a fake Copilot CLI (`$SB/bin/copilot`): the first request succeeds, the rest report
the monthly quota. `rm "$SB/bin/count"` before another `distill` to reset it.

## Run (agent path): dashboard

```bash
.claude/skills/run-tsumugi/dashboard.sh start all --all-projects          # -> "dashboard all on port N"
.claude/skills/run-tsumugi/dashboard.sh start web --repo "$SB/web-console"
node .claude/skills/run-tsumugi/browser.mjs "$SB/shots" <<EOF
open $SB/dash-all.log
wait-text #projects 直近の提案生成
text #projects
classes #projects small.hint
shot home-ja
select #language en
wait-text #projects Last proposal generation
shot home-en
click-text #projects>button.row web-console
wait-text #warnings Last proposal generation
text #warnings
classes #warnings>p
shot project-en
open $SB/dash-web.log
wait-text #warnings 直近の提案生成
shot single-ja
errors
EOF
.claude/skills/run-tsumugi/dashboard.sh stop all
.claude/skills/run-tsumugi/dashboard.sh stop web
```

Screenshots land in `$SB/shots/<name>.png` (full page) — open them and look. The driver exits 1 on the
first failed command and prints what the element showed instead.

| command | what it does |
|---|---|
| `open <log>` | navigate to the URL (with token) from a `dashboard.sh` log; prints it with the token masked |
| `nav <url>` | navigate |
| `wait-text <sel> <text>` | wait ≤10 s until the element is visible and its text contains `<text>` |
| `click-text <sel> <text>` | click the first `<sel>` whose text contains `<text>` |
| `select <sel> <value>` | set a `<select>` and fire `change` (`select #language en` switches language) |
| `text <sel>` / `classes <sel>` | print visible text / class names of all matches |
| `eval <js>` | print a JS expression's value |
| `shot <name>` / `errors` | screenshot; print console errors (fails if any) |
| `viewport <W>x<H>` | resize the page (default 1400x1000); `viewport 760x1000` shows the one-column layout |
| `dialogs accept\|dismiss` | how to answer `confirm()`/`alert()` (default accept); each dialog is printed in full, lines joined by ` / ` |

Useful selectors: `#projects`, `#projects>button.row` (project rows), `#home-today`, `#home-today>ol>li>button`
(today's improvements and their Review buttons), `#home-common` (guidance shared across projects) (home); `#summary`, `#warnings`, `#metrics`, `#today-content`
(the default tab), `#list`, `#detail`, `#detail .evaluation` (pre-evaluation; class `low`/`check`/`ok`),
`#detail>.actions>button` (approve), `[data-tab=history]`, `#handoff-work` (recent work in the handoff tab), `#diagnostics-content table.agents` (per-agent rates),
`nav>button` (project page).

## Run (agent path): CLI

With `env.sh` sourced, from the repo root:

```bash
$PY -m tsumugi status --repo "$SB/web-console"
$PY -m tsumugi status --lang en --all-projects
$PY -m tsumugi status --all-projects --json
$PY -m tsumugi today --repo "$SB/media-player"                           # what the dashboard opens on
$PY -m tsumugi common                                                     # rules/proposals both sample repos share
$PY -m tsumugi agents --all-projects                                       # per-agent rates (Copilot only until claude-sessions.py)
printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' \
  '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"get_common_mistakes","arguments":{"project":"web-console"}}}' \
  | $PY -m tsumugi mcp                                                      # read-only MCP server: one JSON-RPC response per line
$PY -m tsumugi handoff --lang en --repo "$SB/web-console" --stdout      # includes "Recent work" from the sample sessions
rm -f "$SB/bin/count"; $PY -m tsumugi distill --repo "$SB/web-console"     # rerun with the fake Copilot CLI
$PY -m tsumugi distill --engine heuristic --repo "$SB/media-player"        # rules only
$PY -m tsumugi show p-84a7e35c --repo "$SB/media-player"                 # pre-evaluation, evidence, diff
```

The sample sessions are all Copilot, so every pre-evaluation reaches its agents. To see
"⚠ Only Copilot reads the output", add Claude Code logs (written under the sandbox's `$CLAUDE_CONFIG_DIR` only):

```bash
$PY .claude/skills/run-tsumugi/claude-sessions.py "$SB/media-player"      # 3 sessions with one correction
$PY -m tsumugi import --claude-code --repo "$SB/media-player"
$PY -m tsumugi distill --engine heuristic --repo "$SB/media-player"
$PY -m tsumugi show p-b9edc035 --repo "$SB/media-player"                 # 要検討 · 記録のあるエージェントは出力先を読まない
printf '[outputs]\nagents = ["claude", "codex"]\n' > "$SB/media-player/.tsumugi/config.toml"
$PY -m tsumugi show p-b9edc035 --repo "$SB/media-player"                 # now .claude/rules/… and an AGENTS.md block
```

To try appending to `AGENTS.md`, commit one first (`git -C "$SB/media-player" add AGENTS.md && git … commit`), start
the dashboard with `--allow-write`, approve and write the proposal, then undo it from the history tab
(`click-text button 適用を取り消す`): `git -C "$SB/media-player" status --short` shows `AGENTS.md` unchanged again.

## Direct invocation

For changes to internals (store, pipeline, service), call them with the sandbox env loaded:

```bash
$PY -c "
from tsumugi.store import Store
from tsumugi.service import ReadService
from pathlib import Path
s = Store(); print(s.last_generation('$SB/web-console')); s.close()
print(ReadService(Path('$SB/web-console')).overview()['health'])"
```

## Run (human path)

`$PY -m tsumugi dashboard --all-projects` opens the default browser and blocks until Ctrl+C. Useless headless.

## Test

```bash
make test PY=python3.12      # Ran 252 tests ... OK (about 20-30 s; prints a lot of CLI output)
```

## Gotchas

- **`tsumugi mcp` owns stdout.** Anything else printed there breaks the protocol; debug output goes to stderr.

- **The dashboard URL is a secret.** `http://127.0.0.1:PORT/#TOKEN` — the token is the bearer for `/api/*`.
  `dashboard.sh` keeps it in `$SB/dash-<name>.log`, `browser.mjs open` masks it. Don't echo the log.
- **`--port 0` is the default**, so the port changes every start; read it from the log (`dashboard.sh` does).
- **Language switch re-renders by hiding first.** `refresh()` hides `#home`/`#project`, then re-renders.
  A hidden element's `innerText` is its flat `textContent` (old language, no line breaks), so wait on
  *visible* text — `wait-text` does — never sleep and read.
- **Write actions need `--allow-write` and answer a `confirm()`.** Start with `dashboard.sh start w --repo "$SB/media-player" --allow-write`.
  The driver accepts dialogs; `dialogs dismiss` first to check that cancelling changes nothing.
- **A hidden tab reads as empty.** The project page opens on the Today tab, and switching language keeps
  the current tab. Before `wait-text` on another tab's content, `click-text nav>button <tab name>`.
- **`open` on the page you are already on does not reload it.** The URL differs only after `#`, so the page
  keeps its current tab (e.g. the one a Review button switched to). Go back with `click-text nav>button 今日の改善`.
- **The language choice is per dashboard.** It is kept per origin, and each `dashboard.sh start` gets a new
  port, so a second dashboard opens in Japanese even after `select #language en` on the first.
- **A fresh sandbox has no deployments**, so Today shows no "recent results" or upkeep slot. Accept and
  apply a proposal, move its `deployments.ts` back about 10 days, and add events on both sides to see them.
- **`common` reads the sandbox's agent homes.** User-level files come from `$CLAUDE_CONFIG_DIR`, `$CODEX_HOME` and
  `$COPILOT_HOME` (all inside `$SB` after `. "$SB/env.sh"`). Write e.g. `$SB/copilot/copilot-instructions.md` to see
  the "already at user level" items; without `env.sh` it would read your real `~/.claude/CLAUDE.md`.
- **`#message` keeps the previous action's "完了".** After an action, wait for its own title, e.g.
  `wait-text #message 却下・保留を取り消す · 完了`, not just `完了`, or you read the screen before the refresh.
- **Never put backticks or `$(…)` in the browser heredoc.** It is unquoted so that `$SB` expands, so the shell runs
  them: ``click-text #home-today>ol>li `git push` `` ran a real `git push` before the driver saw the line. Match on
  text without backticks (`click-text #home-today>ol>li git push`), or use a quoted `<<'EOF'` with literal paths.
- **Selectors for `wait-text`/`click-text`/`select` must not contain spaces** (the text follows the
  selector). Use `>`: `#projects>button.row`. `text`/`classes` accept spaces.
- **Identical session ids are dropped as duplicates across repos.** Feeding `tsumugi.demo.sample_payloads`
  into two repos unchanged gives the second repo almost no events (1 signal). `sandbox.sh` prefixes ids.
- **Copilot CLI can only be enabled by the global config** (`$TSUMUGI_CONFIG_HOME/config.toml`:
  `kind = "copilot-cli"`, `allow_external = true`, `copilot_binary`). A repo's `.tsumugi/config.toml` cannot
  grant it or choose the binary. Quota is detected by `you have exceeded your monthly quota` in the output.
- **macOS `/var`, `/tmp` are symlinks.** Registered repo paths must be resolved (`pwd -P`), or captured events
  don't match the registry. `sandbox.sh` resolves `$SB`.
- **`.hint` overrides `.warn`'s colour** in `style.css` (later rule, same specificity); `.hint.warn` exists for that.

## Troubleshooting

- **`… を読むには Python 3.11+ か tomli が必要です` / `unsupported operand type(s) for |`**: ran with Python 3.9.
  Use `python3.12` (`PY=python3.12`).
- **`sandbox.sh: … is not empty`**: it refuses to reuse a directory. Pick a new one.
- **`wait-text` times out showing the old language**: the re-render had not finished or failed; check `errors`
  and the server log `$SB/dash-<name>.log`.
