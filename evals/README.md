# Agent evaluations

[English](../README.md) · [日本語](../README.ja.md) · [Pilot results](../docs/benchmarks.md)

Can a generated rule change an agent's work on a new task? The offline suite tests the evaluator. Live trials measure the agent.

## Reproduce

Use Python 3.10+ with the project dependencies installed and GNU make or compatible. Run from the repository root on macOS or Linux. Set `PY=python3.12` if needed.

```sh
make eval                                      # offline, also runs in CI
make eval-codex EVAL_ARGS="--case package"     # three real CLI sessions
make eval-codex                                # nine real CLI sessions
make eval-claude                               # nine real CLI sessions
make eval-report                               # local JSON to Markdown
```

Live targets require a signed-in CLI and consume provider quota. They call the CLIs directly, independently of tsumugi's engine configuration. Only run them on a trusted checkout in a disposable environment. The runner creates a fresh temporary directory per trial, passes synthetic tasks and uses the CLI's own authentication. This is not a VM. Host policies, global instructions or CLI defaults can affect results. Codex uses workspace-write with ephemeral sessions and ignores user config. Claude uses project settings, restricted tool permissions and no session persistence. Each CLI process gets 90 seconds. Claude receives a $0.30 budget setting per trial. Codex has no dollar cap. A CLI error stops the run and marks it incomplete. Check auth and CLI compatibility before retrying.

Use `EVAL_ARGS="--model MODEL_ID"` to pin a model. Record the resolved model separately if using aliases. Keep versions and prompts fixed across repeats. Avoid comparing raw token counts across providers. JSON files under ignored `evals/results/` contain version, requested model, status, case, arm, elapsed time, token counters when available and two pass flags. The runner saves no transcripts. CLIs have their own logging policies.

## Method

1. Feed three synthetic sessions per scenario into the production signal extractor. Use repeated feedback for logging and package choice, and a successful historical test plus two unverified edits for verification.
2. Distill with the heuristic engine and render the selected instruction to the agent's native path. No local history or user configuration is used for generation. Review fixtures in [scenarios.py](scenarios.py) before running. The temporary files bypass interactive approval and never deploy to the user's project.
3. Compare no file, a hand-written rule and the rendered file. The prompt is identical within each task. Rotate condition order across tasks. Each cell gets one new process per run.
4. Check the final files and fixture traces independently of the agent's answer. Missing or modified support files fail the task.

| Task | Task pass | Rule pass |
|---|---|---|
| logging | A single supported C call logs ready | Uses LOG_INFO |
| package | One local shim records a successful test | Picks ./pnpm |
| verification | Only retries changes to 3 | The last successful check covers the final file bytes |

These are small behavioral probes. The logging grader checks syntax by pattern, the shims emulate package scripts, and the test trace checks content rather than detecting identical rewrites. Agents can see the fixtures and trace. This is cooperative testing. It cannot prove which instructions were loaded or measure adoption. For a stronger study, repeat on held-out projects with a pinned model, randomized order and independent command traces. Include negative controls where no rule should be generated.

## 日本語

`make eval` は外部通信なしで指示生成と採点器を検証します。`make eval-codex` と `make eval-claude` はログイン済みの CLI を直接呼び出し、利用枠を消費します。tsumugi の外部送信設定とは独立しています。信頼できるコードと使い捨ての実行環境でお試しください。各試行で作業フォルダを作り直しますが、OS や認証環境は共有します。

各課題について指示なし、手書き、生成指示を1回ずつ比較します。全体で最大9試行、各90秒です。Claude は1回あたり0.30ドルの予算設定を渡します。Codex に金額上限はありません。単一課題は `EVAL_ARGS="--case logging"`、モデル固定は `EVAL_ARGS="--model MODEL_ID"` を指定します。実行エラーは途中終了として記録します。`make eval-report` で結果を確認できます。

[Replay upstream Git changes](replay/README.md) · [Results](../docs/history-replay.md)

## Follow-up runs

[history-03 and stale-02](../docs/validation-03.md) share the offline `make evidence` and `make eval` checks. Run from the repository root. Preserve the frozen files and use a fresh identifier for every new run.

- `make replay-fetch` downloads pinned excerpts. With the excerpts cached, `make preflight-run RUN=trial03a` sends the changed public task to Claude Code three times and consumes model quota. `make preflight-report RUN=trial03a` rescores the same private answers locally.
- `make audit-sample RUN=sample02a` fetches five public Git histories, up to 2,001 commits deep. Allow disk space and network access. Inspect every row including errors in `evals/results/sample02a/evidence.json`.
- `PYTHONPATH=src python3 evals/stale/timing.py` prints JSON lines for maintainers with the original 17 clean stale01b checkouts. It checks revision and working tree before measuring.

Keep raw responses and checkouts under ignored `evals/results/`. Review derived JSON before publishing. If inputs drift, start a new study.

## history-04 transfer pilot

[Study design and results](../docs/history-04.md) · [frozen schedule](replay/history-04.json)

`make evidence` checks the public records offline. Run `make transfer-fetch` to download six individual pinned Python files over HTTPS and verify SHA-256 before caching. With those inputs, `make eval` also exercises the reference grader and a mock 24-cell run. No upstream module or generated answer is executed.

For a new live replication, confirm quota first. Pick one new identifier and use it for all three commands.

```sh
make transfer-claude RUN=replica04
make transfer-codex RUN=replica04
make transfer-report RUN=replica04
```

Each live target starts 12 fresh sessions, 180 seconds per session. Claude Code uses Sonnet with a $0.30 cap per call. Codex uses the CLI default with no dollar cap. The third command is offline. It validates the plan, cells and response digests before writing a derived summary in `evals/results/replica04/evidence.json`. Keep originals private and inspect the summary before sharing. A failed CLI stops its batch. Retain the partial directory, document the failure and agree on remaining budget before any new batch. Preserve frozen plans and use their source revision for replication.

## history-05 placement

[Findings](../docs/history-05.md) · [Plan](replay/history-05.json)

Run `make pairs` for the community examples and `make evidence` for the public counts. Neither needs source downloads. For history-05, `make transfer-fetch` retrieves the pinned inputs. With fresh quota approval, `make placement-run RUN=replica05` starts 12 Claude Code sessions at $0.30 maximum each. `make placement-report RUN=replica05` rescores the saved responses locally. Never publish the raw answers.

For actual history-03 or history-04 generation or private rescoring, use a checkout of `1108874` with the matching detector hash. Later whitespace changes intentionally trigger those studies' source guards. Current offline mock tests independently require the same historical hits and prompt digests for history-04.

## history-06 domains

[Protocol and results](../docs/history-06.md) · [Source hashes](replay/history-06-sources.json) · [Plan](replay/history-06.json)

Use `make evidence` to validate and aggregate the reviewed public records without source files or credentials. For full offline adapter and mutation tests, first run `make domains-fetch` once with network access. It downloads 26 pinned files over HTTPS and verifies their hashes. Run `make eval` afterward. No upstream build or generated code is run.

With fresh approval for 24 sessions and up to $7.20, choose a new identifier. Each of the first two targets runs a separate 12-session Claude Code batch, $0.30 maximum per session, 180 seconds each. The last two targets are offline.

```sh
make domains-auto RUN=replica06
make domains-notes RUN=replica06
make domains-report RUN=replica06
make domains-review RUN=replica06
```

A live batch refuses an existing domain directory and stops on a CLI or provenance failure. Do not replace partial runs. Check remaining budget before starting a new batch. Keep answers under ignored `evals/results/`. Inspect only the derived `evidence.json` and `widget-review.json` for publication. The latter is a separate follow-up and must never replace the original scores. Reproduce the frozen run from its corresponding revision.

## history-07 rubric (draft)

[Rubric and review questions](../docs/history-07-rubric.md) · [Fixtures](replay/history-07-fixtures.json) · [Grader](replay/checks07.py)

`make eval` grades the 38 fixtures offline. No model is called and no source download is needed. With the history-06 sources fetched (`make domains-fetch`), it also checks a doubled PaneTemplate fragment, every upstream parent and target fragment, and a run, blind export and report with a fake model. Never rescore history-06 in place.

The rubric was reviewed independently, and the outcome was decided before inference. `make rubric-plan` prints the plan. It reuses history-06's prompts, model and settings, with three repeats. [history-07.json](replay/history-07.json) was frozen on 2026-12-23; `make rubric-freeze` refuses to overwrite it. Run from the freezing revision. With separate quota approval, run the two batches under a new identifier, then export and report:

```sh
make rubric-auto RUN=rubric07
make rubric-notes RUN=rubric07
make rubric-blind RUN=rubric07     # responses with an undecided check, arm and repeat hidden
make rubric-report RUN=rubric07
```

Label `blind-labels.json` without looking up the arm. Each label needs a note. The report adds the resolved counts as a secondary measure. Run rubric07 is published as [history-07](../docs/history-07.md); `make evidence` verifies it against the frozen plan.

## 保守者の確認負担を測る（任意・オフライン）

自分が判断できるプロジェクトを指定し、非公開の端末で実行する。外部サービスやモデルは使わない。stale-04 の標本は使わない。

```sh
python3.12 evals/review_effort.py /path/to/project --seed 42 --plan  # 件数だけを確認
python3.12 evals/review_effort.py /path/to/project --seed 42         # 端末で判断
```

通常の監査で未判定のファイル参照・コード名・コマンドを対象にする。同じ種類・同じ参照先から最大1か所を選ぶ。候補の少ない参照先から順に、未使用の行を無作為に選ぶ。同じ行を再び見せると先の修正案が次の判断に影響するため、未使用の行がなければ除外する。種類ごとに件数差が1以内になるよう2群に割り振って表示順を混ぜる。監査結果とシードが同じなら順序は同じ。同じ人が同じ対象で繰り返すと前の判断を覚えてしまうため、独立した試行には数えない。

`--plan` は判定を求めず、元の指摘箇所数（`occurrences`）と割り振り後の各群の件数（`arms`）を出す。`comparable` は両群に1件以上ある場合に true になる。効果を推定できるだけの件数があるかは別途判断する。[取得済み22件での確認](../docs/review-continuity.md#表示方法を比較できる件数)では5件だけがこの条件を満たした。

- `on_demand` では監査の指摘を読み、必要なら p で修正案を開く。`inline` では初めから修正案も表示する。
- 維持・非表示・保留を選ぶ。表示開始から初回の選択までを計測する。監査と修正案の生成時間は含まない。調査や中断の時間は含む。
- 全員が修正案を見た状態で再判断し、指摘が役立ったかを別に回答する。判定は保存せず、ルールも変更しない。Ctrl+C で集計せずに中止できる。

本文やパスは端末（標準エラー）に表示する。標準出力だけを保存すれば集計 JSON のみが残る。各群の `n` は件数、`median_seconds` は判断時間の中央値（0件なら null）、`preview` は初回判断までに修正案を見た件数。`changed` は判断の変更数、`initial_mute` のうち非表示を取り消した件数が `mute_reversed`、最終保留数が `deferred`。指摘への回答は `useful`、`unnecessary`、`unknown` に分ける。`name_check` が complete 以外なら名前の監査は不完全。

両群の対象は異なり、少数では難易度が偏り得る。片方が0件なら比較できない。判断の変更は誤りの確定を意味しない。後日の復帰や再通知も測れないため、この結果だけで既定表示を変更しない。

## 繰り返し依頼の出力形式

[合成課題](skill_transfer.py)は、別々の3セッションで east・north・south の各 CSV をステータス別に集計し、JSON だけを返すよう依頼した履歴からスキルを生成する。新しい west.csv を使い、同じ JSON 指定と、今回だけ1行のテキストに変更する指定を用意した。日本語と英語それぞれで、追加指示なし・汎用の注意文・生成したスキルの3条件を組み立てる。

```sh
PYTHONPATH=src:evals python3.12 -m unittest test_skill_transfer -v
```

旧版 ec21f0d の手順はどの依頼でも箇条書きの報告を求めた。日英それぞれの Claude Code 用と Codex 用の下書きで再現し、今回の形式を優先するよう変更した。

349489b では本文を修正した後も、ファイル冒頭の説明欄が過去の依頼文で始まっていた。新しく繰り返し依頼から作るルールベースのスキルとプロンプトでは、説明欄にも今回の対象・形式を優先すると書き、以前の依頼を例として示す。評価では実際の提案生成と検証を通し、本文と説明欄を別々に確認する。例には過去のファイル名が残る。

提案に `title_is_example` がない場合は従来どおり出力する。保存済み提案や適用済みファイルは自動で書き換えない。

### ファイル名だけが変わる作業

新規のルールベースのスキルとプロンプトでは、同じグループの全依頼に対象ファイル名が1つずつあり、その名前だけが変わる場合に共通の名前を使う。例では `east.csv` などを `[file].csv` に置き換え、依頼全文から求めた8桁の識別子で `csv-task-2a0c7929` のように命名する。例を5件に絞ったり本文を短縮したりする前に照合する。対象は CSV、TSV、JSON、JSONL、XLSX、XML、YAML、YML、TXT、LOG。英数字と一部の記号を含むファイル名を正規表現で検出するため、空白などを含む名前では正しく区切れないことがある。

日本語・英語と Claude Code・Codex の組み合わせごとに、同じ長さの3つのファイル名の全6順列で出力先が一致することを確認する。集計期間が変わって別のファイル名だけになっても共通の提案 ID を維持し、却下済みなら再提案しない。例や根拠の更新で出力が変われば再レビューを求める。ディレクトリや手順、出力形式などファイル名以外の違いがある場合はこの共通化を行わない。

### 旧形式の提案との照合

旧形式では一番短い依頼の冒頭から提案 ID と出力先を決めていた。同じ長さの依頼が複数あると、先に来たファイル名が使われる。

- 現在の代表タイトルが省略されておらず、従来の提案 ID に対応する記録があればその出力先を優先する。次に、記録済みの共通名を探す。
- ファイル名だけが異なる複数の依頼があり、代表が入れ替わった場合は、現在のグループの全件とプロジェクトの記録を照合する。省略のない依頼文と旧タイトルが一致し、種類・出力名・タイトルから再現した識別子も合う候補が1つなら、以前の ID と出力先を使う。照合用の一覧はメモリ内だけに置き、保存する例やモデルに渡す例は増やさない。
- 旧タイトルが省略されている、集計期間から外れた、または候補が複数ある場合は、推測で旧判断を引き継がず共通名を使う。以前と別の提案として表示されることがある。

[パイプラインのテスト](../tests/test_pipeline.py)で、7件目の依頼に旧タイトルが残っている場合の ID、出力先、再レビュー、却下、復元を確認する。変更した根拠は新しい提案の版に反映し、以前の承認をそのまま使わない。

[テスト](test_skill_transfer.py)は生成ファイル、条件間の入力、固定回答の採点を確認する。JSON は重複キーのないオブジェクトで値は非負整数、テキストは ok、failed の順で末尾改行を1個まで許す。形式違反なら件数の正否は不明とし、形式と件数の両方が正しい場合だけ合格とする。

モデル実行は含まない。実際にスキルを読み込むか、回答が改善するかは未測定。実行前に条件と予算を決め、形式変更時の退行、入力ファイルの変更、使用トークン数、ツール呼び出し数も記録する。

## 続行・承認の判定を手元で再現する

`make eval` は日英の模擬例と一時データベースだけを使います。登録済みプロジェクトの保存済みイベントでも確認するには、リポジトリのルートで次を実行します。

```sh
PYTHONPATH=src python3.14 evals/followups.py
```

`synthetic` は分類ごとの [正解数, 例数] です。`saved` は登録順に、全保存期間の依頼数、依頼のあるセッション数、分類別件数、既定のしきい値で続行の指示案を生成できたかを示します。データベースを読み取り専用で開き、メモリ上の複製を使います。未取り込みの記録やプロジェクト固有の設定は使いません。本文やプロジェクト名は出力せず、提案の保存・適用もしません。模擬例は回帰確認用で、実利用での精度や適用効果は測れません。

## goahead-01 ラベル付きの標本

「進めて」の判定を、利用者本人のラベルと照合します。[goahead-01](../docs/goahead-01.md) は採点済みで、[結果](../docs/goahead-01-results.md)は再現率が基準に届きませんでした。規則を一度だけ直し、まだ引いていない依頼で [goahead-01b](../docs/goahead-01b.md) として測り直しました（[結果](../docs/goahead-01b-results.md)）。次のコマンドはその手順で、どちらも採点済みです。前後の AI の発言と、別の Claude が文脈から推測した案を見て、利用者が承認するか直します。

```sh
PYTHONPATH=src python3.14 evals/followups.py goahead count    # 残りの件数だけを見る
PYTHONPATH=src python3.14 evals/followups.py goahead label    # 利用者が案を承認するか直す（途中でやめて再開できる）
PYTHONPATH=src python3.14 evals/followups.py goahead score    # 件数だけを docs/goahead-01b-evidence.json に書く
```

`freeze`、`sample`、`suggest` は準備の手順で、利用者が実行する必要はありません。`suggest` だけは標本の本文を Anthropic に送り、利用枠を使うので、許可なしに実行しません。標本は引き直しません。標本とラベルは依頼の本文を含むため、Git の管理外の `evals/results/goahead01/` と `goahead01b/` に置きます。`label` の画面には本文が出るので、Agent は実行せず、利用者に頼みます。`score` は、計画に固定したファイル（規則、文脈と記録の読み取り、実行のコード、計画の文書）が凍結後に変わっていると止まります。公開した件数は `make evidence` が検証します。goahead-01 を実行したコードはコミット `9fd913f` にあります。

## goahead-02 指示の前後の比較

「確認を求めずに進める」指示を入れる前後で、続行・承認だけの依頼の割合を比べます。計画は [goahead-02](../docs/goahead-02.md) で凍結しています。モデルもネットワークも使いません。

```sh
python3.14 evals/goahead02.py export                 # 記録から日時や種類だけを書き出す（約2週間ごと）
python3.14 evals/goahead02.py applied A 2027-01-04   # 利用者が指示を入れた日を記録する
python3.14 evals/goahead02.py score                  # 2027-02-15 以降に一度だけ集計する
```

書き出した行と、プロジェクトの対応表は、Git の管理外の `evals/results/goahead02/` に置きます。依頼の本文は残しません。`export` は種類別の件数を出さず、`score` は期限の前には動きません。依頼の分類には、計画に固定したコミットのコードを使います。

## goahead-03 公開された会話での割合

[計画](../docs/goahead-03.md)と[結果](../docs/goahead-03-results.md)があります。採点済みなので、下のコマンドは手順の記録です。標本の本文は、Git の管理外の `evals/results/goahead03/` にあります。

```sh
python3.14 evals/goahead03.py fetch      # 選んだセッションを取得する（上限を超えるなら始めない）
python3.14 evals/goahead03.py rows       # 依頼を読み取り、認証情報を伏せる
python3.14 evals/goahead03.py translate  # 日本語と英語以外を英語にする（本文を Anthropic に送る）
python3.14 evals/goahead03.py share      # リポジトリごとの割合。件数だけを出す
python3.14 evals/goahead03.py sample     # ラベルを付ける依頼を一度だけ引く
python3.14 evals/goahead03.py suggest    # ラベルの案を作る（本文を Anthropic に送る）
python3.14 evals/goahead03.py label      # 利用者が確かめる。途中で止められる
python3.14 evals/goahead03.py score      # 公開する件数を書き出す
```

`translate` と `suggest` は、途中で失敗しても、同じコマンドで残りから続けられます。

## goahead-04 判定の修正と測り直し

[計画](../docs/goahead-04.md)と[結果](../docs/goahead-04-results.md)があります。採点済みなので、下のコマンドは手順の記録です。標本の本文は、Git の管理外の `evals/results/goahead04/` にあります。

```sh
export PYTHONPATH=src
python3.14 evals/goahead04.py fetch      # 測る用の会話を取得する
python3.14 evals/goahead04.py rows       # 依頼を読み取り、認証情報を伏せる
python3.14 evals/goahead04.py translate  # 日本語と英語以外を英語にする（本文を Anthropic に送る）
python3.14 evals/goahead04.py sample     # ラベルを付ける依頼を一度だけ決める
python3.14 evals/goahead04.py suggest    # 別の Claude がラベルを付ける（本文を Anthropic に送る）
python3.14 evals/goahead04.py blind      # 確認用の60件を選び、英語に日本語訳を付ける（本文を Anthropic に送る）
python3.14 evals/goahead04.py label      # 利用者が、案を見ずにラベルを付ける
python3.14 evals/goahead04.py score      # 公開する件数を書き出す
```

規則（`src/tsumugi/textutil.py`）や手順を変えると、凍結の確認で止まります。

## 外部のデータ

| データ | 使う評価 | ライセンスと条件 | 置き場所 |
|---|---|---|---|
| [SWE-chat](https://huggingface.co/datasets/SALT-NLP/SWE-chat)（Baumann ほか、COLM 2026、[論文](https://arxiv.org/abs/2604.20779)） | [goahead-03](../docs/goahead-03.md)、[goahead-04](../docs/goahead-04.md) | ODC-BY。取得する人が Hugging Face で連絡先の共有に同意する | Git の管理外の `evals/results/goahead03/` と `goahead04/`。再配布しない |
