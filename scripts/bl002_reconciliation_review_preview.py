"""Pure diagnostic review queues for three pinned taxonomy observations.

No data is merged or emitted as a replacement pair. "Addition review"
is only a queue category, never a safe-to-apply decision. Neither a
casefold match nor a common content hash establishes lineage or a rename.
"""
from collections import defaultdict

from scripts import bl002_pair_difference_preview as diff
from scripts import bl002_three_way_difference_preview as three
from scripts import bl002_snapshot_wire_preview as wire

QUEUES = ("ADDITION_REVIEW", "MISSING_REVIEW", "MODIFICATION_REVIEW",
          "DIVERGENCE_REVIEW", "LOCAL_ONLY_REVIEW", "IDENTICAL_CHANGE_REVIEW")


def _queues(base, local, external):
    result = {key: [] for key in QUEUES}
    for key in base.keys() | local.keys() | external.keys():
        b, l, e = base.get(key), local.get(key), external.get(key)
        state = three._state(b, l, e)
        if state == "UNCHANGED":
            continue
        if state == "DIVERGENT_CHANGE":
            queue = "DIVERGENCE_REVIEW"
        elif b is not None and (l is None or e is None):
            queue = "MISSING_REVIEW"
        elif state == "LOCAL_ONLY_CHANGE":
            queue = "LOCAL_ONLY_REVIEW"
        elif state == "BOTH_IDENTICAL_CHANGE":
            queue = "IDENTICAL_CHANGE_REVIEW"
        elif b is None:
            queue = "ADDITION_REVIEW"
        else:
            queue = "MODIFICATION_REVIEW"
        result[queue].append(key)
    return result


def _labels(edges, metadata):
    return set(metadata) | {label for key in edges for label in key}


def _group(labels):
    result = defaultdict(set)
    for label in labels:
        result[label.casefold()].add(label)
    return result


def _rename_hints(base_labels, current_labels):
    # Group exact missing/new names by casefold, never do a Cartesian product.
    old = _group(base_labels - current_labels)
    new = _group(current_labels - base_labels)
    current = _group(current_labels)
    unique, ambiguous = [], []
    for folded in old.keys() & new.keys():
        before, after = old[folded], new[folded]
        if len(before) == len(after) == len(current[folded]) == 1:
            unique.append((next(iter(before)), next(iter(after))))
        else:
            # Keep a bounded representative of each side; no implied pairing.
            ambiguous.append(folded)
    return {"OneToOneHints": diff._summary(unique),
            "AmbiguousCasefoldGroups": diff._summary(ambiguous),
            "RenameAuthorized": False}


def _addition_risks(tree_additions, metadata_additions, local_edges, local_meta,
                    external_edges, external_meta):
    local_labels = _labels(local_edges, local_meta)
    external_nodes = {label for key in external_edges for label in key}
    combined = _group(local_labels | _labels(external_edges, external_meta))
    collisions = {key for key, names in combined.items() if len(names) > 1}
    return {
        "NewEndpointGroupsWithCaseCollision": diff._summary(
            [key for key in tree_additions
             if any(label.casefold() in collisions for label in key)]),
        "NewMetadataLabelsWithCaseCollision": diff._summary(
            [key for key in metadata_additions if key.casefold() in collisions]),
        "NewEndpointGroupsMissingExternalMetadata": diff._summary(
            [key for key in tree_additions if any(label not in external_meta for label in key)]),
        "NewMetadataOutsideExternalGraph": diff._summary(
            [key for key in metadata_additions if key not in external_nodes]),
    }


def build_review_preview(*, base_tree, base_class, expected_base_id,
                         local_tree, local_class, expected_local_id,
                         external_tree, external_class, expected_external_id):
    """Validate all three content pins, classify review queues, never apply.

    Outputs are bounded samples, not complete actionable instructions.
    Graph-level combined candidate checks and explicit decisions are still
    required even when all queues contain only additions.
    """
    if not all(wire.valid_id(value) for value in
               (expected_base_id, expected_local_id, expected_external_id)):
        raise wire.SnapshotWireError("all three explicit pair pins required")
    bt, bm = three._pair(base_tree, base_class, expected_base_id)
    lt, lm = three._pair(local_tree, local_class, expected_local_id)
    et, em = three._pair(external_tree, external_class, expected_external_id)
    tree = _queues(bt, lt, et)
    meta = _queues(bm, lm, em)
    return {
        "SchemaVersion": 1,
        "Status": "REVIEW_QUEUES_ONLY",
        "PairVersionIds": {"Base": expected_base_id, "Local": expected_local_id,
                           "External": expected_external_id},
        "ComparisonBaseIdentityVerified": True,
        "CommonBaseEstablished": False,
        "MergeAuthorized": False,
        "FilesModified": False,
        "CombinedGraphValidated": False,
        "TreeEndpointQueues": {key: diff._summary(items) for key, items in tree.items()},
        "MetadataQueues": {key: diff._summary(items) for key, items in meta.items()},
        "ExternalMetadataRenameHints": _rename_hints(set(bm), set(em)),
        "LocalMetadataRenameHints": _rename_hints(set(bm), set(lm)),
        "ExternalGraphRenameHints": _rename_hints(
            {label for key in bt for label in key}, {label for key in et for label in key}),
        "AdditionRiskDiagnostics": _addition_risks(
            tree["ADDITION_REVIEW"], meta["ADDITION_REVIEW"], lt, lm, et, em),
    }
