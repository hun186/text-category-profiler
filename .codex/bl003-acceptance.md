# BL-003 實機驗收

在 repo root 使用既有環境與 Python 3.11。準備已停止寫入的授權副本，另設私有目錄放輸出。以下使用絕對路徑，Windows 可換為本機路徑並保留引號。每次使用尚未存在的輸出子目錄。

## 1. 來源、切分及成本

```sh
python -m DatasetConverter.document_split_experiment --source "/copy/regular" --fixed-source "/copy/fixed" --labels "/copy/LabelList.txt" --output "/private/run-small" --strategy compare --seed 42 --width 256 --augment-to 0
```

無 FixedTest 時省略該參數。可重複提供來源目錄。若有人工核對過分割歸屬的完整文件匯出，加上 `--near-document-manifest "/copy/full-document-splits.jsonl"`。每行格式為 `{"id":"doc_001","split":"train","text":"完整文件"}`，ID 使用不含個資的短代碼。可用 `python -m DatasetConverter.near_document_overlap --manifest "/copy/full-document-splits.jsonl"` 單獨產生同類報告。

- 用 `comparison.json` 的 `source_reads`、`final_splits` 和各策略的 count evidence 核對可追溯文件、未驗證列、固定 Test、切片、去重及增廣。覆蓋率以同集合的 `(rows - unverified_rows) / rows` 計算，零列沒有分母。TXT/AI2 的可追溯範圍是已讀出的完整文字。CZJ Corpus、ES 和只有切片的副本要分開記錄未驗證量。
- 比較 `exact_document_overlaps`、`row_delta_from_target`、`labels_absent_from_targeted_splits`、`regular_rows_reserved_for_fixed_test`、`unknown_regular_rows_in_train` 及每類列數。用相同 seed 和參數重跑到新目錄，比對同一策略的輸出內容指紋，確認增廣只進 Train。
- 用小型、代表性及最大核准副本量測 `elapsed_seconds`、`source_elapsed_seconds`、`peak_process_rss_bytes` 和 `output_bytes`。用獨立程序、新輸出目錄分別跑 `--strategy legacy` 與 `--strategy grouped` 可取得各自的尖峰 RSS。記下 OS、Python、來源及切片筆數、seed、切片寬度及磁碟空間。這裡量測單 worker、字元切片及本地唯讀來源。實際 tokenizer、worker 或 ES 成本另以已授權產製收據、靜止匯出及正常運行記錄核對。
- `near-document-overlap.json` 只描述匯出的顯式分割歸屬。以 Jaccard 及較短文本包含率查核多來源轉載、小幅改寫及長短篇節錄。報告揭露過短文件、常見錨點、工作上限和候選總數，最多列出 200 對。零候選仍需保留抽樣範圍及未知來源比例。

## 2. 自傳與 checkpoint

準備獨立人工標註、已獲授權的短文及長文。每行 `{"text":"完整自傳","label":"分類"}`，未標註填 `null`。準備可信的本機 checkpoint、可用的 PyTorch/Transformers 和各模型共用的 LabelList。

```sh
python -m BertScript.bl003_autobiographical_acceptance --manifest "/copy/autobiographies.jsonl" --labels "/copy/LabelList.txt" --output "/private/autobiographies" --model PytorchMMBERT "/copy/model-a/checkpoint-103" 256 --model PytorchMMBERT "/copy/model-b/checkpoint-201" 384
```

前往 `http://127.0.0.1:8060/evaluation`。核對有標註文件的 Support、混淆與 P/R/F1，另核對未標註分布和模型標籤外真值。從誤判、TP/FP/FN 或混淆格進入列表，核對筆數，再按輸入位置檢視模型候選分數和前後 Token 長度。以 `/comparison` 及明細中的同一輸入連結對照 checkpoints。具有原文檢視授權時可加 `--review-text`，頁面會顯示已驗證副本的 tokenizer 前文字。

可用 `--logs "/copy/closed-training-logs"` 加入已封存批次。使用 `--no-serve` 只產生離線 CPU 推論結果、catalog 及可重啟的 Dashboard 參數。若遇到錯誤，保留部分輸出以診斷，重試時使用新目錄。

## 3. 既有批次及跨平台

選擇至少兩個已有證據的訓練批次。保存 Stage 1 SQL 副本、同批的兩種收據、模型目錄、訓練收據及推論證據。對未有新證據的歷史批次保留未知狀態。未來若另行核准訓練，可使用既有的 `--CaptureDatasetEvidence` 和 `--CaptureTrainingEvidence` 收集新收據。下列操作使用既有產物。

```sh
python -m BertScript.training_dashboard build --source "/copy/closed-logs" --destination "/private/existing-index"
python -m BertScript.training_dashboard serve --snapshot "/private/existing-index/PRINTED.json" --evaluation-copy "/copy/test-evaluation" "/copy/test-evaluation/prediction-evidence-RUN.jsonl" --training-receipt-copy "/copy/closed-logs/training-evidence-RUN.json" --dataset-count-copy "/copy/dataset" "/copy/dataset/OnlyForRecord/dataset-count-evidence-RUN.json" --dataset-content-baseline "/copy/dataset/OnlyForRecord/stage1-output-content-RUN.json" --review-predictions
```

檢查 `/evaluation` 與 `/dataset-counts/lineage`。核對同批內容及計數指紋、Train/Dev SQLite 儲存列、送入前處理列、已準備列、Dev 上限排除列及 tokenizer 縮短列。Optimizer 實際曝光量仍為未驗證。要建立 Stage 1 Test 推論綁定，可在獨立測試副本執行 `BertScript.split_prediction --split test`，以 `--stage1-output-evidence` 指向同批內容收據。重啟後以同一 catalog 選擇另個封存批次，按上一節方式核對共同評估集。

| 實機 | 待記錄的證據 |
| --- | --- |
| Linux 與 Windows | 同一代表性副本重跑 CLI，記錄指紋和分割結果。操作本機 Dashboard，查核中文、窄頁面、列表計數及自傳比較。 |
| H100 | 使用授權私有副本和可信 checkpoint，按既有 Layer B 流程保存 CUDA 裝置選擇、推論及資源證據。自傳驗收 CLI 使用 CPU。 |
| 私有 WorkPool | 在隔離工作區做既有流程驗收，保存各階段狀態及產物。停止寫入後另行複製到本頁工具的輸入位置，記錄 Stage 1、模型、評估及 LabelList/taxonomy 證據。 |

驗收報告只分享已批准的彙總數字與狀態。原始功能完成條件見 [BL-003 待辦](backlog.md)；使用 [Layer B](workflows.md) 查核真實模型與 H100。
