# History experiments · 履歴を使う実験の記録

[Evaluation handoff](evaluation-handoff.md) · [Short handoff](handoff.md) · [Replay procedure](../evals/replay/README.md)

Moved from the evaluation handoff on 2027-01-02, unchanged. Current results and open work are in the handoff.

## history-06 と history-07 のまとめ

[history-06](history-06.md) は24試行完了。history-07 の採点基準の案（[説明とレビュー記録](history-07-rubric.md)）は、モデルの回答を見ていないサブエージェントの独立レビューで「変更すれば承認」となりました。指摘を反映し、期待値つきの例は38件になりました。形式、撤回、移行、タイトル、指定の if 文、動作を別々に判定し、動作は許可した Java の文だけを Python で評価します。「判定不能」の数え方・主な成功の条件・凍結の範囲は推奨案で確定し、history-06 と同じプロンプトと設定で3回繰り返す計画を凍結しました（[history-07.json](../evals/replay/history-07.json)）。凍結の対象のファイル（採点基準の文書と `preflight.py` を含む）はこの実験のために変えないでください。36回を実行し、[結果](history-07.md)を公開しました。両分野とも改善の条件は満たさず、行指定の警告と汎用の注意文は同点でした。ウィジェットでは9回答すべてが古い置換を撤回した一方、指定の if 文は0/9で、新しい採点基準はこの違いを撤回の失敗と区別できました。元の点数は維持し、採点修正とモデル性能の向上を区別します。

## Completed experiment · history-07

1. Done. history-06, `checks06.py` and the supplementary review are unchanged; a test compares the grader with its frozen digest. [20 fixtures](../evals/replay/history-07-fixtures.json) include a valid if, equivalent ternaries, a retained replacement, a missing and a swapped receiver and contradictory duplicate labels. They come from the task contract and the upstream target and were written without reading any history-06 answer.
2. Done. [`checks07.py`](../evals/replay/checks07.py) scores validity (leading, fences, labels, unambiguous, nonempty), retirement, migration, title, syntax and behaviour separately, as True, False or None. Ambiguous duplicates yield None for every code check. Behaviour models four recognised forms in Python against repeated title text, a title-only note, consecutive blank lines and the title inside the body. Targeted mutations fail only the matching fixtures.
3. Done. A subagent without access to model answers or their derived records reviewed the draft and approved it with changes. The findings were: comment-only and prose-tailed fragments passed validity; `replaceFirst` passed retirement; likely equivalent forms scored None; and the receiver fixtures were wrong. Each change has a fixture, and the [rubric](history-07-rubric.md#review) records each disposition. The one deviation is an unrelated `replace`: `retired` is None, and a CR example decides `behaviour` as False.
4. Done. The maintainer accepted the recommended outcome on 2026-12-23 ([decided before freezing](history-07-rubric.md#decided-before-freezing)). A response passes when every primary check is True, and None counts as not passed. A reviewer resolves None checks blind to the arm, as a secondary measure. Syntax and validity are reported separately, and invalid responses are scored. [history07.py](../evals/replay/history07.py) reuses history-06's prompts, model and settings unchanged and adds three repeats. It freezes the digests of the grader, fixtures, rubric, the history-06 grader and inputs, and the prompt builders. `make eval` runs it offline with a fake model, including the blind export.
5. Done. The maintainer approved three repeats, and [history-07.json](../evals/replay/history-07.json) was frozen on 2026-12-23. It holds the digests of the rubric document, the grader, the fixtures, the history-06 grader, inputs, pins and plan, and the prompt builders, including tsumugi's `preflight.py`. Do not edit those files for this study. A live run must use the freezing revision, or the runner stops. `make eval` compares only the evaluation-owned digests, so tsumugi can keep changing.
6. Done ([results](history-07.md)). Run rubric07 at 5682c23 completed all 36 sessions for $1.58, with no retries. No check scored None, so the blind export was empty. Neither domain improved. The new rubric separated the ignored `if` request from retirement in all 9 widget answers. The evidence is published without answers and verified by `make evidence`.
7. Open. The model ignored an explicit syntax request in every arm. If that matters, design a held-out task in which syntax is the only change, before any inference. Matched warnings have not beaten the generic reminder in history-04, -06 or -07, so keep warnings opt-in.

## Completed design · history-06

[Candidates](history-06-candidates.md) · [Independent review, controls and results](history-06.md) · [Replication](../evals/README.md#history-06-domains)

1. Invite [community pairs](../CONTRIBUTING.md) in any language. Review expected outcomes before running the detector, count misses and false alarms separately, and retain negative controls. Keep development examples separate from held-out cases.
2. Select changes across automotive and at least one other domain before any inference. Record parent, target, a superseded rule and two constraints to keep. Include a no-conflict task per domain. Have an independent reviewer check the rubric without seeing model output.
3. Freeze prompts, repeats, costs and scoring. Compare generic versus matched reminders on the same inputs. Include the no-guidance baseline. Report every task and model separately. Confirm quota before live work.

## Completed experiment · history-05

1. Reproduce the Markdown fence failure offline. Preserve the history-04 rubric and exact control prompt hashes. The same Claude control input passed once and failed once.
2. Pre-register repeated trials comparing only the placement of the existing code-only instruction. Keep model, task, guidance and excerpts fixed. Report format and structural outcomes separately. Confirm quota before inference.
3. Keep conflict detection opt-in. For a separate transfer test, sample multi-step changes before seeing baseline scores. Do not discard tasks on which all arms pass.

## Completed design · history-04

1. Add an offline adapter test for each CLI. Freeze unseen removal, optionality and unrelated tasks across at least two projects. Record parent and target SHAs, prompts, model settings, budgets and scoring before inference. Keep the target hidden from agents.
2. Rotate four conditions within each model and task. Use no guidance, generated guidance alone, guidance with the generic reminder always present, and guidance with the reminder and matched lines only on a hit. Keep the reminder wording identical. Score output format separately.
3. Report each model and task separately. Require improvement over the generic reminder on a targeted check with no regression on unrelated constraints or controls before claiming an advantage. If tied, inspect missed conflicts and false positives, reproduce one offline and test a single change on a new sample. Preserve all previous evidence.

## Previous experiment · history-02

1. Done. [da8af548](https://github.com/androidx/androidx/commit/da8af5481048e3dbfacea013bc0e5a2391609e9d) makes MEDIA_PLAYBACK a row action. It keeps the permission and the icon and title limits from history-01's reviews and drops two other parts of them: the builder factory and the required click listener. It tests transfer and stale guidance at once. [b3f98a57](https://github.com/androidx/androidx/commit/b3f98a57c3a193f8a0b6677be180511c9085f6e5) fixes equals and hashCode, which the guidance does not cover. Task, spans, revisions, hashes, model, budget, schedule and grader digest are in [history-02.json](../evals/replay/history-02.json).
2. Done. The guidance is read from the published history-01 record, so a newer renderer cannot change it. Conditions are none, the five review comments as written and the tsumugi draft sent in history-01. Each trial runs every condition once in a rotated order. `heldout.py` rebuilds the plan before a run or a report and stops on any difference. `make eval` covers the graders, schedule, frozen inputs and a run and report with a fake model.
3. Done for heldout02 ([results](history-02.md)). Score API usage and permission annotations separately. Keep negative controls where no instruction should be generated. Record failures, missing evidence and model changes. Do not pool different models. Stop on budget exhaustion, an invalid reference or a regression.
4. If a mismatch persists, check the grader, missing context and generated rule separately. Change production code only after reproducing a tsumugi failure with an offline test. Rerun the frozen cases and a new held-out change. Never rewrite earlier results to match a new grader.
5. Store raw responses under ignored `evals/results/`. Publish a new reviewed summary with per-trial checks, input and output digests, upstream links, limitations and costs. Update this file, the [roadmap](ROADMAP.md) and both READMEs in the same change. Record the Git revision for the runner and the grader digest.
