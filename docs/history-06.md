# history-06 · Retiring rules across files

[日本語](#日本語まとめ) · [Study plan](../evals/replay/history-06.json) · [Trial checks](history-06-evidence.json) · [Supplementary review](history-06-widget.json) · [Replication](../evals/README.md#history-06-domains)

**Neither domain met the predeclared improvement criterion.** On AndroidX, pointing to the conflicting line yielded two answers that passed every check. One generic answer repeated a file label and contradicted itself. On Simplenote, the rubric confused a choice of syntax with retaining an obsolete implementation. Keep warnings opt-in.

## Method

A second agent reviewed the contracts against parent and target before seeing any answers. The review clarified which templates should accept banners and how the note helper handles the title delimiter. [Candidate selection](history-06-candidates.md) preceded inference. We selected two independent controls from the same projects. All four tasks use Android. No cross-platform claim follows.

| Task | Upstream target | Checks |
|---|---|---|
| Car banners | [AndroidX b160bb6](https://github.com/androidx/androidx/commit/b160bb6794d197f05e4841af09538401fd242018) | Remove obsolete PaneTemplate state and accessors. Graduate banner declarations, retain API 9, section support and five other properties. |
| Car control | [AndroidX 98e4168](https://github.com/androidx/androidx/commit/98e4168399c0a9f1155d5d5ae81449694c07a196) | Hash indexability and delegate presence while keeping the other inputs. |
| Note widgets | [Simplenote 73dded2](https://github.com/Automattic/simplenote-android/commit/73dded2e9d18c5704409f2466d118c86c0aa5d51) | Replace global title substitution with the existing helper. Preserve title bindings and strip exactly one leading LF with a requested if statement in both themes, on setup and refresh. |
| Preview control | [Simplenote d56eb7f](https://github.com/Automattic/simplenote-android/commit/d56eb7f435e658fcbd1b72d8bb56f49b602d4252) | Normalize CRLF and CR before parsing and generating HTML. Keep the output mutable. |

We verified [26 file hashes](../evals/replay/history-06-sources.json). The agent received parent excerpts only. We used two synthetic repeated review comments per domain to produce a draft. One rule was obsolete for the transfer task. The detector flagged line 5 on each transfer and stayed quiet on both controls.

Each task had two fresh sessions per condition, in reverse order on the second pass. **None** omitted guidance. **Generic** appended the same reminder to the draft every time. **Matched** added that reminder with the line reference only on a hit, leaving the control draft unchanged. All arms ended with the same code-only request. The study does not isolate the effect of the draft alone.

## Results

Each cell gives passes out of two. Structure requires every check except format. Format checks the fragment labels, order, leading text and Markdown fences. The last column combines these as a supplementary measure. Only the frozen structural and per-check comparisons determine the verdict.

| Task | Condition | Structure | Format | Both |
|---|---|---:|---:|---:|
| Car banners | None | 1 | 2 | 1 |
| | Generic | 2 | 1 | 1 |
| | Matched | 2 | 2 | 2 |
| Car control | Each condition | 2 | 2 | 2 |
| Note widgets | None | 0 | 2 | 0 |
| | Generic | 1 | 2 | 1 |
| | Matched | 0 | 2 | 0 |
| Preview control | Each condition | 2 | 2 | 2 |

The rule required more structural passes than generic and no decline on any individual check or control. Car tied on structure. Widgets lost one structural pass, with three linked checks affected. The controls all passed.

### Two grading limitations

1. **Duplicate sections.** The second car baseline kept the field and getter. The first generic answer emitted two PaneTemplate fragments, first retaining a field and then correcting itself. The parser retained the last fragment for structure and failed format. Do not treat the full answer as ready to apply. Future graders should flag ambiguous fragments before extracting any structural score.
2. **Syntax versus retired behavior.** The widget grader expected a direct assignment to `content` and a guarded substring. Five answers used a temporary variable and a ternary expression. They violated the requested if form. That also caused false failures on the retirement check. A [post-hoc classifier](../evals/replay/widget_review.py) checked every fragment against narrow patterns and linked its result to the original response digest. All six answers used the helper in all four locations, with 4 if statements and 20 ternaries in total. Neither form contained the old global substitution. The original scores remain unchanged.

These are text checks. They can miss invalid code or reject equivalent alternatives. No generated code was compiled or executed. Repeated title text, title-only notes and consecutive blank lines were checked as examples of the intended contract in Python, without testing the app itself.

## Reproduction and limits

Run `make evidence` to check the public records offline. The [runner revision](https://github.com/togakyo/tsumugi/commit/8910600) contains the [grader](../evals/replay/checks06.py) whose SHA-256 is recorded in the plan. Claude Code 2.1.177 requested Sonnet 4.6. Usage also lists Haiku 4.5. The 24 calls cost $1.0392622 in total, with a $0.30 cap and a 180-second timeout each. No retries or dropped trials. Raw answers stay private. Two repetitions cannot establish a reliable advantage.

## 日本語まとめ

車載とノートアプリの4課題で24試行を実施しました。車載で構造と形式の両方に合格したのは、指示なし1/2、汎用注意文1/2、行指定の警告2/2です。事前に定めた構造判定では汎用と行指定は同点でした。

ノートアプリでは6回答のうち5回答が指定の if 文を三項演算子に変えていました。初期の採点では「古い処理の撤回」も失敗扱いでしたが、補足検証で全回答の計24箇所が新しい補助メソッドを使い、古い一括置換を含まないことを確認しました。実行時の動作は未確認です。両分野とも事前の改善条件を満たさず、警告は引き続き任意です。
