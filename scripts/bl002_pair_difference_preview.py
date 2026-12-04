"""Two-way structural taxonomy comparison; no common-base or merge inference.

Only explicit immutable bytes, no IO, no changes to data, no runtime selection.
A differing row is not an authorized addition/deletion. Historical anomalies
remain diagnostic. Output is bounded and does not include Notes/Explanation
values or graph remark text.
"""
from collections import Counter, defaultdict, deque
import csv
import io

from scripts import bl002_snapshot_wire_preview as wire

SAMPLE_LIMIT = 20
SAMPLE_TEXT_LIMIT = 160
SAMPLE_GROUP_LIMIT = 20


def _rows(raw, header, *, metadata):
    if type(raw) is not bytes or not 1 <= len(raw) <= wire.MAX_CSV_BYTES:
        raise wire.SnapshotWireError("invalid immutable CSV payload or byte budget")
    wire.parse_rows(raw, header, metadata=metadata)
    # Same immutable bytes, already validated with the same parser.
    reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    next(reader)
    return [tuple(row) for row in reader]


def _sample_value(value):
    if isinstance(value, tuple):
        return tuple(_sample_value(part) for part in value[:SAMPLE_GROUP_LIMIT]) + (
            ("…",) if len(value) > SAMPLE_GROUP_LIMIT else ())
    return value if len(value) <= SAMPLE_TEXT_LIMIT else value[:SAMPLE_TEXT_LIMIT] + "…"


def _summary(values):
    selected = sorted(values)[:SAMPLE_LIMIT]
    sample = [_sample_value(value) for value in selected]
    return {"Count": len(values), "Sample": sample,
            "Truncated": len(values) > SAMPLE_LIMIT or sample != selected}


def _edge_counts(rows):
    return Counter((row[0], row[1], row[3]) for row in rows)


def _case_groups(labels):
    groups = defaultdict(set)
    for label in labels:
        groups[label.casefold()].add(label)
    return {tuple(sorted(group)) for group in groups.values() if len(group) > 1}


def _nodes(rows):
    return {label for row in rows for label in row[:2]}


def _cycle_residual_count(rows):
    # Kahn residual includes cycles AND vertices blocked downstream.
    # Never label each residual vertex as a cycle member.
    nodes = _nodes(rows)
    outgoing = defaultdict(set)
    indegree = dict.fromkeys(nodes, 0)
    for parent, child, _, relation, _ in rows:
        if relation.strip().casefold() in ("", "contains") and child not in outgoing[parent]:
            outgoing[parent].add(child)
            indegree[child] += 1
    ready = deque(node for node, degree in indegree.items() if degree == 0)
    visited = 0
    while ready:
        parent = ready.popleft()
        visited += 1
        for child in outgoing[parent]:
            indegree[child] -= 1
            if indegree[child] == 0:
                ready.append(child)
    return len(nodes) - visited


def _diagnostics(tree, metadata):
    nodes = _nodes(tree)
    labels = set(metadata)
    edge_counts = _edge_counts(tree)
    return {
        "GraphNodes": len(nodes),
        "MetadataLabels": len(labels),
        "NodesWithoutMetadata": _summary(nodes - labels),
        "MetadataOutsideGraph": _summary(labels - nodes),
        "CaseCollisionGroups": _summary(_case_groups(nodes | labels)),
        "RepeatedEdgeKeys": _summary({key for key, n in edge_counts.items() if n > 1}),
        "ExactDuplicateTreeRows": len(tree) - len(set(tree)),
        "HierarchyCycleOrBlockedResidualNodes": _cycle_residual_count(tree),
    }


def compare_pair_bytes(*, local_tree, local_class, external_tree, external_class):
    """Describe differences without inferring ancestry or authorizing actions.

    Each input pair is a caller-selected observation, not proof that a
    producer snapshot is committed. A separate wire/directory verifier
    establishes its identity and integrity. No common base is accepted or
    inferred by this two-way diagnostic.
    """
    lt = _rows(local_tree, wire.TREE_HEADERS, metadata=False)
    et = _rows(external_tree, wire.TREE_HEADERS, metadata=False)
    lm = {row[0]: row[1:] for row in _rows(local_class, wire.CLASS_HEADERS, metadata=True)}
    em = {row[0]: row[1:] for row in _rows(external_class, wire.CLASS_HEADERS, metadata=True)}
    lrows, erows = Counter(lt), Counter(et)
    le, ee = _edge_counts(lt), _edge_counts(et)
    local_labels, external_labels = set(lm), set(em)
    local_nodes, external_nodes = _nodes(lt), _nodes(et)
    changed = sorted(label for label in local_labels & external_labels if lm[label] != em[label])
    field_names = wire.CLASS_HEADERS[1:]
    field_counts = {field: sum(lm[label][i] != em[label][i] for label in changed)
                    for i, field in enumerate(field_names)}
    changed_edges = {key for row in (lrows - erows).keys() | (erows - lrows).keys()
                     if (key := (row[0], row[1], row[3])) in le and key in ee}
    all_local = local_nodes | local_labels
    all_external = external_nodes | external_labels
    cross_groups = {group for group in _case_groups(all_local | all_external)
                    if set(group) & all_local and set(group) & all_external
                    and any(a != b for a in group if a in all_local
                            for b in group if b in all_external)}
    return {
        "SchemaVersion": 1,
        "Status": "DIFFERENCE_DIAGNOSTIC_ONLY",
        "CommonBaseEstablished": False,
        "MergeAuthorized": False,
        "FilesModified": False,
        "InputSha256": {"LocalTree": wire.digest(local_tree),
                        "LocalClass": wire.digest(local_class),
                        "ExternalTree": wire.digest(external_tree),
                        "ExternalClass": wire.digest(external_class)},
        "ExactBytesEqual": local_tree == external_tree and local_class == external_class,
        "Tree": {
            "LocalOnlyRowOccurrences": sum((lrows - erows).values()),
            "ExternalOnlyRowOccurrences": sum((erows - lrows).values()),
            "LocalOnlyEdgeKeys": _summary(set(le) - set(ee)),
            "ExternalOnlyEdgeKeys": _summary(set(ee) - set(le)),
            "SharedEdgeKeysWithDifferentRows": _summary(changed_edges),
            "SharedEdgeKeysWithDifferentMultiplicity": _summary(
                {key for key in le.keys() & ee.keys() if le[key] != ee[key]}),
        },
        "ClassTable": {
            "LocalOnlyLabels": _summary(local_labels - external_labels),
            "ExternalOnlyLabels": _summary(external_labels - local_labels),
            "ChangedLabelCount": len(changed),
            "ChangedFieldCounts": field_counts,
            "ChangedLabelsSample": [
                {"ClassLabel": _sample_value(label), "Fields": [
                    field for i, field in enumerate(field_names)
                    if lm[label][i] != em[label][i]]}
                for label in changed[:SAMPLE_LIMIT]],
            "ChangedLabelsTruncated": (len(changed) > SAMPLE_LIMIT or
                                       any(len(label) > SAMPLE_TEXT_LIMIT
                                           for label in changed[:SAMPLE_LIMIT])),
        },
        "LocalDiagnostics": _diagnostics(lt, lm),
        "ExternalDiagnostics": _diagnostics(et, em),
        "CrossPairCaseCollisionGroups": _summary(cross_groups),
    }
