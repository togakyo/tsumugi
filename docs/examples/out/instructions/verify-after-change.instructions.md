---
applyTo: "**"
description: "変更後は必ずビルド/テストを実行する"
---
<!-- tsumugi 2026-12-11: p-84a7e35c / engine=heuristic / evidence=s-74fabc28 / レビューしてからマージしてください -->

# コードを変更したら必ず検証する

- ファイルを編集した後、作業を終える前に `cmake --build build`, `ctest --test-dir build` を実行して結果を確認してください。
- 失敗した場合は原因を直してから終了してください。直せない場合は失敗内容を報告してください。
