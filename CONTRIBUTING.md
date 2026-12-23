# Contributing to tsumugi

[English](#share-a-pair) · [日本語](#検出例を送る)

## Share a pair

A useful contribution can be three short sentences in any language. Write one rule, a task that conflicts with it, and a nearby task where a warning would be distracting. Keep the difference small so a reviewer can explain why it matters.

| Instruction | Should warn | Should stay quiet |
|---|---|---|
| Always use oldFactory() | Replace oldFactory with newFactory | Replace newFactory with oldFactory |

[Open an example issue](https://github.com/togakyo/tsumugi/issues/new?template=preflight.md) even if the detector does not support your language yet. Use invented examples. Issues and pull requests are public. Omit transcripts, credentials, usernames, internal project names and paths. No model account or repository access is needed to describe a case.

To submit a tested fix, add one object to [preflight-pairs.json](evals/preflight-pairs.json). Use a unique ID, one line per string, and `retire` for removal or replacement or `optional` for a relaxed requirement. Run from the root with Python 3.10+ and the project dependencies installed.

```sh
make pairs
make eval
make evidence
make test
```

These checks make no paid model calls. The first command runs just the pairs. Include the observed failure before your change and the passing result afterward. Check both directions. Avoid broadening a rule to catch one phrase at the expense of its counterexample. A report with a failing example is welcome in Issues.

For a harder benchmark, suggest a public parent and target commit, the task in your own words, two constraints to preserve and one change that should be allowed. Include the reason you selected it before testing. Keep upstream code and agent replies out of the issue. See [evaluation handoff](docs/evaluation-handoff.md) for replication and publication.

## 検出例を送る

どの言語でも歓迎します。架空の指示を1行と、警告が必要な依頼、警告が不要な似た依頼を1つずつ[Issue に投稿](https://github.com/togakyo/tsumugi/issues/new?template=preflight.md)してください。例として「必ず oldFactory を使う」に対し「oldFactory を廃止」と「oldFactory を廃止しない」を比較できます。公開されるため、会話ログ・認証情報・個人名・社内の名称やパスは含めないでください。

修正を送る場合は [検出例の一覧](evals/preflight-pairs.json) に一意な ID と各1行の例を追加してください。削除・置換は `retire`、任意化は `optional` です。Python 3.10 以上で依存関係を入れ、上記のコマンドを実行します。モデル利用料はかかりません。`make pairs` で修正前後の結果を記録し、誤警告と見逃しを両方確認してください。

実際の変更を使う評価には、公開コミットと親のリンク、自分の言葉で書いた課題、残すべき制約2つ、変更してよい点1つ、選んだ理由を添えてください。モデルの回答やソース全文の貼り付けは不要です。
