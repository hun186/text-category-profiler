"""BL-003 evaluation identity and row evidence, with no filesystem access.

A digest binds the supplied evidence; it does not authenticate its producer
or establish that the checkpoint actually generated the predictions.
"""
import hashlib
import io
import json
import re
from collections.abc import Mapping

from BertScript.training_evaluation import evaluate_training_strata


MAX_LABEL_BYTES = 4 * 1024 * 1024
MAX_ROWS = 100_000
MAX_ID_LENGTH = 256
MAX_LABEL_LENGTH = 512
MODEL_TYPES = ("PytorchMMBERT", "PytorchXLM", "PytorchRBTL3")
ROW_FIELDS = frozenset(("sample_id", "document_id", "input_sha256", "truth", "prediction"))
SHA256 = re.compile(r"[0-9a-f]{64}")


def _digest_bytes(value):
    return hashlib.sha256(value).hexdigest()


def _digest_json(value):
    return _digest_bytes(json.dumps(value, ensure_ascii=True, sort_keys=True,
                                    separators=(",", ":"), allow_nan=False).encode("ascii"))


def _identifier(value, field):
    if (not isinstance(value, str) or not 1 <= len(value) <= MAX_ID_LENGTH
            or value.strip() != value or any(ord(ch) < 32 or ord(ch) == 127 for ch in value)):
        raise ValueError(f"invalid {field}")
    return value


def _hash(value, field):
    if not isinstance(value, str) or not SHA256.fullmatch(value):
        raise ValueError(f"invalid {field}")
    return value


def _label(value):
    if (not isinstance(value, str) or not 1 <= len(value) <= MAX_LABEL_LENGTH
            or value.strip() != value or any(ord(ch) < 32 or ord(ch) == 127 for ch in value)):
        raise ValueError("invalid label")
    return value


def _read_labels(raw):
    if not isinstance(raw, bytes) or not 1 <= len(raw) <= MAX_LABEL_BYTES:
        raise ValueError("invalid LabelList byte length")
    # Match existing loader's UTF-8, universal newlines and line.strip().
    # Reject BOM rather than silently assigning it to the first label.
    if raw.startswith(b"\xef\xbb\xbf"):
        raise ValueError("LabelList BOM is unsupported")
    try:
        labels = [_label(line.strip()) for line in io.StringIO(raw.decode("utf-8"), newline=None)]
    except UnicodeError as exc:
        raise ValueError("invalid LabelList UTF-8") from exc
    if not labels or len(set(labels)) != len(labels):
        raise ValueError("LabelList must contain unique ordered labels")
    return labels


def build_evaluation_snapshot(*, run_id, model_type, checkpoint_sha256,
                              tokenizer_sha256, taxonomy_sha256, label_list_bytes,
                              split, unit, rows, training_counts,
                              document_bounds=(5, 10, 20, 50, 100)):
    """Bind a finite evaluation batch to declared model and input identities.

    The supplied label-list bytes are actually hashed and parsed; other source
    hashes and IDs are claims until checked by an authorized producer. Rows
    have opaque stable sample IDs and optional source document IDs. Input
    hashes describe the supplied model-input representation, not raw text
    unless the producer used that exact representation. No raw text, paths,
    model loading, persistence or independent-test certification here.
    """
    if model_type not in MODEL_TYPES:
        raise ValueError("unsupported model type")
    if split not in ("train", "dev", "test") or unit not in ("fragment", "document"):
        raise ValueError("invalid split or unit")
    labels = _read_labels(label_list_bytes)
    model_identity = {
        "model_type": model_type,
        "checkpoint_sha256": _hash(checkpoint_sha256, "checkpoint_sha256"),
        "tokenizer_sha256": _hash(tokenizer_sha256, "tokenizer_sha256"),
        "taxonomy_sha256": _hash(taxonomy_sha256, "taxonomy_sha256"),
        "ordered_label_sha256": _digest_json(labels),
        "label_list_bytes_sha256": _digest_bytes(label_list_bytes),
    }
    return _assemble_snapshot(run_id, model_identity, labels, split, unit, rows,
                              training_counts, document_bounds)


def _assemble_snapshot(run_id, model_identity, labels, split, unit, rows,
                       training_counts, document_bounds):
    run_id = _identifier(run_id, "run_id")
    label_space = set(labels)
    normalized = []
    seen = set()
    for row in rows:
        if len(normalized) >= MAX_ROWS:
            raise ValueError("evaluation batch exceeds row limit")
        if not isinstance(row, Mapping) or set(row) != ROW_FIELDS:
            raise ValueError("invalid evaluation row fields")
        sample = _identifier(row["sample_id"], "sample_id")
        if sample in seen:
            raise ValueError("duplicate sample_id")
        seen.add(sample)
        document = row["document_id"]
        if document is not None:
            document = _identifier(document, "document_id")
        truth = row["truth"]
        if truth is not None:
            truth = _label(truth)
        prediction = _label(row["prediction"])
        if prediction not in label_space:
            raise ValueError("prediction outside model label space")
        normalized.append({
            "sample_id": sample, "document_id": document,
            "input_sha256": _hash(row["input_sha256"], "input_sha256"),
            "truth": truth, "prediction": prediction,
        })
    normalized.sort(key=lambda row: row["sample_id"])
    # Dataset identity excludes predictions and model identity; it can be
    # matched across models using precisely the same supplied row evidence.
    dataset_rows = [{key: value for key, value in row.items() if key != "prediction"}
                    for row in normalized]
    dataset_id = _digest_json({"schema_version": 1, "split": split,
                               "unit": unit, "rows": dataset_rows})
    report = evaluate_training_strata(
        labels, ((row["truth"], row["prediction"]) for row in normalized),
        split=split, unit=unit, training_counts=training_counts,
        document_bounds=document_bounds)
    document_count = sum(row["document_id"] is not None for row in normalized)
    payload = {
        "schema_version": 1,
        "run_id": run_id,
        "model_identity": model_identity,
        "model_id": _digest_json(model_identity),
        "dataset_id": dataset_id,
        "provenance_status": "CALLER_DECLARED",
        "source_artifacts_verified": False,
        "independent_test_verified": False,
        "document_id_coverage": {
            "known_rows": document_count,
            "unknown_rows": len(normalized) - document_count,
        },
        "rows": normalized,
        "report": report,
    }
    return {"snapshot_id": _digest_json(payload), **payload}


SNAPSHOT_FIELDS = frozenset((
    "schema_version", "snapshot_id", "run_id", "model_identity", "model_id",
    "dataset_id", "provenance_status", "source_artifacts_verified",
    "independent_test_verified", "document_id_coverage", "rows", "report",
))
MODEL_FIELDS = frozenset((
    "model_type", "checkpoint_sha256", "tokenizer_sha256", "taxonomy_sha256",
    "ordered_label_sha256", "label_list_bytes_sha256",
))
SPLITS = ("train", "dev", "test")


def validate_evaluation_snapshot(snapshot):
    """Recompute v1 declared snapshot evidence, not producer authenticity.

    The original raw LabelList and external source bytes are not present.
    Recomputed identity and report agreement only establish self-consistency;
    a caller can create another valid declared snapshot with different data.
    """
    if not isinstance(snapshot, dict) or set(snapshot) != SNAPSHOT_FIELDS:
        raise ValueError("invalid snapshot fields")
    if (type(snapshot["schema_version"]) is not int or snapshot["schema_version"] != 1
            or snapshot["provenance_status"] != "CALLER_DECLARED"
            or snapshot["source_artifacts_verified"] is not False
            or snapshot["independent_test_verified"] is not False):
        raise ValueError("unsupported snapshot provenance or schema")
    rows = snapshot["rows"]
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        raise ValueError("invalid snapshot rows")
    identity = snapshot["model_identity"]
    if (not isinstance(identity, dict) or set(identity) != MODEL_FIELDS
            or identity["model_type"] not in MODEL_TYPES):
        raise ValueError("invalid model identity")
    for field in MODEL_FIELDS - {"model_type"}:
        _hash(identity[field], field)
    try:
        report = snapshot["report"]
        labels = report["model_labels"]
        if not isinstance(labels, list) or not labels or len(labels) > MAX_LABEL_BYTES:
            raise ValueError("invalid model labels")
        if any(_label(label) != label for label in labels) or len(set(labels)) != len(labels):
            raise ValueError("invalid model label order")
        if sum(len(label.encode("utf-8")) + 1 for label in labels) > MAX_LABEL_BYTES + 1:
            raise ValueError("label list exceeds limit")
        if identity["ordered_label_sha256"] != _digest_json(labels):
            raise ValueError("ordered label digest mismatch")
        split, unit = report["split"], report["unit"]
        if split not in SPLITS or unit not in ("fragment", "document"):
            raise ValueError("invalid split or unit")
        bounds = report["training_strata"]["document_bounds"]
        per_label = report["per_label"]
        if (not isinstance(per_label, list) or len(per_label) != len(labels)
                or [row["label"] for row in per_label] != labels):
            raise ValueError("invalid per-label evidence")
        counts = {row["label"]: row["training_counts"] for row in per_label}
        rebuilt = _assemble_snapshot(snapshot["run_id"], dict(identity), labels,
                                     split, unit, rows, counts, bounds)
        # Canonical bytes distinguish e.g. bool from int, and include every
        # field. Recompute the report rather than trusting a claimed metric.
        if _digest_json(snapshot) != _digest_json(rebuilt):
            raise ValueError("snapshot evidence mismatch")
    except (KeyError, TypeError, AttributeError, OverflowError, UnicodeError) as exc:
        raise ValueError("invalid snapshot evidence") from exc
    return rebuilt


def diagnose_cross_split(snapshots):
    """Compare up to three declared snapshots of one fixed model and unit.

    Exact intersection counts use distinct supplied identifiers/digests, not
    row counts or near-duplicate detection. Document IDs must be stable in a
    shared namespace and input hashes must refer to the same representation.
    No overlap is not proof of independence; missing evidence stays visible.
    """
    if not isinstance(snapshots, (list, tuple)) or not 1 <= len(snapshots) <= 3:
        raise ValueError("provide one to three snapshots")
    by_split = {}
    first = None
    for candidate in snapshots:
        item = validate_evaluation_snapshot(candidate)
        report = item["report"]
        split = report["split"]
        if split in by_split:
            raise ValueError("duplicate split")
        training_signature = _digest_json({
            "bounds": report["training_strata"]["document_bounds"],
            "counts": [row["training_counts"] for row in report["per_label"]],
        })
        signature = (item["model_id"], report["unit"], training_signature)
        if first is None:
            first = signature
        elif signature != first:
            raise ValueError("model, unit or training metadata mismatch")
        by_split[split] = item

    summaries = {}
    values = {}
    for split in SPLITS:
        if split not in by_split:
            continue
        item = by_split[split]
        report = item["report"]
        rows = item["rows"]
        values[split] = {
            field: {row[field] for row in rows if row[field] is not None}
            for field in ("sample_id", "document_id", "input_sha256")
        }
        summaries[split] = {
            "snapshot_id": item["snapshot_id"], "dataset_id": item["dataset_id"],
            "run_id": item["run_id"], "total_rows": report["total_rows"],
            "evaluated_rows": report["evaluated_rows"],
            "unlabeled_rows": report["unlabeled_rows"],
            "out_of_space_rows": report["out_of_space_rows"],
            "coverage": report["coverage"], "accuracy": report["accuracy"],
            "macro": report["macro"], "weighted": report["weighted"],
            "document_id_coverage": item["document_id_coverage"],
            "distinct_document_ids": len(values[split]["document_id"]),
        }

    pairs = []
    any_overlap = False
    for index, left in enumerate(SPLITS):
        if left not in values:
            continue
        for right in SPLITS[index + 1:]:
            if right not in values:
                continue
            overlap = {field: len(values[left][field] & values[right][field])
                       for field in values[left]}
            any_overlap = any_overlap or any(overlap.values())
            pairs.append({"left": left, "right": right,
                          "shared_distinct_sample_ids": overlap["sample_id"],
                          "shared_distinct_document_ids": overlap["document_id"],
                          "shared_distinct_input_hashes": overlap["input_sha256"]})

    missing = [split for split in SPLITS if split not in summaries]
    incomplete = bool(missing) or any(
        not item["total_rows"] or item["document_id_coverage"]["unknown_rows"]
        for item in summaries.values())
    status = ("EXACT_OVERLAP_DETECTED" if any_overlap else
              "INCOMPLETE_EVIDENCE" if incomplete else
              "NO_EXACT_OVERLAP_OBSERVED")
    return {
        "schema_version": 1, "model_id": first[0], "unit": first[1],
        "status": status, "missing_splits": missing,
        "document_evidence_incomplete": incomplete,
        "splits": summaries, "pairs": pairs,
        "provenance_status": "CALLER_DECLARED",
        "source_artifacts_verified": False,
        "independent_test_verified": False,
        "near_duplicate_check_performed": False,
    }
