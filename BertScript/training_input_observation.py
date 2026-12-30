"""Observe the rows and tokenizer output supplied to the opted-in Trainer."""

from collections import Counter
from contextlib import closing
from itertools import islice
from pathlib import Path
import re

from BertScript.dataset_content_fingerprint import OrderedDatasetFingerprint
from BertScript.dataset_content_receipt import PRODUCER_SCOPE, read_content_baseline
from DatasetConverter.sources.sample_sources import open_offline_source_sqlite
from text_category_profiler.filesystem.no_replace import _is_link_or_reparse

DEV_LIMIT = 100_000
_HEX = re.compile(r"[0-9a-f]{64}")


def file_state(path):
    """State of an artifact in the caller's already selected stage directory."""
    if _is_link_or_reparse(path) or not path.is_file():
        raise ValueError("regular stage artifact required")
    info = path.stat()
    if info.st_nlink != 1:
        raise ValueError("independent stage artifact required")
    return path.resolve(strict=True), info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _has_sidecars(path):
    return any(candidate.exists() or candidate.is_symlink()
               for candidate in (Path(str(path) + suffix) for suffix in ("-wal", "-shm", "-journal")))


def scan_sqlite(path, *, optional=False, visit=None, ordered=False):
    path = Path(path)
    if optional and not path.exists() and not path.is_symlink():
        if _has_sidecars(path):
            raise ValueError("sidecar for missing dataset")
        return None, Counter()
    before = file_state(path)
    digest = OrderedDatasetFingerprint()
    counts = Counter()
    with closing(open_offline_source_sqlite(path)) as db:
        table = next((row for row in db.execute("PRAGMA main.table_list")
                      if row[1] == "sampleSrc"), None)
        if table is None or table[2] != "table" or table[4]:
            raise ValueError("SQLite sampleSrc must be a regular rowid table")
        query = "SELECT OutLabel,text FROM sampleSrc"
        if ordered:
            columns = {row[1].casefold() for row in db.execute('PRAGMA table_xinfo("sampleSrc")')}
            if columns & {"rowid", "_rowid_", "oid"}:
                raise ValueError("shadowed SQLite row identifier")
            query += " ORDER BY rowid"
        for index, (label, text) in enumerate(db.execute(query)):
            digest.add(label, text)
            counts[label] += 1
            if visit is not None:
                visit(index, label, text)
    if file_state(path) != before or _has_sidecars(path):
        raise ValueError("dataset changed while observing source rows")
    return digest.finish(), counts


def observe_training_split(path, label_to_id, tokenize, full_length, *, limit=None, optional=False):
    prepared, truncated = [], 0
    consumed = OrderedDatasetFingerprint()

    def prepare(index, label, text):
        nonlocal truncated
        if limit is not None and index >= limit:
            return
        label_index = label_to_id[label]
        encoding = tokenize(text)
        actual_length = len(encoding["input_ids"])
        original_length = full_length(text)
        if actual_length > original_length:
            raise ValueError("inconsistent tokenizer length observation")
        truncated += actual_length < original_length
        consumed.add(label, text)
        prepared.append({"labels": label_index, **encoding})

    full, _ = scan_sqlite(path, optional=optional, visit=prepare)
    if not optional and not prepared:
        raise ValueError("required training dataset is empty")
    loaded = consumed.finish()
    stored = full["rows"] if full else 0
    return prepared, {
        "storage": "PRESENT" if full else "ABSENT", "stored_rows": stored,
        "stored_sha256": full["sha256"] if full else None,
        "loaded_rows": loaded["rows"], "loaded_sha256": loaded["sha256"],
        "truncated_rows": truncated, "excluded_by_limit": stored - loaded["rows"],
    }


def stage1_match(directory, splits):
    root = Path(directory)
    experiment = root / "output-content.json"
    present = list(islice((root / "OnlyForRecord").glob("stage1-output-content-*.json"), 101))
    if experiment.exists() or experiment.is_symlink():
        present.append(experiment)
    if not present:
        return {"status": "UNAVAILABLE"}
    if len(present) > 100:
        return {"status": "AMBIGUOUS"}
    matches = []
    statuses = set()
    for path in present:
        status, baseline = _match_baseline(path, splits)
        statuses.add(status)
        if status == "MATCHED":
            matches.append(baseline)
    if len(matches) > 1 or (not matches and len(statuses) > 1):
        return {"status": "AMBIGUOUS"}
    if not matches:
        return {"status": statuses.pop()}
    baseline = matches[0]
    return {"status": "MATCHED", "content_receipt_sha256": baseline["content_receipt_sha256"],
            "count_receipt_sha256": baseline["count_receipt_sha256"]}


def _match_baseline(path, splits):
    try:
        baseline = read_content_baseline(path, state=file_state)
        if baseline["scope"] != PRODUCER_SCOPE:
            return "UNVERIFIED_PRODUCER", None
        for row in baseline["splits"][:2]:
            seen = splits[row["split"]]
            if (row["declared_rows"], row["sha256"]) != (seen["stored_rows"], seen["stored_sha256"]):
                return "MISMATCH", None
    except (ValueError, OSError):
        return "INVALID", None
    return "MATCHED", baseline


def validate_loaded_data(value, prepared, dev_limit):
    if not isinstance(value, dict) or set(value) != {"splits", "stage1"}:
        raise ValueError("invalid loaded data")
    splits = value["splits"]
    if not isinstance(splits, dict) or set(splits) != {"train", "dev"}:
        raise ValueError("invalid loaded splits")
    for name, row in splits.items():
        if not isinstance(row, dict) or set(row) != {
                "storage", "stored_rows", "stored_sha256", "loaded_rows", "loaded_sha256",
                "truncated_rows", "excluded_by_limit"}:
            raise ValueError("invalid loaded data fields")
        for field in ("stored_rows", "loaded_rows", "truncated_rows", "excluded_by_limit"):
            if type(row[field]) is not int or row[field] < 0:
                raise ValueError("invalid loaded row count")
        stored = row["stored_rows"]
        expected = stored if name == "train" else min(stored, dev_limit)
        if (row["loaded_rows"] != expected or row["excluded_by_limit"] != stored - expected
                or prepared[name]["total_prepared_rows"] != expected or row["truncated_rows"] > expected
                or not isinstance(row["loaded_sha256"], str) or not _HEX.fullmatch(row["loaded_sha256"])):
            raise ValueError("inconsistent loaded row counts")
        if row["storage"] == "ABSENT":
            if (name != "dev" or stored or row["stored_sha256"] is not None
                    or row["loaded_sha256"] != OrderedDatasetFingerprint().finish()["sha256"]):
                raise ValueError("invalid absent split")
        elif (row["storage"] != "PRESENT" or not isinstance(row["stored_sha256"], str)
                or not _HEX.fullmatch(row["stored_sha256"])
                or (expected == stored and row["stored_sha256"] != row["loaded_sha256"])):
            raise ValueError("invalid stored split digest")
    stage = value["stage1"]
    if not isinstance(stage, dict):
        raise ValueError("invalid Stage 1 match")
    if stage.get("status") == "MATCHED":
        if set(stage) != {"status", "count_receipt_sha256", "content_receipt_sha256"} or any(
                not isinstance(stage[field], str) or not _HEX.fullmatch(stage[field])
                for field in ("count_receipt_sha256", "content_receipt_sha256")):
            raise ValueError("invalid matched Stage 1 receipts")
    elif (set(stage) != {"status"}
          or stage["status"] not in ("UNAVAILABLE", "AMBIGUOUS", "UNVERIFIED_PRODUCER", "MISMATCH", "INVALID")):
        raise ValueError("invalid Stage 1 match status")
