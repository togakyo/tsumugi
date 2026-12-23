# Stale-rule check · stale-01 · 未使用の公開リポジトリでの評価

2026-12-23 · stale-01 (run stale01b) · [Evidence / 判定別記録](stale-01-evidence.json) · [Frozen plan / 凍結した計画](../evals/stale/stale-01.json) · [Runbook / 手順](../evals/stale/README.md) · [history-02](history-02.md)

**Finding.** On 17 public repositories it was not designed on, `tsumugi audit` was right 9 times out of 11 when it flagged a rule naming removed code. It flagged 5 of the 11 stale references that maintainers later fixed themselves. The largest problem is silent failure. In 3 of the 17 repositories, the name lookup hit its 30-second limit at the frozen commit, and the check reported nothing.

## 対象と方法

- **標本**: ルート直下に AGENTS.md か CLAUDE.md がある公開リポジトリ17件です。メタデータだけで選び、選んだ後に[凍結](../evals/stale/stale-01.json)しました。条件は[手順](../evals/stale/README.md)にあります。モデルは使っていません。
- **Q1 精度**: 次の2つの時点で出た指摘を、すべて人が判定しました。精度は、本当に古い規則（`stale`）だった割合です。
  - 凍結したコミット
  - 管理者が規則を直したコミットの直前
- **Q2 見逃し**: 管理者が規則の行を消したコミットを「修正」とみなしました。消した行の単語のうち、その行が書かれた時点ではコードにあり、修正の前にコードから消えていたものを候補にしました。候補は検出器の抽出規則を使わずに選んでいます。候補を人が判定し、確認できたものについて、修正の直前に指摘できていたかを見ました。
- **Q3 時間**: 凍結したコミットでの `tsumugi audit` の秒数です。

## 結果

| | 件数 |
|---|---:|
| 指摘 | 11 |
| うち本当に古い規則（stale） | **9** |
| うちコードではない語（not_code） | 2 |
| 管理者が直した古い記述（候補43件のうち確認できたもの） | 11 |
| うち修正の前に指摘できたもの | **5** |
| 監査の時間の中央値 | 1.2 秒 |
| 30秒前後かかったリポジトリ | 4 / 17 |
| うち名前の照合が時間切れで、何も報告しなかったもの | **3 / 17** |

指摘の内訳です。凍結したコミットで出たのは、antdv-next-admin の2件と OpenDeck の1件です。残りは、管理者が直す前のコミットで出ました。

| リポジトリ | 規則が使う名前 | 判定 | 消したコミット |
|---|---|---|---|
| msrbuilds/elementor-mcp | `Elementor_MCP_Plugin`、`elementor_mcp_ability_names`、`Elementor_MCP_Adapter_Bootstrap` | stale ×3：v2.0.0 で `EMCP_Tools_*` に改名 | [06e9ce2](https://github.com/msrbuilds/elementor-mcp/commit/06e9ce2) |
| yelog/antdv-next-admin | `DatePicker`、`DateRangePicker` | stale ×2：手動インポートと自動インポートの除外を撤回 | [97a672d](https://github.com/yelog/antdv-next-admin/commit/97a672d) |
| nekename/OpenDeck | `copiedContext` | stale：Svelte のストアを削除 | [335cefa](https://github.com/nekename/OpenDeck/commit/335cefa) |
| xxraincandyxx/Amadeus | `SESSION_LOG_DIR`、`MAX_OUTPUT_BYTES` | stale ×2：環境変数から設定ファイルへ移行 | [8dc2b39](https://github.com/xxraincandyxx/Amadeus/commit/8dc2b39) |
| xxraincandyxx/Amadeus | `join_all` | stale：唯一の使用箇所を削除 | [746df34](https://github.com/xxraincandyxx/Amadeus/commit/746df34) |
| xxraincandyxx/Amadeus | `sed` | not_code：Unix のコマンド名 | [6c91925](https://github.com/xxraincandyxx/Amadeus/commit/6c91925) |
| symfony/ai | `develop` | not_code：ブランチ名の例 | [6b4ed7fc0](https://github.com/symfony/ai/commit/6b4ed7fc0) |

管理者が直した古い記述11件のうち、指摘できなかった6件の理由は次のとおりです。

| 理由 | 件数 | 例 |
|---|---:|---|
| コードブロック内のディレクトリ構成図 | 3 | Amadeus：削除された `storage/` と `core/`（`branch` を含む）、`transaction` モジュールを説明していた |
| 500文字を超える行（検出器はこの長さの行を読まない） | 2 | elementor-mcp：削除された `PORTALS` と、撤回された初期値の目印のオプション |
| 名前の照合の時間切れ | 1 | elementor-mcp：`Elementor_MCP_Adapter_Bootstrap`。そのコミットでは116個の名前の照合が30秒を超えた |

候補のうち残りの32件は、規則の散文（「heart」「Complexity」など）が、たまたまコードのコメントやログからも消えたものでした。

## 読み取れること

- **指摘したときはおおむね正しい。** 11件中9件が本当に古い規則でした。誤報の2件は、バッククォートで囲まれた1語（ブランチ名の例、Unix のコマンド名）で、プロジェクトのコードではありませんでした。
- **古い規則は実際によくある。** 17件中4件のリポジトリで、消えたコードを使うよう指示する規則が見つかりました。原因は名前の変更と規約の撤回です。antdv-next-admin の「DatePicker は手動でインポートする」という規則は、依存関係の更新でその規約が撤回された後も残っていました。history-02 の生成メソッドと同じ形です。
- **黙って止まるのが最大の問題。** 規則が多いリポジトリでは、名前の照合（`git grep -o -w -E`）が30秒の上限に達しました。上限に達すると、何も指摘せずに終わります。3件では凍結したコミットで実質的に検査が動いていませんでした。利用者には「問題なし」と区別できません。
- **コードブロックと長い行を読まない。** 見逃し6件のうち5件はこれが原因でした。ディレクトリ構成図は、削除されたモジュールを説明したまま残りやすい記述です。

## tsumugi への示唆

検出器は凍結したまま変えていません。計画の規則どおり、直すときは stale-02 として新しい標本で確かめます。直す候補は次のとおりです。

1. 名前の照合を、ファイルを一度だけ読んで語の集合と比べる方式に変えます。ランナーではこの方式で、300秒を超えていた処理が0.2秒になりました。照合できなかったときは、「問題なし」ではなく「確認できなかった」と表示します。
2. 500文字を超える行も読みます。コードブロック内のディレクトリ構成図は、どの名前を扱うかを決めてから対象に加えます。
3. バッククォートで囲まれた1語の扱いを見直します。今回の誤報2件はどちらもこれでした。

## 証拠と限界

- 判定者は1人（Claude）で、検出器の出力が見える状態で判定しました。判定にはそれぞれメモを付け、[判定別記録](stale-01-evidence.json)にはすべてのコミットを載せています。規則の本文は載せていません。
- 標本は GitHub のコード検索の関連度順から選んだもので、無作為な標本ではありません。予定の20件に届かず17件です。
- Q2 は、管理者が直接直した古い記述だけを数えます。直されずに残っている古い規則の見逃しは測れていません。また候補の定義は、検出器と同じく「ドキュメント以外のファイル」を基準にしてコードの有無を判定します。
- 最初の実行 stale01 は、ランナーの `git grep` が300秒を超えたため、17件中2件目で止まりました。結果は書かれていません。ランナーの照合方法を変え、1語ずつの `git grep` と結果が一致することを確かめてから、stale01b で全件を実行しました。経緯は計画の amendments にあります。実行したコードの版は 3cb1b39 です。
- 時間切れの診断（各リポジトリの名前の数と秒数）は実行後に別に測ったもので、凍結した手順には含まれません。`make evidence` で、公開記録と計画の整合を確かめられます。
