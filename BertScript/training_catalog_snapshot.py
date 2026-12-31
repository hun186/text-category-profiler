"""Persistent, immutable summary catalog for explicitly selected offline receipts.

One source scan per snapshot. Reopen a bounded snapshot after restart and
query without revisiting the receipt directories. Snapshot integrity is not
authentication or evidence that the original files have remained unchanged.
"""
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import tempfile
import uuid
from copy import deepcopy

from BertScript.evaluation_legacy_results import _regular_copy_state
from BertScript.evaluation_snapshot import MODEL_TYPES, _digest_json, _hash
from BertScript.training_receipt_reader import (
    MAX_RECEIPTS, MAX_PAGE, _collect_training_receipt_copies, _utc, _nonnegative,
)
from scripts.bl001_stage_sqlite_audit import _has_workpool_ancestor

MAX_BYTES = 4 * 1024 * 1024
_NAME = re.compile(r"training-catalog-([0-9a-f]{32})\.json")
_ID = re.compile(r"[0-9a-f]{32}")
_STATES = {"TRAIN_CALL_ENTERED", "TRAIN_CALL_RETURNED", "TRAIN_CALL_RAISED", "INVALID_RECEIPT"}
_OBSERVATIONS = {"NOT_RECORDED", "NOT_ATTEMPTED", "BASELINE_UNAVAILABLE",
                 "NO_REPORTED_STEP", "PREEXISTING_STEP", "NO_STEP_CHECKPOINT",
                 "CAPTURE_FAILED", "OBSERVED_NEW_STEP_CHECKPOINT"}
_BASE = {"run_id", "status", "integrity", "process_liveness"}
_VALID = _BASE | {
    "model_type", "started_at", "finished_at", "elapsed_seconds", "reported_global_step",
    "train_prepared_rows", "dev_prepared_rows", "ordered_labels_sha256",
    "checkpoint_verified", "optimizer_exposure_verified", "receipt_sha256",
    "checkpoint_observation_status", "checkpoint_manifest_sha256",
}


def _validate_row(row):
    if (not isinstance(row, dict) or not isinstance(row.get("run_id"), str)
            or not _ID.fullmatch(row["run_id"]) or row.get("status") not in _STATES
            or row.get("process_liveness") != "UNKNOWN"):
        raise ValueError("invalid catalog row")
    status = row["status"]
    if status == "INVALID_RECEIPT":
        if set(row) != _BASE or row["integrity"] != "INVALID":
            raise ValueError("invalid corrupt receipt summary")
        return
    if (set(row) != _VALID or row["integrity"] != "INTERNALLY_CONSISTENT"
            or row["model_type"] not in MODEL_TYPES
            or row["checkpoint_verified"] is not False or row["optimizer_exposure_verified"] is not False
            or not _nonnegative(row["train_prepared_rows"]) or row["train_prepared_rows"] == 0
            or not _nonnegative(row["dev_prepared_rows"]) or row["dev_prepared_rows"] > 100000):
        raise ValueError("invalid valid receipt summary")
    _hash(row["ordered_labels_sha256"], "label digest")
    _hash(row["receipt_sha256"], "receipt digest")
    _utc(row["started_at"])
    elapsed, step, finished = (row[key] for key in ("elapsed_seconds", "reported_global_step", "finished_at"))
    if status == "TRAIN_CALL_ENTERED":
        if any(x is not None for x in (elapsed, step, finished)):
            raise ValueError("entered summary has terminal fields")
    else:
        _utc(finished)
        if type(elapsed) not in (int, float) or elapsed < 0 or not math.isfinite(elapsed):
            raise ValueError("invalid summary elapsed time")
        if status == "TRAIN_CALL_RAISED" and step is not None:
            raise ValueError("raised summary has reported step")
        if step is not None and not _nonnegative(step):
            raise ValueError("invalid summary step")
    observed = row["checkpoint_observation_status"]
    manifest = row["checkpoint_manifest_sha256"]
    if observed not in _OBSERVATIONS:
        raise ValueError("invalid checkpoint observation summary")
    if status != "TRAIN_CALL_RETURNED" and observed not in ("NOT_RECORDED", "NOT_ATTEMPTED"):
        raise ValueError("nonreturned summary has checkpoint observation")
    if status == "TRAIN_CALL_RETURNED" and observed == "NOT_ATTEMPTED":
        raise ValueError("returned summary has unattempted observation")
    if observed == "OBSERVED_NEW_STEP_CHECKPOINT":
        _hash(manifest, "checkpoint manifest digest")
        if type(step) is not int or step <= 0:
            raise ValueError("checkpoint summary has invalid step")
    elif manifest is not None:
        raise ValueError("unexpected checkpoint manifest")


def _sort_rows(rows):
    valid = sorted((r for r in rows if r["integrity"] == "INTERNALLY_CONSISTENT"),
                   key=lambda r: r["run_id"])
    valid.sort(key=lambda r: _utc(r["started_at"]), reverse=True)
    return valid + sorted((r for r in rows if r["integrity"] == "INVALID"),
                          key=lambda r: r["run_id"])


def _encode(record):
    return (json.dumps(record, ensure_ascii=True, sort_keys=True,
                       separators=(",", ":"), allow_nan=False) + "\n").encode("ascii")


def _validate(record, snapshot_id):
    if not isinstance(record, dict) or set(record) != {
            "schema_version", "snapshot_id", "created_at", "scope", "rows", "snapshot_sha256"}:
        raise ValueError("invalid catalog snapshot schema")
    if (type(record["schema_version"]) is not int or record["schema_version"] != 1
            or record["snapshot_id"] != snapshot_id or record["scope"] != "OFFLINE_RECEIPT_SUMMARY_SNAPSHOT"
            or record["snapshot_sha256"] != _digest_json({
                k: v for k, v in record.items() if k != "snapshot_sha256"})):
        raise ValueError("catalog snapshot identity or digest mismatch")
    _utc(record["created_at"])
    rows = record["rows"]
    if not isinstance(rows, list) or len(rows) > MAX_RECEIPTS:
        raise ValueError("catalog snapshot row limit")
    seen = set()
    for row in rows:
        _validate_row(row)
        if row["run_id"] in seen:
            raise ValueError("duplicate snapshot run ID")
        seen.add(row["run_id"])
    if _sort_rows(rows) != rows:
        raise ValueError("catalog snapshot order mismatch")
    return record


def create_training_catalog_snapshot(directories, destination):
    """Create a new summary snapshot in a caller-authorized offline directory.

    Never modify receipts, overwrite an earlier snapshot, or scan WorkPool.
    The unique filename is published after full validation and fsync. The
    directory must be cooperative and exclusively controlled by the caller.
    """
    root = Path(destination)
    if root.is_symlink() or not root.is_dir() or _has_workpool_ancestor(root / "snapshot"):
        raise ValueError("independent offline snapshot directory required")
    rows = _collect_training_receipt_copies(directories)
    snapshot_id = uuid.uuid4().hex
    record = {"schema_version": 1, "snapshot_id": snapshot_id,
              "created_at": datetime.now(timezone.utc).isoformat(),
              "scope": "OFFLINE_RECEIPT_SUMMARY_SNAPSHOT", "rows": rows}
    record["snapshot_sha256"] = _digest_json(record)
    _validate(record, snapshot_id)
    raw = _encode(record)
    if len(raw) > MAX_BYTES:
        raise ValueError("catalog snapshot exceeds byte limit")
    final = root / ("training-catalog-" + snapshot_id + ".json")
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="wb", dir=root, prefix=".training-catalog-",
                                         suffix=".tmp", delete=False) as stream:
            temp = Path(stream.name)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        if final.exists() or final.is_symlink():
            raise FileExistsError("catalog snapshot ID collision")
        os.replace(temp, final)
        temp = None
        return final
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


class TrainingCatalogSnapshot:
    """Validated in-memory read model. Open once, then query many times."""
    def __init__(self, record):
        # Do not retain mutable caller-owned dictionaries.
        record = deepcopy(record)
        snapshot_id = record.get("snapshot_id") if isinstance(record, dict) else None
        if not isinstance(snapshot_id, str) or not _ID.fullmatch(snapshot_id):
            raise ValueError("invalid snapshot ID")
        self._record = _validate(record, snapshot_id)
        self._by_id = {r["run_id"]: r for r in self._record["rows"]}

    @classmethod
    def open(cls, path):
        path = Path(path)
        match = _NAME.fullmatch(path.name)
        if match is None:
            raise ValueError("catalog snapshot filename required")
        try:
            before = _regular_copy_state(path)
            with path.open("rb") as stream:
                raw = stream.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise ValueError("catalog snapshot exceeds byte limit")
            record = json.loads(raw)
            if _encode(record) != raw or before != _regular_copy_state(path):
                raise ValueError("noncanonical or changed catalog snapshot")
            _validate(record, match.group(1))
            return cls(record)
        except (OSError, UnicodeError, TypeError, KeyError, RecursionError, OverflowError) as exc:
            raise ValueError("offline catalog snapshot unreadable") from exc

    def get(self, run_id):
        if not isinstance(run_id, str) or not _ID.fullmatch(run_id):
            raise ValueError("invalid training run ID")
        return deepcopy(self._by_id.get(run_id))

    def query(self, *, status=None, model_type=None, offset=0, limit=50):
        if (status is not None and status not in _STATES
                or model_type is not None and model_type not in MODEL_TYPES
                or not _nonnegative(offset) or type(limit) is not int or not 1 <= limit <= MAX_PAGE):
            raise ValueError("invalid catalog snapshot query")
        all_rows = self._record["rows"]
        matches = [r for r in all_rows if (status is None or r["status"] == status)
                   and (model_type is None or r.get("model_type") == model_type)]
        page = matches[offset:offset + limit]
        return {"scope": "OFFLINE_RECEIPT_SUMMARY_SNAPSHOT",
                "snapshot_id": self._record["snapshot_id"],
                "snapshot_sha256": self._record["snapshot_sha256"],
                "created_at": self._record["created_at"],
                "total_receipts": len(all_rows), "matched_receipts": len(matches),
                "invalid_receipts": sum(r["integrity"] == "INVALID" for r in all_rows),
                "offset": offset, "limit": limit,
                "next_offset": offset + len(page) if offset + len(page) < len(matches) else None,
                "rows": deepcopy(page), "source_currentness_verified": False,
                "source_authenticity_verified": False, "process_liveness_verified": False}
