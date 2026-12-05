"""Version-bound review decision packet, isolated and non-authorizing.

No merged pair, filesystem access, identity authentication or runtime use.
Decision claims are not approvals. KEEP_LOCAL preserves the current local
state even when absent. Taking an absent external key is unsupported until
a separately approved deletion policy exists.
"""
from scripts import bl002_pair_difference_preview as diff
from scripts import bl002_reconciliation_review_preview as review
from scripts import bl002_snapshot_wire_preview as wire
from scripts import bl002_three_way_difference_preview as three

MAX_ITEMS = 10_000
ACTIONS = ("KEEP_LOCAL", "TAKE_EXTERNAL", "DEFER")


def _packet(*, base_tree, base_class, expected_base_id,
            local_tree, local_class, expected_local_id,
            external_tree, external_class, expected_external_id):
    pins = {"Base": expected_base_id, "Local": expected_local_id,
            "External": expected_external_id}
    if not all(wire.valid_id(value) for value in pins.values()):
        raise wire.SnapshotWireError("all three explicit pair pins required")
    bt, bm = three._pair(base_tree, base_class, expected_base_id)
    lt, lm = three._pair(local_tree, local_class, expected_local_id)
    et, em = three._pair(external_tree, external_class, expected_external_id)
    groups = (("TREE_ENDPOINT", bt, lt, et), ("CLASS_LABEL", bm, lm, em))
    items = []
    for kind, base, local, external in groups:
        queues = review._queues(base, local, external)
        for queue in review.QUEUES:
            for key in sorted(queues[queue]):
                if len(items) >= MAX_ITEMS:
                    raise wire.SnapshotWireError("review packet item budget exceeded")
                # Exact key (not display truncation), role and pins bind identity.
                item_id = wire.digest(wire.canonical({
                    "SchemaVersion": 1, "PairVersionIds": pins,
                    "Kind": kind, "Queue": queue, "Key": key}))
                # Rejecting a proposed addition must preserve local absence.
                # Never select external absence (potential deletion).
                # Truncated display keys are not sufficient for human choice.
                display = diff._sample_value(key)
                truncated = display != key
                allowed = ["KEEP_LOCAL"] if not truncated else []
                if not truncated and key in external:
                    allowed.append("TAKE_EXTERNAL")
                allowed.append("DEFER")
                items.append({"ItemId": item_id, "Kind": kind, "Queue": queue,
                              "DisplayKey": display, "DisplayKeyTruncated": truncated,
                              "AllowedActions": allowed,
                              "LocalPresent": key in local,
                              "ExternalPresent": key in external})
    items.sort(key=lambda item: item["ItemId"])
    body = {"SchemaVersion": 1, "PairVersionIds": pins, "Items": items}
    return {**body, "PacketId": wire.digest(wire.canonical(body)),
            "Status": "REVIEW_PACKET_ONLY", "MergeAuthorized": False,
            "CommonBaseEstablished": False, "FilesModified": False}


def build_decision_packet(**inputs):
    """Return a complete bounded packet; reject overflow, never truncate items."""
    return _packet(**inputs)


def validate_decision_claims(*, claims, **inputs):
    """Rebuild packet from pinned bytes; verify explicit decision claims.

    Accept exactly PacketId and a list of ItemId/Action objects. Reject stale,
    unknown, duplicate or unavailable choices. Missing and deferred choices
    remain unresolved. Even complete claims do not authenticate a reviewer,
    approve a merge, validate a combined graph or create a candidate pair.
    """
    packet = _packet(**inputs)
    if (type(claims) is not dict or set(claims) != {"PacketId", "Decisions"}
            or claims["PacketId"] != packet["PacketId"]
            or type(claims["Decisions"]) is not list
            or len(claims["Decisions"]) > MAX_ITEMS):
        raise wire.SnapshotWireError("invalid or stale decision packet")
    index = {item["ItemId"]: item for item in packet["Items"]}
    seen, deferred = set(), set()
    for claim in claims["Decisions"]:
        if (type(claim) is not dict or set(claim) != {"ItemId", "Action"}
                or not wire.valid_id(claim["ItemId"])
                or type(claim["Action"]) is not str
                or claim["Action"] not in ACTIONS):
            raise wire.SnapshotWireError("invalid decision claim")
        key, action = claim["ItemId"], claim["Action"]
        if key in seen or key not in index:
            raise wire.SnapshotWireError("duplicate or unknown decision item")
        if action not in index[key]["AllowedActions"]:
            raise wire.SnapshotWireError("decision selects unavailable side")
        seen.add(key)
        if action == "DEFER":
            deferred.add(key)
    missing = set(index) - seen
    return {"SchemaVersion": 1, "PacketId": packet["PacketId"],
            "PairVersionIds": packet["PairVersionIds"],
            "Status": ("CLAIMS_INCOMPLETE" if missing or deferred
                       else "CLAIMS_COMPLETE_UNVERIFIED"),
            "ItemCount": len(index), "ClaimCount": len(seen),
            "Missing": diff._summary(missing), "Deferred": diff._summary(deferred),
            "ReviewerAuthenticated": False, "MergeAuthorized": False,
            "CombinedGraphValidated": False, "FilesModified": False}
