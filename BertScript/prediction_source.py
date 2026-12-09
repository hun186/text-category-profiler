"""Opt-in source capture at classifier load, scoped to one logical dataset.

The logical digest covers ordered rowid, stored truth and exact input bytes,
not the physical SQLite file or original source document. Only a read
transaction is used; caller owns the active stage and its quiescence.
"""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3


def source_line(rowid, truth, digest):
    if type(rowid) is not int:
        raise ValueError("invalid SQLite source rowid")
    if truth is not None and (not isinstance(truth, str) or truth.strip() != truth
                              or any(ord(ch) < 32 or ord(ch) == 127 for ch in truth)):
        raise ValueError("invalid stored truth")
    return (json.dumps([rowid, truth, digest], ensure_ascii=True,
                       separators=(",", ":"), allow_nan=False) + "\n").encode("ascii")


def load_prediction_source(database):
    """Read exact inputs and source rows from the same read transaction.

    Confirm the legacy input scan and Stage 3 full-table scan agree with
    rowid order at load time. Reject ambiguity instead of changing TSV
    semantics. Does not certify that later stages see an unchanged DB.
    """
    path = Path(database)
    if not path.is_file():
        raise ValueError("required prediction database missing")
    inputs, rows = [], []
    digest = hashlib.sha256()
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        table = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='sampleSrc'"
        ).fetchone()
        columns = [row[1] for row in db.execute('PRAGMA table_info("sampleSrc")')]
        if table is None or not {"OutLabel", "text"} <= set(columns):
            raise ValueError("missing prediction source schema")
        if {name.casefold() for name in columns} & {"rowid", "_rowid_", "oid"}:
            raise ValueError("shadowed SQLite rowid is unsupported")
        for rowid, truth, text in db.execute(
                "SELECT rowid, OutLabel, text FROM sampleSrc ORDER BY rowid"):
            if not isinstance(text, str):
                raise ValueError("invalid stored input text")
            input_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
            digest.update(source_line(rowid, truth, input_hash))
            inputs.append(text)
            rows.append((rowid, truth, input_hash))
        if not inputs:
            raise ValueError("required prediction dataset is empty")
        # Check both legacy scans in the same read snapshot. No additional
        # full list of texts is materialized.
        for query, truth_index, text_index in (
                ("SELECT text FROM sampleSrc", None, 0),
                ('SELECT * FROM "sampleSrc"', columns.index("OutLabel"), columns.index("text"))):
            count = 0
            for entry in db.execute(query):
                if (count >= len(inputs) or entry[text_index] != inputs[count]
                        or (truth_index is not None and entry[truth_index] != rows[count][1])):
                    raise ValueError("legacy prediction source order differs")
                count += 1
            if count != len(inputs):
                raise ValueError("legacy prediction source count differs")
    return inputs, rows, digest.hexdigest()
