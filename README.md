# tsumugi（紡ぎ）

**日本語 / English** · 既定は日本語です。ダッシュボード右上の言語メニューで表示を切り替えられます。選択は開いている画面だけに反映されます。

Choose **English** in the dashboard header, or use `--lang en` for one command. Run `tsumugi --lang en --help` to see all commands in English. Use `--lang ja` to switch back.

```bash
tsumugi dashboard --lang en
tsumugi dashboard --all-projects --lang ja
tsumugi run --lang en
tsumugi handoff --lang en --stdout
```

プロジェクトの既定値は `.tsumugi/config.toml` の既存の `[general]` で変更します。全プロジェクト一覧にはグローバル設定を使います。初回の `init` や `setup` で `--lang en` を指定すると、新規設定にも英語を記録します。

To keep English for a project, edit the existing section in `.tsumugi/config.toml`. The all-projects dashboard starts in the global language. A new configuration created by `init` or `setup` uses the selected language.

```toml
[general]
language = "en"  # ja | en
```

既存の提案・会話・手書きメモ・差分は原文を保持します。新規の提案には生成時の言語を記録し、表示の切替で承認済みの出力が変わらないようにしています。既存の VS Code 用プロンプトは上書きしません。

Saved proposals, user notes and diffs keep their original text. Switching the interface does not change approved output or overwrite installed VS Code prompts.

## 概要

Claude Code や GitHub Copilot とのやり取りを手元で集め、**エージェント向けの指示文・スキル・hooks・CIでCopilotを使うワークフロー**の下書きと、**ハーネス設計レポート**を自動で作るツールです。

- 「同じ指摘を何度もしている」→ 指示ファイル（`.github/instructions/*.instructions.md`）
- 「同じ依頼を何度もしている」→ スキル（`.github/skills/*/SKILL.md`）
- 「同じコマンドが失敗して、別のコマンドで直している」→ 指示ファイル
- 「エージェントが毎回ビルド・テストを手で回している」→ CIワークフロー（GitHub Agentic Workflows / Actions + Copilot CLI）
- 「フォーマッタをかけてと何度も言っている」→ hook（指示より確実に強制）
- 承認待ち・検証漏れ・文脈の圧迫・秘密情報の混入 → ハーネス設計レポートの所見

生成物はすべて**下書き**です。人がレビューしてから取り込みます。

```mermaid
flowchart LR
  A[Claude Code / VS Code Copilot Chat / Copilot CLI] -- hooks --> B[capture<br/>マスクして記録]
  B --> C[(手元のSQLite)]
  G[PRのレビューコメント] -. gh .-> C
  C --> D[シグナル抽出<br/>規則ベース]
  D --> E[提案に変換<br/>ローカルLLM / Copilot CLI / 規則ベース / VS Codeのチャット]
  E --> F[下書き・ドラフトPR<br/>ハーネス設計レポート]
```

## 特徴

- **ログを手元から出さない**：会話はマスクしてから手元の SQLite に保存します。外に出るのは、人がレビューする提案（PR）だけです。
- **ローカルLLMで完結できる**：Ollama / LM Studio / Foundry Local など OpenAI 互換APIを直接呼べます。VS Code のチャットでローカルモデルを選んで仕上げることもできます。
- **小さなモデルでも動く設計**：集計・クラスタリング・候補出しは規則ベースで行い、LLMにはシグナル1件ずつ小さな質問を投げます。JSONが崩れても規則ベースの下書きに戻ります。
- **公式の仕組みだけで収集**：Copilot の hooks（VS Code と Copilot CLI で共通）を使います。非公開の保存形式を読むのは、過去分の取り込み（実験的）だけです。
- **ハーネス設計の観点で整理**：コンテキスト／ツールと権限／検証／人の介在／コスト／観測／安全の7観点（設定で差し替え可）でスコアカードを出します。

依存は Python 3.10+ の標準ライブラリのみです（3.10 では `tomli` を使います）。

## クイックスタート

### 1. インストール

```bash
git clone https://github.com/togakyo/tsumugi.git
cd tsumugi
python3 -m venv ~/.venvs/tsumugi
~/.venvs/tsumugi/bin/pip install .
mkdir -p ~/.local/bin && ln -sf ~/.venvs/tsumugi/bin/tsumugi ~/.local/bin/tsumugi
```

### 2. デモで流れを見る

サンプルの会話（架空の車載メディアプレーヤーのC++リポジトリ）で、収集から提案・レポートまでを一通り動かします。

```bash
tsumugi demo                                   # LLMなし（規則ベース）
tsumugi demo --engine openai --model qwen2.5-coder:7b   # ローカルLLM（Ollama）で
```

出力例は [docs/examples/HARNESS_REPORT.sample.md](docs/examples/HARNESS_REPORT.sample.md) にあります。

### 3. 自分のリポジトリで有効にする

```bash
cd ~/work/your-repo
tsumugi init
```

`init` は次のファイルを作ります。どれも `.git/info/exclude` に登録するので、**git には入りません**（チームに影響しません）。

| ファイル | 役割 |
|---|---|
| `.tsumugi/config.toml` | このリポジトリ用の設定 |
| `.github/hooks/tsumugi-capture.json` | 収集用 hooks（VS Code の Local / Copilot harness、Copilot CLI 共通の形式） |
| `.github/hooks/tsumugi-capture-copilot.json` | Copilot ランタイム専用イベント（失敗・エラー・承認要求・終了） |
| `.github/prompts/tsumugi-distill.prompt.md` / `.github/skills/tsumugi-distill/SKILL.md` | VS Code のチャットで仕上げるときに使う `/tsumugi-distill` |

あとは普段どおり Copilot を使い、記録されているかを確認します。

```bash
tsumugi status
```

#### Claude Code を使う場合や、追加するファイルを先に確認したい場合

`init` の代わりに `tsumugi setup` を実行すると、Claude Code、Copilot、両方のいずれかを選べます。表示された対象とファイルを確認し、`y` を入力すると設定を保存し、一時環境で収集をテストします。Enter で中止できます。

```bash
tsumugi setup --client claude-code --dry-run  # 変更予定だけを表示
tsumugi setup --client claude-code            # 確認して設定
tsumugi doctor                               # 新しいセッションで入力した後に実受信を確認
```

`--client` は `claude-code`、`copilot`、`both` に対応します。自動化では `--client` と `--yes` を併用できます。モノレポの一部を初めて登録するときは `--repo` で対象のサブフォルダを指定します。

- 選択した収集用 hooks を追加し、新しい設定ファイルの `hook_style` を選択に合わせます。既存の `config.toml` や選択しなかったクライアントの設定は残ります。
- 個人用の出力先が Git で追跡されている場合や、既存ファイルと衝突する場合は設定を中止します。ユーザー全体の hooks や常駐サービスは追加しません。

### 4. 提案を作る

```bash
tsumugi run            # 取り込み → 分析 → 提案 → .tsumugi/out/ に下書き → レポート
```

`.tsumugi/out/run-*/` の下書きを見て、使うものだけ取り込みます。`tsumugi list` と `tsumugi show <ID>` で確認し、`tsumugi accept <ID>` で現リビジョンを採用してから、`tsumugi apply --mode write --id <ID>` で新規ファイルだけを作成します。`--mode pr --id <ID>` はローカルブランチを作成し、明示的な `--publish` の場合だけ push / PR 作成を試みます。Hook / Workflow は下書きのみです。

### 5. 常駐させる

Linux（systemd）:

```bash
tsumugi systemd install
systemctl --user daemon-reload && systemctl --user enable --now tsumugi
journalctl --user -u tsumugi -f
```

macOS（launchd）:

```bash
tsumugi launchd install       # ~/Library/LaunchAgents/io.github.togakyo.tsumugi.plist を作る
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/io.github.togakyo.tsumugi.plist
tail -f ~/.local/share/tsumugi/daemon.log
```

止めるときは `launchctl bootout gui/$(id -u)/io.github.togakyo.tsumugi` です。異常終了したときは30秒後に起動し直します。内容の違う plist が既にあると上書きしないので、確認してから `--force` を付けます。

常駐プロセスは2分ごとに記録を取り込みます。前回から24時間以上たち、新しいプロンプトが10件以上たまったリポジトリについて、提案サイクルを回します（`[daemon]` で変更できます）。

## ローカルLLMで試す

### A. VS Code のチャットで仕上げる（設定不要）

VS Code のモデル選択でローカルモデル（Ollama / Foundry Local / 内蔵の on-device モデルなど）を選んだまま実行します。

```bash
tsumugi distill --engine vscode    # .tsumugi/digest.md を作る
# VS Code のチャットで /tsumugi-distill を実行 → .tsumugi/proposals.json ができる
tsumugi apply                      # 下書きとレポートを作る
```

VS Code 内蔵の on-device モデルのように外部APIを持たないモデルでも、この方法なら使えます。

### B. 常駐側から直接呼ぶ（自動化向け）

`.tsumugi/config.toml`：

```toml
[engine]
kind = "openai"
base_url = "http://localhost:11434/v1"   # Ollama。LM Studio は http://localhost:1234/v1
model = "qwen2.5-coder:7b"               # ollama list の名前
```

`tsumugi status` で接続を確認できます。`kind = "auto"` のままでも、`model` が設定されていて接続できれば使われます。接続できなければ規則ベースで続けます。

Copilot CLI が月間利用枠の超過を返すと、同じ生成処理では追加の問い合わせを止め、残りを規則ベースで処理します。`distill` と `run` は対象件数を警告し、次の実行では再度接続を試みます。新規提案の生成元は `heuristic`（規則ベース）、`copilot-cli`、または両方の組み合わせで表示されます。個々の生成元はレポートの提案一覧で確認できます。常駐処理で実行した場合も、直近の生成の内訳（生成元ごとの新規提案数と、利用枠超過や LLM エラーで規則ベースに切り替えたシグナル数）が `tsumugi status`、`status --all-projects`、ダッシュボード、引き継ぎファイルに表示されます。全シグナルが抑止されて何も生成しなかったサイクルでは、前回の内訳を残します。

If Copilot CLI reports that the monthly quota is exhausted, tsumugi stops sending requests for the current cycle and uses rules for the remaining signals. Check each proposal’s engine in the report. The next cycle tries Copilot again. The latest generation, including cycles run by the daemon, is summarized in `tsumugi status`, `status --all-projects`, the dashboard and handoff files: new proposals by source, and signals that fell back to rules because of the quota or LLM errors.

> **外部LLMへの送信は既定で禁止です。** `copilot-cli` や非ループバックの OpenAI 互換APIを使うにはユーザー管理のグローバル設定で `[engine] allow_external = true` と対応する `kind`・`base_url` の設定が必要です（リポジトリ側の `kind`・`base_url` も一致させるか削除します）。VS Codeへの手動ハンドオフは選択したモデルの送信設定を別途確認してください。

### VS Code の hooks について（重要）

- VS Code では、hooks は選択中の **harness** に従います。BYOK のローカルモデルは **Local harness** でそのまま使えます（2027年2月に削除予定）。**Copilot harness** で使うには `chat.agentHost.byokModels.enabled`（実験的）が必要です。
- tsumugi はどちらの harness でも拾えるように、PascalCase の共通イベントを1ファイルに、Copilot 専用イベントを別ファイルに分けて入れます。同じイベントが二重に届いた場合は、取り込み時に重複を除きます。
- hooks は VS Code ではプレビュー機能です。記録されないときは、ワークスペースの信頼、`chat.useHooks`、組織ポリシー（`ChatHooks`、BYOK ポリシー）を確認してください。
- Copilot CLI をどのリポジトリでも記録したい場合は、`tsumugi init --user-hooks` を使います。`~/.copilot/hooks/` に入り、登録したリポジトリの中の会話だけを記録します。

## コマンド

| コマンド | 内容 |
|---|---|
| `tsumugi init [--user-hooks] [--no-hooks] [--claude]` | リポジトリを登録し、設定・収集hooks・`/tsumugi-distill` を置く（`--claude` で Claude Code の収集hooksも入れる） |
| `tsumugi status` | 記録件数・hooks・エンジン接続・常駐の状態・直近のエラー |
| `tsumugi status --all-projects [--json]` | 登録した全プロジェクトの収集状態・未承認の提案数・最終記録と、推奨の提案（保存済みデータだけを読み、取り込みはしない） |
| `tsumugi handoff [--goal …] [--decision …] [--result …] [--next …] [--stdout]` | 他のエージェントに引き継ぐ `.tsumugi/HANDOFF.md` を作る（下記） |
| `tsumugi run [--engine …] [--mode stage]` | 1サイクル実行 |
| `tsumugi analyze` | シグナル抽出と `.tsumugi/digest.md` の作成だけ |
| `tsumugi distill [--engine …]` | 提案を `.tsumugi/proposals.json` に保存（シグナル由来でない提案と、承認済みで未適用の提案は残す） |
| `tsumugi doctor [--self-test]` | 通常は実際の受信件数を確認。`--self-test` では模擬イベントを一時環境で検査 |
| `tsumugi setup [--client …] [--dry-run]` | クライアントを選び、収集を設定して動作確認 |
| `tsumugi apply [--mode …] [--id ID / --all] [--publish] [--proposals FILE]` | 提案から下書き／PR／レポートを作る |
| `tsumugi report` | レポートだけ作り直す |
| `tsumugi reject <ID>` / `accept <ID>` | 提案を却下（同じシグナルは次回から出ない）／採用 |
| `tsumugi import --claude-code --codex [--all-projects]` | Claude Code（`~/.claude/projects`）・Codex（`~/.codex/sessions`）の会話記録から、このプロジェクトで作業したターンを取り込む（親フォルダで起動したセッションを含む） |
| `tsumugi import --copilot-sessions` | `~/.copilot/session-state` から過去分を取り込む（実験的） |
| `tsumugi import FILE…` | VS Code のチャットのエクスポート（JSON）や `copilot --share` の Markdown を取り込む |
| `tsumugi review-mine [--since-days N]` | マージ済みPRのレビューコメントを取り込む（`gh` が必要） |
| `tsumugi hooks install\|uninstall\|status [--scope workspace\|user\|all\|claude]` | 収集hooksの管理（`claude` は `.claude/settings.local.json`。`all` には含めない） |
| `tsumugi daemon [--once]` / `tsumugi systemd install` / `tsumugi launchd install` | 常駐（systemd は Linux、launchd は macOS） |
| `tsumugi ci scaffold` | GitHub 側で毎週レビュー指摘を集めてPRを作るワークフローの雛形 |
| `tsumugi demo [--engine …] [--model …]` | サンプルで試す |

## 何を見つけるか（シグナル）

| シグナル | 検出のしかた | 主な提案 |
|---|---|---|
| 繰り返しの指摘 | 「〜じゃなくて」「禁止」「必ず」「don't」などを含む文を、識別子・カタカナ語・漢字語の重なりでまとめる（2回以上） | 指示ファイル（対象ファイルは編集履歴から `applyTo` を推定）。フォーマッタ系なら hook |
| 既存の指示が効いていない | 上の指摘が既存の指示ファイルの記述と重なる | 対象を絞った指示として切り出す |
| 繰り返しの依頼 | 似たプロンプトが3回以上・2セッション以上 | スキル |
| ツールの失敗 | 同じコマンド／同じエラーの失敗が2回以上。直後に成功した別コマンドも記録 | 「AではなくBを使う」指示 |
| 承認待ち | 同じ操作の許可要求が3回以上 | 危険な操作（`git push` など）は「人が行う」指示、安全な操作は許可リスト |
| 検証漏れ | 最後の編集後にビルド／テストの成功が確認できないセッション。実行コマンドの先頭を `verify_patterns` と照合し、`make kit-check`・`python -m unittest`・`python test_*.py` も検証とみなす。`make -n test` や `echo "make test"` は除く | 「変更後は必ず検証」指示 |
| 繰り返しのコマンド | エージェントが同じビルド／テストを何度も手で実行。コマンドは先頭の準備の段（`cd … &&`・`date …;`・`mkdir -p … &&`・`VAR=… &&`）、`timeout 60`・`nohup` のような包むだけのコマンド、`git -C dir`・`make -s`・`python -I` のような実行の仕方だけを決めるオプション、リダイレクトを除いてまとめる。ループと `if` は本体の最初のコマンドで数える。`python - <<EOF`・`bash -c` のようなその場限りのスクリプトは数えない | CI ワークフロー |
| 文脈の圧迫 | コンテキスト圧縮や長いセッション | 所見（タスク分割・スキル化） |
| 秘密情報 | 保存前のマスクで見つかったトークン・鍵などの件数（メールアドレスと IP アドレス、`token: Optional …` のように値がただの単語のものはマスクするが数えない） | 所見 |
| レビュー指摘 | PR のレビューコメントで同じ趣旨が繰り返される | 指示ファイル |

詳しくは [docs/DESIGN.md](docs/DESIGN.md) を参照してください。

## CI との組み合わせ

- 生成される CI ワークフローは、既定で [GitHub Agentic Workflows](https://github.github.com/gh-aw/) 形式（`.github/workflows/tsumugi-*.md`）です。権限は読み取りのみで、書き込みは safe-outputs 経由になります。`gh aw compile` で `.lock.yml` を作ってからコミットしてください。
- gh-aw を使えない環境では `ci_style = "actions"` にします。Copilot CLI を直接呼ぶ通常の Actions YAML になり、`secrets.COPILOT_GITHUB_TOKEN` が必要です。
- `tsumugi ci scaffold` で作るワークフローは、GitHub 側で毎週マージ済みPRのレビュー指摘を集め、ドラフトPRで指示ファイルを提案します（GitHub 側で常駐させる版）。

## データの扱い

- 保存場所：`~/.local/share/tsumugi/`（SQLite・hooks の受信箱）、各リポジトリの `.tsumugi/`（digest・提案・下書き・レポート）。どちらも git に入りません。
- マスク：GitHub/OpenAI/AWS/Slack のトークン、秘密鍵、JWT、URL 内の認証情報、`password=` などの代入、メールアドレス、ホームディレクトリのパスを、**ディスクに書く前に**伏せます。社内固有のパターンは `[redact] extra_patterns` に追加できます。
- ツールの出力は既定で1,200文字に切り詰めます。`store_tool_results = "metadata"` にすると文字数だけを残します。
- 収集するのは登録したリポジトリ内の会話だけです。会話記録から取り込むとき（`agent_logs`）も、登録したプロジェクトで作業したターンだけを保存し、それ以外のターンは読むだけで保存しません。
- LLM に渡すのは、マスク済みの抜粋とシグナルの要約だけです。

## 既知の制約

- hooks のイベント形式は harness ごとに異なり、VS Code ではプレビューです。tsumugi は camelCase と snake_case の両方を受け付けますが、将来の変更で取りこぼす可能性があります。
- 応答本文は hooks に含まれないため、transcript のパスが渡されたときだけ参考として読みます（形式は非公開APIです）。
- hooks は、エージェントを起動したフォルダの設定からしか読み込まれません。複数のプロジェクトを入れた親フォルダで起動すると、プロジェクトの hooks は動きません。この場合は会話記録からの取り込み（下の「親フォルダで起動したセッションと Codex」）を使います。
- 規則ベースの下書きは、開発者の言い方をそのまま引用します。命令形に整えるのはLLMか人の役目です。
- `copilot-cli` エンジンの非対話オプションは Copilot CLI のバージョンによって変わる可能性があります。
- Linux / macOS 向けです（hooks のコマンドが sh 前提のため）。Windows は WSL で使ってください。

## ほかの選択肢との関係

- **Copilot Dreaming（GitHub 公式、プレビュー）**：過去のセッションとレビュー指摘からメモリを更新し、指示ファイルやスキルの変更をPRで提案します。ただし、セッション履歴の GitHub への同期、対応プランとモデル、実行ごとのクレジット消費が前提です。tsumugi は手元で完結し、CI・hooks・ハーネス設計レポートまで扱うので、併用できます。
- **Hermes Agent（Nous Research）**：「経験からスキルを自動で作る」学習ループの発想を借りています（シグナル → スキル化、定期実行）。tsumugi はシェル権限を持つ常駐エージェントを社内で動かすのではなく、既存の Copilot の周りのハーネスを育てる方向に絞っています。
- **kaizen-cli**：複数のコーディングエージェントのセッションを集めて振り返りを出す OSS（Rust, AGPL）です。tsumugi は Copilot 向けのカスタマイズファイルと CI の生成に特化しています。

## 開発

```bash
make test        # python -m unittest（標準ライブラリのみ）
make demo
```

ライセンス: MIT


## v0.2.0 安全性・操作性の変更

- `run` / daemon は stage のみ。`apply` の既定も stage です。旧 `outputs.mode` は CLI の自動適用には使いません。
- `apply --id ID` は複数指定可。write/pr は `--id` または `--all` が必須。却下済みや実行可能な提案は対象外になります。
- `list [--json]`、`show ID [--json]`、`doctor` が利用できます。`show` の差分はプレビューであり、既存ファイルの自動更新はしません。
- 下書きは `.tsumugi/out/run-*/` に毎回保存され、以前の下書きは削除しません。表示された出力先を使ってください。
- write は既存の異なるファイルを上書きせず、pr はベースに同名ファイルがある場合は停止します。詳細レポートはローカル保存のみです。
- `accept` / `reject` はリポジトリごとのレビュー状態です。採用は実行許可ではありません。適用状態は別管理です。
- 旧SQLiteは初回オープン時に自動移行します。移行前に daemon を停止し、データディレクトリをバックアップしてください。旧版の状態衝突で既に失われた情報は復元できません。
- `allow_external = true` はユーザー管理のグローバル設定にのみ記述し、生成された文章・コマンドは必ずレビューしてください。マスクは機密性を完全保証しません。
- 詳細な計画・既知の制約: [docs/ROADMAP.md](docs/ROADMAP.md)。


## v0.2.1 — 安全な適用と履歴管理

アップグレード前に daemon を止め、データディレクトリと `.tsumugi/` をバックアップしてください。SQLite の追加列・テーブルは自動移行されます。旧版の承認は内容と紐づいていないため、再レビューが必要です。

```bash
tsumugi list
tsumugi show <ID>
# show のリビジョンをコピーして指定すると、途中の内容変更を検知できます。
tsumugi accept <ID> --revision <SHA256>
tsumugi apply --id <ID> --mode write
tsumugi history
tsumugi undo <適用ID>
```

- CLI と標準の Python `apply()` は write/pr 前に現リビジョンの承認を要求します。内容・出力先・出力内容（生成日のみ除く）が変われば再承認です。内部の信頼済み呼び出しに限り `require_approval=False` が残ります。CLI には迂回オプションはありません。
- 未承認・却下・実行可能な提案を含む write/pr バッチは全体を中止します。既存ファイルが異なる場合も write バッチ全体を中止します。
- `undo` は v0.2.1 の write で新規作成した、内容が一致し Git 未追跡のファイルだけが対象です。既存同一ファイル、編集済み・Git 管理済みファイル、旧版の適用、PR/ブランチは対象外です。競合があれば全体を拒否します。強制終了や OS 障害時に完全なトランザクションは保証せず、`history` の `writing` / `undoing` / `failed` を確認して手動復旧してください。
- Hook/Workflow は引き続き stage のみ。許可リスト外・シェル構文を含むコマンドは提案として残し、ファイル生成を保留します。`ci_style=actions/both` の実行ファイル生成は安全性見直しのため停止しました。GH-AW の生成物も手動レビュー必須です。
- `hooks install/uninstall` は現在のテンプレートと異なるファイルを保護します。Python パス変更等で旧 hook が一致しない場合、バックアップ・確認後に手動で旧ファイルを移動して再インストールしてください。

グローバル設定（`~/.config/tsumugi/config.toml`、または `TSUMUGI_CONFIG_HOME/config.toml`）の例:

```toml
[engine]
kind = "openai"
base_url = "https://your-approved-service.example/v1"
allow_external = true
api_key_env = "APPROVED_LLM_TOKEN"

[policy]
allowed_commands = ["cmake --build build", "ctest --test-dir build"]
```

これは外部送信を許可したい場合の例です。ローカル利用では `allow_external=false` のままにしてください。コマンドの完全一致チェックは実行サンドボックスではありません。ビルドスクリプト等が行う動作までは検証しません。外部接続の同意はユーザーのグローバル設定に限られますが、プロキシ・サービス側の再送信や信頼できないリポジトリでの作業を完全に防ぐ機構ではありません。

ログ保持期間:

```bash
tsumugi clean             # 90日より古いDBイベントの削除件数プレビュー
tsumugi clean --days 60   # 60日を指定してプレビュー
tsumugi clean --days 60 --execute
```

明示削除後は同一リポジトリの古いイベントの再取り込みを日付で抑止します。既定期間は `[retention] event_days=90` で変更できます。自動削除・SQLiteの物理消去、元のCopilot履歴・inbox・生成レポート・下書き・バックアップの削除は行いません。

詳細: [docs/ROADMAP.md](docs/ROADMAP.md)。`docs/examples/` は旧版の説明用サンプルで、現版の既定ポリシーではHook/CIのファイルは生成保留となります。

## 複数プロジェクトの状況と引き継ぎ

```bash
tsumugi dashboard --all-projects
tsumugi status --all-projects --json
tsumugi handoff --goal "検証の安定化" --decision "無料枠内" --result "2回完走" --next "失敗理由を集計" --stdout
```

一覧は保存済みデータを使います。起動時に登録されていたプロジェクトを選べます。登録を解除すると詳細を取得できなくなります。通常の `dashboard` は単一プロジェクトに限定されます。直近7日間の hooks・会話記録からの入力を受信の目安とし、未受信と長期の無記録を区別します。

推奨は、低リスクで対象ファイルが未作成、関連シグナルの最大件数が3件以上、合計2セッション以上、生成時の確信度が0.5以上の未承認案です。件数は重複を避けるためシグナルごとの最大値を使います。実行制限や却下、適用済み、レポートのみの項目は参考情報です。推奨と、関連セッションのある未承認の要検討案を各5件まで表示します。確信度は効果の実測値ではありません。

引き継ぎは対象フォルダで実行します。`--stdout` を外すと `.tsumugi/HANDOFF.md`（既存なら日時付き）へ所有者のみ読み書きできる形で保存します。目的以外のメモは複数指定できます。会話や差分の本文は使わず、明示したメモ、Git の状態、収集・適用状況、確認候補を記載します。秘密情報を引数に入れず、共有前に内容を確認してください。

### 別のプロジェクトで適用例を再利用する

1. `tsumugi examples` または `tsumugi dashboard --all-projects` で登録先の適用例を探します。CLI の一覧とプレビューは `--json` にも対応します。
2. **取り込み先**の登録済みリポジトリで一覧にある `tsumugi examples --from <共有元キー> --id <提案ID>` を実行します。本文・対象範囲・出力先・既存ルールとの重複や矛盾の候補を確認してください。固有名詞や独自のコマンドが残る場合があります。
3. 取り込む場合だけプレビュー末尾の `--add` 付きコマンドを実行します。取り込み先の `.tsumugi/proposals.json` にリスク medium の未承認案を追加します。元の根拠・承認・会話履歴は移しません。内容を調整し、通常の手順で承認・適用してください。

一覧の対象は、現在の提案に残る低リスクの instruction・skill・prompt のうち、承認した版が適用中で、出力ファイルが適用時と一致するものです。適用済みでも効果があるとは限りません。直近の単独適用について、適用前後それぞれ編集セッション3件以上なら検証率、ツール呼び出し10件以上なら失敗率を比較します。比較できる指標が少なくとも1つ改善し、他に悪化がなければ「改善傾向」と表示します。件数は検証済み／編集セッションと失敗／呼び出しです。因果関係は判定しません。

### 改善傾向を次の提案に活かす

`tsumugi analyze` で、直近の単独適用が上記の条件を満たすと、同じプロジェクトの関連シグナルに「適用履歴（参考）」が付きます。`distill` と `run` の分析でも更新します。確認先はターミナルと `.tsumugi/digest.md` です。

- 同じシグナルの事例を優先し、なければ検証やツールなど共通の観点を持つ直近の事例を1件使います。規則ベース・LLMともに関連する候補を先に生成します。承認や適用は自動化しません。
- VS Code 用のダイジェストと LLM への入力には提案の種類・ID・適用前後の件数と注意書きを加えます。過去の提案本文や会話をこの履歴から転記しません。別プロジェクトには自動で共有しません。
- ローカルの SQLite に、計測中の直近分を含めて最大50件の対応情報と集計値を保持します。分析時に直近分を再評価し、改善が見られなくなれば参考から外します。次の適用後は前回の分析時点の集計を使います。適用取消、承認取消、対象ファイルの変更があれば次の分析で除外します。

### エージェント間で常に同じ引き継ぎファイルを使う

対象フォルダで初回だけ実行します。設定はプロジェクト単位でこの端末に保存されます。

```bash
tsumugi handoff --auto --goal "検証の安定化" --decision "無料枠内" --next "比較結果を確認"
```

次のエージェントには「作業前に `.tsumugi/HANDOFF.live.md` を読んでください」と伝えます。通常の `HANDOFF.md` と既存のメモは維持されます。

- ファイル上部の手書き欄は直接編集できます。手で書くメモはマスクされないため、秘密情報を含めないでください。自動更新の境界線以降は編集しないでください。
- Git の状態、イベント・入力件数、収集状況、提案・適用状況、確認候補は、CLI の分析・提案生成・レビュー・適用・取消、Web 操作の成功時、稼働中の daemon の巡回時に更新されます。変化がない場合は書き込みません。常駐処理は自動で起動しません。
- `tsumugi handoff --auto` で即時更新、`tsumugi handoff --stop-auto` でファイルを残して停止できます。再開は `--auto` だけを指定します。
- 自動生成部分が変更された場合は上書きせず警告します。必要な内容を別名で退避してから、再度 `--auto` を実行してください。自動更新の失敗によって承認や適用は取り消されません。

## ローカルWebダッシュボード（既定は閲覧専用）

```bash
tsumugi config-check      # 構文、既知設定の型・範囲を検証
tsumugi run --engine heuristic
tsumugi dashboard         # 127.0.0.1 の空きポートで起動し、ブラウザを開く
tsumugi dashboard --no-open --port 8765  # URLを自分で開く場合
tsumugi dashboard --all-projects          # 登録した全プロジェクトの一覧から選ぶ
tsumugi dashboard --allow-write           # 現在のプロジェクトで操作を有効化
tsumugi effects                           # 最新の適用前後を集計。--json も使用可
```

端末に表示する `http://127.0.0.1:<port>/#<token>` を同じPCのブラウザで開きます。URLのトークンを他人と共有しないでください。終了は Ctrl+C。ブラウザを自動で開けない環境では表示URLを手動で開きます。SSHポート転送や外部公開はサポートしません。

- 保存済みイベント数、最後の記録・分析、承認状態、実行ポリシーによる生成保留、未完了の適用台帳を一覧表示します。イベント数は全期間のDB保存件数であり、分析期間内の件数ではありません。
- 提案のタイトル・ID検索、種類・状態フィルター、根拠、リビジョン、生成予定ファイルの差分と既存ファイルとの競合を表示します。512 KB超の既存ファイルや通常ファイルでない対象の差分は表示せず競合扱いにします。
- 提案には優先度（推奨・要検討・参考情報）と理由を付けて並べます。推奨は、複数のセッションで繰り返し起き（3回以上）、リスクが低く、対象のファイルがまだ無いものだけです。hook・workflow・リスクの高いもの・既存ファイルを変えるものは要検討、観察の記録だけのもの・却下・適用済みは参考情報です。回数は根拠のシグナルのうち最大のもので、重複して足しません。`tsumugi list` と `show` にも同じ優先度が出ます。
- 収集状態は「受信済み」（7日以内に入力の記録あり）・「最近の記録なし」・「未確認」（入力の記録が一度もない）・「要確認」（設定の警告や未完了の適用）に分けます。静かなプロジェクトを止まっていると決めつけないため、最後の入力の時刻を根拠として示します。
- `--all-projects` では、起動時の登録一覧だけを選べます。クライアントから送られる値をパスとして扱わず、他のプロジェクトの提案や ID は混ざりません。
- 適用とレビューの履歴、hook設定の状態を確認できます。`更新` は保存済みデータの再読込であり、分析・ログ取り込みを実行しません。別のCLIやdaemonによる分析中はロック解放まで待つことがあります。
- 既定は閲覧専用です。`--allow-write` を明示すると、確認ダイアログを経て承認、承認取消、新規ファイルの作成、履歴からの適用取消ができます。`--all-projects` と併用すると登録先すべてが操作対象です。初回読込時に作業ディレクトリやSQLiteスキーマが初期化・移行される場合があります。
- 起動ごとのランダムなトークンをBearerヘッダーで要求し、127.0.0.1限定のbind、Host/Origin検査、CSP、no-store、フレーム埋込禁止、固定静的ファイルのみの配信を行います。トークンは現在のページのメモリのみ（URLフラグメントから除去）に保持します。ブラウザの再読込で失われるため画面内の「更新」を使い、再読込・別タブでは端末の元URLを開き直してください。同じPC上の悪意あるプロセス・ブラウザ拡張などに対する完全防御ではありません。
- CLI `list` / `show` / `history` は共通の `ReadService` を利用します。提案ファイル未生成時の `list` は空の一覧になります。不正な提案データはエラーにし、旧版の状態・適用ポリシーを維持します。

### 既存ルールとの照合とローカル適用

- 提案詳細と `tsumugi show` に、AGENTS.md、CLAUDE.md、Copilotの指示、Claudeのルール、スキルとの重複・矛盾候補を表示します。箇条書きの記号や句読点、明示的な肯定・否定表現を除いて行単位で比較します。対象範囲や例外の解釈は人が行います。候補は「要検討」に回し、既存ルールは変更しません。
- Webの操作はローカル限定です。認証に加え、同一Origin、CSRFトークン、明示確認を要求します。指示・スキル・プロンプトを一件ずつ承認して、同じ版の新規ファイルだけを作成できます。Hook・CIは下書きのみです。承認取消はファイルを残します。適用取消はその適用で作成した未編集・未追跡のファイルだけを対象にします。
- 履歴と `effects` は直近のローカル適用が有効な場合に、前後同じ長さ（最大各14日、ひとつ前の適用まで）の編集後の検証率・ツール失敗率と母数を保存済みデータから集計します。期間内で適用をまたぐセッションとID不明の記録を除きます。作業難度や収集状況の影響を含む参考値です。

### 承認の取消・設定エラー

```bash
tsumugi revoke <ID> --revision <SHA256>
```

現在のリビジョンが承認済みの場合のみ `pending` に戻します。適用済みファイルは変更せず、取消が必要なら別途 `undo` を使用します。却下された提案・シグナルの抑止解除機能ではありません。

設定ファイルが壊れている場合は既定値で続行せずエラーになります。既知設定の型（整数・真偽値・文字列・配列など）、許容値、範囲、カスタム正規表現を検証します。範囲外の値や数値文字列を使用していた場合は修正してください。hook入口は従来通り例外を握りつぶしてエラーを記録するため、設定が不正な間はイベントが収集されない可能性があります。`doctor` は未完了の適用台帳と不正なhook設定を警告しますが、自動復旧は行いません。

### イベントが届いているか確認する

登録したプロジェクトで、次の順に確認します。

1. `tsumugi doctor --self-test` で、現在の Python とプロジェクト設定を使い、模擬イベントを収集して、保存前のマスクと SQLite への取り込みを確認します。登録情報を一時環境にコピーするため、通常の inbox と DB は変わりません。設定ファイル内のコマンドは実行せず、LLM に接続しません。
2. Claude Code または Copilot で作業した後、`tsumugi doctor` で「hook経由の受信」が増えるか確認します。履歴のインポートとセルフテストはこの件数に含みません。0件のままなら、作業フォルダと `tsumugi hooks status` の設定先を確認してください。

レポートには分析期間内の hook イベント数が出ます。イベントが0件のときは、ファイルから分かる注意点を残し、判断できない項目を「未評価」とします。シグナルが0件のときは `run` と `distill` が保存済みの提案を保持します。`run` は既存の提案をレポートに表示し、下書きは作り直しません。VS Code への引き渡しは従来どおり利用できます。

### 検証範囲

自動テストは HTTP サーバーの認証・Host/Origin・操作拒否・差分・状態・履歴、サブフォルダの分離、初期設定、模擬イベントの収集と提案の保持を含みます。既存 DB は更新前に daemon を停止し、DB と `.tsumugi/` をバックアップしてください。

Claude Code CLI がある環境では `make test-claude` で実クライアントの収集を確認できます。一時リポジトリのサブフォルダで固定のテスト入力を使い、モデルの呼び出し前にローカルの hook で停止します。開始・入力・終了の受信、マスク、SQLite への取り込み、重複防止を確認します。通常の `make test` では Claude Code を起動しません。

ブラウザの描画・クリック・モバイル表示、実際の Copilot / VS Code からの受信、外部 LLM、実 GitHub PR は未検証です。

### Claude Code で使う

Claude Code の hooks も、tsumugi の収集形式（PascalCase のイベント名、snake_case のペイロード）で取り込めます。`tsumugi init --claude`（登録済みなら `tsumugi hooks install --scope claude`）で、`.claude/settings.local.json` に記録用の hooks を入れます。tsumugi が足すのは `tsumugi capture` だけを実行する hooks のまとまりで、ほかの設定やあなたの hooks には触れません。入れ直すと新しいコマンドに置き換わり、`hooks uninstall --scope claude` で取り外せます。JSON が壊れているときは書き換えずに止まります。このファイルは `.git/info/exclude` に登録するので、git には入りません。

- 棚卸しは `CLAUDE.md`・`AGENTS.md`、`.claude/rules/`（`paths:` を対象範囲として扱う）、`.claude/skills/`、`.claude/settings.json` の hooks も数えます。
- hook の提案を Claude Code 向けにするには、`.tsumugi/config.toml` で `[outputs] hook_style = "claude-code"`（両方なら `"both"`）にします。下書きは `.tsumugi/out/run-*/.claude/hooks/tsumugi-<slug>.hook.md` に出ます。中身は、`.claude/settings.json` に手でマージする JSON の断片と手順です。tsumugi が設定ファイルを書き換えることはありません。他の hook と同じく、`[policy] allowed_commands` に完全一致するコマンドだけが下書きになり、write / pr の対象にはなりません。
- リポジトリがホームディレクトリの下にあると、保存前のマスクでファイルのパスが `~/…` になります。編集履歴から対象範囲（`applyTo`）を推定するときは、この形も相対パスに直します。

### 親フォルダで起動したセッションと Codex

VS Code で複数のプロジェクトを入れたフォルダを開いてエージェントを起動すると、作業ディレクトリはその親フォルダになります。Claude Code は起動したフォルダの `.claude/settings*.json` しか読まないので、プロジェクトに入れた収集用の hooks は動きません。Codex の hooks には tsumugi は対応していません。どちらの作業も、エージェント自身の会話記録からなら取り込めます。

```bash
tsumugi import --claude-code --codex              # このプロジェクトの分だけ
tsumugi import --claude-code --codex --all-projects   # 登録済みの全プロジェクト
```

常に取り込むなら `.tsumugi/config.toml` に書きます。`run`・`daemon`・`doctor` のたびに、変わった記録だけを読み直します。

```toml
[collect]
agent_logs = ["claude-code", "codex"]
```

- 会話記録はターン（プロンプトと、次のプロンプトまでの作業）ごとに振り分けます。ツール呼び出しが触れたパス（ファイルのパス・コマンド・Codex の `workdir`）を、登録したプロジェクト・それ以外の git リポジトリ・起動したフォルダの直下のフォルダに分けて数え、登録したプロジェクトがいちばん多いターンだけを保存します。未登録のリポジトリ（たとえば tsumugi 自身）の作業で、登録したプロジェクトの名前が出てくるだけのターンは入りません。ツール呼び出しのないターンは、そのとき登録したプロジェクトの中にいた場合だけ入ります。
- 書き込む内容（`Write` の本文、`Edit` の置換前後の文字列）に含まれるパスは数えません。`bin` を含むパス（実行したプログラム）も数えません。
- hooks で記録済みの Claude Code のセッションは取り込みません（同じ作業を二重に数えないため）。Codex の承認判定などのサブエージェントのセッションも除きます。
- Codex が実行 ID を返した長時間コマンドは、同じ会話内の `write_stdin` で終了コードを確認してから、開始したターンに1回だけ記録します。途中経過は検証成功に含めません。この変更後の初回取り込みでは対象期間の Codex ログを読み直します。旧版が保存した途中経過は、識別できる範囲で集計から除きます。
- 保存の前に、hooks と同じマスクと切り詰めをかけます。
- `tsumugi doctor` は、取り込んでいない記録にこのプロジェクトのターンがあると、件数と作業フォルダを示して警告します。
- 会話記録の形式は公開された API ではありません。読めない記録は飛ばします。

### 他のエージェントに引き継ぐ

```bash
tsumugi handoff --goal "案2の比較" --decision "課金しない" --result "案2は採用保留" --next "基準を取り直す" --stdout
tsumugi handoff --goal …   # .tsumugi/HANDOFF.md に保存（すでにあれば時刻つきの別名で保存）
```

- 作業目的・決定事項・結果・次の作業は、指定した内容だけを使います（会話の記録から推測して書きません）。マスクをかけ、URL は伏せます。
- 自動で入るのは、Git の HEAD と対象フォルダの変更件数（ファイル名は書かない）、収集状態、提案の件数、確認候補の提案（最大5件）です。
- 既存の `HANDOFF.md` は上書きせず、シンボリックリンクはたどりません。権限は本人だけが読める 600 です。

### モノレポのサブフォルダで使う

コンペごとのフォルダのように、git リポジトリの中のサブフォルダを1つのプロジェクトとして登録できます。

```bash
tsumugi init --claude --no-hooks --repo ~/work/kaggle/004_my-comp
```

- `.tsumugi/` や収集用の hooks は、そのフォルダの中に置きます。除外の設定はリポジトリの最上位の `.git/info/exclude` に、そのフォルダに限って（`/004_my-comp/.tsumugi/` のように）書きます。サブフォルダに `.git` を作ることはありません。
- 登録したフォルダの中で実行した `tsumugi run` などは、そのフォルダを対象にします（登録済みのプロジェクトのうち、いちばん内側のもの）。記録も同じ規則で振り分けます。
- `tsumugi dashboard` は Git のルートのほか、登録済みのサブフォルダでも起動できます。親のプロジェクトの提案は表示しません。
- 棚卸しはそのフォルダの `CLAUDE.md`・`.claude/` などを見ます。PR モードのブランチでは、ファイルをそのフォルダの下に置きます。
