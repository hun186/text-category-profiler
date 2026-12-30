"""Read-only catalog of explicitly selected offline training receipt copies.

Integrity and schema checks do not authenticate the producer or establish
process liveness, optimizer exposure, checkpoint identity or model quality.
"""
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re

from BertScript.evaluation_legacy_results import _regular_copy_state
from BertScript.evaluation_snapshot import MODEL_TYPES, _label, _digest_json
from BertScript.training_input_observation import validate_loaded_data
from BertScript.training_checkpoint_observation import validate_checkpoint_observation
from scripts.bl001_stage_sqlite_audit import _has_workpool_ancestor

MAX_BYTES = 16 * 1024 * 1024
MAX_LABELS = 100_000
MAX_DIRECTORIES = 64
MAX_ENTRIES = 10_000
MAX_RECEIPTS = 1000
MAX_PAGE = 200
_NAME = re.compile(r"training-evidence-([0-9a-f]{32})\.json")
_FLAGS = {"source_documents_verified", "optimizer_exposure_verified",
          "checkpoint_verified", "independent_test_verified"}
_STATES = ("TRAIN_CALL_ENTERED", "TRAIN_CALL_RETURNED", "TRAIN_CALL_RAISED")
_FIELDS = {"schema_version", "run_id", "scope", "model_type",
           "ordered_labels_sha256", "configuration", "splits", "status",
           "started_at", "finished_at", "elapsed_seconds", "reported_global_step"} | _FLAGS
_CONFIG = {"max_length", "batch_size_per_device", "requested_epochs",
           "evaluation_strategy", "save_only_model", "dev_row_limit"}


def _nonnegative(value):
    return type(value) is int and value >= 0


def _utc(value):
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError("invalid receipt timestamp")
    timestamp = datetime.fromisoformat(value)
    if timestamp.tzinfo is None or timestamp.utcoffset() != timezone.utc.utcoffset(None):
        raise ValueError("receipt timestamp must be UTC")
    return timestamp


def _split(value):
    if (not isinstance(value, dict) or set(value) != {"total_prepared_rows", "per_label"}
            or not _nonnegative(value["total_prepared_rows"])):
        raise ValueError("invalid prepared split")
    rows = value["per_label"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_LABELS:
        raise ValueError("invalid prepared label count")
    labels, total = [], 0
    for row in rows:
        if (not isinstance(row, dict) or set(row) != {"label", "prepared_rows",
                                                     "original_documents", "actual_training_rows"}
                or not _nonnegative(row["prepared_rows"])
                or row["original_documents"] is not None or row["actual_training_rows"] is not None):
            raise ValueError("invalid prepared label record")
        labels.append(_label(row["label"]))
        total += row["prepared_rows"]
    if len(set(labels)) != len(labels) or total != value["total_prepared_rows"]:
        raise ValueError("prepared counts or label uniqueness mismatch")
    return labels, total


def read_training_receipt_copy(path):
    """Return one verified-internal receipt from a quiescent offline copy."""
    path = Path(path)
    match = _NAME.fullmatch(path.name)
    if match is None:
        raise ValueError("training receipt filename required")
    try:
        before = _regular_copy_state(path)
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError("training receipt exceeds byte limit")
        record = json.loads(raw)
        canonical = (json.dumps(record, ensure_ascii=True, sort_keys=True,
                                allow_nan=False) + "\n").encode("ascii")
        if not isinstance(record, dict) or canonical != raw:
            raise ValueError("noncanonical training receipt")
        if _regular_copy_state(path) != before:
            raise ValueError("training receipt changed during read")
        digest = record.pop("receipt_sha256", None)
        if digest != _digest_json(record):
            raise ValueError("training receipt digest mismatch")
        state = record.get("status")
        expected = _FIELDS | ({"exception_type"} if state == "TRAIN_CALL_RAISED" else set())
        version = record.get("schema_version")
        if type(version) is not int or version not in (1, 2, 3):
            raise ValueError("unsupported training receipt version")
        if version >= 2:
            expected = expected | {"checkpoint_observation"}
        if version == 3:
            expected = expected | {"loaded_data"}
        if (set(record) != expected or state not in _STATES
                or record["run_id"] != match.group(1)
                or record["scope"] != "PREPARED_TRAINER_INPUTS"
                or record["model_type"] not in MODEL_TYPES
                or any(record[key] is not False for key in _FLAGS)):
            raise ValueError("invalid training receipt schema or claims")
        config = record["configuration"]
        if (not isinstance(config, dict) or set(config) != _CONFIG
                or any(not _nonnegative(config[key]) or config[key] == 0 for key in
                       ("max_length", "batch_size_per_device", "requested_epochs"))
                or config["evaluation_strategy"] not in ("no", "steps")
                or type(config["save_only_model"]) is not bool
                or type(config["dev_row_limit"]) is not int or config["dev_row_limit"] != 100000):
            raise ValueError("invalid training receipt configuration")
        splits = record["splits"]
        if not isinstance(splits, dict) or set(splits) != {"train", "dev"}:
            raise ValueError("invalid training splits")
        train_labels, train_total = _split(splits["train"])
        dev_labels, dev_total = _split(splits["dev"])
        if (train_labels != dev_labels or _digest_json(train_labels) != record["ordered_labels_sha256"]
                or not train_total or dev_total > config["dev_row_limit"]
                or bool(dev_total) != (config["evaluation_strategy"] == "steps")):
            raise ValueError("inconsistent prepared splits")
        if version == 3:
            validate_loaded_data(record["loaded_data"], splits, config["dev_row_limit"])
        _utc(record["started_at"])
        elapsed, step, finished = (record[key] for key in
                                   ("elapsed_seconds", "reported_global_step", "finished_at"))
        if state == "TRAIN_CALL_ENTERED":
            if elapsed is not None or step is not None or finished is not None:
                raise ValueError("entered receipt contains terminal fields")
        else:
            _utc(finished)
            if type(elapsed) not in (int, float) or elapsed < 0 or not math.isfinite(elapsed):
                raise ValueError("invalid elapsed time")
            if state == "TRAIN_CALL_RAISED":
                if step is not None or not isinstance(record["exception_type"], str) or not record["exception_type"].isidentifier():
                    raise ValueError("invalid exception receipt")
            elif step is not None and not _nonnegative(step):
                raise ValueError("invalid reported global step")
        if version >= 2:
            validate_checkpoint_observation(record["checkpoint_observation"], record)
    except (OSError, UnicodeError, RecursionError, OverflowError, TypeError, KeyError) as exc:
        raise ValueError("offline training receipt unreadable") from exc
    return {**record, "receipt_sha256": digest}


def catalog_training_receipt_copies(directories, *, offset=0, limit=50):
    """List multiple explicit offline log directories, without recursion.

    Validate all candidates before pagination. Invalid candidates appear as
    INVALID_RECEIPT with no untrusted payload or absolute path. Duplicate
    run IDs reject the catalog rather than silently select a copy.
    """
    if not _nonnegative(offset) or type(limit) is not int or not 1 <= limit <= MAX_PAGE:
        raise ValueError("invalid training catalog request")
    ordered = _collect_training_receipt_copies(directories)
    valid_count = sum(row["integrity"] == "INTERNALLY_CONSISTENT" for row in ordered)
    page = ordered[offset:offset + limit]
    return {"schema_version": 1, "scope": "OFFLINE_RECEIPT_CATALOG",
            "total_receipts": len(ordered), "valid_receipts": valid_count,
            "invalid_receipts": len(ordered) - valid_count, "offset": offset, "limit": limit,
            "next_offset": offset + len(page) if offset + len(page) < len(ordered) else None,
            "rows": page, "source_authenticity_verified": False,
            "process_liveness_verified": False}


def _collect_training_receipt_copies(directories):
    """Collect bounded summaries in one pass, with the same offline guards."""
    if not isinstance(directories, (tuple, list)) or not 1 <= len(directories) <= MAX_DIRECTORIES:
        raise ValueError("invalid training catalog directories")
    roots, seen = set(), set()
    entries = []
    scanned = 0
    for directory in directories:
        root = Path(directory)
        if root.is_symlink() or not root.is_dir() or _has_workpool_ancestor(root / "receipt"):
            raise ValueError("independent offline log directory required")
        resolved = root.resolve(strict=True)
        if resolved in roots:
            raise ValueError("duplicate catalog directory")
        roots.add(resolved)
        with os.scandir(root) as iterator:
            for entry in iterator:
                scanned += 1
                if scanned > MAX_ENTRIES:
                    raise ValueError("catalog directory entry limit exceeded")
                path = root / entry.name
                match = _NAME.fullmatch(path.name)
                if match is None:
                    continue
                run_id = match.group(1)
                if run_id in seen:
                    raise ValueError("duplicate training run ID")
                seen.add(run_id)
                if len(seen) > MAX_RECEIPTS:
                    raise ValueError("catalog receipt limit exceeded")
                try:
                    item = read_training_receipt_copy(path)
                except ValueError:
                    entries.append({"run_id": run_id, "status": "INVALID_RECEIPT",
                                    "integrity": "INVALID", "process_liveness": "UNKNOWN"})
                    continue
                observation = item.get("checkpoint_observation", {"status": "NOT_RECORDED", "model_manifest": None})
                manifest = observation["model_manifest"]
                entries.append({
                    "run_id": run_id, "status": item["status"],
                    "integrity": "INTERNALLY_CONSISTENT", "process_liveness": "UNKNOWN",
                    "model_type": item["model_type"], "started_at": item["started_at"],
                    "finished_at": item["finished_at"], "elapsed_seconds": item["elapsed_seconds"],
                    "reported_global_step": item["reported_global_step"],
                    "train_prepared_rows": item["splits"]["train"]["total_prepared_rows"],
                    "dev_prepared_rows": item["splits"]["dev"]["total_prepared_rows"],
                    "ordered_labels_sha256": item["ordered_labels_sha256"],
                    "checkpoint_verified": False, "optimizer_exposure_verified": False,
                    "receipt_sha256": item["receipt_sha256"],
                    "checkpoint_observation_status": observation["status"],
                    "checkpoint_manifest_sha256": manifest["manifest_sha256"] if manifest else None,
                })
    valid = [x for x in entries if x["integrity"] == "INTERNALLY_CONSISTENT"]
    invalid = [x for x in entries if x["integrity"] == "INVALID"]
    valid.sort(key=lambda x: x["run_id"])
    valid.sort(key=lambda x: _utc(x["started_at"]), reverse=True)
    ordered = valid + sorted(invalid, key=lambda x: x["run_id"])
    return ordered
