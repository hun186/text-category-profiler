"""Isolated three-way taxonomy diagnostics against an explicitly pinned base.

Matching content IDs verify bytes, NOT common ancestry. A caller-supplied
base is a comparison hypothesis, not evidence of a shared history. No
candidate merged pair, data writes, runtime selection, or authorization.
"""
from collections import Counter, defaultdict

from scripts import bl002_pair_difference_preview as diff
from scripts import bl002_snapshot_wire_preview as wire

STATES = ("UNCHANGED", "LOCAL_ONLY_CHANGE", "EXTERNAL_ONLY_CHANGE",
          "BOTH_IDENTICAL_CHANGE", "DIVERGENT_CHANGE")


def _pair(tree_bytes, class_bytes, expected_id):
    if not wire.valid_id(expected_id):
        raise wire.SnapshotWireError("explicit pair version pin required")
    tree = diff._rows(tree_bytes, wire.TREE_HEADERS, metadata=False)
    meta = diff._rows(class_bytes, wire.CLASS_HEADERS, metadata=True)
    actual = wire.digest(("ATEI_PAIR_BACKUP_V1\n" + wire.digest(tree_bytes)
                          + "\n" + wire.digest(class_bytes)).encode("ascii"))
    if actual != expected_id:
        raise wire.SnapshotWireError("comparison pair version mismatch")
    # Group by exact endpoints: a relation change must not disappear as two
    # unrelated edge keys. Preserve all dates, relations, remarks and counts.
    edges = defaultdict(Counter)
    for parent, child, date, relation, remark in tree:
        edges[parent, child][date, relation, remark] += 1
    return edges, {row[0]: row[1:] for row in meta}


def _state(base, local, external):
    if local == external:
        return "UNCHANGED" if local == base else "BOTH_IDENTICAL_CHANGE"
    if local == base:
        return "EXTERNAL_ONLY_CHANGE"
    if external == base:
        return "LOCAL_ONLY_CHANGE"
    return "DIVERGENT_CHANGE"


def _compare(base, local, external):
    buckets = {state: [] for state in STATES}
    missing_local, missing_external, both_missing = [], [], []
    delete_vs_edit = []
    for key in base.keys() | local.keys() | external.keys():
        b, l, e = base.get(key), local.get(key), external.get(key)
        state = _state(b, l, e)
        buckets[state].append(key)
        if b is not None:
            if l is None:
                missing_local.append(key)
            if e is None:
                missing_external.append(key)
            if l is None and e is None:
                both_missing.append(key)
            if state == "DIVERGENT_CHANGE" and (l is None or e is None):
                delete_vs_edit.append(key)
    return {
        "States": {state: diff._summary(keys) for state, keys in buckets.items()},
        "BaseKeysMissingLocal": diff._summary(missing_local),
        "BaseKeysMissingExternal": diff._summary(missing_external),
        "BaseKeysMissingBoth": diff._summary(both_missing),
        "MissingVersusChanged": diff._summary(delete_vs_edit),
    }


def compare_three_pairs(*, base_tree, base_class, expected_base_id,
                        local_tree, local_class, expected_local_id,
                        external_tree, external_class, expected_external_id):
    """Classify pair differences with verified content pins, never merge.

    All IDs must be supplied independently of the bytes. This validates only
    their content binding, not authenticity or ancestry. Historical missing
    metadata and graph anomalies need separate reconciliation checks.
    """
    if not all(wire.valid_id(value) for value in
               (expected_base_id, expected_local_id, expected_external_id)):
        raise wire.SnapshotWireError("all three explicit pair pins required")
    bt, bm = _pair(base_tree, base_class, expected_base_id)
    lt, lm = _pair(local_tree, local_class, expected_local_id)
    et, em = _pair(external_tree, external_class, expected_external_id)
    tree = _compare(bt, lt, et)
    metadata = _compare(bm, lm, em)
    conflicts = (tree["States"]["DIVERGENT_CHANGE"]["Count"]
                 + metadata["States"]["DIVERGENT_CHANGE"]["Count"])
    # Independent field edits remain row-level divergence until an approved
    # reconciliation policy exists. No implicit field-level union.
    return {
        "SchemaVersion": 1,
        "Status": "THREE_WAY_DIAGNOSTIC_ONLY",
        "ComparisonBaseIdentityVerified": True,
        "CommonBaseEstablished": False,
        "LineageVerified": False,
        "MergeAuthorized": False,
        "FilesModified": False,
        "PairVersionIds": {"Base": expected_base_id, "Local": expected_local_id,
                           "External": expected_external_id},
        "DivergentKeyCount": conflicts,
        "TreeEndpointGroups": tree,
        "ClassTableLabels": metadata,
    }
