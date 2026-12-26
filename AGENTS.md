# Working on tsumugi

Start with the [short handoff](docs/handoff.md): current state, next tasks, limits and how to finish. Update it when you stop.

For changes to evaluations or proposal quality, also read the [evaluation handoff](docs/evaluation-handoff.md). It records the active question, evidence, next experiment and stop conditions for all coding agents.

Run `make test` and `make eval` from the repository root. `make` picks a Python 3.10+; set `PY=python3.12` to choose one. Live evaluations use external services and consume quota. Check the requested scope and budget before starting one. Keep raw trials, private logs and credentials out of Git.
