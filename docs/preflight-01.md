# Task check on real commits · preflight-01 · 実際のコミット件名での確認

2026-12-25 · run preflight01 · [Evidence / 判定別記録](preflight-01-evidence.json) · [Frozen plan / 凍結した計画](../evals/preflight/preflight-01.json) · [Runner / ランナー](../evals/preflight/history.py)

**Finding.** `tsumugi preflight` was run on commit subjects from 22 public repositories, offline and without a model. Of its 100 warnings, 5 were right, 92 were false and 3 were uncertain. Almost all false warnings (85 of 92) predate the new wordings: the matcher accepts lines that share only a common word with the task. Treat a warning as a prompt to look, not as a finding.

## 方法

コミットの件名を依頼文、親コミットの規則ファイルを指示とみなし、変更前（`829511e`）と変更後の検出器を比べました。判定者には、どちらの検出器が出した警告かを伏せました。リポジトリは stale-01 と stale-02 の22件です。監査の開発には使いましたが、`preflight` の開発には使っていません。進行中の stale-04 のクローンは読んでいません。

## 結果

マージを除く33,929コミットのうち、親に規則ファイルがあり、撤回や任意化の表現を含む件名は、変更前698件、変更後809件でした。

| | 変更前 | 変更後 | 差 |
|---|---:|---:|---:|
| 警告した行 | 92 | 100 | +8 |
| 正しい | 4 | 5 | +1 |
| 誤り | 85 | 92 | +7 |
| 判断できない | 3 | 3 | 0 |
| 精度（判断できないものを除く） | 4/89（4%） | 5/97（5%） | |
| 警告が出たコミット | 36 | 41 | +5 |

正しい5件はすべて elementor-mcp です。増えた正しい警告は `rename`（名前空間の変更）の1件です。

## 誤りの主な原因

| 原因 | 例 |
|---|---|
| 一般的な1語だけの一致 | `Replace PHP 8.5` が「PHP CS Fixer を使う」行に一致 |
| 機能名の中の動詞 | `find and replace tools`、`insert/update/delete tools` |
| 任意の機能の追加 | `Add an optional …` が "Always add a newline" に一致 |
| `/` で切れた名前 | `Drop symfony/ai-mate-composer-plugin` を `symfony` と読む |

## 判断

計画では「誤りが正しい警告以上に増えた表現は外す」と決めていました。`rename`・`migrate from`・`-ing` 形がこれに当たります。誤りの多くは照合の緩さから来ていて、表現を外しても85件は残ります。そこで2026-12-25に利用者の了承を得て、計画とは変え、表現を残して照合を厳しくしました。表現を外すかは [preflight-02](../evals/preflight/preflight-02-plan.md) で決めます。

変更後の検出器では、同じ100件のうち誤りが92件から19件に減り、正しい5件は残りました。原因を見てから同じデータで調整した数字なので、**精度の推定には使えません**。

## 限界

- 判定者は1人で、検出器を変更したセッション自身（Claude Opus 5.6）です。警告が出たことを知った上で判定しました。
- 見逃しは測れていません。検出器と独立に作った参照は1件だけで、それも一般的な語（`docs`）でした。
- 件名は実際の依頼より短く、日本語の表現はこの標本では確かめられていません。
- 警告は elementor-mcp（61件）と symfony/ai（26件）に偏っています。

## 再実行

stale-01 と stale-02 のクローンと、計画に記録したハッシュの `preflight.py` が必要です。

```sh
make preflight-history-run RUN=preflight01b      # 警告と判定用の表を作成
make preflight-history-report RUN=preflight01b   # sheet.json の全件にラベルを付けた後
```
