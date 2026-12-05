"""Unserved integrated review workbench for a trusted, access-controlled host.

Browser memory holds unverified claims only, never source bytes or candidate
bytes. Every request revalidates claims against fixed server-side inputs.
Manual browser download/import of unverified draft bytes only. No server file
storage, authentication, concurrency lock, launch or taxonomy writeback.
"""
import base64
import binascii

from scripts import bl002_review_draft_preview as draft_wire
from scripts import bl002_review_decision_preview as decision
from scripts import bl002_review_detail_preview as detail
from scripts import bl002_multi_claim_preview as multi
from scripts import bl002_item_review_gui_preview as item_gui
from scripts import bl002_review_panel_preview as summary
from scripts import bl002_snapshot_wire_preview as wire

PREFIX = "bl002-workbench-"
SEARCH_LIMIT = 100
QUERY_LIMIT = 200
REMOVE = "REMOVE"
DRAFT_FILENAME = "bl002-review-draft.json"
MAX_UPLOAD_HEADER = 128


def decode_draft_upload(contents):
    """Decode a bounded browser data URL without trusting MIME or filename."""
    limit = 4 * ((draft_wire.MAX_DRAFT_BYTES + 2) // 3)
    if type(contents) is not str or len(contents) > limit + MAX_UPLOAD_HEADER + 1:
        raise wire.SnapshotWireError("invalid or oversized draft upload")
    header, sep, payload = contents.partition(",")
    if (not sep or len(header) > MAX_UPLOAD_HEADER or not header.startswith("data:")
            or not header.endswith(";base64") or not payload or len(payload) > limit):
        raise wire.SnapshotWireError("invalid draft data URL")
    try:
        raw = base64.b64decode(payload, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise wire.SnapshotWireError("invalid draft base64") from exc
    if not 1 <= len(raw) <= draft_wire.MAX_DRAFT_BYTES:
        raise wire.SnapshotWireError("draft byte budget exceeded")
    return raw


def search_items(packet, query, status, claims):
    """Bound results but retain the true matching count."""
    if (type(query) is not str or len(query) > QUERY_LIMIT
            or status not in ("ALL", "MISSING", "DEFER", "RESOLVED")):
        raise wire.SnapshotWireError("invalid search")
    actions = {c["ItemId"]: c["Action"] for c in claims["Decisions"]}
    found = []
    for item in packet["Items"]:
        action = actions.get(item["ItemId"])
        state = "MISSING" if action is None else ("DEFER" if action == "DEFER" else "RESOLVED")
        key = item["DisplayKey"]
        label = " → ".join(key) if isinstance(key, tuple) else key
        if status != "ALL" and state != status:
            continue
        if query.casefold() not in label.casefold():
            continue
        found.append({"label": f"{item['Kind']} | {label} | {summary.QUEUE_NAMES[item['Queue']]} | "
                               + (item_gui.ACTION_LABELS[action] if action else "待審"),
                      "value": item["ItemId"]})
    return found[:SEARCH_LIMIT], len(found)


def create_workbench_app(**inputs):
    """Build an isolated Dash app; no server is started by this factory."""
    packet = decision.build_decision_packet(**inputs)
    start = multi.start_review(**inputs)
    from dash import Dash, Input, Output, State, ctx, dcc, html, no_update

    def cid(name):
        return PREFIX + name

    def progress_text(progress):
        return (f"已完成 {progress['ResolvedCount']} / {progress['ItemCount']}；"
                f"保留 {progress['KeepLocalCount']}；採用 {progress['TakeExternalCount']}；"
                f"暫緩 {progress['DeferredCount']}；尚未審核 {progress['MissingCount']}")

    def store(progress):
        return {"Claims": progress["Claims"], "ClaimsId": progress["ClaimsId"]}

    def validated(data):
        if type(data) is not dict or set(data) != {"Claims", "ClaimsId"}:
            raise wire.SnapshotWireError("invalid draft state")
        progress = multi.review_progress(claims=data["Claims"], **inputs)
        if data["ClaimsId"] != progress["ClaimsId"]:
            raise wire.SnapshotWireError("draft digest mismatch")
        return progress

    def render_candidate(result):
        status = result["Status"]
        parts = [html.P("候選預覽狀態：" + status),
                 html.P("決策內容識別：" + result["ClaimsId"])]
        value = result["Candidate"]
        if value is not None:
            parts.extend([html.P("候選版本：" + value["VersionId"]),
                          html.P(f"TopicTree：{value['TreeBytesCount']} bytes；"
                                 f"ClassTable：{value['ClassBytesCount']} bytes"),
                          html.P("與主系統版本相同" if value["EqualsLocalVersion"]
                                 else "與主系統版本不同")])
        for key in ("CommentDiagnostics", "StructuralDiagnostics"):
            if key in result:
                import json
                parts.append(html.Details([
                    html.Summary(key),
                    html.Pre(json.dumps(result[key], ensure_ascii=False, indent=2),
                             style={"whiteSpace": "pre-wrap", "overflowWrap": "anywhere"})]))
        parts.append(html.P("僅供預覽；未核准合併、未執行正式載入。"))
        return html.Section(parts)

    options, total = search_items(packet, "", "ALL", start["Claims"])
    app = Dash(__name__, title="智慧整合載入 — 多筆審核")
    # Bound HTTP body before Dash decodes browser JSON; accommodates a full
    # bounded base64 draft and a separate bounded current claims snapshot.
    app.server.config["MAX_CONTENT_LENGTH"] = 8_000_000
    app.layout = html.Main([
        html.H2("智慧整合載入 — 多筆審核工作台"),
        html.P("決策僅保留於本頁記憶體，重新整理會清除；請手動下載草稿備份，不構成正式核准。"),
        html.P("比較基準尚未證實為共同歷史版本。"),
        dcc.Store(id=cid("draft"), storage_type="memory", data=store(start)),
        html.P(progress_text(start), id=cid("progress")),
        html.Section([
            html.H3("審核草稿備份與恢復"),
            html.Button("下載目前審核草稿", id=cid("export"), n_clicks=0),
            dcc.Download(id=cid("download")),
            html.Div("", id=cid("export-message"), role="status"),
            dcc.Upload(id=cid("upload"), children=html.Button("選擇草稿 JSON"),
                       multiple=False, max_size=draft_wire.MAX_DRAFT_BYTES,
                       accept=".json,application/json"),
            html.Div("尚未選擇草稿。", id=cid("upload-status"), role="status"),
            html.P("僅選擇檔案不會修改決策；確認匯入將取代本頁草稿。"),
            html.Button("驗證匯入並取代本頁草稿", id=cid("restore"), n_clicks=0),
        ]),
        dcc.Input(id=cid("query"), type="text", value="", maxLength=QUERY_LIMIT,
                  placeholder="搜尋分類鍵值", debounce=True),
        dcc.Dropdown(id=cid("filter"), value="ALL", clearable=False, options=[
            {"label": name, "value": value} for value, name in
            (("ALL", "全部"), ("MISSING", "待審"), ("DEFER", "暫緩"),
             ("RESOLVED", "已完成"))]),
        html.P(f"符合 {total} 項；顯示 {len(options)} 項", id=cid("count")),
        dcc.Dropdown(id=cid("item"), options=options, value=None,
                     placeholder="選擇審核項目"),
        html.Div("尚未選擇項目。", id=cid("detail")),
        dcc.RadioItems(id=cid("choice"), options=[], value=None),
        html.Button("記錄或撤回本筆決策", id=cid("edit"), n_clicks=0),
        html.Button("產生整合候選資料預覽", id=cid("preview"), n_clicks=0,
                    disabled=not start["CandidatePreviewEligible"]),
        html.Div("尚未產生候選預覽。", id=cid("candidate")),
        html.Div("", id=cid("message"), role="status"),
    ])

    @app.callback(Output(cid("item"), "options"), Output(cid("count"), "children"),
                  Input(cid("query"), "value"), Input(cid("filter"), "value"),
                  Input(cid("draft"), "data"))
    def find(query, status, data):
        try:
            progress = validated(data)
            found, count = search_items(packet, query, status, progress["Claims"])
            return found, f"符合 {count} 項；顯示 {len(found)} 項"
        except wire.SnapshotWireError:
            return [], "搜尋或決策狀態驗證失敗。"

    @app.callback(Output(cid("detail"), "children"), Output(cid("choice"), "options"),
                  Output(cid("choice"), "value"),
                  Input(cid("item"), "value"), Input(cid("draft"), "data"))
    def show(item_id, data):
        if item_id is None:
            return "尚未選擇項目。", [], None
        try:
            progress = validated(data)
            prefix = item_id + ":" + progress["ClaimsId"] + ":" if wire.valid_id(item_id) else ""
            model = detail.inspect_review_item(packet_id=packet["PacketId"],
                                               item_id=item_id, **inputs)
            return item_gui.build_detail_component(model), [
                {"label": item_gui.ACTION_LABELS[action], "value": prefix + action}
                for action in model["AllowedActions"]] + [
                {"label": "撤回已記錄決策", "value": prefix + REMOVE}], None
        except wire.SnapshotWireError:
            return "項目驗證失敗。", [], None

    @app.callback(Output(cid("upload-status"), "children"),
                  Input(cid("upload"), "contents"))
    def upload_status(contents):
        if contents is None:
            return "尚未選擇草稿。"
        try:
            raw = decode_draft_upload(contents)
        except wire.SnapshotWireError:
            return "草稿檔案格式或大小不符。"
        return f"已選擇草稿（{len(raw)} bytes）；尚未匯入或修改任何決策。"

    @app.callback(Output(cid("download"), "data"), Output(cid("export-message"), "children"),
                  Input(cid("export"), "n_clicks"), State(cid("draft"), "data"),
                  prevent_initial_call=True)
    def export(n_clicks, data):
        if (type(n_clicks) is not int or n_clicks < 1
                or set(ctx.triggered_prop_ids) != {cid("export") + ".n_clicks"}):
            return no_update, "未下載草稿。"
        try:
            progress = validated(data)
            raw = draft_wire.export_draft(claims=progress["Claims"],
                expected_claims_id=progress["ClaimsId"], **inputs)
            return {"content": raw.decode("ascii"), "filename": DRAFT_FILENAME,
                    "type": "application/json", "base64": False}, "草稿已產生，請確認瀏覽器下載。"
        except wire.SnapshotWireError:
            return no_update, "草稿驗證失敗，未產生下載。"

    @app.callback(Output(cid("draft"), "data"), Output(cid("progress"), "children"),
                  Output(cid("preview"), "disabled"), Output(cid("candidate"), "children"),
                  Output(cid("message"), "children"),
                  Input(cid("edit"), "n_clicks"), Input(cid("preview"), "n_clicks"),
                  Input(cid("restore"), "n_clicks"),
                  State(cid("item"), "value"), State(cid("choice"), "value"),
                  State(cid("draft"), "data"), State(cid("upload"), "contents"),
                  prevent_initial_call=True)
    def operate(edit_count, preview_count, restore_count, item_id, action, data, upload):
        try:
            progress = validated(data)
        except wire.SnapshotWireError:
            return no_update, "決策狀態驗證失敗。", True, "候選預覽無效。", "請重新整理頁面。"
        cleared = "尚未產生候選預覽。"
        trigger = ctx.triggered_id
        try:
            if (trigger == cid("restore") and set(ctx.triggered_prop_ids) == {cid("restore") + ".n_clicks"}
                    and type(restore_count) is int and restore_count > 0):
                try:
                    restored = draft_wire.restore_draft(decode_draft_upload(upload), **inputs)
                except wire.SnapshotWireError:
                    return no_update, progress_text(progress), not progress["CandidatePreviewEligible"], cleared, "草稿匯入驗證失敗；保留本頁決策。"
                updated = restored["Progress"]
                return store(updated), progress_text(updated), not updated["CandidatePreviewEligible"], cleared, "草稿已恢復；候選資料須重新驗證。"
            if (trigger == cid("edit") and set(ctx.triggered_prop_ids) == {cid("edit") + ".n_clicks"}
                    and type(edit_count) is int and edit_count > 0):
                prefix = item_id + ":" + progress["ClaimsId"] + ":" if wire.valid_id(item_id) else ""
                if (not prefix or type(action) is not str
                        or not action.startswith(prefix)
                        or action[len(prefix):] not in (*decision.ACTIONS, REMOVE)):
                    raise wire.SnapshotWireError("explicit item and draft-bound choice required")
                action = action[len(prefix):]
                updated = multi.edit_claim(claims=progress["Claims"],
                    expected_claims_id=progress["ClaimsId"], item_id=item_id,
                    action=None if action == REMOVE else action, **inputs)
                return store(updated), progress_text(updated), not updated["CandidatePreviewEligible"], cleared, "本頁決策已更新。"
            if (trigger == cid("preview") and set(ctx.triggered_prop_ids) == {cid("preview") + ".n_clicks"}
                    and type(preview_count) is int and preview_count > 0):
                result = multi.preview_review_candidate(claims=progress["Claims"],
                    expected_claims_id=progress["ClaimsId"], **inputs)
                return no_update, progress_text(progress), not progress["CandidatePreviewEligible"], render_candidate(result), "候選預覽已重新驗證。"
            return no_update, progress_text(progress), not progress["CandidatePreviewEligible"], cleared, "未執行操作。"
        except wire.SnapshotWireError:
            return no_update, progress_text(progress), not progress["CandidatePreviewEligible"], cleared, "操作驗證失敗；未更新決策。"

    return app
