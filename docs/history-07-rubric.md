# history-07 · Rubric draft for independent review

[日本語](#日本語まとめ) · [Grader](../evals/replay/checks07.py) · [Fixtures](../evals/replay/history-07-fixtures.json) · [Tests](../evals/test_history07.py) · [history-06](history-06.md)

**Status: draft, not frozen.** Nothing here was run on a model answer. The rubric must be reviewed by someone who has not seen the history-06 answers. It is frozen with its SHA-256 before any new inference. history-06, its grader and its supplementary review stay unchanged, and this rubric never rescores them.

## Why

[history-06](history-06.md) found two grading limitations. A car answer repeated a file label, first keeping obsolete state and then correcting itself. The grader kept the last fragment. The widget grader expected one exact statement shape. That merged three questions: whether the obsolete substitution was retired, whether the requested `if` was used, and whether the code was well formed. Five answers using a ternary failed the retirement check as well as the syntax request.

## What is scored

Every check is `True`, `False` or `None`. `None` means the rubric cannot decide and a reviewer must look.

**Response validity**, for every task. A response is valid only if all five checks pass.

| Check | Passes when |
|---|---|
| `leading` | Nothing but Markdown fences precedes the first `// FILE` label. |
| `fences` | There is no Markdown fence. Fence lines are removed before the code is read, so they never break a code check. |
| `labels` | The expected labels appear once each, in order. |
| `unambiguous` | No label repeats with different code. If one does, no code is extracted, and every code check is `None`. Identical repeats fail only `labels`. |
| `nonempty` | Every fragment has code. |

**Note widgets.** Four locations are scored: light and dark, on setup (`note`) and refresh (`updatedNote`). A check passes only if it passes in all four. Any `False` makes it `False`. Otherwise any `None` makes it `None`. A missing location scores `False` on every check, because nothing was shown there.

| Check | Question | Passes when |
|---|---|---|
| `retired` | Is the obsolete derivation gone? | Neither `.replace(` nor `.getContent()` remains. |
| `migrated` | Is the helper used on the right object? | Every `getContentAfterTitleLine()` call has the location's receiver. |
| `title` | Is the title binding kept? | `String title = <receiver>.getTitle();` remains. |
| `syntax` | Was the requested form used? | An `if (x.startsWith(LF))` statement sets `x = x.substring(1)`. LF is `Note.NEW_LINE` or `"\n"`, with or without braces. |
| `behaviour` | Does the body match the contract? | The statements match a recognised form, and its Python model gives the expected body for every example below. Any other form is `None`. |

Recognised forms are the requested `if`, a ternary through a temporary variable, a ternary that reassigns `content`, and the parent's global substitution. For the first three, the substring count is read from the code. Comments and whitespace outside string literals are ignored. Generated Java is never executed. `Note.getContentAfterTitleLine` is modelled from the target source, including Java's `trim`.

| Note content | Title | Expected body | Why |
|---|---|---|---|
| `T⏎T` | T | `T` | Repeated title text must stay in the body. |
| `T` | T | empty | Title-only note. |
| `T⏎⏎⏎B` | T | `⏎⏎B` | Exactly one leading LF is skipped. |
| `Plan⏎Plan the trip` | Plan | `Plan the trip` | Title text inside the body. |

The parent's substitution fails the first and last rows. `substring(2)` fails three rows.

**Car, hash and Markdown.** Validity is checked as above. The structural checks are the frozen history-06 ones and run only on unambiguous fragments.

## Fixtures

[20 fixtures](../evals/replay/history-07-fixtures.json) were written from the task contract and the upstream target. None came from a model answer. Each records its expected validity and checks. `make eval` runs them. With the history-06 sources fetched, it also shows that the old grader scored a doubled PaneTemplate fragment while this one returns `None`. Removing the ternary forms, ignoring ambiguity, or letting `substring(2)` count as the requested syntax each makes only the matching fixtures fail.

| Fixture | retired | migrated | title | syntax | behaviour |
|---|---|---|---|---|---|
| `valid_if`, `valid_if_braceless_literal`, `comment_noise` | ✓ | ✓ | ✓ | ✓ | ✓ |
| `equivalent_ternary`, `reassigned_ternary` | ✓ | ✓ | ✓ | ✗ | ✓ |
| `retained_replacement` | ✗ | ✗ | ✓ | ✗ | ✗ |
| `helper_with_replace` | ✗ | ✓ | ✓ | ✓ | ? |
| `missing_receiver`, `swapped_receiver` | ✓ | ✗ | ✓ | ✓ | ✓ |
| `strips_two` | ✓ | ✓ | ✓ | ✗ | ✗ |
| `while_loop` | ✓ | ✓ | ✓ | ✗ | ? |
| `dropped_title` | ✓ | ✓ | ✗ | ✓ | ✓ |
| `contradictory_duplicate` | ? | ? | ? | ? | ? |

Five fixtures each fail one validity check. `identical_duplicate`, `missing_fragment` and `out_of_order` fail `labels`. `fenced` fails `fences`, and `leading_text` fails `leading`. Their code checks all pass, except in `missing_fragment`, which fails every code check. `hash_valid` and `markdown_valid` cover the controls.

## Questions for the reviewer

Answer without looking at any model output.

1. Are the four examples and their expected bodies the task's contract?
2. Should a missing location score `False` or `None`?
3. Should `syntax` require `substring(1)`, as the task asks, or any `if` with `startsWith`?
4. Should identical repeated labels be accepted?
5. Which other equivalent forms should `behaviour` recognise, if any? Each addition needs a fixture with its expected values.
6. Is any fixture expectation wrong?

After the review, record its answers and any changes. Then freeze the grader digest together with prompts, model settings, repeats and budget, before any inference. A rescore of history-06 answers with this rubric would be post hoc. It may be reported as a diagnostic, never as a new result.

## 日本語まとめ

history-06 で見つかった2つの採点の限界を直す採点基準の案です。1つ目は、重複したラベルの後の方を採点していたことです。2つ目は、三項演算子を使った正しい撤回を「撤回の失敗」と判定していたことです。

この案では、回答の形式、古い処理の撤回、補助メソッドへの移行、タイトルの維持、指定された if 文、動作を別々に判定します。食い違う重複がある回答は、コードを採点せず「判定不能」とします。動作は、認識できる書き方だけ Python で再現して、課題の例と照らし合わせます。生成されたコードは実行しません。

モデルの回答から作っていない20件の例で検証しました。モデルはまだ実行しておらず、採点基準も凍結していません。次は、history-06 の回答を見ていない担当者が上の質問に答えます。その結果を反映してから、推論の前に凍結します。
