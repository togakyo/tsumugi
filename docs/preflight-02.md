# Task check on new repositories · preflight-02 · 新しいリポジトリでの警告の精度

2026-12-26 · run preflight02 · [Evidence / 判定別記録](preflight-02-evidence.json) · [Plan / 計画](../evals/preflight/preflight-02-plan.md) · [Frozen inputs / 凍結した入力](../evals/preflight/preflight-02.json) · [preflight-01](preflight-01.md)

**Finding.** On 60 public repositories it was not tuned on, `tsumugi preflight` gave no correct warning: 0 of 23 judged commits (95% interval 0–14%). The version before the changes also scored 0, of 27. As decided before the run, the CLI and the MCP server now warn about a retired object only when it shares a code name with the rule. The narrowed version has no estimate of its own yet.

## 結果

60件すべてを取得し、51,576コミットを照合しました。1リポジトリ5コミットまでの上限を適用した48行を、検出器を変更していない別の Claude セッションが判定しました。48行すべてが「誤り」でした。

| | 変更前（`829511e`） | 凍結した版 |
|---|---:|---:|
| 警告した行（上限の適用前） | 37 | 35 |
| 判定した行 | 33 | 28 |
| 判定したコミット | 27 | 23 |
| 正しい警告があったコミット | 0 | 0 |
| 95%区間（Wilson 法） | 0〜12% | 0〜14% |
| 参照21行のうち警告できたもの | 0 | 0 |

preflight-01 で誤りを92件から19件に減らした調整は、新しいリポジトリでの精度の改善にはつながりませんでした。

## 原因

- **普通の単語の一致**: `root`、`package`、`repo` のような語が、規則の別の話題に一致しました。
- **件名の書き方**: 「重複した関数を削除」のような掃除のコミットは、規則を撤回しません。
- **`rename`**: 警告はすべて誤りでした。

参照21行は7コミットから来ていて、うち14行は画面のクラス名を一度に変えた1コミットです。その件名は撤回の動詞を使っていません。

## 対応

計画の基準のうち、2つが当てはまりました。

| 基準 | 対応 |
|---|---|
| 正しい割合が20%未満 → コード名の完全一致だけに絞る | CLI と MCP に適用。コードの形の名前、カタカナの名前、規則の中でバッククォートで囲まれた1語だけを見る |
| 言い換えの誤りが正しい警告以上 → 外す | `rename` と `-ing` 形を外した |

次の点は計画にないため、判断の理由を残します。

- **任意化（「〜を任意にする」）は変えていません。** この標本では警告が1件も出ず、測れなかったためです。
- **`migrate from`、`get rid of`、`deprecate` と日本語の言い換えは残しました。** この標本で警告を出さず、良し悪しを判断できないためです。
- **過去の評価には広い照合を残しました。** history-03、history-04、history-06 は、文章で書かれた規則への警告を前提に凍結されています。`conflicts()` の既定値は広い照合のままで、製品側だけが `exact=True` を使います。

絞り込みの代償として、history-03 で旧 API の削除を助けた3行の警告のうち、文章で書かれた2行は製品では出なくなりました。

絞り込んだ版を同じ48行に当てると、誤りは4行残ります。結果を見た後の数字なので、精度の推定には使えません。

## 限界

- 件名は実際の依頼より短く、掃除や改名が多く含まれます。詳しい依頼文での精度は別に測る必要があります。
- 判定者は1人です。判定者の環境にはプロジェクトの指示と短い依頼文が見えていましたが、検出結果の内訳や期待する結果は見えていません。
- 長い差分は先頭とファイル一覧だけで判断したものがあります。最も迷ったのは minisql の OCC 削除で、理由の部分だけが古くなる例でした。これを正しいと数えても1/23です。
- 日本語の表現は測れていません。
