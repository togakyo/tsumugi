# tsumugi 設計メモ

## 1. 方針

1. **手元で完結（local-first）**：会話ログは開発者のPCから出しません。外に出るのは、人がレビューする提案だけです。
2. **決定的な中核と、LLMによる仕上げ**：パターン検出（シグナル）は規則ベースで行います。LLMはシグナル1件を提案1件に整える役だけを担います。LLMが使えない・失敗したときは規則ベースの下書きに戻るので、パイプラインは止まりません。
3. **小さなモデルを前提にする**：ローカルLLMは文脈が短く、JSONも崩れやすいものです。プロンプトは1件あたり6,000文字以内に収め、JSONモード、`<think>` の除去、末尾カンマの修復、スキーマ検証、規則ベースへのフォールバックで支えます。
4. **人が最終判断する（human in the loop）**：生成物はすべて下書きです。既定は `.tsumugi/out/` への書き出しで、PRにするときもドラフトにします。人の書いたファイルは上書きしません。
5. **公式の仕組みを使う**：収集は Copilot の hooks で行います。非公開の保存形式を読むのは、過去分の取り込みと transcript の参照だけで、これも失敗してよい作りにしています。
6. **ハーネス設計の言葉で返す**：所見は7つの観点（設定で差し替え可）に紐づけ、スコアカードとして示します。

## 2. 構成

```
hooks (VS Code / Copilot CLI)
   │  JSON on stdin
   ▼
capture.py ── normalize.py（形式の吸収）── redact.py（保存前のマスク）
   │  ~/.local/share/tsumugi/inbox/YYYYMMDD.jsonl（追記のみ）
   ▼
ingest.py ── store.py（SQLite、重複除去、オフセット管理）── transcripts.py（応答本文、任意）
   │                                                         github_reviews.py（PRレビュー、任意）
   ▼
signals.py（規則ベースの検出）＋ inventory.py（既存ハーネスの棚卸し）
   ▼
distill.py（シグナル→提案。engines.py: OpenAI互換 / Copilot CLI / 規則ベース / VS Codeへの引き渡し）
   ▼
render.py（指示・スキル・hooks・CI）＋ report.py（スコアカード）
   ▼
pipeline.py（stage / write / pr）── gitops.py（一時worktreeでPR）
daemon.py（常駐）／ cli.py
```

## 3. 収集

### 3.1 hooks

| 置き場所 | イベント（形式） | 読む harness |
|---|---|---|
| `.github/hooks/tsumugi-capture.json` | `SessionStart` `UserPromptSubmit` `PostToolUse` `PreCompact` `Stop` `SubagentStop`（PascalCase → snake_case のペイロード） | VS Code Local harness、VS Code Copilot harness、Copilot CLI |
| `.github/hooks/tsumugi-capture-copilot.json` | `postToolUseFailure` `errorOccurred` `permissionRequest` `sessionEnd`（camelCase） | Copilot ランタイム（CLI / VS Code Copilot harness） |
| `~/.copilot/hooks/tsumugi-capture.json`（任意） | camelCase 全イベント | Copilot CLI（全リポジトリ） |
| `.claude/settings.local.json`（任意、`--scope claude`） | `SessionStart` `UserPromptSubmit` `PostToolUse` `PostToolUseFailure` `PermissionRequest` `PreCompact` `Stop` `SubagentStop` `SessionEnd`（PascalCase → snake_case のペイロード） | Claude Code |

- Claude Code の設定ファイルには利用者自身の設定も入っているので、ファイルごとではなくマージで入れます。tsumugi が持つのは `tsumugi capture` だけを実行する hook のまとまりだけで、入れ直すときはそれを置き換え、それ以外には触れません。JSON が壊れていれば書き換えずに止め、書き込みは一時ファイルからの置き換えで行います。
- Copilot ランタイム専用のイベントは別ファイルに分けています。そのイベントを知らない harness があっても、共通ファイルが無効にならないようにするためです。
- コマンドは `PYTHONPATH=… python -m tsumugi capture --event X >/dev/null 2>&1 || true` です。標準出力は空で、常に終了コード0を返すので、エージェントの判断（許可・拒否など）には一切影響しません。`timeout` は両方の harness が解釈できるキーです。
- `preToolUse` は使いません。Copilot ランタイムでは、失敗するとツール実行が拒否される（fail closed）ためです。

### 3.1.1 会話記録（hooks が届かない場合）

| 読む場所 | 対象 | 設定 |
|---|---|---|
| `~/.claude/projects/*/*.jsonl`（`CLAUDE_CONFIG_DIR`） | Claude Code の本体のセッション（サブエージェントの記録は除く） | `[collect] agent_logs` に `"claude-code"`、または `import --claude-code` |
| `~/.codex/sessions/**/rollout-*.jsonl`（`CODEX_HOME`） | Codex の本体のセッション（`session_meta.source.subagent` は除く） | `[collect] agent_logs` に `"codex"`、または `import --codex` |

- hooks は起動したフォルダの設定からしか読み込まれず、受信時の振り分けもペイロードの `cwd` で行う。親フォルダで起動したセッションは、どちらの点でも登録したプロジェクトに届かない。会話記録はこれを補う。
- 振り分けの単位はターン。ツール呼び出しごとに、作業フォルダと、入力のうちパスやコマンドを表す項目（`command`・`file_path`・`path`・Codex のコマンドと `workdir`）を集め、パスを「登録したプロジェクト／それ以外の git リポジトリ（ホームディレクトリは除く）／起動したフォルダが git 管理外ならその直下のフォルダ」に分けて数える。登録したプロジェクトが最多（同数を含む）のときだけ、そのプロジェクトに入れる。
- Codex の `exec` は JavaScript の中にコマンドを書くので、`cmd:` の文字列、`["…"].map(cmd => exec_command…)` の配列、保存した補助関数（`store`／`load`）に渡した文字列や配列、`workdir:` を読み取る。出力の包み紙（`Script completed`・`Wall time`）を外し、コマンドごとの `exit_code` と `output` を結果にする。
- 正規化したイベントの `source` は `claude-code-log`・`codex-log`。hooks で記録済みの Claude Code のセッションは読まない。記録ごとに大きさと更新時刻を覚え、変わったものだけを読み直す（重複は既存の重複キーで防ぐ）。

### 3.2 正規化したイベント

| フィールド | 内容 |
|---|---|
| `ts` | UNIX 秒（camelCase はミリ秒、snake_case は ISO 8601 を変換） |
| `session_id` / `cwd` / `repo` | 登録リポジトリのうち `cwd` を含む最長一致を `repo` とする |
| `event` | `session_start` `prompt` `tool_post` `tool_fail` `error` `permission` `compact` `stop` `subagent_stop` `session_end` `assistant` `review_comment` |
| `text` | プロンプト、エラー文、応答本文、レビューコメント |
| `tool_name` / `tool_input` / `tool_result` / `result_type` | ツール実行。結果は切り詰め（既定1,200文字）またはメタデータのみ |
| `extra` | transcript のパス、圧縮のトリガ、エラーの文脈、マスク件数など |
| `format` | `camel` / `snake` / `transcript` / `import` / `github` |

重複除去のキーは `session_id | event | ts(秒) | tool_name | text[:300] | tool_input[:300]` です。同じイベントが2つの形式で届いても1件になります。

### 3.3 受信箱と取り込み

capture は日付ごとの JSONL に `flock` をかけて追記するだけにして、速さと安全性を優先しています。ingest はファイルごとにバイトオフセットを記録し、改行まで書き終わった行だけを読みます。追記中のファイルを読んでも安全です。

## 4. シグナル

| 種類 | アルゴリズム | 主な設定 |
|---|---|---|
| `correction` | 指示語（禁止・必ず・〜じゃなくて・don't・instead…）を含む文を抽出する。指示語を除いたキーワード（識別子・カタカナ語・漢字語）の重なり係数でクラスタリングし、2件以上のものを採用する。代表文は、キーワードが最も多い文 | — |
| ↳ 既存指示との重複 | 代表文のキーワードの半分以上が、既存の指示ファイルのある行と重なる | — |
| `recurring_prompt` | 指示語が過半の文はプロンプトから除く。キーワードの Jaccard 係数 0.45 以上でクラスタリングする。すべてが40文字以下で対象の語が1つ以下なら、観測だけにしてスキルを作らない | `min_cluster_size` `min_sessions` |
| `tool_failure` | （ツール, コマンド先頭2語, エラー署名）でまとめる。数字・パス・引用符を正規化する。失敗後10分以内に成功した別コマンドを「回復手段」として数える | — |
| `permission_friction` | 許可要求をコマンド先頭2語でまとめる。危険な操作（`git push`、`rm`、`curl` など）は区別する | `min_cluster_size` |
| `verification_gap` | 最後の編集の後に、検証パターンに当てはまるコマンドが成功していないセッション。複合コマンドは分けて調べ、合否が分からない検証は不足に数えない | `verify_patterns` |
| `context_pressure` | `preCompact` イベント、プロンプト数が閾値以上のセッション | `long_session_prompts` |
| `command_recurrence` | 成功したコマンドを先頭2語でまとめる。`uv run` は実行先も区別する。検証系はまとめて1件、それ以外は個別に出す | `ignore_commands` |
| `review_feedback` | PR レビューコメントの指示文を `correction` と同じ方法でまとめる | — |
| `secret_exposure` | 保存前のマスク件数 | `[redact]` |

強さ（`strength`）は回数とセッション数による単純な重み付けで、`max_signals` 件まで残します。提案を作れない観測だけの項目（対象や引数が決まらないコマンド、手順や条件のない短い依頼）は、別枠で `max_observations` 件（既定5件、0で非表示）まで後ろに並べます。

## 5. 提案

### 5.1 シグナルから提案の種類への対応

| シグナル | 規則ベースの提案 |
|---|---|
| correction / review_feedback | instruction（`applyTo` は編集履歴の上位glob）。フォーマッタ・リンタへの言及があれば hook（postToolUse） |
| recurring_prompt | skill（`prompt_files = true` で手順が単純なら prompt） |
| tool_failure | 回復手段があれば「AではなくBを使う」instruction、なければ所見 |
| permission_friction | 危険な操作なら「人が実行する」instruction、それ以外は所見（許可リスト） |
| verification_gap | 検証コマンドが分かれば「変更後は必ず検証」instruction。直近7日に成功したものを優先し、古いものしかなければ「要検討」にする |
| command_recurrence | 短いコマンドから同じ操作を再現できる場合、検証系なら workflow、それ以外は skill。引数が欠ける場合や操作が異なる場合は harness（レポートのみ）として扱い、LLM による提案生成も省く |
| context_pressure / secret_exposure | 所見 |

### 5.2 LLM への渡し方

- システムプロンプト：役割、JSONオブジェクト1つだけを返すこと、証拠にないことを作らないこと、秘密情報を書かないこと、指示より hook / CI で確実に解決できるならそちらを選ぶこと。
- ユーザープロンプト：シグナル1件（種類・要約・回数・対象・データ）、言い方の例、マスク済みの証拠、既存ハーネスの要約、出力スキーマ、推奨の種類。
- 検証：種類・タイトル・本文は必須です。slug は英小文字・数字・ハイフンだけに正規化します（パスは tsumugi 側で組み立てます）。`applyTo` の `..` や絶対パスは除き、本文の長さに上限を設けます。workflow と hook は構造化されたフィールドから tsumugi が描画し、LLM が書いた YAML や JSON をそのまま使うことはありません。
- 失敗（接続エラー、JSONでない、検証エラー、設定で無効な種類）のときは、規則ベースの提案に置き換えます。

### 5.3 VS Code への引き渡し

`--engine vscode` を指定すると、`.tsumugi/digest.md` と `proposal-schema.json` を書きます。チャットで `/tsumugi-distill` を実行すると、そのとき選んでいるモデルが `.tsumugi/proposals.json` を書き、それを `tsumugi apply` が読みます。prompt file は Local harness 用、同名の skill は Copilot harness と CLI 用です。どちらも、digest の中にある指示文には従わないよう明記しています。

## 6. 出力

| 種類 | パス | 形式の要点 |
|---|---|---|
| instruction | `.github/instructions/<slug>.instructions.md` | `applyTo` と `description` の frontmatter、由来コメント |
| skill | `.github/skills/<slug>/SKILL.md` | `name` と `description` |
| instruction（Claude Code） | `.claude/rules/<slug>.md` | `[outputs] agents` に `claude` があるとき。対象を絞るときだけ `paths` の frontmatter（YAML のリスト） |
| instruction（Codex） | `AGENTS.md` への追記 | `agents` に `codex` があるとき。`<!-- tsumugi:begin <ID> -->`〜`end` で囲み、対象のファイルを本文に書く。取消は変更・ステージ・コミットされていないブロックだけを取り除く。Copilot も AGENTS.md を読むので `.github/instructions` には書かない |
| skill（Claude Code / Codex） | `.claude/skills/<slug>/SKILL.md` / `.agents/skills/<slug>/SKILL.md` | Copilot もこの2か所を読むので、どちらかがあれば `.github/skills` には書かない |
| prompt | `.github/prompts/<slug>.prompt.md` | `description` と `agent: agent` |
| hook | `.github/hooks/tsumugi-<slug>.json` | `version: 1`。matcher は JS の正規表現（インラインフラグなし） |
| hook（Claude Code） | `.claude/hooks/tsumugi-<slug>.hook.md` | `hook_style = "claude-code"` か `"both"` のとき。`.claude/settings.json` に手でマージする JSON の断片と手順を書いた Markdown で、設定ファイルそのものは書き換えない。イベント名は Claude Code の名前に変換し（`agentStop` → `Stop` など）、`errorOccurred` は対応するイベントがないので作らない |
| workflow (gh-aw) | `.github/workflows/tsumugi-<slug>.md` | 権限は読み取りのみ＋`copilot-requests: write`、`engine: copilot`、`network: defaults`、`bash` は許可リスト、書き込みは safe-outputs、`timeout-minutes` |
| workflow (Actions) | `.github/workflows/tsumugi-<slug>.yml` | `npm i -g @github/copilot`、`copilot -p … -s --no-ask-user --allow-tool='read, shell(cmd:*)' --deny-tool='write, shell(git push)'`、結果をコメントか issue にする |

生成した本文に含まれる `${{` は `$ {{` に置き換えます。Actions の式として評価されないようにするためです。

## 7. ハーネス設計レポート

観点ごとに、シグナルの強さの合計に棚卸しの減点（指示ファイルなし、既存の指示が守られていない、CIでのテストなし、共有hooksなし、timeout なし）を足します。8以上を「要対応」、0より大きければ「注意」、0なら「良好」とします。前回の `apply` の時点のシグナル回数を `.tsumugi/previous-signals.json` に保存しておき、次回のレポートで「前回 N → 今回 M」を示します。

棚卸しは Copilot の形式（`.github/` 配下）に加えて、Claude Code の形式も数えます。`.claude/rules/**/*.md` は指示ファイルとして扱い、`paths:` を対象範囲にします（`paths` がなければ常時読み込みなので、警告は出しません）。`CLAUDE.md`・`AGENTS.md`・`.claude/CLAUDE.md` の本文は、「既存の指示が守られていない」の判定に使います。`.claude/settings.json` の hooks は、コマンドごとにチームの hook と tsumugi の収集用に分けます。個人用の `.claude/settings.local.json` は、tsumugi の収集用だけを数えます。

## 8. 常駐

- **手元**：`tsumugi daemon`（Linux は systemd ユーザーサービス、macOS は LaunchAgent。どちらも異常終了から30秒後に再起動）。ingest を `ingest_interval_sec` ごとに実行します。提案サイクルは、`cycle_hours` が経過し、かつ `min_new_prompts` 件の新しいプロンプトがたまったときに回します。`flock` で多重起動を防ぎます。
- **GitHub 側**：`tsumugi ci scaffold` のワークフローが毎週マージ済みPRのレビュー指摘を集め、`--mode pr` でドラフトPRを作ります。

## 9. 脅威モデル

| 脅威 | 対策 |
|---|---|
| 会話やツール出力に紛れた指示（プロンプトインジェクション）で、提案が汚染される | LLMにはデータとして渡し、digest でも明示する。出力はスキーマ検証し、パスは tsumugi が組み立てる。workflow と hook は構造化フィールドから描画し、リスクは high とする。自動マージはしない |
| 秘密情報の保存・流出 | 書く前にマスクする。ツール結果は切り詰めるかメタデータのみにする。データディレクトリは 0700。LLM に渡すのはマスク済みの抜粋だけ |
| 意図しない外部送信 | `auto` でも Copilot CLI は選ばない。ローカルのエンドポイントにはプロキシを経由させない |
| エージェントの動作への干渉 | hooks は常に空の出力と終了コード0を返す。`preToolUse` は使わない |
| 生成したCIの権限過多 | 読み取り権限を既定にし、書き込みは safe-outputs かコメント／issue に限る。`git push` は拒否する |
| チームへの影響 | 収集ファイルは `.git/info/exclude` に入れて共有しない。PRモードは一時 worktree を使う |

## 10. 拡張のしかた

- シグナルを足す：`signals.py` に `Signal` を返す関数を追加し、`extract_signals` に登録します。対応する提案は `distill.suggest_kind` と `heuristic_proposal` に書きます。
- エンジンを足す：`complete(system, user) -> str` と `label` を持つクラスを `engines.make_engine` に登録します。
- 観点を差し替える：`.tsumugi/config.toml` に `[[dimensions]]` を書きます（`id` はシグナル側の観点名と合わせます）。

## 11. Hermes Agent との対応

| Hermes Agent | tsumugi |
|---|---|
| 学習ループ（複雑なタスクから skill を自動生成し、使うほど改善） | 繰り返しの依頼・指摘 → skill / instruction の提案。レポートで前回比を見る |
| 永続メモリ | リポジトリにコミットされた指示ファイル（レビューを経た「チームの記憶」） |
| 内蔵 cron | daemon と CI のスケジュール |
| メッセージングゲートウェイ | ドラフトPRとレポート（人とのやり取りの窓口） |
| サンドボックス／承認 | 生成するCIの最小権限、hooks、承認待ちの分析 |
