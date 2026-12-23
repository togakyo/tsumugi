# history-05 · Where to put a format instruction

[Plan](../evals/replay/history-05.json) · [Trial records](history-05-evidence.json) · [Previous control](history-04.md) · [Run instructions](../evals/README.md#history-05-placement)

On the same [OpenAI Python change](https://github.com/openai/openai-python/commit/dd1202d5dacff985861289c1d9c46996ded2d2a5), two Claude Code sessions in history-04 received identical inputs. Only one used Markdown fences. We rescored both private answers offline, then froze 12 fresh sessions. The two earlier answers are excluded.

We moved only “Output code only, without markdown.” from immediately after the task to the end of the prompt. The tool restriction stayed near the task. The original prompt digest matches the previous draft and matched control. We alternated the order within adjacent pairs. Each position came first three times.

| Position | Code only | Requested fields | Other constraints |
|---|---:|---:|---:|
| After task | 5/6 | 6/6 | 6/6 |
| At end | 6/6 | 6/6 | 6/6 |

Pairs 1, 3, 4, 5 and 6 passed both ways. In pair 2, trial 4 added a Markdown fence after receiving the early instruction. The last position met the predeclared criterion by one answer. With only one differing pair on one known task, keep the default unchanged. Neither placement establishes general reliability. We compared syntax trees without executing code.

Claude Code 2.1.177 requested Sonnet 4.6. Usage also listed Haiku 4.5. Total reported cost was $0.3924076 for 12 sessions with a $0.30 limit and 180-second timeout each. The [grader](../evals/replay/history04.py) is unchanged from revision `1108874`. The plan records its digest and the runner digest. Rechecking the saved answers produced the same public records.

## Separate offline check · Japanese spacing

The six [synthetic pairs](../evals/preflight-pairs.json) contain six expected warnings and six quiet controls. At `1108874`, four warnings fired and both `ja-spaces` and `ja-spaced-optional` were missed. After allowing whitespace around Japanese particles, all six fired. All six controls stayed quiet on both versions. Run `make pairs` to test the current detector. These authored regressions do not estimate real-world precision.

## 日本語まとめ

同じ課題で「コードのみ」の指定を依頼直後から末尾へ移すと、形式の合格数は5/6から6/6になりました。差は1件で、既定の設定は維持します。別のオフライン検査では、日本語の空白による見逃しを2件修正しました。警告する例としない例は各6件すべて想定どおりです。[参加方法](../CONTRIBUTING.md#検出例を送る)
