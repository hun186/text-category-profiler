import hashlib
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from BertScript.prediction_evidence import publish_prediction_evidence
from BertScript.evaluation_content_matched import evaluate_content_matched_copy


class ContentMatchedEvaluationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "test.sql3"
        self.tsv = self.root / "test_results.tsv"
        self.labels = self.root / "TopicAnalysis_LabelList.txt"
        self.labels.write_bytes(b"A\nB\n")

    def create(self, rows, texts, predictions):
        with sqlite3.connect(self.db) as db:
            db.execute("CREATE TABLE sampleSrc (OutLabel TEXT, text TEXT)")
            db.executemany("INSERT INTO sampleSrc VALUES (?, ?)", rows)
        self.tsv.write_bytes(("".join(label + "\n" for label in predictions)).encode())
        return publish_prediction_evidence(
            self.root, inputs=texts, predictions=[{"label": p, "score": .8} for p in predictions],
            ranked=False, result_path=self.tsv, max_length=256)

    def evaluate(self, path):
        return evaluate_content_matched_copy(self.root, path)

    def test_real_copy_full_match_and_metrics(self):
        path = self.create([("A", "中文"), ("B", "two"), ("A", "中文")],
                           ["中文", "two", "中文"], ["A", "A", "B"])
        before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in self.root.iterdir()}
        result = self.evaluate(path)
        self.assertTrue(result["all_input_digests_match"])
        self.assertEqual(result["duplicate_input_rows"], 1)
        self.assertAlmostEqual(result["report"]["accuracy"], 1/3)
        for field in ("row_identity_verified", "truth_provenance_verified",
                      "model_identity_verified", "source_artifacts_verified",
                      "independent_test_verified"):
            self.assertFalse(result[field])
        self.assertIsNone(result["snapshot_id"])
        self.assertEqual(before, {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                  for p in self.root.iterdir()})

    def test_equal_count_wrong_input_order_rejected(self):
        path = self.create([("A", "one"), ("B", "two")], ["two", "one"], ["A", "B"])
        with self.assertRaisesRegex(ValueError, "input digest mismatch"):
            self.evaluate(path)

    def test_duplicate_text_conflicting_truth_rejected(self):
        path = self.create([("A", "same"), ("B", "same")], ["same", "same"], ["A", "B"])
        with self.assertRaisesRegex(ValueError, "conflicting truth"):
            self.evaluate(path)

    def test_truth_change_is_not_authenticated_by_input_digest(self):
        path = self.create([("A", "one")], ["one"], ["A"])
        first = self.evaluate(path)
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE sampleSrc SET OutLabel='B'")
        second = self.evaluate(path)
        self.assertEqual(second["report"]["accuracy"], 0)
        self.assertNotEqual(first["copy_binding_sha256"], second["copy_binding_sha256"])
        self.assertFalse(second["truth_provenance_verified"])

    def test_count_and_label_space_fail_closed(self):
        path = self.create([("A", "one"), ("B", "two")], ["one"], ["A"])
        with self.assertRaisesRegex(ValueError, "count mismatch"):
            self.evaluate(path)
        with sqlite3.connect(self.db) as db:
            db.execute("DELETE FROM sampleSrc WHERE OutLabel='B'")
        self.labels.write_bytes(b"B\n")
        with self.assertRaisesRegex(ValueError, "outside supplied"):
            self.evaluate(path)

    def test_corrupt_evidence_no_partial_report(self):
        path = self.create([("A", "one"), ("B", "two")], ["one", "two"], ["A", "B"])
        path.write_bytes(path.read_bytes()[:-1])
        with self.assertRaises(ValueError):
            self.evaluate(path)

    def test_row_text_limits_and_sidecar(self):
        path = self.create([("A", "one")], ["one"], ["A"])
        with patch("BertScript.evaluation_content_matched.MAX_ROWS", 0):
            with self.assertRaisesRegex(ValueError, "row limit"):
                self.evaluate(path)
        with patch("BertScript.evaluation_content_matched.MAX_TEXT_BYTES", 2):
            with self.assertRaisesRegex(ValueError, "type/length"):
                self.evaluate(path)
        Path(str(self.db) + "-wal").touch()
        with self.assertRaisesRegex(ValueError, "journal or WAL"):
            self.evaluate(path)


if __name__ == "__main__":
    unittest.main()
