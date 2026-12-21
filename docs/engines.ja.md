# LLM エンジン

[← tsumugi](../README.ja.md) · [English](engines.md) | **日本語**

提案文は、規則ベース（既定）、OpenAI 互換API（ローカルLLMなど）、Copilot CLI、VS Code のチャットのいずれかで作ります。LLM が失敗したシグナルは規則ベースの下書きになります。

小さなモデルでも動くよう、集計・クラスタリング・候補出しは規則ベースで行い、LLM にはシグナル1件ずつ小さな質問を投げます。JSON が崩れても規則ベースの下書きに戻ります。

## A. VS Code のチャットで仕上げる（設定不要）

VS Code のモデル選択でローカルモデル（Ollama / Foundry Local / 内蔵の on-device モデルなど）を選んだまま実行します。外部APIを持たないモデルでも使えます。

```bash
tsumugi distill --engine vscode    # .tsumugi/digest.md を作る
# VS Code のチャットで /tsumugi-distill を実行 → .tsumugi/proposals.json ができる
tsumugi apply                      # 下書きとレポートを作る
```

## B. OpenAI 互換API（ローカルLLM、自動化向け）

`.tsumugi/config.toml`：

```toml
[engine]
kind = "openai"
base_url = "http://localhost:11434/v1"   # Ollama。LM Studio は http://localhost:1234/v1
model = "qwen2.5-coder:7b"               # ollama list の名前
```

`tsumugi status` で接続を確認できます。`kind = "auto"` のままでも、`model` が設定されていて接続できれば使われます。接続できなければ規則ベースで続けます。

まずサンプルで試すなら `tsumugi demo --engine openai --model qwen2.5-coder:7b` です。

## C. Copilot CLI

> **外部LLMへの送信は既定で禁止です。** `copilot-cli` や非ループバックの OpenAI 互換APIを使うには、ユーザー管理のグローバル設定（`~/.config/tsumugi/config.toml`、または `$TSUMUGI_CONFIG_HOME/config.toml`）に `[engine] allow_external = true` と対応する `kind`・`base_url` を書きます。リポジトリ側の `kind`・`base_url` も一致させるか削除します。リポジトリの設定では外部送信を許可できず、`copilot_binary` や `api_key_env` も選べません。VS Code への手動ハンドオフは、選択したモデルの送信設定を別途確認してください。

```toml
# グローバル設定
[engine]
kind = "copilot-cli"
allow_external = true
# copilot_model = "…"   # 省略時は Copilot CLI の既定
```

Copilot CLI が月間利用枠の超過を返すと、追加の問い合わせを止め、残りを規則ベースで処理します。この状態は利用枠が戻る日時（翌月1日 0:00 UTC）まで記録し、それまでは常駐処理を含めて Copilot に問い合わせません（前回の LLM の結果は再利用します）。`distill` と `run` は対象件数と日時を警告します。予算を増やしたときなど、早く再試行するには `tsumugi distill --force` を実行します。問い合わせに成功すると停止を解除します。新規提案の生成元は `heuristic`（規則ベース）、`copilot-cli`、または両方の組み合わせで表示され、個々の生成元はレポートの提案一覧で確認できます。

常駐処理で実行した場合も、直近の生成の内訳（生成元ごとの新規提案数と、利用枠超過や LLM エラーで規則ベースに切り替えたシグナル数）が `tsumugi status`、`status --all-projects`、ダッシュボード、引き継ぎファイルに表示されます。全シグナルが抑止されて何も生成しなかったサイクルでは、前回の内訳を残します。

## 結果の再利用と呼び出しの上限

シグナルが変わらない間は、LLM の結果を再利用します。回数やセッション数が増えたり、収集した抜粋が入れ替わったりしただけでは問い合わせません。シグナルの文言・言い方の例・対象ファイル、既存の指示やスキル、言語、エンジンのどれかが変わると問い合わせ直します。`distill`・`run`・常駐処理のログには「LLM 呼び出し 2 回 · 再利用 18 件 · 内容が変化 1 件 · 新規 1 件」のように表示します。

```toml
[engine]
cache_days = 30     # 結果を再利用する日数。0 で再利用せず、保存した結果も削除
max_requests = 0    # 1回の生成での呼び出し上限。0 で無制限
```

`max_requests` を超えたシグナルはその回だけ規則ベースの下書きになり、ほかのシグナルが再利用される次の回以降に問い合わせます。`distill` や `run` に `--force` を付けると全シグナルを問い合わせ直し、内容が変わっていないシグナルは、問い合わせに失敗しても規則ベースに戻さず前回の結果を使います。結果はほかのデータと同じく手元の SQLite に保存します。
