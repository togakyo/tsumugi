---
applyTo: "**"
description: "`make test` ではなく `ctest --test-dir build` を使う"
---
<!-- tsumugi 2026-12-11: p-d0d53b48 / engine=heuristic / evidence=s-f5b1df2c / レビューしてからマージしてください -->

# `make test` ではなく `ctest --test-dir build` を使う

- このリポジトリでは `make test` は失敗します（例: make: *** No rule to make target 'test'. Stop.）。
- 代わりに `ctest --test-dir build` を使ってください。
