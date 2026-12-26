# tsumugi（紡ぎ）

[English](README.md) | **日本語**

[評価結果](docs/benchmarks.md) · [Git 履歴による再実装](docs/history-replay.md) · [未使用の変更での比較](docs/history-02.md) · [古い規則の検出](docs/stale-01.md) · [Agent 引き継ぎ](docs/evaluation-handoff.md) · [ロードマップ](docs/ROADMAP.md) · [OSS・論文調査と改善方針](docs/research-2026-12.md)

**AI への「進めて」を減らすツールです。** Claude Code や Codex との会話を手元で数え、あなたが何回「続行ボタン」になっていたかを示し、減らすための指示を1つずつ提案します。

```text
$ tsumugi
あなたの依頼の 75% は「進めて」のような一言でした。
██████████████████░░░░░░  12/16 件 · 直近 30 日 · 4 セッション
```

（サンプルの会話での表示例）続けて `y` を押すと、設定、過去の会話の取り込み、提案の確認、適用まで進みます。適用した指示は取り消せます。数えるだけなら何も保存せず、外部にも送信しません。

繰り返しの指摘・依頼・失敗からは、指示ファイル・スキル・hooks・CI ワークフローの下書きも作ります。

仕様変更の前に `tsumugi preflight --task "oldFactoryを廃止"` を実行すると、古い指示と衝突しそうな行を確認できます。変更後は `tsumugi audit` で、消えたコードを参照する指示を探せます。削除・置換は共通のコード名などを手がかりにします。[公開PR 712件での検証](docs/preflight-03.md)では日本語23行中2行、英語4行中1行が実際の衝突と判定されました。警告は少なく、一般語による誤警告や見逃しもあります。その後の絞り込みで、[別の日本語PR 776件](docs/preflight-04.md)の誤警告は12行から3行に減りましたが、正しい警告は前後とも0件でした。[使い方](docs/review.ja.md#preflight)

| こんなとき | tsumugi が作る下書き |
|---|---|
| 同じ指摘を何度もしている | 指示ファイル（`.github/instructions/`。Claude Code 向けは `.claude/rules/`、Codex 向けは `AGENTS.md` への追記） |
| 同じ依頼を何度もしている | スキル（`.github/skills/`。Claude Code 向けは `.claude/skills/`、Codex 向けは `.agents/skills/`） |
| 同じコマンドが失敗して、別のコマンドで直している | 「AではなくBを使う」指示 |
| フォーマッタをかけてと何度も言っている | hook |
| エージェントが毎回ビルド・テストを手で回している | CI ワークフロー |

承認待ち・検証漏れ・文脈の圧迫・秘密情報の混入は、ハーネス設計レポートの所見になります。

指示ファイルとスキルをどのエージェント向けに書き出すかは `[outputs] agents` で選びます（設定時に選んだエージェントに合わせます。[出力先](docs/review.ja.md#出力先)）。

```mermaid
flowchart LR
  A[エージェントの hooks と<br/>会話記録] --> B[(手元の SQLite<br/>マスク済み)]
  B --> C[シグナル<br/>規則ベース]
  C --> D[提案<br/>規則ベース / ローカルLLM / Copilot CLI]
  D --> E[人がレビュー<br/>CLI またはダッシュボード]
  E --> F[新規ファイル<br/>取消可能]
```

## クイックスタート

Python 3.10 以上が必要です（3.10 では tomli も使用します）。

```bash
git clone https://github.com/togakyo/tsumugi.git && cd tsumugi
python3 -m venv ~/.venvs/tsumugi && ~/.venvs/tsumugi/bin/pip install .
mkdir -p ~/.local/bin && ln -sf ~/.venvs/tsumugi/bin/tsumugi ~/.local/bin/tsumugi
tsumugi demo                  # サンプルの会話で一連の流れを見る
```

自分のリポジトリで:

```bash
tsumugi                       # 現状の表示 → 設定 → 提案の確認 → 適用。確認するまで何も書き込まない
tsumugi undo <適用ID>          # 適用した指示を取り消す
tsumugi uninstall             # 収集をやめる（保存した記録は残る）
```

ふだんは引数なしの `tsumugi` だけで足ります。2週間ほどしてからもう一度実行すると、比べられるだけの記録があれば、適用の前後の変化を表示します。

<details>
<summary>個別のコマンド</summary>

```bash
tsumugi setup                 # Claude Code・Copilot・両方から選んで設定
tsumugi doctor                # 記録が届いているか診断
tsumugi run                   # 分析して提案の下書きを作る
tsumugi today                 # 直近7日間の状況、次の操作3件、改善成果
tsumugi dashboard             # ブラウザで確認（閲覧専用）。tsumugi list / show でも可
tsumugi accept <ID> --revision <SHA256>
tsumugi apply --id <ID> --mode write    # 承認した提案を書き込む
tsumugi audit                 # 既存の指示の重複・古い参照・消えたコード・長さを点検
tsumugi audit-review ID preview  # 該当行を確認し、維持・非表示・保留を判断
tsumugi common                # 複数のプロジェクトに共通する指示・提案
tsumugi agents                # エージェントごとの作業の傾向（件数つき）
tsumugi mcp --show-config     # エージェントが作業中に参照する読み取り専用の MCP サーバー
```

</details>

常駐させる方法は[常駐させる](docs/reference.ja.md#常駐させる)を参照してください。

## 既定で安全側

- 会話はディスクに書く前にマスクし、手元の SQLite にだけ保存します。
- 提案は版ごとに承認して適用します。ローカルでは新規ファイルを作成するか、AGENTS.md に管理対象のブロックを追記します。[取り消しの条件](docs/review.ja.md)も確認してください。
- hooks と CI ワークフローは常に下書きです。
- 外部の LLM（Copilot CLI、リモートの API）への送信は、グローバル設定で許可するまで無効です。
- ダッシュボードは `--allow-write` を付けない限り閲覧専用で、127.0.0.1 だけで待ち受け、起動ごとのトークンを要求します。

## ドキュメント

| ガイド | 内容 |
|---|---|
| [提案のレビューとダッシュボード](docs/review.ja.md) | 優先度、事前評価、承認、適用・取消、却下・保留、効果と再発、Web ダッシュボード、今日の改善、ルールの健康診断、エージェント別の傾向 |
| [会話の収集](docs/collection.ja.md) | `setup` と `init`、VS Code・Claude Code の hooks、Claude Code・Codex の会話記録の取り込み、モノレポ、受信の確認 |
| [LLM エンジン](docs/engines.ja.md) | 規則ベース、ローカルLLM、VS Code のチャット、Copilot CLI、外部送信、利用枠超過時の切り替え |
| [複数プロジェクトと引き継ぎ](docs/projects.ja.md) | 全プロジェクト一覧、プロジェクト共通の指示、適用例の再利用、改善傾向、引き継ぎファイル、MCP サーバー |
| [リファレンス](docs/reference.ja.md) | コマンド、表示言語、設定、常駐、シグナル、データの扱い、CI、既知の制約 |
| [設計](docs/DESIGN.md)・[ロードマップ](docs/ROADMAP.md) | 設計メモと計画 |

## 表示言語

表示は OS の言語に合わせ、日本語以外の環境では英語になります。設定時の言語はプロジェクトに残ります。コマンドに `--lang en` を付けるか、ダッシュボード右上で English を選ぶか、`.tsumugi/config.toml` の `[general]` に `language = "en"` を設定すると英語になります。詳しくは[表示言語](docs/reference.ja.md#表示言語)を参照してください。

## 生成した指示は役立つか

[合成課題の18試行](docs/benchmarks.md)で、Codex と Claude Code が規約を守ったのは指示なしで6回中3回、手書きと生成指示ではそれぞれ6回中6回でした。各課題・各条件・各エージェントにつき1試行です。

[OSS の3件の変更を再実装した実験](docs/history-replay.md)では、Claude Code の車載コードの一致項目が初回の14件中6件から、指摘を2回反映した後に13件に増えました。権限注釈の違いが1件残りました。同じ課題での静的な比較です。

[AndroidX の検証](docs/history-02.md)では、生成した指示が旧 API の削除を妨げました。[同じ課題で矛盾を警告](docs/validation-03.md)すると、削除できた回数は以前の 0/3 から 3/3 になりました。1モデル・既知の1課題で、ビルドは未検証です。

[別の3課題での24試行](docs/history-04.md)では、Claude Code と Codex は4条件すべてで変更内容と既存制約のチェックに合格しました。行を指定した警告が汎用の注意文を上回る結果は得られませんでした。Claude Code の3件で出力に Markdown の囲みが付きました。

[AndroidX と Simplenote の追加24試行](docs/history-06.md)では、複数ファイルの変更を検証しました。車載で全項目を満たした回数は行指定の警告2/2、汎用注意文1/2でした。事前の改善条件は両分野とも未達で、ウィジェットの採点では記法の違いを旧処理の残存と誤判定した例も公開しています。[history-07](docs/history-07.md) では、同じプロンプトで新たに36回を実行しました。採点には、撤回と記法を分けて判定する、独立レビュー済みの基準を使いました。車載では、注意文があると6/6が古い状態を撤回し、指示なしでは1/3でした。行指定と汎用は同点です。ウィジェットの9回答はすべて古い置換を撤回しましたが、指定の if 文を使った回答はありませんでした。

[監査の再測定](docs/validation-03.md)では、以前の17件中16件と追加5件で全候補を30秒以内に照合できました。残る1件は上限で未検査の件数を表示します。[検出結果を伏せたラベル付け](docs/stale-03.md)では、開発に使ったリポジトリの古い記述8件中6件を指摘し、候補に対応した指摘7件中6件が正しいものでした。検証用の5件には古い記述がなく、新しいリポジトリでの精度は未測定です。

`make evidence` で公開記録（[history-01](docs/history-evidence.json)、[history-02](docs/history-02-evidence.json)）の集計、`make eval` でオフラインテストを実行できます。[実モデル評価](evals/README.md)は外部 CLI を直接呼び出し、利用枠を消費します。改善作業を再開する際は[共通の引き継ぎ資料](docs/evaluation-handoff.md)を参照してください。

[手元での比較](evals/README.md#保守者の確認負担を測る任意オフライン)では、監査の修正案を最初から表示する場合と必要時に開く場合を試せます。両方に対象があったのは[22件中5件](docs/review-continuity.md#表示方法を比較できる件数)で、保守者の判断時間はまだ測定していません。

## 3文で参加する

[どの言語でも例を募集しています](CONTRIBUTING.md#検出例を送る)。指示を1つ、警告が必要な依頼と不要な依頼を1つずつ用意してください。`make pairs` はモデル契約なしで実行できます。この方法で、日本語の空白による見逃しを2件修正しました。

[直近の形式指定の実験](docs/history-05.md)では、コードのみを返した回数が依頼直後の指定で5/6、末尾の指定で6/6でした。差は1件のため既定設定は維持します。

## 開発

```bash
make test        # 標準ライブラリの unittest（例: make test PY=python3.12）
make demo
```

ライセンス: MIT
