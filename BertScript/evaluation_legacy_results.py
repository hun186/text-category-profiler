"""Read-only evaluation of historical test.sql3/test_results.tsv copies.

Legacy predictions contain labels, not sample identities. The evaluation is
conditional on an explicitly acknowledged ordering assumption. Never represent
the result as verified model execution or a v1 evaluation snapshot.
"""
from contextlib import closing
import hashlib
from itertools import zip_longest
import json
from pathlib import Path
import sqlite3

from BertScript.evaluation_dataset_inventory import _copy_state, _readonly_uri
from BertScript.evaluation_snapshot import MAX_LABEL_BYTES, _read_labels, _label
from BertScript.training_evaluation import evaluate_training_strata
from scripts.bl001_stage_sqlite_audit import (
    _has_multiple_file_links, _has_workpool_ancestor,
)

MAX_LEGACY_ROWS = 100_000
MAX_RESULT_LINE_BYTES = 4096
LABEL_FILE = "TopicAnalysis_LabelList.txt"
RESULT_FILE = "test_results.tsv"


def _regular_copy_state(path):
    if (_has_workpool_ancestor(path) or path.is_symlink() or not path.is_file()
            or _has_multiple_file_links(path)):
        raise ValueError("independent offline artifact required")
    info = path.stat()
    return (path.resolve(strict=True), info.st_dev, info.st_ino,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _prediction_lines(stream):
    while True:
        raw = stream.readline(MAX_RESULT_LINE_BYTES + 1)
        if not raw:
            return
        if len(raw) > MAX_RESULT_LINE_BYTES:
            raise ValueError("prediction line exceeds byte limit")
        if raw.endswith(b"\n"):
            raw = raw[:-1]
            if raw.endswith(b"\r"):
                raw = raw[:-1]
        # The production classifier emits one literal label per line, not
        # quoted TSV fields or a score column. Reject ambiguous formats.
        yield _label(raw.decode("utf-8"))


def evaluate_legacy_test_copy(directory, *, allow_unverified_order=False):
    """Conditionally evaluate a quiescent copy of three fixed legacy files.

    SQL rowid ascending is an explicit reconstructed order, NOT proof of
    the historical classifier's SELECT order. Caller must be authorized to
    inspect the copy and explicitly acknowledge this limitation.
    """
    if allow_unverified_order is not True:
        raise ValueError("explicit acknowledgement of unverified order required")
    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("offline directory required")
    database = root / "test.sql3"
    results = root / RESULT_FILE
    label_file = root / LABEL_FILE
    try:
        before_db = _copy_state(database)
        before_results = _regular_copy_state(results)
        before_labels = _regular_copy_state(label_file)
        with label_file.open("rb") as stream:
            raw_labels = stream.read(MAX_LABEL_BYTES + 1)
        labels = _read_labels(raw_labels)
        ordered_pair_hash = hashlib.sha256()
        sentinel = object()
        with closing(sqlite3.connect(_readonly_uri(database), uri=True, timeout=1)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            table = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='sampleSrc'"
            ).fetchone()
            columns = {row[1] for row in db.execute('PRAGMA table_info("sampleSrc")')}
            if table is None or not {"OutLabel", "text"} <= columns:
                raise ValueError("missing legacy sampleSrc columns")
            if {name.casefold() for name in columns} & {"rowid", "_rowid_", "oid"}:
                raise ValueError("shadowed SQLite rowid is unsupported")
            total = db.execute("SELECT COUNT(*) FROM sampleSrc").fetchone()[0]
            if total > MAX_LEGACY_ROWS:
                raise ValueError("legacy evaluation row limit exceeded")
            # Check size/type inside SQL before materializing label bytes.
            invalid = db.execute(
                """SELECT 1 FROM sampleSrc
                   WHERE typeof(OutLabel) != 'text'
                      OR length(CAST(OutLabel AS BLOB)) > ?
                   LIMIT 1""", (MAX_RESULT_LINE_BYTES,)
            ).fetchone()
            if invalid is not None:
                raise ValueError("invalid legacy truth label type or length")
            with results.open("rb") as predictions:
                def pairs():
                    source = db.execute(
                        "SELECT rowid, OutLabel FROM sampleSrc ORDER BY rowid"
                    )
                    for stored, predicted in zip_longest(
                            source, _prediction_lines(predictions), fillvalue=sentinel):
                        if stored is sentinel or predicted is sentinel:
                            raise ValueError("RESULT_SAMPLE_COUNT_MISMATCH")
                        rowid, truth = stored
                        truth = _label(truth)
                        encoded = json.dumps([rowid, truth, predicted],
                                             ensure_ascii=True,
                                             separators=(",", ":")).encode("ascii")
                        ordered_pair_hash.update(encoded + b"\n")
                        yield truth, predicted
                report = evaluate_training_strata(
                    labels, pairs(), split="test", unit="fragment",
                    training_counts={})
        if (_copy_state(database) != before_db
                or _regular_copy_state(results) != before_results
                or _regular_copy_state(label_file) != before_labels):
            raise ValueError("legacy copy changed during evaluation")
    except (OSError, sqlite3.Error, RuntimeError, UnicodeError) as exc:
        raise ValueError("offline legacy result copy unreadable") from exc
    if report["total_rows"] != total:
        raise ValueError("RESULT_SAMPLE_COUNT_MISMATCH")
    return {
        "schema_version": 1,
        "scope": "LEGACY_POSITIONAL_DIAGNOSTIC_ONLY",
        "alignment": "ROWID_ASCENDING_ASSUMED_UNVERIFIED",
        "row_count_matches": True,
        "row_alignment_verified": False,
        "ordered_pairs_sha256": ordered_pair_hash.hexdigest(),
        "label_list_bytes_sha256": hashlib.sha256(raw_labels).hexdigest(),
        "model_identity_verified": False,
        "source_artifacts_verified": False,
        "independent_test_verified": False,
        "document_ids_available": False,
        "model_scores_available": False,
        "snapshot_id": None,
        "report": report,
    }
