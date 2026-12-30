# Architecture

> 類型：Current state。描述目前有效的系統模型；不要追加按日期排列的改動紀錄。

## 系統邊界

- 系統負責：文字資料整理、AI 輔助的 taxonomy／訓練集覆蓋調優、分類器資料集產生、BERT／XLM 訓練或推論、分類結果合併與視覺化分析。
- 系統不負責：目前未證實提供常駐 HTTP API、RAG agent runtime、正式部署或套件發布。
- 上游：文字檔、工作池任務、固定測試資料、模型目錄、可選 Elasticsearch／外部資料匯入來源。
- 下游：分類結果 SQLite／TSV／log／視覺化輸出與工作池交付目錄。

## 高階元件

| 元件／模組 | 責任 | 輸入 | 輸出 | 主要位置 |
| --- | --- | --- | --- | --- |
| Flow orchestrator | `TCFMain.py` 作為 compatibility composition root；dependency-light `PipelineOrchestrator` 只透過 injected ports 擁有資料轉換、分類、結果合併、視覺化、SDSMS merge 與交付的順序／條件；frozen `StageCommand` 純規格仍產生既有 shell command並由 root execution adapter 執行 | activated `PipelineContext`、injected stage/lifecycle ports | Stage call sequence、工作目錄狀態、最終輸出 | `TCFMain.py`, `text_category_profiler/pipeline/orchestrator.py`, `text_category_profiler/pipeline/commands.py` |
| WorkPool / delivery lifecycle | Root adapters 從既有 root configuration 派生 frozen `WorkPoolPlan`；`WorkPoolManager` 保留 reverse-sort/membership acquisition，`DeliveryManager` 保留 cleanup、patterns、Linux ownership，並在 final Work-ID move 失敗時回報原例外、只有移交成功後才記錄 Complete；`LegacyFileSystem` 對 Work-ID move 採不覆寫發布，且拒絕明確備份目的地 leaf 上的 symlink／junction／非目錄，仍保留原 filesystem callbacks | `PipelineContext`／root args、dataset dir、filesystem callbacks | selected work ID、processing／processed move、backup delivery | `text_category_profiler/pipeline/workpool.py`, `text_category_profiler/filesystem/legacy.py` |
| Parameter layer | `ClassfierOptionParser` 定義 CLI；root configuration 先以 frozen `PipelinePlan` 擁有 defensive-copied Namespace、root paths 與交付 patterns，再由明確 activation 以不覆寫目標的方式執行 WeiTech input rename／目錄建立與 process-count discovery；`TCFParameters.setArguments(argv=None)` 保留立即 activation 的 legacy wrapper | command-line args、平台資訊、注入 clock/runtime adapters | `PipelinePlan`、`PipelineContext`、activated argparse namespace、常數 | `text_category_profiler/pipeline/TCF_utils.py`, `text_category_profiler/pipeline/configuration.py`, `TCF_Params/TCFParameters.py` |
| Dataset converter | 建立分類器需要的 dataset／SQLite；`DataConverter.py` 保留 CLI composition root 與舊 import 相容名稱，stage planning／activation 位於 `stage.py`：先建立無 filesystem/logger 副作用的 frozen `StagePlan`，再 activation 為每次執行專屬的 `StageContext`；plan/context 共用 immutable `SourceConfig` 保存 root/fixed-test paths 與 source mode、immutable `OutputConfig` 保存 running/database directories 與 canonical artifact stems，並以 immutable `ConverterConfig` 保存具名 core reader settings、經驗證的 immutable split ratios 與 recursively frozen legacy policies；runtime discovery 結果另以 immutable `RuntimeConfig` 驗證後注入 context，source/WeiTech/extraction activation 由 immutable `ModeConfig` 固定 precedence 與允許組合，WeiTech work-pool/work-ID 另由 immutable `WorkspaceConfig` 限制為 bounded work-item path，legacy list/dict 只由 copy properties 提供；dependency-light `config` 提供固定 path names與 split/output/runtime/mode/workspace 設定驗證，但不執行 CPU/GPU discovery；stage-specific filesystem／hash／sampling helpers位於dependency-light `core/stage_utils`，不載入generic utility runtime；shared CLI、directory、model、label、FixedTest與handoff policies仍由`text_category_profiler.pipeline`提供，但只在runtime透過`pipeline_source` integration port載入；legacy extraction rule／converter／corpus builder只在對應task或WeiTech artifact啟用時透過`extraction_source` adapter載入；taxonomy argparse fields 先映射為 immutable `TaxonomyConfig`，再由 dependency-light `taxonomy` 邊界透過 injected loader 正規化 labels 並回傳具名結果；filesystem source 以 immutable `SourceSpec` 描述 discovery policy，regular `.txt`／`.ai2` 與 CZJ corpus title lookup 由 `sample_sources` 載入具名 document，regular source 再套用 label-aware cleaning；各文字來源經共同 `PreparedDocument` 邊界依序 normalization、slicing；sliced-text reader 再透過純 `sample_pipeline` 清整 segment layout、判定 malformed-segment label、選取 regex-based input label 並組裝 canonical row，reader job results 由該 pipeline 彙整並交給 dependency-free `sample_schema` 驗證共同必要欄位，最後轉 DataFrame；provenance path policy 位於 dependency-free `source_metadata`；切分前依 label/text 去重，以可測試的 split plan 建立 train/dev/test，再僅對 train 的少類樣本擴增 | 原始文字、固定測試資料、ES job config | `train.tsv`、`dev.tsv`、`test.tsv`、dataset DB | `DatasetConverter/DataConverter.py`, `DatasetConverter/stage.py`, `DatasetConverter/config.py`, `DatasetConverter/core/stage_utils.py`, `DatasetConverter/adapters/pipeline_source.py`, `DatasetConverter/adapters/extraction_source.py`, `DatasetConverter/taxonomy.py`, `DatasetConverter/sources/source_collection.py`, `DatasetConverter/sources/sample_sources.py`, `DatasetConverter/core/source_metadata.py`, `DatasetConverter/core/sample_pipeline.py`, `DatasetConverter/core/sample_schema.py`, `DatasetConverter/core/dataset_split.py` |
| Classifier runner | `RunClassfier.py` 保留 direct-script compatibility composition；dependency-light `classifier_stage.py` 定義 immutable `ClassifierPlan`、ready/running activation、authoritative command renderer、逐 call-site shell failure policy與 filesystem handoff，既有模型準備／推論實作仍由入口 adapter 保留 | dataset dir、model dir、resource availability | prediction output、model artifacts、logs | `BertScript/RunClassfier.py`, `BertScript/classifier_stage.py`, `BertScript/run_classifier*.py` |
| Result analysis / visualization | `CombineTestResult.py` 保留既有 pandas/SQLite computation 與 direct-script composition；`result_combination_stage.py` 的 `ResultCombinationPlan` 定義 authoritative canonical inputs、ready/running activation、成功才交給 visualization-ready suffix。`Test_result_Vis.py` 保留 Dash computation、layouts 與 callbacks；其 DataTable filter 語法與 DataFrame 套用由無 Dash/pandas import 的 `BertScript/visualization_filter.py` 維護並在原入口重新匯出；dependency-light `visualization_stage.py` 的 `VisualizationPlan` 定義 ready/running activation、hosted decision 與成功 completion handoff | prediction result、dataset DB、label list、visualization host/port intent | combined SQLite／分析資料／Dash UI | `BertScript/CombineTestResult.py`, `BertScript/result_combination_stage.py`, `BertScript/Test_result_Vis.py`, `BertScript/visualization_stage.py`, `BertScript/visualization_filter.py` |
| Shared utilities | 依領域提供 core、data、concurrency、pipeline、text、visualization 與 integrations 工具 | 跨模組 utility calls | 共用 helper behavior | `text_category_profiler/<domain>/` |
| Class tree tools | taxonomy graph、主站輕量 Cytoscape 與按需 WSGI 原版 Jaal Dash 子應用並存；四種佈局與 browser JS 由獨立 `hun186/jaal-topology-viewer` 固定 Git 版本提供，不依賴額外 8053 server | TopicTree.csv／TopicTree_AK4.csv、ClassTable.csv、安裝的 jaal_topology 套件 | 使用者主動載入的小型子樹或明確確認的全圖 | `ClassesTree/Visualization/embedded_tree.py`, `BertScript/embedded_tree_panel.py`, `BertScript/jaal_original_mount.py`, `ClassesTree/Visualization/jaal/jaalViewer.py` |
| ClassTable display metadata | 類別 CT／Explanation／Notes 顯示 metadata；CSV 與 TopicTree 放在同一 taxonomy data 目錄，兩者權威職責仍分離；BertScript loader 保留 dict API | `ClassesTree/data/ClassTable.csv` | 類別中文名稱／說明／Notes、Dash 欄位、人工維護／CSV merge | `ClassesTree/data/ClassTable.csv`, `BertScript/class_table_metadata.py` |
| Dataset optimization workspace | 以提示模板盤點 taxonomy 缺口、查核當前議題、設計類別與來源索引；由正文抓取工具將公開來源轉為待審核文本 | topic tree、代理人查核結果、來源索引 ZIP | 新增邊／子圖、來源索引、標記正文、抓取與驗證報告 | `TextClassificationDatasetOptimization/` |

## BL-001 靜態結構驗證與正式環境界線

- `python -m scripts.bl001_structural_readiness --output <private-result.json>` 只讀取 Git 追蹤檔案及模組 AST，確認 application package 的路徑擁有者、五個 root 階段、Stage 1～4 的 plan/activation seam、WorkPool lifecycle、獨立 Stage 4 篩選邊界。報告狀態 `PASS_STRUCTURAL_BOUNDARIES_EXTERNAL_GATES_PENDING` **不是**正式部署許可。
- 根入口五個 standalone stage adapter 的耗時 map 現在僅在省略參數時逐次建立，主 orchestration 仍明確傳遞當次共用 map（#333）；WeiTech 輸入目錄在 root activation 階段採 no-replace／路徑尾斜線防護（#334）。
- Stage 4 filter expression、DataFrame filter application 已從大型 Dash 入口分流（#335、#336），但 callback wiring 與 KI-008 Windows 篩選循環仍屬實際 GUI 驗證，不能由靜態 AST 推論通過。
- BL-001 的 13 個 legacy 相容與 vendor 資產仍依 manifest 原位保留；外部／動態 caller 未完整確認，不得因新功能而新增對它們的耦合或直接移除。
- 需要正式 WorkPool、模型/GPU、Windows GUI、資料庫/復原的驗收，仍依各 KI 與部署程序獨立執行，未完成時維持 `BL-001 In Progress`，不以 Hosted CI 取代。

## 主要資料流

1. `TCFMain.main(argv=None)` 經 `TCF_Params.planArguments()` 建立 root plan；`--doctor` 在此 activation-free 邊界執行 read-only diagnostics 並退出，一般流程才以 `activateArguments()` activation 後組裝 `PipelineOrchestrator` 的 stage/lifecycle ports。`setArguments()` 保留 plan→activate 的 legacy compatibility 行為；單純 import `TCFParameters` 不解析 process argv 或啟動 filesystem/process runtime。
2. Orchestrator 先呼叫 root `DataConvert()` adapter；該 adapter 必要時透過 `WorkPoolManager` 挑選 workID，再組出 `python DatasetConverter/DataConverter.py ...`，建立或定位 `_rdy_for_RunClassfier` handoff dataset。
3. `RunClassfier()` 組出 `python BertScript/RunClassfier.py ...`，分類器讀取 dataset 與模型目錄，輸出預測結果。
4. 若 `args.test == True`，orchestrator 依序執行結果合併、視覺化、可選 SDSMS merge，再呼叫 delivery port；任何 port exception 自然阻止後續 dependent ports。
5. Root `BackupAndClean()` adapter 將資料集目錄交給 `DeliveryManager`，後者透過 `LegacyFileSystem` 依既有任務模式搬回工作池、備份或清理暫存資料。

## 依賴方向與模組邊界

- 根流程應由 `TCFMain.py` orchestration；stage scripts 可被單獨呼叫，但其 CLI contract 需與 root flow 保持一致。
- Composition dependency 為 `TCFMain → PipelineOrchestrator → injected stage/lifecycle ports`；orchestrator 不 import stage implementations、process adapters 或 filesystem adapters。Filesystem lifecycle dependency 為 `TCFMain / root adapters → WorkPoolManager / DeliveryManager → LegacyFileSystem`，filesystem/workpool modules 不 import stage implementations。
- Diagnostics dependency 為 `TCFMain / unittest → text_category_profiler.diagnostics.full_pipeline → disposable child TCFMain`；outer self-test 在 activation 前退出，production 不 import `tests.*`。
- Root command specification 位於 dependency-light `text_category_profiler.pipeline.commands`，只保存既有 `python` executable、relative script path、Namespace forwarding 文字與 literal suffix；`TCFMain.py` 將 rendered string 交給 `text_category_profiler.execution.ProcessRunner`。`LegacyShellProcessRunner` 只負責 `shell=True`、`check=False` 的 legacy invocation，root-owned `RootFailFastPolicy` 才負責 non-zero report/raise；Stage 2–4 內部 process call sites 仍保有各自既有 policy，不依賴 root policy。
- Stage 2／3／4 的依賴方向為 canonical entrypoint → dependency-light lifecycle boundary → entrypoint-owned legacy computation/application adapter。Stage 2 不 import Stage 3／4，Stage 3 不 import或執行 Stage 4，Stage 4 不觸發後續 pipeline stage；各 stage 只用既有 directory suffix 做 handoff。Stage 4 planning 無 filesystem side effect，boundary 擁有 `_rdy_for_TestResultVis` → `_is_running_TestResultVis` 與成功後 `_rdy_for_Spike` 的決策。
- argv-list execution、shell quoting／escaping 改善與移除 `shell=True` 均明確延後，不屬於目前 command/execution boundary。
- 共用工具位於 repository root 的 `text_category_profiler/`，以 `text_category_profiler.<domain>.<module>` 匯入；舊頂層 `utils`／`tcf_utils` namespace 不再是 application code 的匯入邊界。Application tree 的 canonical entrypoints、support modules、legacy/manual scripts 與 test/experiment scripts 已不再使用 `PackageImporter.proc()`、machine-specific `PythonModule` search path 或 import-time cwd mutation；direct-script 相容入口只可由 `__file__` 推導 repository root。剩餘 `PackageImport.py`、`PythonModule/` 與兩個 executable consumers 全部位於 `BertScript/TRV_deploy/.../TRV/` deployment snapshot，該 snapshot 是獨立 legacy island，不得由 application tree import。
- `text_category_profiler` 的 domain packages 分別承載基礎工具（`core`）、資料/SQLite（`data`）、多程序（`concurrency`）、主流程（`pipeline`）、文字（`text`）、視覺化（`visualization`）與外部整合（`integrations`）；新程式不得再把已分流模組放回 package root。DatasetConverter 的 legacy class-tree integration 只可經 `adapters/tree_source.py` 在功能啟用時載入，避免 canonical entrypoint import 提前載入 pandas 與 filesystem runtime；converter root-path mode policy 位於 dependency-light `DatasetConverter.config`，不得為取得 roots 重新載入 `TCF_Params.TCFParameters` bootstrap。
- Dataset handoff 依賴目錄命名狀態（例如 `_is_running_DataConverter`、`_rdy_for_RunClassfier`）與檔名（例如 `train.tsv`、`test.tsv`、SQLite DB）。
- 禁止在未更新 contracts/workflows 前改名 stage handoff 檔案、目錄狀態 suffix 或主要 CLI option。
- 分類 taxonomy CSV 是本專案的 label/tree metadata；TACA 可作為相鄰的拓撲視覺化／編修工具，但主流程應優先透過明確 `--TopicTreeDir` 讀取本專案邊界內的 CSV，避免硬依賴 `../TACA`。

## 核心資料模型與狀態

| 名稱 | 意義 | 擁有者 | 儲存／生命週期 | 權威定義 |
| --- | --- | --- | --- | --- |
| argparse namespace | 跨 stage 傳遞的流程設定 | `text_category_profiler/pipeline/TCF_utils.py` | 每次命令執行產生 | `ClassfierOptionParser()` |
| Root pipeline plan/context | 每次 root run 的 normalized args、root-path policy、fresh output patterns 與 activated runtime values | `text_category_profiler/pipeline/configuration.py` | plan 無 filesystem/process activation；context 每次執行獨立建立 | `PipelinePlan`, `PipelineContext`, `build_pipeline_plan()`, `activate_pipeline_runtime()` |
| WorkPool dataset dir | stage 間 handoff 的工作目錄 | root adapters、`WorkPoolManager`／`DeliveryManager`、DatasetConverter / RunClassfier | 會被 rename、搬移、備份或清理 | `text_category_profiler/pipeline/workpool.py`, `datasetDirOutputDirPickers`, `TaskConnector`, stage scripts |
| TSV dataset | BERT classifier input | `DatasetConverter/` | 每次資料轉換產出 | `DataConverter.py`, BERT scripts |
| SQLite dataset/result DB | 樣本、固定測試與結果合併資料 | DatasetConverter / BertScript | 中間與交付產物 | SQL queries and filenames in scripts |
| Label/topic tree | 分類 label 與樹狀結構 | DatasetConverter / ClassesTree | input metadata and record files；新流程可用 `--TopicTreeDir` 將 taxonomy CSV 留在本專案邊界內，未指定時才走 legacy TACA 搜尋 | `TopicAnalysis_LabelList*.txt`, `TopicTree*` |

## 不變條件

- `TCFMain.py` 組出的 stage commands 必須使用同一套 CLI parser 可接受的參數。
- DataConverter 完成後至少需有 `train.tsv`、`dev.tsv` 或 `test.tsv` 之一；否則根流程會中止。
- 來源 DataFrame 應先依 `OutLabel`／`text` 去重，再切分為 train/dev/test；每個唯一來源樣本必須恰好分配一次，且不得跨 split 重複。訓練容量允許時，train split 應至少包含每個 label 一筆；少類樣本擴增只能在切分後作用於 train，不得改動 dev/test。
- 修改工作池搬移／清理邏輯前，必須先確認不會刪除或覆蓋真實任務資料。
- 任何外部服務寫入（SQL/ES）都不能被當成無副作用驗證。

## 錯誤、重試與回復邊界

- 失敗如何傳遞：root 的 generic runner 回傳 non-zero result 而不自行 raise；`TCFMain.run_stage_command()` 另套用 root fail-fast policy、記錄失敗並阻止後續 root stages。Stage 2–4 既有 `os.system()`／`CommandExecutor` return-code 與 Python exception 行為尚未統一，仍由原 call site 擁有。
- 重試責任：部分檔案 rename/move 有簡單重試；整體 pipeline retry policy 待確認。
- idempotency／去重：部分資料匯入與檔案 copy 有已存在跳過或 hash 去重線索；整體 pipeline idempotency 待確認。
- rollback／補償：工作池備份與搬移流程存在，但安全回復條件待確認。

## 安全與信任邊界

- 身分與權限：本機檔案系統與可能的 DB/ES access；具體權限待確認。
- 敏感資料：原始文本、工作池資料、模型、內部路徑、DB/ES credentials；不得寫入 Codex 文件或測試輸出。
- 外部輸入驗證：CLI args 與資料檔內容驗證待確認。
- 高風險操作：搬移／刪除工作池目錄、批次寫入 DB/ES、訓練／推論模型產物覆寫。

## 效能與營運邊界

- 主要規模假設：待確認；程式含多程序、GPU/CPU resource conformer 與大型資料線索。
- 可能的瓶頸：資料轉換 I/O、SQLite 查詢、模型推論／訓練、Dash 視覺化載入。
- 可觀測性：MPlogger 與 stage_time_cost log 線索；集中式 telemetry 未確認。
- 已知部署限制：未確認正式部署；BertScript 子目錄含 Dash/GCP 範例但不代表根專案 canonical deployment。

## 架構導覽

| 想修改的能力 | 優先查看 | 相關測試／契約 |
| --- | --- | --- |
| CLI args 或預設流程 | `text_category_profiler/pipeline/TCF_utils.py`, `TCF_Params/TCFParameters.py`, `TCFMain.py` | `CONTRACT-CLI-001` |
| 資料轉換 | `DatasetConverter/DataConverter.py`, `DatasetConverter/sources/source_collection.py`, `DatasetConverter/core/source_metadata.py`, `DatasetConverter/core/sample_pipeline.py`, `DatasetConverter/sampleHandler.py` | `CONTRACT-FILE-001` |
| 分類器執行 | `BertScript/RunClassfier.py`, `BertScript/run_classifier*.py` | `CONTRACT-FILE-001` |
| 結果合併／視覺化 | `BertScript/CombineTestResult.py`, `BertScript/Test_result_Vis.py` | `CONTRACT-FILE-002` |
| 共用工具 | `text_category_profiler/<domain>/` | `tests/test_package_layout.py` |

### BL-003 Stage 1 source diagnostics

The explicit Stage 1 capture threads one count/lineage observer through regular loading and secondary Test readers. `SampleReader` describes a read before filtering and returns its trace alongside the ordinary row list. Collection attaches private local-text ancestry to emitted rows, and dataframe deduplication, splitting and Train augmentation carry it forward. Writers and statistics receive the legacy column projection. The Stage 1 receipt publishes aggregate coverage and observed overlaps, and the offline dashboard reads it alongside the same SQLite count reconciliation boundary. The trainer continues to consume the existing split schema.

The isolated split experiment shares real source readers and writers with Stage 1. It injects a seeded allocation policy and pre-read FixedTest frame without changing the normal Stage 1 entrypoint. The experiment's sealed content receipt flows into the existing offline Test predictor and validates against the Dashboard's count and evaluation views before joint diagnostics are prepared.

Opted-in Stage 1 also fingerprints the SQLite outputs after writing. The Trainer capture scans the existing tables and records the observed stored rows and tokenized input prefix in the same receipt that carries the training and checkpoint observation. The offline Dashboard joins the receipts to verified copies by content and model manifest. Text review reopens only the explicitly selected, verified evaluation database. The standalone lexical overlap audit reads an independently supplied full-document export and leaves source identification and split generation with the existing conversion flow.
