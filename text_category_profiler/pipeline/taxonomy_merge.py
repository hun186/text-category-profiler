"""One-time automatic taxonomy merge for the main pipeline.

Local settings take precedence; add only new active external relationships
and new metadata labels. Preserve local source bytes, including comments.
The caller supplies a committed external snapshot already acquired safely;
this module validates its wire contents and never reads or writes paths.
No model or review workbench dependency, no stage synchronization.
"""
from dataclasses import dataclass
import csv
import io
from collections import defaultdict, deque

from scripts import bl002_snapshot_wire_preview as wire
from scripts import bl002_comment_state_preview as comments
from scripts import bl002_legacy_tree_parser_preview as legacy


@dataclass(frozen=True)
class MergedTaxonomy:
    tree_bytes: bytes
    class_bytes: bytes
    version_id: str
    added_edges: int
    added_labels: int
    skipped_edge_conflicts: int
    skipped_label_conflicts: int
    skipped_external_disabled: int


def _records(raw, header, *, metadata):
    if type(raw) is not bytes or not 1 <= len(raw) <= wire.MAX_CSV_BYTES:
        raise wire.SnapshotWireError("invalid taxonomy byte budget")
    wire.parse_rows(raw, header, metadata=metadata)
    text = raw.decode("utf-8-sig")
    lines = list(io.StringIO(text, newline=""))
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    next(reader)
    prior = reader.line_num
    records = []
    for row in reader:
        end = reader.line_num
        records.append((tuple(row), "".join(lines[prior:end]).encode("utf-8")))
        prior = end
    return records


def _append(raw, records, original_count):
    if not records:
        return raw
    if original_count + len(records) > wire.MAX_ROWS:
        raise wire.SnapshotWireError("merged taxonomy row budget exceeded")
    out = io.BytesIO()
    out.write(raw)
    for record in records:
        separator = b"" if out.getbuffer()[-1] in (10, 13) else b"\n"
        if out.tell() + len(separator) + len(record) > wire.MAX_CSV_BYTES:
            raise wire.SnapshotWireError("merged taxonomy byte budget exceeded")
        out.write(separator)
        out.write(record)
    return out.getvalue()


def _edge_key(edge):
    return tuple(label.casefold() for label in edge)


def _label_key(label):
    return legacy._legacy_label(label.strip(), False).casefold()


def require_acyclic_edges(edges):
    """Reject cycles in the effective legacy graph, including other relations.

    LoadTree discards the relation column; GetSubNodes uses exact normalized
    endpoint strings. Kahn traversal is iterative and linear in distinct
    nodes/edges, including disconnected components and self-loops.
    Smart Merge refuses any cyclic effective graph rather than altering the
    local source or silently dropping external relations.
    """
    outgoing = defaultdict(set)
    indegree = {}
    for parent, child in edges:
        indegree.setdefault(parent, 0)
        indegree.setdefault(child, 0)
        if child not in outgoing[parent]:
            outgoing[parent].add(child)
            indegree[child] += 1
    ready = deque(node for node, degree in indegree.items() if degree == 0)
    visited = 0
    while ready:
        parent = ready.popleft()
        visited += 1
        for child in outgoing.get(parent, ()):
            indegree[child] -= 1
            if indegree[child] == 0:
                ready.append(child)
    if visited != len(indegree):
        raise wire.SnapshotWireError("cyclic effective taxonomy graph")


def merge_taxonomy(*, local_tree, local_class, external_payloads,
                   expected_snapshot_id, expected_version_id):
    """Return the immutable effective primary pair; local wins conflicts.

    Exact external duplicates are ignored; different records of one new
    normalized edge are ambiguous and refused. Existing local disabled
    targets are reserved. External suppressed records are not imported as
    active edges. Metadata is independent, including labels not yet used
    by a model. Missing metadata for newly introduced effective labels and
    new case/normalization collisions and cyclic effective graphs fail closed.
    No three-way ancestry or
    model-output scope is needed.
    """
    external = wire.verify_wire_pair(external_payloads,
        expected_snapshot_id=expected_snapshot_id, expected_version_id=expected_version_id)
    return merge_verified_taxonomy(local_tree=local_tree, local_class=local_class,
        external=external, expected_snapshot_id=expected_snapshot_id,
        expected_version_id=expected_version_id)


def merge_verified_taxonomy(*, local_tree, local_class, external,
                            expected_snapshot_id, expected_version_id):
    """Merge the verified in-process result of the approved wire reader.

    The caller must obtain this object from the committed snapshot verifier;
    it is not an authentication token or a substitute for safe acquisition.
    Recheck explicit pins and pair bytes before using it. No filesystem access.
    """
    if (type(external) is not wire.VerifiedWirePair
            or not wire.valid_id(expected_snapshot_id)
            or not wire.valid_id(expected_version_id)
            or external.snapshot_id != expected_snapshot_id
            or external.version_id != expected_version_id
            or type(external.tree_bytes) is not bytes
            or type(external.class_bytes) is not bytes
            or not 1 <= len(external.tree_bytes) <= wire.MAX_CSV_BYTES
            or not 1 <= len(external.class_bytes) <= wire.MAX_CSV_BYTES):
        raise wire.SnapshotWireError("verified external pair and explicit pins required")
    pair_id = wire.digest(("ATEI_PAIR_BACKUP_V1\n" + wire.digest(external.tree_bytes)
                          + "\n" + wire.digest(external.class_bytes)).encode("ascii"))
    if pair_id != expected_version_id:
        raise wire.SnapshotWireError("verified external bytes changed")
    lt = _records(local_tree, wire.TREE_HEADERS, metadata=False)
    lc = _records(local_class, wire.CLASS_HEADERS, metadata=True)
    et = _records(external.tree_bytes, wire.TREE_HEADERS, metadata=False)
    ec = _records(external.class_bytes, wire.CLASS_HEADERS, metadata=True)
    lp, ep = comments.project_tree(local_tree), comments.project_tree(external.tree_bytes)
    if any(p["ambiguous"] or not p["sequence_matches"] for p in (lp, ep)):
        raise wire.SnapshotWireError("ambiguous legacy taxonomy rows")
    local_groups = defaultdict(set)
    for row, raw in lt:
        edge = legacy._line_edge(raw.decode("utf-8"), False)
        if edge is not None:
            local_groups[_edge_key(edge)].add(row)
    local_keys = set(local_groups)
    reserved = {_edge_key(key) for key in lp["disabled_targets"]}
    # Preserve all original local graph and metadata names. Never replace
    # existing metadata or infer an alias/rename from similar spellings.
    local_nodes = {label for edge in lp["active_keys"] for label in edge}
    local_names = defaultdict(set)
    for label in local_nodes | {row[0] for row, _ in lc}:
        local_names[_label_key(label)].add(label)
    local_meta = {_label_key(row[0]): row for row, _ in lc}
    added_meta = {}
    class_add = []
    metadata_conflicts = 0
    for row, raw in ec:
        key = _label_key(row[0])
        if key in local_meta:
            metadata_conflicts += int(row != local_meta[key])
            continue
        if key in added_meta:
            raise wire.SnapshotWireError("ambiguous new external metadata label")
        if key in local_names and row[0] not in local_names[key]:
            raise wire.SnapshotWireError("new metadata normalization collision")
        added_meta[key] = row
        class_add.append(raw)
    new_edges = {}
    edge_add = []
    edge_conflicts = 0
    for row, raw in et:
        edge = legacy._line_edge(raw.decode("utf-8"), False)
        if edge is None:
            continue
        key = _edge_key(edge)
        if key in local_keys or key in reserved:
            # Count only different raw row values or explicitly reserved keys.
            edge_conflicts += int(key in reserved or row not in local_groups[key])
            continue
        if key in new_edges:
            if new_edges[key] != row:
                raise wire.SnapshotWireError("conflicting new external edge rows")
            continue
        new_edges[key] = row
        edge_add.append(raw)
    merged_tree = _append(local_tree, edge_add, len(lt))
    merged_class = _append(local_class, class_add, len(lc))
    cp = comments.project_tree(merged_tree)
    if comments.candidate_guard(lp, cp)["Blocked"]:
        raise wire.SnapshotWireError("local comment state would change")
    require_acyclic_edges(cp["active_keys"])
    expected_nodes = {label for key in cp["active_keys"] for label in key}
    meta_rows = _records(merged_class, wire.CLASS_HEADERS, metadata=True)
    metadata_names = {row[0] for row, _ in meta_rows}
    if (expected_nodes - local_nodes) - metadata_names:
        raise wire.SnapshotWireError("new active node missing metadata")
    candidate_names = defaultdict(set)
    for label in expected_nodes | metadata_names:
        candidate_names[_label_key(label)].add(label)
    if any(len(names) > 1 and names != local_names.get(key, set())
           for key, names in candidate_names.items()):
        raise wire.SnapshotWireError("new label normalization collision")
    # Existing non-hierarchy relations follow the legacy loader; do not
    # infer model coverage or impose graph-wide training requirements.
    version = wire.digest(("ATEI_PAIR_BACKUP_V1\n" + wire.digest(merged_tree)
                           + "\n" + wire.digest(merged_class)).encode("ascii"))
    return MergedTaxonomy(merged_tree, merged_class, version, len(edge_add),
        len(class_add), edge_conflicts, metadata_conflicts, len(ep["disabled"]))
