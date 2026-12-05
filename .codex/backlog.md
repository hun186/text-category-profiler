# Backlog

> 類型：Accepted deferred work。這不是 Agent 自動產生的願望清單。

## Accepted Items

| ID | 優先度 | 狀態 | 項目 | 為何延後 | 完成條件 | 相依／阻擋 |
| --- | --- | --- | --- | --- | --- | --- |
| `BL-001` | High | In Progress | 將 `text_category_profiler/` 收斂為職責明確的 application package；詳見 [`text-category-profiler-package-migration.md`](text-category-profiler-package-migration.md) | Application-side path injection、legacy `PackageImport.py` providers、machine-specific `PythonModule` paths與 deployment 邊界已收斂；12 筆 bounded legacy/research manifest 已分流，PR #145 fresh targeted discovery 912 OK（2 SKIP）；PR #146 將 12 個歷史 XLSX 原 Git blob 分流、PR #147 分流 wiki article 研究樣本，本批再將 15 個 TXT 研究輸入原 Git blob 分流並更新手動 caller；本批將 Stage 4 現行使用的 Tulip 實作原 blob 移至 visualization 領域、更新 Test_result_Vis.py imports，並保留舊 tulip_utils lazy facade；13 個剩餘 package-root／巢狀 Dijkstra/Tulip 相容／vendor item 已建立 Git blob 身分 inventory 與 first-party AST import audit；`DB_utils.py` 的手動 entrypoint 舊裸模組匯入已改成 canonical integration path 並有無服務隔離測試；全 package 共 71 個 Git tracked 檔案已以明確 path ownership 清單分為 58 個 domain-owned（僅代表結構）與 13 個保全的 legacy entries，Hosted census 仍待驗證；44 個 canonical Python 模組新增按 first-party workspace/source area 分組的 AST import syntax 證據報告；15 個 bare-import 候選新增同目錄／祖先目錄／沒有附近第一方 provider 的靜態路徑證據，7 個無 scoped-import modules 新增 top-level __main__ guard 分類；`Graph_utils.py` 移除唯一 catch-all `from utilities` fallback 改由 canonical `flattenList` 直接匯入並加 no-service regression；本批 `old_MP_utils.py` 的 `timeNow` bare import 已指向明確 canonical provider 並新增無服務 characterization（Hosted CI／Review 尚待確認）；PR #157 已將 `df_utils.py` 的 4 件 bare imports 明確接到現有 legacy providers 並加入 no-service contract tests（21/21 Hosted checks PASS、正式 Review 無 Findings，已合併）；本批另移除 `core.utilities` 中隱藏 canonical import failure 的 catch-all `.MP_utils` fallback 並新增 AST regression（CI／Review 待驗證）；最近 main 稽核在 205 個第一方 Python 來源中仍有一筆 Stage 4 裸名 `reusable_components`，PR #170 已改為顯式 BertScript provider 且 24/24 PR-head CI 與正式 Codex Review 0 Findings 後合併；本批修正稽核對 `BertScript/migrate_class_table.py` 合法相對匯入的 false unresolved 註記（CI／Review 待驗證）；真實 GUI／CLI、外部及動態 callers 仍需查證 | 達成本計畫的整體完成條件，完成剩餘 package-root 內容分流，且在最新 hosted head 上取得 fresh dependency-light test suite 通過證據 | 先處理 `text_category_profiler/` root 的 residual inventory（tests/experiments/scripts/vendor/legacy），再做最終 lightweight suite；H100/CUDA acceptance 由 `KI-003` 獨立追蹤 |
| `BL-002` | Medium | In Progress | ATEI 跨專案分類資料交換與主系統整合載入 | AI 專用 review #385 已合併（23/23 CI、正式 Review 0 Findings）；後續工作移至 Auto-Collector，移植 PR [#2](https://github.com/hun186/text-category-profiler-auto-collector/pull/2) 已合併（2026-12-02，Hosted PR 狀態已確認）。保留來源直到相容性驗收；上游 [#30](https://github.com/hun186/text-category-profiler-auto-collector/pull/30) 已交付成對快照交換 v1 與 producer-side verifier（雙 OS CI、正式 Review 通過），[#31](https://github.com/hun186/text-category-profiler-auto-collector/pull/31) 已合併同基準多任務唯讀預覽。主系統 #394 wire preview 已合併 `34bf9a574c5739a39fdcc4e8f2146a071765f783`（23/23 workflows、24/24 checks、正式 clean，雙 OS 各 10/10；post-merge 23/23 PASS）。#395 directory preview 23/23 CI、24/24 checks、雙 OS 各 21/21 含實際 symlink，正式 Code Review clean，但獨立 Security Review 尚無完成證據，維持 HOLD。獨立 #396 `scripts/bl002_pair_difference_preview.py` 已合併 `8f9266c248f49e030595bc17560ab8e63f05ea08`（22/22 workflows、23/23 checks、正式 clean，[雙 OS 各 10/10](https://github.com/hun186/text-category-profiler/actions/runs/47251137312)；post-merge 22/22 PASS）。#397 已合併 `7db8a414dacbad5083d18a02dce1c242d3319742`（22/22 workflows、23/23 checks、雙 OS 各 20/20、正式 clean；post-merge 22/22 PASS）。三方差異預覽 `scripts/bl002_three_way_difference_preview.py`，必須明確提供三組 pair version IDs，驗證 bytes 綁定但不推定共同祖先；依精確端點群組及 ClassLabel 分類單邊、雙邊一致、分歧、缺失與修改衝突，無候選合併資料、無檔案讀寫。10 項新增合成測試、既有 10 項保留，雙 OS 已驗收。已實際查證 2026-11-26 Main `a5e9c704` / Collector `877637d7` 雙表原始 blob 相同且均為各自現行 tip 祖先；共同內容基準候選 PairVersionId `974e22da414a09c167d843da5d757f848c0676f263041685dd1a7eabb3378c55`。原始 bytes 雜湊、差異計數與限制見 `docs/bl002-historical-pair-base-evidence.md`（#398 已合併 `3364d8af6cdceefba1076b912115cd3ab6d05c80`，22/22 workflows/checks、正式 clean，post-merge 22/22 PASS）。新增獨立 `scripts/bl002_reconciliation_review_preview.py`，驗證三組 bytes pins 後產出六類人工審核佇列、Unicode casefold 一對一／歧義改名提示與新增關係／metadata 風險診斷；不產出合併雙表、不核准改名／刪除、不聲稱合併圖已驗證。#399 已合併 `95b5076ebf002386ac155e36ef317c4b9ec09f23`，22/22 workflows、23/23 checks、正式 clean，[雙 OS 各 30/30](https://github.com/hun186/text-category-profiler/actions/runs/47297007879)，post-merge 22/22 PASS。新增 `scripts/bl002_review_decision_preview.py`：三組版本與精確鍵綁定 ItemId、完整 PacketId、上限 10000 項超限拒絕，驗證 KEEP_LOCAL/TAKE_EXTERNAL/DEFER claims，拒絕過期、未知、重複、外部缺失及截斷鍵非 DEFER；KEEP_LOCAL 可保留本地缺失以拒絕新增。完成 claims 不代表身分、授權或圖譜驗收，不產出合併資料。#400 已合併 `ba2d936a16be6afe175395832506959a04c8d1ce`，22/22 workflows、23/23 checks、正式 clean，[雙 OS 各 41/41](https://github.com/hun186/text-category-profiler/actions/runs/47298027303)，post-merge 22/22 PASS。新增 isolated `scripts/bl002_memory_candidate_preview.py`：只接受完整 claims，以本地原有順序為底，整組取代或追加外部指定鍵，無既有鍵刪除；無變更時保留原始 bytes。檢查新增 metadata gap/orphan、casefold collision、重複列及關係、複數 relation、階層循環 residual；有新風險不回傳 candidate。#401 已合併 `5be9d08f3659dbef7a2d7e6cae591c852ef33ea9`，22/22 workflows、23/23 checks、正式 clean，[雙 OS 各 54/54](https://github.com/hun186/text-category-profiler/actions/runs/47300555963)，post-merge 22/22 PASS。實際查核 RunClassfier.py:57-70,73-87,196-265、pipeline/TextClassfier_utils.py、TextClassification_transformers.py:182-222,62-84,286-402、CombineTestResult.py:347-388：模型索引取實際 train.sql3 OutLabel 的排序 LabelList，非 ClassTable 列序；HF config maps 與模型 label list、dataset label list 應一致，TF15Bert 以機率欄位索引對應。既有 CopyModelRelatedFiles 目的檔存在則跳過，可能保留不一致 label list，未證實實機錯置。新增 `scripts/bl002_model_index_preview.py`：純 bytes 核對模型與 dataset 順序、HF id2label/label2id 與候選 primary pair pin、涵蓋缺口診斷。未載入模型、未驗證 tensor head、AK4/顯式補充圖譜或真實資料集；不授權推論。#402 已合併 `7c3ddc90c512e2c7f540acbbe83a0a21615709cd`（22/22 workflows、23/23 checks、正式 clean，[雙 OS 各 66/66](https://github.com/hun186/text-category-profiler/actions/runs/47301354649)，post-merge 22/22 PASS）。#403 既有 Stage 2 LabelList copy guard 已通過 24/24 workflows、雙 OS 各 77/77、正式 Code Review clean；2026-12-04 另請求正式 Security Review，HOLD 未合併。新 isolated `scripts/bl002_run_pin_preview.py` 以明確 run ID、來源模式、主雙表 ID、補充樹原始 bytes SHA256、樹順序及可選 LabelList pin 組成 immutable run pin，四階段可取得同一 bytes，錯誤／過期 pin 拒絕，不自動 fallback；#404 已合併 `fea5094305db1218083b0122e9c7743a280b2f71`（22/22 workflows、23/23 checks、正式 clean，[雙 OS 各 77/77](https://github.com/hun186/text-category-profiler/actions/runs/47303304837)，post-merge 22/22 PASS）。新增 isolated `scripts/bl002_legacy_tree_parser_preview.py`：依既有 LoadTree、LabelNormalizer、CapWords 語意比較 strict CSV 精確端點、正規化端點序列／multiset、重複次數、大小寫／符號正規化碰撞、空端點及非階層關係。AST 隔離執行實際 legacy 定義與合成 fixture、Git tracked primary / AK4 進行對照，僅輸出聚合計數；首輪雙 OS 各 88/88 PASS、22/22 workflows；實際主樹 strict 3283 / legacy 3275、8 筆首欄 # 前綴、1 正規化碰撞、20 非階層；AK4 6/6 一致。使用者 2026-12-04 確認 # 為刻意註解；8 筆首欄 # 是停用而非非預期漏讀，保留原始資料、不恢復。已追加正式契約，區分 raw CSV 和有效圖譜；新增明確單物理行註解抑制診斷、有效端點差異計數及三項回歸（行首、行內、引號／多行歧義）。舊 raw-row candidate 邏輯尚待 comment-aware gate，不得正式啟用。Windows/Ubuntu raw SHA 不同，root .gitattributes * text=auto、LF Git blob 已確認，checkout EOL 轉換為待驗證原因。正式 P1 Finding 指出既有 LabelNormalizer `filter((None).__ne__,...)` 在 Python 3.11 DeprecationWarning / 3.14 TypeError；已改為明確 is not None（保留空字串、順序、大小寫及重複語意）並增加 warnings-as-error 回歸。P1 修正 HEAD 95a78a9 已正式 clean、22/22 workflows、雙 OS Python 3.11 各 89/89、3.14 各 12/12 warnings-as-error（run 47305209420）；#405 已合併 `73ef7ab79d6bb51c5dbde5ee5de9c54b80dc6873`（23/23 workflows、26/26 checks、正式 clean、P1 thread resolved，[雙 OS Python 3.11 各 92/92、3.14 各 15/15](https://github.com/hun186/text-category-profiler/actions/runs/47309877411)，post-merge 待確認）。實際主樹 3283 raw / 8 intentional disabled / 3275 active、active normalized sequence 一致、非預期缺失／額外皆 0；AK4 6 active 一致。新增 `scripts/bl002_comment_state_preview.py` 三方 pins 驗證及 active/disabled/ambiguous 狀態差異，leading # targets 只作啟停提示；候選產生器於序列化後核對 local/candidate 物理行與有效端點投影，阻擋 ambiguous、可能啟停、既有停用列修改或移除及無法配對的行內註解伴隨端點異動。有效結構檢查排除停用列；原始資料不變、不核准啟停。12 項新增回歸待驗收（3.11 每 OS 104 項、3.14 每 OS 27 項）。既有三方/決策 raw keys 仍獨立保留，comment-aware report 另行提供，尚非 runtime authorization。不修改 production loader、不宣稱 downstream graph / model parity、正式快照接受或啟用。實際 `ClassesTree/ClassesTree_utils.py:135-155` LoadTree 按行去 # 註解再逗號切割，與 strict CSV verifier 語意不同；Stage 4 `BertScript/Test_result_Vis.py:207-211` 另行載入 ClassTable。補充樹只固定原始 bytes，未驗證 legacy parser parity、模型 checkpoint 或實際 stage 消費；不宣稱正式 run binding 或跨專案授權。候選僅記憶體 bytes 與內容 ID，不驗證審核者、共同祖先、模型索引相容或正式授權；禁止正式載入，非 runtime integration。上游 0fc4363 的基準 blob 未變，跨專案正式整合仍未授權。待明確採用基準、可信快照與缺失／改名／衝突決策；不推定跨專案血緣或核准。無共同基準推定、合併或正式啟用；詳見 `docs/bl002-snapshot-exchange-readiness.md`。 #403 original HEAD passed 24/24 CI and formal Code Review; independent Security Review remains HOLD. Conflict resolution preserves exact Stage 2 code/tests; new HEAD needs fresh gates. | 主系統 Local Only 預設不變；新增 opt-in 已提交雙表快照讀取、共同基準與衝突診斷、per-run 固定版本；測試版本落差、不可讀來源、未提交交易、回退或 fail-closed，避免自動覆蓋、刪除或無條件聯集。 | 已確認 producer v1 wire contract；待明確跨專案協調／consumer 驗收範圍、共同基準、可信快照交付與實機驗收，正式 runtime opt-in 尚未啟用；不再新增本 repo AI 專用審核歷史或 GUI；來源移除需獨立 PR 與 parity、caller audit。 |

### BL-001 結構進度快照｜2026-11-24

- 近期 #323～#334 對 root/Stage 1～4/Work-ID 的生命周期安全與輸入/備份路徑採不覆寫、不自動修復策略；#333 修正 root 階段呼叫共用 mutable `exeTimeDict` 的結構問題。
- #335～#336 將 Stage 4 DataTable 篩選運算抽至 `BertScript/visualization_filter.py`，保留大型 Dash 入口的舊函式介面；這是局部脫鉤，不等於整個 GUI callback 都已重構或 KI-008 已正式驗收。
- `text_category_profiler/` Git tracked 完整清單現為 **77 = 64 canonical domain owned + 13 legacy 保全 + 0 未分類**，比上方歷史紀錄的 71/58 更新。靜態檢查可執行 `python -m scripts.bl001_structural_readiness --output <private-result.json>`，報告中的 PASS 只證明目前 module/manifest boundaries，仍固定明示外部 caller、WorkPool、GUI、GPU、SQLite 全部未由此驗證。
- **維持 `BL-001 In Progress`**：外部與動態 callers 尚未查完、8 個 compatibility entrypoints 仍保留、部分 provider/資料行為及正式環境驗收仍在 Phase 0–3／KI 待辦；不能因 structural gate PASS 而自動更改 Backlog 狀態或刪除舊資產。

### BL-001 收斂路由｜2026-11-25（main `7009222`）

- #338/#339/#341/#342 已合併，Stage 4 回呼狀態、任務選取及分頁政策各有明確 owner；尚未宣稱所有 GUI 回呼重構或使用者實機驗收完成。
- #346/#350 已合併，8 個 legacy facade 受 API／import 契約保護，動態載入僅有 bounded AST evidence；外部 caller 未驗證，不移除保全路徑。
- #347–359 已合併的 WorkPool 防護保持 fail-stop；read-only recovery observation 不構成 resume 或 cleanup 授權。#359 已知目的地碰撞在備份前拒絕；晚到競爭仍可能留下備份。
- #362 已合併，ClassTable strict-order 驗證與分類資料變更的完整輕量 CI 生效；不核准分類 metadata。
- Phase 0–3 的剩餘項目與產品環境 acceptance 分開列於 [遷移收斂盤點](text-category-profiler-package-migration.md#2026-11-25-結構收斂盤點基準-main-7009222)。BL-001 維持 In Progress；不重跑已通過且未受變更影響的驗收，不以 PR 數作完成條件。


### BL-001 新功能開發基準｜2026-11-27（main `8c50da5`）

- #366–#375 中本輪結構改良 PR（#366、#367、#368、#369、#370、#371、#372、#373、#374、#375）均已合併；#376 排序修復亦已合併。#374 結構 Gate 最終 HEAD 全部 3/3 CI PASS、正式 Review 0 Findings；完整輕量測試 1790 項（1750 PASS、40 SKIP、0 FAIL），Windows／Ubuntu 結構 Gate 均 PASS。
- 本輪重大主流程結構安全改良收尾；後續可優先做已接受的新功能，沿用 canonical/stage-local owner 及防回退契約。詳見 [新功能開發基準](text-category-profiler-package-migration.md#2026-11-27-新功能開發基準main-8c50da5)。
- **BL-001 仍為 In Progress**；原始 Phase 0–3 殘餘與五項 external acceptance 未取消，不宣稱部署就緒或所有歷史技術債結案。新功能依賴或具體正確性問題才優先觸發剩餘重構；未核准的外部復原、資料變更、相容入口移除仍禁止。BL-002 狀態及人工分類審核要求不變。

## Candidate Ideas

只有使用者希望先保存、但尚未承諾實作的構想放這裡；Agent 在一般任務中不得自行累積建議。

| ID | 構想 | 需要先回答的問題 | 提出來源 |
| --- | --- | --- | --- |
| 目前無項目 | — | — | — |

## Backlog Item 格式

- 穩定 ID：`BL-001` 起，不重用。
- 優先度：`P0 | P1 | P2 | P3`，需反映專案實際定義；若未定義，使用 `High | Medium | Low`。
- 狀態：`Accepted | Ready | In Progress | Blocked | Done | Dropped`。
- 範圍：指出相關模組或 contract。
- 原因：說明為何不是目前任務的一部分。
- 完成條件：必須可驗證，不只寫「優化」或「改善」。
- 關聯：可連到 `KI-*`、`ADR-*`、issue tracker 或文件。

## 收錄規則

可以加入：

- 使用者明確接受的延後工作。
- 目前變更無法安全完成、但為正確性或相容性所必需的後續。
- 已存在且能以證據說明的技術債。
- 明確標記的暫時 stub，其完成條件已知。

不要加入：

- Agent 隨手想到的所有改善可能。
- 沒有問題敘述、價值或完成條件的項目。
- 已在外部 issue tracker 管理、且本檔不需作為工作路由的完整副本。
- 當前任務範圍內本應完成、卻只為提早結束而延後的工作。
