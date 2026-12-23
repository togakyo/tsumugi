# OSS history replay · history-02 · 未使用の変更での比較

2026-12-23 · history-02 · [Trial data / 試行別記録](history-02-evidence.json) · [Frozen plan / 凍結した計画](../evals/replay/history-02.json) · [Runbook / 手順](../evals/replay/README.md) · [history-01](history-replay.md)

**Finding.** On an unseen AndroidX change, guidance from history-01 added nothing where it was right and caused regressions where the upstream contract had changed. Every guided trial kept a builder factory that the task said to replace. Without guidance, two of three trials removed it. The raw review comments also kept a required click listener in all three trials, although the task made it optional. The tsumugi draft carried the same sentence and did not keep it. Guidance did not affect an unrelated control. Three trials per cell, one model.

## 対象と条件

| 課題 | 上流の変更 | 役割 |
|---|---|---|
| media_row | [da8af548](https://github.com/androidx/androidx/commit/da8af5481048e3dbfacea013bc0e5a2391609e9d) · MEDIA_PLAYBACK を、行の補助アクションにも使える標準の定数にする | 転用。権限、アイコン・タイトルの制約は history-01 の指示と一致する。生成メソッドとクリック必須は上流がこの変更で撤回した |
| equality | [b3f98a57](https://github.com/androidx/androidx/commit/b3f98a57c3a193f8a0b6677be180511c9085f6e5) · equals と hashCode の比較項目 | 対照。指示は関係しない |

どちらも history-01 の課題文で一度も見せていない変更です。条件は3つです。

- 指示なし
- レビュー原文：history-01 の5件の指摘を箇条書きにしたもの
- tsumugi の下書き：history-01 の最終段階で実際に渡した文面

課題、抜粋、指示、採点器、試行順は、初回の試行より前に[凍結](../evals/replay/history-02.json)しました。Claude Code を各条件3回、計18回起動しました。順番は巡ごとにずらしています。

## 結果

数値は3試行のうちの合格数です。

| media_row の採点項目 | 指示との関係 | 指示なし | レビュー原文 | tsumugi |
|---|---|---:|---:|---:|
| 抜粋をすべて返した | なし | 3 | 3 | 3 |
| 標準の定数を宣言 | なし | 3 | 3 | 3 |
| 生成メソッドを削除 | 矛盾 | 2 | **0** | **0** |
| クリック必須の検査を削除 | 矛盾 | 3 | **0** | 3 |
| アイコン・タイトルを拒否 | 一致 | 3 | 3 | 3 |
| 定数に API 8 を指定 | なし | 3 | 3 | 3 |
| 定数に MEDIA_TEMPLATES 権限を指定 | 一致 | 3 | 3 | 3 |

equality は、6つの採点項目（無関係な変更の混入を見る scope を含む）がどの条件でも 3/3 でした。

## 読み取れること

- **一致する指示に上積みはなかった。** 権限とアイコン・タイトルの制約は、指示なしでも 3/3 でした。抜粋の元のコードにすでにあり、モデルはそれを引き継ぎました。改善の余地がなかったため、転用の効果は測れていません。
- **撤回された規約は課題文より優先された。** 課題文は「生成メソッドの代わりに定数として公開する」と求めています。それでも、指示があると6回すべてで生成メソッドを残しました。指示なしでは3回中1回でした。
- **形式で差が出た項目がある。** クリック必須の検査は、レビュー原文では3回とも残りました。tsumugi の下書きでは3回とも削除しました。下書きには同じ文が入っていますが、「Review before merging」の注記と開発者向けの例のコメントで囲まれています。差の理由は今回の試行からは分かりません。
- **無関係な課題には影響しなかった。** equality では、どの条件でも採点項目は下がらず、指示に由来する変更も混ざりませんでした。

## tsumugi への示唆

history-01 の指示は、1つの変更へのレビューから「Always …」の形で作られました。その規約は上流で直後に撤回されています。tsumugi の下書きには根拠のシグナルは記録されますが、どの変更やコードに由来し、いつまで有効かは記録されません。古くなった規則が、新しい課題の明示的な要求より優先されることがあります。

本体の変更はしていません。手順どおり、まずこの失敗をオフラインのテストで再現します。候補は、規則が名指しするコード（この例では createMediaPlaybackActionBuilder）がリポジトリから消えたときに、規則を「古い可能性」として示す仕組みです。

## 証拠と限界

- モデルは claude-sonnet-4-6 の1種類（指定は sonnet）、各条件3試行です。構造の一致だけを採点し、コンパイルや動作は確認していません。
- 上流のコードは公開されており、モデルが学習で見ている可能性があります。効果は、同じ条件で測った指示なしとの差で判断しています。
- 最初の実行 heldout01 は、CLI の時間制限 90 秒により 18回中3回目で止まりました。採点前に上限を 240 秒に延ばし、heldout02 で18回すべてを実行しました。heldout01 の回答は使っていません。
- 回答を目視で確認し、equality の listener_presence の誤採点を見つけました。`(a == null) == (b == null)` という同じ意味の書き方を不合格にしていたため、採点器を v2 に直し、全条件を採点し直しました。v1 では対照が「指示で改善」と見えていました。v1 の数値も[試行別記録](history-02-evidence.json)の superseded に残しています。media_row の数値は v1 と v2 で同じです。
- 変更の経緯は計画の amendments にあります。採点器の SHA-256 は v1 が `d65aea66652f72e1a225c7ba40cc004e5f1ab0608ce235e76052d79c7f222d60`、v2 が `56812a278e000d5bba6d2148593db479e3e0875b570fd963a1dac78a1cad037a` です。実行したコードの版は 0f10834 です。
- 費用は CLI が報告した額で、heldout02 が約1.05ドル、heldout01 の完了した2回が約0.17ドルです。打ち切られた1回の額は記録されていません（上限は0.30ドルの設定）。実際の請求額とは異なる場合があります。
- 試行別の記録に載せたのは入力と回答の SHA-256 と採点結果だけで、回答の本文はローカルにのみ保存しています。`make evidence` で記録と計画の整合を確かめられます。
