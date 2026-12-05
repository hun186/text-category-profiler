"""Unserved, single-item Dash review application for a trusted local host.

All source bytes, packet and item identities are server-side parameters.
Only the explicit choice is browser input. No session ledger, authentication,
file acquisition, server launch, candidate construction or writeback.
"""
from scripts import bl002_review_detail_preview as detail
from scripts import bl002_review_panel_preview as summary
from scripts import bl002_snapshot_wire_preview as wire

CHOICE_ID = "bl002-item-choice"
CHECK_ID = "bl002-item-check"
RESULT_ID = "bl002-item-result"
ACTION_LABELS = {"KEEP_LOCAL": "保留主系統資料（包括不存在）",
                 "TAKE_EXTERNAL": "採用外部資料列",
                 "DEFER": "暫緩決定"}


def build_detail_component(model):
    """Render server-built detail, not browser claims; text is never HTML."""
    from dash import html

    def key_label(value):
        return " → ".join(value) if isinstance(value, tuple) else value

    roles = []
    if model["RoleDetails"] is None:
        roles.append(html.P("鍵值已截斷，無法顯示完整明細。"))
    else:
        for role in detail.ROLES:
            data = model["RoleDetails"][role]
            rows = data["Rows"]
            roles.append(html.Section([
                html.H4(summary.ROLE_NAMES[role]),
                html.P(f"實際資料列：{data['RowCount']}"),
                html.P("資料不存在" if not data["Present"] else
                       ("部分內容已截斷" if data["Truncated"] else "完整資料列")),
                html.Table([
                    html.Thead(html.Tr([html.Th(col) for col in model["Columns"]])),
                    html.Tbody([html.Tr([html.Td(value, style={
                        "whiteSpace": "pre-wrap", "overflowWrap": "anywhere"})
                        for value in row]) for row in rows]),
                ], style={"width": "100%"}) if rows else None,
            ]))
    return html.Section([
        html.H3("逐筆分類差異審核"),
        html.P(key_label(model["DisplayKey"])),
        html.P(summary.QUEUE_NAMES[model["Queue"]]),
        html.P("比較基準尚未證實為共同歷史版本。"),
        html.Details([html.Summary("固定版本及審核識別"),
                      html.P("審核包：" + model["PacketId"]),
                      html.P("項目：" + model["ItemId"]),
                      *[html.P(summary.ROLE_NAMES[role] + "：" +
                               model["PairVersionIds"][role]) for role in detail.ROLES]]),
        *roles,
        html.P("明細不完整，僅允許暫緩決定。" if not model["DetailsComplete"]
               else "此明細完整；整體圖譜仍須另行驗證。"),
    ])


def create_item_review_app(*, packet_id, item_id, **inputs):
    """Bind a single item to an independent app; no mutable shared state."""
    model = detail.inspect_review_item(packet_id=packet_id, item_id=item_id, **inputs)
    from dash import Dash, Input, Output, ctx, dcc, html

    app = Dash(__name__, title="智慧整合載入 — 逐筆審核")
    app.layout = html.Main([
        build_detail_component(model),
        dcc.RadioItems(id=CHOICE_ID, options=[
            {"label": ACTION_LABELS[action], "value": action}
            for action in model["AllowedActions"]], value=None),
        html.Button("驗證單筆決策（僅預覽）", id=CHECK_ID, n_clicks=0),
        html.Div("尚未驗證決策。", id=RESULT_ID, role="status"),
    ])

    @app.callback(Output(RESULT_ID, "children"),
                  Input(CHECK_ID, "n_clicks"), Input(CHOICE_ID, "value"),
                  prevent_initial_call=True)
    def verify_choice(n_clicks, action):
        # A changed choice clears a previous result; a click is required
        # to request a new preview. Neither is evidence of authorization.
        if (ctx.triggered_id != CHECK_ID or
                set(ctx.triggered_prop_ids) != {CHECK_ID + ".n_clicks"} or
                type(n_clicks) is not int or n_clicks < 1):
            return html.P("尚未驗證決策。")
        try:
            result = detail.validate_detail_choice(packet_id=packet_id,
                item_id=item_id, action=action, **inputs)
        except wire.SnapshotWireError:
            return html.P("決策驗證未通過；未保留舊結果。")
        verdict = result["DecisionValidation"]
        return html.Section([
            html.P("單筆決策預覽：" + ACTION_LABELS[result["Claim"]["Action"]]),
            html.P(f"其餘未提交項目：{verdict['Missing']['Count']}；"
                   f"暫緩項目：{verdict['Deferred']['Count']}"),
            html.P("未儲存決策、未核准合併、未執行正式載入。"),
        ])

    return app
