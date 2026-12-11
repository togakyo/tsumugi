# ハーネス設計レポート（tsumugi）

- リポジトリ: ivi-media-player
- 期間: 2026-12-05 00:12 〜 2026-12-10 00:22
- 生成: 2026-12-11 00:12 / エンジン: heuristic
- データ: セッション 6 / プロンプト 15 / ツール実行 20 / 失敗 4 / 承認要求 4 / 圧縮 2 / マスク 1 件

> 会話ログそのものは手元のPCから出ていません。以下の抜粋は秘密情報をマスクしたものです。

## 観点別スコアカード

| 観点 | 状態 | 根拠 | 次の一手 |
|---|---|---|---|
| コンテキスト（指示・知識・スキル） | 要対応 | 繰り返しの指摘×7 / 繰り返しの依頼×6 / 文脈の圧迫×2 / 既存の指示が守られていない | printfじゃなくてログはLOG_INFOマクロを使って。（p-0e9d720a） |
| ツールと権限 | 要対応 | ツールの失敗×3 / 承認待ち×4 | `make test` ではなく `ctest --test-dir build` を使う（p-d0d53b48） |
| 検証（ビルド・テスト・実機） | 要対応 | 繰り返しのコマンド×6 / 検証漏れ×5 / ツールの失敗×3 / CIでのビルド/テストが見当たらない | PRごとにCopilotでビルド・テスト結果を報告（p-64094575） |
| 人の介在（承認・レビュー） | 注意 | 承認待ち×4 | `git push` は人が実行する（p-c612d73c） |
| コストと実行制御 | 要対応 | 繰り返しのコマンド×6 / 繰り返しの依頼×6 / 文脈の圧迫×2 | PRごとにCopilotでビルド・テスト結果を報告（p-64094575） |
| 観測と監査 | 注意 | 共有hooksなし / tsumugi収集hooks稼働 | — |
| 安全・機密 | 注意 | 秘密情報×1 | 会話やツール出力に秘密情報らしき文字列 1 件（保存前にマスク済み）（p-500f049d） |

## 主な所見

### 1. [繰り返しの指摘] printfじゃなくてログはLOG_INFOマクロを使って。

同じ趣旨の指摘が 3 回（2 セッション）。 .github/copilot-instructions.md に関連する記述があるのに繰り返されています（指示が効いていない可能性）。

- 観点: コンテキスト（指示・知識・スキル）
- 証拠 2026-12-05 00:17: printfじゃなくてログはLOG_INFOマクロを使って。
- 証拠 2026-12-05 00:17: printfは禁止です
- 証拠 2026-12-07 00:15: printfは使わないで、LOG_INFOを使ってって言ったよね
- 提案: p-0e9d720a（指示 → .github/instructions/printf-log-info.instructions.md）

### 2. [繰り返しのコマンド] ビルド/テストをエージェントが毎回手で実行: `cmake --build build`, `ctest --test-dir build`

cmake --build build, ctest --test-dir build が合計 6 回（4 セッション）実行されています。CIで自動実行すれば、エージェントの往復とレビュー前の確認漏れを減らせます。

- 観点: 検証（ビルド・テスト・実機）、コストと実行制御
- 証拠 2026-12-05 00:16: ctest --test-dir build
- 証拠 2026-12-07 00:14: ctest --test-dir build
- 証拠 2026-12-10 00:17: ctest --test-dir build
- 提案: p-64094575（CI → .github/workflows/tsumugi-pr-build-test-report.md）

### 3. [繰り返しの依頼] このPRの差分をレビューして、MISRA C++の観点でコメントして

似た依頼が 3 回（3 セッション）。スキル化すると毎回の説明が要らなくなります。

- 観点: コンテキスト（指示・知識・スキル）、コストと実行制御
- 証拠 2026-12-06 00:13: このPRの差分をレビューして、MISRA C++の観点で問題を指摘して
- 証拠 2026-12-08 00:12: このPRの差分をレビューして。MISRA C++的にまずいところを指摘して
- 証拠 2026-12-10 00:12: このPRの差分をレビューして、MISRA C++の観点でコメントして
- 提案: p-1166da74（スキル → .github/skills/pr-misra-c/SKILL.md）

### 4. [繰り返しの依頼] ビルドエラーを直して

似た依頼が 3 回（3 セッション）。スキル化すると毎回の説明が要らなくなります。

- 観点: コンテキスト（指示・知識・スキル）、コストと実行制御
- 証拠 2026-12-07 00:12: ビルドエラーを直して
- 証拠 2026-12-09 00:12: ビルドエラーを直して
- 証拠 2026-12-10 00:15: ビルドエラーを直して
- 提案: p-3397ec0f（スキル → .github/skills/task-56d963/SKILL.md）

### 5. [検証漏れ] 変更の後にビルド/テストが走っていないセッション 5/6

ファイルを編集したセッション 6 件のうち 5 件で、最後の編集の後にビルドやテストが実行されていません。終了時の自動チェックやCIでの検証を検討してください。

- 観点: 検証（ビルド・テスト・実機）
- 証拠 2026-12-05 00:18: src/media/player.cpp
- 証拠 2026-12-06 00:16: src/media/decoder.cpp
- 証拠 2026-12-08 00:15: src/hal/audio_out.cpp
- 提案: p-84a7e35c（指示 → .github/instructions/verify-after-change.instructions.md）

### 6. [ツールの失敗] `make test` が繰り返し失敗: make: *** No rule to make target 'test'. Stop.

`make test` が 3 回失敗（3 セッション）。エラー例: make: *** No rule to make target 'test'. Stop. 直後に `ctest --test-dir build` で成功したケースが 3 回あります。

- 観点: ツールと権限、検証（ビルド・テスト・実機）
- 証拠 2026-12-05 00:15: make test → make: *** No rule to make target 'test'. Stop.
- 証拠 2026-12-07 00:13: make test → make: *** No rule to make target 'test'. Stop.
- 証拠 2026-12-10 00:16: make test → make: *** No rule to make target 'test'. Stop.
- 提案: p-d0d53b48（指示 → .github/instructions/use-ctest-test-dir-build.instructions.md）

### 7. [繰り返しの指摘] 例外じゃなくてResult型でエラーを返して

同じ趣旨の指摘が 2 回（2 セッション）。

- 観点: コンテキスト（指示・知識・スキル）
- 証拠 2026-12-06 00:15: 例外は使わないで。
- 証拠 2026-12-08 00:14: 例外じゃなくてResult型でエラーを返して
- 提案: p-383b941d（指示 → .github/instructions/result.instructions.md）

### 8. [繰り返しの指摘] コミット前に必ずclang-formatをかけて

同じ趣旨の指摘が 2 回（2 セッション）。

- 観点: コンテキスト（指示・知識・スキル）
- 証拠 2026-12-07 00:18: コミット前に必ずclang-formatをかけて
- 証拠 2026-12-09 00:17: コミット前に必ずclang-formatをかけてね
- 提案: p-06c6ea0f（hook → .github/hooks/tsumugi-auto-clang-format.json）

### 9. [承認待ち] `git push` の承認要求が 4 回

`git push` の実行許可を 4 回求められました（4 セッション）。危険度が高い操作です。承認を残すか、明示的に禁止して人が実行する運用を指示に書きましょう。

- 観点: ツールと権限、人の介在（承認・レビュー）
- 証拠 2026-12-05 00:19: git push origin feature/seek
- 証拠 2026-12-07 00:17: git push origin fix/build
- 証拠 2026-12-09 00:16: git push origin fix/audio
- 提案: p-c612d73c（指示 → .github/instructions/no-git-push.instructions.md）

### 10. [秘密情報] 会話やツール出力に秘密情報らしき文字列 1 件（保存前にマスク済み）

トークンや鍵がプロンプトやツール出力に現れています。秘密情報を貼らない運用、出力しない指示、hooksでの検査を検討してください。

- 観点: 安全・機密
- 証拠 2026-12-10 00:20: prompt に 1 件
- 提案: p-500f049d（所見 → このレポートのみ）

### 11. [文脈の圧迫] コンテキスト圧縮 2 回 / 長いセッション 0 件

会話が長くなり文脈の圧縮が起きています。タスクの分割、繰り返し説明している内容のスキル化、常に読み込まれる指示ファイルの肥大化を確認してください。

- 観点: コンテキスト（指示・知識・スキル）、コストと実行制御
- 証拠 2026-12-06 00:13: プロンプト 2 回 / 圧縮 1 回
- 証拠 2026-12-10 00:12: プロンプト 3 回 / 圧縮 1 回
- 提案: p-5420e845（所見 → このレポートのみ）

## 提案一覧

| ID | 種類 | 出力先 | リスク | 確度 | エンジン | タイトル |
|---|---|---|---|---|---|---|
| p-0e9d720a | 指示 | .github/instructions/printf-log-info.instructions.md | low | 0.45 | heuristic | printfじゃなくてログはLOG_INFOマクロを使って。 |
| p-64094575 | CI | .github/workflows/tsumugi-pr-build-test-report.md | medium | 0.50 | heuristic | PRごとにCopilotでビルド・テスト結果を報告 |
| p-1166da74 | スキル | .github/skills/pr-misra-c/SKILL.md | low | 0.40 | heuristic | このPRの差分をレビューして、MISRA C++の観点でコメントして |
| p-3397ec0f | スキル | .github/skills/task-56d963/SKILL.md | low | 0.40 | heuristic | ビルドエラーを直して |
| p-84a7e35c | 指示 | .github/instructions/verify-after-change.instructions.md | low | 0.55 | heuristic | 変更後は必ずビルド/テストを実行する |
| p-d0d53b48 | 指示 | .github/instructions/use-ctest-test-dir-build.instructions.md | low | 0.60 | heuristic | `make test` ではなく `ctest --test-dir build` を使う |
| p-383b941d | 指示 | .github/instructions/result.instructions.md | low | 0.45 | heuristic | 例外じゃなくてResult型でエラーを返して |
| p-06c6ea0f | hook | .github/hooks/tsumugi-auto-clang-format.json | high | 0.50 | heuristic | 編集のたびに clang-format を自動適用 |
| p-c612d73c | 指示 | .github/instructions/no-git-push.instructions.md | low | 0.60 | heuristic | `git push` は人が実行する |
| p-500f049d | 所見 | （レポートのみ） | low | 0.60 | heuristic | 会話やツール出力に秘密情報らしき文字列 1 件（保存前にマスク済み） |
| p-5420e845 | 所見 | （レポートのみ） | low | 0.60 | heuristic | コンテキスト圧縮 2 回 / 長いセッション 0 件 |

不要な提案は `tsumugi reject <ID>` で却下すると、次回以降は出なくなります。

## 既存ハーネスの棚卸し

- .github/copilot-instructions.md（6行 / 88文字）
- hook: .github/hooks/tsumugi-capture-copilot.json（errorOccurred, permissionRequest, postToolUseFailure, sessionEnd）［tsumugi収集用］
- hook: .github/hooks/tsumugi-capture.json（PostToolUse, PreCompact, SessionStart, Stop, SubagentStop, UserPromptSubmit）［tsumugi収集用］

注意点:
- [観測と監査] チームで共有するhooksがありません（危険な操作の検査や監査ログがない）。

## 効果の確かめ方

- 提案を取り込んだら、しばらくCopilotを使ってから `tsumugi run` を再実行し、同じシグナルの回数が減ったかを確認します（シグナルIDが同じなら同じ問題）。
- 指示ファイルで直らない指摘は、hook（決定的に強制）やCI（必ず実行）に寄せると確実です。
- 生成物はすべて下書きです。人がレビューしてからマージしてください。
