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
from DatasetConverter.core.dataset_lineage import SOURCE_KINDS, SPLIT_PAIRS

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


def _lineage_labels(rows, count_fields):
    if not isinstance(rows, list) or len(rows) > MAX_LABELS:
        raise ValueError("invalid lineage label list")
    result = {}
    last = None
    for row in rows:
        if (not isinstance(row, dict) or set(row) != {"label", *count_fields}
                or not _label(row["label"]) or (last is not None and row["label"] <= last)
                or not all(_integer(row[key]) for key in count_fields)):
            raise ValueError("invalid lineage label record")
        last = row["label"]
        result[last] = row
    return result


def _validate_lineage(record, counts):
    if (not isinstance(record, dict)
            or set(record) != {"identity", "source_reads", "reader_per_label", "observations", "overlaps"}
            or record["identity"] != "EXACT_LOCAL_READER_TEXT"):
        raise ValueError("invalid dataset lineage schema")
    sources = record["source_reads"]
    if (not isinstance(sources, dict) or set(sources) != set(SOURCE_KINDS)
            or not all(_integer(value) for value in sources.values())):
        raise ValueError("invalid source read counts")
    reader = _lineage_labels(record["reader_per_label"],
                             ("documents", "unverified_reads", "segments", "emitted_rows"))
    processed = counts["regular_before_dedup"] + counts["test_fixed"] + counts["test_es"]
    if (any(label not in reader or n > reader[label]["emitted_rows"] for label, n in processed.items())
            or any(row["documents"] > sources["local_text"]
                   or row["unverified_reads"] + row["documents"] > sum(sources.values())
                   for row in reader.values())):
        raise ValueError("inconsistent source read counts")

    observations = record["observations"]
    if not isinstance(observations, dict) or set(observations) != set(NAMES):
        raise ValueError("incomplete lineage observations")
    per_stage = {}
    for name, labels in counts.items():
        obs = observations[name]
        if (not isinstance(obs, dict) or set(obs) != {"documents", "unverified_rows", "per_label"}
                or not _integer(obs["documents"]) or not _integer(obs["unverified_rows"])):
            raise ValueError("invalid lineage observation")
        rows = _lineage_labels(obs["per_label"], ("documents", "unverified_rows", "max_rows_from_document"))
        per_stage[name] = rows
        if set(rows) != set(labels) or sum(row["unverified_rows"] for row in rows.values()) != obs["unverified_rows"]:
            raise ValueError("lineage labels or unknown counts differ from row totals")
        if not max((row["documents"] for row in rows.values()), default=0) <= obs["documents"] <= min(
                sources["local_text"], sum(row["documents"] for row in rows.values())):
            raise ValueError("inconsistent aggregate document count")
        for label, row in rows.items():
            known = labels[label] - row["unverified_rows"]
            documents, largest = row["documents"], row["max_rows_from_document"]
            if (not 0 <= documents <= known or bool(documents) != bool(known)
                    or bool(largest) != bool(known) or largest + max(0, documents - 1) > known
                    or known > largest * documents):
                raise ValueError("impossible document concentration")

    for label, remaining in per_stage["regular_after_dedup"].items():
        original = per_stage["regular_before_dedup"][label]
        if any(remaining[key] > original[key] for key in
               ("documents", "unverified_rows", "max_rows_from_document")):
            raise ValueError("deduplication cannot add source coverage")

    _validate_split_lineage(per_stage, observations, "regular_after_dedup",
                            ("train_source", "dev", "test_regular"))
    _validate_split_lineage(per_stage, observations, "test_output",
                            ("test_regular", "test_fixed", "test_es"))

    before, after = per_stage["train_source"], per_stage["train_output"]
    for label, first in before.items():
        last = after[label]
        growth = counts["train_output"][label] - counts["train_source"][label]
        if (first["documents"] != last["documents"]
                or not 0 <= last["unverified_rows"] - first["unverified_rows"] <= growth
                or not 0 <= last["max_rows_from_document"] - first["max_rows_from_document"] <= growth):
            raise ValueError("inconsistent augmentation lineage")
    if observations["train_source"]["documents"] != observations["train_output"]["documents"]:
        raise ValueError("augmentation changed document counts")

    _validate_lineage_overlaps(record["overlaps"], observations, per_stage)


def _validate_lineage_overlaps(overlaps, observations, per_stage):
    if not isinstance(overlaps, list) or len(overlaps) != len(SPLIT_PAIRS):
        raise ValueError("invalid lineage overlap list")
    regular_stage = {"train_output": "train_source", "dev": "dev", "test_output": "test_regular"}
    regular_total = observations["regular_after_dedup"]["documents"]
    regular_labels = per_stage["regular_after_dedup"]
    shared_by_label = Counter()
    for row, (left, right) in zip(overlaps, SPLIT_PAIRS):
        if (not isinstance(row, dict) or set(row) != {"left", "right", "documents", "per_label"}
                or (row["left"], row["right"]) != (left, right) or not _integer(row["documents"])
                or row["documents"] > min(observations[left]["documents"], observations[right]["documents"])):
            raise ValueError("invalid lineage overlap")
        shared = row["documents"]
        left_regular, right_regular = regular_stage[left], regular_stage[right]
        left_total = observations[left_regular]["documents"]
        right_total = observations[right_regular]["documents"]
        # Both regular subsets belong to the same pre-split document union.
        # Augmentation preserves that membership and additional Test sources
        # can only increase the overlap.
        if shared < left_total + right_total - regular_total:
            raise ValueError("underreported split lineage overlap")
        labels = _lineage_labels(row["per_label"], ("documents",))
        if shared > sum(item["documents"] for item in labels.values()):
            raise ValueError("missing per-label overlap counts")
        for label in per_stage[left].keys() | per_stage[right].keys() | labels.keys():
            left_label = per_stage[left].get(label, {}).get("documents", 0)
            right_label = per_stage[right].get(label, {}).get("documents", 0)
            left_regular_label = per_stage[left_regular].get(label, {}).get("documents", 0)
            right_regular_label = per_stage[right_regular].get(label, {}).get("documents", 0)
            regular_label = regular_labels.get(label, {}).get("documents", 0)
            minimum = max(
                0,
                left_regular_label + right_regular_label - regular_label,
                left_regular_label + right_total - regular_total,
                right_regular_label + left_total - regular_total,
                shared + left_label - observations[left]["documents"],
                shared + right_label - observations[right]["documents"],
            )
            actual = labels.get(label, {}).get("documents", 0)
            if (not minimum <= actual <= min(shared, left_label + right_label)
                    or (label in labels and not actual)):
                raise ValueError("impossible per-label overlap count")
            shared_by_label[label] += actual

    # Each repeated membership in the regular union requires at least one
    # pairwise overlap. The published Test overlaps may also include fixed/ES.
    regular_memberships = sum(observations[stage]["documents"] for stage in regular_stage.values())
    if sum(row["documents"] for row in overlaps) < regular_memberships - regular_total:
        raise ValueError("underreported combined split lineage overlap")
    for label, row in regular_labels.items():
        memberships = sum(per_stage[stage].get(label, {}).get("documents", 0)
                          for stage in regular_stage.values())
        if shared_by_label[label] < memberships - row["documents"]:
            raise ValueError("underreported combined per-label overlap")


def _validate_split_lineage(per_stage, observations, combined, components):
    totals = [observations[stage]["documents"] for stage in components]
    if not max(totals) <= observations[combined]["documents"] <= sum(totals):
        raise ValueError("inconsistent aggregate split lineage")
    for label, row in per_stage[combined].items():
        parts = [per_stage[stage][label] for stage in components if label in per_stage[stage]]
        documents = [part["documents"] for part in parts]
        largest = [part["max_rows_from_document"] for part in parts]
        if (row["unverified_rows"] != sum(part["unverified_rows"] for part in parts)
                or not max(documents) <= row["documents"] <= sum(documents)
                or not max(largest) <= row["max_rows_from_document"] <= sum(largest)):
            raise ValueError("inconsistent per-label split lineage")


def read_dataset_count_evidence(path, *, state=_regular_copy_state):
    """Validate canonical bytes, checksum, exact schema and count conservation."""
    path = Path(path)
    match = _NAME.fullmatch(path.name)
    if match is None:
        raise ValueError("dataset count evidence filename required")
    try:
        before = state(path)
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError("dataset count evidence exceeds byte limit")
        record = json.loads(raw)
        if not isinstance(record, dict) or _canonical(record) + b"\n" != raw:
            raise ValueError("noncanonical dataset count evidence")
        if state(path) != before:
            raise ValueError("dataset count evidence changed during read")
        digest = record.pop("receipt_sha256", None)
        if digest != hashlib.sha256(_canonical(record)).hexdigest():
            raise ValueError("dataset count evidence checksum mismatch")
        fields = {"schema_version", "scope", "run_id", "observations", "removed_duplicate_rows",
                  "augmented_rows", "augmentation_per_label", "source_key_overlaps",
                  "original_document_counts", *FLAGS}
        version = record.get("schema_version")
        if version == 2:
            fields.add("lineage")
        if (set(record) != fields or type(version) is not int
                or version not in (1, 2) or record["run_id"] != match.group(1)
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
        if version == 2:
            _validate_lineage(record["lineage"], counts)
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
