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

Copilot CLI が月間利用枠の超過を返すと、同じ生成処理では追加の問い合わせを止め、残りを規則ベースで処理します。`distill` と `run` は対象件数を警告し、次の実行では再度接続を試みます。新規提案の生成元は `heuristic`（規則ベース）、`copilot-cli`、または両方の組み合わせで表示され、個々の生成元はレポートの提案一覧で確認できます。

常駐処理で実行した場合も、直近の生成の内訳（生成元ごとの新規提案数と、利用枠超過や LLM エラーで規則ベースに切り替えたシグナル数）が `tsumugi status`、`status --all-projects`、ダッシュボード、引き継ぎファイルに表示されます。全シグナルが抑止されて何も生成しなかったサイクルでは、前回の内訳を残します。
