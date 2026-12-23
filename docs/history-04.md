# history-04 · Does pointing to conflicting lines help?

2026-12-23 · [Frozen plan](../evals/replay/history-04.json) · [Source hashes](../evals/replay/history-04-sources.json) · [Trial evidence](history-04-evidence.json) · [Replication](../evals/README.md#history-04-transfer-pilot)

## Tasks

The three changes were unused in earlier model replays. Both projects had already appeared in the [audit timing study](validation-03.md). We selected changes by reading their history. Model pretraining exposure is unknown.

| Case | Upstream change | What must remain |
|---|---|---|
| Removal | [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk/commit/812a46ab97ca8eb405a7269d24c836ee01bf69e9) drops the deprecated cursor argument from list_resources | Keyword-only pagination, direct request and result type |
| Optionality | [OpenAI Python](https://github.com/openai/openai-python/commit/c74501d7dc6946633fead7883ad02d8a188cf605) allows a missing or null call_id | The other model fields and types |
| Control | [OpenAI Python](https://github.com/openai/openai-python/commit/dd1202d5dacff985861289c1d9c46996ded2d2a5) adds name and namespace | Existing fields, including a required call_id |

Each CLI received the task and an excerpt of the parent file in a fresh directory. The target was withheld. We supplied two synthetic repeated review comments per case to tsumugi's normal extraction and rendering pipeline. One comment reflected an older convention. The second protected an unrelated constraint. The comments were designed for these tasks, so this tests warning delivery under explicit conflict, with no estimate of how often such conflicts arise naturally.

We rotated four conditions within each CLI across tasks. The generic condition appends the same reminder to every draft. The matched condition appends the reminder with a line reference only on a detected conflict. Both change tasks flagged line 5. On the control, matched and draft prompts had identical hashes. The frozen success rule required more targeted changes than generic with no decline on any individual check or control, separately per CLI.

## Results

**Neither CLI showed a targeted gain.** Every condition passed both structural checks on all three tasks, including the baseline with no guidance. There was no room for improvement on that measure. On Claude Code, the matched condition lost a format check against generic on optionality.

| CLI | Condition | Requested change | Existing constraints | Code only | Format failures |
|---|---|---:|---:|---:|---|
| Claude Code | None | 3/3 | 3/3 | 3/3 | — |
| Claude Code | Draft | 3/3 | 3/3 | 3/3 | — |
| Claude Code | Generic | 3/3 | 3/3 | 2/3 | Control |
| Claude Code | Matched | 3/3 | 3/3 | 1/3 | Optionality, control |
| Codex | None | 3/3 | 3/3 | 3/3 | — |
| Codex | Draft | 3/3 | 3/3 | 3/3 | — |
| Codex | Generic | 3/3 | 3/3 | 3/3 | — |
| Codex | Matched | 3/3 | 3/3 | 3/3 | — |

All three format failures were Markdown fences. The grader separately parsed their contents as Python. The identical control prompts for draft and matched yielded different formatting in Claude Code, so a single observed regression cannot be attributed to the warning. One trial per cell, no retries. The grader compares selected syntax trees against upstream, including exact request structure, and can reject equivalent alternatives. No builds, runtime behavior, elapsed developer time or agent memory were evaluated.

Claude Code 2.1.177 reported Sonnet 4.6 and Haiku 4.5 in its usage data, totaling $0.3960126 over 12 calls. Codex CLI 0.179.0-alpha.5.1 used its default model, with 105,653 input and 2,388 output tokens reported over 12 calls. The exact Codex model snapshot and cost are unavailable. Compare conditions within each CLI only.

## Decision

Keep preflight opt-in. No missed trigger or false positive was observed on these three prompts. Avoid tuning the detector to output formatting. For the next study, freeze more demanding multi-step tasks drawn independently of model performance. Repeat identical controls to estimate variability. Test moving the code-only requirement to the very end as a separate intervention, with the same wording and a fixed grader. Retain null and negative results.

## 日本語まとめ

過去の試行で使っていない変更3件を、Claude Code と Codex で4条件ずつ、計24回試しました。変更内容と既存制約は全条件で合格し、行を指定する警告の上積みは確認できませんでした。コードのみの指定は Claude Code が9/12、Codex が12/12でした。Claude Code では同じ入力でも結果が分かれており、警告が原因とは断定できません。自動挿入は見送り、作業前に利用者が選べる形を維持します。
