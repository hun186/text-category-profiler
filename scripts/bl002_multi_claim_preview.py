"""Stateless multi-item claims and candidate summary for trusted callers.

All claims are untrusted assertions, not authenticated decisions. The
revision digest identifies content; it is not a lock, signature or proof
of review. No persistent state, file IO, server or runtime activation.
"""
from collections import Counter

from scripts import bl002_memory_candidate_preview as candidate
from scripts import bl002_pair_difference_preview as diff
from scripts import bl002_review_decision_preview as decision
from scripts import bl002_review_detail_preview as detail
from scripts import bl002_snapshot_wire_preview as wire


def _validate_full_details(packet, claims, inputs):
    """Enforce the single-item detail limit in one scan per needed role/table.

    DEFER needs no complete detail. Non-deferred choices must satisfy the
    same row and field bounds as inspect_review_item; never match a
    truncated display key. Avoid a full packet rebuild per claimed item.
    """
    actions = {c["ItemId"]: c["Action"] for c in claims["Decisions"]}
    keys = {"TREE_ENDPOINT": set(), "CLASS_LABEL": set()}
    for item in packet["Items"]:
        if actions.get(item["ItemId"], "DEFER") == "DEFER":
            continue
        if item["DisplayKeyTruncated"]:
            raise wire.SnapshotWireError("choice requires complete detail")
        keys[item["Kind"]].add(item["DisplayKey"])
    for kind, selected in keys.items():
        if not selected:
            continue
        metadata = kind == "CLASS_LABEL"
        header = wire.CLASS_HEADERS if metadata else wire.TREE_HEADERS
        for role in detail.ROLES:
            counts = Counter()
            raw = inputs[role.lower() + ("_class" if metadata else "_tree")]
            for row in diff._rows(raw, header, metadata=metadata):
                key = row[0] if metadata else row[:2]
                if key not in selected:
                    continue
                counts[key] += 1
                if (counts[key] > detail.MAX_ROLE_ROWS or
                        any(len(field) > detail.MAX_FIELD_CHARS for field in row)):
                    raise wire.SnapshotWireError("choice requires complete detail")


def review_progress(*, claims, **inputs):
    """Return a canonical, version-bound snapshot of unverified claims."""
    verdict = decision.validate_decision_claims(claims=claims, **inputs)
    packet = decision.build_decision_packet(**inputs)
    _validate_full_details(packet, claims, inputs)
    canonical = {"PacketId": packet["PacketId"],
                 "Decisions": sorted(
                     [dict(c) for c in claims["Decisions"]],
                     key=lambda c: c["ItemId"])}
    counts = Counter(c["Action"] for c in canonical["Decisions"])
    complete = verdict["Status"] == "CLAIMS_COMPLETE_UNVERIFIED"
    return {
        "SchemaVersion": 1, "PacketId": packet["PacketId"],
        "PairVersionIds": packet["PairVersionIds"],
        "ClaimsId": wire.digest(wire.canonical(canonical)),
        "Claims": canonical, "ItemCount": verdict["ItemCount"],
        "ClaimCount": verdict["ClaimCount"],
        "KeepLocalCount": counts["KEEP_LOCAL"],
        "TakeExternalCount": counts["TAKE_EXTERNAL"],
        "DeferredCount": counts["DEFER"],
        "MissingCount": verdict["Missing"]["Count"],
        "ResolvedCount": counts["KEEP_LOCAL"] + counts["TAKE_EXTERNAL"],
        "Status": verdict["Status"], "CandidatePreviewEligible": complete,
        "ReviewerAuthenticated": False, "MergeAuthorized": False,
        "RuntimeActivated": False, "FilesModified": False,
    }


def start_review(**inputs):
    packet = decision.build_decision_packet(**inputs)
    return review_progress(
        claims={"PacketId": packet["PacketId"], "Decisions": []}, **inputs)


def edit_claim(*, claims, expected_claims_id, item_id, action, **inputs):
    """Replace/remove one claim against the explicitly supplied prior digest.

    None removes a claim. No implicit default decisions or bulk acceptance.
    The caller must manage concurrent edits; there is no shared server state.
    """
    prior = review_progress(claims=claims, **inputs)
    if (not wire.valid_id(expected_claims_id) or
            expected_claims_id != prior["ClaimsId"] or not wire.valid_id(item_id)):
        raise wire.SnapshotWireError("stale claim revision or invalid item")
    # Even a removal of a missing claim must refer to a real packet item.
    packet = decision.build_decision_packet(**inputs)
    if not any(i["ItemId"] == item_id for i in packet["Items"]):
        raise wire.SnapshotWireError("unknown review item")
    next_claims = [dict(c) for c in prior["Claims"]["Decisions"]
                   if c["ItemId"] != item_id]
    if action is not None:
        next_claims.append({"ItemId": item_id, "Action": action})
    return review_progress(claims={"PacketId": packet["PacketId"],
                                  "Decisions": next_claims}, **inputs)


def preview_review_candidate(*, claims, expected_claims_id, **inputs):
    """Run existing combined guards only after all claims pass detail gating.

    Return diagnostics and content identity, never the raw candidate bytes.
    The underlying candidate remains an in-memory preview, not a release.
    """
    progress = review_progress(claims=claims, **inputs)
    if (not wire.valid_id(expected_claims_id) or
            expected_claims_id != progress["ClaimsId"]):
        raise wire.SnapshotWireError("stale claim revision")
    result = {"SchemaVersion": 1, "PacketId": progress["PacketId"],
              "ClaimsId": progress["ClaimsId"], "Progress": progress,
              "Status": "CLAIMS_INCOMPLETE", "Candidate": None,
              "ReviewerAuthenticated": False, "MergeAuthorized": False,
              "CommonBaseEstablished": False, "RuntimeActivated": False,
              "FilesModified": False}
    if not progress["CandidatePreviewEligible"]:
        return result
    built = candidate.build_candidate_preview(claims=progress["Claims"], **inputs)
    result["Status"] = built["Status"]
    for key in ("DecisionClaimsId", "CommentDiagnostics", "StructuralDiagnostics",
                "HistoricalAnomaliesAccepted"):
        if key in built:
            result[key] = built[key]
    if built["Candidate"] is not None:
        value = built["Candidate"]
        result["Candidate"] = {
            "VersionId": value["VersionId"],
            "TreeBytesCount": len(value["TreeBytes"]),
            "ClassBytesCount": len(value["ClassBytes"]),
            "EqualsLocalVersion": value["VersionId"] == inputs["expected_local_id"],
        }
    return result
