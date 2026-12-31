import contextlib
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from BertScript.dataset_content_receipt import (
    capture_content_baseline, compare_content_baseline, read_content_baseline, main, _seal, _canonical,
)
from DatasetConverter.core.dataset_count_evidence import publish_dataset_count_evidence
from tests.test_dataset_count_evidence_reader import observation


class DatasetContentReceiptTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.reference = self.root / "reference"
        self.candidate = self.root / "candidate"
        self.reference.mkdir()
        self.candidate.mkdir()
        obs = {"regular_before_dedup": {"A": 4}, "regular_after_dedup": {"A": 4},
               "train_source": {"A": 2}, "train_output": {"A": 2}, "dev": {"A": 1},
               "test_regular": {"A": 1}, "test_fixed": {}, "test_es": {}, "test_output": {"A": 1}}
        self.record = {"schema_version": 1, "scope": "STAGE1_IN_MEMORY_FRAME_COUNTS",
                       "observations": {k: observation(v) for k, v in obs.items()},
                       "removed_duplicate_rows": 0, "augmented_rows": 0,
                       "augmentation_per_label": [{"label": "A", "added_rows": 0}],
                       "source_key_overlaps": [{"left": a, "right": b, "distinct_shared_keys": 0}
                                               for a,b in (("train_source","dev"),("train_source","test_output"),("dev","test_output"))],
                       "original_document_counts": None, "source_identity_verified": False,
                       "independent_test_verified": False, "persisted_rows_verified": False,
                       "optimizer_exposure_verified": False}
        self.count = publish_dataset_count_evidence(self.root, self.record)
        for root in (self.reference, self.candidate):
            self.db(root, "train", ["private one", "private two"])
            self.db(root, "dev", ["private dev"])
            self.db(root, "test", ["private test"])
        self.path = self.root / "baseline.json"

    def db(self, root, split, rows):
        path = root / (split + ".sql3")
        path.unlink(missing_ok=True)
        with contextlib.closing(sqlite3.connect(path)) as db:
            with db:
                db.execute("CREATE TABLE sampleSrc (OutLabel TEXT, text TEXT)")
                db.executemany("INSERT INTO sampleSrc VALUES (?,?)", [("A", x) for x in rows])

    def save(self, record):
        self.path.write_bytes(_canonical(record) + bytes([10]))

    def baseline(self):
        result = capture_content_baseline(self.reference, self.count)
        self.save(result)
        return result

    def test_roundtrip_exact_and_read_only(self):
        baseline = self.baseline()
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(read_content_baseline(self.path), baseline)
        result = compare_content_baseline(self.candidate, self.count, self.path)
        self.assertTrue(result["all_three_content_match"])
        self.assertFalse(result["authenticated_lineage_verified"])
        self.assertNotIn("private", json.dumps(result))
        self.assertEqual(before, {p: p.read_bytes() for p in before})

    def test_same_count_replacement_and_reorder(self):
        self.baseline()
        for texts in (["private two", "private one"], ["private one", "replacement"]):
            self.db(self.candidate, "train", texts)
            result = compare_content_baseline(self.candidate, self.count, self.path)
            self.assertEqual(result["splits"][0]["count_status"], "COUNT_MATCH")
            self.assertEqual(result["splits"][0]["content_status"], "ORDERED_CONTENT_MISMATCH")
            self.assertFalse(result["all_three_content_match"])

    def test_count_mismatch_and_missing(self):
        self.baseline()
        self.db(self.candidate, "train", ["private one"])
        (self.candidate / "dev.sql3").unlink()
        result = compare_content_baseline(self.candidate, self.count, self.path)
        self.assertEqual(result["splits"][0]["count_status"], "COUNT_MISMATCH")
        self.assertEqual(result["splits"][1]["content_status"], "NOT_COMPARABLE")
        with self.assertRaises(ValueError):
            capture_content_baseline(self.candidate, self.count)

    def test_zero_absence_not_empty_match(self):
        self.record["observations"]["regular_before_dedup"] = observation({"A": 3})
        self.record["observations"]["regular_after_dedup"] = observation({"A": 3})
        self.record["observations"]["dev"] = observation({})
        self.count = publish_dataset_count_evidence(self.root, self.record)
        for root in (self.reference, self.candidate):
            (root / "dev.sql3").unlink()
        self.baseline()
        result = compare_content_baseline(self.candidate, self.count, self.path)
        self.assertEqual(result["splits"][1]["content_status"], "BOTH_ZERO_EXPECTED_ABSENT")
        self.assertFalse(result["all_three_content_match"])
        self.db(self.candidate, "dev", [])
        result = compare_content_baseline(self.candidate, self.count, self.path)
        self.assertEqual(result["splits"][1]["content_status"], "NOT_COMPARABLE")

    def test_wrong_count_receipt_and_resealed_claim_rejected(self):
        record = self.baseline()
        other = publish_dataset_count_evidence(self.root, self.record)
        with self.assertRaises(ValueError):
            compare_content_baseline(self.candidate, other, self.path)
        record.pop("content_receipt_sha256")
        record["authenticated_lineage_verified"] = True
        self.save(_seal(record))
        with self.assertRaises(ValueError):
            read_content_baseline(self.path)

    def test_resealed_wrong_count_and_malformed_schema(self):
        record = self.baseline()
        record.pop("content_receipt_sha256")
        record["splits"][0]["declared_rows"] = 3
        record["splits"][0]["stored_rows"] = 3
        self.save(_seal(record))
        with self.assertRaises(ValueError):
            compare_content_baseline(self.candidate, self.count, self.path)
        record["splits"][0]["stored_rows"] = True
        self.save(_seal(record))
        with self.assertRaises(ValueError):
            read_content_baseline(self.path)

    def test_cli_sanitized_and_mismatch_exit(self):
        args = ["--directory", str(self.reference), "--count-evidence", str(self.count)]
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(args), 0)
        self.path.write_text(out.getvalue(), encoding="ascii")
        self.db(self.candidate, "train", ["changed", "private two"])
        args = ["--directory", str(self.candidate), "--count-evidence", str(self.count), "--baseline", str(self.path)]
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(args), 1)
        self.assertNotIn("private", out.getvalue())
        with patch("BertScript.dataset_content_receipt.reconcile_dataset_count_copy",
                   side_effect=ValueError("PRIVATE_PAYLOAD")):
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(main(args), 2)
            self.assertEqual(out.getvalue(), "")
            self.assertEqual(err.getvalue().strip(), "ERROR: offline content baseline validation failed")
