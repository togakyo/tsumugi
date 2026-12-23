# Git history replay · Agent 作業方針

[調査結果 / Findings](../../docs/history-replay.md) · [Pilot scripts](../README.md)

**Goal.** Reconstruct a small change from its parent file, inspect mismatches against the upstream change, then measure what a reviewed instruction adds. This is an in-sample repair experiment. A separate unseen commit is needed to measure transfer.

## 再現手順

リポジトリ直下から実行します。Python 3.10 以上を使用し、必要に応じて各コマンドに `PY=python3.12` を追加してください。

```sh
make eval                           # オフラインの採点器・指摘抽出テスト
make replay-fetch                   # 公開ファイル6件を取得、ハッシュ照合
make replay-base RUN=trial01         # Claude Code 6試行
make replay-review RUN=trial01       # 提案の確認。外部送信なし
make replay-retry RUN=trial01        # 指摘が反復したケースだけ最大4試行
make replay-refine RUN=trial01       # 車載の生成処理で再発した場合だけ2試行
make replay-report RUN=trial01       # 保存された応答を再採点
```

Use a new run ID for each experiment. Live targets call the signed-in Claude CLI directly, outside tsumugi engine settings. Up to 12 sessions per cycle, 90 seconds and a USD 0.30 CLI budget setting each. Usage limits apply. Only run in a disposable environment with reviewed public inputs. The model alias is sonnet. Actual model labels reported by the CLI are recorded per response.

- `sources.py` は公式プロジェクトの公開ファイルだけを親と変更後の固定 SHA で取得します。取得スクリプトと `pins.json` を事前にレビューします。外部プロジェクトの clone、ビルド、依存導入、フックの有効化はしません。ハッシュは内容の再現用で、作者の本人確認や安全性を保証しません。
- CLI の通常認証を使用します。空の一時ディレクトリでツール無効、セッション保存無効、MCP 設定制限を指定します。モデルには親ファイルの選定済み断片と課題、再試行時のレビュー済み指示だけを渡します。プロバイダーのログや既存のユーザー設定の影響は排除しきれません。隔離 VM が必要な環境ではそこで実行します。
- 回答、入力と回答のハッシュ、使用モデル、概算費用は `evals/results/<RUN>/` に保存します。生の回答や外部ファイルを公開しません。公開するのは目視確認した集計と `evidence.json` です。CLI 失敗、ハッシュ不一致、試行不足は中断し、成績に含めません。途中実行は別名でやり直します。

## 継続改善の判定手順

1. **対象を固定する。** 公式の上流履歴で、仕様の説明が可能な小さい変更、単一の親、ライセンス、対象外の差分を確認します。認証・脆弱性修正、機密情報、車両制御、動作に実機が必要な課題はこの評価から除きます。課題、親の行範囲、採点項目、上限、別の検証用コミットを先に決めます。
2. **基準を測る。** 同じ親と課題で独立に2回実装します。判定器は変更後の上流コードで全項目が成立することを確認します。目視で別解や誤採点があれば、判定器の変更理由を記録し全条件を再採点します。初回の評価結果も残します。
3. **重複する指摘だけを返す。** 失敗項目ごとにレビュアーが作成したテンプレートを1試行につき1回だけ適用します。tsumugi の review_feedback 抽出、規則ベースの提案生成、Claude 向け描画を通します。未知の指摘は人が確認します。全件一致なら追加提案なしで終了します。
4. **再実装する。** 同じ課題を新規セッションで2回実行します。過去の回答や正解コードを渡しません。項目ごとの成功数が増え、他に低下がない場合に改善とします。低下は回帰、変化なしは未改善です。総点だけで評価しません。
5. **原因を分ける。** 抜粋不足なら親の API を確認して指摘を具体化します。シグナル欠落・誤統合・提案の欠落が原因なら、最小の失敗テストを追加してから tsumugi 本体を1箇所ずつ修正します。修正前後で同じ保存済み指摘を再生し、全テストと別コミットで再確認します。正解のハードコードは禁止します。新しい本体で古いプロンプトが変わる場合は別 RUN にします。
6. **停止する。** この実験は再試行と追加修正を各1巡までとします。未解決、回帰、モデル変更、予算上限では結果を保存してレビューに戻します。無断の commit、push、公開、本体への自動適用は行いません。
7. **証拠を残す。** 対象と親 SHA、モデル、条件、判定器の版、試行ごとの成否、実際の差、追加指示、退行、未測定事項を記載します。無指示で十分な場合も掲載します。同じ課題での修正と、未知課題での再発防止を分けます。
