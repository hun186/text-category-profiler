"""Local, read-only training dashboard over one explicit offline snapshot.

No scheduler, file browser, live status, model execution, network deployment
or source refresh. A local development server is not an authenticated service.
"""
import argparse
import ipaddress
import re

from BertScript.evaluation_snapshot import MODEL_TYPES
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


def create_app(snapshot_path):
    """Validate the explicit snapshot before exposing any route."""
    from flask import Flask, abort, render_template_string, request

    catalog = TrainingCatalogSnapshot.open(snapshot_path)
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
            display=_display, detail=None)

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
            detail=detail, statuses=STATUSES, display=_display)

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
    args = parser.parse_args(argv)
    if args.command == "build":
        print(create_training_catalog_snapshot(args.source, args.destination))
        return
    if not 1024 <= args.port <= 65535:
        parser.error("port must be 1024..65535")
    create_app(args.snapshot).run(host="127.0.0.1", port=args.port,
                                 debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
