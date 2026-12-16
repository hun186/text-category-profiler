"""Read and reconcile aggregate Stage 1 evidence on authorized offline copies.

Count agreement does not bind text, row order, source keys or producer identity.
No raw source keys, text, or absolute paths are returned.
"""
from collections import Counter
import hashlib
import json
from pathlib import Path
import re

from BertScript.evaluation_dataset_inventory import inspect_legacy_dataset_copy, _copy_state
from BertScript.evaluation_legacy_results import _regular_copy_state
from scripts.bl001_stage_sqlite_audit import _has_workpool_ancestor
from DatasetConverter.core.dataset_count_evidence import _valid as _v1_valid_label

MAX_BYTES = 64 * 1024 * 1024
MAX_LABELS = 100_000
NAMES = ("regular_before_dedup", "regular_after_dedup", "train_source",
         "train_output", "dev", "test_regular", "test_fixed", "test_es", "test_output")
PAIRS = (("train_source", "dev"), ("train_source", "test_output"), ("dev", "test_output"))
FLAGS = ("source_identity_verified", "independent_test_verified",
         "persisted_rows_verified", "optimizer_exposure_verified")
COUNT_FIELDS = {"rows", "distinct_source_keys", "rows_missing_source_key"}
_NAME = re.compile(r"dataset-count-evidence-([0-9a-f]{32})\.json")


def _integer(value):
    return type(value) is int and 0 <= value <= 2**63 - 1


def _label(value):
    # The v1 producer allows nonblank strings up to 4096 characters.
    # Keep the receipt unchanged; SQLite inventory has its own stricter
    # contract, which must not be mistaken for a receipt schema restriction.
    return _v1_valid_label(value)


def _counts(row):
    if any(not _integer(row[k]) for k in COUNT_FIELDS):
        raise ValueError("invalid observation counts")
    if row["distinct_source_keys"] > row["rows"] - row["rows_missing_source_key"]:
        raise ValueError("impossible source-key counts")
    if bool(row["distinct_source_keys"]) != bool(row["rows"] - row["rows_missing_source_key"]):
        raise ValueError("inconsistent known source-key counts")


def _observation(value):
    if not isinstance(value, dict) or set(value) != COUNT_FIELDS | {"per_label"}:
        raise ValueError("invalid observation schema")
    _counts(value)
    rows = value["per_label"]
    if not isinstance(rows, list) or len(rows) > MAX_LABELS:
        raise ValueError("invalid observation label list")
    counts = Counter()
    last = None
    for row in rows:
        if (not isinstance(row, dict) or set(row) != COUNT_FIELDS | {"label"}
                or not _label(row["label"]) or (last is not None and row["label"] <= last)):
            raise ValueError("invalid or unordered observation label")
        _counts(row)
        if not row["rows"] or row["distinct_source_keys"] > value["distinct_source_keys"]:
            raise ValueError("invalid per-label source counts")
        last = row["label"]
        counts[last] = row["rows"]
    if (sum(counts.values()) != value["rows"]
            or sum(r["rows_missing_source_key"] for r in rows) != value["rows_missing_source_key"]
            or sum(r["distinct_source_keys"] for r in rows) < value["distinct_source_keys"]):
        raise ValueError("observation totals inconsistent")
    return counts


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False).encode("ascii")


def read_dataset_count_evidence(path):
    """Validate canonical bytes, checksum, exact schema and count conservation."""
    path = Path(path)
    match = _NAME.fullmatch(path.name)
    if match is None:
        raise ValueError("dataset count evidence filename required")
    try:
        before = _regular_copy_state(path)
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError("dataset count evidence exceeds byte limit")
        record = json.loads(raw)
        if not isinstance(record, dict) or _canonical(record) + b"\n" != raw:
            raise ValueError("noncanonical dataset count evidence")
        if _regular_copy_state(path) != before:
            raise ValueError("dataset count evidence changed during read")
        digest = record.pop("receipt_sha256", None)
        if digest != hashlib.sha256(_canonical(record)).hexdigest():
            raise ValueError("dataset count evidence checksum mismatch")
        fields = {"schema_version", "scope", "run_id", "observations", "removed_duplicate_rows",
                  "augmented_rows", "augmentation_per_label", "source_key_overlaps",
                  "original_document_counts", *FLAGS}
        if (set(record) != fields or type(record["schema_version"]) is not int
                or record["schema_version"] != 1 or record["run_id"] != match.group(1)
                or record["scope"] != "STAGE1_IN_MEMORY_FRAME_COUNTS"
                or record["original_document_counts"] is not None
                or any(record[key] is not False for key in FLAGS)):
            raise ValueError("invalid dataset count evidence schema or claims")
        obs = record["observations"]
        if not isinstance(obs, dict) or set(obs) != set(NAMES):
            raise ValueError("incomplete observations")
        counts = {name: _observation(obs[name]) for name in NAMES}
        before_counts, after = counts["regular_before_dedup"], counts["regular_after_dedup"]
        train, output = counts["train_source"], counts["train_output"]
        if (any(n > before_counts[k] for k, n in after.items())
                or after != train + counts["dev"] + counts["test_regular"]
                or counts["test_output"] != counts["test_regular"] + counts["test_fixed"] + counts["test_es"]
                or set(train) != set(output) or any(output[k] < n for k, n in train.items())):
            raise ValueError("inconsistent per-label split counts")
        expected_removed = sum(before_counts.values()) - sum(after.values())
        expected_augmented = sum(output.values()) - sum(train.values())
        if (not _integer(record["removed_duplicate_rows"]) or record["removed_duplicate_rows"] != expected_removed
                or not _integer(record["augmented_rows"]) or record["augmented_rows"] != expected_augmented):
            raise ValueError("inconsistent dedup or augmentation totals")
        aug = record["augmentation_per_label"]
        if (not isinstance(aug, list) or any(not isinstance(row, dict)
                or set(row) != {"label", "added_rows"} or not _integer(row["added_rows"]) for row in aug)
                or aug != [{"label": k, "added_rows": output[k] - n} for k, n in sorted(train.items())]):
            raise ValueError("inconsistent per-label augmentation")
        overlaps = record["source_key_overlaps"]
        if not isinstance(overlaps, list) or len(overlaps) != len(PAIRS):
            raise ValueError("invalid source overlap list")
        for item, (a, b) in zip(overlaps, PAIRS):
            if (not isinstance(item, dict) or set(item) != {"left", "right", "distinct_shared_keys"}
                    or item["left"] != a or item["right"] != b
                    or not _integer(item["distinct_shared_keys"])
                    or item["distinct_shared_keys"] > min(obs[a]["distinct_source_keys"], obs[b]["distinct_source_keys"])):
                raise ValueError("invalid source overlap count")
    except (OSError, UnicodeError, RecursionError, OverflowError, TypeError, KeyError) as exc:
        raise ValueError("offline dataset count evidence unreadable") from exc
    return dict(record, receipt_sha256=digest)


def reconcile_dataset_count_copy(directory, evidence_path):
    """Compare the declared output label counts with all fixed SQLite copies.

    Missing zero-row split is expected by the legacy writer but is NOT
    checked as an actual empty database. Mismatches remain explicit.
    """
    root = Path(directory)
    if root.is_symlink() or not root.is_dir() or _has_workpool_ancestor(root / "train.sql3"):
        raise ValueError("independent offline dataset directory required")
    evidence = read_dataset_count_evidence(evidence_path)
    results = []
    pairs = (("train", "train_output"), ("dev", "dev"), ("test", "test_output"))
    def states():
        snapshots = {}
        for split, _ in pairs:
            path = root / (split + ".sql3")
            if path.exists() or path.is_symlink():
                snapshots[split] = _copy_state(path)
            else:
                if any(p.exists() or p.is_symlink() for p in
                       (Path(str(path) + suffix) for suffix in ("-wal", "-shm", "-journal"))):
                    raise ValueError("SQLite sidecar present for missing split")
                snapshots[split] = None
        return snapshots
    before = states()
    for split, name in pairs:
        declared = evidence["observations"][name]
        expected = {r["label"]: r["rows"] for r in declared["per_label"]}
        if before[split] is None:
            results.append({"split": split, "status": "ZERO_EXPECTED_ABSENT" if not expected else "MISSING",
                            "declared_rows": declared["rows"], "stored_rows": None, "differences": []})
            continue
        inventory = inspect_legacy_dataset_copy(root, split=split)
        actual = {r["label"]: r["stored_rows"] for r in inventory["labels"]}
        diff = [{"label": k, "declared": expected.get(k, 0), "stored": actual.get(k, 0)}
                for k in sorted(expected.keys() | actual.keys()) if expected.get(k, 0) != actual.get(k, 0)]
        results.append({"split": split, "status": "COUNT_MATCH" if not diff else "COUNT_MISMATCH",
                        "declared_rows": declared["rows"], "stored_rows": inventory["total_stored_rows"],
                        "differences": diff})
    if states() != before:
        raise ValueError("dataset copies changed during reconciliation")
    return {"schema_version": 1, "scope": "OFFLINE_LABEL_COUNT_COMPARISON",
            "run_id": evidence["run_id"], "receipt_sha256": evidence["receipt_sha256"],
            "splits": results, "all_three_count_match": all(r["status"] == "COUNT_MATCH" for r in results),
            "content_identity_verified": False, "source_identity_verified": False,
            "training_lineage_verified": False, "independent_test_verified": False}
