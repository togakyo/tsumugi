# LLM engines

[← tsumugi](../README.md) · **English** | [日本語](engines.ja.md)

Proposal text comes from rules (the default), an OpenAI-compatible API (such as a local LLM), Copilot CLI or VS Code chat. Signals the LLM fails on get a rule-based draft.

It is built for small models: counting, clustering and candidate selection are rule-based, and the LLM gets one small question per signal. If its JSON breaks, tsumugi falls back to the rule-based draft.

## A. Finish in VS Code chat (no setup)

Keep a local model (Ollama, Foundry Local, the built-in on-device model and so on) selected in VS Code's model picker. This also works for models without an external API.

```bash
tsumugi distill --engine vscode    # creates .tsumugi/digest.md
# Run /tsumugi-distill in VS Code chat → creates .tsumugi/proposals.json
tsumugi apply                      # creates drafts and the report
```

## B. OpenAI-compatible API (local LLMs, for automation)

`.tsumugi/config.toml`:

```toml
[engine]
kind = "openai"
base_url = "http://localhost:11434/v1"   # Ollama. LM Studio: http://localhost:1234/v1
model = "qwen2.5-coder:7b"               # a name from `ollama list`
```

Check the connection with `tsumugi status`. With `kind = "auto"`, the model is used if `model` is set and it answers; otherwise tsumugi continues with rules.

Try it on the sample data first: `tsumugi demo --engine openai --model qwen2.5-coder:7b`.

## C. Copilot CLI

> **Sending data to external LLMs is disabled by default.** To use `copilot-cli` or a non-loopback OpenAI-compatible API, set `[engine] allow_external = true` with the matching `kind` and `base_url` in your user-managed global configuration (`~/.config/tsumugi/config.toml`, or `$TSUMUGI_CONFIG_HOME/config.toml`). Make the repository's `kind` and `base_url` match, or remove them. A repository configuration cannot allow external transmission or choose `copilot_binary` or `api_key_env`. For the manual VS Code handoff, check the transmission settings of the model you select.

```toml
# global configuration
[engine]
kind = "copilot-cli"
allow_external = true
# copilot_model = "…"   # defaults to Copilot CLI's own default
```

If Copilot CLI reports that the monthly quota is exhausted, tsumugi stops sending requests and uses rules for the remaining signals. It remembers this until the allowance resets (the first day of the next month, 00:00 UTC), so later cycles, including the daemon's, do not ask Copilot until then; earlier answers are still reused. `distill` and `run` warn with the number of affected signals and the date. To retry sooner, for example after raising your budget, run `tsumugi distill --force`; a successful request lifts the pause. The source of new proposals is shown as `heuristic` (rules), `copilot-cli` or both; check each proposal's source in the report.

The latest generation, including cycles run by the daemon, is summarized in `tsumugi status`, `status --all-projects`, the dashboard and handoff files: new proposals by source, and signals that fell back to rules because of the quota or LLM errors. A cycle that generated nothing because every signal was suppressed keeps the previous summary.

## Reusing answers and limiting requests

An LLM answer is reused while its signal stays the same. Growing counts, new sessions or newly collected excerpts alone do not trigger a new request; a change in the signal's wording, examples or target files, in your existing instructions and skills, in the language, or in the engine does. `distill`, `run` and the daemon log report it, for example `LLM requests 2 · reused 18 · changed 1 · new 1`.

```toml
[engine]
cache_days = 30     # reuse an answer for up to 30 days; 0 disables reuse and deletes saved answers
max_requests = 0    # requests per cycle; 0 means no limit
```

With `max_requests`, signals beyond the limit get rule-based drafts in this cycle and are asked first in later cycles, since the others are reused. `--force` on `distill` or `run` asks again for every signal; if a request fails for an unchanged signal, its earlier answer is kept instead of falling back to rules. Answers are stored in the local SQLite database with the other data.
