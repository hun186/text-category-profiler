# Interface Contracts

> 類型：Current state。記錄需要相容、可被其他模組或系統依賴的介面；不限於 HTTP API。

## 契約範圍

目前已確認需要維持相容的介面是 CLI arguments、stage handoff 檔案／目錄格式，以及部分外部匯入工具 CLI。未確認有根 HTTP API 或 OpenAPI contract。

## 契約索引

| ID | 類型 | 名稱 | Producer／Owner | Consumer | 權威定義 | 穩定性 |
| --- | --- | --- | --- | --- | --- | --- |
| `CONTRACT-CLI-001` | CLI | Text classification flow args | `text_category_profiler/pipeline/TCF_utils.py` | `TCFMain.py`, DatasetConverter, BertScript | `ClassfierOptionParser()` | Draft / currently used |
| `CONTRACT-FILE-001` | File handoff | Classifier dataset directory | `DatasetConverter/` | `BertScript/RunClassfier.py`, `TCFMain.py` | Stage scripts and filename checks | Draft / currently used |
| `CONTRACT-FILE-004` | CSV / Python API | ClassTable display metadata | `ClassesTree/data/ClassTable.csv`, `BertScript/class_table_metadata.py` | Dash / SMS / DataConverter tools | `class_table_metadata.py` | CSV authoritative; compatibility dict retained |
| `CONTRACT-FILE-003` | File input | Topic tree taxonomy CSV files | `ClassesTree/` / project data owner | `DatasetConverter/DataConverter.py`, tree viewers | `--TopicTreeDir`, `--TopicTreeFiles`, `ClassesTree/ClassesTree_utils.py` | Draft / currently used |
| `CONTRACT-FILE-002` | File handoff | Prediction/result analysis artifacts | `BertScript/RunClassfier.py`, `CombineTestResult.py` | `Test_result_Vis.py`, work pool output | Stage scripts and backup filename patterns | Draft / currently used |
| `CONTRACT-CLI-003` | Read-only CLI | AI ClassTable candidate provenance preflight | `BertScript/class_table_ai_proposals.py` | AI taxonomy proposal reviewers | `audit_proposals()`, `parse_provenance()`, CLI | Candidate-only; no approval/write |
| `CONTRACT-CLI-002` | CLI / external service | Elasticsearch text ingestion tool | `scripts/ES_ingest_txt_to_es.py` with legacy wrapper | Operators / data import jobs | argparse in script | Optional / unverified in root flow |

## 通用相容性規則

- 新增 CLI option 通常可相容；刪除、改名、改 default 或改型別需同步所有 stage command assembly 與 README/workflows。
- Handoff 檔案新增通常可相容；刪除或改名 `train.tsv`、`dev.tsv`、`test.tsv`、`TopicAnalysis_LabelList.txt`、`dataset_total*` 或 result DB 需先查 consumer。
- 時間、timezone、encoding、locale 與 identifier 規則：待確認；現有程式多以 UTF-8 讀寫文字線索。
- 敏感欄位與遮蔽規則：不得在契約範例中放入真實帳密、內部連線字串、個資或敏感 payload。

## 契約詳細內容

### `CONTRACT-CLI-001` Text classification flow args

- 類型：CLI
- 狀態：Draft
- 權威定義：`text_category_profiler/pipeline/TCF_utils.py` 的 `ClassfierOptionParser(argv=None)`；未傳入 `argv` 時仍解析 process `sys.argv`。
- Producer／Owner：共用 text_category_profiler parser。
- Consumer：`TCFMain.py`、`DatasetConverter/DataConverter.py`、`BertScript/RunClassfier.py`、`BertScript/CombineTestResult.py`、`BertScript/Test_result_Vis.py` 等 stage scripts。
- 輸入：`--train/-tr`、`--test/-ts`、`--task`、`--WorkPoolROOT/-WPRoot`、`--BertDatasetSubDir/-BertDataDir`、`--TopicTreeDir/-TopicTreeDir`、`--TopicTreeFiles/-TopicTreeFiles`、`--modelDir/-mdlDir`、`--FixedTestPATH/-FTPath`、`--SaveOptimizer/-SaveOptimizer`、WeiTech work pool 相關參數、model type 與視覺化參數等。Production `ModelType` canonical default 為 `PytorchMMBERT`，仍可明確指定 `PytorchXLM`。`--doctor` 是 activation-free resource preflight；`--self-test {isolated,real}` 也在 activation 前分流並執行 disposable child root。Doctor 的 `--require-cuda` 要求 availability，real self-test 則要求 classifier 明確回報 `device=cuda:<n>`；diagnostic flags 不轉送給 child/stage CLI。`--SaveOptimizer` 預設為 `false`，因此 Hugging Face checkpoint 不保留 `optimizer.pt`；需要續訓狀態時可傳 `--SaveOptimizer true`。
- 輸出：argparse namespace；`args.train == False and args.test == False` 時 parser 會將 `args.test` 設為 `True`。
- Root compatibility：`TCF_Params.TCFParameters.setArguments(argv=None)` 仍回傳 activated argparse namespace；其內部先建立 `PipelinePlan`，再明確 activation WeiTech filesystem 動作與 process counts。Import `TCFParameters` 本身不解析 process argv。
- 驗證與約束：修改 parser 後需檢查所有 `convert_to_args_str(args)` consumer 與手動附加參數。
- 錯誤／exit code／失敗語意：argparse 會處理未知／不合法參數；stage script 其他錯誤語意待確認。
- 版本與相容性：無版本化機制；破壞性變更需文件同步與 migration note。
- 安全與敏感資訊：路徑參數可能包含內部資料位置；不要在文件放真實敏感路徑或內容。
- 契約測試：root-level diagnostics／smoke 已有 `python TCFMain.py --doctor`、`python TCFMain.py --self-test isolated` 與 `python TCFMain.py --self-test real -p <port>`；real profile 需要真實 model/runtime，CUDA acceptance 另依 `--require-cuda` 與 `KI-003` 判定。

### `CONTRACT-FILE-001` Classifier dataset directory

- 類型：File / directory handoff
- 狀態：Draft
- 權威定義：`DatasetConverter/DataConverter.py`、`BertScript/RunClassfier.py`、`TCFMain.py` 對檔名與目錄狀態的讀寫。
- Producer／Owner：DatasetConverter stage。
- Consumer：RunClassfier stage 與 root flow。
- Lifecycle：Stage 2 planning 不搬移目錄；activation 保留 `_rdy_for_RunClassfier` → `_is_running_RunClassfier`，成功 test flow 在 artifact stability waits 後才交付 `_rdy_for_CombineTestResult`。Training 保留 running workspace 與背景 command marker。
- 輸入：原始文字資料、固定測試資料、工作池任務與 label/topic metadata。
- 輸出：至少一個 BERT dataset split（`train.tsv`、`dev.tsv`、`test.tsv`）與 `OnlyForRecord/`、`datasetDB/` 中間資料線索。
- 驗證與約束：一般來源樣本在計算 split 比例前依 `OutLabel`／`text` 去重，避免相同分類樣本同時進入 train/dev/test；`DataAugmentationGoal` 在切分完成後只補足 train 中的少類 label，不得產生 dev/test 樣本；`TCFMain.py` 會檢查 dataset files 是否存在；RunClassfier 會查詢 `test.sql3`、`dataset_total_with_filename_FixedTest.sql3`、`dataset_total_with_filename_ES.sql3`。
- 錯誤／失敗語意：若找不到 dataset 或必要檔案，stage 可能 raise exception；完整 exit code 待確認。
- 版本與相容性：無 schema/version marker；改名需同步所有 consumer。
- 安全與敏感資訊：dataset 可能包含真實文本或個資；不可在測試輸出或 Codex 文件中貼全文。
- 契約測試：`python -m unittest tests.test_dataconverter_fixture_integration` 使用 `tests/fixtures/dataconverter_small/` 驗證小型 source → worker → split → TSV handoff；不代表完整 legacy CLI、SQLite 或真實工作池 acceptance。

### `CONTRACT-FILE-002` Prediction/result analysis artifacts

- 類型：File / directory handoff
- 狀態：Draft
- 權威定義：`BertScript/RunClassfier.py`、`BertScript/CombineTestResult.py`、`BertScript/Test_result_Vis.py`、`TCF_Params/TCFParameters.py` 的 output filename patterns。
- Producer／Owner：RunClassfier 與 CombineTestResult stages。
- Lifecycle：Stage 3 planning 記錄 canonical DB glob、label、test DB 與 result TSV；activation 保留 `_rdy_for_CombineTestResult` → `_is_running_CombineTestResult`，只有 computation 成功後才 rename 為 `_rdy_for_TestResultVis`。Stage 4 planning 不搬移目錄；activation 保留 `_rdy_for_TestResultVis` → `_is_running_TestResultVis`，application、可選 hosted server 與 validation 成功後才交付 `_rdy_for_Spike`。
- Consumer：Test_result_Vis、BackupAndClean 與外部工作池 consumer。
- 輸入：模型預測結果、label list、dataset DB。
- 輸出：`DFPreambleCols_df_ALL*`、`dataset_total_with_filename_FixedTest.sql3`、`test.sql3`、`test.tsv`，SDSMS 任務另包含 `SDSMS.*` patterns。
- 驗證與約束：每個 `PipelinePlan` 擁有 fresh immutable pattern tuple；legacy `FinalOfferedOutputFNrePatList` 保留為 import-safe compatibility list，activation 以當次內容更新。`BackupAndClean` 對一般任務使用 base patterns，對 SDSMS／SDSMS_Prediction 使用 base 加 `SDSMS.*`；修改需同步外部工作池 consumer。
- 錯誤／失敗語意：external Work-ID 交付在備份前驗證 Processing source 與既有 Processed destination；已知目的地碰撞直接失敗。最終搬移採 no-replace，錯誤傳回呼叫端，只有成功移交才記錄 Complete。備份／搬移不是單一原子交易，晚到競爭可能留下備份；沒有自動 rollback、重試或復原授權（#329、#355、#359）。
- Stage 4 runtime：`VisualizationPlan` 保存 workspace、host/port 與 lifecycle-relevant WeiTech options；non-hosted 仍執行 data/application processing但不啟動 server。Summary command returned non-zero 仍繼續 artifact processing，Python invocation exception 則傳播；upload callback `CommandExecutor` 仍內部捕捉 child non-zero，兩者都不套用 root `RootFailFastPolicy`。
- 版本與相容性：無明確版本；破壞性檔名變更需 migration plan。
- 安全與敏感資訊：輸出可能包含原文、預測、分數與內部任務 ID；不得提交真實輸出。
- 契約測試：待建立 fixture。

### `CONTRACT-CLI-002` Elasticsearch text ingestion tool

- 類型：CLI / external service
- 狀態：Draft / optional
- 權威定義：`scripts/ES_ingest_txt_to_es.py` 的 `main(argv=None)` argparse；`text_category_profiler/ES_ingest_txt_to_es.py` 保留原 CLI 與 Python function names 作 lazy compatibility wrapper。
- Producer／Owner：ES ingestion utility。
- Consumer：手動或批次資料匯入操作者。
- 輸入：`--index/-i`、`--dir/-d`、`--host`、`--batch`、`--lang`、`--user`、`--op`、`--dedup-by-content`。
- 輸出：Elasticsearch bulk write side effects。
- 驗證與約束：不得在未隔離 ES instance 前當 smoke test 執行。
- 錯誤／失敗語意：待確認。
- 版本與相容性：待確認。
- 安全與敏感資訊：不要記錄真實 ES host、credentials 或 documents。
- 契約測試：`python -m unittest -v tests.test_es_ingest_script_boundary` 使用臨時檔、stub ES integration、CLI `--help`，不連線也不寫入真實索引；正式 ES/版本相容性未經現場驗證。

### `CONTRACT-FILE-003` Topic tree taxonomy CSV files

- 類型：File input / taxonomy metadata
- 狀態：Draft
- 權威定義：`text_category_profiler/pipeline/TCF_utils.py` 的 `--TopicTreeDir`、`--TopicTreeFiles`，以及 `ClassesTree/ClassesTree_utils.py` 的 `SetTreeFiles()`／`LoadTree()`。
- Producer／Owner：分類專案的 taxonomy/data owner；TACA 可作為外部編修或視覺化工具，不應是唯一隱含位置。
- Consumer：`DatasetConverter/DataConverter.py` 載入 labels 與 info score；`ClassesTree` viewer／analysis 工具載入 topic tree。
- 輸入：預設檔名為 `TopicTree.csv,TopicTree_AK4.csv`；每列至少需有母節點、子節點、加入日期等三欄，程式使用前兩欄作為 edge。
- 邊界規則：主流程應優先傳入 `--TopicTreeDir <dir>`，讓 taxonomy CSV 位於本 repo 或明確資料掛載區；未傳入時仍保留 legacy `./TACA/...`、Windows Documents TACA、`../TACA/...` 搜尋以相容舊環境。
- 輸出／備份：DatasetConverter 會將使用到的 tree CSV 複製到 dataset 的 `OnlyForRecord/`，作為當次分類結果可追溯紀錄。
- 錯誤／失敗語意：指定 `--TopicTreeDir` 但找不到檔案時必須直接失敗並列出檢查路徑，不應靜默跳回 `../TACA`。
- 版本與相容性：目前無 schema version；新增或移除 tree CSV 檔名需透過 `--TopicTreeFiles` 顯式傳遞並同步相關 viewer。
- 安全與敏感資訊：taxonomy label 通常非憑證，但仍可能透露內部分類策略；提交或輸出前需確認可分享範圍。
- 契約測試：可用最小 CSV fixture 測 `LoadTree(..., TreeSourceDir=...)`；完整流程 fixture 待建立。


### CONTRACT-FILE-004 ClassTable metadata CSV / Python API

- 權威資料：ClassesTree/data/ClassTable.csv（與 TopicTree.csv 同目錄），UTF-8 BOM，固定欄位順序 ClassLabel,CT,Explanation,Notes，依英文 ClassLabel deterministic sorting。ClassLabel 不可空白／重複，CT 不可空白，Explanation、Notes 可空；重複 CT 只提示 warning。現有 1,994 筆 Notes 初始全為空白，既有 CT／Explanation 不更動。
- Python 讀取介面：使用 `from BertScript.class_table_metadata import load_class_table`，再呼叫 `ClassTable = load_class_table()`；維持 CT／Explanation／Notes dict-of-dicts，使用 loader 的 `__file__` 推導 repository 根目錄及 `ClassesTree/data/ClassTable.csv`（不假設 loader 同目錄），import 不改 cwd。已依使用者要求移除 `BertScript/ClassTable.py`；內部 active consumers 已更新，外部舊匯入者須自行遷移。
- Consumer：BertScript/Test_result_Vis.py 及其 VisParameters_Format.py、Test_result_Vis_layout.py，DatasetConverter/SMS/SMSMerger.py，text_category_profiler/pipeline/DataConverter_utils.py，ClassesTree/Label_utils.py 的 CT helper。所有 active consumer 僅使用 Explanation；遷移輔助程式才接受舊拼字。
- Graph authority：ClassesTree/data/TopicTree.csv；ClassTable 僅存 metadata，不存 graph。比較 node 集合需取母類別與子類別 union。原資料不一致僅產生 missing/orphan warning，不推斷／覆寫中文翻譯。
- 已確認的中國房地產兩筆 ClassLabel 應採 TopicTree 既有 `CN Government Real Estate Policy`、`CN Real Estate Industry`，不保留原 generic keys 為別名；舊資料到現行 CSV 的 migration replay 需明確檢查這兩筆 rename 及其 CT／Explanation，其他內容保持等值。
- AI 備註來源約定：Notes 可用 `AI新增｜日期=...｜來源=...｜理由=...｜狀態=待人工審核` 或 `AI補充`；只標示產生者與證據、不是批准紀錄。AI 蒐文、提議修改應先送候選 CSV/PR 經 review，再套用正式 metadata；不因此自動改動 TopicTree 或接受新增標籤。歷史 source migration 仍只對 CT／Explanation 做嚴格等值比對，Notes 內容保全。
- Candidate merge：新增邊.csv 的全端點集合減原 TopicTree 節點，須恰與候選 metadata ClassLabel 集合相同；衝突、缺漏或多餘項均拒絕。指令與 migration replay 見 docs/class-table-metadata.md。
- 驗證：python -m unittest -v tests.test_class_table_metadata；python -m BertScript.class_table_metadata validate。Hosted workflow 另驗證最初 Python dict 對現有 CSV 的 row count、CT、Explanation、Unicode 等值。

## Deprecated／Migration

| 舊契約 | 替代契約 | 過渡方式 | 移除條件／日期 |
| --- | --- | --- | --- |
| 目前沒有已確認項目 | — | — | — |


### `CONTRACT-CLI-003` AI ClassTable candidate provenance preflight

- Invocation: `python -m BertScript.class_table_ai_proposals --candidates PATH [--base PATH] [--json]`; default base is `ClassesTree/data/ClassTable.csv`.
- Both files must use the four-column `ClassLabel,CT,Explanation,Notes` schema; duplicate ClassLabels and blank CTs are rejected by the existing loader.
- AI candidate Notes must be `AI新增｜日期=YYYY-MM-DD｜來源=...｜理由=...｜狀態=待人工審核` or `AI補充` with the same fields. Source and reason must be nonempty, but are **not verified** for truth by this parser.
- AI新增 may only name ClassLabels absent from the base. AI補充 may only name existing ClassLabels and must keep the existing CT unchanged; its Explanation is a human-review suggestion only.
- Successful JSON emits counts, label lists, explicit `Approved: false` and `AuthoritativeFilesModified: false`. Errors exit 2, no output files are ever written. Passing validation grants **no** authorization to merge a candidate CSV into official metadata or add graph edges.
- BL-002 now supports optional **local** TXT byte integrity and exact source-reference matching through `--evidence-manifest PATH`; it rejects duplicate exact source identifiers and duplicate SHA-256 content. This does not establish genuine source origin, semantic relevance, near-duplicate articles, approval or revision tracking. Real article fetch/verification and human acceptance remain unimplemented.
- Optional `--review-text` requires `--evidence-manifest`; strict UTF-8 (optional BOM), nonblank/no NUL, NFC plus Unicode whitespace normalization after original byte-hash verification. Reports deterministic groups of exact normalized duplicates, not semantic/near-duplicate search by itself. `REVIEW_REQUIRED` is an advisory review finding, exit 0 for structurally valid evidence; malformed text exits 2. Max 100 MB total reviewed bytes, existing per-article/count limits retained. No files written, no source authenticity or human approval. Default behavior unchanged.
- Optional `--review-near-duplicates` requires `--review-text` and the evidence manifest. Uses character 5-gram set Jaccard >= 0.8, separate from exact normalized groups, deterministic source pairs with intersection/union counts. First-version heuristic, not calibrated semantic similarity. Max 100 articles, 50,000 normalized characters/article, 500,000 total; over-budget fails explicitly, no sampling. Articles below 100 characters or 20 unique shingles are reported as excluded; incomplete coverage is explicit even if candidate pairs are found. Candidate pairs are advisory (exit 0, no automatic deletion/approval); source authenticity and semantic relevance remain unverified. Default byte and normalized-only behavior unchanged.
- Optional `--relevance-rules PATH` requires `--review-text` and `--evidence-manifest`. JSON schema v1: `{"schema_version":1,"rules":{"ClassLabel":{"groups":[["alias1","alias2"],["alias3"]],"min_groups":2}}}`; labels must exactly cover candidates, aliases OR within each group, count matched groups once. NFC/whitespace/casefold literal substring matching only on the candidate's exact Notes source, never on unrelated evidence. Repeated normalized aliases, malformed/duplicate JSON keys, missing labels and over-budget input fail closed. Max 1 MB rules JSON, 100 candidates, 8 groups and 8 aliases/group, 120 chars/alias, 50k normalized chars per evaluated article, 500k total evaluated characters (count per candidate). Short articles (<100 chars) are flagged even if threshold is met. Outputs deterministic source/label/group matches, review-only; no semantic relevance, source authenticity, approval, or automatic writes. No changes to default options.
- Optional Python-only semantic provider seam: `audit_local_article_evidence(..., review_text=True, semantic_reviewer=callable, semantic_review_mode="all"|"lexical_review_required")`; the targeted mode requires explicit relevance rules and selects lexical misses/short articles. Caller supplies trusted callable (not sandboxed); Core seam has no default network/model dependency; the separately opt-in Ollama adapter is described below. After every manifest hash, exact source link and request budget is checked, invoke each selected candidate once in label order. Frozen request binds ClassLabel/CT/Explanation/Notes/source, original SHA-256 and normalized-text SHA-256 to request ID; full normalized text, no truncation. Max 25 requests, 20k normalized characters/request, 150k total, 8k metadata characters/request. Response strict fields `request_id`, `model`, `verdict` (RELEVANT/IRRELEVANT/UNCERTAIN), `rationale`, `spans` (start/end/text in normalized text, half-open Unicode codepoint offsets; max 3 x 500 chars); decisive verdicts need >=1 exact span. Reported model identity and rationale are not authenticated. Provider errors/invalid responses/uncertainty remain human review; no automatic retry, acceptance, deletion, source authenticity or semantic truth claim. Provider must implement its own timeout and data-access authorization. Validate candidate/base provenance and optional graph separately before invoking trusted provider; no built-in external calls or writes.
- Optional Ollama CLI adapter: `--ollama-model MODEL:TAG --allow-local-model-review --review-text --evidence-manifest PATH`; optional `--ollama-port` (11434), `--ollama-timeout` (180 seconds, 1..900), `--ollama-num-ctx` (32768, 4096..131072), `--semantic-review-mode all|lexical_review_required`. Explicit authorization confirms trusted local server, cloud disabled (OLLAMA_NO_CLOUD=1 or server.json), installed local model; loopback alone cannot verify inference location. Fixed 127.0.0.1 /api/chat via stdlib HTTPConnection, no proxy, redirects, pull, credentials, automatic retry, or default transmission. Candidate/base and optional graph validation plus complete local evidence preflight precede requests. Nonstream structured JSON, requested num_predict=2048, temperature=0, max 128 KiB response; exact configured tag and done_reason=stop required. Resolve exact unique quotes to codepoint offsets locally; ambiguous/missing quotations invalid. Model may ignore context options or truncate input; no token fit/actual inference verification yet. Timeout is socket operation, not hard wall-clock or cancellation. Provider errors and malformed replies remain advisory; no source or semantic approval.
- Optional `--review-packet --json` emits `MetadataReviewPacket` schema v1 after candidate/base provenance checks and before model calls. For each sorted candidate, include exact CT/Explanation/Notes before (null for new labels) and proposed values, changed field names, proposal kind and deterministic SHA-256 of canonical JSON `[version, ClassLabel, Existing, Proposed]`. IDs bind only candidate and its existing label metadata; not the complete base taxonomy, graph, article evidence, reviewer identity or an approval. Max 100 candidates and 500k metadata characters across both snapshots; fail closed above bounds. JSON includes private Notes/metadata, retain locally. No write, automatic approval or decision persistence; default JSON unchanged.
- Optional `--metadata-decisions PATH --json` validates a private external decision file before any model calls. Schema v1: root `schema_version:1`, `decisions` list of exact fields `class_label`, `metadata_snapshot_id` (lowercase SHA-256), `decision` (ACCEPT_METADATA/REJECT/NEEDS_REVISION), `reviewer`, `date` (YYYY-MM-DD), `reason`. Strict UTF-8 with optional BOM; reject duplicate JSON keys/labels, unknown fields, malformed types/dates and >1 MB or >100 decisions. Compare against fresh per-label metadata snapshots; matched claims, stale/unknown/missing labels separated. `SNAPSHOTS_MATCHED` means all supplied current candidates have matching IDs, not approval or authenticated reviewer. No graph/article binding, no write, no automatic application or revision history. Invalid file exits 2; stale/missing/unknown advisory exits 0.
- Optional `--evidence-review-packet` and/or `--evidence-decisions PATH` require `--json --evidence-manifest PATH`, offline only (cannot combine with Ollama). Generate a separate EvidenceReviewPacket v1 per candidate using the existing metadata snapshot ID, exact Notes source, and SHA-256 of bytes actually verified in the same manifest pass; SHA-256 canonical JSON `[BL002_EVIDENCE_REVIEW_V1, MetadataSnapshotId, Source, ArticleSha256]` yields EvidenceSnapshotId. Unrelated article edits do not change this per-candidate ID; graph, other articles, authenticity, semantic validity, reviewer identity and approval are outside scope. Evidence decision file uses the same strict v1 shape/limits as metadata decisions but replaces `metadata_snapshot_id` with `evidence_snapshot_id` and ACCEPT_METADATA with ACCEPT_EVIDENCE. Reports matched/stale/unknown/missing; no persistence or application. Old metadata-only CLI/output remains unchanged.


### CONTRACT-CLI-003 optional graph alignment extension

- Optional paired flags: `--base-tree PATH --edges PATH`; one flag alone is a usage error (exit 2).
- Added-edge parent+child endpoint set minus original-tree nodes must equal AI新增 candidate labels exactly. Existing anchor nodes are allowed.
- On a match the JSON response includes `GraphNodeAlignment: matched`, sorted `NewGraphNodes`, and `GraphRelationshipsApproved: false`.
- Proposed graph checks also reject exact duplicate/self edges and introduced literal `contains` cycles, but do not approve edge semantics, non-hierarchical relations or automatic merge. The candidate-only CLI without graph arguments remains unchanged.


### CONTRACT-CLI-003 optional local evidence manifest

- Optional flag: `--evidence-manifest PATH`; no other CLI flags or defaults change.
- Manifest is UTF-8 JSON with exactly `schema_version: 1` and `articles`, each article providing `source`, `file` (relative POSIX path under manifest parent), `sha256` (lowercase hex SHA-256 of exact local file bytes).
- Input boundaries: 1–1,000 local article files, each nonempty and at most 10 MB. Reject duplicate source strings, duplicate content digests, missing Notes source bindings, bad hash/path/schema and directory escapes (including symlinks).
- Source identifiers are matched *exactly*. This does not canonicalize URLs, verify actual external origin, perform content relevance review or detect semantic near-duplicates. Return flags `SourceAuthenticityVerified: false`, `EvidenceSemanticRelevanceVerified: false`, `Approved: false`, `AuthoritativeFilesModified: false`.
- No source article or CSV is modified; on error exit 2 without approval. No HTTP requests or arbitrary filesystem writes.

### Stage 2 model LabelList copy consistency (candidate)
- `BertScript/RunClassfier.py` `CopyModelRelatedFiles` retains its interface. Proposed LabelList-only check: bounded UTF-8 regular file, nonempty unique ordered labels, existing destination may be reused only when loader-equivalent; missing source or mismatch fails before launching classifier. Missing destination is created exclusively, then both lists re-read. Existing bytes are never replaced by this LabelList helper; a partial new file on write failure is retained and not success. TF15Bert preflight before model-directory rename, then recheck on copy. No checkpoint tensor validation or guarantee against hostile ancestor races; cooperative workspace only. Other copied record/DB files unchanged. Pending Hosted review/CI; not a production execution or ATEI activation.

### Planned ATEI external committed taxonomy pair (BL-002)
- Current Local Only defaults and existing path/CLI contracts remain effective. Runtime integration is planned, not implemented. Merged isolated wire verification (`scripts/bl002_snapshot_wire_preview.py`) accepts only explicit immutable three-file bytes and independently supplied expected SnapshotId/VersionId; strictly refuses uncommitted fallback. No file acquisition, runtime import, selection, writes, common-base or graph-alignment approval. Synthetic wire tests passed on both OS in #394. #396/#397 two-way and pinned three-way diagnostics merged; no automatic merge. Historical paired-content base candidate is verified in `docs/bl002-historical-pair-base-evidence.md`, but intended integration base, producer committed snapshot and acceptance remain unconfirmed. #395 file acquisition remains security-review HOLD. External source path explicitly configured; no mandatory sibling repo or runtime import. Auto-Collector owns AI staging, paired baseline update and backup; main system owns local taxonomy and effective runtime snapshot.
- Owner-confirmed TopicTree comment contract (2026-12-04): existing `LoadTree` truncates each physical UTF-8 line at the first `#` before splitting on commas; fewer than three remaining fields means no edge. A leading `#` disables the row, while a later comment can leave a valid edge. Preserve original raw bytes/rows and distinguish inactive comments from active graph data; never silently uncomment, delete, or treat disabled rows as active additions, graph endpoints, or metadata requirements. Strict CSV wire verification is a separate layer and not the runtime projection. Ambiguous quoted/multiline cases remain review-required. Raw-row difference/decision keys remain separate from effective endpoint identities. The isolated comment-state diagnostic and candidate guard (merged #406) compare pinned active/disabled/ambiguous projections, reject possible activation/deactivation, removal or edit of existing suppressed rows, ambiguous physical records, and active changes with unresolved suppressed targets. Candidate structural checks use active strict rows only after verifying per-record legacy endpoint parity. Newly suppressed rows may be retained without active metadata requirements. This is a conservative preview, not complete downstream graph parity or comment-state transition authorization.
- Read-only review view (`scripts/bl002_review_view_preview.py`, merged #407) keeps the existing raw decision packet unchanged and separately exposes bounded effective legacy endpoint occurrence queues and comment diagnostics against the same three verified content pins. If any projection is ambiguous or differs from the legacy sequence, effective queues are unavailable, not empty or authoritative. Effective queues are non-actionable; relation metadata, downstream graph parity, authorization and GUI/runtime wiring remain separate.
- Isolated Dash review panel (`scripts/bl002_review_panel_preview.py`, merged #408) consumes the pinned server-side preview inputs and displays role versions, raw difference counts and bounded examples, separate effective endpoint queues, and comment-state transition counts. Ambiguity explicitly suppresses effective queues. No upload, decision callbacks, data writes, launch or production GUI wiring; real Dash layout serialization is tested separately from dependency-light preview tests.
- Explicit isolated review app factory (`scripts/bl002_review_app_preview.py`, merged #409) captures only six immutable bounded CSV byte payloads and three explicit version pins from a trusted server-side caller. Initial Dash layout does not compute a report; the explicit review button requests the existing read-only panel. Invalid pin/content replaces the result with an explicit failure, no fallback. No browser input of source bytes, file acquisition, app launch, production stage wiring or authentication; hosting and access control must be separately accepted before exposing labels. Tests exercise actual Dash callback HTTP requests without opening a listening socket.
- Explicit single-item detail preview (`scripts/bl002_review_detail_preview.py`, merged #410) resolves a requested packet/item ID against freshly rebuilt pinned bytes; displays bounded complete raw rows for all three roles with field names, presence, and occurrence counts, or explicitly withholds truncated-key details. At most 20 rows per role and 1,000 characters per field; any incomplete detail allows DEFER only. Unlike summary reports, this explicit trusted-caller API can expose raw remarks and metadata text; do not expose it through a public or unauthenticated route. A single explicit claim is revalidated but never persisted, authenticated, or accepted as combined-graph validation. Existing candidate guards remain unchanged; GUI controls and multi-item collection are separate.
- Single-item Dash review GUI (`scripts/bl002_item_review_gui_preview.py`, merged #411) builds an unserved app bound to one server-selected packet/item and immutable three-role bytes. It renders bounded raw fields as plain text, distinguishes absent/truncated data, offers only detail-allowed choices with no default, and revalidates on an explicit check. Choice changes clear previous preview; failed checks never retain a previous success. No decision persistence, multi-item ledger, file acquisition, public route, authentication, candidate activation or production GUI wiring. Host access control remains mandatory before serving any raw details.
- Stateless multi-item claims preview (`scripts/bl002_multi_claim_preview.py`, merged #412) canonicalizes explicit claims against freshly verified source pins, enforces the single-item full-detail limits in bulk, supports replace/remove and missing/deferred/resolved counts, and binds edits to the supplied content digest. The digest is not a lock, signature or reviewer identity; caller manages concurrency. Only complete non-deferred claims proceed to the existing comment and structural candidate guards; summary returns candidate version/size, never candidate bytes. No storage, server state, authentication, authorization, production wiring or runtime activation.
- Integrated multi-item Dash workbench (`scripts/bl002_review_workbench_preview.py`, merged #413) joins bounded key search (100 visible matches, true count), decision-status filters, exact-item detail, explicit item-bound choices/removal, progress and guarded candidate summaries. The browser memory store contains unverified claims and their content digest only; every operation revalidates against immutable server-side pins. Edits and validation failures clear candidate display. No durable storage, authentication, cross-tab concurrency lock, file acquisition, production wiring, hosting or writeback. Host access control and browser acceptance remain separate prerequisites.
- Synthetic-only workbench demo (`scripts/bl002_review_demo_preview.py`, `run-bl002-review-demo.bat`, merged #414) creates two synthetic changed items from immutable in-memory CSVs; manual launch accepts no data/host arguments, binds only 127.0.0.1:8065, disables debug/reloader and visibly marks demo status. Hosted browser acceptance is explicitly opt-in, uses actual Chromium and an ephemeral loopback test server, and verifies search, selection, claim progress, candidate preview, withdrawal, refresh reset and structural blocking. No real data, production hosting/authentication, runtime activation or writeback; browser test success is not production acceptance.
- Portable unverified review draft wire (`scripts/bl002_review_draft_preview.py`, merged #415) exports canonical bounded JSON containing only three role version pins, packet/item IDs, action claims and content digests. Restore requires independently supplied immutable current source pairs, validates exact schema/canonical bytes and every claim including full-detail limits, rejects drift and corruption, and never restores candidate bytes or authorization. The digest is not a signature; explicit UI export/import and storage are separate, and candidate checks must run anew. No filesystem access or production integration.
- Manual workbench draft transfer (`scripts/bl002_review_workbench_preview.py`, merged #416) downloads canonical unverified JSON using a fixed filename, accepts bounded base64 browser data only, and requires an explicit replace-import action. File selection alone changes no claim. Import revalidates all source pins and claims, preserves prior decisions on failure, and clears candidate display on both success and failure. Item choices bind to the current claims digest as well as item ID; HTTP request and decoded file sizes are bounded. No server filesystem write/read, auto-save, authentication, concurrency lock, production data acquisition or approval. Browser download/import tests exercise actual synthetic data.
- Reviewed-candidate model metadata diagnostic (`scripts/bl002_candidate_model_preview.py`, merged #417) requires current claim digest, independently retained candidate version and model/dataset label byte hashes plus HF config hash where applicable. Rebuilds the candidate through full-detail, comment and structural guards before inspecting model metadata. Separates raw primary CSV coverage from normalized effective legacy endpoint coverage; reports missing labels, new labels and order mismatch without extending the model index. No model weight/head check, supplementary graph acceptance, authenticated provenance, production caller, file acquisition, inference/training permission or runtime switch. #403 security HOLD is not bypassed.
- Reviewed candidate run-plan preview (`scripts/bl002_reviewed_run_plan_preview.py`, merged #418) recomputes full-detail claims, candidate guards and pinned model diagnostic before freezing candidate bytes, explicitly ordered supplemental slots and dataset label-list bytes into one immutable internal run pin. The current conservative preview gate refuses index mismatch or primary coverage review; this is not a final production compatibility policy. Plan identity binds run, claims, candidate, diagnostic and content pin. Four stage receipt previews revalidate independent run/plan/pin IDs and return content hashes and lengths only; no proof of actual stage consumption, weight-head/supplementary parser validation, approval, runtime activation or local fallback. #395/#403 security HOLD remains.
- Workbench model and run-plan diagnostic UI (`scripts/bl002_review_workbench_preview.py`, pending hosted verification) optionally accepts only explicit server-fixed immutable model metadata and ordered supplemental configuration from a trusted caller. Candidate preview revalidates current claims and candidate, computes model diagnostics and the conservative run-plan preview; displays only bounded coverage summaries, identities and four non-execution stage receipts. No browser-supplied model bytes or paths, no raw plan serialization, no real stage consumption. Diagnostic results share candidate invalidation on edit, import or failure. Synthetic launcher supplies old model metadata so the added class demonstrates coverage blocking; retaining local demonstrates matching metadata, not weight or parser acceptance. #395/#403 HOLD unchanged.
- Consume both files from one verified committed generation; validate manifest/version/content hashes, CSV structure and graph/metadata consistency. Never mix generations. Pin effective pair and class mapping for each training/inference/visualization run; preserve TopicTree_AK4 and explicit existing inputs. No runtime mutation of external files or implicit writeback of local CSV.
- Compare against a known common base; absent common base, diagnose differences and require explicit reconciliation, not blind union/overwrite/deletion. Preserve historical anomalies as diagnostics; no new conflicts/cycles/lost data. Case variants require explicit resolution. Missing/corrupt/uncommitted external source fails closed in strict mode or explicitly configured last-good fallback with warning. No silent fallback.
- Auto-Collector PR #2 (read-only source pinned to main@bdce564) is merged; its migration alone did not implement the committed generation protocol. Producer-side exchange v1 is now verified at Collector PR #30 (`bb82f210643a6c027a4afad86d76625aa6028881`, exact-head dual-OS CI and formal clean); main consumer and live publication are not yet accepted. The wire contract and remaining gates are recorded in `docs/bl002-snapshot-exchange-readiness.md`. Consumer must use an explicitly selected immutable directory and trusted expected identity, not producer absolute provenance paths, and must distinguish committed source from explicit uninitialized fallback. Content hashes are integrity evidence, not signatures, authorization, freshness or common-base lineage. Do not infer production readiness from producer library merge. Source review CLI is retained pending full caller/compatibility audit and separate removal approval. The destination migration parity checkpoint compared five AI review modules and the migrated tests (three byte-identical modules; remaining differences limited to namespace/default-pair adaptation). The eight shared metadata definitions are text-identical; main-only metadata audit, write, merge and CLI operations are not part of the migrated subset. Preserve main `BertScript.class_table_metadata` because Stage 4, SMS and migration tooling still use it. The five canonical stage/root entry files were checked for direct literal references; no AI review module references found there. Existing ClassTable CI and documented legacy review CLI still reference the retained AI code. This bounded source comparison is not a repo-wide dynamic/external caller audit, runtime parity certification or removal authorization.
