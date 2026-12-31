"""Connect an explicitly selected Stage 1 Test to an offline prediction run."""

import hashlib
import json
from pathlib import Path

from BertScript.dataset_content_receipt import PRODUCER_SCOPE, _canonical, read_content_baseline
from BertScript.dataset_content_fingerprint import fingerprint_rows
from BertScript.evaluation_legacy_results import _regular_copy_state

BINDING_FILE = "stage1-test-binding.json"
MAX_BINDING_BYTES = 4096


def select_stage1_test(path, inputs, source_rows):
    baseline = read_content_baseline(path)
    test = next(row for row in baseline["splits"] if row["split"] == "test")
    actual = fingerprint_rows((row[1], text) for row, text in zip(source_rows, inputs, strict=True))
    if (baseline["scope"] != PRODUCER_SCOPE or test["count_status"] != "COUNT_MATCH"
            or (test["stored_rows"], test["sha256"]) != (actual["rows"], actual["sha256"])):
        raise ValueError("explicit Stage 1 Test content does not match the prediction input")
    return {"count_receipt_sha256": baseline["count_receipt_sha256"],
            "content_receipt_sha256": baseline["content_receipt_sha256"], "test_sha256": actual["sha256"]}


def binding_payload(stage1, evaluation):
    core = {key: stage1[key] for key in ("count_receipt_sha256", "content_receipt_sha256", "test_sha256")}
    core.update(schema_version=1, scope="OFFLINE_TEST_PREDICTION_STAGE1_BINDING",
                run_id=evaluation["run_id"], copy_binding_sha256=evaluation["copy_binding_sha256"],
                rows_sha256=evaluation["rows_sha256"],
                manifest_sha256=evaluation["observed_model_manifest"]["manifest_sha256"])
    return _canonical(dict(core, binding_sha256=hashlib.sha256(_canonical(core)).hexdigest())) + b"\n"


def binding_matches(directory, stage1, evaluation):
    path = Path(directory) / BINDING_FILE
    if not path.exists() and not path.is_symlink():
        return False
    try:
        before = _regular_copy_state(path)
        with path.open("rb") as stream:
            raw = stream.read(MAX_BINDING_BYTES + 1)
        return _regular_copy_state(path) == before and raw == binding_payload(stage1, evaluation)
    except (OSError, ValueError, RuntimeError, UnicodeError):
        return False
