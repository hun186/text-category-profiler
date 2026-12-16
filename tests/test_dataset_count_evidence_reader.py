import contextlib
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from BertScript.dataset_count_evidence_reader import (
    read_dataset_count_evidence, reconcile_dataset_count_copy,
)
from DatasetConverter.core.dataset_count_evidence import (
    DatasetCountEvidence, publish_dataset_count_evidence,
)

try:
    import pandas as pd
except ModuleNotFoundError:
    pd = None


def observation(labels):
    rows = [{"label": label, "rows": count, "distinct_source_keys": 1,
             "rows_missing_source_key": 0} for label, count in sorted(labels.items())]
    return {"rows": sum(labels.values()), "distinct_source_keys": len(labels),
            "rows_missing_source_key": 0, "per_label": rows}


class DatasetCountReaderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.record = {
            "schema_version": 1, "scope": "STAGE1_IN_MEMORY_FRAME_COUNTS",
            "observations": {name: observation(counts) for name, counts in {
                "regular_before_dedup": {"A": 3, "B": 2},
                "regular_after_dedup": {"A": 2, "B": 2},
                "train_source": {"A": 1, "B": 1}, "train_output": {"A": 2, "B": 2},
                "dev": {"A": 1}, "test_regular": {"B": 1}, "test_fixed": {"C": 1},
                "test_es": {}, "test_output": {"B": 1, "C": 1}}.items()},
            "removed_duplicate_rows": 1, "augmented_rows": 2,
            "augmentation_per_label": [{"label": "A", "added_rows": 1}, {"label": "B", "added_rows": 1}],
            "source_key_overlaps": [{"left": a, "right": b, "distinct_shared_keys": 0}
                                    for a,b in (("train_source","dev"),("train_source","test_output"),
                                                ("dev","test_output"))],
            "original_document_counts": None, "source_identity_verified": False,
            "independent_test_verified": False, "persisted_rows_verified": False,
            "optimizer_exposure_verified": False,
        }
        self.path = publish_dataset_count_evidence(self.root, self.record)

    def db(self, split, labels):
        with contextlib.closing(sqlite3.connect(self.root / (split + ".sql3"))) as db:
            with db:
                db.execute("CREATE TABLE sampleSrc (OutLabel TEXT, text TEXT)")
                db.executemany("INSERT INTO sampleSrc VALUES (?,?)", [(label, "private input") for label in labels])

    def test_read_and_exact_counts_not_content_identity(self):
        self.db("train", ["A","B","A","B"])
        self.db("dev", ["A"])
        self.db("test", ["B","C"])
        before = {p.name:p.read_bytes() for p in self.root.iterdir()}
        report = reconcile_dataset_count_copy(self.root, self.path)
        self.assertTrue(report["all_three_count_match"])
        self.assertFalse(report["content_identity_verified"])
        self.assertFalse(report["training_lineage_verified"])
        self.assertNotIn("private input", json.dumps(report))
        self.assertEqual(before, {p.name:p.read_bytes() for p in self.root.iterdir()})

    def test_same_total_different_labels_and_missing(self):
        self.db("train", ["A","A","A","B"])
        report = reconcile_dataset_count_copy(self.root, self.path)
        self.assertFalse(report["all_three_count_match"])
        self.assertEqual([r["status"] for r in report["splits"]], ["COUNT_MISMATCH","MISSING","MISSING"])
        self.assertEqual(report["splits"][0]["differences"],
                         [{"label":"A","declared":2,"stored":3},{"label":"B","declared":2,"stored":1}])

    def test_zero_absence_distinct_from_checked_empty(self):
        self.record["observations"]["dev"] = observation({})
        self.record["observations"]["regular_after_dedup"] = observation({"A":1,"B":2})
        self.record["removed_duplicate_rows"] = 2
        path = publish_dataset_count_evidence(self.root, self.record)
        self.db("train", ["A","A","B","B"])
        self.db("test", ["B","C"])
        result = reconcile_dataset_count_copy(self.root, path)
        self.assertEqual(result["splits"][1]["status"], "ZERO_EXPECTED_ABSENT")
        self.assertFalse(result["all_three_count_match"])
        self.db("dev", [])
        self.assertTrue(reconcile_dataset_count_copy(self.root, path)["all_three_count_match"])

    def test_recomputed_hash_does_not_bypass_schema_and_count_checks(self):
        for change in ("claims", "split", "boolean", "overlap"):
            with self.subTest(change=change):
                record = json.loads(self.path.read_bytes())
                record.pop("receipt_sha256")
                if change == "claims":
                    record["source_identity_verified"] = True
                elif change == "split":
                    record["observations"]["dev"] = observation({"B":1})
                elif change == "boolean":
                    record["removed_duplicate_rows"] = True
                else:
                    record["source_key_overlaps"][0]["distinct_shared_keys"] = 999
                raw = json.dumps(record,sort_keys=True,ensure_ascii=True,allow_nan=False).encode("ascii")
                record["receipt_sha256"] = hashlib.sha256(raw).hexdigest()
                path = self.root / "invalid" / self.path.name
                path.parent.mkdir(exist_ok=True)
                path.write_bytes((json.dumps(record,sort_keys=True,ensure_ascii=True,allow_nan=False)+"\n").encode("ascii"))
                with self.assertRaises(ValueError):
                    read_dataset_count_evidence(path)

    @unittest.skipIf(pd is None, "pandas is not installed")
    def test_real_v1_producer_label_contract_roundtrip(self):
        labels = [" A ", "漢" * 2000, "X\tY", "字" * 4096]
        frame = pd.DataFrame({"OutLabel": labels, "file": ["private/source"] * len(labels)})
        empty = frame.iloc[:0]
        producer = DatasetCountEvidence()
        for name, value in {
            "regular_before_dedup": frame, "regular_after_dedup": frame,
            "train_source": frame, "train_output": frame, "dev": empty,
            "test_regular": empty, "test_fixed": empty, "test_es": empty,
            "test_output": empty,
        }.items():
            producer.observe(name, value)
        expected = producer.finish()
        path = publish_dataset_count_evidence(self.root, expected)
        receipt = read_dataset_count_evidence(path)
        self.assertEqual(receipt["observations"], expected["observations"])
        self.assertEqual([r["label"] for r in receipt["observations"]["train_output"]["per_label"]],
                         sorted(labels))
        # SQL inventory remains stricter; receipt validity is not SQL validity.
        self.db("train", labels)
        with self.assertRaisesRegex(ValueError, "invalid stored label"):
            reconcile_dataset_count_copy(self.root, path)
        self.assertEqual(read_dataset_count_evidence(path), receipt)

    @unittest.skipIf(pd is None, "pandas is not installed")
    def test_v1_invalid_labels_still_rejected(self):
        for label in ("", " \t", "A" * 4097, 3, None):
            with self.subTest(label_type=type(label).__name__):
                frame = pd.DataFrame({"OutLabel": [label], "file": ["private/source"]})
                with self.assertRaises(ValueError):
                    DatasetCountEvidence().observe("train_source", frame)
        record = json.loads(self.path.read_bytes())
        record.pop("receipt_sha256")
        for label in ("", " \t", "A" * 4097, 3, None):
            record["observations"]["dev"]["per_label"][0]["label"] = label
            path = publish_dataset_count_evidence(self.root, record)
            with self.assertRaises(ValueError):
                read_dataset_count_evidence(path)

    def test_tamper_and_sqlite_sidecars_fail_closed(self):
        self.db("train", ["A","B","A","B"])
        (self.root / "train.sql3-wal").write_bytes(b"journal")
        with self.assertRaises(ValueError):
            reconcile_dataset_count_copy(self.root, self.path)
        self.path.write_bytes(self.path.read_bytes().replace(b'"augmented_rows": 2', b'"augmented_rows": 3'))
        with self.assertRaises(ValueError):
            read_dataset_count_evidence(self.path)
