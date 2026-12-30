"""Capture persisted output from the producer's own completed Stage 1 writers."""

from collections import Counter
import os
from pathlib import Path
import tempfile

from BertScript.dataset_content_fingerprint import ALGORITHM
from BertScript.dataset_content_receipt import PRODUCER_SCOPE, _canonical, _seal
from BertScript.dataset_count_evidence_reader import read_dataset_count_evidence
from BertScript.training_input_observation import file_state, scan_sqlite


def capture_generated_output(directory, count_path):
    root = Path(directory)
    evidence = read_dataset_count_evidence(count_path, state=file_state)
    splits = []
    for split, stage in (("train", "train_output"), ("dev", "dev"), ("test", "test_output")):
        expected = Counter({row["label"]: row["rows"] for row in evidence["observations"][stage]["per_label"]})
        fingerprint, stored = scan_sqlite(root / f"{split}.sql3", optional=True, ordered=True)
        if stored != expected:
            raise ValueError("generated SQL count differs from Stage 1 evidence")
        splits.append({
            "split": split, "count_status": "COUNT_MATCH" if fingerprint else "ZERO_EXPECTED_ABSENT",
            "declared_rows": sum(expected.values()), "stored_rows": fingerprint["rows"] if fingerprint else None,
            "sha256": fingerprint["sha256"] if fingerprint else None,
        })
    receipt = _seal({"schema_version": 1, "scope": PRODUCER_SCOPE, "algorithm": ALGORITHM,
                     "count_run_id": evidence["run_id"], "count_receipt_sha256": evidence["receipt_sha256"],
                     "splits": splits, "authenticated_lineage_verified": False,
                     "model_consumption_verified": False, "independent_test_verified": False})
    path = root / "OnlyForRecord" / f"stage1-output-content-{evidence['run_id']}.json"
    pending = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".stage1-output-", delete=False) as stream:
            pending = Path(stream.name)
            stream.write(_canonical(receipt) + b"\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(pending, path)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)
    return path
