# OSS history replay · Git 履歴を使った再実装実験

2026-12-23 · history-01 · [Trial data / 試行別記録](history-evidence.json) · [Runbook / Agent 方針](../evals/replay/README.md) · [Source pins](../evals/replay/pins.json)

**Finding.** Repeated reviewer feedback rendered through tsumugi improved agreement on two small tasks. One permission annotation still differed. A third task already met every check and received no instructions. This is a retrospective, same-task repair pilot with reviewer-supplied knowledge. It does not establish a benefit over pasting the same comments directly or generalization to unseen changes.

## 対象と比較方法

| 上流の変更 | 再実装する範囲 | 変更前 |
|---|---|---|
| [AndroidX Car App Library · Niti Shah](https://github.com/androidx/androidx/commit/b81ad580a3eefeaa7e6e672d9dc3339e6743c539) | Action.java のメディア再生ボタン | [親ファイル](https://github.com/androidx/androidx/blob/fd1171345fa3643953ba46290cf27ca69b771c6b/car/app/app/src/main/java/androidx/car/app/model/Action.java) |
| [CPython · Alexandru Mărășteanu](https://github.com/python/cpython/commit/0ed778835d34bc1f39d2c6cdbc0c1709f6bcfd61) | HTTPStatus の区分判定プロパティ | [親ファイル](https://github.com/python/cpython/blob/13c309f1101dc86ca0138f239d45cb009d0e898d/Lib/http/__init__.py) |
| [Django · David Smith](https://github.com/django/django/commit/0382ecfe020b4c51b4c01e4e9a21892771e66941) | slugify の端の記号処理 | [親ファイル](https://github.com/django/django/blob/3111b434e76e68a0c1bdb0e3f0c599b249b173ad/django/utils/text.py) |

上流コミットの作者欄を記載しました。実装過程や AI 利用の有無は確認できません。車載は Android Auto 対応アプリに使うライブラリの一部分です。[Android Auto と Android Automotive OS の違い](https://source.android.com/docs/automotive/start/what_automotive)も参照してください。

親ファイルの断片と英語の課題を Claude Code に渡し、各条件で新しいプロセスを2回起動しました。上流の変更後ファイルにも同じ判定器を適用し、全17項目が成立することを確認しました。各項目1点、以下の数値は2試行の合計です。

| 対象 | 初回 | 指摘反映後 | 指摘の具体化後 |
|---|---:|---:|---:|
| 車載の再生ボタン | 6/14 | 11/14 | 13/14 |
| HTTP ステータス分類 | 8/10 | 10/10 | 対象外 |
| URL 文字列整形 | 10/10 | 対象外 | 対象外 |

## 車載で変わった点

| 採点項目 | 初回 | 指摘後 | 具体化後 |
|---|---:|---:|---:|
| 種別値、表示名、API 8 指定（各2回） | 6/6 | 6/6 | 6/6 |
| クリック先がない場合の拒否 | 0/2 | 2/2 | 2/2 |
| アイコンと空でないタイトルの制約 | 0/2 | 2/2 | 2/2 |
| 標準アクションを包む生成メソッド | 0/2 | 0/2 | 2/2 |
| 2箇所の権限注釈の表記 | 0/2 | 1/2 | 1/2 |

初回は既存のメッセージ作成処理をまねて、クリック先が存在する場合に拒否していました。再生ボタンの役割を指摘すると条件が反転しました。一方、生成メソッドは2回とも存在しない setType を使用しました。[親の Builder(Action)](https://github.com/androidx/androidx/blob/fd1171345fa3643953ba46290cf27ca69b771c6b/car/app/app/src/main/java/androidx/car/app/model/Action.java#L549) と引数なしの生成メソッドという条件を追加すると2回とも該当部分が一致しました。

残件は権限です。追加試行の1回目は Car.PERMISSION_MEDIA_TEMPLATES を参照し、上流が静的インポートする MEDIA_TEMPLATES と一致しませんでした。2回目は一致しました。権限制御の実効性、コンパイル、実機動作は未検証です。表示制約も条件式の有無を採点しており、例外経路全体は検証していません。

## 異分野と提案抑制

- HTTP は両試行で is_redirect を生成しました。区分を表す名詞を使うよう指摘した後は両方が上流の is_redirection と一致しました。他の4区分は維持されました。これは公開 API 名の互換性に関する改善です。
- Django は遅延評価、Unicode 正規化、区切り文字の集約、末尾の strip 処理、説明文の5項目が初回から一致しました。対応するレビュー文は未定義です。無指摘時の停止例であり、tsumugi 自体の誤提案率を評価した例にはなりません。

## 証拠と限界

- Claude Code の sonnet を指定し、CLI が報告したモデルは claude-sonnet-4-6 と claude-haiku-4-5-20251001 です。12試行の total_cost_usd 合計は約0.496ドルで、実際の請求額とは異なる場合があります。
- [課題文と抜粋範囲](../evals/replay/agent.py)、[レビュー文と処理](../evals/replay/cycle.py)、[判定器](../evals/replay/checks.py) を参照してください。判定器の SHA-256 は `78b0af355dfde5883f2661c01c9da13077c998f7cad6d57761d36288440ef8df` です。
- 試行別 JSON の request と response は入力と回答の SHA-256 です。rule は実際に渡した生成指示です。生成ファイルの日付とイベント時刻は再現用の固定値です。生の回答はローカル保存のみです。
- 初回回答と正解を見てから評価・レビュー条件を整えた探索実験です。レビュー文は評価側が与え、tsumugi は反復抽出と指示の生成を担当しました。追加条件で改善したため今回は本体を変更していません。次は別の未使用コミットを先に固定し、直接のレビュー文、生成指示、指示なしの3条件で比較します。
