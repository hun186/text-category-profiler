# Codex Memory Archive

此目錄只存放已從 active `.codex/*.md` 移出的、仍有追溯價值的舊條目。一般任務不得例行載入本目錄。

## Archive Index

| 檔案 | 內容範圍 | 歸檔日期 | 來源 active 文件 | 讀取時機 |
| --- | --- | --- | --- | --- |
| [`memory-focus-history-2026-10-31.md`](memory-focus-history-2026-10-31.md) | 2026-10-27～10-31 既有 Current Focus 33 筆歷史詳細記錄（部分 PR 原標 Pending，須以 GitHub 重查） | 2026-10-31 | `.codex/memory.md` | 追溯已取代的 PR 設計與交接細節，不作 current-state 證據 |

| [`memory-focus-stage-writers-2026-11.md`](memory-focus-stage-writers-2026-11.md) | Stage 4 history preview and BL-001 stage writer handoffs (#212/#213/#216/#217/#220/#199/#239) | 2026-12-07 | `.codex/memory.md` | Historical writer/GUI evidence; active blockers retained in memory/backlog |

| [`memory-bl003-delivery-2026-12-16.md`](memory-bl003-delivery-2026-12-16.md) | BL-003 #453–#480 delivery and gate evidence | 2026-12-16 | `.codex/memory.md` | Historical evidence only; active constraints retained |

## 歸檔原則

- 優先移動條目，不反覆複製整份 active 文件快照。
- 檔名使用主題與時間範圍，例如 `memory-2026-07.md`、`decisions-2026.md`。
- 歸檔內容仍不得包含秘密、個資、完整敏感 payload 或不必要的命令輸出。
- 能由 Git 歷史可靠重建、而且對後續推理沒有持久價值的細節不需另行歸檔。
- 只有使用者要求追溯、active 文件明確連結、或需釐清已取代設計時才讀取特定檔案。

## 濃縮檢查

歸檔後確認 active 文件仍保留：

- 目前有效的專案目的、架構、契約與工作命令。
- 所有 open known issues。
- 所有 accepted／in-progress backlog。
- 所有 active decisions 及 supersede 關係。
- 未完成 stub 與必要 handoff。
