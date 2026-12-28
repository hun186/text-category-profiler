"""Cached aggregate view of an explicitly selected offline Stage 1 receipt."""
from pathlib import Path
import sqlite3

from BertScript.dataset_content_receipt import PRODUCER_SCOPE, compare_content_baseline, _states
from BertScript.evaluation_legacy_results import _regular_copy_state
from BertScript.dataset_count_evidence_reader import (
    read_dataset_count_evidence, reconcile_dataset_count_copy,
)
from DatasetConverter.core.dataset_lineage import SPLIT_STAGES

OBSERVATIONS = (
    ("regular_before_dedup", "一般來源去重前"),
    ("regular_after_dedup", "一般來源去重後"),
    ("train_source", "Train 增廣前"), ("train_output", "Train 增廣後"),
    ("dev", "Dev"), ("test_regular", "一般 Test"),
    ("test_fixed", "固定 Test"), ("test_es", "ES Test"), ("test_output", "完整 Test"),
)
SPLIT_NAMES = dict(zip(SPLIT_STAGES, ("Train", "Dev", "Test")))
SOURCE_NAMES = {
    "local_text": "本機 TXT／AI2", "czj_corpus": "CZJ 語料庫",
    "elasticsearch": "Elasticsearch", "presliced": "既有切片資料表",
    "unavailable": "未取得來源資料",
}

PAGE = """<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>資料集統計與核對</title><style>
body{font:16px system-ui,sans-serif;margin:20px auto;padding:0 16px;max-width:1180px;color:#172335}
table{border-collapse:collapse;width:100%}th,td{padding:8px;border-bottom:1px solid #d9e0e8;text-align:left}
td{overflow-wrap:anywhere}td.label{white-space:pre-wrap}.scroll{overflow-x:auto}
.notice{background:#edf2f7;padding:12px}nav{display:flex;gap:16px}code{overflow-wrap:anywhere}
</style></head><body>
<p><a href="{{ url_for('overview') }}">返回訓練批次總覽</a></p>
<h1>資料集統計與核對</h1>
<p class="notice">操作者明確選定的離線 Stage 1 證據及 SQL 副本。來源識別鍵不是獨立文件 ID；數量一致不代表內容一致、訓練血緣或獨立測試已驗證。與其他評估批次不自動關聯。</p>
<p>Run ID：<code>{{ receipt.run_id }}</code> ｜ SHA-256：<code>{{ receipt.receipt_sha256 }}</code></p>
<p>移除重複列：{{ receipt.removed_duplicate_rows }}；新增增廣列：{{ receipt.augmented_rows }}</p>
{% if receipt.lineage %}<p><a href="{{ url_for('dataset_lineage') }}">查看文件來源、切片與跨集合重疊</a></p>
{% else %}<p>此版證據未擷取文件來源或切片血緣，原始文件數未驗證。</p>{% endif %}
<h2>資料集觀測</h2><div class="scroll"><table><thead><tr><th>階段</th><th>列數</th><th>不同來源鍵</th><th>缺來源鍵列數</th></tr></thead><tbody>
{% for name,label in observations %}{% set row=receipt.observations[name] %}<tr><td>{{ label }}</td><td>{{ row.rows }}</td><td>{{ row.distinct_source_keys }}</td><td>{{ row.rows_missing_source_key }}</td></tr>{% endfor %}
</tbody></table></div>
<h2>跨集合來源鍵重疊</h2><p>僅為完全相同的觀測識別鍵；零重疊不代表無洩漏。</p>
<table><thead><tr><th>集合一</th><th>集合二</th><th>共享來源鍵</th></tr></thead><tbody>
{% for row in receipt.source_key_overlaps %}<tr><td>{{ names[row.left] }}</td><td>{{ names[row.right] }}</td><td>{{ row.distinct_shared_keys }}</td></tr>{% endfor %}</tbody></table>
<h2>SQL 輸出核對</h2>
<p>{% if report.all_three_count_match %}三個實際 SQL 副本逐類別數量一致。{% else %}未達三個實際 SQL 副本全部數量一致。{% endif %}</p>
<table><thead><tr><th>資料集</th><th>證據列數</th><th>SQL 列數</th><th>狀態</th><th>差異類別數</th></tr></thead><tbody>
{% for row in report.splits %}<tr><td>{{ row.split }}</td><td>{{ row.declared_rows }}</td><td>{{ display(row.stored_rows) }}</td><td>{{ row.status }}</td><td>{{ row.differences|length if row.stored_rows is not none else '未知' }}</td></tr>{% endfor %}</tbody></table>
<h2>資料集內容一致性</h2>
{% if content is not none %}
<p class="notice">與操作者明確指定的離線內容基準比較；完整標籤、文字與排列順序相符才判定內容相符。這不是 Stage 1 原始產製或模型實際入訓的證明。</p>
<p>內容基準 SHA-256：<code>{{ content.content_receipt_sha256 }}</code></p>
<p>{% if content.all_three_content_match %}三個實際 SQL 副本的類別數量及順序內容均相符。{% else %}未達三個實際 SQL 副本全部內容及數量相符。{% endif %}</p>
<div class="scroll"><table><thead><tr><th>資料集</th><th>數量核對</th><th>內容核對</th><th>基準指紋</th><th>目前指紋</th></tr></thead><tbody>
{% for row in content.splits %}<tr><td>{{ row.split }}</td><td>{{ row.count_status }}</td>
<td>{% if row.content_status == 'ORDERED_CONTENT_MATCH' %}內容相符{% elif row.content_status == 'ORDERED_CONTENT_MISMATCH' %}內容異動{% elif row.content_status == 'BOTH_ZERO_EXPECTED_ABSENT' %}兩側皆預期零列但缺檔，未驗證內容{% else %}不可比較{% endif %} <small>{{ row.content_status }}</small></td>
<td><code>{{ row.baseline_sha256 if row.baseline_sha256 is not none else '未知' }}</code></td><td><code>{{ row.sha256 if row.sha256 is not none else '未知' }}</code></td></tr>{% endfor %}
</tbody></table></div>
{% else %}<p>未指定離線內容基準；目前僅核對數量，內容未驗證。</p>{% endif %}
<p class="notice">本頁為啟動時的唯讀觀測；不會自動刷新資料庫，不代表來源仍為最新狀態。</p>
<h2>逐類別觀測與 SQL 差異</h2>
<p>選擇觀測階段；SQL 差異僅對 Train 增廣後、Dev、完整 Test 顯示。缺少 SQL 時不推定為零。</p>
<form method="get" action="{{ url_for('dataset_counts') }}"><label>階段 <select name="stage">{% for key,label in observations %}<option value="{{ key }}"{% if key==stage %} selected{% endif %}>{{ label }}</option>{% endfor %}</select></label>{% if sql_selected %}<label><input type="checkbox" name="differences" value="1"{% if differences_only %} checked{% endif %}> 僅顯示已確認數量差異</label>{% endif %}<button type="submit">查詢</button></form>
{% if differences_only and not sql_observed %}<p class="notice">SQL 副本不存在，不能確認逐類別差異。</p>{% endif %}
<p>共 {{ total }} 個類別</p>
<div class="scroll"><table><thead><tr><th>類別</th><th>證據列數</th><th>不同來源鍵</th><th>缺來源鍵列數</th>{% if sql_selected %}<th>SQL 列數</th><th>差異（SQL − 證據）</th>{% endif %}</tr></thead><tbody>
{% for row in rows %}<tr><td class="label">{{ row.label }}</td><td>{{ row.rows }}</td><td>{{ row.source_key_count }}</td><td>{{ row.missing }}</td>{% if sql_selected %}<td>{{ display(row.stored) }}</td><td>{{ display(row.delta) }}</td>{% endif %}</tr>{% else %}<tr><td colspan="{{ 6 if sql_selected else 4 }}">無此頁資料</td></tr>{% endfor %}</tbody></table></div>
<nav>{% if previous is not none %}<a href="{{ url_for('dataset_counts',stage=stage,offset=previous,differences=1 if differences_only else none) }}">上一頁</a>{% endif %}<span>起始位置 {{ offset }} / {{ total }}</span>{% if next_offset is not none %}<a href="{{ url_for('dataset_counts',stage=stage,offset=next_offset,differences=1 if differences_only else none) }}">下一頁</a>{% endif %}</nav>
</body></html>"""


LINEAGE_PAGE = """<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>文件來源與資料集診斷</title><style>
body{font:16px system-ui,sans-serif;margin:20px auto;padding:0 16px;max-width:1380px;color:#172335}
table{border-collapse:collapse;width:100%}th,td{padding:8px;border-bottom:1px solid #d9e0e8;text-align:left;vertical-align:top}
td{overflow-wrap:anywhere}th[scope=row]{white-space:pre-wrap;overflow-wrap:anywhere}
.scroll{overflow-x:auto}.scroll table{min-width:980px}
.notice{background:#edf2f7;padding:12px}nav{display:flex;gap:16px;margin-top:12px}small{display:block;color:#42566c}
</style></head><body>
<p><a href="{{ url_for('dataset_counts') }}">返回資料集統計與核對</a></p>
<h1>文件來源與資料集診斷</h1>
{% if lineage is none %}<p>此版證據未擷取文件來源與切片關係，原始文件數及資料集獨立性未驗證。</p>
{% else %}
<p class="notice">文件以本機 TXT／AI2 讀入、清理前的完整文字辨識。不同檔名若讀得相同全文，合計為一份。
顯示的是這次 Stage 1 可追溯的內容；文件的外部出處、資料集獨立性與模型實際入訓仍未驗證。</p>
<h2>各資料集的來源覆蓋</h2>
<table><thead><tr><th>集合</th><th>Stage 1 輸出樣本</th><th>可追溯文件</th><th>文件未驗證的樣本</th><th>SQL 副本</th></tr></thead><tbody>
{% for row in lineage.splits %}<tr><th scope="row">{{ row.name }}</th><td>{{ row.rows }}</td>
<td>{{ '未驗證' if row.unverified_rows and not row.documents else row.documents }}</td>
<td>{{ row.unverified_rows }}</td><td>{{ row.copy_status }}</td></tr>{% endfor %}</tbody></table>
<h2>跨集合重疊</h2>
<p>重疊表示同一份全文的衍生樣本出現在兩個集合，可用來定位評估資料外洩風險。零筆已觀測重疊時，改寫、截斷或來源未驗證的樣本仍可能重疊。</p>
<table><thead><tr><th>集合配對</th><th>已觀測重疊文件</th></tr></thead><tbody>
{% for row in lineage.overlaps %}<tr><th scope="row">{{ names[row.left] }} / {{ names[row.right] }}</th><td>{{ row.documents }}</td></tr>{% endfor %}
</tbody></table>
<h2>來源讀取</h2>
<p>以下是讀取工作次數。同一檔案可能有多次讀取；CZJ、Elasticsearch 和既有切片的原始文件身分未驗證。</p>
<ul>{% for kind, label in sources.items() %}<li>{{ label }} {{ lineage.source_reads[kind] }}</li>{% endfor %}</ul>
<h2>逐類別文件與樣本</h2>
<p>讀入文件及切片依讀取時的預定類別統計，包含未留下樣本的文件。切片數在最短長度篩選和取樣上限之前計算，既有切片資料表的原始切片總數未知。後續樣本依實際輸出類別統計，規則可能改標。</p>
<p>若 Train 有許多樣本集中在同一份文件，請查看增廣前後的比例變化。比例以該類別在 Train 的全部樣本為分母，僅計可追溯到同一文件的樣本。</p>
<div class="scroll"><table><thead><tr><th>類別</th><th>讀入文件與切片</th><th>樣本去重與增廣</th>
<th scope="col">Train</th><th scope="col">Dev</th><th scope="col">Test</th><th>Train 單一文件最高占比</th><th>已觀測跨集合重疊</th></tr></thead><tbody>
{% for row in rows %}<tr><th scope="row">{{ row.label }}</th>
<td>{% if row.reader %}{{ '未驗證' if row.reader.unverified_reads and not row.reader.documents else row.reader.documents }} 份文件
<br>{{ row.reader.segments }} 個已觀測切片{% if row.reader.unverified_reads %}<small>{{ row.reader.unverified_reads }} 次讀取的原始文件未驗證</small>{% endif %}
{% else %}未取得此類別的讀入文件或切片觀測{% endif %}</td>
<td>讀取器輸出 {{ row.emitted }}<br>載入去重移除 {{ row.loader_removed }}<br>分割前去重移除 {{ row.split_removed }}<br>全來源去重後 {{ row.deduplicated }}<br>Train 增廣 +{{ row.augmented }}</td>
{% for split in row.splits %}<td>{{ split.rows }} 筆樣本
{% if split.rows %}<small>{% if split.documents %}{{ split.documents }} 份可追溯文件{% endif %}
{% if split.unverified_rows %}{{ split.unverified_rows }} 筆文件未驗證{% endif %}</small>{% endif %}</td>{% endfor %}
<td>{% if row.concentration %}{{ row.concentration[0] }} → {{ row.concentration[1] }}{% else %}無可追溯的 Train 樣本{% endif %}</td>
<td>{% for overlap in row.overlaps %}{{ names[overlap.left] }} / {{ names[overlap.right] }} {{ overlap.documents }} 份<br>{% else %}未觀測到{% endfor %}</td></tr>
{% else %}<tr><td colspan="8">無此頁資料</td></tr>{% endfor %}</tbody></table></div>
<nav>{% if previous is not none %}<a href="{{ url_for('dataset_lineage',offset=previous) }}">上一頁</a>{% endif %}
<span>共 {{ total }} 個類別</span>{% if next_offset is not none %}<a href="{{ url_for('dataset_lineage',offset=next_offset) }}">下一頁</a>{% endif %}</nav>
{% endif %}</body></html>"""


def _lineage_view(lineage, pages, report):
    observations = lineage["observations"]
    counts = {stage: {row["label"]: row["rows"] for row in rows} for stage, rows in pages.items()}
    documents = {
        stage: {row["label"]: row for row in observations[stage]["per_label"]}
        for stage in (*SPLIT_STAGES, "train_source")
    }
    reader = {row["label"]: row for row in lineage["reader_per_label"]}
    overlaps = {}
    for pair in lineage["overlaps"]:
        for row in pair["per_label"]:
            overlaps.setdefault(row["label"], []).append({
                "left": pair["left"], "right": pair["right"], "documents": row["documents"],
            })
    labels = set(reader)
    for stage in SPLIT_STAGES:
        labels.update(documents[stage])

    copy_status = {"COUNT_MATCH": "數量一致", "COUNT_MISMATCH": "數量有差異",
                   "MISSING": "無副本", "ZERO_EXPECTED_ABSENT": "零樣本，無副本"}
    rows = []
    for label in sorted(labels, key=lambda label: (label not in overlaps, label)):
        planned = reader.get(label)
        emitted = planned["emitted_rows"] if planned else 0
        has_planned_read = planned and any(planned[key] for key in ("documents", "unverified_reads", "segments"))
        before = counts["regular_before_dedup"].get(label, 0)
        after = counts["regular_after_dedup"].get(label, 0)
        extra_test = counts["test_fixed"].get(label, 0) + counts["test_es"].get(label, 0)
        train_source = counts["train_source"].get(label, 0)
        train_total = counts["train_output"].get(label, 0)
        largest = documents["train_source"].get(label, {}).get("max_rows_from_document", 0)
        concentration = None
        if largest:
            final_largest = documents["train_output"][label]["max_rows_from_document"]
            concentration = (f"{largest / train_source:.1%}", f"{final_largest / train_total:.1%}")
        rows.append({
            "label": label, "reader": planned if has_planned_read else None,
            "emitted": emitted, "loader_removed": emitted - before - extra_test,
            "split_removed": before - after, "deduplicated": after + extra_test,
            "augmented": train_total - train_source, "concentration": concentration,
            "splits": [{"rows": counts[stage].get(label, 0), **documents[stage].get(label, {})}
                       for stage in SPLIT_STAGES],
            "overlaps": overlaps.get(label, ()),
        })
    return {
        "rows": tuple(rows), "source_reads": lineage["source_reads"],
        "overlaps": [{key: pair[key] for key in ("left", "right", "documents")} for pair in lineage["overlaps"]],
        "splits": [{"name": SPLIT_NAMES[stage], "rows": row["declared_rows"],
                    "copy_status": copy_status[row["status"]],
                    "documents": observations[stage]["documents"],
                    "unverified_rows": observations[stage]["unverified_rows"]}
                   for stage, row in zip(SPLIT_STAGES, report["splits"])],
    }


def load_view(directory, evidence_path):
    """Validate once at startup; retain only bounded aggregate data."""
    receipt = read_dataset_count_evidence(evidence_path)
    report = reconcile_dataset_count_copy(directory, evidence_path)
    if receipt["receipt_sha256"] != report["receipt_sha256"]:
        raise ValueError("dataset evidence changed between read and reconciliation")
    sql = dict(zip(("train_output", "dev", "test_output"), report["splits"]))
    pages = {}
    difference_pages = {}
    for stage, _ in OBSERVATIONS:
        declared = {r["label"]: r for r in receipt["observations"][stage]["per_label"]}
        comparison = sql.get(stage)
        differences = {r["label"]: r for r in comparison["differences"]} if comparison else {}
        rows = []
        for label in sorted(declared.keys() | differences.keys()):
            row = declared.get(label)
            count = row["rows"] if row else 0
            stored = None
            if comparison and comparison["stored_rows"] is not None:
                stored = differences[label]["stored"] if label in differences else count
            rows.append({"label": label, "rows": count,
                         "source_key_count": row["distinct_source_keys"] if row else 0,
                         "missing": row["rows_missing_source_key"] if row else 0,
                         "stored": stored, "delta": stored - count if stored is not None else None})
        pages[stage] = tuple(rows)
        if comparison is not None:
            difference_pages[stage] = tuple(row for row in rows
                                            if row["delta"] is not None and row["delta"] != 0)
        # The overview only needs aggregate observations, not a second copy
        # of every per-label row or augmentation record retained in memory.
        receipt["observations"][stage].pop("per_label")
    receipt.pop("augmentation_per_label")
    if "lineage" in receipt:
        receipt["lineage"] = _lineage_view(receipt["lineage"], pages, report)
    return receipt, report, pages, difference_pages


def load_content_view(directory, evidence_path, baseline_path):
    """Cache count and content views from the same quiescent offline inputs.

    Compare file states across BOTH operations, rather than showing a count
    view from a different observed copy than the content comparison. The
    cooperative offline-copy boundary is not hostile filesystem isolation.
    """
    root, evidence, baseline = Path(directory), Path(evidence_path), Path(baseline_path)

    def states():
        return (_states(root), _regular_copy_state(evidence), _regular_copy_state(baseline))

    try:
        before = states()
        view = load_view(root, evidence)
        content = compare_content_baseline(root, evidence, baseline)
        receipt, report, _, _ = view
        if (states() != before
                or receipt["receipt_sha256"] != content["count_receipt_sha256"]
                or len(report["splits"]) != len(content["splits"])):
            raise ValueError("inconsistent dataset views")
        for count, row in zip(report["splits"], content["splits"]):
            if (count["split"], count["status"], count["declared_rows"], count["stored_rows"]) != (
                    row["split"], row["count_status"], row["declared_rows"], row["stored_rows"]):
                raise ValueError("inconsistent dataset split views")
        return view, content
    except (ValueError, OSError, sqlite3.Error, RuntimeError, UnicodeError):
        raise ValueError("offline dataset content view validation failed") from None


def matched_stage1_support(dataset_view, content):
    """Prepare counts only from matching, producer-captured Stage 1 files."""
    if content is None or content["baseline_scope"] != PRODUCER_SCOPE:
        return None
    lineage = dataset_view[0].get("lineage")
    statuses = {item["split"]: item for item in content["splits"]}
    if (lineage is None or statuses["test"]["content_status"] != "ORDERED_CONTENT_MATCH"
            or any(row["content_status"] not in ("ORDERED_CONTENT_MATCH", "BOTH_ZERO_EXPECTED_ABSENT")
                   or row["count_status"] not in ("COUNT_MATCH", "ZERO_EXPECTED_ABSENT")
                   for row in statuses.values())):
        return None
    rows, training_counts = {}, {}
    for row in lineage["rows"]:
        label = row["label"]
        train = row["splits"][0]
        documents = train.get("documents", 0) if not train.get("unverified_rows") else None
        fragments = train["rows"] - row["augmented"]
        training_counts[label] = {"documents": documents, "fragments": fragments}
        rows[label] = {
            "reader": row["reader"], "train_documents": train.get("documents", 0),
            "unknown_train_rows": train.get("unverified_rows", 0), "train_fragments": fragments,
            "train_rows": train["rows"], "augmented": row["augmented"], "overlaps": row["overlaps"],
            "concentration": train.get("max_rows_from_document", 0) / train["rows"] if train["rows"] else None,
        }
    return {"test_sha256": statuses["test"]["sha256"], "training_counts": training_counts, "rows": rows,
            "count_receipt_sha256": content["count_receipt_sha256"],
            "content_receipt_sha256": content["content_receipt_sha256"]}


def joint_label_rows(metrics, lineage_rows):
    combined = []
    for metric in metrics:
        lineage = lineage_rows.get(metric["label"])
        flags = []
        if lineage:
            docs = metric["training_counts"]["documents"]
            if docs is not None and 0 < docs <= 5 and lineage["augmented"] > lineage["train_fragments"]:
                flags.append("可追溯文件少，增廣多於原有 Train 切片")
            if lineage["concentration"] is not None and lineage["concentration"] >= .5:
                flags.append("至少一半 Train 樣本集中於單一文件")
            if lineage["overlaps"]:
                flags.append("觀測到跨集合文件重疊")
            if (docs is not None and docs >= 20 and metric["support"] >= 10
                    and metric["f1"] is not None and metric["f1"] < .5):
                flags.append("可追溯 Train 文件達 20 份，F1 低於 50%")
        combined.append(dict(metric, lineage=lineage, flags=flags))
    return combined
