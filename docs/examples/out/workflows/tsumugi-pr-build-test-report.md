---
description: "PRごとにCopilotでビルド・テスト結果を報告"
on:
  pull_request:
    types: [opened, synchronize, reopened]
  workflow_dispatch:
permissions:
  contents: read
  pull-requests: read
  issues: read
  copilot-requests: write  # 組織課金のCopilotを使う場合。使えない環境では COPILOT_GITHUB_TOKEN を設定
engine: copilot
network:
  allowed:
    - defaults
tools:
  github:
    toolsets: [pull_requests, issues]
  bash: ["cmake --build build", "ctest --test-dir build"]
safe-outputs:
  add-comment:
    max: 1
timeout-minutes: 20
---
<!-- tsumugi 2026-12-11: p-64094575 / engine=heuristic / evidence=s-40c58147 / レビューしてからマージしてください -->
<!-- gh aw compile で .lock.yml を生成してからコミットしてください -->

# PRごとにCopilotでビルド・テスト結果を報告

このPRの変更をビルド・テストしてください。

- 使うコマンド: `cmake --build build`, `ctest --test-dir build`
- 失敗した場合は、原因と修正案をPRコメントで簡潔に報告してください。
- 成功した場合は結果だけを1〜3行で報告してください。
- コードは変更しないでください。

## 守ること
- 秘密情報を出力しない
- 許可されたコマンド以外を実行しない
- 分からないことは推測せず、報告に「要確認」として書く
