"""Portable unverified review draft, with no file access or authority.

A digest detects accidental corruption, not malicious substitution. The
caller must supply independently selected immutable source pairs on restore.
No credentials, classification text, candidate bytes or approval in the wire.
"""
import json

from scripts import bl002_multi_claim_preview as multi
from scripts import bl002_snapshot_wire_preview as wire

MAX_DRAFT_BYTES = 2_000_000
KIND = "BL002_UNVERIFIED_REVIEW_DRAFT"
BODY_KEYS = {"SchemaVersion", "Kind", "PairVersionIds", "ClaimsId", "Claims"}


def export_draft(*, claims, expected_claims_id, **inputs):
    """Serialize only freshly revalidated claims, deterministically."""
    progress = multi.review_progress(claims=claims, **inputs)
    if not wire.valid_id(expected_claims_id) or expected_claims_id != progress["ClaimsId"]:
        raise wire.SnapshotWireError("stale claim revision")
    body = {"SchemaVersion": 1, "Kind": KIND,
            "PairVersionIds": progress["PairVersionIds"],
            "ClaimsId": progress["ClaimsId"], "Claims": progress["Claims"]}
    raw = wire.canonical({"DraftId": wire.digest(wire.canonical(body)), "Draft": body})
    if len(raw) > MAX_DRAFT_BYTES:
        raise wire.SnapshotWireError("draft byte budget exceeded")
    return raw


def restore_draft(raw, **inputs):
    """Validate canonical bytes and current source pins; never restore authority.

    No candidate is built on restore, even when all choices are present.
    Caller may replace an existing draft only through a separate explicit UI
    action. No fallback, version migration, signature or concurrent edit lock.
    """
    if type(raw) is not bytes or not 1 <= len(raw) <= MAX_DRAFT_BYTES:
        raise wire.SnapshotWireError("invalid immutable draft or byte budget")
    try:
        record = json.loads(raw.decode("ascii"), object_pairs_hook=wire.unique_object,
                            parse_constant=wire.reject_constant)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise wire.SnapshotWireError("invalid draft encoding") from exc
    if type(record) is not dict or set(record) != {"DraftId", "Draft"}:
        raise wire.SnapshotWireError("invalid draft envelope")
    body = record["Draft"]
    if (type(body) is not dict or set(body) != BODY_KEYS
            or type(body["SchemaVersion"]) is not int or body["SchemaVersion"] != 1
            or body["Kind"] != KIND or not wire.valid_id(record["DraftId"])
            or not wire.valid_id(body["ClaimsId"])):
        raise wire.SnapshotWireError("invalid draft schema")
    # Verify independently supplied current pins and claim schema first;
    # do not canonicalize arbitrary nested browser/file values.
    progress = multi.review_progress(claims=body["Claims"], **inputs)
    if (body["PairVersionIds"] != progress["PairVersionIds"]
            or body["ClaimsId"] != progress["ClaimsId"]):
        raise wire.SnapshotWireError("draft identity or source version mismatch")
    expected = export_draft(claims=progress["Claims"],
                            expected_claims_id=progress["ClaimsId"], **inputs)
    if raw != expected:
        raise wire.SnapshotWireError("noncanonical or corrupted draft")
    return {"Status": "DRAFT_RESTORED_UNVERIFIED", "DraftId": record["DraftId"],
            "Progress": progress, "Candidate": None, "ReviewerAuthenticated": False,
            "MergeAuthorized": False, "RuntimeActivated": False, "FilesModified": False}
