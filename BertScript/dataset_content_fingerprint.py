"""Streaming logical fingerprint for explicitly selected offline dataset copies.

Hash exact ordered (OutLabel, text) UTF-8 fields with length framing. Rowid
defines SQLite read order but is not itself hashed. No normalization, raw text
output, individual row hashes, or inference about model consumption/provenance.
This is not the prediction-source rowid-aware digest or a physical file hash.
"""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import struct
import sys

from BertScript.evaluation_dataset_inventory import (
    SPLIT_FILES, MAX_LABEL_BYTES, _copy_state,
)
from scripts.bl001_stage_sqlite_audit import _readonly_uri

ALGORITHM = "sha256-ordered-label-text-utf8-v1"
MAX_TEXT_BYTES = 16 * 1024 * 1024
_DOMAIN = b"TCP:ordered-label-text:utf8:v1\x00"


class OrderedDatasetFingerprint:
    """Incrementally hash ordered rows within an existing SQLite observation."""

    def __init__(self):
        self._digest = hashlib.sha256(_DOMAIN)
        self._rows = 0

    def add(self, label, text):
        if (not isinstance(label, str) or not label or label.strip() != label
                or any(ord(c) < 32 or ord(c) == 127 for c in label)
                or len(label) > MAX_LABEL_BYTES or not isinstance(text, str)
                or len(text) > MAX_TEXT_BYTES):
            raise ValueError("invalid fingerprint row")
        try:
            label_bytes = label.encode("utf-8")
            text_bytes = text.encode("utf-8")
        except UnicodeError:
            raise ValueError("invalid fingerprint UTF-8") from None
        if len(label_bytes) > MAX_LABEL_BYTES or len(text_bytes) > MAX_TEXT_BYTES:
            raise ValueError("fingerprint field exceeds byte limit")
        self._digest.update(struct.pack(">Q", len(label_bytes)))
        self._digest.update(label_bytes)
        self._digest.update(struct.pack(">Q", len(text_bytes)))
        self._digest.update(text_bytes)
        self._rows += 1

    def finish(self):
        return {"algorithm": ALGORITHM, "rows": self._rows, "sha256": self._digest.hexdigest()}


def fingerprint_rows(rows):
    """Consume one iterable once; memory is bounded by one row and hash state."""
    fingerprint = OrderedDatasetFingerprint()
    for label, text in rows:
        fingerprint.add(label, text)
    return fingerprint.finish()


def fingerprint_dataset_copy(directory, *, split):
    """Read exact fields in SQLite rowid order from a quiescent private copy."""
    if split not in SPLIT_FILES:
        raise ValueError("unsupported dataset split")
    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("offline dataset directory required")
    path = root / SPLIT_FILES[split]
    try:
        before = _copy_state(path)
        with closing(sqlite3.connect(_readonly_uri(path), uri=True, timeout=1)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA temp_store=MEMORY")
            # Do not allow views, virtual tables, WITHOUT ROWID or shadowed rowids.
            table = next((row for row in db.execute("PRAGMA main.table_list")
                          if row[1] == "sampleSrc"), None)
            columns = {row[1] for row in db.execute('PRAGMA main.table_xinfo("sampleSrc")')}
            if (table is None or table[2] != "table" or table[4] != 0
                    or not {"OutLabel", "text"} <= columns
                    or {c.casefold() for c in columns} & {"rowid", "_rowid_", "oid"}):
                raise ValueError("unsupported fingerprint SQLite schema")
            # CASE guards oversized/non-text values before Python materializes
            # them. SQLite's native encoding may be UTF-16, so use a 2x
            # preliminary byte cap; fingerprint_rows enforces UTF-8 limits.
            cursor = db.execute(
                """SELECT
                CASE WHEN typeof(OutLabel)='text' AND length(CAST(OutLabel AS BLOB)) <= ?
                     THEN OutLabel ELSE NULL END,
                CASE WHEN typeof(text)='text' AND length(CAST(text AS BLOB)) <= ?
                     THEN text ELSE NULL END
                FROM main.sampleSrc ORDER BY rowid""",
                (2 * MAX_LABEL_BYTES, 2 * MAX_TEXT_BYTES))
            result = fingerprint_rows(cursor)
        if _copy_state(path) != before:
            raise ValueError("dataset copy changed during fingerprint")
    except (OSError, sqlite3.Error, RuntimeError, UnicodeError):
        # SQLite decoding errors may contain private field bytes. Do not
        # expose underlying exception messages in a public traceback.
        raise ValueError("offline fingerprint copy unreadable") from None
    return dict(result, schema_version=1, split=split,
                scope="OFFLINE_ORDERED_LOGICAL_ROWS",
                source_identity_verified=False, model_consumption_verified=False,
                independent_test_verified=False)


def compare_dataset_copies(reference_directory, candidate_directory, *, split):
    """Compare two operator-selected copies; neither is an authenticated source."""
    if split not in SPLIT_FILES:
        raise ValueError("unsupported dataset split")
    paths = [Path(directory) / SPLIT_FILES[split]
             for directory in (reference_directory, candidate_directory)]
    before = [_copy_state(path) for path in paths]
    reference = fingerprint_dataset_copy(reference_directory, split=split)
    candidate = fingerprint_dataset_copy(candidate_directory, split=split)
    if [_copy_state(path) for path in paths] != before:
        raise ValueError("dataset copies changed during comparison")
    matched = (reference["rows"], reference["sha256"]) == (candidate["rows"], candidate["sha256"])
    return {"schema_version": 1, "split": split, "algorithm": ALGORITHM,
            "status": "ORDERED_CONTENT_MATCH" if matched else "ORDERED_CONTENT_MISMATCH",
            "reference": reference, "candidate": candidate,
            "authenticated_lineage_verified": False,
            "model_consumption_verified": False, "independent_test_verified": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", required=True)
    parser.add_argument("--split", choices=tuple(SPLIT_FILES), required=True)
    parser.add_argument("--reference-directory")
    args = parser.parse_args(argv)
    try:
        result = (fingerprint_dataset_copy(args.directory, split=args.split)
                  if args.reference_directory is None else compare_dataset_copies(
                      args.reference_directory, args.directory, split=args.split))
    except (ValueError, OSError, sqlite3.Error, RuntimeError, UnicodeError):
        # Do not print arbitrary exception text or paths even if a lower
        # layer changes its error handling. No partial success JSON.
        print("ERROR: offline dataset fingerprint validation failed", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True, ensure_ascii=True, allow_nan=False))
    return 1 if result.get("status") == "ORDERED_CONTENT_MISMATCH" else 0


if __name__ == "__main__":
    raise SystemExit(main())
