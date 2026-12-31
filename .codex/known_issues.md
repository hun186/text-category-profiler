# Known Issues

> 類型：Verified open problems。只保存已證實、尚未解決，而且可能影響後續開發或使用的問題。

## Open Issues

| ID | 嚴重度 | 問題 | 影響範圍 | Workaround | 證據 | 狀態 |
| --- | --- | --- | --- | --- | --- | --- |
| `KI-011` | High | Stage-local `dfToSQL` 原本缺少 `text` 時，`replace` 可先覆寫原表，而 SQLite 雙引號回退語意可能將 `CREATE INDEX ... ("text")` 當成常值運算式索引並回報成功 | DatasetConverter／BertScript stage-local SQLite 輸出，若欄位選取缺漏會破壞原有輸出資料 | 部署前確認 DataFrame 與所選欄位包含 `text`，勿以正式 DB 重現；候選分支在 `connect` 前 fail-closed 驗證 | `text_category_profiler/data/stage_sql.py`；私有磁碟 SQLite 重現與 `tests/test_bl001_stage_sql_shared.py` | Open（PR #240 已經明確授權合併至 main；內網部署及 Windows／WorkPool 實機驗收仍待完成） |
| `KI-012` | High | Stage-local `sampleSrc` replace 與 `text_Index` 建立分兩步，寫入程序於表替換已提交後／索引建立前終止時可能留下新資料及缺失索引（即使 `PRAGMA integrity_check=ok`） | `DatasetConverter`／`BertScript` stage-local SQLite writer 的中斷恢復與後續索引依賴 | 不在正式 WorkPool 注入中斷；部署前保留獨立備份及現有狀態監控；下一批需設計經 Review 的原子 commit／recover 方案，再做私人測試與 Windows/內網驗收 | `text_category_profiler/data/stage_sql.py` 寫入順序、私人隔離程序中斷重現；`scripts/bl001_stage_sqlite_atomicity_probe.py`；2026-11-16 Windows/Anaconda 私有 SQLite 實測：integrity=ok、original_preserved=false、new_partial_rows_present=true、text_index_present=false | Open（核心修復 Windows 私有 SQLite 實機已 PASS：原子性 21 tests、PASS_ATOMICITY、持鎖測試 PASS，多程序六項 PASS；**正式 WorkPool、殘留候選表清理與大型資料驗收仍未完成**） |
| `KI-010` | Medium | Windows Anaconda PATH 包含獨立 `.` 項目時，CombineTestResult 成功後完整 Stage 4 於 Tulip 預檢立即中斷（`TULIP_WINDOWS_PATH_RELATIVE`） | 已完成分類的 `_rdy_for_TestResultVis` 待視覺化工作池、完整 GUI 啟動 | 舊版同一 CMD 暫時清除獨立 PATH `.` 再**只執行 Stage 4**；修正版共用 `execution.process` 路徑修復：TCFMain 在啟動分類前清理／驗證，Stage 4 直接啟動時清理，延遲 Tulip import 前重驗；僅刪除 `.`, `.\\`, `./` 等目錄等價項，其他相對路徑仍 fail closed，Doctor 不寫入環境 | 2026-11-09 Windows/Anaconda：dataset_20261109140948_PytorchMMBERT_pt8059 已完成 CombineTestResult，Stage 4 `Test_result_Vis.py:34` 因 PATH `.` 中斷；`tests/test_visualization_stage.py`、`tests/test_stage4_doctor.py` | Open（程式修正候選；Windows 重新執行 Stage 4 與完整 GUI 尚未驗收） |
| `KI-003` | Medium | 已有隔離 root smoke，但尚缺 post-merge real-model/GPU acceptance evidence | 完整 runtime 驗證 | Layer A 啟用時必須 PASS；Layer B 留待明確 real-runtime inputs 與 H100/CUDA acceptance | `tests/test_full_pipeline_smoke.py`、`tests/test_full_pipeline_real_runtime.py`、`.codex/workflows.md` | Open |
| `KI-009` | Medium | Windows/Anaconda 安裝 TensorFlow 但其原生 DLL 無法初始化時，PyTorch 的 `from transformers import BertModel` 仍可能間接匯入 TensorFlow 而中止 | Stage 2 `PytorchMMBERT`、`PytorchXLM` 等 transformers 分類入口 | Windows CMD 以 `set "USE_TF=0"`、`set "USE_TORCH=1"` 在同個終端機啟動；本 PR 在 PyTorch 專用入口先設兩旗標 | 使用者 2026-10-28 Windows 實機：未設 env 發生 `_pywrap_tensorflow_internal` DLL 錯誤；設 env 後 BertModel import 及完整流程 PASS | Open（自動設定待 Windows 實機驗收） |
| `KI-008` | High | Stage 4 Dash 篩選時 table→filter→chart→page_current 回授循環；非空 filter 在表格重掛載時重複寫 SQL/XLS，0 筆篩選會鎖死 Windows UI | Windows Dash 前端、輸出磁碟及 CPU，受影響的 Stage 4 工作池可能停在 `is_running_TestResultVis` | 未更新前先關閉 Stage 4 服務，勿反覆重跑或手動改名工作池。候選修正：將 Filter 回傳加 revision 狀態、斷開 chart→page_current→table 強制回授、以最後篩選狀態擋掉重掛載重算、針對同頁重新掛載擋自我觸發 | 2026-11-09 Windows/Anaconda 使用者實機：`{InfoScoreMean} i< 10`、0 筆、`FilteredDF_update → ChunkDF_update → table_update` 反覆執行並寫入 `FilteredPreambleCols_df`；`tests/test_visualization_stage.py` 回歸測試 | Open（Hosted CI／Review 尚需驗證；Windows 真實篩選、清除、排序、翻頁尚未驗收） |
| `KI-006` | High | Elasticsearch credential 曾硬編碼於 repository source/sample config/setup notes；current source 已移除 tracked credential literals，runtime config 改由 `TCP_ELASTIC_PASSWORD` 注入，但既有 Git 歷史仍可能包含舊值，外部輪替狀態尚未確認 | 仍接受舊 credential 的 Elasticsearch 環境 | 立即在 Elasticsearch 端輪替該 credential，部署時以 `TCP_ELASTIC_PASSWORD` 注入；不要把新 secret commit 到 Git | `tests/test_es_secret_config.py` 掃描 current tracked ES surfaces；Git history 未重寫 | Open |

## Issue Details

### `KI-012` — Stage-local SQLite writer 替換資料／建索引中途終止

- 現行 `data.stage_sql.write_stage_sql` 先由 pandas `to_sql(if_exists="replace")` 替換 `sampleSrc`，再於同一 SQLite connection 執行 `CREATE INDEX "text_Index"`；兩者並非經已證實的單次原子提交。
- 開發隔離暫存 SQLite 程序終止測試：在 to_sql 返回、建立 index 之前暫停並強制終止 writer，可觀察到「新資料出現、text_Index 缺失、PRAGMA integrity_check=ok」。SQLite 完整性不等於應用資料／索引階段完整。
- 使用者 Windows 在 2026-11-16 執行的 `run-bl001-sqlite-lock-check.bat` 為五項 PASS，但終止的是**持鎖程序**，不包含 writer 中途終止。新診斷 `run-bl001-sqlite-atomicity-probe.bat` 待 Windows 實測；仍只准私人臨時資料庫。
- **已合併原子提交修復（PR #260，正式 WorkPool 尚未部署驗收）**：pandas 對新建唯一候選表寫入並提交後，透過 `BEGIN IMMEDIATE` 在單一交易中完成 `DROP TABLE sampleSrc`、同名 `CREATE TABLE`、交易內 `INSERT ... SELECT` 複製候選資料（維持 dependent views）、pandas 原 `ix_sampleSrc_*` 索引重建及 `text_Index` 建立；失敗時 rollback 保留舊表。保留原兩個 Stage-local API，不自動刪其他程序留下的候選表；中途遭 SIGKILL 可能留下 `__bl001_stage_*` 孤兒表，需隔離測試、明確擁有者協調和清理策略。這種方式增加完整資料複製 I/O／磁碟暫存成本，需測量大資料與網路磁碟；不應以 CI 綠燈宣稱 Windows／正式 WorkPool 已驗收。
- **多程序 Windows 私有 DB 實測 PASS（2026-11-16）**：新增兩種實際子程序重疊情境，分別在 BEGIN IMMEDIATE 之前及取得交易鎖之後停住 writer A，交錯啟動另一個 writer，驗證提交者資料與索引不會被另一程序的中斷破壞，以及 `__bl001_stage_*` 孤兒候選表只被觀察、不被其他 writer 自動刪除。工具 `scripts/bl001_stage_sqlite_overlap_acceptance.py` 使用獨立 TemporaryDirectory、不接受 DB 路徑；僅測兩個定點，不能判定正式 WorkPool 並行或孤兒表可安全移除。
- **Windows/Anaconda 修正版實機證據（2026-11-16）**：`run-bl001-sqlite-atomic-fix-check.bat` 結果為 `Ran 21 tests ... OK`、`PASS_ATOMICITY`（`original_preserved=true`、`new_partial_rows_present=false`、`text_index_present=true`、`integrity_check=ok`）、跨程序鎖測試 `PASS`、`STATUS=PASS_KI012_PRIVATE`；`run-bl001-sqlite-overlap-check.bat` 六項檢查全部 PASS、兩種中斷各留下 1 張候選表（`orphan_candidates_after_pre_swap_kill=1`、`orphan_candidates_after_mid_swap_kill=1`），scope 均為 `private_tempfile_only_no_workpool`。這證明指定私有情境安全性，不代表正式資料庫／所有並行情境。
- **候選表唯讀檢查候選（待 Windows 另外驗收）**：提供獨立唯讀 SQLite 離線靜止複本的候選表名稱盤點，僅比對 `__bl001_stage_<32hex>`，同時拒絕格式異常的前綴表、WAL/journal sidecar、缺檔、schema 不符。名稱只能說明候選表存在，**不能辨識活動 owner 或推論可安全刪除**；不提供 DROP／VACUUM／清理操作。
- **其他修復阻擋**：必須在不改 legacy caller contract、`sampleSrc`/`text_Index` 命名、資料語意及 Windows 檔案行為下，提供成對成功／失敗的提交及已驗證的恢復途徑；不能以單純加 SQLite BEGIN 就假定 pandas to_sql 內部不 commit。未經額外設計、CI、Review 和內網核准，不改 production writer。

- **Windows 實機確證（2026-11-16）**：使用者在 Windows/Anaconda 先 fast-forward 至 `main@b6e13fa0038665c47d90f01607bbebac7e96760b`，執行 `run-bl001-sqlite-atomicity-probe.bat`，回報 `status=FAIL_ATOMICITY`、`original_preserved=false`、`new_partial_rows_present=true`、`text_index_present=false`、`integrity_check=ok`，scope 為私人 tempfile；**不是正式 WorkPool 損壞**，writer 仍未修復。
- **原子化方案的可行性與阻擋**：以私人 SQLite 表先 `pandas.to_sql` 預備候選資料，隨後僅將 `DROP sampleSrc`／`ALTER TABLE staging RENAME TO sampleSrc`／`CREATE INDEX text_Index` 納入單一 `BEGIN IMMEDIATE` 交易，可在失敗前 rollback 保留舊正式表。但 pandas 會替 staging 建 `ix_<staging>_index`，直接 rename 不會自動回到原本 `ix_sampleSrc_index`；中途 crash 還會殘留候選表。**這是原型實驗，非可發行修復**；需處理 pandas index/MultiIndex 名稱、候選表垃圾回收、跨程序鎖、existing schema/FK/views、索引與唯讀相容性，並取得高風險變更授權後才能進入正式 writer。

### `KI-011` — Stage-local SQLite 無 `text` 欄位時仍可能成功寫入錯誤索引

- **根因（2026-11-11 私有磁碟 SQLite 重現）**：既有 `write_stage_sql` 先以 `to_sql(..., if_exists="replace")` 替換 `sampleSrc`，再執行 `CREATE INDEX "text_Index" ON "sampleSrc"("text")`。若輸出 DataFrame 實際沒有 `text` 欄，部分 SQLite 設定會因雙引號未知名稱回退（DQS）而建立常值 expression index，`PRAGMA index_xinfo` 顯示 `cid=-2`、`PRAGMA table_info` 不含 `text`，函式卻不報錯；既有表已經被取代。**不代表已在任何正式資料庫發生**。
- **已合併修正（PR #240）**：在開啟連線之前，檢查最終 `saving_columns` 是否包含精確的 `text` 欄位；缺少時拋 `ValueError`，不觸及資料庫。沿用既有 `sampleSrc` replace、`text_Index`、兩個 stage-local API 與 `finally: close`，不修改 canonical writer 或增加資料遷移。
- **驗證界線**：以私有 tempfile 實際磁碟 SQLite／pandas，分別執行兩個 stage writer，確認反覆 replace 可關閉／重開、實體 `text_Index` 確實綁定欄位（非 expression），無 `text` 的預設或明確選欄會在連線前拒絕且檔案 bytes 不變。Hosted CI／Codex Review 不能取代 Windows／內網真實 WorkPool／並行鎖競爭驗收。
- **安全閘門**：PR #240 已由業主明確授權合併；**正式部署與實機驗收仍未完成**，不對正式 DB 運行破壞性測試。後續可在已靜止的 SQLite 私有複本使用 `python scripts/bl001_stage_sqlite_audit.py --db <copy.sqlite3>` 唯讀查 `sampleSrc.text` 及真正索引欄位；這不能取代並發／交易測試。

### `KI-010` — Windows PATH 獨立 '.' 造成 Stage 4 預檢中斷

- **實機證據（2026-11-09）**：Windows `D:\shared\AIProjects\text-category-profiler`，`TCFMain.py` 完成 `CombineTestResult` 後，`WorkPool\dataset_20261109140948_PytorchMMBERT_pt8059_rdy_for_TestResultVis` 已交接成功；`Test_result_Vis.py` 在工作池選取與重命名前的 `preflight_tulip_windows_path` 發現獨立 `.` 並以 `TULIP_WINDOWS_PATH_RELATIVE` 中斷。沒有證據顯示 Stage 4 已寫入或變更資料集，也不能宣稱真正 Tulip DLL 載入已成功。
- **2026-11-09 次輪修正（待 Windows 實測）**：比對另一台 Windows/Anaconda 的成功紀錄：`set "PATH=%PATH:;.=%"` 後 Tulip import PASS；另外 `comm>=0.2.3` 是獨立 Dash 問題。重新檢查發現 `TCFMain.py` 仍有 import-time `PATH.replace(";.;", r";\\.;")` 舊 workaround，可能把 dot 改為其他相對／模糊寫法；Stage 4 #236 的 sanitizer 只涵蓋原樣 `.`，也沒有在耗時分類前完整檢查。
- **此次統一修復**：將有限的 Windows dot-equivalent 清理與其他相對路徑 fail-closed 檢查集中於 `text_category_profiler.execution.process`。在 `TCFMain` `test=True` 入口解析計畫後、activateArguments／模型／WorkPool 之前進行，完全移除舊的無條件 `PATH.replace`；只處理 `.`、`.\\`、`./`、`.\\.` 等**恰好指向當前目錄**的條目，保留其他 PATH 段落字串與排序。Stage 4 child 啟動前和真正 lazy Tulip import 前分別使用同一 helper，再 preflight；不會動到父 CMD／Windows 系統 PATH。未知的 `.\\plugins`、`..\\bin` 等仍 Fail、不能靜默轉絕對。Doctor 使用暫存 mapping 唯讀模擬。

- **Doctor**：以臨時 mapping 模擬清理，不改 `os.environ`；當僅 `.` 可被修復，回報 `WARN` 而非阻斷；其他相對路徑仍 `FAIL`。唯讀 Jaal viewer / History Preview 特殊路由不受此邏輯影響。
- **安全恢復**：更新程式後，先確認實際目錄仍是 `_rdy_for_TestResultVis`，再直接重新執行原日誌裡的 `python BertScript/Test_result_Vis.py ...` 命令，**不要重跑 TCFMain**，也不要將 `_rdy_for_Spike` 或 `_is_running_TestResultVis` 目錄人工改名。
- **驗收條件**：Windows 使用原始 PATH（含獨立 `.`）在新版本啟動 Stage 4，確認只出現自動調整訊息、可進入完整 Dashboard 與 Jaal、實際 Tulip DLL 操作不報 `WinError 87`，並觀察 WorkPool 交接/關閉行為；Hosted 測試不能替代此實機驗收。7 筆預測皆不符真值的統計是另外一項模型品質議題，不是本次啟動例外原因。

### `KI-009` — PyTorch 分類入口間接載入無法初始化的 TensorFlow DLL

- 實機故障：Windows/Anaconda `TextClassification_transformers.py` 在 `from transformers import BertModel` → `transformers.image_transforms` → `import tensorflow` 時，`_pywrap_tensorflow_internal` 初始化失敗；尚無證據可歸因 CPU AVX 或 VC++ runtime。
- 已驗證 workaround：使用者在同一 Windows CMD 執行 `set "USE_TF=0"`、`set "USE_TORCH=1"` 後，`BertModel` 匯入正常，完整分類流程跑完；這只驗證手動設定，不等於本 PR 的自動設定已實機驗收。
- 專案側修正：`TextClassification_transformers.py` 屬 PyTorch 專用執行入口，在 `torch` / `transformers` 匯入之前呼叫 dependency-light `configure_pytorch_transformers_backend`，將本程序 `USE_TF=0`、`USE_TORCH=1`；`TF15Bert` 的 batch/runtime 路徑未修改。
- 關閉條件：Windows/Anaconda **全新 CMD、不手動設兩旗標**，確認 `USE_TF`／`USE_TORCH` 非預設 workaround，再實際執行 `TCFMain.py` 的 PyTorch 分類流程直到 Stage 2／後續 handoff 成功；TF15Bert 可用性另行按原有流程驗證。Hosted CI 的 AST/helper/runtime isolation tests 不能取代 Windows TensorFlow DLL 現場驗證。

### `KI-008` — Stage 4 Dash 閒置／篩選時 callback 反覆觸發

- **2026-11-09 實機回歸（High）**：在 Dash 4.4.1 的完整 Stage 4，使用 `{InfoScoreMean} i< 10` 篩選得到 0 筆後，`FilteredDF_update` 每回仍輸出相同篩選資料，`ChunkDF_update` 將未變的 `page_current` 當成 Output，連鎖觸發 `table_update` 重建整張 DataTable，產生非空 `filter_query`／`derived_filter_query_structure` 的新 Input 再進入 `FilteredDF_update`，每回輸出 SQLite/XLS 與空圖表。舊版僅過濾 `None` 且空白 filter 的合成事件，因此不足以處理已套用的非空條件。
- **修正候選**：不再由 `ChunkDF_update` 回寫 `VisDatatable.page_current`；Filter 寫入成功後透過 `applied-table-filter` Store 的**遞增 revision** 驅動圖表和表格，避免相同 SQLite JSON sentinel `'{}'` 導致真實更新未被通知。保留篩選條件與排序，依 `last-rendered-table-state` 避免表格自己重掛載後的相同頁碼事件，並在任何日誌／資料庫寫入前擋下相同 filter/sort/derived 的重放；篩選後頁碼超出範圍時截到有效頁（0 筆則為 0）。真正不同的 filter、排序、keyword/label、翻頁仍可更新。
- **中斷資料**：本例 `WorkPool/dataset_20261109140948_PytorchMMBERT_pt8059_is_running_TestResultVis` 可能有已建立的 session／cache／SQLite；中止不會自動回到 ready。不得因為 `rdy_for_TestResultVis` 不存在就重跑完整分類或自行改名，先確認沒有活躍 Stage 4 行程、備份資料再選擇受控恢復／歷史唯讀檢視。此回授修正**不**代表已實現安全的完整原版 GUI resume。
- **關閉條件增補**：在 Windows/Anaconda／Dash 4.4.1 測試 0 筆／非 0 筆篩選、清除篩選、排序、分頁切換以及閒置至少 1 分鐘，確認不再出現重複 `FilteredDF_update`／`table_update`，`FilteredPreambleCols_df` 不重複寫入；停止後階段恢復需獨立驗收。



- 2026-10-27 Windows 實機現象：未操作 UI 時重複出現 `table_update`、`FilteredDF_update`（空 `derived_filter_query_structure=None`、無 query/sort）、`ChunkDF_update`，每回又輸出 `FilteredPreambleCols_df`；畫面與 console 反覆洗版。
- 已確認的程式路徑：`table_update` 每次重建 `VisDatatableCard` 內的 DataTable，原本又將自身重建的 `VisDatatable.data` 作為 Input；table mount 亦可重設 derived filter，造成無操作的 filter→chart→table 回授。
- 修正分支：僅在 **單一** `VisDatatable.derived_filter_query_structure=None` 事件、前次/本次 filter 皆 None、query 與 sort 均空白時，在任何磁碟輸出及 log 前 `PreventUpdate`；真正排序、設定/清除非空 filter、label/keyword input 仍交由原 callback；另外把沒被使用的 table `data` 自我 Input 降為 State，保留 page_current、page size、cut range、顏色與篩選真正互動入口。
- 驗證：dependency-light callback helper 行為測試、以 AST 載入 `FilteredDF_update` 證明假事件不觸發檔案/log、以及宣告端的回授保護；Hosted CI 不代表 Windows 瀏覽器長時間 idle 驗收。
- 關閉條件：使用者 Windows/Anaconda 修正版啟動 Dash，無操作持續觀察至少 1 分鐘不再連續執行 `FilteredDF_update`／`table_update` 或重寫 filtered SQLite/Excel；再操作排序、篩選、翻頁各一次，確認能正常更新且不進入循環。


### `KI-006` — Elasticsearch credential 曾進入 Git history

- 首次確認日期與環境：2026-10-02，BL-001 residual inventory 盤點。
- 證據位置：hosted source 曾在 `text_category_profiler/ArtCluESJobTemplate.py`、`DatasetConverter/ESDataConfigFile.py`、`DatasetConverter/elasticsearch/sampleBuilder.py`、sample INI 與 setup notes 中包含 Elasticsearch password / enrollment token 類 credential。
- Current-source remediation：runtime config 保留既有 `es_tokens["password"]` contract，但值改由 `TCP_ELASTIC_PASSWORD` 環境變數提供；sample INI 與 setup notes 僅保留安全 placeholder/操作說明，current tracked ES surfaces 不再提供 credential fallback 或 enrollment token literal。`tests/test_es_secret_config.py` 會掃描相關 tracked source/config/documentation 防止回歸。
- 剩餘風險：本批不改寫 Git history，因此舊 revision 仍可能含有已曝光的 credential；若 Elasticsearch 端仍接受舊值，風險仍存在。
- 修復條件：在 Elasticsearch 端完成 credential rotation，確認舊 credential 已失效，部署改用 secret/environment injection，之後可將本項標記 Resolved。
- 狀態：Open。

### `KI-003` — 缺少完整 pipeline smoke test

- 首次確認日期與環境：2026-09-15，Phase 0 current-state reconciliation。
- 最小重現方式或證據位置：Layer A (`TCP_RUN_FULL_PIPELINE_SMOKE=1`) 已建立並在啟用時必須 PASS；Layer B (`TCP_RUN_REAL_PIPELINE_SMOKE=1`) 已建立但尚需 post-merge real model/GPU acceptance evidence。
- 預期與實際行為：一般 `python -m unittest discover -s tests` 會明確 SKIP opt-in profiles；Layer A 提供 temporary WorkPool 的 real-root coverage，但不能代表 production model/GPU PASS。
- 影響、嚴重度與受影響範圍：Medium；在真實 classifier 與目標 GPU 的 acceptance evidence 尚未審查前，完整 runtime 仍未獲證明。
- 已知 workaround 及其不足：依 `.codex/workflows.md` 執行 Layer A；它刻意替代 inference child，所以不涵蓋 real model/GPU runtime。
- 修復條件：經 review/merge 的 Layer A PASS，加上 Layer B PASS、temporary WorkPool isolation、final `*_rdy_for_Spike` handoff，以及預定 H100 acceptance 的 CUDA available/selected evidence。
- 狀態：Open。

## Recently Resolved

| ID | 解決摘要 | 驗證 | 日期 | 相關變更／決策 |
| --- | --- | --- | --- | --- |
| `KI-005` | GPUtil 與其餘已知 root direct dependencies 已補齊；fresh full root manifest Linux CPU 驗收完成，不代表 Windows／模型／GPU／WorkPool | run `47864656796`：pip check、native Louvain、Layer A 2/2 PASS；full discovery 2173 tests × 2，each 23 SKIP／0 FAIL | 2026-12-08 | #450、main `d161834b` |
| `KI-007` | Windows Anaconda Dash import 的舊 `comm` 阻擋已處理；PR #122 補齊 `comm>=0.2.3` 與精確診斷，後續實機確認 Dash 能啟動、分類流程可跑完。KI-003 與 KI-008 的獨立驗收未被此結果取代 | PR #122 exact-head Hosted/Review PASS；2026-10-28 使用者 Windows 實機回報 | 2026-10-28 | PR #122、`BertScript/visualization_stage.py` |
| `KI-002` | PR #98 已以 temporary filesystem 的 root-level WeiTech lifecycle characterization 覆蓋 queue acquisition、canonical test stages、offered-output delivery 與 processed completion；不再列為 current open issue | `tests/test_tcf_workpool_characterization.py` | 2026-09-22 | PR #98 |
| `KI-001` | 已確認根目錄有 lightweight discovery command；其 clean-environment dependency gap 已由 `KI-005` 完成 Linux CPU 範圍驗收 | `python -m unittest discover -s tests` | 2026-09-15 | `.codex/workflows.md`、`tests/test_project_docs.py` |
| `KI-004` | 修正 Python mapping 語法與部署範例 placeholder；將 CSS 與資料片段以真實副檔名重新分類，而非偽裝成 Python；移除 legacy FTP 範例的連線資料與 import-time 行為，改為明確拒絕網路操作的 inert compatibility stubs，未建立新網路功能 | `python -m compileall TCFMain.py TCF_Params DatasetConverter BertScript text_category_profiler` exits 0；`python -m unittest tests.test_repository_compile_gate` | 2026-09-17 | `tests/test_repository_compile_gate.py` 與 KI-004 blocker corrections |

### `KI-005` — GPUtil 根依賴宣告已補齊，完整根依賴驗收已完成

- 首次確認日期與環境：2026-10-01，PR #119 Codex review 的乾淨安裝環境。
- 最小重現方式或證據位置：修正前依根 `requirements.txt` 建立環境後執行 `python -m unittest discover -s tests`；`tests/test_df_utils.py` 載入 `text_category_profiler.data.df_utils`，再到 `text_category_profiler.core.utilities` 的 unconditional `import GPUtil`。
- 預期與實際行為：repository-wide lightweight discovery 原先被文件描述為可直接使用的 dependency-light gate；實際修正前產生 2 個 `ModuleNotFoundError: No module named 'GPUtil'`；根依賴已補 GPUtil；PR #145 的 fresh Python 3.11 targeted deps Hosted run `41024022467` 完整執行 912 tests OK（skipped=2），但沒有安裝全 root requirements。為重現可移除該 run 已顯示的 `GPUtil`、`pymongo`、`pytz` 等套件，兩個 DataFrame 測試會出 dependency errors。
- 影響、嚴重度與受影響範圍：Low；不代表本次 PackageImport/path migration 回歸，但會阻止以乾淨 `requirements.txt` 環境取得 repository-wide clean PASS evidence。
- 已知 workaround 及其不足：已有 Hosted targeted dependency set 的完整 unittest discovery 912 OK（2 opt-in SKIP）與 artifact `12963076869`；仍不能取代全 root requirements 安裝、模型/GPU runtime 或最後合併後最新 main 的獨立驗收。
- 修復條件：明確決定並實作 dependency policy（根依賴宣告已補上 `GPUtil`；另外可評估是否解耦不需要 GPU probe 的 lightweight import path），並取得 fresh repository-wide discovery PASS。
- 2026-12-08 resolution: exact merged main `d161834beaeab0ea75d108f1c8c9ada28142b4c4`, isolated Hosted run `47864656796`, two clean Linux x86-64 Python 3.11 CPU runners (EPYC 9V74 / 7763). Host-appropriate CPU torch then full root requirements without pandas/scipy/dateutil overrides; pip check PASS, pandas 3.1.2, NumPy 2.4.6, torch 2.15.0+cpu, Tulip 6.0.0. Native Louvain + Layer A 2/2 PASS, full discovery each 2173 tests / 2150 PASS / 23 SKIP / 0 FAIL, tracked root integrity PASS. The prior targeted evidence is historical. No claim for Windows, real models/GPU or production WorkPool.
- 狀態：Resolved（原始 clean-environment dependency gap；Linux CPU scope）。

### `KI-007` — Windows/Anaconda Dash 匯入時的舊 comm 相容性

- 觀測：2026-10-27 Windows Anaconda 實機完整流程，RunClassfier 與 CombineTestResult 成功；Stage 4 於 `import dash` → `dash._jupyter` → `comm.create_comm(target_name="dash")` 因舊 `comm` 的 `NotImplementedError("Cannot ")` 中斷。
- 根因界線：`comm` 的舊預設實作沒有無 kernel 的 DummyComm 支援；根 `requirements.txt` 原未明列版本下限。不能因此推斷模型分類 0/7 或 GPU free 0MB 的原因。
- 專案側：新增 `comm>=0.2.3` 需求與針對該已知錯誤的 import 診斷；不 monkeypatch Jupyter／Dash，亦不吞掉其他 `NotImplementedError`。測試證明依賴錯誤被正確辨識；後續 Windows 實機已確認 Dash 可啟動。
- 修復／驗收：在啟動 `TCFMain.py` 的同一 Python 環境升級 `comm`，驗證 `python -c "import dash; print(dash.__version__)"`，並以原 Stage 4 命令及工作池 handoff 驗證恢復。
- 2026-10-28 後續使用者實機回報：Windows 分類流程可完整執行、Dash 已能啟動；故本項 **Dash 匯入阻擋** 結案。未提供逐一列示的 final WorkPool directory／交接 artifact，因此不得以此替代 KI-003 的獨立完整 runtime/GPU acceptance。Dash 篩選／排序／翻頁互動未證實，仍屬 KI-008 Open。
- 狀態：Resolved（Dash/comm import blocker）。


## 記錄準則

適合記錄：

- 可重現的產品 bug、資料限制或相容性缺陷。
- 持續影響驗證的環境／工具限制。
- 第三方服務已確認且會再次影響工作的限制。

不適合記錄：

- 單次網路抖動、打錯命令、尚未重現的猜測。
- 已立即修好且不影響未來工作的瑣碎問題。
- 沒有證據的風險清單；風險若形成設計取捨應放 `decisions.md`。
- 只屬於願望或改善方向的項目；已接受後放 `backlog.md`。
