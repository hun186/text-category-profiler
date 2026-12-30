"""Opt-in receipt for prepared Trainer inputs and train() lifecycle.

Counts describe supplied tokenized rows, not independent documents, epochs
actually seen, optimizer exposure, model quality or a completed checkpoint.
"""
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
import time
import uuid

from BertScript.evaluation_snapshot import MODEL_TYPES, _label, _digest_json
from BertScript.training_input_observation import DEV_LIMIT, validate_loaded_data
from BertScript.training_checkpoint_observation import (
    capture_checkpoint_baseline, observe_returned_checkpoint,
)


def _now():
    return datetime.now(timezone.utc).isoformat()


def summarize_prepared_rows(labels, rows):
    counts = Counter()
    for row in rows:
        index = row["labels"]
        if type(index) is not int or not 0 <= index < len(labels):
            raise ValueError("invalid prepared training label index")
        counts[index] += 1
    return {"total_prepared_rows": sum(counts.values()),
            "per_label": [{"label": label, "prepared_rows": counts[i],
                           "original_documents": None, "actual_training_rows": None}
                          for i, label in enumerate(labels)]}


def build_training_receipt(*, labels, train_rows, dev_rows, model_type, max_length,
                           batch_size, epochs, evaluation_strategy, save_only_model, loaded_data=None):
    labels = [_label(label) for label in labels]
    if not labels or len(set(labels)) != len(labels) or model_type not in MODEL_TYPES:
        raise ValueError("invalid training label space or model type")
    if any(type(x) is not int or x <= 0 for x in (max_length, batch_size, epochs)):
        raise ValueError("invalid training configuration")
    if type(save_only_model) is not bool or evaluation_strategy not in ("no", "steps"):
        raise ValueError("invalid Trainer configuration")
    train = summarize_prepared_rows(labels, train_rows)
    dev = summarize_prepared_rows(labels, dev_rows)
    if not train["total_prepared_rows"] or (bool(dev["total_prepared_rows"]) != (evaluation_strategy == "steps")):
        raise ValueError("inconsistent prepared splits")
    if loaded_data is not None:
        validate_loaded_data(loaded_data, {"train": train, "dev": dev}, DEV_LIMIT)
    return {
        "schema_version": 3 if loaded_data is not None else 1,
        **({"loaded_data": loaded_data} if loaded_data is not None else {}), "run_id": uuid.uuid4().hex,
        "scope": "PREPARED_TRAINER_INPUTS", "model_type": model_type,
        "ordered_labels_sha256": _digest_json(labels),
        "configuration": {"max_length": max_length, "batch_size_per_device": batch_size,
                          "requested_epochs": epochs, "evaluation_strategy": evaluation_strategy,
                          "save_only_model": save_only_model, "dev_row_limit": DEV_LIMIT},
        "splits": {"train": train, "dev": dev},
        "source_documents_verified": False, "optimizer_exposure_verified": False,
        "checkpoint_verified": False, "independent_test_verified": False,
    }


def _write_receipt(path, payload):
    record = {**payload, "receipt_sha256": _digest_json(payload)}
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                         dir=path.parent, prefix=".training-evidence-",
                                         suffix=".tmp", delete=False) as stream:
            temp = Path(stream.name)
            json.dump(record, stream, ensure_ascii=True, sort_keys=True, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
        temp = None
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def run_training_with_receipt(trainer, directory, prepared, *, output_dir=None):
    """Track the existing train() call; no separate training lifecycle.

    A started record is not proof a process is still running. Terminal
    receipts are atomically replaced; if publication fails, the prior
    started record remains indeterminate, never silently marked completed.
    """
    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("training evidence directory unavailable")
    run_id = prepared["run_id"]
    if not isinstance(run_id, str) or len(run_id) != 32 or any(ch not in "0123456789abcdef" for ch in run_id):
        raise ValueError("invalid training receipt run ID")
    path = root / ("training-evidence-" + run_id + ".json")
    if path.exists() or path.is_symlink():
        raise FileExistsError("training receipt already exists")
    payload = {**prepared, "status": "TRAIN_CALL_ENTERED", "started_at": _now(),
               "finished_at": None, "elapsed_seconds": None, "reported_global_step": None}
    baseline = None
    if output_dir is not None:
        baseline = capture_checkpoint_baseline(output_dir)
        payload["schema_version"] = max(2, payload["schema_version"])
    if payload["schema_version"] >= 2:
        payload["checkpoint_observation"] = {"status": "NOT_ATTEMPTED", "model_manifest": None}
    _write_receipt(path, payload)
    start = time.monotonic()
    try:
        trainer.train()
    except BaseException as exc:
        payload.update(status="TRAIN_CALL_RAISED", finished_at=_now(),
                       elapsed_seconds=time.monotonic() - start,
                       exception_type=type(exc).__name__)
        try:
            _write_receipt(path, payload)
        except Exception:
            # Keep original training exception, do not log sensitive messages.
            print("Training evidence terminal publication failed; prior receipt indeterminate.")
        raise
    step = getattr(getattr(trainer, "state", None), "global_step", None)
    payload.update(status="TRAIN_CALL_RETURNED", finished_at=_now(),
                   elapsed_seconds=time.monotonic() - start,
                   reported_global_step=step if type(step) is int and step >= 0 else None)
    if payload["schema_version"] >= 2:
        payload["checkpoint_observation"] = observe_returned_checkpoint(
            output_dir, baseline, payload["reported_global_step"], prepared)
    _write_receipt(path, payload)
    return path
