"""Read-only presentation model for the future smart integration review UI.

Raw decision IDs and effective legacy endpoint diagnostics are distinct.
No filesystem, runtime activation, reviewer authentication or writeback.
Effective endpoint occurrence differences are not downstream graph parity.
"""
from scripts import bl002_comment_state_preview as comments
from scripts import bl002_review_decision_preview as decision
from scripts import bl002_reconciliation_review_preview as review
from scripts import bl002_pair_difference_preview as diff


def build_review_view(**inputs):
    """Build a pinned view; withhold effective queues on ambiguous projections."""
    packet = decision.build_decision_packet(**inputs)
    diagnostics = comments.compare_comment_states(**inputs)
    roles = ("Base", "Local", "External")
    clean = all(
        not diagnostics[role]["AmbiguousRows"]
        and diagnostics[role]["EffectiveSequenceMatchesLegacy"]
        for role in roles
    )
    effective = None
    if clean:
        projections = [
            comments.project_tree(inputs[role.lower() + "_tree"])
            for role in roles
        ]
        queues = review._queues(*(p["active_keys"] for p in projections))
        effective = {key: diff._summary(items) for key, items in queues.items()}
    return {
        "SchemaVersion": 1,
        "Status": "REVIEW_VIEW_ONLY" if clean else "EFFECTIVE_REVIEW_UNAVAILABLE",
        "PairVersionIds": packet["PairVersionIds"],
        "RawDecisionPacket": packet,
        "EffectiveEndpointOccurrenceQueues": effective,
        "CommentDiagnostics": diagnostics,
        "EffectiveQueuesActionable": False,
        "CommentActivationAuthorized": False,
        "CommonBaseEstablished": False,
        "MergeAuthorized": False,
        "RuntimeActivated": False,
        "FilesModified": False,
    }
