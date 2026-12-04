"""Isolated Dash panel for trusted server-side, pinned review inputs.

No app/server launch, callbacks, browser-supplied claims, file acquisition,
persistence, or integration into the production stage. Labels are plain text.
"""
from collections import Counter

from scripts import bl002_review_view_preview as view
from scripts import bl002_reconciliation_review_preview as review

RAW_SAMPLE_LIMIT = 20
ROLES = ("Base", "Local", "External")
ROLE_NAMES = {"Base": "比較基準", "Local": "主系統", "External": "外部資料"}
QUEUE_NAMES = {
    "ADDITION_REVIEW": "新增待審",
    "MISSING_REVIEW": "缺漏待審",
    "MODIFICATION_REVIEW": "修改待審",
    "DIVERGENCE_REVIEW": "分歧待審",
    "LOCAL_ONLY_REVIEW": "本地變更待審",
    "IDENTICAL_CHANGE_REVIEW": "相同變更待審",
}


def build_review_panel(**inputs):
    """Construct a read-only component directly from verified pinned bytes."""
    model = view.build_review_view(**inputs)
    from dash import html

    def table(headers, rows):
        return html.Table([
            html.Thead(html.Tr([html.Th(h) for h in headers])),
            html.Tbody([html.Tr([html.Td(v) for v in row]) for row in rows]),
        ], style={"width": "100%", "overflowWrap": "anywhere"})

    def label(key):
        if isinstance(key, tuple):
            return " → ".join(key)
        return key

    packet = model["RawDecisionPacket"]
    items = packet["Items"]
    counts = Counter((i["Kind"], i["Queue"]) for i in items)
    raw = html.Div([
        html.H4("原始資料差異（含停用關係）"),
        table(["審核分類", "TopicTree", "ClassTable"], [
            [QUEUE_NAMES[q], counts["TREE_ENDPOINT", q], counts["CLASS_LABEL", q]]
            for q in review.QUEUES]),
        html.P(f"全部差異 {len(items)} 項；僅顯示前 {min(len(items), RAW_SAMPLE_LIMIT)} 項範例。"),
        table(["資料類型", "分類", "原始鍵值"], [
            [i["Kind"], QUEUE_NAMES[i["Queue"]],
             label(i["DisplayKey"]) + ("（截斷）" if i["DisplayKeyTruncated"] else "")]
            for i in items[:RAW_SAMPLE_LIMIT]]),
    ])
    effective = model["EffectiveEndpointOccurrenceQueues"]
    if effective is None:
        effective_panel = html.P("有效端點差異不可用：至少一份資料存在解析歧義或與既有載入行為不一致。")
    else:
        effective_panel = table(["審核分類", "端點組數", "範例（非完整清單）"], [
            [QUEUE_NAMES[q], effective[q]["Count"],
             html.Div([html.Div(label(key)) for key in effective[q]["Sample"]]
                      + ([html.P("範例已截斷")] if effective[q]["Truncated"] else []))]
            for q in review.QUEUES])
    diagnostic = model["CommentDiagnostics"]
    return html.Section([
        html.H3("智慧整合載入 — 唯讀審核預覽"),
        html.P("僅供診斷；未證實共同歷史基準，不構成核准、寫回或正式載入。"),
        html.H4("版本識別"),
        table(["來源", "固定雙表版本"], [
            [ROLE_NAMES[role], html.Code(model["PairVersionIds"][role])]
            for role in ROLES]),
        raw,
        html.H4("有效分類端點差異"),
        html.P("比較有效端點的出現次數；不等同完整關係屬性、圖譜或模型一致性。"),
        effective_panel,
        html.H4("註解狀態診斷"),
        table(["來源", "有效列", "停用列", "歧義列", "未定位停用目標", "端點序列相符"], [
            [ROLE_NAMES[role], diagnostic[role]["ActiveRows"],
             diagnostic[role]["DisabledRows"], diagnostic[role]["AmbiguousRows"],
             diagnostic[role]["UnresolvedDisabledTargets"],
             "是" if diagnostic[role]["EffectiveSequenceMatchesLegacy"] else "否"]
            for role in ROLES]),
        table(["比較方向", "可能啟用", "可能停用", "停用列移除或變更",
               "停用列新增或變更", "有效變更涉及未定位停用目標"], [
            [name, diagnostic[key]["PossibleActivationTargets"]["Count"],
             diagnostic[key]["PossibleDeactivationTargets"]["Count"],
             diagnostic[key]["DisabledRowOccurrencesRemovedOrChanged"],
             diagnostic[key]["DisabledRowOccurrencesAddedOrChanged"],
             "是" if diagnostic[key]["ActiveChangesWithUnresolvedDisabledTargets"] else "否"]
            for key, name in (("BaseToLocal", "基準 → 本地"),
                              ("BaseToExternal", "基準 → 外部"),
                              ("LocalToExternal", "本地 → 外部"))]),
        html.P("可能啟用／停用僅為提示，不是身分證明；不得自動取消註解。"),
    ])
