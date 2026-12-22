# tsumugi（紡ぎ）

[English](README.md) | **日本語**

tsumugi は、Claude Code・GitHub Copilot・Codex とのやり取りを手元で集め、繰り返しの指摘・依頼・失敗から、人がレビューする下書き（指示ファイル・スキル・hooks・CI ワークフロー・ハーネス設計レポート）を作るツールです。

| こんなとき | tsumugi が作る下書き |
|---|---|
| 同じ指摘を何度もしている | 指示ファイル（`.github/instructions/`。Claude Code 向けは `.claude/rules/`、Codex 向けは `AGENTS.md` への追記） |
| 同じ依頼を何度もしている | スキル（`.github/skills/`。Claude Code 向けは `.claude/skills/`、Codex 向けは `.agents/skills/`） |
| 同じコマンドが失敗して、別のコマンドで直している | 「AではなくBを使う」指示 |
| フォーマッタをかけてと何度も言っている | hook |
| エージェントが毎回ビルド・テストを手で回している | CI ワークフロー |

承認待ち・検証漏れ・文脈の圧迫・秘密情報の混入は、ハーネス設計レポートの所見になります。

指示ファイルとスキルをどのエージェント向けに書き出すかは `[outputs] agents` で選びます（既定は `["copilot"]`。[出力先](docs/review.ja.md#出力先)）。

```mermaid
flowchart LR
  A[エージェントの hooks と<br/>会話記録] --> B[(手元の SQLite<br/>マスク済み)]
  B --> C[シグナル<br/>規則ベース]
  C --> D[提案<br/>規則ベース / ローカルLLM / Copilot CLI]
  D --> E[人がレビュー<br/>CLI またはダッシュボード]
  E --> F[新規ファイル<br/>取消可能]
```

## クイックスタート

Python 3.10 以上が必要です（標準ライブラリのみ）。

```bash
git clone https://github.com/togakyo/tsumugi.git && cd tsumugi
python3 -m venv ~/.venvs/tsumugi && ~/.venvs/tsumugi/bin/pip install .
mkdir -p ~/.local/bin && ln -sf ~/.venvs/tsumugi/bin/tsumugi ~/.local/bin/tsumugi
tsumugi demo                  # サンプルの会話で一連の流れを見る
```

自分のリポジトリで:

```bash
tsumugi setup                 # Claude Code・Copilot・両方から選ぶ。変更内容を先に表示
tsumugi doctor                # エージェントで作業した後、記録が届いているか確認
tsumugi run                   # 分析して提案の下書きを作る
tsumugi today                 # 先に見るもの：直近7日間の状況、次の操作3件、改善成果
tsumugi dashboard             # ブラウザで確認（閲覧専用）。tsumugi list / show でも可
tsumugi accept <ID> --revision <SHA256>
tsumugi apply --id <ID> --mode write    # 新規ファイルを作成
tsumugi undo <適用ID>                    # 作成したファイルを取り消す
tsumugi audit                 # 既存の指示の重複・古い参照・長さを点検
tsumugi common                # 複数のプロジェクトに共通する指示・提案（ユーザー共通の指示の候補）
tsumugi agents                # Claude Code・Codex・Copilot ごとの作業の傾向（件数つき）
tsumugi mcp --show-config     # エージェントが作業中に tsumugi を参照（読み取り専用の MCP サーバー）
```

常駐させる方法は[常駐させる](docs/reference.ja.md#常駐させる)を参照してください。

## 既定で安全側

- 会話はディスクに書く前にマスクし、手元の SQLite にだけ保存します。
- 特定の版を承認して適用するまで、リポジトリは変わりません。作るのは新規ファイルだけで、上書きはせず、作ったものは取り消せます。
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

CLI・ダッシュボード・生成する内容の既定は日本語です。コマンドに `--lang en` を付けるか、ダッシュボード右上で English を選ぶか、`.tsumugi/config.toml` の `[general]` に `language = "en"` を設定すると英語になります。詳しくは[表示言語](docs/reference.ja.md#表示言語)を参照してください。

## 開発

```bash
make test        # 標準ライブラリの unittest（例: make test PY=python3.12）
make demo
```

ライセンス: MIT
