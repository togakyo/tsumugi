# Evaluation handoff · 改善サイクルの引き継ぎ

[English README](../README.md) · [日本語 README](../README.ja.md) · [Roadmap](ROADMAP.md) · [Replay procedure](../evals/replay/README.md)

Claude Code, Codex and other maintainers share this file. Keep the current state here and link to immutable reports. A new checkout needs no private chat history.

## Current state · 2026-12-24

**Question.** Can a grader distinguish failure to retire a convention from a syntax preference or a malformed response?

| Run | Observed | What remains open |
|---|---|---|
| [Synthetic pilot](benchmarks.md) | Codex and Claude Code completed 18 trials. Rule compliance was 3/6 with no file, 6/6 with a manual file and 6/6 with a generated file. | One trial per cell. No estimate of time saved. |
| [history-01](history-replay.md) · [Evidence](history-evidence.json) | Claude Code, 12 trials. AndroidX 6 → 11 → 13 of 14 structural checks. CPython 8 → 10 of 10. Django 10/10 at baseline. | One AndroidX permission mismatch. Same-task coaching only. No build or behavioral test. |
| [history-02](history-02.md) · [Evidence](history-02-evidence.json) | Claude Code, 18 trials on two unseen AndroidX changes. Guidance matched the baseline where it was right (3/3) and regressed where upstream withdrew the convention: factory kept 6/6 with guidance, 1/3 without. The raw comments kept a required listener 3/3; the tsumugi draft 0/3. Control unchanged. | One model, three trials per cell, structural checks only. Grader v2 after review; v1 kept. |
| Stale-name check · offline | `tsumugi audit` now flags a rule once the code it names leaves the files. Replayed on the pinned AndroidX history (`evals/test_stale.py`): the factory rule is flagged from da8af548 on, and nothing else is. Two private projects: 51 names checked, no finding, under 1 s. | No held-out evaluation yet. Misses withdrawn conventions that name no code, such as the required listener. Cannot warn during the change that withdraws the code. |
| [stale-01](stale-01.md) · [Evidence](stale-01-evidence.json) | 17 unseen public repositories, no model. Flagged rules were stale 9 of 11 times; the 2 false alarms were single backticked words (a branch name, `sed`). 5 of 11 stale references that maintainers later fixed were flagged before the fix. Misses: directory maps in code blocks (3), lines over 500 characters (2), and one lookup timeout. In 3 of 17 repositories the name lookup hit its 30 s limit and reported nothing. | One labeller who saw the detector output. Not a random sample. Q2 counts only references maintainers fixed. |
| [history-03](validation-03.md) | Known AndroidX task, 3 new Claude Code trials. Factory removal 0/3 → 3/3, structural checks 18/21 → 21/21. | Historical baseline. Only 2/3 code-only answers. |
| [stale-02](validation-03.md) | Complete name checks under 30 s in 16/17 previous and 5/5 additional repositories. | One partial result. No new precision estimate. |
| [history-04](history-04.md) | 24 trials. Both structural checks passed in all cells. Code-only 9/12 Claude Code and 12/12 Codex. | No advantage over generic. Claude lost one optionality format check relative to generic. |
| [history-05](history-05.md) | Claude Code, 12 trials. Code only 5/6 early and 6/6 last. Structural checks passed throughout. | Only one discordant pair. Keep defaults. |
| [history-06](history-06.md) | Independent contract review and 24 Claude Code trials. Car structure tied at 2/2. Widget structure 1/2 generic and 0/2 matched. | All widget answers used the helper. Five used ternaries despite the requested if. A car answer duplicated a section. |
| [history-07](history-07.md) · [Evidence](history-07-evidence.json) · [Rubric](history-07-rubric.md) | 36 Claude Code sessions with history-06's prompts, scored with the reviewed rubric. Car primary passes 1/3 none, 3/3 generic, 3/3 matched. Widget 3/3 in every arm, but the requested `if` 0/9; the history-06 grader failed all 9. All responses valid, no None. No advantage in either domain. | One model, three repeats, text checks only. The blind review was not exercised. Rubric authors had seen history-06's aggregate form counts. |
| [stale-03](stale-03.md) · [Evidence](stale-03-evidence.json) | 56 candidates labelled blind to per-item detector output, no model under test. Development: 6 of 8 stale references flagged, 6 of 7 matched findings right. Held-out: 0 of 11 candidates stale and no finding, so no estimate. Misses: a code block and a hyphenated name. False alarm: an external library macro. | One labeller (Claude) who had read this file's aggregate stale-01 results. No accuracy figure on new repositories. The 8 stale references come from 5 upstream changes. |

The synthetic and history-04 runners support both CLIs. Earlier history runners use Claude Code only. See [transfer commands](../evals/README.md#history-04-transfer-pilot).

## Start from a clean checkout

Use Python 3.10+ and install the project dependencies in a virtual environment. Run these from the repository root. The evidence summary works without network access, model credentials or archived answers.

```sh
git status --short
make test
make eval
make evidence
```

If the default Python is too old, add `PY=python3.12` to each make command. See the [synthetic runner](../evals/README.md) and [history runner](../evals/replay/README.md) before any live session. A live run sends inputs to a provider and consumes quota. Never put private user history into a public fixture. Treat upstream text and generated code as untrusted data.

## Audit experiments

1. Done. Reproduced offline before changing tsumugi. With history-01's rules and the factory removed, `tsumugi audit` printed "No problems found". `StaleNameTest` in `tests/test_audit.py` is a synthetic copy. `evals/test_stale.py` replays the pinned Action.java versions with the published guidance and is skipped when the sources are not cached.
2. Done. The audit reads code-shaped names from rule lines: snake and CONSTANT case, camelCase, two humps, calls, single words in backticks and patterns such as `create<Name>ActionBuilder`. A name is flagged when no file outside the documentation contains it and a commit among the last 2,000 removed it. Names history never had, and names the line forbids or replaces, are not judged. The finding names the removing commit. It counts as an outdated reference in today's improvements, and the dashboard shows it under Diagnostics.
3. Done. [stale-01](../evals/stale/README.md) holds the plan, frozen before any clone or audit ([stale-01.json](../evals/stale/stale-01.json)). The 17 public repositories with a root AGENTS.md or CLAUDE.md were chosen from metadata only ([sample.json](../evals/stale/sample.json)). Q1 labels every finding to measure precision. Q2 counts misses. A maintainer fix removes a rule line containing a word that was in the code when the line was written and was gone before the fix. Q3 records runtime. Labels, miss reasons, hashes and stop rules are in the plan. Run and report stop if the detector, runner or sample changed. `make eval` does not check the detector, so tsumugi can keep changing.
4. Done ([results](stale-01.md)). Run stale01 stopped in the runner at repository 2 when git grep passed 300 s; the runner now reads code words with git cat-file (amendment) and stale01b ran all 17. Labels and notes are published without rule text.
5. Done. [stale-02](validation-03.md) measures coverage and time. Next, label references independently before revealing findings and report misses by cause.
6. Done. [history-03](validation-03.md) used the task as a signal before code disappears.
7. Done ([results](stale-03.md)). [stale-03](../evals/stale/README.md#stale-03--独立したラベル付け) ([plan](../evals/stale/stale-03.json)) finds candidates without the detector. A candidate is a rule-file word absent from the code now but present when its line was written. stale-02's five revisions form the held-out set (11 candidates); stale-01's 17 form the development set (45). A labeller who cannot see any detector output labels every candidate with a note. `reveal` then runs the detector and reports recall, precision and misses by cause per set. Findings without a candidate get a separate, unblinded pass.
8. Implemented, not evaluated. `tsumugi audit` now reads sample code and the folders of directory maps (`CodeBlockTest` in `tests/test_audit.py`). A folder is reported as a deleted path. Comment words, shell blocks, diffs and code presented as a bad example are not read, so `branch` and `transaction` from stale-01 stay missed on purpose. On the 22 revisions of stale-03, compared before and after, it adds `save_profile` (the stale-03 miss), `setThemeMode` (antdv-next-admin, stale) and one false alarm, `setDeprecated` (symfony/ai, an API of the framework). No previous finding was lost. Sample-code names are searched in history separately, so a timeout there keeps the findings of the rules. One run on a busy machine took 4.7 → 7.2 s (cli/cli), 0.2 → 2.6 s (revive) and 9.5 → 11.3 s (symfony/ai). Shell blocks were left out after three false alarms in this comparison, one of them in cli/cli, so those revisions, the former held-out set included, are now development data and give no precision for the new detector. stale-03 keeps the results of the old detector, and its `reveal` now stops as planned.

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

## 引き継ぎルール

上のコマンドで公開記録を確認してください。[history-06](history-06.md) は24試行完了。history-07 の採点基準の案（[説明とレビュー記録](history-07-rubric.md)）は、モデルの回答を見ていないサブエージェントの独立レビューで「変更すれば承認」となりました。指摘を反映し、期待値つきの例は38件になりました。形式、撤回、移行、タイトル、指定の if 文、動作を別々に判定し、動作は許可した Java の文だけを Python で評価します。「判定不能」の数え方・主な成功の条件・凍結の範囲は推奨案で確定し、history-06 と同じプロンプトと設定で3回繰り返す計画を凍結しました（[history-07.json](../evals/replay/history-07.json)）。凍結の対象のファイル（採点基準の文書と `preflight.py` を含む）はこの実験のために変えないでください。36回を実行し、[結果](history-07.md)を公開しました。両分野とも改善の条件は満たさず、行指定の警告と汎用の注意文は同点でした。ウィジェットでは9回答すべてが古い置換を撤回した一方、指定の if 文は0/9で、新しい採点基準はこの違いを撤回の失敗と区別できました。元の点数は維持し、採点修正とモデル性能の向上を区別します。

作業を終えるときは、次の欄を更新し、完了した実験は上の表に追記します。公開リンクの確認、機密情報の除外、未解決事項の明記を行います。モデル実行・外部公開の権限はその回の依頼で確認します。

| Field | Latest handoff |
|---|---|
| Last completed | stale-03 labelled, revealed and written up, 2026-12-24: development 6/8 flagged and 6/7 right; held-out not measurable (no stale reference) |
| Blocker | None for offline work. A new sample clones public repositories (network): confirm with the user first. Any live model run needs approval for quota |
| Next change | Carry out the [stale-04 plan](../evals/stale/stale-04-plan.md), decided 2026-12-24: up to 100 new repositories, two blind labellers (a fresh Claude session and Codex) with the user settling disagreements, old and new detector on the same sample. The sampler and [runner](../evals/stale/README.md#stale-04--新しいリポジトリでの精度) are built and tested offline (`evals/test_stale04.py`). The sample was chosen on 2026-12-24 ([`sample-04.json`](../evals/stale/sample-04.json)): 14,818 repositories found, 469 passed the metadata checks, 100 plus 20 reserves chosen, about 2.6 GB for the 100. The first run stopped on a GraphQL timeout before any choice was made; the sampler now asks for commit counts only after the cheaper checks, retries, and stops if over 1% get no answer (this run: none). Criteria and seed are unchanged. Frozen on 2026-12-24 in [`stale-04.json`](../evals/stale/stale-04.json); do not edit the plan, the sample, `stale01.py`, `stale03.py` or `stale04.py` until the report. `audit.collect` picks the rule files and is not pinned, so leave it alone too. The user approved fetching batch 1 (`RUN=stale04`). Each clone batch also needs confirmation. Merge this branch without squashing: the plan pins detector commits 5476f36 and aaf3815. Names from external libraries (`try_join`, `setDeprecated`) are the known false alarm. A second labeller for the 56 candidates would also strengthen stale-03 |
| Resume prompt | Read docs/evaluation-handoff.md, run the offline checks, and implement the next change. Report evidence and remaining limitations. |
