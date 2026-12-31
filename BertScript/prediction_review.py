"""Bounded dashboard drill-down over an explicitly verified evaluation copy."""

from contextlib import closing
import hashlib
import sqlite3

from BertScript.evaluation_dataset_inventory import _copy_state, _readonly_uri

PAGE = 25
MODES = {"all": "全部", "incorrect": "誤判", "correct": "正確", "unlabeled": "未標註",
         "out_of_space": "模型標籤外", "tp": "TP", "fp": "FP", "fn": "FN"}
SORTS = {"position": "輸入位置", "tokens": "原始 Token 由多到少", "score": "預測分數由高到低"}


def review_page(evidence, mode, truth, predicted, offset, *, stratum, order, position):
    labels = set(evidence["report"]["model_labels"])
    strata = {group["key"]: set(group["labels"])
              for group in evidence["report"]["training_strata"]["strata"] if group["label_count"]}
    if mode not in MODES or (truth and truth not in labels) or (predicted and predicted not in labels):
        raise ValueError("invalid evaluation review filter")
    if (mode in ("tp", "fn") and not truth) or (mode == "fp" and not predicted):
        raise ValueError("review filter requires an exact model label")
    if order not in SORTS or (stratum and stratum not in strata):
        raise ValueError("invalid evaluation review order or stratum")
    outcome = {"tp": "correct", "fp": "incorrect", "fn": "incorrect"}.get(mode, mode)
    matches = [row for row in evidence["review_rows"]
               if (outcome == "all" or row["outcome"] == outcome)
               and (not truth or row["truth"] == truth)
               and (not predicted or row["prediction"] == predicted)
               and (not stratum or row["truth"] in strata[stratum])
               and (position is None or row["position"] == position)]
    if order == "tokens":
        matches.sort(key=lambda row: -(row["tokens"]["before"] if row["tokens"] is not None else -1))
    if order == "score":
        matches.sort(key=lambda row: -row["scores"][0]["score"])
    return len(matches), matches[offset:offset + PAGE], strata


def read_review_text(state, row):
    """Read one observed input with byte, identity and source state checks."""
    path = state[0]
    try:
        if _copy_state(path) != state:
            raise ValueError("review database changed")
        with closing(sqlite3.connect(_readonly_uri(path), uri=True, timeout=1)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            stored = db.execute(
                """SELECT OutLabel, CASE WHEN typeof(text)='text'
                   AND length(CAST(text AS BLOB)) <= ? THEN text END
                   FROM sampleSrc WHERE rowid=?""",
                (512 * 1024, row["sqlite_rowid"])).fetchone()
        if (stored is None or stored[0] != row["truth"] or not isinstance(stored[1], str)
                or _copy_state(path) != state):
            raise ValueError("review input changed")
        encoded = stored[1].encode("utf-8")
        if len(encoded) > 256 * 1024 or hashlib.sha256(encoded).hexdigest() != row["input_sha256"]:
            raise ValueError("review input digest mismatch")
    except (OSError, sqlite3.Error, UnicodeError):
        raise ValueError("review text unavailable") from None
    return stored[1]


STYLE = """<style>body{font:16px system-ui,sans-serif;margin:20px auto;padding:0 16px;max-width:1080px;color:#172335}
table{border-collapse:collapse;width:100%}th,td{padding:8px;text-align:left;border-bottom:1px solid #d9e0e8}
.scroll{overflow-x:auto}pre,code{white-space:pre-wrap;overflow-wrap:anywhere}nav{display:flex;gap:16px;margin-top:12px}</style>"""
REVIEW_PAGE = """<!doctype html><html lang="zh-Hant"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>逐筆預測覆核</title>""" + STYLE + """
<h1>逐筆預測覆核</h1>
<p><a href="{{ url_for('evaluation', run=run) }}">返回本次評估</a> ｜ {{ split|upper }} / <code>{{ run }}</code></p>
<form method="get" action="{{ url_for('prediction_review') }}">
<input type="hidden" name="run" value="{{ run }}"><label>結果 <select name="mode">
{% for value,label in modes.items() %}<option value="{{ value }}"{% if mode==value %} selected{% endif %}>{{ label }}</option>{% endfor %}
</select></label>
{% for field,heading,selected in [('truth','真值',truth),('predicted','預測',predicted)] %}
<label>{{ heading }} <select name="{{ field }}"><option value="">全部</option>
{% for label in labels %}<option{% if label==selected %} selected{% endif %}>{{ label }}</option>{% endfor %}
</select></label>{% endfor %}
{% if strata %}<label>真值類別的 Train 文件數 <select name="stratum"><option value="">全部</option>
{% for key in strata %}<option value="{{ key }}"{% if stratum==key %} selected{% endif %}>{{ '未驗證' if key=='unknown' else ('0' if key=='zero' else key) }}</option>{% endfor %}
</select></label>{% endif %}
<label>排序 <select name="order">{% for key, label in sorts.items() %}<option value="{{ key }}"{% if order==key %} selected{% endif %}>{{ label }}</option>{% endfor %}</select></label>
<label>搜尋輸入位置 <input name="position" inputmode="numeric" size="6" value="{{ position }}"></label>
<button>篩選</button><a href="{{ url_for('prediction_review',run=run,mode='all') }}">清除</a>
</form>
<p>符合 {{ total }} 筆</p>
<div class="scroll"><table><thead><tr><th>輸入位置</th><th>真值</th><th>預測</th><th>結果</th><th>截斷</th></tr></thead><tbody>
{% for row in rows %}<tr><td><a href="{{ url_for('prediction_review_detail',run=run,position=row.position) }}">{{ row.position + 1 }}</a></td>
<td>{{ row.truth if row.truth is not none else '未標註' }}</td><td>{{ row.prediction }}</td><td>{{ modes[row.outcome] }}</td>
<td>{% if row.tokens %}{{ row.tokens.before }} → {{ row.tokens.after }}{% else %}未觀測{% endif %}</td></tr>
{% else %}<tr><td colspan="5">沒有符合的輸入</td></tr>{% endfor %}
</tbody></table></div>
<nav>{% if previous is not none %}<a href="{{ url_for('prediction_review',offset=previous,**filters) }}">上一頁</a>{% endif %}
{% if next_offset is not none %}<a href="{{ url_for('prediction_review',offset=next_offset,**filters) }}">下一頁</a>{% endif %}</nav>
</html>"""

DETAIL_PAGE = """<!doctype html><html lang="zh-Hant"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>預測明細</title>""" + STYLE + """
<h1>預測明細</h1><p><a href="{{ url_for('prediction_review',run=run,mode='all') }}">返回樣本清單</a></p>
<p>{{ split|upper }} ｜ 輸入 {{ row.position + 1 }} ｜ Run ID <code>{{ run }}</code></p>
<p>真值 {{ row.truth if row.truth is not none else '未標註' }} ｜ 預測 {{ row.prediction }} ｜ {{ outcome }}</p>
{% if manifest %}<p>觀測模型 {{ manifest.model_type }} / {{ manifest.checkpoint }} ｜ 標籤清單指紋 <code>{{ manifest.ordered_labels_sha256 }}</code></p>{% endif %}
<p>評估資料指紋 <code>{{ population }}</code><br>輸入文本指紋 <code>{{ row.input_sha256 }}</code></p>
<p>Tokenizer 長度{% if row.tokens %} {{ row.tokens.before }} → {{ row.tokens.after }}{% else %} 未觀測{% endif %} ｜ 推論長度上限 {{ max_length }}</p>
<h2>模型輸出的候選分數</h2>
<ul>{% for score in row.scores %}<li>{{ score.label }} {{ '%.5f'|format(score.score) }}</li>{% endfor %}</ul>
<p>{% if margin is not none %}前兩名差距 {{ '%.5f'|format(margin) }}。{% endif %}此處顯示未校準的 pipeline 分數。</p>
{% if comparisons %}<h2>同一輸入的其他預測</h2><ul>{% for other in comparisons %}
<li><a href="{{ url_for('prediction_review_detail',run=other.run,position=row.position) }}">{{ other.checkpoint }} / {{ other.run }}</a> ｜ {{ other.prediction }}{% if other.tokens %} ｜ {{ other.tokens.before }} → {{ other.tokens.after }} Token{% endif %}</li>
{% endfor %}</ul>{% endif %}
<h2>驗證副本的 tokenizer 前文本</h2>
{% if text is not none %}<pre>{{ text }}</pre>{% else %}<p>文字檢視未啟用。</p>{% endif %}
</html>"""
