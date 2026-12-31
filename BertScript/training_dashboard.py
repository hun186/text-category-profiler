"""Local, read-only training dashboard over one explicit offline snapshot.

No scheduler, file browser, live status, model execution, network deployment
or source refresh. A local development server is not an authenticated service.
"""
import argparse
import ipaddress
import re

from BertScript.evaluation_snapshot import MODEL_TYPES
from BertScript.evaluation_content_matched import evaluate_content_matched_copy
from BertScript.training_stored_support import stored_train_support
from BertScript.training_prepared_support import prepared_support
from BertScript.prediction_review import (
    PAGE as REVIEW_SIZE, MODES as REVIEW_MODES, SORTS as REVIEW_SORTS,
    REVIEW_PAGE, DETAIL_PAGE, review_page, read_review_text,
)
from BertScript.dataset_count_dashboard import load_view, load_content_view, OBSERVATIONS, PAGE as DATASET_PAGE
from BertScript.dataset_count_dashboard import (
    LINEAGE_PAGE, SOURCE_NAMES, SPLIT_NAMES, joint_label_rows, matched_stage1_support,
)
from BertScript.training_catalog_snapshot import (
    TrainingCatalogSnapshot, create_training_catalog_snapshot,
)

STATUSES = {
    "TRAIN_CALL_RETURNED": "正常返回",
    "TRAIN_CALL_ENTERED": "狀態未定",
    "TRAIN_CALL_RAISED": "訓練例外",
    "INVALID_RECEIPT": "紀錄損毀",
}
PAGE_SIZE = 25
MAX_EVALUATIONS = 4
_HOST = re.compile(r"(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?")
_RUN_ID = re.compile(r"[0-9a-f]{32}")
_PAGE = """<!doctype html>
<html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>訓練批次中控臺</title><style>
:root{color-scheme:light;font:16px system-ui,sans-serif;color:#172335;background:#f4f6f9}
body{margin:0}main{max-width:1180px;margin:auto;padding:24px}
h1{font-size:1.65rem;margin:0 0 8px}h2{font-size:1.2rem}
small,.muted{color:#526174}a{color:#185abc} .panel{background:white;border:1px solid #d9e0e8;border-radius:10px;padding:18px;margin:16px 0}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:12px}
.metric{padding:14px;border:1px solid #d9e0e8;background:white;border-radius:8px}
.metric strong{display:block;font-size:1.6rem;margin-top:5px}
form{display:flex;gap:12px;align-items:end;flex-wrap:wrap}label{display:block}
select,button{font:inherit;padding:7px;border:1px solid #aeb9c7;border-radius:5px;background:white}
button{background:#185abc;color:white;border-color:#185abc;cursor:pointer}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:.9rem}
th,td{text-align:left;padding:10px;border-bottom:1px solid #e0e6ed;white-space:nowrap}
th{background:#edf2f7} .mono{font-family:monospace;overflow-wrap:anywhere}
nav{display:flex;gap:16px;align-items:center;margin-top:14px}
dl{display:grid;grid-template-columns:minmax(140px,1fr) 2fr;gap:12px}dd{margin:0;overflow-wrap:anywhere}
.notice{border-left:4px solid #65758a;padding:10px 14px;background:#edf2f7}
@media(max-width:600px){main{padding:12px}dl{display:block}dt{font-weight:bold;margin-top:12px}}
</style></head><body><main>
<h1>Text Category Profiler｜訓練批次中控臺</h1>
<p class="notice">唯讀歷史快照；來源是否最新、程序是否仍在執行、模型品質與訓練血緣均未驗證。正常返回不代表 Checkpoint 已驗證。</p>
<p class="muted">快照：<span class="mono">{{ summary.snapshot_id }}</span> ｜ 建立時間（UTC）：{{ summary.created_at }}</p>
{% if evaluation_available %}<p><a href="{{ url_for('evaluation') }}">測試效能評估</a>{% if comparison_available %} ｜ <a href="{{ url_for('comparison') }}">多批次評估比較</a>{% endif %}{% if cross_split_available %} ｜ <a href="{{ url_for('cross_split') }}">Train／Dev／Test 診斷</a>{% endif %}</p>{% endif %}
{% if dataset_available %}<p><a href="{{ url_for('dataset_counts') }}">資料集統計與核對</a></p>{% endif %}
{% if detail %}
<p><a href="{{ url_for('overview') }}">返回批次總覽</a></p>
<section class="panel"><h2>批次明細</h2>
<dl>{% for label,value in detail %}<dt>{{ label }}</dt><dd class="mono">{{ value }}</dd>{% endfor %}</dl></section>
{% else %}
<div class="cards"><div class="metric">全部批次<strong>{{ summary.total_receipts }}</strong></div>
{% for key,label in statuses.items() %}<div class="metric">{{ label }}<strong>{{ counts[key] }}</strong></div>{% endfor %}</div>
<section class="panel"><h2>批次查詢</h2>
<form method="get" action="{{ url_for('overview') }}">
<label>模型<br><select name="model"><option value="">全部模型</option>
{% for value in models %}<option value="{{ value }}"{% if value==model %} selected{% endif %}>{{ value }}</option>{% endfor %}</select></label>
<label>狀態<br><select name="status"><option value="">全部狀態</option>
{% for key,label in statuses.items() %}<option value="{{ key }}"{% if key==status %} selected{% endif %}>{{ label }}</option>{% endfor %}</select></label>
<button type="submit">查詢</button><a href="{{ url_for('overview') }}">清除篩選</a></form>
<p>符合 {{ summary.matched_receipts }} 筆</p>
<div class="scroll"><table><thead><tr><th>Run ID</th><th>模型</th><th>狀態</th><th>Train</th><th>Dev</th><th>秒數</th><th>開始時間 UTC</th><th>Checkpoint 觀測</th></tr></thead><tbody>
{% for row in summary.rows %}<tr><td><a href="{{ url_for('run_detail',run_id=row.run_id) }}" class="mono">{{ row.run_id[:12] }}</a></td>
<td>{{ row.get('model_type','未知') }}</td><td>{{ statuses[row.status] }}</td>
<td>{{ display(row.get('train_prepared_rows')) }}</td><td>{{ display(row.get('dev_prepared_rows')) }}</td>
<td>{{ display(row.get('elapsed_seconds')) }}</td><td>{{ row.get('started_at','未知') }}</td>
<td>{{ row.get('checkpoint_observation_status','未知') }}</td></tr>
{% else %}<tr><td colspan="8">沒有符合條件的批次。</td></tr>{% endfor %}</tbody></table></div>
<nav>{% if previous is not none %}<a href="{{ url_for('overview',model=model,status=status,offset=previous) }}">上一頁</a>{% endif %}
<span>起始位置 {{ summary.offset }} / {{ summary.matched_receipts }}</span>
{% if summary.next_offset is not none %}<a href="{{ url_for('overview',model=model,status=status,offset=summary.next_offset) }}">下一頁</a>{% endif %}</nav>
</section>{% endif %}
<p class="muted">僅顯示準備交付 Trainer 的資料列數；不等於獨立文件數或實際梯度更新筆數。</p>
</main></body></html>"""


def _display(value):
    if value is None:
        return "未知"
    if type(value) is float:
        return f"{value:,.2f}"
    if type(value) is int:
        return f"{value:,}"
    return value


_EVALUATION_PAGE = """<!doctype html>
<html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>測試效能評估</title><style>
body{font:16px system-ui,sans-serif;margin:20px auto;padding:0 16px;max-width:1180px;color:#172335}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}
.metric{padding:12px;border:1px solid #d9e0e8;border-radius:8px}
.metric strong{display:block;font-size:1.5rem} .scroll{overflow-x:auto}
table{border-collapse:collapse;width:100%}th,td{padding:8px;border-bottom:1px solid #d9e0e8;text-align:left}
code{overflow-wrap:anywhere} nav{display:flex;gap:16px;margin-top:14px}
</style></head><body>
<h1>{% if autobiographical %}自傳文本泛化評估{% else %}模型效能評估：{{ report.split|upper }}{% endif %}</h1><p><a href="{{ url_for('overview') }}">返回批次總覽</a>{% if comparison_available %} ｜ <a href="{{ url_for('comparison') }}">多批次評估比較</a>{% endif %}{% if cross_split_available %} ｜ <a href="{{ url_for('cross_split') }}">Train／Dev／Test 診斷</a>{% endif %}</p>
{% if autobiographical %}
<p>每份提供的文本是一個文件級測試輸入。人工真值用於評估，未標註文件只統計預測，模型標籤空間外的真值另列。模型推論長度上限 {{ evidence.observed_max_length }} token，長文可能截斷。泛化結論仍受類別支持數、代表性及測試獨立性限制。</p>
<p>自傳測試組指紋 <code>{{ evidence.autobiographical_cohort_sha256 }}</code>。</p>
{% if evidence.token_observation %}
<p>已觀測截斷 {{ evidence.token_observation.total_truncated }} 份。其中誤判 {{ evidence.token_observation.by_outcome.get("incorrect", 0) }} 份，未標註 {{ evidence.token_observation.by_outcome.get("unlabeled", 0) }} 份。</p>
{% else %}<p>這次預測證據沒有逐筆 token 長度觀測。</p>{% endif %}
{% else %}<p>離線 {{ report.split|upper }} / fragment（片段級）診斷；Split 由操作者指定，並非已驗證來源。{% if evidence.captured_source_split_matches %}已核對 v4 證據內的來源 Split 聲明。{% endif %}所有輸入摘要與預測 TSV 已核對。
不證明獨立測試、真值來源、模型實際載入或訓練血緣。資料僅在啟動時讀取，不代表即時狀態。</p>{% endif %}
<p>Prediction Run ID：<code>{{ evidence.run_id }}</code></p>
<p>證據範圍：{{ evidence.scope }} ｜ 來源列綁定：{{ '有' if evidence.captured_source_rows_match else '未知' }}</p>
<p>資料配對指紋：<code>{{ evidence.copy_binding_sha256 }}</code></p>
{% if manifest %}
<p>觀測模型：{{ manifest.model_type }} / {{ manifest.checkpoint }}<br>Manifest：<code>{{ manifest.manifest_sha256 }}</code></p>
<p>快照中相同觀測指紋的訓練批次：{{ matches|length }} 筆（非因果血緣證明）</p>
{% for run_id in matches %}<p><a href="{{ url_for('run_detail',run_id=run_id) }}">{{ run_id }}</a></p>{% endfor %}
{% else %}<p>觀測模型與訓練批次關聯：未知（舊版證據未記錄模型 Manifest）。</p>{% endif %}
<div class="cards">{% for label,value in metrics %}<div class="metric">{{ label }}<strong>{{ percent(value) }}</strong></div>{% endfor %}</div>
<p>全部 {{ report.total_rows }} 筆；納入評估 {{ report.evaluated_rows }} 筆；無真值 {{ report.unlabeled_rows }} 筆；
模型空間外真值 {{ report.out_of_space_rows }} 筆；重複輸入額外列 {{ evidence.duplicate_input_rows }} 筆。</p>
{% if autobiographical and evidence.unlabeled_predictions %}
<h2>未標註文件的預測分布</h2>
<div class="scroll"><table><thead><tr><th>預測類別</th><th>文件數</th></tr></thead><tbody>
{% for row in evidence.unlabeled_predictions %}<tr><td>{{ row.label }}</td><td>{{ row.count }}</td></tr>{% endfor %}
</tbody></table></div>{% endif %}
<p>有支持類別 {{ report.supported_labels }} / {{ report.model_labels|length }}；
Macro F1 有定義類別 {{ report.macro.f1.defined_labels }}。未定義指標不補為零；分母為有支持且指標有定義的類別。</p>
{% if joint %}
<h2>來源與模型效能聯合診斷</h2>
<p>此評估的 Test 順序、文字與真值已和隔離產製的 Test 核對。Train 統計來自同一批 Stage 1 輸出。模型實際使用的 Train 與測試獨立性仍未驗證。</p>
<p>集中比例以該類別的全部 Train 樣本為分母。提示使用明列的門檻供人工檢視，無法從樣本數或重疊推定效能成因。</p>
<h3>按可追溯 Train 文件數分層</h3>
<div class="scroll"><table><thead><tr><th>文件數</th><th>類別數</th><th>Test Support</th><th>Macro F1</th><th>Weighted F1</th></tr></thead><tbody>
{% for group in report.training_strata.strata %}{% if group.label_count %}<tr><td>{{ '未驗證' if group.key == 'unknown' else ('0' if group.key == 'zero' else group.key) }}</td><td>{{ group.label_count }}</td><td>{% if review_available %}<a href="{{ url_for('prediction_review',run=selected_run,mode='all',stratum=group.key) }}">{{ group.support }}</a>{% else %}{{ group.support }}{% endif %}</td><td>{{ percent(group.macro.f1.value) }}</td><td>{{ percent(group.weighted.f1.value) }}</td></tr>{% endif %}{% endfor %}
</tbody></table></div>
{% elif joint_requested %}<p>此評估未配對到吻合的產製來源證據，文件與效能的聯合診斷未驗證。</p>
{% else %}<p>原始訓練文件數未知。</p>{% endif %}
{% if train_support %}
<h2>Train 儲存列數分層</h2>
<p>操作者選定的離線 Train 副本：共 {{ train_support.total_stored_rows }} 列，模型空間外 {{ train_support.out_of_space_stored_rows }} 列。
此數量包含可能重複或增廣的切片；不是原始文件數、實際入訓列數或模型血緣證據。0 表示該副本沒有此標籤；未提供副本則未知。</p>
<div class="scroll"><table><thead><tr><th>Train 儲存列數區間</th><th>類別數</th><th>有評估支持類別</th><th>評估 Support</th><th>Macro F1</th><th>Weighted F1</th></tr></thead><tbody>
{% for group in train_support.strata %}<tr><td>{{ group.range }}</td><td>{{ group.label_count }}</td><td>{{ group.supported_labels }}</td><td>{{ group.support }}</td><td>{{ percent(group.macro_f1.value) }}</td><td>{{ percent(group.weighted_f1.value) }}</td></tr>{% endfor %}</tbody></table></div>
{% endif %}
{% if prepared %}
<h2>Training Receipt 準備列數分層</h2>
<p>明確選定批次 <a href="{{ url_for('run_detail',run_id=prepared.run_id) }}">{{ prepared.run_id }}</a>，紀錄指紋 <code>{{ prepared.receipt_sha256 }}</code>。已核對 Catalog 與完整觀測模型 Manifest；非因果血緣證明。</p>
<p>Train 準備 {{ prepared.train_total }} 列；Dev 準備 {{ prepared.dev_total }} 列。訓練 max_length {{ prepared.train_max_length }}；推論 max_length {{ prepared.prediction_max_length }}。{% if prepared.train_max_length != prepared.prediction_max_length %}長度設定不同。{% endif %}非實際 optimizer 曝露或原始文件數。</p>
{% if prepared.loaded_data %}
<h3>訓練資料載入與前處理</h3>
<p>Stage 1 載入時關聯 {{ prepared.loaded_data.stage1.status }}。{% if prepared.matched_stage1 %}已核對同一產製批次，可檢視<a href="{{ url_for('dataset_lineage') }}">文件、切片、去重與增廣</a>。{% endif %}Optimizer 實際曝光量未驗證。</p>
<div class="scroll"><table><thead><tr><th>集合</th><th>SQLite 儲存</th><th>載入前處理</th><th>已準備</th><th>達 Dev 上限排除</th><th>截斷</th></tr></thead><tbody>
{% for split, row in prepared.loaded_data.splits.items() %}<tr><td>{{ split|upper }}</td><td>{{ row.stored_rows }}</td><td>{{ row.loaded_rows }}</td><td>{{ prepared.train_total if split == 'train' else prepared.dev_total }}</td><td>{{ row.excluded_by_limit }}</td><td>{{ row.truncated_rows }}</td></tr>{% endfor %}
</tbody></table></div>{% endif %}
<div class="scroll"><table><thead><tr><th>Train 準備列數區間</th><th>類別數</th><th>有評估支持類別</th><th>評估 Support</th><th>Macro F1</th><th>Weighted F1</th></tr></thead><tbody>
{% for group in prepared.strata %}<tr><td>{{ group.range }}</td><td>{{ group.label_count }}</td><td>{{ group.supported_labels }}</td><td>{{ group.support }}</td><td>{{ percent(group.macro_f1.value) }}</td><td>{{ percent(group.weighted_f1.value) }}</td></tr>{% endfor %}</tbody></table></div>
{% endif %}
{% if review_available %}
<h2>錯誤與混淆類別覆核</h2>
<p><a href="{{ url_for('prediction_review',run=selected_run,mode='incorrect') }}">檢視誤判</a> ｜ <a href="{{ url_for('prediction_review',run=selected_run,mode='unlabeled') }}">檢視未標註</a> ｜ <a href="{{ url_for('prediction_review',run=selected_run,mode='all') }}">全部樣本</a></p>
{% if confusion %}
<table><thead><tr><th>真值</th><th>預測</th><th>誤判數</th></tr></thead><tbody>
{% for item in confusion %}<tr><td>{{ item.truth }}</td><td>{{ item.prediction }}</td><td><a href="{{ url_for('prediction_review',run=selected_run,mode='incorrect',truth=item.truth,predicted=item.prediction) }}">{{ item.count }}</a></td></tr>{% endfor %}
</tbody></table>{% endif %}{% endif %}
<h2>逐類別指標</h2><div class="scroll"><table{% if joint %} style="min-width:1150px"{% endif %}><thead><tr><th>類別</th>{% if joint %}<th>讀入文件／切片</th><th>Train 文件／原有切片／增廣</th><th>診斷提示</th>{% endif %}{% if train_support %}<th>Train 儲存列數</th>{% endif %}{% if prepared %}<th>Train 準備列數</th><th>Dev 準備列數</th>{% endif %}<th>Support</th><th>TP</th><th>FP</th><th>FN</th><th>Precision</th><th>Recall</th><th>F1</th></tr></thead><tbody>
{% for row in rows %}<tr><td>{{ row.label }}</td>{% if joint %}{% set source=row.lineage %}
<td>{% if source and source.reader %}{{ source.reader.documents }} 份／{{ source.reader.segments }} 個已觀測切片
{% if source.reader.unverified_reads %}<br>{{ source.reader.unverified_reads }} 次讀取的原始文件未驗證{% endif %}
{% else %}未觀測到讀入來源{% endif %}</td>
<td>{% if source %}{{ source.train_documents }} 份可追溯文件／{{ source.train_fragments }} 個原有切片／+{{ source.augmented }} 筆
{% if source.unknown_train_rows %}<br>{{ source.unknown_train_rows }} 筆文件身分未驗證{% endif %}
{% if source.concentration is not none %}<br>單一文件最高占比 {{ percent(source.concentration) }}{% endif %}
{% else %}0 筆 Train 樣本{% endif %}</td>
<td>{% for flag in row.flags %}{{ flag }}<br>{% else %}—{% endfor %}</td>{% endif %}{% if train_support %}<td>{{ train_support.per_label[row.label] }}</td>{% endif %}{% if prepared %}<td>{{ prepared.train_per_label[row.label] }}</td><td>{{ prepared.dev_per_label[row.label] }}</td>{% endif %}<td>{{ row.support }}</td>
{% if review_available %}
<td><a href="{{ url_for('prediction_review',run=selected_run,mode='tp',truth=row.label) }}">{{ row.tp }}</a></td>
<td><a href="{{ url_for('prediction_review',run=selected_run,mode='fp',predicted=row.label) }}">{{ row.fp }}</a></td>
<td><a href="{{ url_for('prediction_review',run=selected_run,mode='fn',truth=row.label) }}">{{ row.fn }}</a></td>
{% else %}<td>{{ row.tp }}</td><td>{{ row.fp }}</td><td>{{ row.fn }}</td>{% endif %}<td>{{ percent(row.precision) }}</td><td>{{ percent(row.recall) }}</td><td>{{ percent(row.f1) }}</td></tr>{% else %}<tr><td colspan="{{ 8 + (1 if train_support else 0) + (2 if prepared else 0) + (3 if joint else 0) }}">無此頁資料</td></tr>{% endfor %}
</tbody></table></div>
<nav>{% if previous is not none %}<a href="{{ url_for('evaluation',offset=previous,run=selected_run) }}">上一頁</a>{% endif %}
<span>起始位置 {{ offset }} / {{ report.model_labels|length }}</span>
{% if next_offset is not none %}<a href="{{ url_for('evaluation',offset=next_offset,run=selected_run) }}">下一頁</a>{% endif %}</nav>
</body></html>"""


_COMPARISON_PAGE = """<!doctype html>
<html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>多批次測試效能比較</title><style>
body{font:16px system-ui,sans-serif;margin:20px auto;padding:0 16px;max-width:1280px;color:#172335}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%}
th,td{padding:9px;border-bottom:1px solid #d9e0e8;text-align:left}
code{overflow-wrap:anywhere}
</style></head><body>
<h1>多批次測試效能比較</h1><p><a href="{{ url_for('overview') }}">返回批次總覽</a></p>
<p>依明確選取的離線 Test {{ "文件級" if autobiographical else "片段級" }}證據並列，第一組為基準，不依分數排名。
只有相同 rowid、輸入摘要、提供真值、標籤順序與評估單位才顯示描述性差值；
不能證明測試獨立性、實際模型執行、因果效能提升或統計顯著性。</p>
<div class="scroll"><table><thead><tr><th>Prediction Run ID</th><th>觀測模型</th><th>資料配對</th>
<th>總列數</th><th>納入</th><th>Coverage</th><th>Accuracy</th><th>Micro F1</th><th>Macro F1</th>
<th>Weighted F1</th><th>Accuracy 差（百分點）</th><th>Macro F1 差（百分點）</th></tr></thead><tbody>
{% for row in rows %}<tr><td><a href="{{ url_for('evaluation',run=row.run_id) }}">{{ row.run_id }}</a></td>
<td>{% if row.manifest %}{{ row.manifest.model_type }} / {{ row.manifest.checkpoint }}<br><code>{{ row.manifest.manifest_sha256 }}</code>{% else %}未知{% endif %}</td>
<td>{{ row.status }}{% if row.stage1_matched %}<br>已配對 Stage 1 Test{% endif %}</td><td>{{ row.total }}</td><td>{{ row.evaluated }}</td><td>{{ percent(row.coverage) }}</td>
<td>{{ percent(row.accuracy) }}</td><td>{{ percent(row.micro) }}</td><td>{{ percent(row.macro) }}</td>
<td>{{ percent(row.weighted) }}</td><td>{{ delta(row.accuracy_delta) }}</td><td>{{ delta(row.macro_delta) }}</td></tr>{% endfor %}
</tbody></table></div>
<p>不同資料或標籤空間僅並列，不計差值；未定義不補零。相同資料指紋不等於真值認證。
原始訓練文件數、模型校準及訓練血緣未驗證。</p></body></html>"""


_CROSS_SPLIT_PAGE = """<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8">
<title>Train／Dev／Test 交叉診斷</title><style>
body{font:16px system-ui,sans-serif;margin:20px auto;padding:0 16px;max-width:1180px;color:#172335}
table{border-collapse:collapse;width:100%}td,th{padding:9px;border-bottom:1px solid #d9e0e8;text-align:left}
.scroll{overflow-x:auto}
</style></head><body><h1>Train／Dev／Test 交叉診斷</h1>
<p><a href="{{ url_for('overview') }}">返回批次總覽</a></p>
<p>資料分割由操作者聲明。Train 為固定模型對已見資料的擬合診斷，不是訓練 Loss；
Dev 可作選模診斷；Test 的獨立性未驗證。不同分割的樣本分布及支持數可能不同。</p>
<p>觀測模型檔案指紋、標籤順序及宣告 max_length：{{ '全部相符' if same_model else '不一致或未知' }}。
這不證明實際載入權重、相同前處理或訓練血緣。</p>
<div class="scroll"><table><thead><tr><th>Split</th><th>列數</th><th>納入</th><th>Coverage</th><th>Accuracy</th><th>Macro F1</th><th>有支持類別</th><th>明細</th></tr></thead><tbody>
{% for split,row in rows %}<tr><td>{{ split|upper }}</td>{% if row %}<td>{{ row.report.total_rows }}</td><td>{{ row.report.evaluated_rows }}</td>
<td>{{ percent(row.report.coverage) }}</td><td>{{ percent(row.report.accuracy) }}</td><td>{{ percent(row.report.macro.f1.value) }}</td>
<td>{{ row.report.supported_labels }}/{{ row.report.model_labels|length }}</td><td><a href="{{ url_for('evaluation',run=row.run_id) }}">檢視</a></td>
{% else %}<td colspan="7">未提供</td>{% endif %}</tr>{% endfor %}</tbody></table></div>
<h2>跨分割完全相同輸入檢查</h2>
{% for pair in overlaps %}<p>{{ pair.left|upper }} / {{ pair.right|upper }}：{{ pair.count }} 個相同的 distinct input hash</p>{% endfor %}
<p>僅檢查完全相同的片段摘要；不檢查原始文件 ID、相鄰切片或近重複，零交集不代表獨立測試。</p>
<h2>描述性差距（百分點）</h2>
{% for gap in gaps %}<p>{{ gap.left|upper }} − {{ gap.right|upper }}：Accuracy {{ delta(gap.accuracy) }}；Macro F1 {{ delta(gap.macro) }}</p>{% endfor %}
<p>僅兩組觀測模型、標籤及 max_length 一致且指標有定義時顯示差值。
Train 高於 Dev/Test 可提示過擬合風險；三者皆低可提示學習不足；Dev/Test 差異可能源於分布或抽樣。
這些是人工診斷線索，不是成因判定。</p></body></html>"""


def _split_signature(evidence):
    manifest = evidence["observed_model_manifest"]
    if manifest is None:
        return None
    return (manifest["manifest_sha256"], evidence["ordered_labels_sha256"],
            evidence["observed_max_length"], evidence["report"]["unit"])


def _cross_split_diagnostics(evaluations):
    by_split = {e["report"]["split"]: e for e in evaluations.values()}
    rows = [(split, by_split.get(split)) for split in ("train", "dev", "test")]
    available = [(split, e) for split, e in rows if e is not None]
    signatures = [_split_signature(e) for _, e in available]
    same_model = signatures[0] is not None and all(s == signatures[0] for s in signatures)
    overlaps, gaps = [], []
    for i, (left, a) in enumerate(available):
        for right, b in available[i+1:]:
            overlaps.append({"left": left, "right": right,
                "count": len(set(a["distinct_input_sha256"]) & set(b["distinct_input_sha256"]))})
            comparable = _split_signature(a) is not None and _split_signature(a) == _split_signature(b)
            def difference(x, y):
                return x-y if comparable and x is not None and y is not None else None
            gaps.append({"left": left, "right": right,
                "accuracy": difference(a["report"]["accuracy"], b["report"]["accuracy"]),
                "macro": difference(a["report"]["macro"]["f1"]["value"], b["report"]["macro"]["f1"]["value"])})
    return rows, same_model, overlaps, gaps


def _same_population(first, second):
    return (all(first[key] == second[key]
                for key in ("population_sha256", "ordered_labels_sha256", "row_count"))
            and all(first["report"][key] == second["report"][key] for key in ("split", "unit")))


def _comparison_rows(evaluations):
    baseline = next(iter(evaluations.values()))
    baseline_report = baseline["report"]
    result = []
    for evidence in evaluations.values():
        report = evidence["report"]
        same = _same_population(evidence, baseline)
        first = evidence is baseline
        def difference(value, reference):
            return value - reference if same and not first and value is not None and reference is not None else None
        macro = report["macro"]["f1"]["value"]
        result.append({"run_id": evidence["run_id"],
            "manifest": evidence["observed_model_manifest"],
            "status": "基準" if first else ("相同評估列與標籤" if same else "不可直接比較"),
            "stage1_matched": evidence.get("matched_stage1_output", False),
            "total": report["total_rows"], "evaluated": report["evaluated_rows"],
            "coverage": report["coverage"], "accuracy": report["accuracy"],
            "micro": report["micro"]["f1"], "macro": macro,
            "weighted": report["weighted"]["f1"]["value"],
            "accuracy_delta": difference(report["accuracy"], baseline_report["accuracy"]),
            "macro_delta": difference(macro, baseline_report["macro"]["f1"]["value"])})
    return result


def _delta(value):
    return "—" if value is None else f"{100 * value:+.2f}"


def _percent(value):
    return "未定義" if value is None else f"{value:.2%}"


def _matching_training_runs(catalog, manifest):
    if manifest is None:
        return []
    matches = []
    offset = 0
    while True:
        page = catalog.query(offset=offset, limit=200)
        for row in page["rows"]:
            if (row.get("checkpoint_manifest_sha256") == manifest["manifest_sha256"]
                    and row.get("model_type") == manifest["model_type"]
                    and row.get("ordered_labels_sha256") == manifest["ordered_labels_sha256"]):
                matches.append(row["run_id"])
        offset = page["next_offset"]
        if offset is None:
            return matches


def create_app(snapshot_path, *, evaluation_copy=None, comparison_copies=(), split_copies=(), train_inventory_copy=None, training_receipt_copy=None, dataset_count_copy=None, dataset_content_baseline=None, autobiographical=False,
               review_predictions=False, review_text=False):
    """Validate the explicit snapshot before exposing any route."""
    from flask import Flask, abort, render_template_string, request

    catalog = TrainingCatalogSnapshot.open(snapshot_path)
    if dataset_count_copy is not None and (not isinstance(dataset_count_copy, (tuple, list)) or len(dataset_count_copy) != 2):
        raise ValueError("explicit dataset directory and evidence pair required")
    if dataset_content_baseline is not None and dataset_count_copy is None:
        raise ValueError("content baseline requires explicit dataset count copy")
    content_view = None
    if dataset_content_baseline is not None:
        dataset_view, content_view = load_content_view(*dataset_count_copy, dataset_content_baseline)
    else:
        dataset_view = load_view(*dataset_count_copy) if dataset_count_copy is not None else None
    if type(autobiographical) is not bool or (autobiographical and (evaluation_copy is None or split_copies)):
        raise ValueError("autobiographical validation requires explicit Test evaluation copies")
    if type(review_predictions) is not bool or type(review_text) is not bool:
        raise ValueError("invalid evaluation review options")
    review_available = review_predictions or review_text
    if review_available and evaluation_copy is None:
        raise ValueError("review requires an explicit evaluation copy")
    stage1_support = matched_stage1_support(dataset_view, content_view) if not autobiographical else None
    # Explicit offline pairs only; all validate before any route is exposed.
    if (not isinstance(comparison_copies, (tuple, list))
            or len(comparison_copies) >= MAX_EVALUATIONS
            or (comparison_copies and evaluation_copy is None)):
        raise ValueError("comparison requires a primary pair and at most three additional pairs")
    if (not isinstance(split_copies, (list, tuple)) or len(split_copies) > 2
            or (split_copies and (evaluation_copy is None or comparison_copies))):
        raise ValueError("split diagnostics require Test primary and no comparison copies")
    if train_inventory_copy is not None and (evaluation_copy is None or comparison_copies or split_copies):
        raise ValueError("Train inventory requires a single primary evaluation")
    if training_receipt_copy is not None and (evaluation_copy is None or comparison_copies or split_copies):
        raise ValueError("Training receipt requires a single primary evaluation")
    seen_splits = {"test"}
    for split, _, _ in split_copies:
        if split not in ("train", "dev") or split in seen_splits:
            raise ValueError("duplicate or invalid diagnostic split")
        seen_splits.add(split)
    evaluations = {}
    associations = {}
    pairs = [("test", *pair) for pair in [evaluation_copy, *comparison_copies]] if evaluation_copy is not None else []
    pairs.extend(split_copies)
    for split, directory, evidence_path in pairs:
        options = {"split": split, "include_input_hashes": bool(split_copies)}
        if stage1_support is not None:
            options["stage1_support"] = stage1_support
        if autobiographical:
            options["autobiographical"] = True
        if review_available:
            options["collect_review"] = True
        evidence = evaluate_content_matched_copy(directory, evidence_path, **options)
        run_id = evidence["run_id"]
        if run_id in evaluations:
            raise ValueError("duplicate prediction run ID")
        evaluations[run_id] = evidence
        associations[run_id] = _matching_training_runs(catalog, evidence["observed_model_manifest"])
    primary_run = next(iter(evaluations), None)
    train_support = (stored_train_support(train_inventory_copy, evaluations[primary_run]["report"])
                     if train_inventory_copy is not None else None)
    prepared = (prepared_support(training_receipt_copy, catalog, evaluations[primary_run], content=content_view)
                if training_receipt_copy is not None else None)
    cross_split_available = bool(split_copies)
    comparison_available = len(evaluations) > 1 and not cross_split_available
    cross_diagnostics = _cross_split_diagnostics(evaluations) if cross_split_available else None
    # Only aggregate counts are needed after startup; do not retain individual hashes.
    for evidence in evaluations.values():
        evidence.pop("distinct_input_sha256", None)
    comparison_rows = _comparison_rows(evaluations) if comparison_available else []
    app = Flask(__name__, static_folder=None)
    app.config.update(DEBUG=False, TESTING=False)
    counts = {key: catalog.query(status=key, limit=1)["matched_receipts"] for key in STATUSES}

    @app.before_request
    def local_read_only():
        try:
            local = ipaddress.ip_address(request.remote_addr or "").is_loopback
        except ValueError:
            local = False
        if not local or not _HOST.fullmatch(request.host):
            abort(403)
        if request.method not in ("GET", "HEAD"):
            abort(405)
        if request.headers.get("Sec-Fetch-Site") == "cross-site":
            abort(403)

    @app.after_request
    def secure_headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; style-src 'unsafe-inline'; "
            "form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        return response

    @app.route("/", methods=["GET"])
    def overview():
        if set(request.args) - {"model", "status", "offset"} or any(
                len(request.args.getlist(key)) != 1 for key in request.args):
            abort(400)
        model = request.args.get("model", "")
        status = request.args.get("status", "")
        raw_offset = request.args.get("offset", "0")
        if not re.fullmatch(r"[0-9]{1,4}", raw_offset):
            abort(400)
        offset = int(raw_offset)
        try:
            summary = catalog.query(model_type=model or None, status=status or None,
                                    offset=offset, limit=PAGE_SIZE)
        except ValueError:
            abort(400)
        return render_template_string(_PAGE, summary=summary, counts=counts,
            statuses=STATUSES, models=MODEL_TYPES, model=model, status=status,
            previous=max(0, offset-PAGE_SIZE) if offset else None,
            display=_display, detail=None, evaluation_available=bool(evaluations),
            comparison_available=comparison_available, cross_split_available=cross_split_available, dataset_available=dataset_view is not None)

    @app.route("/runs/<run_id>", methods=["GET"])
    def run_detail(run_id):
        if request.args or not _RUN_ID.fullmatch(run_id):
            abort(400)
        row = catalog.get(run_id)
        if row is None:
            abort(404)
        fields = (
            ("Run ID", "run_id"), ("完整性", "integrity"), ("模型", "model_type"),
            ("開始 UTC", "started_at"), ("結束 UTC", "finished_at"),
            ("耗時（秒）", "elapsed_seconds"), ("Global Step", "reported_global_step"),
            ("Train 準備列數", "train_prepared_rows"), ("Dev 準備列數", "dev_prepared_rows"),
            ("LabelList 指紋", "ordered_labels_sha256"), ("紀錄指紋", "receipt_sha256"),
            ("Checkpoint 觀測", "checkpoint_observation_status"),
            ("模型檔案指紋", "checkpoint_manifest_sha256"),
        )
        detail = [("狀態", STATUSES[row["status"]]), ("程序即時狀態", "未知")]
        detail += [(label, _display(row[key])) for label, key in fields if key in row]
        return render_template_string(_PAGE, summary=catalog.query(limit=1),
            detail=detail, statuses=STATUSES, display=_display,
            evaluation_available=bool(evaluations), comparison_available=comparison_available, cross_split_available=cross_split_available, dataset_available=dataset_view is not None)

    @app.route("/evaluation", methods=["GET"])
    def evaluation():
        if not evaluations:
            abort(404)
        if set(request.args) - {"offset", "run"} or any(
                len(request.args.getlist(key)) != 1 for key in request.args):
            abort(400)
        selected_run = request.args.get("run", primary_run)
        if not _RUN_ID.fullmatch(selected_run):
            abort(400)
        evidence = evaluations.get(selected_run)
        if evidence is None:
            abort(404)
        raw_offset = request.args.get("offset", "0")
        if not re.fullmatch(r"[0-9]{1,7}", raw_offset):
            abort(400)
        offset = int(raw_offset)
        report = evidence["report"]
        metrics = (("Accuracy", report["accuracy"]), ("Micro F1", report["micro"]["f1"]),
                   ("Macro F1", report["macro"]["f1"]["value"]),
                   ("Weighted F1", report["weighted"]["f1"]["value"]),
                   ("Coverage", report["coverage"]))
        joint = evidence.get("matched_stage1_output", False)
        page = report["per_label"][offset:offset+PAGE_SIZE]
        if joint:
            page = joint_label_rows(page, stage1_support["rows"])
        confusion = (sorted((item for item in report["confusion"] if item["truth"] != item["prediction"]),
                            key=lambda item: (-item["count"], item["truth"], item["prediction"]))[:REVIEW_SIZE]
                     if review_available else [])
        return render_template_string(_EVALUATION_PAGE, evidence=evidence, report=report,
            review_available=review_available, confusion=confusion,
            joint=joint, joint_requested=dataset_view is not None and not autobiographical,
            autobiographical=autobiographical,
            manifest=evidence['observed_model_manifest'], matches=associations[selected_run],
            metrics=metrics, percent=_percent, selected_run=selected_run, train_support=train_support, prepared=prepared,
            comparison_available=comparison_available, cross_split_available=cross_split_available,
            rows=page, offset=offset,
            previous=max(0, offset-PAGE_SIZE) if offset else None,
            next_offset=offset+PAGE_SIZE if offset+PAGE_SIZE < len(report["per_label"]) else None)

    @app.route("/evaluation/review", methods=["GET"])
    def prediction_review():
        if not review_available:
            abort(404)
        if set(request.args) - {"run", "mode", "truth", "predicted", "offset", "order", "stratum", "position"} or any(
                len(request.args.getlist(key)) != 1 for key in request.args):
            abort(400)
        run = request.args.get("run", primary_run)
        offset = request.args.get("offset", "0")
        if not _RUN_ID.fullmatch(run) or not re.fullmatch(r"[0-9]{1,5}", offset):
            abort(400)
        evidence = evaluations.get(run)
        if evidence is None:
            abort(404)
        mode = request.args.get("mode", "incorrect")
        truth, predicted = request.args.get("truth", ""), request.args.get("predicted", "")
        stratum, order = request.args.get("stratum", ""), request.args.get("order", "position")
        position = request.args.get("position", "")
        if position and not re.fullmatch(r"[1-9][0-9]{0,4}", position):
            abort(400)
        filters = dict(run=run, mode=mode, truth=truth, predicted=predicted,
                       stratum=stratum, order=order, position=position)
        offset = int(offset)
        try:
            total, rows, strata = review_page(evidence, mode, truth, predicted, offset,
                stratum=stratum, order=order, position=int(position) - 1 if position else None)
        except ValueError:
            abort(400)
        return render_template_string(REVIEW_PAGE, **filters, filters=filters, strata=strata,
            total=total, rows=rows, modes=REVIEW_MODES, sorts=REVIEW_SORTS, split=evidence["report"]["split"],
            labels=evidence["report"]["model_labels"], previous=max(0, offset-REVIEW_SIZE) if offset else None,
            next_offset=offset+REVIEW_SIZE if offset+REVIEW_SIZE < total else None)

    @app.route("/evaluation/review/<run>/<int:position>", methods=["GET"])
    def prediction_review_detail(run, position):
        if not review_available:
            abort(404)
        if request.args or not _RUN_ID.fullmatch(run):
            abort(400)
        evidence = evaluations.get(run)
        if evidence is None or not 0 <= position < len(evidence["review_rows"]):
            abort(404)
        row = evidence["review_rows"][position]
        text = None
        if review_text:
            try:
                text = read_review_text(evidence["review_source_state"], row)
            except ValueError:
                abort(409, "Selected offline Test input changed after evaluation.")
        scores = row["scores"]
        margin = scores[0]["score"] - scores[1]["score"] if len(scores) > 1 else None
        comparisons = []
        for other_run, other in evaluations.items():
            if other_run != run and _same_population(evidence, other):
                matched = other["review_rows"][position]
                manifest = other["observed_model_manifest"]
                comparisons.append(dict(run=other_run, checkpoint=manifest["checkpoint"] if manifest else "未觀測 checkpoint",
                                        prediction=matched["prediction"], tokens=matched["tokens"]))
        return render_template_string(DETAIL_PAGE, run=run, row=row, text=text, margin=margin,
            split=evidence["report"]["split"], outcome=REVIEW_MODES[row["outcome"]],
            manifest=evidence["observed_model_manifest"], max_length=evidence["observed_max_length"],
            population=evidence["population_sha256"], comparisons=comparisons)

    @app.route("/comparison", methods=["GET"])
    def comparison():
        if not comparison_available:
            abort(404)
        if request.args:
            abort(400)
        return render_template_string(_COMPARISON_PAGE, rows=comparison_rows, autobiographical=autobiographical,
                                      percent=_percent, delta=_delta)

    @app.route("/cross-split", methods=["GET"])
    def cross_split():
        if not cross_split_available:
            abort(404)
        if request.args:
            abort(400)
        rows, same_model, overlaps, gaps = cross_diagnostics
        return render_template_string(_CROSS_SPLIT_PAGE, rows=rows, same_model=same_model,
            overlaps=overlaps, gaps=gaps, percent=_percent, delta=_delta)

    @app.route("/dataset-counts", methods=["GET"])
    def dataset_counts():
        if dataset_view is None:
            abort(404)
        if set(request.args) - {"stage", "offset", "differences"} or any(
                len(request.args.getlist(key)) != 1 for key in request.args):
            abort(400)
        stage = request.args.get("stage", "train_output")
        raw_offset = request.args.get("offset", "0")
        receipt, report, pages, difference_pages = dataset_view
        if stage not in pages or not re.fullmatch(r"[0-9]{1,7}", raw_offset):
            abort(400)
        offset = int(raw_offset)
        sql_selected = stage in ("train_output", "dev", "test_output")
        sql_observed = (sql_selected and next(r for r in report["splits"]
            if r["split"] == {"train_output": "train", "dev": "dev", "test_output": "test"}[stage]
            )["stored_rows"] is not None)
        differences = request.args.get("differences")
        if differences is not None and (differences != "1" or not sql_selected):
            abort(400)
        differences_only = differences == "1"
        rows = difference_pages[stage] if differences_only else pages[stage]
        return render_template_string(DATASET_PAGE, receipt=receipt, report=report, content=content_view,
            observations=OBSERVATIONS, names=dict(OBSERVATIONS), display=_display,
            stage=stage, sql_selected=sql_selected, sql_observed=sql_observed,
            differences_only=differences_only,
            total=len(rows), offset=offset, rows=rows[offset:offset+PAGE_SIZE],
            previous=max(0, offset-PAGE_SIZE) if offset else None,
            next_offset=offset+PAGE_SIZE if offset+PAGE_SIZE < len(rows) else None)

    @app.route("/dataset-counts/lineage", methods=["GET"])
    def dataset_lineage():
        if dataset_view is None:
            abort(404)
        raw_offset = request.args.get("offset", "0")
        if (set(request.args) - {"offset"} or len(request.args.getlist("offset")) > 1
                or not re.fullmatch(r"[0-9]{1,7}", raw_offset)):
            abort(400)
        offset = int(raw_offset)
        lineage = dataset_view[0].get("lineage")
        rows = lineage["rows"] if lineage else ()
        return render_template_string(LINEAGE_PAGE, lineage=lineage,
            names=SPLIT_NAMES, sources=SOURCE_NAMES, rows=rows[offset:offset+PAGE_SIZE], total=len(rows),
            previous=max(0, offset-PAGE_SIZE) if offset else None,
            next_offset=offset+PAGE_SIZE if offset+PAGE_SIZE < len(rows) else None)

    return app


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build", help="Build a new offline catalog snapshot")
    build.add_argument("--source", action="append", required=True)
    build.add_argument("--destination", required=True)
    serve = sub.add_parser("serve", help="Open one snapshot on local loopback only")
    serve.add_argument("--snapshot", required=True)
    serve.add_argument("--port", type=int, default=8060)
    serve.add_argument("--evaluation-copy", nargs=2, metavar=("DIRECTORY", "EVIDENCE"),
                       help="Explicit offline test copy and prediction evidence; validate before serving")
    serve.add_argument("--compare-copy", nargs=2, action="append", default=[],
                       metavar=("DIRECTORY", "EVIDENCE"), help="Up to three additional offline pairs")
    serve.add_argument("--split-copy", nargs=3, action="append", default=[],
                       metavar=("SPLIT", "DIRECTORY", "EVIDENCE"), help="Explicit train/dev offline copy")
    serve.add_argument("--train-inventory-copy", help="Explicit offline Train copy for single Test evaluation")
    serve.add_argument("--training-receipt-copy", help="Explicit matched offline training receipt for single Test evaluation")
    serve.add_argument("--dataset-count-copy", nargs=2, metavar=("DIRECTORY", "EVIDENCE"),
                       help="Explicit offline Stage 1 receipt and SQL copies")
    serve.add_argument("--dataset-content-baseline", help="Explicit baseline for the same offline Stage 1 receipt")
    serve.add_argument("--autobiographical-validation", action="store_true",
                       help="Evaluate explicit autobiographical Test copies at document level")
    serve.add_argument("--review-predictions", action="store_true", help="Enable bounded local prediction drill-down")
    serve.add_argument("--review-text", action="store_true", help="Also allow viewing text from the selected local copies")
    args = parser.parse_args(argv)
    if args.command == "build":
        print(create_training_catalog_snapshot(args.source, args.destination))
        return
    if not 1024 <= args.port <= 65535:
        parser.error("port must be 1024..65535")
    if len(args.compare_copy) >= MAX_EVALUATIONS or (args.compare_copy and not args.evaluation_copy):
        parser.error("--compare-copy requires --evaluation-copy and at most three additional pairs")
    if args.split_copy and (args.compare_copy or not args.evaluation_copy or len(args.split_copy) > 2
            or any(pair[0] not in ("train", "dev") for pair in args.split_copy)
            or len({pair[0] for pair in args.split_copy}) != len(args.split_copy)):
        parser.error("--split-copy requires Test primary, unique train/dev and no --compare-copy")
    if args.train_inventory_copy is not None and (not args.evaluation_copy or args.compare_copy or args.split_copy):
        parser.error("--train-inventory-copy requires a single --evaluation-copy")
    if args.training_receipt_copy is not None and (not args.evaluation_copy or args.compare_copy or args.split_copy):
        parser.error("--training-receipt-copy requires a single --evaluation-copy")
    if args.dataset_content_baseline is not None and args.dataset_count_copy is None:
        parser.error("--dataset-content-baseline requires --dataset-count-copy")
    if args.autobiographical_validation and (not args.evaluation_copy or args.split_copy):
        parser.error("--autobiographical-validation requires Test evaluation copies")
    options = {"evaluation_copy": args.evaluation_copy}
    if (args.review_predictions or args.review_text) and not args.evaluation_copy:
        parser.error("review requires explicit evaluation copies")
    if args.review_predictions:
        options["review_predictions"] = True
    if args.review_text:
        options["review_text"] = True
    if args.autobiographical_validation:
        options["autobiographical"] = True
    if args.dataset_content_baseline is not None:
        options["dataset_content_baseline"] = args.dataset_content_baseline
    if args.dataset_count_copy is not None:
        options["dataset_count_copy"] = args.dataset_count_copy
    if args.training_receipt_copy is not None:
        options["training_receipt_copy"] = args.training_receipt_copy
    if args.train_inventory_copy is not None:
        options["train_inventory_copy"] = args.train_inventory_copy
    if args.split_copy:
        options["split_copies"] = args.split_copy
    if args.compare_copy:
        options["comparison_copies"] = args.compare_copy
    create_app(args.snapshot, **options).run(
        host="127.0.0.1", port=args.port, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
