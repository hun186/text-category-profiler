import hashlib
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from BertScript.evaluation_legacy_results import evaluate_legacy_test_copy


class LegacyResultEvaluationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "offline"
        self.root.mkdir()
        self.db = self.root / "test.sql3"
        self.pred = self.root / "test_results.tsv"
        self.labels = self.root / "TopicAnalysis_LabelList.txt"
        self.labels.write_bytes(b"B\nA\n")

    def populate(self, rows, predictions):
        with sqlite3.connect(self.db) as db:
            db.execute("CREATE TABLE sampleSrc (OutLabel TEXT, text TEXT)")
            db.executemany("INSERT INTO sampleSrc(rowid, OutLabel, text) VALUES (?, ?, ?)",
                           rows)
        self.pred.write_bytes(predictions)

    def run_copy(self):
        return evaluate_legacy_test_copy(self.root, allow_unverified_order=True)

    def test_real_sqlite_and_literal_results_conditional_report(self):
        self.populate([(20, "B", "same"), (3, "A", "same"), (9, "A", "other"),
                       (30, "outside", "new")], b"A\r\nB\r\nB\r\nA\r\n")
        before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in self.root.iterdir()}
        result = self.run_copy()
        self.assertEqual(result["alignment"], "ROWID_ASCENDING_ASSUMED_UNVERIFIED")
        self.assertFalse(result["row_alignment_verified"])
        self.assertFalse(result["model_identity_verified"])
        self.assertIsNone(result["snapshot_id"])
        self.assertEqual(result["report"]["evaluated_rows"], 3)
        self.assertEqual(result["report"]["out_of_space_rows"], 1)
        self.assertAlmostEqual(result["report"]["accuracy"], 2/3)
        self.assertEqual(result["report"]["model_labels"], ["B", "A"])
        self.assertEqual(result["report"]["training_strata"]["unknown_document_labels"], 2)
        self.assertEqual(result, self.run_copy())
        self.assertEqual(before, {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                  for p in self.root.iterdir()})

    def test_explicit_acknowledgement_and_equal_count_is_not_verification(self):
        self.populate([(1, "A", "one"), (2, "B", "two")], b"A\nB\n")
        with self.assertRaisesRegex(ValueError, "acknowledgement"):
            evaluate_legacy_test_copy(self.root)
        good = self.run_copy()
        self.pred.write_bytes(b"B\nA\n")
        changed = self.run_copy()
        self.assertEqual(good["report"]["accuracy"], 1)
        self.assertEqual(changed["report"]["accuracy"], 0)
        self.assertNotEqual(good["ordered_pairs_sha256"], changed["ordered_pairs_sha256"])
        self.assertFalse(changed["row_alignment_verified"])

    def test_rejects_mismatch_and_invalid_literal_predictions(self):
        self.populate([(1, "A", "one"), (2, "B", "two")], b"A\n")
        for raw in (b"A\n", b"A\nB\nA\n"):
            self.pred.write_bytes(raw)
            with self.assertRaisesRegex(ValueError, "RESULT_SAMPLE_COUNT_MISMATCH"):
                self.run_copy()
        for raw in (b"A\n\n", b"A\nX\n", b"A\t0.9\nB\n", b"A\n\xff\n",
                    b"A\n B\n", b"A\n" + b"x"*4097):
            with self.subTest(raw=raw[:20]):
                self.pred.write_bytes(raw)
                with self.assertRaises(ValueError):
                    self.run_copy()

    def test_rejects_sidecar_invalid_label_list_and_limit(self):
        self.populate([(1, "A", "one"), (2, "B", "two")], b"A\nB\n")
        with patch("BertScript.evaluation_legacy_results.MAX_LEGACY_ROWS", 1):
            with self.assertRaisesRegex(ValueError, "row limit"):
                self.run_copy()
        sidecar = Path(str(self.db) + "-wal")
        sidecar.touch()
        with self.assertRaisesRegex(ValueError, "journal or WAL"):
            self.run_copy()
        sidecar.unlink()
        self.labels.write_bytes(b"A\nA\n")
        with self.assertRaises(ValueError):
            self.run_copy()

    def test_rejects_shadowed_rowid_and_missing_or_linked_files(self):
        with sqlite3.connect(self.db) as db:
            db.execute("CREATE TABLE sampleSrc (rowid TEXT, OutLabel TEXT, text TEXT)")
        self.pred.write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "shadowed"):
            self.run_copy()
        self.pred.unlink()
        with self.assertRaises(ValueError):
            self.run_copy()

    def test_empty_dataset_has_no_evaluable_metric(self):
        self.populate([], b"")
        result = self.run_copy()
        self.assertEqual(result["report"]["total_rows"], 0)
        self.assertIsNone(result["report"]["accuracy"])
        self.assertFalse(result["independent_test_verified"])


if __name__ == "__main__":
    unittest.main()
