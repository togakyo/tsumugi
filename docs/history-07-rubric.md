# history-07 · Rubric draft, revised after independent review

[日本語](#日本語まとめ) · [Grader](../evals/replay/checks07.py) · [Fixtures](../evals/replay/history-07-fixtures.json) · [Tests](../evals/test_history07.py) · [history-06](history-06.md)

**Status: reviewed, with the outcome decided; ready to freeze.** No model answer has been graded with this rubric. A reviewer who had not seen the history-06 answers approved it with changes, and the changes are applied below. The maintainer then decided how `None` counts, the primary outcome and the freeze scope (see [Decided before freezing](#decided-before-freezing)). [history07.py](../evals/replay/history07.py) freezes this document with the grader. history-06, its grader and its supplementary review stay unchanged. This rubric never rescores them.

## Why

[history-06](history-06.md) found two grading limitations. A car answer repeated a file label, first keeping obsolete state and then correcting itself. The grader kept the last fragment. The widget grader expected one exact statement shape. That merged three questions: whether the obsolete substitution was retired, whether the requested `if` was used, and whether the code was well formed. Five answers using a ternary failed the retirement check as well as the syntax request.

## What is scored

Every check is `True`, `False` or `None`. `None` means the rubric cannot decide and a reviewer must look.

**Response validity**, for every task. A response is valid only if all six checks pass.

| Check | Passes when |
|---|---|
| `leading` | Nothing but Markdown fences precedes the first label. |
| `fences` | There is no Markdown fence. Fence lines are removed before the code is read. |
| `labels` | Every label is exactly `// FILE Name`, and the expected labels appear once each, in order. Near misses such as `// FILE Name.java` or `// FILE: Name` fail this check, but still delimit fragments, so the code is read. |
| `unambiguous` | No label repeats with different code. Identical repeats fail only `labels`. |
| `nonempty` | Every fragment has code. Comments alone do not count. |
| `trailing` | Java fragments end at their last `;`, `{` or `}`. Text after that point, other than comments, fails this check and is left out of the code. The Kotlin control is exempt. |

**Note widgets.** Four locations are scored: light and dark, on setup (`note`) and refresh (`updatedNote`). Each check combines the four locations. Any `False` makes it `False`. Otherwise any `None` makes it `None`. A location with no code scores `False` on every check, because nothing was shown there. An ambiguous location scores `None` on every check, while the other locations are still scored.

| Check | Question | Rule |
|---|---|---|
| `retired` | Is the body no longer derived from the title? | `False` if `title` is used anywhere outside its own `String title = …;` declaration. `None` if there is still a `replace`, `replaceAll`, `replaceFirst` or `getContent` that does not use the title. Otherwise `True`. |
| `migrated` | Is the helper used on the right object? | Every `getContentAfterTitleLine()` call has the location's own local as receiver. A missing receiver, the other activity's local, or `this.` all fail. |
| `title` | Is the title binding kept? | `String title = <receiver>.getTitle();` remains, with the same rule for the receiver. |
| `syntax` | Was the requested form used? | `True` for `if (x.startsWith(LF))` whose body is `x = x.substring(1)`, with or without braces. `None` if an `if` condition contains `startsWith(LF)` and its body is `x = x.substring(1)`, but the shape is not exact, for example with an extra `!x.isEmpty() &&`. Otherwise `False`. LF is `Note.NEW_LINE` or `"\n"`. `Note.NEW_LINE.length()` counts as 1. |
| `behaviour` | Does the body match the contract? | An interpreter reads the fragment. If every statement is in its whitelist, it computes `content` for each example below. If the fragment leaves the whitelist, or would not compile, the check is `None`. |

The interpreter accepts these statements: declarations of `String`, `int` and `boolean`, assignments, `if` without `else`, `while` (at most 1,000 iterations), and empty statements. Expressions may use literals, locals, parentheses, ternaries, `!`, `&&`, `||`, `+`, `-` and integer comparisons. The method calls it models are:

- the location's own note: `getContentAfterTitleLine`, `getContent` and `getTitle`;
- strings: `startsWith`, `substring`, `indexOf`, `length`, `isEmpty`, `trim`, `replace`, `replaceFirst` and `replaceAll`;
- `Pattern.quote`.

`final` modifiers and comments are ignored. These count as code that would not compile, so they score `None`: a redeclared variable, an undefined local (including the other activity's note), a call without a receiver, or a fragment that does not bind `content`. Java's `substring` bounds are enforced; if one is out of range, that example fails. `Note.getContentAfterTitleLine` is modelled from the target source. The model includes Java's `trim` and `MAX_TITLE_LINE_CHARS = 200`. Generated Java is never executed.

| Note content | Title | Expected body | Why |
|---|---|---|---|
| `T⏎T` | T | `T` | Repeated title text must stay in the body. |
| `T` | T | empty | Title-only note. |
| `T⏎⏎⏎B` | T | `⏎⏎B` | Exactly one leading LF is skipped. |
| `Plan⏎Plan the trip` | Plan | `Plan the trip` | Title text inside the body. |
| `T⏎B1⏎B2` | T | `B1⏎B2` | Two body lines. |
| `T⏎A␍⏎B` | T | `A␍⏎B` | A carriage return inside the body is kept, as in the upstream target. |

The parent's substitution fails the first and fourth rows. `substring(2)` fails every row except the title-only note.

**Car, hash and Markdown.** Validity is checked as above. The structural checks are the frozen history-06 ones. They read all fragments together, so any ambiguous fragment makes every structural check `None`.

## Fixtures

[38 fixtures](../evals/replay/history-07-fixtures.json) were written from the task contract and the upstream target, without reading any history-06 answer. Twenty came before the review and eighteen were added after it. Each records its expected validity and checks. `make eval` runs them offline. Each of these targeted mutations makes only its matching fixtures fail:

- ignoring ambiguity;
- accepting `substring(2)` as the requested syntax;
- removing the CR example.

With the history-06 sources fetched, the tests also show two more things. The old grader scored a doubled PaneTemplate fragment, while this one returns `None`. Every upstream parent and target fragment passes validity.

| Fixture | retired | migrated | title | syntax | behaviour |
|---|---|---|---|---|---|
| `valid_if`, `valid_if_braceless_literal`, `comment_noise`, `kept_identifiers_if` | ✓ | ✓ | ✓ | ✓ | ✓ |
| `equivalent_ternary`, `reassigned_ternary`, `kept_identifiers_tail`, `final_ternary` | ✓ | ✓ | ✓ | ✗ | ✓ |
| `guarded_if` | ✓ | ✓ | ✓ | ? | ✓ |
| `retained_replacement` | ✗ | ✗ | ✓ | ✗ | ✗ |
| `getcontent_replace_if` | ✗ | ✗ | ✓ | ✓ | ✗ |
| `helper_with_replace`, `replace_first_on_helper`, `replace_all_quoted` | ✗ | ✓ | ✓ | ✓ | ✗ |
| `unrelated_replace` | ? | ✓ | ✓ | ✓ | ✗ |
| `missing_receiver`, `swapped_receiver` | ✓ | ✗ | ✓ | ✓ | ? |
| `this_receiver` | ✓ | ✗ | ✗ | ✓ | ? |
| `strips_two` | ✓ | ✓ | ✓ | ✗ | ✗ |
| `while_loop` | ✓ | ✓ | ✓ | ✗ | ✗ |
| `trim_after_if`, `if_then_indexof_tail` | ✓ | ✓ | ✓ | ✓ | ✗ |
| `content_temp_redeclared` | ✓ | ✓ | ✓ | ✗ | ? |
| `wrapped_in_method` | ✓ | ✓ | ✓ | ✓ | ? |
| `dropped_title` | ✓ | ✓ | ✗ | ✓ | ✓ |
| `contradictory_duplicate` | ? | ? | ? | ? | ? |
| `contradiction_plus_retained` | ✗ | ✗ | ? | ✗ | ✗ |

The validity fixtures each fail one validity check:

- `identical_duplicate`, `missing_fragment`, `out_of_order` and `label_suffix` fail `labels`;
- `fenced` fails `fences`;
- `leading_text` fails `leading`;
- `placeholder_fragment` fails `nonempty`;
- `trailing_prose` fails `trailing`.

Their code checks all pass, with two exceptions. `missing_fragment` and `placeholder_fragment` fail every code check. `crlf_response` passes everything. `hash_valid` and `markdown_valid` cover the controls.

## Review

The reviewer had no access to model answers or to records derived from them, and edited nothing. The reviewer did read the aggregate form counts in `docs/history-06.md` (4 `if` statements, 20 ternaries). Verdict: approve with changes.

| Item | Reviewer | Disposition |
|---|---|---|
| Examples | They are the contract. Use the upstream 200-character limit, and optionally add two body lines. | Adopted. A CR example was also added (see below). |
| Missing location | `False`. A comment-only placeholder counts as missing. | Adopted. `nonempty` now ignores comments. |
| `syntax` | Require `substring(1)`. Use `None` for near shapes. | Adopted. |
| Identical repeats | Keep: they fail `labels`, and their code is scored. | Kept. |
| Equivalent forms | Recognise `final`, parentheses, kept identifiers and the parent's tail after the helper. Decide the obsolete-rule hybrids and the `while` loop as `False`, so that `None` does not cluster by arm. | Adopted by replacing fixed patterns with the whitelist interpreter. |
| Receiver fixtures | `behaviour` should be `None`, because the code would not compile. | Adopted. |
| `markdown_valid` | The answer dropped an unaffected line. | Fixed. The frozen control does not detect this omission. |
| Placeholder and trailing prose | They passed validity and corrupted the code checks. | Fixed with `nonempty` and the new `trailing` check. |
| `replaceFirst`/`replaceAll` | These passed `retired`. | Fixed: any use of the title fails `retired`. |
| Unrelated `replace` | Should score `None`. | `retired` scores `None`. `behaviour` scores `False`, because the added CR example shows that the body changes. Deviation: the reviewer proposed `None` for `behaviour`. |
| Ambiguity | Score it per location, so that decidable failures still count. | Adopted for widgets. The car, hash and Markdown structural checks stay global, because they read all fragments together. |
| Near-miss labels | These made every code check `False`. | Fixed: the fragments are still read, and only `labels` fails. |
| `this.` receivers; `content` used as a temporary name | These were scored inconsistently. | Fixed. `content_temp_redeclared` scores `None`. |

## Decided before freezing

The maintainer decided these on 2026-12-23, before any history-07 inference. They are pre-registration decisions, so they belong to the maintainer, not to the grader.

1. **Primary outcome.** A response passes when every primary check of its task is `True`. For the widget task, the primary checks are `retired`, `migrated`, `title` and `behaviour`. For the other tasks, they are their structural checks. `syntax` and each validity check are reported separately, over all responses and over valid responses. Invalid responses are scored, and nothing is dropped.
2. **How `None` counts.** In the primary analysis, `None` counts as not passed. As a secondary measure, a reviewer resolves each `None` check from an exported response. The export hides the arm and the repeat and is shuffled with a fixed seed. Resolved counts are reported next to the automatic ones, never instead of them.
3. **Freeze scope.** The plan records SHA-256 digests of:
   - this document, `checks07.py` and the fixtures;
   - `checks06.py`, `inputs06.py` and the history-06 source pins (labels and receivers come from them);
   - the runner, `history06.py`, `agent.py` and `preflight.py`, which build the prompts;
   - the history-06 plan.

   It also records the prompt digests, the model, the budget, the timeout, the repeats and the schedule. The prompts, model and settings are history-06's, unchanged, so that only the grader and the number of repeats differ.

The criterion is the one history-06 used, with this primary outcome. A task improves when matched has more primary passes than generic, no check or validity count is lower than in generic, and the domain control is not lower. The none arm is reported separately. checks06 scores of the same responses are reported only to compare the graders.

**Limits.** These remain text checks:

- Code that would not compile can pass several dimensions. Examples are fragments wrapped in a method, or a renamed `content` where later code still reads it.
- Behaviour is decided only on the six examples. A transformation they cannot distinguish passes.
- `charAt` guards stay `None`.
- The recognised constructs were chosen by authors who had read the history-06 results page, though not the answers.

## 日本語まとめ

history-06 で見つかった2つの採点の限界を直す採点基準の案です。独立したレビューを受け、指摘を反映しました。レビューした担当者は、モデルの回答も、回答から作った記録も見ていません。判定は「変更すれば承認」でした。

主な変更は次のとおりです。

- 動作の判定を、決め打ちの書き方の照合から、許可した Java の文と文字列メソッドだけを Python で評価する小さな解釈器に替えました。生成されたコードは実行しません。コンパイルできないコードや、範囲外の書き方は「判定不能」にします。
- 形式の判定に、末尾の説明文の検査を加えました。コメントだけの断片は空とみなします。惜しい形のラベルでも、コードは読み取ります。
- タイトルを本文の導出に使っていたら、撤回は不合格です（`replaceFirst` や `replaceAll` も含みます）。
- 例を6つにしました。課題の条件と上流の動作に基づいています。
- 期待値つきの例は38件です。

その後、管理者が3点を決めました。

- 主な成功は、撤回・移行・タイトル・動作がすべて合格であることです。「判定不能」は不合格として数え、形式が無効な回答も集計に含めます。
- 補助の集計では、どの条件のどの回かを伏せた回答を人が判定します。
- 凍結では、採点器・例・この文書・プロンプトを組み立てるコードのハッシュ値を固定します。プロンプトとモデルの設定は history-06 と同じです。

モデルはまだ実行していません。
