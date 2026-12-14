import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from BertScript.evaluation_snapshot import _digest_json
from BertScript.training_receipt import build_training_receipt, run_training_with_receipt
from BertScript.training_catalog_snapshot import (
    TrainingCatalogSnapshot, create_training_catalog_snapshot, _encode,
)


class TrainingCatalogSnapshotTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.a, self.b, self.out = [self.root / name for name in ("a", "b", "index")]
        for folder in (self.a, self.b, self.out):
            folder.mkdir()

    def create(self, root, model="PytorchMMBERT"):
        prepared = build_training_receipt(labels=["A"], train_rows=[{"labels": 0}],
            dev_rows=[], model_type=model, max_length=256, batch_size=12,
            epochs=3, evaluation_strategy="no", save_only_model=True)
        return run_training_with_receipt(SimpleNamespace(train=lambda: None,
            state=SimpleNamespace(global_step=3)), root, prepared)

    def snapshot(self):
        return create_training_catalog_snapshot([self.a, self.b], self.out)

    def test_two_batches_reopen_without_source_scan_and_filter(self):
        one, two = self.create(self.a), self.create(self.b, "PytorchXLM")
        path = self.snapshot()
        before = path.read_bytes()
        # Simulate source unavailable after index build and a fresh reader.
        one.unlink()
        two.unlink()
        with patch("BertScript.training_catalog_snapshot._collect_training_receipt_copies",
                   side_effect=AssertionError("unexpected source scan")):
            catalog = TrainingCatalogSnapshot.open(path)
            first = catalog.query(limit=1)
            second = catalog.query(offset=1, limit=1)
            self.assertEqual(first["total_receipts"], 2)
            self.assertEqual(first["next_offset"], 1)
            self.assertIsNone(second["next_offset"])
            filtered = catalog.query(model_type="PytorchXLM", status="TRAIN_CALL_RETURNED")
            self.assertEqual(filtered["matched_receipts"], 1)
            self.assertEqual(catalog.get(filtered["rows"][0]["run_id"]), filtered["rows"][0])
            self.assertFalse(filtered["source_currentness_verified"])
        self.assertEqual(path.read_bytes(), before)

    def test_invalid_receipt_and_new_snapshot_no_overwrite(self):
        self.create(self.a)
        bad = self.create(self.b)
        bad.write_bytes(b'{"private":"text"}')
        first = self.snapshot()
        old = first.read_bytes()
        result = TrainingCatalogSnapshot.open(first).query(status="INVALID_RECEIPT")
        self.assertEqual(result["matched_receipts"], 1)
        self.assertNotIn("private", json.dumps(result))
        self.create(self.a)
        second = self.snapshot()
        self.assertNotEqual(first, second)
        self.assertEqual(first.read_bytes(), old)
        self.assertEqual(TrainingCatalogSnapshot.open(second).query()["total_receipts"], 3)

    def test_tamper_and_rehashed_invalid_claims_rejected(self):
        self.create(self.a)
        path = self.snapshot()
        original = path.read_bytes()
        record = json.loads(original)
        record["rows"][0]["train_prepared_rows"] = 9
        path.write_bytes(_encode(record))
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            TrainingCatalogSnapshot.open(path)
        record = json.loads(original)
        record["rows"][0]["checkpoint_verified"] = True
        record.pop("snapshot_sha256")
        record["snapshot_sha256"] = _digest_json(record)
        path.write_bytes(_encode(record))
        with self.assertRaises(ValueError):
            TrainingCatalogSnapshot.open(path)

    def test_returned_rows_are_isolated_and_bounds(self):
        self.create(self.a)
        catalog = TrainingCatalogSnapshot.open(self.snapshot())
        row = catalog.query()["rows"][0]
        run_id = row["run_id"]
        row["train_prepared_rows"] = 999
        self.assertEqual(catalog.get(run_id)["train_prepared_rows"], 1)
        self.assertIsNone(catalog.get("0" * 32))
        for args in ({"limit": 201}, {"offset": -1}, {"status": "RUNNING"}):
            with self.assertRaises(ValueError):
                catalog.query(**args)

    def test_failed_publish_and_duplicate_source_leave_no_new_snapshot(self):
        path = self.create(self.a)
        first = self.snapshot()
        original = first.read_bytes()
        with patch("BertScript.training_catalog_snapshot.os.replace", side_effect=OSError("injected")):
            with self.assertRaises(OSError):
                self.snapshot()
        self.assertEqual(list(self.out.iterdir()), [first])
        self.assertEqual(first.read_bytes(), original)
        (self.b / path.name).write_bytes(path.read_bytes())
        with self.assertRaisesRegex(ValueError, "duplicate training run"):
            self.snapshot()
        self.assertEqual(list(self.out.iterdir()), [first])

    def test_workpool_destination_and_snapshot_size_limit(self):
        root = self.root / "WorkPool_copy"
        root.mkdir()
        with self.assertRaisesRegex(ValueError, "offline snapshot directory"):
            create_training_catalog_snapshot([self.a], root)
        with patch("BertScript.training_catalog_snapshot.MAX_BYTES", 1):
            with self.assertRaisesRegex(ValueError, "byte limit"):
                self.snapshot()
        self.assertEqual(list(self.out.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
