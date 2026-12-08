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
    label_space = set(labels)
    model_identity = {
        "model_type": model_type,
        "checkpoint_sha256": _hash(checkpoint_sha256, "checkpoint_sha256"),
        "tokenizer_sha256": _hash(tokenizer_sha256, "tokenizer_sha256"),
        "taxonomy_sha256": _hash(taxonomy_sha256, "taxonomy_sha256"),
        "ordered_label_sha256": _digest_json(labels),
        "label_list_bytes_sha256": _digest_bytes(label_list_bytes),
    }
    run_id = _identifier(run_id, "run_id")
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
