"""Explicit single-item review details from trusted pinned bytes.

Unlike the summary, this view includes bounded raw field values for exactly
one selected item. It is for an authorized local host, not a public endpoint.
No file access, decision persistence, authentication or candidate activation.
"""
from scripts import bl002_pair_difference_preview as diff
from scripts import bl002_review_decision_preview as decision
from scripts import bl002_snapshot_wire_preview as wire

MAX_ROLE_ROWS = 20
MAX_FIELD_CHARS = 1000
ROLES = ("Base", "Local", "External")


def inspect_review_item(*, packet_id, item_id, **inputs):
    """Resolve exact identity on the server, never match truncated display keys."""
    if not wire.valid_id(packet_id) or not wire.valid_id(item_id):
        raise wire.SnapshotWireError("explicit packet and item identities required")
    packet = decision.build_decision_packet(**inputs)
    if packet["PacketId"] != packet_id:
        raise wire.SnapshotWireError("stale review packet")
    item = next((i for i in packet["Items"] if i["ItemId"] == item_id), None)
    if item is None:
        raise wire.SnapshotWireError("unknown review item")
    metadata = item["Kind"] == "CLASS_LABEL"
    header = wire.CLASS_HEADERS if metadata else wire.TREE_HEADERS
    details = None
    complete = not item["DisplayKeyTruncated"]
    if complete:
        key = item["DisplayKey"]
        details = {}
        for role in ROLES:
            raw = inputs[role.lower() + ("_class" if metadata else "_tree")]
            rows = diff._rows(raw, header, metadata=metadata)
            count = 0
            sample = []
            truncated = False
            for row in rows:
                if (row[0] if metadata else row[:2]) != key:
                    continue
                count += 1
                if len(sample) < MAX_ROLE_ROWS:
                    values = [value[:MAX_FIELD_CHARS] for value in row]
                    truncated |= any(a != b for a, b in zip(row, values))
                    sample.append(values)
            truncated |= count > MAX_ROLE_ROWS
            complete &= not truncated
            details[role] = {"Present": count > 0, "RowCount": count,
                             "Rows": sample, "Truncated": truncated}
    return {
        "SchemaVersion": 1, "PacketId": packet_id, "ItemId": item_id,
        "PairVersionIds": packet["PairVersionIds"], "Kind": item["Kind"],
        "Queue": item["Queue"], "DisplayKey": item["DisplayKey"],
        "Columns": list(header), "RoleDetails": details,
        "DetailsComplete": complete,
        "AllowedActions": list(item["AllowedActions"]) if complete else ["DEFER"],
        "Status": "DETAIL_PREVIEW_ONLY",
        "ReviewerAuthenticated": False, "MergeAuthorized": False,
        "RuntimeActivated": False, "FilesModified": False,
    }


def validate_detail_choice(*, packet_id, item_id, action, **inputs):
    """Validate a single explicit claim, with stricter full-detail gating.

    The returned claim is not saved or approved. Other items still need
    review and all combined candidates require separate checks.
    """
    detail = inspect_review_item(packet_id=packet_id, item_id=item_id, **inputs)
    if type(action) is not str or action not in detail["AllowedActions"]:
        raise wire.SnapshotWireError("choice unavailable in detailed review")
    claim = {"ItemId": item_id, "Action": action}
    result = decision.validate_decision_claims(
        claims={"PacketId": packet_id, "Decisions": [claim]}, **inputs)
    return {"Status": "SINGLE_CLAIM_PREVIEW_ONLY", "PacketId": packet_id,
            "Claim": claim, "DecisionValidation": result,
            "ReviewerAuthenticated": False, "MergeAuthorized": False,
            "RuntimeActivated": False, "FilesModified": False}
