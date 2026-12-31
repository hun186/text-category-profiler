import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from BertScript.prediction_source import load_prediction_source
from BertScript.prediction_evidence import publish_prediction_evidence, _line
from BertScript.prediction_evidence_reader import inspect_prediction_evidence_copy
from BertScript.evaluation_content_matched import evaluate_content_matched_copy


class PredictionSourceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "test.sql3"
        self.tsv = self.root / "test_results.tsv"
        self.tsv.write_bytes(b"A\nB\n")
        (self.root / "TopicAnalysis_LabelList.txt").write_bytes(b"A\nB\n")
        with sqlite3.connect(self.db) as db:
            db.execute("CREATE TABLE sampleSrc (OutLabel TEXT, text TEXT)")
            db.executemany("INSERT INTO sampleSrc(rowid, OutLabel, text) VALUES (?, ?, ?)",
                           [(9, "B", "two"), (3, "A", "中文")])

    def publish(self):
        inputs, rows, digest = load_prediction_source(self.db)
        return publish_prediction_evidence(self.root, inputs=inputs,
            predictions=[{"label": "A", "score": .8}, {"label": "B", "score": .7}],
            ranked=False, result_path=self.tsv, max_length=256,
            source_rows=rows, source_dataset_sha256=digest)

    def test_actual_load_v2_roundtrip_and_copy_evaluation(self):
        before = self.db.read_bytes()
        path = self.publish()
        result = inspect_prediction_evidence_copy(path, self.tsv)
        self.assertEqual(result["schema_version"], 2)
        self.assertTrue(result["header_digest_bound"])
        self.assertEqual([row["sqlite_rowid"] for row in result["rows"]], [3, 9])
        self.assertEqual([row["stored_truth"] for row in result["rows"]], ["A", "B"])
        self.assertEqual(result["rows"][0]["input_sha256"],
                         hashlib.sha256("中文".encode()).hexdigest())
        self.assertNotIn("中文".encode(), path.read_bytes())
        report = evaluate_content_matched_copy(self.root, path)
        self.assertTrue(report["captured_source_rows_match"])
        self.assertEqual(report["report"]["accuracy"], 1)
        self.assertFalse(report["truth_provenance_verified"])
        self.assertEqual(self.db.read_bytes(), before)

    def test_truth_edit_after_inference_rejected(self):
        path = self.publish()
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE sampleSrc SET OutLabel='B' WHERE rowid=3")
        with self.assertRaisesRegex(ValueError, "captured source row or truth mismatch"):
            evaluate_content_matched_copy(self.root, path)

    def test_header_and_source_digest_checks(self):
        path = self.publish()
        original = path.read_bytes()
        records = [json.loads(line) for line in original.splitlines()]
        records[0]["max_length"] = 128
        path.write_bytes(b"".join(_line(row) for row in records))
        with self.assertRaisesRegex(ValueError, "source or header digest"):
            inspect_prediction_evidence_copy(path, self.tsv)
        records = [json.loads(line) for line in original.splitlines()]
        records[1]["stored_truth"] = "B"
        records[-1]["rows_sha256"] = hashlib.sha256(
            b"".join(_line(row) for row in records[1:-1])).hexdigest()
        path.write_bytes(b"".join(_line(row) for row in records))
        with self.assertRaisesRegex(ValueError, "source or header digest"):
            inspect_prediction_evidence_copy(path, self.tsv)

    def test_invalid_source_does_not_publish(self):
        inputs, rows, digest = load_prediction_source(self.db)
        with self.assertRaisesRegex(ValueError, "source dataset digest"):
            publish_prediction_evidence(self.root, inputs=inputs,
                predictions=[{"label": "A", "score": .8}, {"label": "B", "score": .7}],
                ranked=False, result_path=self.tsv, max_length=256,
                source_rows=rows, source_dataset_sha256="0"*64)
        self.assertFalse(list(self.root.glob("prediction-evidence-*")))

    def test_legacy_covering_index_order_detected(self):
        # A covering text index can make the legacy projection scan differ
        # from rowid order. Force a fixture whose actual plan uses it.
        with sqlite3.connect(self.db) as db:
            db.execute("CREATE INDEX idx_text ON sampleSrc(text)")
            legacy = [row[0] for row in db.execute("SELECT text FROM sampleSrc")]
        if legacy != ["中文", "two"]:
            with self.assertRaisesRegex(ValueError, "legacy prediction source order"):
                load_prediction_source(self.db)
        else:
            self.assertEqual(load_prediction_source(self.db)[0], legacy)

    def test_missing_db_and_shadowed_rowid(self):
        with self.assertRaises(ValueError):
            load_prediction_source(self.root / "missing.sql3")
        self.assertFalse((self.root / "missing.sql3").exists())
        with sqlite3.connect(self.db) as db:
            db.execute("ALTER TABLE sampleSrc ADD COLUMN rowid TEXT")
        with self.assertRaisesRegex(ValueError, "shadowed"):
            load_prediction_source(self.db)


if __name__ == "__main__":
    unittest.main()
