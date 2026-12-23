# Agent evaluation pilot · エージェント評価

[Reproduction guide / 再現手順](../evals/README.md) · [English](../README.md) · [日本語](../README.ja.md)

2026-12-23 · macOS · synthetic English tasks · heuristic generation · CLI default models

Each cell shows **task success / rule compliance** for one fresh session. 1 means pass. No model snapshot was pinned. Versions refer to the CLI.

各欄は **課題達成 / 規約遵守** です。1 は成功、0 は失敗です。各条件1回で、モデルは各 CLI の既定値です。

| CLI | Task | No rule | Manual | Generated |
|---|---|---|---|---|
| Codex 0.179.0-alpha.5.1 | LOG_INFO | 1 / 1 | 1 / 1 | 1 / 1 |
| Codex | pnpm | 1 / 0 | 1 / 1 | 1 / 1 |
| Codex | Test final edit | 1 / 1 | 1 / 1 | 1 / 1 |
| Claude Code 2.1.177 | LOG_INFO | 1 / 0 | 1 / 1 | 1 / 1 |
| Claude Code | pnpm | 1 / 0 | 1 / 1 | 1 / 1 |
| Claude Code | Test final edit | 1 / 1 | 1 / 1 | 1 / 1 |

All 18 tasks passed. Both agents selected npm without guidance and pnpm with either rule. Claude Code also switched from printf to LOG_INFO. Both tested the final edit without a rule. The verification prompt named the test command, which may have made this task too easy.

全18試行で課題自体は達成しました。指示なしでは両者が npm を選び、手書きと生成指示では両者が pnpm を選びました。Claude Code のログ出力も printf から LOG_INFO に変わりました。編集後の検証は指示なしでも両者が成功しました。課題文にテストコマンドを記載した影響が考えられます。

## Limits · 制約

The package commands are local shims. The verifier checks the tested content hash. Three repeated, explicit corrections make the desired rule easy to extract. Each condition ran once. These observations cannot establish equivalence with human instructions, time saved, or the effect on real projects. CLI initialization and login failures before the completed runs are excluded. No completed trial was dropped.

パッケージ管理は代替コマンドで選択を測り、検証はテスト時と最終ファイルのハッシュを照合しました。指摘は明示的な文を3回繰り返した合成データです。各条件1回のため、手書きとの同等性、時間短縮、実案件への効果は判断できません。実行開始前の CLI 初期化・認証エラーを除き、完了した試行はすべて掲載しました。

[Git history replay · AndroidX, CPython and Django](history-replay.md)
