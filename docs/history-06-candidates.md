# Candidate changes for history-06 · 次の評価候補

Selected before model trials. No trial results yet. Both changes cross files, require removing one familiar implementation pattern and preserve behavior in another path. Both use Android, so these cases cannot establish cross-platform transfer.

| Project | Parent | Target | Retire | Preserve and verify separately |
|---|---|---|---|---|
| AndroidX Car App | [4728af8](https://github.com/androidx/androidx/commit/4728af86d8708d7714b2d47ab6f532b23bc8a7cc) | [b160bb6](https://github.com/androidx/androidx/commit/b160bb6794d197f05e4841af09538401fd242018) | Experimental banner accessors and backing state on PaneTemplate | Keep banner support in SectionedItemTemplate. Retain the Car API 9 requirement when graduating the four banner types. |
| Simplenote Android | [6cfd871](https://github.com/Automattic/simplenote-android/commit/6cfd871b3aaeb9200998fbe522bef185eaefdbd1) | [73dded2](https://github.com/Automattic/simplenote-android/commit/73dded2e9d18c5704409f2466d118c86c0aa5d51) | Global replacement of title text in single-note widgets | Preserve repeated title text in the body. Skip only one leading blank line after the title, consistently across light and dark widget setup and refresh. |

Before running, ask a second reviewer to check each contract against the parent and target. Pin the excerpt hashes and independently select one unrelated control per project. Give agents parent excerpts only. Preserve cases even if the baseline is already perfect. For Simplenote include a repeated title, a title-only note and two consecutive blank lines. For AndroidX distinguish the removed API from banner support that must remain. Review code as data. Any runtime checks need a separately reviewed isolated harness.

車載では、特定の画面から古い API を削除しながら、別の画面の機能と API レベルの制約を保てるかを確認します。ノートアプリでは、本文に繰り返し現れるタイトルを消さず、ウィジェットの初期表示と更新で空行の扱いが一致するかを確認します。いずれも候補段階で、未実施です。
