"""Isolated per-run content pin preview, not a runtime loader.

All inputs are explicit immutable bytes; no path lookup, implicit fallback,
global state, files, checkpoint loading or cross-project authorization.
Supplementary trees are pinned as opaque bytes because legacy LoadTree
semantics and CSV semantics have not yet been reconciled.
"""
from dataclasses import dataclass
import re

from scripts import bl002_snapshot_wire_preview as wire
from scripts import bl002_three_way_difference_preview as three
from scripts import bl002_model_index_preview as model

MAX_TREES = 16
MAX_TOTAL_BYTES = 64_000_000
SLOT = re.compile(r"[A-Za-z0-9_-]{1,80}")
STAGES = ("DATASET", "CLASSIFIER", "COMBINE", "VISUALIZATION")


@dataclass(frozen=True, slots=True)
class RunPinPreview:
    run_id: str
    source_mode: str
    pair_version_id: str
    ordered_trees: tuple
    class_bytes: bytes
    label_bytes: bytes | None
    pin_id: str


def _slot(value):
    return type(value) is str and SLOT.fullmatch(value) is not None


def _blob(raw, expected):
    if (type(raw) is not bytes or not 1 <= len(raw) <= wire.MAX_CSV_BYTES
            or not wire.valid_id(expected) or wire.digest(raw) != expected):
        raise wire.SnapshotWireError("invalid or changed run input")


def _manifest(run_id, source_mode, pair_version_id, ordered_trees,
              class_bytes, label_bytes):
    return {"SchemaVersion": 1, "RunId": run_id, "SourceMode": source_mode,
            "PairVersionId": pair_version_id,
            "OrderedTrees": [{"Slot": slot, "Sha256": wire.digest(raw),
                              "Bytes": len(raw)} for slot, raw in ordered_trees],
            "ClassSha256": wire.digest(class_bytes),
            "ClassBytes": len(class_bytes),
            "LabelListSha256": wire.digest(label_bytes) if label_bytes is not None else None}


def freeze_run_preview(*, run_id, source_mode, primary_tree, class_bytes,
                       expected_pair_id, supplemental_trees=(),
                       tree_order=("primary",), label_bytes=None,
                       expected_label_sha256=None):
    """Pin an explicit ordered primary/supplementary tree set and class bytes.

    Supplemental entries are (opaque slot ID, immutable bytes, expected SHA256).
    Slots are identifiers, never paths. The caller supplies trusted expected
    identities and resolved inputs; no fallback or verification of lineage.
    Optional labels bind an already chosen index list, not a model checkpoint.
    """
    if not _slot(run_id) or source_mode not in ("LOCAL_ONLY", "CANDIDATE_PREVIEW"):
        raise wire.SnapshotWireError("invalid run identity or preview mode")
    if (type(supplemental_trees) is not tuple
            or len(supplemental_trees) >= MAX_TREES
            or type(tree_order) is not tuple or len(tree_order) > MAX_TREES):
        raise wire.SnapshotWireError("invalid ordered tree input set")
    three._pair(primary_tree, class_bytes, expected_pair_id)
    trees = {"primary": primary_tree}
    total = len(primary_tree) + len(class_bytes)
    for item in supplemental_trees:
        if type(item) is not tuple or len(item) != 3:
            raise wire.SnapshotWireError("invalid supplementary slot")
        name, raw, expected = item
        if not _slot(name) or name in trees:
            raise wire.SnapshotWireError("duplicate or invalid supplementary slot")
        _blob(raw, expected)
        total += len(raw)
        if total > MAX_TOTAL_BYTES:
            raise wire.SnapshotWireError("run byte budget exceeded")
        trees[name] = raw
    if (any(not _slot(name) for name in tree_order)
            or len(tree_order) != len(trees) or set(tree_order) != set(trees)):
        raise wire.SnapshotWireError("tree order must name every exact slot once")
    if label_bytes is None:
        if expected_label_sha256 is not None:
            raise wire.SnapshotWireError("label pin without label bytes")
    else:
        _blob(label_bytes, expected_label_sha256)
        model._labels(label_bytes)
        total += len(label_bytes)
    if total > MAX_TOTAL_BYTES:
        raise wire.SnapshotWireError("run byte budget exceeded")
    ordered = tuple((slot, trees[slot]) for slot in tree_order)
    manifest = _manifest(run_id, source_mode, expected_pair_id, ordered,
                         class_bytes, label_bytes)
    return RunPinPreview(run_id, source_mode, expected_pair_id, ordered,
                         class_bytes, label_bytes, wire.digest(wire.canonical(manifest)))


def stage_inputs_preview(pin, *, stage, expected_run_id, expected_pin_id):
    """Return immutable inputs for an isolated stage preview, no execution.

    Recompute the content identity before returning the exact same bytes.
    The expected pin must be retained independently by the caller. A receipt
    identifies supplied inputs; it does not prove a stage used them.
    """
    if (type(pin) is not RunPinPreview or stage not in STAGES
            or not _slot(expected_run_id) or pin.run_id != expected_run_id
            or not wire.valid_id(expected_pin_id) or pin.pin_id != expected_pin_id):
        raise wire.SnapshotWireError("invalid or stale run pin")
    manifest = _manifest(pin.run_id, pin.source_mode, pin.pair_version_id,
                         pin.ordered_trees, pin.class_bytes, pin.label_bytes)
    if wire.digest(wire.canonical(manifest)) != expected_pin_id:
        raise wire.SnapshotWireError("run pin content mismatch")
    return {"Status": "STAGE_INPUT_PREVIEW_ONLY", "Stage": stage,
            "RunId": pin.run_id, "PinId": pin.pin_id,
            "OrderedTrees": pin.ordered_trees, "ClassBytes": pin.class_bytes,
            "LabelBytes": pin.label_bytes,
            "SupplementaryParserVerified": False, "StageConsumptionVerified": False,
            "RuntimeActivated": False, "MergeAuthorized": False}
