import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from BertScript.evaluation_snapshot import _digest_json
from BertScript.training_receipt import build_training_receipt, run_training_with_receipt, _write_receipt
from BertScript.training_receipt_reader import read_training_receipt_copy, catalog_training_receipt_copies


class TrainingReceiptReaderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.a, self.b = self.root / "batch-a", self.root / "batch-b"
        self.a.mkdir()
        self.b.mkdir()

    def create(self, root, fail=False):
        item = build_training_receipt(labels=["A", "B"], train_rows=[{"labels": 0}],
            dev_rows=[], model_type="PytorchMMBERT", max_length=256, batch_size=12,
            epochs=3, evaluation_strategy="no", save_only_model=True)
        def train():
            if fail:
                raise RuntimeError("private")
        trainer = SimpleNamespace(train=train, state=SimpleNamespace(global_step=3))
        if fail:
            with self.assertRaises(RuntimeError):
                run_training_with_receipt(trainer, root, item)
            return root / ("training-evidence-" + item["run_id"] + ".json")
        return run_training_with_receipt(trainer, root, item)

    def test_real_writer_and_multiple_directory_catalog(self):
        a, b = self.create(self.a), self.create(self.b, fail=True)
        before = [a.read_bytes(), b.read_bytes()]
        item = read_training_receipt_copy(a)
        self.assertEqual(item["status"], "TRAIN_CALL_RETURNED")
        self.assertEqual(item["splits"]["train"]["total_prepared_rows"], 1)
        self.assertEqual(read_training_receipt_copy(b)["status"], "TRAIN_CALL_RAISED")
        first = catalog_training_receipt_copies([self.a, self.b], limit=1)
        second = catalog_training_receipt_copies([self.a, self.b], offset=1, limit=1)
        self.assertEqual(first["valid_receipts"], 2)
        self.assertEqual(first["next_offset"], 1)
        self.assertEqual({first["rows"][0]["status"], second["rows"][0]["status"]},
                         {"TRAIN_CALL_RETURNED", "TRAIN_CALL_RAISED"})
        self.assertIsNone(second["next_offset"])
        self.assertFalse(first["process_liveness_verified"])
        self.assertEqual([a.read_bytes(), b.read_bytes()], before)

    def test_entered_is_unknown_not_running(self):
        path = self.create(self.a)
        record = read_training_receipt_copy(path)
        record.pop("receipt_sha256")
        record.update(status="TRAIN_CALL_ENTERED", finished_at=None, elapsed_seconds=None,
                      reported_global_step=None)
        _write_receipt(path, record)
        row = catalog_training_receipt_copies([self.a])["rows"][0]
        self.assertEqual(row["status"], "TRAIN_CALL_ENTERED")
        self.assertEqual(row["process_liveness"], "UNKNOWN")

    def test_corruption_is_visible_without_payload(self):
        good, bad = self.create(self.a), self.create(self.b)
        bad.write_bytes(b'{"secret":"private"}')
        result = catalog_training_receipt_copies([self.a, self.b])
        self.assertEqual(result["valid_receipts"], 1)
        self.assertEqual(result["invalid_receipts"], 1)
        self.assertEqual(result["rows"][-1]["status"], "INVALID_RECEIPT")
        self.assertNotIn("private", json.dumps(result))
        self.assertNotIn(str(self.root), json.dumps(result))

    def test_rehashed_invalid_claims_and_counts_rejected(self):
        path = self.create(self.a)
        original = path.read_bytes()
        for change in ("flag", "count", "order", "time", "step"):
            path.write_bytes(original)
            record = read_training_receipt_copy(path)
            record.pop("receipt_sha256")
            if change == "flag":
                record["checkpoint_verified"] = True
            elif change == "count":
                record["splits"]["train"]["per_label"][0]["prepared_rows"] = 99
            elif change == "order":
                record["splits"]["dev"]["per_label"].reverse()
            elif change == "time":
                record["started_at"] = "2026-01-01T00:00:00"
            else:
                record["reported_global_step"] = True
            _write_receipt(path, record)
            with self.subTest(change=change), self.assertRaises(ValueError):
                read_training_receipt_copy(path)

    def test_duplicate_ids_and_explicit_bounds(self):
        path = self.create(self.a)
        (self.b / path.name).write_bytes(path.read_bytes())
        with self.assertRaisesRegex(ValueError, "duplicate training run"):
            catalog_training_receipt_copies([self.a, self.b])
        with self.assertRaises(ValueError):
            catalog_training_receipt_copies([self.a, self.a])
        with self.assertRaises(ValueError):
            catalog_training_receipt_copies([self.a], limit=201)
        with patch("BertScript.training_receipt_reader.MAX_BYTES", 10):
            with self.assertRaisesRegex(ValueError, "byte limit"):
                read_training_receipt_copy(path)
        with patch("BertScript.training_receipt_reader.MAX_RECEIPTS", 0):
            with self.assertRaisesRegex(ValueError, "receipt limit"):
                catalog_training_receipt_copies([self.a])

    def test_streaming_entry_limit_stops_at_first_excess_and_closes_iterator(self):
        consumed = []
        closed = []
        class Scan:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                closed.append(True)
            def __iter__(self):
                for i in range(10):
                    consumed.append(i)
                    if i > 2:
                        raise AssertionError("enumerated beyond first excess entry")
                    yield SimpleNamespace(name=f"unrelated-{i}.txt")
        with patch("BertScript.training_receipt_reader.os.scandir", return_value=Scan()) as scan:
            with patch("BertScript.training_receipt_reader.MAX_ENTRIES", 2):
                with self.assertRaisesRegex(ValueError, "directory entry limit"):
                    catalog_training_receipt_copies([self.a])
        scan.assert_called_once_with(self.a)
        self.assertEqual(consumed, [0, 1, 2])
        self.assertEqual(closed, [True])

    def test_entry_limit_counts_across_directories_and_exact_boundary(self):
        (self.a / "unrelated-a.txt").touch()
        (self.b / "unrelated-b.txt").touch()
        with patch("BertScript.training_receipt_reader.MAX_ENTRIES", 2):
            self.assertEqual(catalog_training_receipt_copies([self.a, self.b])["total_receipts"], 0)
            (self.b / "unrelated-c.txt").touch()
            with self.assertRaisesRegex(ValueError, "directory entry limit"):
                catalog_training_receipt_copies([self.a, self.b])

    def test_workpool_and_nonrecursive_scope(self):
        root = self.root / "WorkPool_private"
        root.mkdir()
        self.create(root)
        with self.assertRaisesRegex(ValueError, "offline log directory"):
            catalog_training_receipt_copies([root])
        nested = self.a / "nested"
        nested.mkdir()
        self.create(nested)
        (self.a / ".training-evidence-unfinished.tmp").write_bytes(b"partial")
        self.assertEqual(catalog_training_receipt_copies([self.a])["total_receipts"], 0)


if __name__ == "__main__":
    unittest.main()
