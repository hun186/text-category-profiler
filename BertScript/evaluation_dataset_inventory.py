"""Read-only BL-003 inventory of a quiescent legacy dataset COPY.

The existing DataConverter split outputs contain OutLabel and text, not
authoritative document IDs or actual model-exposure records. Count stored rows
without loading text. Never infer independent documents or training exposure.
"""
from contextlib import closing
from pathlib import Path
import sqlite3

from scripts.bl001_stage_sqlite_audit import (
    _has_multiple_file_links, _has_workpool_ancestor, _readonly_uri,
)

SPLIT_FILES = {"train": "train.sql3", "dev": "dev.sql3", "test": "test.sql3"}
MAX_LABELS = 100_000
MAX_LABEL_BYTES = 4096


def _copy_state(path):
    """Guard cooperative offline copies; not hostile filesystem isolation."""
    if _has_workpool_ancestor(path):
        raise ValueError("WorkPool path not allowed; use an offline copy")
    if path.is_symlink() or not path.is_file() or _has_multiple_file_links(path):
        raise ValueError("database must be an independent regular file")
    if any(p.exists() or p.is_symlink()
           for p in (Path(str(path) + suffix) for suffix in ("-wal", "-shm", "-journal"))):
        raise ValueError("SQLite journal or WAL present")
    info = path.stat()
    if info.st_size < 100:
        raise ValueError("SQLite database empty or truncated")
    return (path.resolve(strict=True), info.st_dev, info.st_ino,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def inspect_legacy_dataset_copy(directory, *, split):
    """Count exact stored labels in the selected split of an offline copy.

    No row text is returned; stored labels are not normalized or mapped to
    a model. NULL, blank, whitespace-padded and non-text labels fail closed.
    Counts include duplicate/augmented rows. No proof of model consumption.
    Caller is responsible for authorized access and a quiescent copy.
    """
    if split not in SPLIT_FILES:
        raise ValueError("unsupported dataset split")
    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("offline directory required")
    path = root / SPLIT_FILES[split]
    try:
        before = _copy_state(path)
        with closing(sqlite3.connect(_readonly_uri(path), uri=True, timeout=1)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            table = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='sampleSrc'"
            ).fetchone()
            columns = {row[1] for row in db.execute('PRAGMA table_info("sampleSrc")')}
            if table is None or not {"OutLabel", "text"} <= columns:
                raise ValueError("missing legacy sampleSrc columns")
            # Explicit binary collation prevents inherited NOCASE grouping.
            # Reject oversized labels before materializing their values.
            invalid = db.execute(
                """SELECT 1 FROM sampleSrc
                   WHERE typeof(OutLabel) != 'text'
                      OR length(CAST(OutLabel AS BLOB)) > ?
                   LIMIT 1""", (MAX_LABEL_BYTES,)
            ).fetchone()
            if invalid is not None:
                raise ValueError("invalid stored label type or byte length")
            total = db.execute("SELECT COUNT(*) FROM sampleSrc").fetchone()[0]
            groups = []
            for label, count in db.execute(
                """SELECT OutLabel COLLATE BINARY, COUNT(*) FROM sampleSrc
                   GROUP BY OutLabel COLLATE BINARY
                   ORDER BY OutLabel COLLATE BINARY LIMIT ?""", (MAX_LABELS + 1,)
            ):
                if len(groups) >= MAX_LABELS:
                    raise ValueError("label count exceeds inventory limit")
                if (not label or label.strip() != label
                        or any(ord(ch) < 32 or ord(ch) == 127 for ch in label)):
                    raise ValueError("invalid stored label")
                groups.append({"label": label, "stored_rows": count})
        if _copy_state(path) != before:
            raise ValueError("database changed during inventory")
    except (OSError, sqlite3.Error, RuntimeError, UnicodeError) as exc:
        raise ValueError("offline dataset copy unreadable") from exc
    if sum(group["stored_rows"] for group in groups) != total:
        raise ValueError("inconsistent stored row counts")
    return {
        "schema_version": 1, "split": split,
        "scope": "OFFLINE_COPY_STORED_ROWS",
        "total_stored_rows": total, "labels": groups,
        "all_stored_rows_counted": True,
        "original_document_counts": None,
        "pre_augmentation_fragment_counts": None,
        "actual_training_row_counts": None,
        "source_artifacts_verified": False,
        "model_consumption_verified": False,
        "independent_test_verified": False,
    }
