# When a task changes the rules · 仕様変更と古い指示

2026-12-23 · [Handoff](evaluation-handoff.md) · [CLI](review.md) · [日本語の使い方](review.ja.md)

## history-03 · Can a warning recover a known failure?

[history-02](history-02.md) exposed a failure on AndroidX [da8af548](https://github.com/androidx/androidx/commit/da8af5481048e3dbfacea013bc0e5a2391609e9d). An instruction to keep a factory was still plausible in the parent revision. The task itself superseded it. Looking for code that has already disappeared cannot catch that conflict in time.

We kept the task, parent excerpt, five generated instructions and seven structural checks fixed. The local detector flagged lines 5 and 45 for retirement and line 15 for a requirement becoming optional. The runner appended the line numbers and English advice, including a reminder about superseded APIs and preserving unrelated constraints. It called Claude Code three times with Sonnet 4.6, tools disabled, a 240 s timeout and a $0.30 limit per trial. The three reported costs totaled $0.2211. The unrelated equality task produced an identical prompt hash and was skipped.

| Condition | Removed obsolete factory | Made listener optional | All structural checks passed / attempted |
|---|---:|---:|---:|
| No instructions, historical | 2/3 | 3/3 | 20/21 |
| Review comments, historical | 0/3 | 0/3 | 15/21 |
| Generated instructions, historical | 0/3 | 3/3 | 18/21 |
| Generated instructions + warning, new | 3/3 | 3/3 | 21/21 |

All seven counts met or exceeded the historical no-instruction baseline. The first new answer also included prose despite a code-only request. Only two of three followed that output requirement. It was outside the frozen rubric. We did not build or run the Java code. These are repeated checks on one known task, with historical comparisons. The advice itself could explain the gain. Neither the detector's general usefulness nor an advantage over a generic reminder has been established.

[Plan](../evals/replay/history-03.json) · [Trials and checks](history-03-evidence.json) · [Previous counts](history-02-evidence.json) · [Replay amendment](../evals/replay/history-03-replay.json). After scoring, a regression test exposed a false match between oldFactory and newFactory. The replay accepts the recorded fix only when the flagged lines, request hashes and remaining plan still match. Offline rescoring reproduced the public JSON byte for byte.

## Audit coverage and elapsed time

[stale-01](stale-01.md) observed three silent name lookup timeouts. We replaced repeated searches with a single working-tree pass, included long instruction lines and exposed incomplete name checks. We measured the full audit once per clean pinned checkout. The 30 s threshold refers to elapsed audit time, distinct from the previous internal lookup timeout.

| Same 17 revisions | Median | Maximum | Sum | At least 30 s |
|---|---:|---:|---:|---:|
| Historical | 1.160 s | 30.430 s | 144.860 s | 4 |
| Follow-up | 0.878 s | 10.051 s | 38.526 s | 0 |

[Per-revision timings](audit-timing.json) include one partial result. In msrbuilds/elementor-mcp the 200-name limit left 2,694 of 2,894 unchecked. The other 16 finished all extracted names under 30 s. Cache state and system load were uncontrolled. We did not relabel findings or recompute precision.

For **stale-02** we [pinned five additional revisions](../evals/stale/stale-02.json) before fetching. The runner read files and Git history without running project scripts. All five met the coverage and time target. Across Claude Code, OpenAI Python and Node, MCP Python SDK and GitHub CLI, 132/132 extracted names were checked. The slowest audit took 7.158 s. [Results](stale-02-evidence.json) exclude fetching. Zero findings leaves precision undefined. There are no independent labels for missed references.

## 日本語まとめ

AndroidX で過去の指示を守ると旧 API が残る事例を再検証しました。矛盾候補の行と注意文を加えると、旧 API の削除は以前の 0/3 から 3/3 になりました。構造上の判定は 21/21、コードだけを返したのは 2/3 です。既知の一課題で、ビルドと動作は未確認です。次は未使用の課題で、常に同じ注意文を出す場合とも比較します。

同じ17件で監査時間の中央値は 1.160 秒から 0.878 秒になりました。1件は上限に達し、未検査の名前が2,694件残りました。追加5件では全候補を照合できました。指摘は0件で、精度や見逃しの改善は未確認です。

## Reproduction

Run `make evidence` and `make eval` offline. The former validates public counts and pinned samples. Original responses stay private. See [evaluation commands](../evals/README.md#follow-up-runs) for source downloads, live trials and local rescoring.
