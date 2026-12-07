"""Explicit, isolated Dash review application factory for trusted local hosts.

Only caller-provided immutable bytes and independent pins are captured.
No upload, filesystem acquisition, runtime selection, server launch,
authorization or writeback. Host must control access before serving any
classification labels; this factory is not an authentication boundary.
"""
from scripts import bl002_review_panel_preview as panel
from scripts import bl002_snapshot_wire_preview as wire

ROLES = ("base", "local", "external")
OPEN_ID = "bl002-review-open"
RESULT_ID = "bl002-review-result"


def create_review_app(**inputs):
    """Return an unserved app; do not compute review until explicitly requested."""
    expected = {key for role in ROLES for key in
                (role + "_tree", role + "_class", "expected_" + role + "_id")}
    if set(inputs) != expected:
        raise wire.SnapshotWireError("explicit three-pair inputs required")
    for role in ROLES:
        for suffix in ("_tree", "_class"):
            raw = inputs[role + suffix]
            if type(raw) is not bytes or not 1 <= len(raw) <= wire.MAX_CSV_BYTES:
                raise wire.SnapshotWireError("invalid immutable payload or byte budget")
        if not wire.valid_id(inputs["expected_" + role + "_id"]):
            raise wire.SnapshotWireError("explicit version pin required")
    # The keyword dictionary is private to this invocation; all values
    # are immutable. Never use browser values as source bytes or pins.
    from dash import Dash, Input, Output, html

    app = Dash(__name__, title="智慧整合載入 — 唯讀預覽")
    app.layout = html.Main([
        html.H2("智慧整合載入"),
        html.P("僅供已明確指定的三方固定版本唯讀審核，未啟用正式載入。"),
        html.Button("產生唯讀差異報告", id=OPEN_ID, n_clicks=0),
        html.Div("尚未產生報告。", id=RESULT_ID, role="status"),
    ])

    @app.callback(Output(RESULT_ID, "children"), Input(OPEN_ID, "n_clicks"),
                  prevent_initial_call=True)
    def show_review(n_clicks):
        if type(n_clicks) is not int or n_clicks < 1:
            return html.P("尚未產生報告。")
        try:
            return panel.build_review_panel(**inputs)
        except wire.SnapshotWireError:
            # Replace any old result with an explicit failure. Do not echo
            # input labels, exception details, or infer a fallback version.
            return html.P("無法產生報告：版本或資料驗證未通過。未載入任何分類資料。")

    return app
