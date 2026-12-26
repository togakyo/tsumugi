# リファレンス

[← tsumugi](../README.ja.md) · [English](reference.md) | **日本語**

## コマンド

| コマンド | 内容 |
|---|---|
| `tsumugi setup [--client …] [--dry-run] [--yes]` | クライアントを選び、収集を設定して動作確認 |
| `tsumugi init [--user-hooks] [--no-hooks] [--claude]` | リポジトリを登録し、設定・収集hooks・`/tsumugi-distill` を置く |
| `tsumugi status [--all-projects] [--json]` | 記録件数・hooks・エンジン接続・常駐・直近の提案生成。`--all-projects` は全プロジェクトの保存済みの状況 |
| `tsumugi doctor [--self-test]` | 実際の受信件数と設定を診断。`--self-test` は模擬イベントを一時環境で検査 |
| `tsumugi run [--engine …] [--force]` | 取り込み → 分析 → 提案 → 下書き → レポートを1回実行 |
| `tsumugi analyze` | シグナル抽出と `.tsumugi/digest.md` の作成だけ |
| `tsumugi distill [--engine …] [--force]` | 提案を `.tsumugi/proposals.json` に保存。`--force` は前回の LLM の結果を再利用せずに問い合わせる |
| `tsumugi apply [--mode stage\|write\|pr] [--id ID… / --all] [--publish] [--proposals FILE]` | 提案から下書き／新規ファイル／PR とレポートを作る |
| `tsumugi report` | レポートだけ作り直す |
| `tsumugi list [--json]` / `show <ID> [--json]` | 提案の一覧 / 根拠・事前評価・差分・リビジョン |
| `tsumugi accept <ID> [--revision …]` / `revoke <ID> [--revision …]` | 承認 / 承認取消 |
| `tsumugi reject <ID> [--reason covered\|unneeded\|false-signal\|poor]` | 却下。`poor` はシグナルを残して別の提案を求める |
| `tsumugi snooze <ID> [--days N]` / `restore <ID>` / `list --rejected` | 保留 / 却下・保留の取消 / 却下・保留中の一覧 |
| `tsumugi history` / `undo <適用ID>` | レビューと適用の履歴 / 作成したファイルの取消 |
| `tsumugi today [--json]` | 今日の改善：直近7日間の状況、次の操作（最大3件）、最近の改善成果（保存済みデータのみ） |
| `tsumugi preflight (--task TEXT or --stdin) [--json]` | [作業依頼と指示の矛盾候補](review.ja.md#preflight)を行番号で表示 |
| `tsumugi audit [--json]` | ルールの健康診断：重複・矛盾・削除されたファイル・コードから消えた名前・古いコマンド・文脈の量（変更はしない） |
| `tsumugi effects [--json]` | 直近の適用前後の検証率・失敗率と、適用した提案ごとの再発 |
| `tsumugi dashboard [--all-projects] [--allow-write] [--port N] [--no-open]` | ローカル Web ダッシュボード |
| `tsumugi agents [--days N] [--all-projects] [--json]` | エージェント別の傾向：編集後の検証率・ツール失敗率・同じ指摘の繰り返し・確認や継続だけの入力（件数つき、変更はしない） |
| `tsumugi mcp [--show-config]` | エージェント向けの読み取り専用 MCP サーバー（stdio）。`--show-config` で Claude Code・Codex・Copilot CLI への登録設定を表示 |
| `tsumugi common [--json]` | 複数の登録プロジェクトに共通する指示・提案と、各エージェントのユーザー共通の指示ファイルの場所（変更はしない） |
| `tsumugi examples [--from KEY --id ID [--add TOKEN]] [--json]` | 他のプロジェクトの適用例の一覧・プレビュー・取り込み |
| `tsumugi handoff [--goal …] [--decision …] [--result …] [--next …] [--stdout \| --auto \| --stop-auto]` | 引き継ぎファイルの作成・自動更新 |
| `tsumugi import --claude-code --codex [--all-projects]` / `--copilot-sessions` / `FILE…` | 会話記録やエクスポートの取り込み |
| `tsumugi review-mine [--since-days N]` | マージ済みPRのレビューコメントを取り込む（`gh` が必要） |
| `tsumugi` | 引数なし。「進めて」のような一言の割合を表示し、設定・取り込み・提案の確認・適用まで続ける。端末以外では表示だけ |
| `tsumugi uninstall [--repo PATH] [--dry-run\|--yes]` | 収集をやめる。全プロジェクトの hooks、ユーザー共通の hook、常駐を外す。保存した記録と適用したファイルは残す。`--repo` で1つに絞る |
| `tsumugi hooks install\|uninstall\|status [--scope workspace\|user\|all\|claude]` | 収集hooksの管理（`claude` は `.claude/settings.local.json`。`all` には含めない） |
| `tsumugi daemon [--once]` / `systemd install` / `launchd install` | 常駐（systemd は Linux、launchd は macOS） |
| `tsumugi clean [--days N] [--execute]` | 古いイベントの削除（既定はプレビュー） |
| `tsumugi config-check` | 設定の構文・型・範囲を検証（外部接続なし） |
| `tsumugi ci scaffold` | GitHub 側で毎週レビュー指摘を集めて PR を作るワークフローの雛形 |
| `tsumugi demo [--engine …] [--model …]` | サンプルで試す |

`--lang ja|en` はすべてのコマンドで、`--repo PATH`（既定はカレントディレクトリのリポジトリ）はリポジトリを対象にするコマンドで指定できます。

## 表示言語

表示は OS の言語に合わせ、日本語以外の環境では英語になります（`TSUMUGI_LANG=ja` か `en` でも指定できます）。設定時の言語は `.tsumugi/config.toml` に残り、以後はそれを使います。変えるには、ダッシュボード右上の言語メニューで切り替えるか、コマンドごとに `--lang en` を付けます。`tsumugi --lang en --help` で全コマンドの説明を英語で表示します。`--lang ja` で日本語に戻ります。

```bash
tsumugi dashboard --lang en
tsumugi dashboard --all-projects --lang ja
tsumugi run --lang en
tsumugi handoff --lang en --stdout
```

プロジェクトの既定値は `.tsumugi/config.toml` の既存の `[general]` で変更します。全プロジェクト一覧にはグローバル設定を使います。初回の `init` や `setup` で `--lang en` を指定すると、新規設定にも英語を記録します。ダッシュボードの言語メニューの選択は、開いている画面だけに反映されます。

```toml
[general]
language = "en"  # ja | en
```

既存の提案・会話・手書きメモ・差分は原文を保持します。新規の提案には生成時の言語を記録し、表示の切替で承認済みの出力が変わらないようにしています。既存の VS Code 用プロンプトは上書きしません。

## 設定

設定はリポジトリごとの `.tsumugi/config.toml` と、ユーザー管理のグローバル設定（`~/.config/tsumugi/config.toml`、または `$TSUMUGI_CONFIG_HOME/config.toml`）です。外部送信の許可（`allow_external`）、`copilot_binary`、`api_key_env`、`[policy]` はグローバル設定だけが有効です。

外部のOpenAI互換サービスへの送信を許可する例:

```toml
[engine]
kind = "openai"
base_url = "https://your-approved-service.example/v1"
allow_external = true
api_key_env = "APPROVED_LLM_TOKEN"

[policy]
allowed_commands = ["cmake --build build", "ctest --test-dir build"]
```

ローカル利用では `allow_external = false` のままにしてください。コマンドの完全一致チェックは実行サンドボックスではなく、ビルドスクリプト等が行う動作までは検証しません。プロキシ・サービス側の再送信や、信頼できないリポジトリでの作業を完全に防ぐ仕組みではありません。生成された文章・コマンドは必ずレビューしてください。

- **設定の検証**：設定ファイルが壊れている場合は既定値で続行せずエラーになります。既知設定の型・許容値・範囲・カスタム正規表現を検証します（`tsumugi config-check`）。hook の入口は例外を握りつぶしてエラーを記録するため、設定が不正な間はイベントが収集されない可能性があります。
- **ログの保持**：`tsumugi clean` は90日（`[retention] event_days`）より古いイベントの削除件数をプレビューし、`--execute` で削除します。明示削除後は同じリポジトリの古いイベントの再取り込みを日付で抑止します。自動削除、SQLite の物理消去、元の会話履歴・inbox・レポート・下書き・バックアップの削除は行いません。
- **アップグレード**：アップグレード前に daemon を止め、データディレクトリと `.tsumugi/` をバックアップしてください。SQLite の追加列・テーブルは自動移行されます。旧版（v0.2.1 より前）の承認は内容と紐づいていないため、再レビューが必要です。

## 常駐させる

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

常駐プロセスは2分ごとに記録を取り込みます。前回から24時間以上たち、新しいプロンプトが10件以上たまったリポジトリについて、提案サイクルを回します（`[daemon]` で変更できます）。常駐の提案サイクルは下書き（stage）だけを作り、ファイルを適用しません。

## 何を見つけるか（シグナル）

| シグナル | 検出のしかた | 主な提案 |
|---|---|---|
| 繰り返しの指摘 | 「〜じゃなくて」「禁止」「必ず」「don't」などを含む文を、識別子・カタカナ語・漢字語の重なりでまとめる（2回以上） | 指示ファイル（対象ファイルは編集履歴から `applyTo` を推定）。フォーマッタ系なら hook |
| 既存の指示が効いていない | 上の指摘が既存の指示ファイルの記述と重なる | 対象を絞った指示として切り出す |
| 繰り返しの依頼 | 似たプロンプトが3回以上・2セッション以上 | スキル |
| ツールの失敗 | 同じコマンド／同じエラーの失敗が2回以上。直後に成功した別コマンドも記録 | 「AではなくBを使う」指示 |
| 承認待ち | 同じ操作の許可要求が3回以上 | 危険な操作（`git push` など）は「人が行う」指示、安全な操作は許可リスト |
| 検証漏れ | 最後の編集後にビルド／テストの成功が確認できないセッション。実行コマンドの先頭を `verify_patterns` と照合し、`make kit-check`・`python -m unittest`・`python test_*.py` も検証とみなす。`make -n test` や `echo "make test"` は除く | 「変更後は必ず検証」指示 |
| 繰り返しのコマンド | エージェントが同じビルド／テストを何度も手で実行。準備の段（`cd … &&`・`mkdir -p … &&` など）、包むだけのコマンド（`timeout 60`・`nohup`）、実行の仕方だけを決めるオプション、リダイレクトを除いてまとめる。`python - <<EOF`・`bash -c` のようなその場限りのスクリプトは数えない | CI ワークフロー |
| 文脈の圧迫 | コンテキスト圧縮や長いセッション | 所見（タスク分割・スキル化） |
| 秘密情報 | 保存前のマスクで見つかったトークン・鍵などの件数（メールアドレスと IP アドレス、値がただの単語のものはマスクするが数えない） | 所見 |
| レビュー指摘 | PR のレビューコメントで同じ趣旨が繰り返される | 指示ファイル |
| 確認・継続だけの指示 | 「OK」「続けて」「進めてください」のような承認・続行だけ、テストやビルドを頼むだけ、コミットや push を頼むだけのプロンプトが5件以上・全体の1割以上・2セッション以上。疲れて同じ指示を送るときや、AI が予測した次の指示をそのまま送るときに多い形で、依頼（スキル）や指摘としては扱わない | 「確認を求めずに区切りまで進める」指示（取り消しにくい操作の前だけ確認、テストは自分で実行、テストが通ればコミット） |

ハーネス設計レポートでは、コンテキスト／ツールと権限／検証／人の介在／コスト／観測／安全の7観点（設定で差し替え可）でスコアカードも出します。サンプル: [examples/HARNESS_REPORT.sample.md](examples/HARNESS_REPORT.sample.md)（旧版のサンプルです。現版では Hook/CI のファイルは生成保留になります）。詳しくは [DESIGN.md](DESIGN.md) を参照してください。

## データの扱い

- 保存場所：`~/.local/share/tsumugi/`（SQLite・hooks の受信箱）、各リポジトリの `.tsumugi/`（digest・提案・下書き・レポート）。どちらも git に入りません。
- マスク：GitHub/OpenAI/AWS/Slack のトークン、秘密鍵、JWT、URL 内の認証情報、`password=` などの代入、メールアドレス、ホームディレクトリのパスを、**ディスクに書く前に**伏せます。社内固有のパターンは `[redact] extra_patterns` に追加できます。マスクは機密性を完全には保証しません。
- ツールの出力は既定で1,200文字に切り詰めます。`store_tool_results = "metadata"` にすると文字数だけを残します。
- 収集するのは登録したリポジトリ内の会話だけです。会話記録から取り込むときも、登録したプロジェクトで作業したターンだけを保存し、それ以外のターンは読むだけで保存しません。
- LLM に渡すのは、マスク済みの抜粋とシグナルの要約だけです。

## CI との組み合わせ

- 生成される CI ワークフローは、既定で [GitHub Agentic Workflows](https://github.github.com/gh-aw/) 形式（`.github/workflows/tsumugi-*.md`）です。権限は読み取りのみで、書き込みは safe-outputs 経由になります。`gh aw compile` で `.lock.yml` を作ってからコミットしてください。
- gh-aw を使えない環境では `ci_style = "actions"` にします。Copilot CLI を直接呼ぶ通常の Actions YAML になり、`secrets.COPILOT_GITHUB_TOKEN` が必要です。
- `tsumugi ci scaffold` で作るワークフローは、GitHub 側で毎週マージ済みPRのレビュー指摘を集め、ドラフトPRで指示ファイルを提案します（GitHub 側で常駐させる版）。

## 既知の制約と検証範囲

- hooks のイベント形式は harness ごとに異なり、VS Code ではプレビューです。tsumugi は camelCase と snake_case の両方を受け付けますが、将来の変更で取りこぼす可能性があります。
- 応答本文は hooks に含まれないため、transcript のパスが渡されたときだけ参考として読みます（形式は非公開APIです）。
- hooks は、エージェントを起動したフォルダの設定からしか読み込まれません。親フォルダで起動した場合は会話記録からの取り込みを使います。
- 規則ベースの下書きは、開発者の言い方をそのまま引用します。命令形に整えるのはLLMか人の役目です。
- AI が予測した次の指示をそのまま送った場合、hooks にも会話記録にも本文しか残らないため、自分で入力した指示と区別できません。そのため内容で判断し、承認・続行・テスト・コミットだけのプロンプトを分けて扱います。内容のある予測指示は、自分の依頼として扱われます。
- `copilot-cli` エンジンの非対話オプションは Copilot CLI のバージョンによって変わる可能性があります。
- Linux / macOS 向けです（hooks のコマンドが sh 前提のため）。Windows は WSL で使ってください。

自動テストは、HTTP サーバーの認証・Host/Origin・操作拒否・差分・状態・履歴、サブフォルダの分離、初期設定、模擬イベントの収集と提案の保持、Copilot の利用枠超過時の切り替えを含みます。Claude Code CLI がある環境では `make test-claude` で実クライアントの収集を確認できます（モデルの呼び出し前にローカルの hook で停止します）。ダッシュボードの表示とクリックは、サンプルデータを入れた隔離環境のヘッドレス Chrome で確認しています（自動テストには含みません）。モバイル表示、実際の Copilot / VS Code からの受信、外部 LLM、実 GitHub PR は未検証です。

## ほかの選択肢との関係

- **Copilot Dreaming（GitHub 公式、プレビュー）**：過去のセッションとレビュー指摘からメモリを更新し、指示ファイルやスキルの変更をPRで提案します。ただし、セッション履歴の GitHub への同期、対応プランとモデル、実行ごとのクレジット消費が前提です。tsumugi は手元で完結し、CI・hooks・ハーネス設計レポートまで扱うので、併用できます。
- **Hermes Agent（Nous Research）**：「経験からスキルを自動で作る」学習ループの発想を借りています（シグナル → スキル化、定期実行）。tsumugi はシェル権限を持つ常駐エージェントを社内で動かすのではなく、既存のエージェントの周りのハーネスを育てる方向に絞っています。
- **kaizen-cli**：複数のコーディングエージェントのセッションを集めて振り返りを出す OSS（Rust, AGPL）です。tsumugi は Copilot・Claude Code 向けのカスタマイズファイルと CI の生成に特化しています。
