"""Prepare an explicitly selected, local autobiographical Test cohort."""

import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

from BertScript.dataset_content_receipt import _canonical
from BertScript.evaluation_legacy_results import _regular_copy_state
from BertScript.evaluation_snapshot import MAX_LABEL_BYTES, _digest_json, _label, _read_labels
from BertScript.prediction_source import load_prediction_source
from scripts.bl001_stage_sqlite_audit import _has_workpool_ancestor

COHORT_FILE = "autobiographical-cohort.json"
MAX_COHORT_BYTES = 32 * 1024 * 1024
MAX_DOCUMENT_BYTES = 256 * 1024
MAX_DOCUMENTS = 10_000
MAX_RECEIPT_BYTES = 4096


def _payload(labels, count, unlabeled, digest):
    payload = {"schema_version": 1, "scope": "AUTOBIOGRAPHICAL_DOCUMENT_TEST", "documents": count,
               "unlabeled_documents": unlabeled, "source_dataset_sha256": digest,
               "ordered_labels_sha256": _digest_json(labels)}
    return _canonical(dict(payload, receipt_sha256=hashlib.sha256(_canonical(payload)).hexdigest())) + b"\n"


def _read_regular(path, limit):
    path = Path(path)
    state = _regular_copy_state(path)
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit or _regular_copy_state(path) != state:
        raise ValueError("autobiographical input exceeds bounds or changed during read")
    return raw


def verify_cohort(directory, labels, count, unlabeled, source_digest):
    raw = _read_regular(Path(directory) / COHORT_FILE, MAX_RECEIPT_BYTES)
    if raw != _payload(labels, count, unlabeled, source_digest) or not 1 <= count <= MAX_DOCUMENTS:
        raise ValueError("autobiographical cohort does not match the stored Test documents and labels")
    return json.loads(raw)["receipt_sha256"]


def _unique_object(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("duplicate document fields")
    return value


def _documents(manifest):
    raw = _read_regular(manifest, MAX_COHORT_BYTES)
    rows, seen = [], set()
    for line in raw.splitlines():
        value = json.loads(line.decode("utf-8"), object_pairs_hook=_unique_object)
        if not isinstance(value, dict) or set(value) != {"text", "label"}:
            raise ValueError("each JSONL record requires text and a string or null label")
        text, truth = value["text"], value["label"]
        if not isinstance(text, str) or not text.strip() or "\0" in text:
            raise ValueError("autobiographical input must contain nonblank document text")
        encoded = text.encode("utf-8")
        if len(encoded) > MAX_DOCUMENT_BYTES or len(rows) >= MAX_DOCUMENTS:
            raise ValueError("autobiographical document count or byte limit exceeded")
        digest = hashlib.sha256(encoded).digest()
        if digest in seen:
            raise ValueError("duplicate document content")
        seen.add(digest)
        rows.append((None if truth is None else _label(truth), text))
    if not rows:
        raise ValueError("autobiographical cohort must contain a document")
    return rows


def prepare_copy(manifest, label_list, destination):
    """Write exactly one SQLite row per supplied document, without splitting it."""
    output = Path(destination).absolute()
    if output.parent.resolve(strict=True) != output.parent or _has_workpool_ancestor(output / "test.sql3"):
        raise ValueError("use a new independent output directory")
    labels_raw = _read_regular(label_list, MAX_LABEL_BYTES)
    labels = _read_labels(labels_raw)
    rows = _documents(manifest)
    output.mkdir(mode=0o700)
    database = output / "test.sql3"
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("CREATE TABLE sampleSrc (OutLabel TEXT, text TEXT NOT NULL)")
        db.executemany("INSERT INTO sampleSrc VALUES (?, ?)", rows)
    inputs, captured, digest = load_prediction_source(database)
    if len(inputs) != len(rows) or any((row[1], text) != expected
                                      for row, text, expected in zip(captured, inputs, rows, strict=True)):
        raise ValueError("autobiographical copy failed exact readback")
    (output / "TopicAnalysis_LabelList.txt").write_bytes(labels_raw)
    path = output / COHORT_FILE
    with path.open("xb") as stream:
        stream.write(_payload(labels, len(captured), sum(row[1] is None for row in captured), digest))
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, help="Authorized UTF-8 JSONL text with explicit label or null")
    parser.add_argument("--labels", required=True, help="Model's explicit ordered UTF-8 LabelList")
    parser.add_argument("--output", required=True, help="New independent output directory")
    args = parser.parse_args(argv)
    try:
        path = prepare_copy(args.manifest, args.labels, args.output)
    except (ValueError, OSError, sqlite3.Error, RuntimeError, UnicodeError, RecursionError):
        print("ERROR: autobiographical Test cohort preparation failed", file=sys.stderr)
        return 2
    print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
