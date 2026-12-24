# Stale-rule check · stale-03 · 検出結果を伏せたラベル付け

2026-12-24 · stale-03 (run stale03) · [Evidence / 判定別記録](stale-03-evidence.json) · [Frozen plan / 凍結した計画](../evals/stale/stale-03.json) · [Runbook / 手順](../evals/stale/README.md#stale-03--独立したラベル付け) · [stale-01](stale-01.md)

**Finding.** The held-out set gives no estimate: none of its 11 candidates was stale, and the check flagged nothing. On the development set, labelled without per-item detector output, the check flagged 6 of 8 stale references. Of its 7 findings that matched a candidate, 6 were right. The development set motivated the detector's last changes, so these figures do not show how it does on new repositories.

## 結果

2つの組は合算しません。

| | 検証用（5件のリポジトリ） | 開発用（17件のリポジトリ） |
|---|---:|---:|
| 候補 | 11 | 45 |
| stale（古い記述） | **0** | **8** |
| prohibited / not_reference / still_exists / uncertain | 0 / 10 / 1 / 0 | 2 / 35 / 0 / 0 |
| stale のうち指摘できたもの（再現率） | 測定できず | **6 / 8** |
| 候補に対応した指摘のうち正しいもの（精度） | 測定できず | **6 / 7** |
| 候補に対応しない指摘 | 0 | 1 |

開発用の stale 8件と、誤報1件です。

| リポジトリ | 名前 | 判定 | 検出器 | 根拠のコミット |
|---|---|---|---|---|
| nekename/OpenDeck | `copiedContext` | stale：`copiedItem` に置き換え | 指摘 | [335cefa](https://github.com/nekename/OpenDeck/commit/335cefa) |
| nekename/OpenDeck | `save_profile` | stale：手本のコードが、置き換え前の関数を呼ぶ | **見逃し**：コードブロックを読まない | [0a0072a](https://github.com/nekename/OpenDeck/commit/0a0072a) |
| yelog/antdv-next-admin | `DatePicker`、`DateRangePicker` | stale ×2：自動インポートの除外設定を削除 | 指摘 | [97a672d](https://github.com/yelog/antdv-next-admin/commit/97a672d) |
| yelog/antdv-next-admin | `vendor`（`vue-vendor`、`chart-vendor`） | stale：チャンク分割の設定を削除 | **見逃し**：ハイフンを含む名前を抽出しない | [7d4ab89](https://github.com/yelog/antdv-next-admin/commit/7d4ab89) |
| symfony/ai | `OLLAMA_HOST_URL`、`LMSTUDIO_HOST_URL`、`DOCKER_MODEL_RUNNER_HOST_URL` | stale ×3：`examples/.env` から削除 | 指摘 | [c82a4fb0f](https://github.com/symfony/ai/commit/c82a4fb0f) |
| vllm-project/agentic-api | `try_join` | not_reference：外部ライブラリのマクロを手法として勧める行 | **誤報** | [47e9a71](https://github.com/vllm-project/agentic-api/commit/47e9a71) |

候補に対応しなかった指摘は elementor-mcp の `emcp_pro_fs` です。検出結果を見た後で判定したため、上の数字には含めません。2か所のうち1か所は、消えた関数を今も使うように説明していました（stale）。もう1か所は「この関数はどこにも定義されていない」という正しい注意書きでした（prohibited）。どちらの行も関数が消えた後に書き直されていたので、候補の定義から外れました。

## 読み取れること

- **検証用の組では何も測れていない。** 古い記述が0件なので、再現率も精度も出せません。言えるのは、5件のリポジトリで誤報がなかったことだけです。
- **件数ほど独立した事例はない。** stale 8件のもとになった変更は5つです。指摘できた6件は3つの変更に、見逃した2件は残りの2つに対応します。
- **コードブロックの見逃しが再び出た。** stale-01 の見逃しでも、6件中3件がコードブロック内でした。
- **新しい種類の誤報が出た。** プロジェクトが使わなくなった外部ライブラリの名前は、消えたコードと区別できません。

## 限界

- 判定者は1人（Claude Opus 5.6、1セッション）で、人による確認や二重判定はしていません。stale-01 の判定者も Claude でした。
- 判定者は個々の検出結果を見ていませんが、[引き継ぎ資料](evaluation-handoff.md)にある stale-01 の集計と誤報の例、検出器を呼び出すランナーのコードは読んでいました。
- ラベルとシートのハッシュは `reveal` の前に記録し、実行後に一致を確かめました。値は[判定別記録](stale-03-evidence.json)にあります。
- 計画では候補を3文字以上の単語としましたが、流用した語彙の処理が4文字以上しか読まないため、3文字の単語は候補になっていませんでした。
- 候補は、行が最後に書かれた時点のコードに同じ綴りであった単語だけです。`emcp_pro_fs` のように、消えた後に書かれた行の古い記述は再現率に入りません。
- elementor-mcp は200件の上限で、2,894個の名前のうち200個だけを照合しました。残り21件のリポジトリはすべて照合しました。

## 次の作業

この結果は、凍結した時点の検出器のものです。その後の変更は[引き継ぎ資料](evaluation-handoff.md)に記録し、新しい評価で確かめます。stale-03 の数字は書き換えません。

1. コードブロックを読む変更を、stale-01 と stale-03 の見逃しでオフラインに再現してから試します。
2. 効果は、古い記述が実際に含まれる新しい標本で確かめます。検証用の組が0件だったので、候補の数ではなく stale の数を見込んで標本の大きさを決めます。標本の取得にはネットワークを使うため、事前に確認が必要です。
