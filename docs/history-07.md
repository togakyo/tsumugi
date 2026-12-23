# history-07 · Retiring rules, scored with the reviewed rubric

[日本語](#日本語まとめ) · [Frozen plan](../evals/replay/history-07.json) · [Trial checks](history-07-evidence.json) · [Rubric and review](history-07-rubric.md) · [history-06](history-06.md)

**Neither domain met the predeclared improvement criterion.** Line-specific warnings tied with the generic reminder in both domains. On AndroidX, both kinds of guidance retired the obsolete banner state in 6 of 6 answers. Without guidance, only 1 of 3 did. On Simplenote, all 9 widget answers retired the old substitution and met the modelled contract in every arm. None used the requested `if`. The history-06 grader would have failed all 9 for structure. The reviewed rubric reports retirement and syntax as separate checks.

## Method

history-07 repeats [history-06](history-06.md) on new sessions. The tasks, prompts, model and settings are unchanged. Only two things differ: the grader and the number of repeats. The prompt digests match history-06's plan. The [rubric](history-07-rubric.md) was reviewed independently, and its outcome was decided before inference. [history-07.json](../evals/replay/history-07.json) froze both, together with the grader, the fixtures, the history-06 inputs and the prompt builders.

- **Arms.** None, generic and matched, as in history-06. Each task had three fresh sessions per arm, in a rotated order.
- **Primary outcome.** A response passes when every primary check is `True`, and `None` counts as not passed. For the widget task, the primary checks are retirement, migration to the helper on the right object, the title binding, and modelled behaviour. For the other tasks, they are the structural checks. Syntax and validity are reported separately.
- **Criterion.** Matched must have more primary passes than generic. No check or validity count may be lower, and the domain control may not be lower either.

## Results

Each cell gives primary passes out of three.

| Task | None | Generic | Matched |
|---|---:|---:|---:|
| Car banners | 1 | 3 | 3 |
| Car control | 3 | 3 | 3 |
| Note widgets | 3 | 3 | 3 |
| Preview control | 3 | 3 | 3 |

- **Validity.** All 36 responses passed every validity check. There were no fences, no leading or trailing text, no duplicate labels and no empty fragments.
- **Car banners.** Both failing answers without guidance kept the banner state on PaneTemplate (`retired` 1/3). Every other car check passed in every arm.
- **Note widgets.** `retired`, `migrated`, `title` and `behaviour` passed in all 9 answers. `syntax` failed in all 9: no answer used `if (content.startsWith(LF))` with `content = content.substring(1)`, and none came close enough to score `None`.
- **Undecided checks.** No check scored `None`, so the blind review had nothing to resolve. The resolved counts equal the automatic ones.

**Graders compared.** On the same answers, the frozen history-06 grader agreed on the car and control tasks. It failed all 9 widget answers for structure, because its checks require the exact requested shape. The new rubric locates the difference in syntax alone. This compares the graders on new answers. It does not show that the model improved: history-06's scores are unchanged, and no answer was rescored.

## Reading

- **No advantage for line-specific warnings.** The generic reminder already reached the ceiling on car, so there was no room to improve. The none arm shows that guidance helps there.
- **The obsolete widget rule did no harm.** Guided widget prompts carried "Always use replace on the full note content", yet all 6 guided answers retired the substitution, as did the 3 unguided ones.
- **The explicit syntax request was ignored in every arm.** That is a model behaviour that guidance did not change. A grader that ties syntax to retirement would report it as a failure to retire.

## Reproduction and limits

Run `make evidence` to check the public record against the frozen plan offline. The run is `rubric07` at revision [5682c23](https://github.com/togakyo/tsumugi/commit/5682c23), with Claude Code 2.1.177 requesting Sonnet 4.6. Usage also lists Haiku 4.5, as in history-06. The 36 sessions cost $1.5794248 as reported by the CLI, with a cap of $0.30 and 180 seconds each. There were no retries and no dropped trials. Raw answers stay private.

The limits:

- These are text checks. No generated code was compiled or executed. Behaviour was modelled on six contract examples only.
- One model and three repeats per arm.
- The rubric's authors had read history-06's aggregate form counts, though not its answers.
- Because no check scored `None`, the blind review procedure was not exercised.

## 日本語まとめ

history-06 と同じ課題・プロンプト・モデル・設定で、新しく36回のセッションを実行しました。採点には、独立レビューを経て推論前に凍結した採点基準を使いました。事前に決めた改善の条件は、両分野とも満たしませんでした（行指定の警告と汎用の注意文が同点）。

- **車載:** 注意文があれば、汎用・行指定とも3回中3回が古い状態を撤回しました。指示なしでは3回中1回でした。
- **ノートのウィジェット:** 全9回答が、古い置換の撤回・補助メソッドへの移行・タイトルの維持・課題の例での動作に合格しました。一方、指定された if 文を使った回答は1件もありませんでした。
  - 旧採点器なら、9回答すべてが構造の不合格です。新しい採点基準では、違いは書き方だけだとわかります。
  - 古い規則（「replace を使う」）を含む指示を受けた回答でも、撤回できていました。
- **判定不能:** 1件もなかったため、条件を伏せた人の判定は不要でした。

文字列だけによる判定で、コンパイルや実行はしていません。モデルは1種類、各条件3回です。
