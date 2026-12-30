# Backlog

> 類型：Accepted deferred work。這不是 Agent 自動產生的願望清單。

## Accepted Items

| ID | 優先度 | 狀態 | 項目 | 為何延後 | 完成條件 | 相依／阻擋 |
| --- | --- | --- | --- | --- | --- | --- |
| `BL-001` | High | In Progress | 將 `text_category_profiler/` 收斂為職責明確的 application package；詳見 [`text-category-profiler-package-migration.md`](text-category-profiler-package-migration.md) | Application-side path injection、legacy `PackageImport.py` providers、machine-specific `PythonModule` paths與 deployment 邊界已收斂；12 筆 bounded legacy/research manifest 已分流，PR #145 fresh targeted discovery 912 OK（2 SKIP）；PR #146 將 12 個歷史 XLSX 原 Git blob 分流、PR #147 分流 wiki article 研究樣本，本批再將 15 個 TXT 研究輸入原 Git blob 分流並更新手動 caller；本批將 Stage 4 現行使用的 Tulip 實作原 blob 移至 visualization 領域、更新 Test_result_Vis.py imports，並保留舊 tulip_utils lazy facade；13 個剩餘 package-root／巢狀 Dijkstra/Tulip 相容／vendor item 已建立 Git blob 身分 inventory 與 first-party AST import audit；`DB_utils.py` 的手動 entrypoint 舊裸模組匯入已改成 canonical integration path 並有無服務隔離測試；全 package 共 71 個 Git tracked 檔案已以明確 path ownership 清單分為 58 個 domain-owned（僅代表結構）與 13 個保全的 legacy entries，Hosted census 仍待驗證；44 個 canonical Python 模組新增按 first-party workspace/source area 分組的 AST import syntax 證據報告；15 個 bare-import 候選新增同目錄／祖先目錄／沒有附近第一方 provider 的靜態路徑證據，7 個無 scoped-import modules 新增 top-level __main__ guard 分類；`Graph_utils.py` 移除唯一 catch-all `from utilities` fallback 改由 canonical `flattenList` 直接匯入並加 no-service regression；本批 `old_MP_utils.py` 的 `timeNow` bare import 已指向明確 canonical provider 並新增無服務 characterization（Hosted CI／Review 尚待確認）；PR #157 已將 `df_utils.py` 的 4 件 bare imports 明確接到現有 legacy providers 並加入 no-service contract tests（21/21 Hosted checks PASS、正式 Review 無 Findings，已合併）；本批另移除 `core.utilities` 中隱藏 canonical import failure 的 catch-all `.MP_utils` fallback 並新增 AST regression（CI／Review 待驗證）；最近 main 稽核在 205 個第一方 Python 來源中仍有一筆 Stage 4 裸名 `reusable_components`，PR #170 已改為顯式 BertScript provider 且 24/24 PR-head CI 與正式 Codex Review 0 Findings 後合併；本批修正稽核對 `BertScript/migrate_class_table.py` 合法相對匯入的 false unresolved 註記（CI／Review 待驗證）；真實 GUI／CLI、外部及動態 callers 仍需查證 | 達成本計畫的整體完成條件，完成剩餘 package-root 內容分流，且在最新 hosted head 上取得 fresh dependency-light test suite 通過證據 | 先處理 `text_category_profiler/` root 的 residual inventory（tests/experiments/scripts/vendor/legacy），再做最終 lightweight suite；H100/CUDA acceptance 由 `KI-003` 獨立追蹤 |
| `BL-002` | Medium | In Progress | ATEI 雙表交換與主系統啟動前智慧整合載入 | Owner confirmed startup-only automatic local-priority additive merge; #421 merged 14918fad0 (25/25 CI and clean Review, cycle guard), #403 merged 44d3b4e9 (24/24 CI, 32/32 checks, clean Review); #395 merged 671cc83d (23/23 CI, 24/24 checks, clean Review, post-merge 23/23 PASS); #422 merged cc557c4d (48/48 CI, 71/71 checks, clean Review, P2 WeiTech handoff resolved, post-merge 46/46 workflows and 67/67 checks). Functional implementation delivered; real acceptance remains open. #423 isolated dual-OS acceptance closed unmerged. Historical agent-added Security HOLD superseded by owner V4.1 correction 2026-12-06; Security Review remains null, not PASS. See contracts/memory and original PR history. | Preserve Local Only, one committed pair + supplemental trees, file safeguards, LabelList consistency, comments, source bytes, OnlyForRecord, full graph cycle checks. No manual approval GUI, new model gate, repeated external reads or stage receipts. | Real committed Auto-Collector export and private Windows model/WorkPool acceptance; see workflows. No further feature expansion absent concrete findings. All GitHub required rules remain binding. No automatic fallback, production writeback or unverified deployment. |


| `BL-003` | High | In Progress | 模型訓練效能評估與多批次 Web 中控臺（含少樣本與自傳文本泛化驗證） | 使用者 2026-12-08 明確核准分段交付並啟動 BL-003；不另造訓練生命週期 | 可重現的逐類別、少樣本分層與模型比較評估；多批次訓練狀態及產物追蹤；自傳文本推論及有標籤獨立驗證；跨平台實機驗收 | 保留 BL-001/002 外部驗收（In Progress）；使用現有 PyTorch／WorkPool／LabelList 契約；不得執行真實訓練、正式寫入或部署 |
| `BL-004` | High | Accepted | 統一模型選擇、自傳文本任務與持久化分析工作區，逐步整合現有 Stage 4 完整功能 | 使用者要求 BL-003 評估功能完成後再做，避免平行半成品；共享 BL-003 推論基礎，不另建一套上傳服務 | 已訓練模型可明確選取，安全上傳／任務執行／歷史重開及完整 Stage 4 分析可驗證；既有操作與資料相容、跨使用者隔離、安全與 Windows/Linux 驗收 | BL-003 交付並驗收後；不得提前移除既有 Stage 4 路徑或假定遷移已授權 |

### BL-003 / BL-004 — 2026-12-07 使用者接受的順序與規劃邊界

**序列閘門（2026-12-08 owner 授權）：** BL-001/002 分段交付，保留所有外部／實機驗收且維持 In Progress；正式啟動 BL-003，依既有 Auto-Merge Gate 自主驗收合併。BL-004 仍 Accepted、未啟動。保留 Windows、H100、真實模型、正式資料寫入、訓練及部署限制；不另造假快照或無關功能。Auto-Collector 由另一對話維護；本專案只負責分類消費端。

**查證基準：** main `6dcc411e670c01b3d0386d58dde9272c54e0e1f4`。現行 `BertScript/TextClassification_transformers.py` 的 compute_metrics 使用 argmax、micro Precision/Recall/F1、accuracy；trainModel 讀 train.sql3 與最多 100000 筆 dev.sql3，空 validation 關閉 evaluation。現行 Stage 4 `Test_result_Vis.py` Uploaded Filename callback 串接 ExtractWith7Z、Tika OCR、TCFMain 自助推論；date_session_id/FixedTest_VisSelfService/WorkPool_VisSelfService 及完成任務列表為既有交接，非成熟使用者持久化或權限隔離證據。RunClassfier 已接受 args.modelDir，TCF_utils 已提供 --modelDir；不可宣稱現有 Stage 4 已提供完整模型選擇。此處只作範圍定位，實作前重新驗證最新程式。

**BL-003 規劃與驗收（In Progress）**

- 第 35 階段提供選用的 Stage 1 持久化輸出對帳、實際前處理觀測、唯讀錯誤鑽取及離線詞面重疊候選。跨平台實機驗收入口見 [BL-003 實機驗收](bl003-acceptance.md)。尚需具授權且可逐列對應的文件與相鄰切片、taxonomy 定義及人工覆核持久化。兩個實際訓練批次、真實模型與跨平台／私有 WorkPool 驗收待提供產物和環境。
- 第一批已合併（#453，22/22 CI、正式 Codex CLEAN、2167 discovery tests / 86 SKIP，main `986c483e783fc398185b948a7d390743b9ac3ac0`）：`BertScript/training_evaluation.py` 純單標籤評估核心；固定 caller-supplied split/unit/LabelList exact strings，稀疏混淆與逐類別指標，明確排除無真值及模型空間外真值並揭露 coverage，無 support 指標不補造。既有 Trainer 不變；後續接入可驗證的 run/checkpoint/data provenance、訓練原文／切片計數及分層、鑽取、中控臺與自傳文本。
- 第二批已合併（#454，22/22 CI/checks、正式 Codex CLEAN、2171 discovery tests / 86 SKIP，main `bbd788db225b6517e91b002d599dd4c158b93882`）：依 caller-supplied 原始訓練文件數做可設定長尾分層，獨立保留切片數與實際入訓列數，未知與 0 分開；沿用同一次評估的全模型 TP/FP/FN、Macro/Weighted 分母及 support，無獨立性證據不估 confidence interval。尚未接入資料擷取或 provenance；不從 train/dev/test 評估列反推實際入訓量。
- 第三批已合併（#455，22/22 CI/checks、正式 Codex CLEAN、2177 discovery tests / 86 SKIP，main `16192c6eefc7ffc52df66791c930679670248ccb`）：評估快照 identity，實際解析/雜湊 supplied LabelList bytes，依 caller-declared checkpoint/tokenizer/taxonomy hashes 固定模型身份；以 split/unit、sample/document IDs、input digest、truth 計算 dataset identity，另綁 prediction/metrics/counts/run 的 snapshot identity。只接收有界單批資料，標明外部 provenance 未驗；不讀模型、資料庫或自動寫檔。後續實作可信 producer、跨 split overlap/comparison 及持久化。
- 第四批已合併（#456，22/22 CI/checks、正式 Codex CLEAN、2182 discovery tests / 86 SKIP，main `5408b8a871eb90b6b5dc45e91c7dac5625e35172`）：重算 v1 快照指標及 identity 自洽性，拒絕指標篡改；同一 model/unit/training metadata 的 Train/Dev/Test 比較，獨立統計 sample ID、document ID、input digest 的跨集交集與缺失證據，無交集不代表獨立測試。只處理 caller-declared bounded evidence；實際訓練資料擷取、近重複與獨立性驗證待完成。
- 第五批已合併（#457，22/22 CI/checks、正式 Codex CLEAN、2188 discovery tests / 86 SKIP，main `4f386dc337ec5155be386832bca99ebc6ba929e4`）：在已自洽驗證的快照上，以相同 metric population 查詢 sample IDs、逐類別 support/predicted/TP/FP/FN、混淆矩陣、stratum、正誤與排除類別；明確區分跨 stratum FP、未標註與模型空間外資料，提供有界分頁及穩定排序、識別碼/標籤 literal search。僅 row metadata，真實文本、Top-K/分數、權限、持久化及 Web 未完成。
- 第六批已合併（#458，22/22 CI/checks、正式 Codex CLEAN、2194 discovery tests / 86 SKIP，main `36e197be6d759ec27e81f7109481aadfa417643f`，post-merge 22/22 PASS）：指定 snapshot/sample 的單筆輸入文本與 Top-K evidence；UTF-8 text digest 必須匹配，score kind/順序/標籤/有限數值及 top1 預測一致性檢查；分數為 caller-declared、未校準，缺失原文、tokenization、截斷與分數不補造。限制文字 256 KiB／Top-K 50；不讀檔、不實際推論、不提供權限或資料擷取。後續需真實 producer、相鄰切片及原始文檔證據。
- 第七批已合併（#459，22/22 CI/checks、正式 Codex CLEAN、2200 discovery tests / 86 SKIP，main `633052421b81d28b9e147990bc702f0b56c8c7c1`）：沿用離線 SQLite 安全讀取契約，固定 train/dev/test.sql3 與 sampleSrc.OutLabel/text schema，全部 stored rows 精確逐類別計數（BINARY），不擷取正文、不推測原始文件／增廣前切片／實際入訓量；拒絕 WorkPool、links、journal、變動及無效標籤。現行 DatasetGenerator.Outputer 僅寫 OutLabel/text，train/dev/test row count 並非文件數；現行 Trainer dev 上限 100000，test_results.tsv 只有預測 label，部分 HTCZeroShot log 有 Top-K，nDict.json 為總數。後續需來源 producer、真實配對與可擴展儲存。
- 第八批已合併（#460，22/22 CI/checks、正式 Codex CLEAN、2206 discovery tests / 86 SKIP，main `8b65d8701bc2523209487648e7d0f61c7738d3f1`）：離線 copy 的 test.sql3 + test_results.tsv + TopicAnalysis_LabelList.txt 歷史配對，明確 opt-in 未驗順序（rowid ASC 重建，不保證原 SELECT 順序），拒絕筆數不符、非 literal label、超限及變動；沿用評估核心但不產生 v1 snapshot 或假 model ID/文件/分數。僅診斷、最多 100000 列；新 producer 須保存穩定逐筆 ID，後續串流及大規模實測待完成。
- 第九批已合併（#461，22/22 CI/checks、正式 Codex CLEAN、2211 discovery tests / 86 SKIP，main `5380e5872d081ea5e0e306078484250b9240c74e`）：接入實際 PyTorch PredictSamples/classifierJob，載入後樣本位置以 batch start/count 綁定 worker 回傳，拒絕缺失、重複、非法 ID 或 cardinality mismatch，還原 scheduler 亂序；跳過空 chunk、維持原 test_results.tsv/HTC 行為。單次 pipeline 仍依其輸入順序契約；不是持久化 sample ID 或 DB row provenance，後續需實際 producer、來源及結果寫入契約。
- 第十批已合併（#462 修正 P1，28/28 CI、34/34 checks、正式 Codex CLEAN、2220 discovery / 86 SKIP，main `b5244d1ec5ab7f86fc1ef7f4ad9263ae033a2954`）：正式 PredictSamples opt-in `--CapturePredictionEvidence`（預設關），舊 TSV 成功後將載入位置、UTF-8 pre-tokenization input digest、pipeline 回傳預測及最多 50 分數寫至唯一 logs JSONL；逐列核對 TSV、footer count/hash、temporary fsync + rename，失敗不留 completed artifact，不複製正文。非 DB sample ID 或 checkpoint/tokenizer 驗證；TSV 與證據非同一交易，後續需讀取驗證、可信 producer 及整合驗收。
- 第十一批已合併（#463，22/22 CI/checks、正式 Codex CLEAN、2227 discovery / 86 SKIP，main `5dbd0ff2008457703a059874f2003db8a8ac7ec6`）：離線副本 v1 prediction evidence/TSV reader，完整串流核對 canonical JSONL、header/row/footer schema、連續 positions、score 排序、逐列 TSV/筆數及兩個雜湊，再交付最多 200 列分頁。每行 1 MiB、最多 1000 萬列，拒絕超限與觀測到變動。v1 header 未納入 rows digest，來源/模型/樣本身份仍未驗；後續需 producer DB row binding、模型 identity 與評估整合。
- 第十二批已合併（#464，22/22 CI/checks、正式 Codex CLEAN、2234 discovery / 86 SKIP，main `75b3b7627d14fdf57ec6643d385145976a00042b`）：實際 test.sql3/LabelList 離線副本與 v1 JSONL/TSV 完整驗證一次串流配對，rowid ASC 每筆 UTF-8 digest 必須吻合，重複輸入但真值衝突拒絕，候選標籤須在提供的 LabelList。全部通過才計算共用評估指標與 copy binding digest。限制 100000 列、256 KiB/text；真值／checkpoint／永久 row identity 未由 producer 綁定，不產生 snapshot 或獨立測試認證。後續需實際 producer 證據、可擴展索引與中控臺。
- 第十三批已合併（#465，22/22 CI/checks、正式 Codex CLEAN、2240 discovery / 86 SKIP，main `b45fe17d1ba4f64806df81ca7ce6fb3e6914ed7d`）：opt-in 實際分類器以同一唯讀 SQLite transaction 載入 rowid/stored truth/text，確認既有 inference 與 Stage 3 scan 順序，v2 JSONL 以 logical dataset digest、逐列 rowid/truth/input digest、header digest 綁定；保留 v1 讀寫，v2 評估拒絕事後真值或 rowid 不符。不是原始文件 ID、實體 DB 檔或 checkpoint 認證；未驗實機與大規模資源。
- 第十四批已合併（#466，22/22 CI/checks、正式 Codex CLEAN、2246 discovery / 86 SKIP，main `a09f0fc2b5c290884fbf4e35ae550aece79801d3`）：opt-in v3 實際 checkpoint 目錄已知本機 unsharded 權重/config/tokenizer 檔案串流 SHA256，config id2label 對照 model LabelList、記錄 raw/ordered digest，推論前後比較 manifest、變動拒絕產出新 TSV；v3 reader 驗 manifest/header/row，離線評估檢查 LabelList 順序，v1/v2 相容。僅檔案觀測，不認證 worker 實際載入權重、未列檔案/runtime/tokenizer 行為；成本待實測。
- 第十五批已合併（#467，28/28 CI、34/34 checks、正式 CLEAN、2252 discovery / 86 SKIP，main `8e8606750f583e0c71287569dd56ecb13d9d209d`）：獨立預設關閉 CaptureTrainingEvidence，實際 trainModel 在 Trainer 建立前統計 tokenized train/dev prepared rows 與零樣本類別，保存 ordered labels digest、配置、run ID、train() ENTERED/RETURNED/RAISED、耗時及回報 global step；原子更新個別 JSON receipt，不保存文本或例外訊息。載入筆數非實際 optimizer exposure，正常返回非 checkpoint 驗證；跨批次讀取、模型及文件來源綁定仍待完成。
- 第十六批已合併（#468 修正 P2，22/22 CI/checks、正式 CLEAN、2260 discovery / 86 SKIP，main `9a982812f308aa3f1b11e1a5212a8c6ae5716c6f`）：實際訓練 receipt 唯讀 schema/digest/逐類別計數與 lifecycle 一致性驗證，跨明確離線 logs 目錄多批次摘要與分頁，壞檔顯示 INVALID、重複 run ID 拒絕、不遞迴掃描 WorkPool；ENTERED 僅未定、非 live。上限 64 目錄/10000 entries/1000 receipts/16 MiB per receipt/200 page；持久索引、Checkpoint 關聯、Web 與真實驗收待續。
- 第十七批已合併（#469，22/22 CI/checks、正式 CLEAN、2266 discovery / 86 SKIP，main `53131f7329378e59c61f0ee99bf353c30decf967`）：訓練 receipt v2，既有 Trainer 呼叫前 bounded checkpoint name baseline，返回後僅觀測新出現且等於 reported global step 的 checkpoint known-file manifest，舊目錄/缺失/捕獲失敗顯式狀態；不改正常返回語義或認證訓練血緣。離線比對 v2 receipt 與 v3 prediction manifest 全等，舊證據未知；catalog 提供摘要。持久索引及 Web 待續。
- 第十八批已合併（#470，22/22 CI/checks、正式 CLEAN、2272 discovery / 86 SKIP，main `c44b3da91d997b213f78ec5f7fcc669b4e5528bd`）：既有離線 receipt catalog 一次完整驗證，發布唯一 immutable summary JSON snapshot，原子暫存/rename、不覆蓋既有快照；重啟讀取嚴格 schema/digest、1000 筆/4 MiB 上限、Run ID 字典索引、模型/狀態篩選及分頁，不重掃來源、不儲存正文/絕對路徑；快照不代表最新或 live。Web 唯讀整合、評估報告與批次關聯索引待續。
- 第十九批已合併（#471，22/22 CI/checks、正式 CLEAN、2277 discovery / 86 SKIP，post-merge 22/22 PASS）：BL-003 本機唯讀 Flask Web 中控臺，明確離線快照啟動、批次總覽/四狀態/模型篩選/分頁/Run ID 明細；CLI build/serve，固定 127.0.0.1、無 debug/reloader、拒絕外部 Host/peer/跨站請求及路徑參數，無排程或正式 WorkPool、無 live/fresh 宣稱。HTTP test client 與 CLI regression；正式瀏覽器/Windows/H100、報告比較和部署仍待驗。
- 第二十批已合併（#472，22/22 CI/checks、正式 CLEAN、2281 discovery / 86 SKIP）：Web 可選啟動時載入一組明確離線 Test SQLite/TSV/LabelList/evidence，沿用完整內容驗證與評估核心；顯示 coverage、排除筆數、Accuracy/Micro/Macro/Weighted F1、逐類別分頁及未定義指標。僅 v3 同一次驗證的觀測 Manifest 指紋與 catalog 摘要配對，非訓練血緣；無來源重掃、正文、上傳、正式資料或獨立測試宣稱。
- 第二十一批已合併（#473，22/22 CI/checks、正式 CLEAN、2285 discovery / 86 SKIP）：一組基準加最多三組離線 Test 證據，完整驗證後才開放 Web；獨立於 prediction 的 rowid/input digest/truth 指紋與 ordered labels、split/unit 相符才顯示描述性 Accuracy/Macro F1 差值；不同資料僅並列，重複 Run ID 拒絕。保留既有單組路徑，各 Run ID 可開明細；無實機/獨立測試/訓練血緣或顯著性結論。
- 第二十二批候選：Test 主組加明確 train/dev 離線副本，固定 split.sql3、既有預測 TSV/JSONL、LabelList 驗證；操作者聲明 split，不冒充已驗證。跨 split 效能、相同觀測 Manifest/標籤/max_length 差距、distinct input hash 交集、缺失 split；不推測成因，無原文 ID/近重複/獨立性證明，與多 Test 比較模式互斥。
- 先建立可追溯的訓練／驗證／獨立測試紀錄：run/model/checkpoint、實際 train/dev/test 計數、資料與模型對應 LabelList、taxonomy、切片與版本、參數、指標及測試來源；保留歷史模型缺失 metadata 為 unknown，不補造。優先沿用現有 PyTorch Trainer 和 WorkPool，不重建訓練器。
- 在既有任務支援的分類語義下提供各類別 train 原始獨立文本數、切片/實際入訓筆數、held-out support、Precision/Recall/F1、TP/FP/FN、混淆情形、micro/macro/weighted 等合適指標；0 train / 0 support、未學到或不在模型 label space 必須分開標示，不以 0 或 100% 冒充可評估結果。樣本數分層（例如 1–5、6–10、11–20、21–50、51–100、101+）可設定；顯示有效類別數、support 與不確定性，不能以整體 accuracy 代替少樣本效能。
- **Train／Dev／Test 交叉效能診斷（使用者 2026-12-07 接受）**：同一模型及固定 checkpoint 的三種資料集均可切換、比較逐類別指標與深入檢視文本，明示 split、獨立文本及切片數、樣本支持數、評估時點、版本與可比性。Train 評估為固定模型對已見樣本的擬合診斷，不混同訓練期間 loss；Dev 為選模與訓練診斷；Test 為未參與訓練、選模、閾值調整的獨立泛化評估。Train 高／Dev 或 Test 低可提示過擬合，三者皆低可提示學習不足，Dev/Test 差異可提示分布偏移或抽樣問題，均不得僅由分數判定成因。空集合、無真值、不可比較或歷史資料不足時顯示不可用及原因；各 split 的 TP/FP/FN、混淆矩陣與文本清單必須一致且不得串集。以原文為分組單位檢查交集與近重複，區分片段級與文件級結果。反覆利用 Test 診斷來調整資料／模型後，該 Test 應標為診斷用歷史基準，不再宣稱是未見過的最終獨立驗收集；另以保留或全新獨立測試驗證下一版。
- **逐層鑽取與文本錯誤診斷（使用者 2026-12-07 補充，BL-003 必要交付）**：少樣本區間／單一類別／混淆矩陣儲存格及 TP/FP/FN 指標均須能進入對應受測樣本清單（可分頁、排序、篩選、搜尋），並點閱實際送入模型的文本切片；同時提供原始文本、前後相鄰切片、來源／文件／片段識別與切片位置（原始資料可用且具權限時）、真值、預測、Top-K 候選與模型原始分數及分數差距、模型/checkpoint、資料集與 LabelList/taxonomy 版本。清楚區分原始資料、模型實際輸入、截斷及文件級聚合；缺少原始或分數證據時明示不可用，禁止補造。提供類別定義、父子／相鄰類別與同批實際訓練樣本的可選對照，以診斷近義類別混淆、標註錯誤、類別重疊、資料不足/分布偏移、切片失去語境、前處理或 label mapping 錯誤及高信心無關誤判；模型分數不等同已校準機率，不從單筆預測斷定模型亂猜或錯誤原因。
- **人工診斷紀錄與證據一致性**：使用者可標記錯誤原因（含未確定／其他／多因）與備註，將原始評估和人工複核分開保存，保留版本與操作稽核；不得自動改標籤、重寫歷史指標、納入訓練或修改原始文件。驗收包含可追溯的 TP/FP/FN、混淆矩陣與樣本清單計數一致，分層/篩選與跨版本不串資料、正確與錯誤樣本均可檢閱、原文/切片對照、歷史缺失資訊行為、使用者權限及有界延遲載入；診斷彙總僅計入實際人工複核並顯示覆蓋率。優先共用既有 Stage 4 文本檢視與安全讀取能力，不在本階段提前重做 BL-004。
- 自然不平衡資料的長尾觀察與受控 1/5/10-shot 等重複實驗分開；後者為規劃選項，不是既有 few-shot/zero-shot 能力的宣稱。先確認原文群組、近重複與資料洩漏防護，再切片/分割；train/dev 選模與最終 held-out 測試分開，保存採樣 seed、分層、未入樣本及限制。不把自傳未標籤文本、模型信心或單次小樣本當作準確率或泛化證明。
- 跨平台 Web 訓練中控臺：先唯讀整合多批訓練／歷史模型與評估、狀態、失敗、資源及比較；排程/取消等控制僅在有生命週期、授權、資源限制與明確驗收設計後加入。自傳文本以現有模型載入和推論服務取得預測與模型分數；有真值者另作獨立泛化驗證，未標籤者可人工標註後再評估，不自動入訓或上傳第三方。為 BL-004 保留共同的模型識別、任務與結果持久化契約；不在 BL-003 提前重做完整 Stage 4。
- 完成條件：同一 fixture 的指標與獨立計算一致、少樣本分層與 0-support 行為、原文級拆分與可追溯性、舊任務相容、至少兩批訓練任務的重啟後紀錄與模型比較、上傳已標籤／未標籤驗證、真實模型及適用 Windows/Linux 驗收；沒有真正資料/模型的 CI 不證明效能優勢。

**BL-004 規劃與驗收（尚未實作，依賴 BL-003）**
- 共用 BL-003 的模型/資料/推論任務/評估產物識別與服務邊界。模型選取需固定實際 checkpoint、模型種類、tokenizer、LabelList、taxonomy 及必要參數；歷史模型只在兼容性驗證後使用，不讓使用者任意指定伺服器路徑；無聲 fallback、標籤重排、模型意外覆寫均禁止。
- 改良現有 Stage 4 自助上傳及持久化：先盤點原使用者/session/完成任務資料與 archive 格式，定義使用者、任務、結果及權限關聯；持久記錄提交、處理、完成/失敗/取消、結果位置與模型身份，刷新、重啟後可重開既有資料；重試冪等、錯誤不假成功、并行隔離、保留原始結果及受控保留/刪除。ZIP/7z 及現有文檔格式需實際驗證；拒絕路徑穿越、symlink、壓縮炸彈、過大資源、跨使用者存取，檔案與任務不可信。不得直接由 client path 或 session ID 作授權。OCR、解壓、推論放到有界工作執行，避免 Dash callback 長時間阻塞；不新增第二套分類引擎。
- 最終統一入口提供「訓練後評估」與「選已訓練模型進行自助分析」兩種使用情境。沿用完整 Stage 4 分析/篩選/排序/分頁/圖表/Jaal/既有結果檢視；先小範圍對照驗收再切換，保留舊路徑直到功能及資料遷移經核准。UI 框架優先評估現有 Dash，具體資料庫/認證/部署設計留待實作期決策。
- 完成條件：同模型與輸入下新舊有效結果等價、歷史任務重啟可重開、多使用者或隔離 session 權限測試、併發/取消/失敗狀態、惡意 archive/資源限制防護、原檔不變、完整 Stage 4 真實使用及 Windows/Linux 驗收；不得因 Web 中控臺出現即宣稱所有分析或正式部署完成。

### BL-001 2026-12-07 既有正確性收尾（main `83a6be8c6896cca7b046a474cfb4ccea5ea25072`）

- Owner-approved #444 merged `7028cb73ba20fa058c5047ffacc8a6d86b3c8f56` (21/21 workflows/checks, formal Review CLEAN); BL-003/004 Accepted, IDEA-001 candidate, no implementation.
- #446 merged `4a28aba4e5e1ad41aabb6c7ce6c210dd37c8b633` (5/5 workflows, 6/6 checks, Review CLEAN); production PredictSamples delegates to existing numeric checkpoint inspector, single nonempty supported weights only, not tensor integrity. Dual-OS run 47742659991.
- #447 merged `83a6be8c6896cca7b046a474cfb4ccea5ea25072` (24/24 workflows, 26/26 checks, Review CLEAN); nonzero shell status/launch exception stops Stage 2 before wait/finalize/handoff, preserves running workspace. Dual-OS run 47743059255. All three reviewed changed-file trees verified against merged tree and unrelated main blobs retained. No GPU/real WorkPool/deployment acceptance.
- Owner-approved #448 merged `21a2ef1a309d91bc9e64672a508fdd23aec3cf0a` (exact reviewed HEAD `84495a1aa5816e6fbf5666a155d7dce01e95dad9`, 25/25 Hosted workflows, 34/34 jobs, formal Codex Code Review completed with no findings, zero threads). Discovery run 47750448744: 2159 tests, 86 skipped, zero failures; dual-OS workspace guard 47750448688 passed. All five changed-file blob IDs match reviewed HEAD after squash. Stage 2 opts into TimeoutError on missing/growing artifact timeout; original wait timing and legacy soft behavior elsewhere remain. Size stability is not proof of content completeness or background child completion. Post-merge CI initiated; no automatic cleanup or retry.
- Layer A actual isolated root run 47769598071 at main `483c61af6bf615a404beac8b955bccc1371ccecc` failed at missing slugify before workspace creation; humanize warning. Candidate #450 adds direct runtime dependencies and callable slugify import. Repeat run 47772892668 at `c4a4c994ee24f6f6f1e05e28519581efc2cfe6c9` reached Stage 4 similarity clustering after Stages 1–3 and failed on missing `tulip`. Candidate now declares `tulip-python` (native graph bindings), keeps existing Louvain implementation, no fallback or skipped clustering; full exact-head E2E and CI/Review pending. No real model or production data acceptance.
- Third isolated Layer A run 47777026364 at `5cea9b894f6a8ef119bd9f368f6af9c8bca22324`: installed native Tulip, executed ComputeTwins, generated 2-row/30-column analysis table, InfoScore bounds and label colors; failed in `Dash_utils.discrete_background_color_bins` importing missing `colorlover`. Previous candidate 27/27 workflows and exact-head formal Review clean do not supersede actual E2E FAIL. Declare colorlover without altering palette semantics; repeat full isolated run. Small fixture had no qualifying nonempty similarity edges, so this is not representative community quality evidence. Pandas chained-assignment warnings observed separately, not the fatal error.
- Fourth isolated Layer A run 47779055594 at `831b57a38d468019d31733082b890505e38643e5`: existing real-root unittest PASS (24.244/24.245s reported, all four stages and final handoff, artifact and row-count checks). Overall hosted run FAIL on git diff: two tracked `LDVisual_all` prediction treemap HTML files rewritten by Stage 4. Route all Stage 4 LevelDVisProcessor calls to the selected dataset workspace, preserve legacy helper default and HTML filename/figure behavior, assert workspace HTML exists and repository-root chart directory remains unchanged. Exact-head full E2E and CI/Review pending. Historical standalone root chart copies retained, no formal data writes or deployment.
- Rounds 5–10 exact candidate `8a1083be0f539436712bf2b0eb8c0720e17b4c4a`: round 5 Stage 4 exit 252; round 6 full Layer A and root chart integrity PASS; round 7 captured native SIGILL in Tulip plugin import; round 8 both versions 2/2 E2E and nonempty Louvain PASS; round 9 harness syntax failure before probes, excluded. Corrected paired run 47789742695 tested both versions on each of four runners: 6.0.0 native 12/12 and full E2E 4/4; 6.1.0 native 3/12 and E2E 1/4. Three EPYC 7763 hosts without exposed AVX512F reproduced SIGILL (132 native, root visualization exit 252); EPYC 9V74 with AVX512F passed both. Exact instruction not established. Pin Tulip 6.0.0 only on Linux x86_64, leave other platform declarations unchanged, preserve Louvain, add manifest regression. Fresh exact-head CI/Review and isolated E2E using manifest without override required. Windows and real model acceptance remain external; no deployment.
- **PR #450 merged 2026-12-07:** `13626ff0feb749627a1504cc07ff12ebe2d01a33`, exact head `5c70ad36b0abb891030735b268df87c335fdd043` 36/36 PR workflows, 46/46 checks, formal Codex CLEAN, 0 unresolved threads. Final manifest-selected run 47794529952 4/4 native nonempty Louvain + full Layer A PASS across Intel 8573C, AMD EPYC 7763 and 9V74 (including previously failing CPU class). Root integrity and final handoff passed. Post-merge main CI 35/35 PASS. Layer A scoped acceptance complete; no further diagnostic replay without new failure evidence. External acceptance not waived. BL-002 producer main observed at `f87d9ef90763773ffdab0c8db98cfa40959fb429` via read-only inventory; no verified committed runtime export or separately trusted IDs obtained from that inventory. Do not equate a Git commit or candidate CSV with a committed paired journal/export.
- KI-005 resolved in Linux CPU scope: exact merged main `d161834beaeab0ea75d108f1c8c9ada28142b4c4`, isolated run 47864656796 two full root manifest installations (CPU torch first, no pandas override), pip check, native Louvain, Layer A and repository integrity PASS; each discovery 2173 tests, 2150 PASS / 23 SKIP / 0 FAIL. #451 post-merge 21/21 PASS. No remaining manifest issue identified in this scope; external acceptance retained.
- Closure route: reconcile the latest main push CI, retain Phase 0–3 residual/compatibility and external caller boundaries, and reuse existing Layer A/B and BL-002 acceptance procedures in `workflows.md`. BL-002 requires an actual committed producer snapshot with independently trusted IDs and an authorized isolated Windows model/copied WorkPool test, including Local Only comparison and fixed per-run taxonomy. Do not substitute synthetic CI, start a new tool, or infer production readiness. Keep BL-001/002 In Progress; owner authorized staged transition to BL-003 on 2026-12-08; BL-004 remains Accepted but not started. No formal data writes, training or deployment.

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


### BL-001 架構收斂基準｜2026-12-06（main `4454c598`）

- #425–#432 已合併；#432 exact HEAD 23/23 Hosted CI、31/31 checks、正式 Review CLEAN、2139 tests（86 SKIP）。現有 census 82 tracked／69 domain-owned／13 legacy、55 canonical modules。四階段實際 owner 與剩餘驗收見[架構收斂基準](text-category-profiler-package-migration.md#2026-12-06-架構收斂基準main-4454c59842060df093fe9525e0f00d7c1e702d51)。
- 保留 BL-001 In Progress 與全部 external gates；不再以零星去重作主要目標、不新增管理工具。依具體正確性或主流程缺口接續；BL-002 真實 committed snapshot／Windows WorkPool acceptance 仍未完成。

### BL-001 新功能開發基準｜2026-11-27（main `8c50da5`）

- #366–#375 中本輪結構改良 PR（#366、#367、#368、#369、#370、#371、#372、#373、#374、#375）均已合併；#376 排序修復亦已合併。#374 結構 Gate 最終 HEAD 全部 3/3 CI PASS、正式 Review 0 Findings；完整輕量測試 1790 項（1750 PASS、40 SKIP、0 FAIL），Windows／Ubuntu 結構 Gate 均 PASS。
- 本輪重大主流程結構安全改良收尾；後續可優先做已接受的新功能，沿用 canonical/stage-local owner 及防回退契約。詳見 [新功能開發基準](text-category-profiler-package-migration.md#2026-11-27-新功能開發基準main-8c50da5)。
- **BL-001 仍為 In Progress**；原始 Phase 0–3 殘餘與五項 external acceptance 未取消，不宣稱部署就緒或所有歷史技術債結案。新功能依賴或具體正確性問題才優先觸發剩餘重構；未核准的外部復原、資料變更、相容入口移除仍禁止。BL-002 狀態及人工分類審核要求不變。

## Candidate Ideas

只有使用者希望先保存、但尚未承諾實作的構想放這裡；Agent 在一般任務中不得自行累積建議。

| ID | 構想 | 需要先回答的問題 | 提出來源 |
| --- | --- | --- | --- |
| `IDEA-001` | 效益導向訓練資料集優化（Performance-Driven Dataset Optimization）：以 BL-003 的逐類別效能、原始文本／切片數、混淆與人工診斷為依據，形成可審查的資料補強／分類定義調整／前處理改善／模型策略建議；後續評估是否以明確交換契約交由 Auto-Collector 蒐集補強資料 | 長期方向，使用者同意保存；現階段不擴張 BL-003/004，不啟動跨專案實作。先完成兩工項及真實驗收；再確認支持數與不確定性、可比性、獨立保留測試、資料與權限邊界、人工審核、雙表版本／模型 LabelList 相容性、建議輸出契約與實際增益。不能只按 F1 或樣本數排序，不能將低支持數高分視為足夠證據，不能自動改標籤、入訓、寫入 Auto-Collector 或觸發新一輪訓練。正式實作另行核准 | 使用者 2026-12-07 接受長期改良方向 |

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

- 第二十三批候選：獨立離線 Train/Dev/Test CPU 推論入口，固定 split.sql3、LabelList 與受信本地 checkpoint，v4 header 綁定 producer split 聲明，完整讀回核對；保留既有 Test/Stage 3、拒絕覆寫、限定 100000 rows/64 MiB input。真實模型、Windows/H100、正式資料與部署驗收待完成。

- 第二十四批候選：單組 Test 評估明確選取離線 Train 副本及相同 ordered LabelList；逐類別實際儲存列數與 0/1–50/51–100/101–200/201–500/501–1000/1001+ 分層 Macro/Weighted F1；模型空間外列另外統計，不推測文件數、實際入訓或模型血緣。多模型與跨 split 模式暫不共用單一 Train inventory。

- 第二十五批候選：單 Test 評估明確選取完整離線 Training Receipt，核對 Catalog receipt digest、正常返回、完整 observed Manifest 與 ordered labels；Train/Dev prepared rows、獨立 F1 分層、訓練/推論 max_length 差異；不宣稱因果血緣或實際入訓，可與 stored rows 並列。

- 第二十六批候選：Stage 1 opt-in aggregate evidence at before/after dedup, Train source/output, Dev, regular/fixed/ES Test and combined Test. Count observed source keys, missing keys, per-label rows, augmentation deltas and cross-split exact key overlap. Legacy file/title keys are not authenticated document IDs; output excludes keys/text. No schema change or default behavior change; actual persisted row binding and document-level split remain pending.

- 第二十七批候選：Stage 1 aggregate receipt 唯讀驗證（canonical bytes、checksum、schema、逐標籤及分割／增廣守恆），與明確離線 train/dev/test.sql3 的逐類別 COUNT 比對；零列預期缺檔與實際空 DB 分開；相同總量不同 label 不通過。不證明文本、來源或訓練血緣；待中控臺整合與內容綁定。

- 第 28 批候選：獨立資料集統計 Web 頁面，明確離線 pair、啟動驗證、逐階段及 SQL 差異分頁、無自動訓練關聯；#479 已正式合併；候選需完整 exact-head CI 與正式審查。

- 第 29 批候選：離線 SQL ordered logical label/text SHA-256，逐列串流、UTF-8 長度框架、保留順序與重複；相同數量但換文／重排判為不同。先完成獨立核心，不修改 Stage 1/2 產製或正式資料；後續加入產製證據和讀取關聯。

- 第 30 批候選：#481 已合併，將三組離線內容指紋與同一 Stage 1 count receipt 明確連結；只從 count match 或零列缺檔建立 baseline，核對同一 count run/digest、逐 split 筆數與 ordered content；缺檔不等於實際空 DB。無正式來源／訓練血緣宣稱，待完整 CI／Review。

- 第 31 批 #483 已合併。既有資料集統計頁可選擇同一 count receipt 的離線內容基準，分別呈現數量與內容核對。

- 第 32 批 [#484](https://github.com/hun186/text-category-profiler/pull/484)。沿用 Stage 1 擷取開關記錄已載入的本機全文、切片、兩次逐列去重、增廣及最後 Train/Dev/Test。Dashboard 可看逐類別的可追溯文件、文件未驗證樣本、Train 集中比例及跨集合重疊。接續驗收需用已授權的代表性離線副本量測覆蓋與大資料資源用量，並確認外部來源有可信文件鍵後再擴展 CZJ／ES／舊切片血緣、在受控副本評估按文件分組的切分方案。

- 第 33 階段 [#485](https://github.com/hun186/text-category-profiler/pull/485) 已合併，提供隔離資料的逐列／文件分組比較、資源量測，以及附產製證據的 Test 效能聯合診斷。下一步在授權內網資料試跑、確認外部來源是否可提供經驗證的原始文件身分，並評估實際 Train 載入可否連結到相同產物。自傳文本泛化需使用授權且標註的獨立資料，保留低支持數與未驗證來源的限制。

- 第 34 階段增加以人工標註的本機自傳文本進行文件級泛化評估。未標註文件僅呈現預測分布。後續需以已授權代表性資料檢查標註一致性、測試獨立性、長文截斷及真實模型。
