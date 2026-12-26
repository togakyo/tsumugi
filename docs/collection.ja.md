# 会話の収集

[← tsumugi](../README.ja.md) · [English](collection.md) | **日本語**

## 収集を設定する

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

あとは普段どおりエージェントを使い、記録されているかを `tsumugi status` で確認します。

**Claude Code を使う場合や、追加するファイルを先に確認したい場合**は、`init` の代わりに `tsumugi setup` を実行します。Claude Code、Copilot、両方のいずれかを選び、表示された対象とファイルを確認して `y` を入力すると、設定を保存して一時環境で収集をテストします。Enter で中止できます。

```bash
tsumugi setup --client claude-code --dry-run  # 変更予定だけを表示
tsumugi setup --client claude-code            # 確認して設定
tsumugi doctor                               # 新しいセッションで入力した後に実受信を確認
```

- `--client` は `claude-code`、`copilot`、`both` に対応します。自動化では `--client` と `--yes` を併用できます。モノレポの一部を初めて登録するときは `--repo` で対象のサブフォルダを指定します。
- 選択した収集用 hooks を追加し、新しい設定ファイルの `hook_style` を選択に合わせます。既存の `config.toml` や選択しなかったクライアントの設定は残ります。
- 個人用の出力先が Git で追跡されている場合や、既存ファイルと衝突する場合は設定を中止します。ユーザー全体の hooks や常駐サービスは追加しません。

## VS Code の hooks について（重要）

- VS Code では、hooks は選択中の **harness** に従います。BYOK のローカルモデルは **Local harness** でそのまま使えます（2027年2月に削除予定）。**Copilot harness** で使うには `chat.agentHost.byokModels.enabled`（実験的）が必要です。
- tsumugi はどちらの harness でも拾えるように、PascalCase の共通イベントを1ファイルに、Copilot 専用イベントを別ファイルに分けて入れます。同じイベントが二重に届いた場合は、取り込み時に重複を除きます。
- hooks は VS Code ではプレビュー機能です。記録されないときは、ワークスペースの信頼、`chat.useHooks`、組織ポリシー（`ChatHooks`、BYOK ポリシー）を確認してください。
- Copilot CLI をどのリポジトリでも記録したい場合は、`tsumugi init --user-hooks` を使います。`~/.copilot/hooks/` に入り、登録したリポジトリの中の会話だけを記録します。

## Claude Code

Claude Code の hooks も、tsumugi の収集形式（PascalCase のイベント名、snake_case のペイロード）で取り込めます。`tsumugi init --claude`（登録済みなら `tsumugi hooks install --scope claude`）で、`.claude/settings.local.json` に記録用の hooks を入れます。tsumugi が足すのは `tsumugi capture` だけを実行する hooks のまとまりで、ほかの設定やあなたの hooks には触れません。入れ直すと新しいコマンドに置き換わり、`hooks uninstall --scope claude` で取り外せます。JSON が壊れているときは書き換えずに止まります。このファイルは `.git/info/exclude` に登録するので、git には入りません。

- 棚卸しは `CLAUDE.md`・`AGENTS.md`、`.claude/rules/`（`paths:` を対象範囲として扱う）、`.claude/skills/`、`.claude/settings.json` の hooks も数えます。
- 指示ファイルとスキルを Claude Code 向け（`.claude/rules/`・`.claude/skills/`）に書き出すには `[outputs] agents` に `"claude"` を、Codex 向け（`AGENTS.md`・`.agents/skills/`）には `"codex"` を加えます。[出力先](review.ja.md#出力先)を参照してください。
- hook の提案を Claude Code 向けにするには、`.tsumugi/config.toml` で `[outputs] hook_style = "claude-code"`（両方なら `"both"`）にします。下書きは `.tsumugi/out/run-*/.claude/hooks/tsumugi-<slug>.hook.md` に出ます。中身は、`.claude/settings.json` に手でマージする JSON の断片と手順です。tsumugi が設定ファイルを書き換えることはありません。
- リポジトリがホームディレクトリの下にあると、保存前のマスクでファイルのパスが `~/…` になります。編集履歴から対象範囲（`applyTo`）を推定するときは、この形も相対パスに直します。

- Claude Code は、バックグラウンド作業の完了などの通知（`<task-notification>` など）も「入力」として hooks に渡します。tsumugi はこれを `notice` として保存し、入力件数・指摘・繰り返しの依頼には数えません。以前の版で入力として保存した分は、更新後に最初に起動したとき一度だけ分類し直します（本文は変えません）。

## 親フォルダで起動したセッションと Codex

VS Code で複数のプロジェクトを入れたフォルダを開いてエージェントを起動すると、作業ディレクトリはその親フォルダになります。Claude Code は起動したフォルダの `.claude/settings*.json` しか読まないので、プロジェクトに入れた収集用の hooks は動きません。Codex の hooks には tsumugi は対応していません。どちらの作業も、エージェント自身の会話記録からなら取り込めます。

```bash
tsumugi import --claude-code --codex                  # このプロジェクトの分だけ
tsumugi import --claude-code --codex --all-projects   # 登録済みの全プロジェクト
```

常に取り込むなら `.tsumugi/config.toml` に書きます。`run`・`daemon`・`doctor` のたびに、変わった記録だけを読み直します。

```toml
[collect]
agent_logs = ["claude-code", "codex"]
```

- 会話記録はターン（プロンプトと、次のプロンプトまでの作業）ごとに振り分けます。ツール呼び出しが触れたパス（ファイルのパス・コマンド・Codex の `workdir`）を、登録したプロジェクト・それ以外の git リポジトリ・起動したフォルダの直下のフォルダに分けて数え、登録したプロジェクトがいちばん多いターンだけを保存します。ツール呼び出しのないターンは、そのとき登録したプロジェクトの中にいた場合だけ入ります。
- 書き込む内容（`Write` の本文、`Edit` の置換前後の文字列）に含まれるパスや、`bin` を含むパス（実行したプログラム）は数えません。
- hooks で記録済みの Claude Code のセッションは取り込みません（同じ作業を二重に数えないため）。Codex の承認判定などのサブエージェントのセッションも除きます。
- Codex が実行 ID を返した長時間コマンドは、同じ会話内の `write_stdin` で終了コードを確認してから、開始したターンに1回だけ記録します。途中経過は検証成功に含めません。
- 保存の前に、hooks と同じマスクと切り詰めをかけます。会話記録の形式は公開された API ではないため、読めない記録は飛ばします。
- `tsumugi doctor` は、取り込んでいない記録にこのプロジェクトのターンがあると、件数と作業フォルダを示して警告します。

ほかに、`tsumugi import --copilot-sessions`（`~/.copilot/session-state` からの過去分。実験的）、`tsumugi import FILE…`（VS Code のチャットのエクスポートや `copilot --share` の Markdown）、`tsumugi review-mine`（マージ済み PR のレビューコメント。`gh` が必要）で取り込めます。

## モノレポのサブフォルダで使う

コンペごとのフォルダのように、git リポジトリの中のサブフォルダを1つのプロジェクトとして登録できます。

```bash
tsumugi init --claude --no-hooks --repo ~/work/kaggle/004_my-comp
```

- `.tsumugi/` や収集用の hooks は、そのフォルダの中に置きます。除外の設定はリポジトリの最上位の `.git/info/exclude` に、そのフォルダに限って（`/004_my-comp/.tsumugi/` のように）書きます。サブフォルダに `.git` を作ることはありません。
- 登録したフォルダの中で実行した `tsumugi run` などは、そのフォルダを対象にします（登録済みのプロジェクトのうち、いちばん内側のもの）。記録も同じ規則で振り分けます。
- `tsumugi dashboard` は Git のルートのほか、登録済みのサブフォルダでも起動できます。親のプロジェクトの提案は表示しません。
- 棚卸しはそのフォルダの `CLAUDE.md`・`.claude/` などを見ます。PR モードのブランチでは、ファイルをそのフォルダの下に置きます。

## イベントが届いているか確認する

1. `tsumugi doctor --self-test` で、現在の Python とプロジェクト設定を使い、模擬イベントを収集して、保存前のマスクと SQLite への取り込みを確認します。登録情報を一時環境にコピーするため、通常の inbox と DB は変わりません。設定ファイル内のコマンドは実行せず、LLM に接続しません。
2. エージェントで作業した後、`tsumugi doctor` で「hook経由の受信」が増えるか確認します。履歴のインポートとセルフテストはこの件数に含みません。0件のままなら、作業フォルダと `tsumugi hooks status` の設定先を確認してください。

レポートには分析期間内の hook イベント数が出ます。イベントが0件のときは、ファイルから分かる注意点を残し、判断できない項目を「未評価」とします。
