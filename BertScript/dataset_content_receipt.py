"""Explicit offline count-bound ordered content baseline; not producer provenance."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys

from BertScript.dataset_content_fingerprint import ALGORITHM, fingerprint_dataset_copy
from BertScript.dataset_count_evidence_reader import reconcile_dataset_count_copy
from BertScript.evaluation_dataset_inventory import SPLIT_FILES, _copy_state
from BertScript.evaluation_legacy_results import _regular_copy_state
from scripts.bl001_stage_sqlite_audit import _has_workpool_ancestor

MAX_RECEIPT_BYTES = 16 * 1024
_HEX = re.compile(r"[0-9a-f]{64}")
_RUN = re.compile(r"[0-9a-f]{32}")
OPERATOR_SCOPE = "OPERATOR_SELECTED_OFFLINE_CONTENT_BASELINE"
PRODUCER_SCOPE = "ISOLATED_STAGE1_OUTPUT_CONTENT"


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False).encode("ascii")


def _seal(value):
    return dict(value, content_receipt_sha256=hashlib.sha256(_canonical(value)).hexdigest())


def _states(root):
    if root.is_symlink() or not root.is_dir() or _has_workpool_ancestor(root / "train.sql3"):
        raise ValueError("private offline directory required")
    states = {}
    for split, name in SPLIT_FILES.items():
        path = root / name
        if path.exists() or path.is_symlink():
            states[split] = _copy_state(path)
        else:
            if any(p.exists() or p.is_symlink() for p in
                   (Path(str(path) + suffix) for suffix in ("-wal", "-shm", "-journal"))):
                raise ValueError("sidecar for absent split")
            states[split] = None
    return states


def _collect(directory, count_evidence_path):
    root = Path(directory)
    count_path = Path(count_evidence_path)
    try:
        before = _states(root)
        evidence_before = _regular_copy_state(count_path)
        counts = reconcile_dataset_count_copy(root, count_path)
        splits = []
        for item in counts["splits"]:
            split = item["split"]
            fingerprint = (fingerprint_dataset_copy(root, split=split)
                           if before[split] is not None else None)
            if fingerprint is not None and fingerprint["rows"] != item["stored_rows"]:
                raise ValueError("inconsistent offline observations")
            splits.append({"split": split, "count_status": item["status"],
                           "declared_rows": item["declared_rows"],
                           "stored_rows": item["stored_rows"],
                           "sha256": fingerprint["sha256"] if fingerprint is not None else None})
        if _states(root) != before or _regular_copy_state(count_path) != evidence_before:
            raise ValueError("offline inputs changed")
        return counts, splits
    except (ValueError, OSError, sqlite3.Error, RuntimeError, UnicodeError):
        raise ValueError("offline dataset observations invalid") from None


def capture_content_baseline(directory, count_evidence_path):
    """Return a sealed baseline only for matching counts or explicit zero absence."""
    return _capture(directory, count_evidence_path, OPERATOR_SCOPE)


def capture_stage1_output(directory, count_evidence_path):
    """Called by the controlled producer on its own freshly written output."""
    return _capture(directory, count_evidence_path, PRODUCER_SCOPE)


def _capture(directory, count_evidence_path, scope):
    counts, splits = _collect(directory, count_evidence_path)
    if any(s["count_status"] not in ("COUNT_MATCH", "ZERO_EXPECTED_ABSENT") for s in splits):
        raise ValueError("baseline count reconciliation failed")
    return _seal({"schema_version": 1, "scope": scope,
                  "algorithm": ALGORITHM, "count_run_id": counts["run_id"],
                  "count_receipt_sha256": counts["receipt_sha256"], "splits": splits,
                  "authenticated_lineage_verified": False, "model_consumption_verified": False,
                  "independent_test_verified": False})


def read_content_baseline(path, *, state=_regular_copy_state):
    """Verify canonical, bounded bytes and exact baseline schema, not authenticity."""
    path = Path(path)
    try:
        before = state(path)
        with path.open("rb") as stream:
            raw = stream.read(MAX_RECEIPT_BYTES + 1)
        if len(raw) > MAX_RECEIPT_BYTES:
            raise ValueError("baseline too large")
        record = json.loads(raw)
        if not isinstance(record, dict) or _canonical(record) + b"\n" != raw:
            raise ValueError("noncanonical baseline")
        if state(path) != before:
            raise ValueError("baseline changed")
        digest = record.pop("content_receipt_sha256", None)
        if digest != hashlib.sha256(_canonical(record)).hexdigest():
            raise ValueError("baseline checksum mismatch")
        flags = ("authenticated_lineage_verified", "model_consumption_verified", "independent_test_verified")
        if (set(record) != {"schema_version", "scope", "algorithm", "count_run_id",
                            "count_receipt_sha256", "splits", *flags}
                or type(record["schema_version"]) is not int or record["schema_version"] != 1
                or record["scope"] not in (OPERATOR_SCOPE, PRODUCER_SCOPE)
                or record["algorithm"] != ALGORITHM
                or not isinstance(record["count_run_id"], str) or not _RUN.fullmatch(record["count_run_id"])
                or not isinstance(record["count_receipt_sha256"], str) or not _HEX.fullmatch(record["count_receipt_sha256"])
                or any(record[k] is not False for k in flags)):
            raise ValueError("invalid baseline contract")
        splits = record["splits"]
        if not isinstance(splits, list) or len(splits) != len(SPLIT_FILES):
            raise ValueError("invalid split set")
        for split, item in zip(SPLIT_FILES, splits):
            if (not isinstance(item, dict) or set(item) != {"split", "count_status", "declared_rows", "stored_rows", "sha256"}
                    or item["split"] != split or type(item["declared_rows"]) is not int
                    or not 0 <= item["declared_rows"] <= 2**63 - 1):
                raise ValueError("invalid split baseline")
            if item["count_status"] == "COUNT_MATCH":
                if (type(item["stored_rows"]) is not int or item["stored_rows"] != item["declared_rows"]
                        or not isinstance(item["sha256"], str) or not _HEX.fullmatch(item["sha256"])):
                    raise ValueError("invalid matched split baseline")
            elif item["count_status"] == "ZERO_EXPECTED_ABSENT":
                if item["declared_rows"] != 0 or item["stored_rows"] is not None or item["sha256"] is not None:
                    raise ValueError("invalid absent split baseline")
            else:
                raise ValueError("invalid baseline count status")
        return dict(record, content_receipt_sha256=digest)
    except (ValueError, OSError, RuntimeError, UnicodeError, TypeError, KeyError, RecursionError, OverflowError):
        raise ValueError("offline content baseline invalid") from None


def compare_content_baseline(directory, count_evidence_path, baseline_path):
    """Compare against a chosen baseline for the same exact aggregate receipt."""
    path = Path(baseline_path)
    try:
        before = _regular_copy_state(path)
        baseline = read_content_baseline(path)
        counts, observed = _collect(directory, count_evidence_path)
        if _regular_copy_state(path) != before:
            raise ValueError("baseline changed during comparison")
        if (baseline["count_run_id"], baseline["count_receipt_sha256"]) != (
                counts["run_id"], counts["receipt_sha256"]):
            raise ValueError("baseline refers to different count receipt")
        result = []
        for expected, actual in zip(baseline["splits"], observed):
            if expected["declared_rows"] != actual["declared_rows"]:
                raise ValueError("baseline declared row count mismatch")
            a, b = expected["sha256"], actual["sha256"]
            if a is None or b is None:
                status = "BOTH_ZERO_EXPECTED_ABSENT" if (
                    expected["count_status"] == actual["count_status"] == "ZERO_EXPECTED_ABSENT") else "NOT_COMPARABLE"
            else:
                status = "ORDERED_CONTENT_MATCH" if (
                    a == b and expected["stored_rows"] == actual["stored_rows"]) else "ORDERED_CONTENT_MISMATCH"
            result.append(dict(actual, baseline_sha256=a, content_status=status))
        return {"schema_version": 1, "scope": "OFFLINE_CONTENT_BASELINE_COMPARISON",
                "baseline_scope": baseline["scope"],
                "count_receipt_sha256": counts["receipt_sha256"],
                "content_receipt_sha256": baseline["content_receipt_sha256"], "splits": result,
                "all_three_content_match": all(s["content_status"] == "ORDERED_CONTENT_MATCH"
                                               and s["count_status"] == "COUNT_MATCH" for s in result),
                "authenticated_lineage_verified": False, "model_consumption_verified": False,
                "independent_test_verified": False}
    except (ValueError, OSError, RuntimeError, UnicodeError):
        raise ValueError("offline content baseline comparison invalid") from None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", required=True)
    parser.add_argument("--count-evidence", required=True)
    parser.add_argument("--baseline")
    args = parser.parse_args(argv)
    try:
        result = (capture_content_baseline(args.directory, args.count_evidence) if args.baseline is None
                  else compare_content_baseline(args.directory, args.count_evidence, args.baseline))
    except (ValueError, OSError, RuntimeError, UnicodeError):
        print("ERROR: offline content baseline validation failed", file=sys.stderr)
        return 2
    print(_canonical(result).decode("ascii"))
    if args.baseline is not None and not result["all_three_content_match"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
