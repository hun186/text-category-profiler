import hashlib
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from BertScript.evaluation_dataset_inventory import inspect_legacy_dataset_copy


class LegacyDatasetInventoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "offline-copy"
        self.root.mkdir()

    def make_db(self, split, rows, *, schema="OutLabel TEXT, text TEXT"):
        path = self.root / (split + ".sql3")
        with sqlite3.connect(path) as db:
            db.execute("CREATE TABLE sampleSrc (" + schema + ")")
            db.executemany("INSERT INTO sampleSrc VALUES (?, ?)", rows)
        return path

    def test_counts_all_stored_rows_without_claiming_document_counts(self):
        path = self.make_db("train", [("A", "same"), ("A", "same"),
                                      ("B", "other"), ("a", "text")],
                            schema="OutLabel TEXT COLLATE NOCASE, text TEXT")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        result = inspect_legacy_dataset_copy(self.root, split="train")
        self.assertEqual(result["total_stored_rows"], 4)
        self.assertEqual(result["labels"], [
            {"label": "A", "stored_rows": 2},
            {"label": "B", "stored_rows": 1},
            {"label": "a", "stored_rows": 1}])
        self.assertTrue(result["all_stored_rows_counted"])
        for field in ("original_document_counts", "pre_augmentation_fragment_counts",
                      "actual_training_row_counts"):
            self.assertIsNone(result[field])
        self.assertFalse(result["model_consumption_verified"])
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)
        self.assertEqual(list(self.root.iterdir()), [path])

    def test_selects_fixed_split_and_handles_empty(self):
        self.make_db("train", [("A", "text")])
        self.make_db("dev", [])
        self.make_db("test", [("B", "text")])
        self.assertEqual(inspect_legacy_dataset_copy(self.root, split="dev")["labels"], [])
        self.assertEqual(inspect_legacy_dataset_copy(self.root, split="test")["labels"],
                         [{"label": "B", "stored_rows": 1}])
        with self.assertRaises(ValueError):
            inspect_legacy_dataset_copy(self.root, split="../train")

    def test_invalid_labels_and_missing_schema(self):
        for value in (None, "", " A", "A\\nB".replace("\\n", "\n"), b"bytes", "x"*4097):
            with self.subTest(value=str(value)[:20]):
                path = self.make_db("train", [(value, "text")])
                with self.assertRaises(ValueError):
                    inspect_legacy_dataset_copy(self.root, split="train")
                path.unlink()
        self.make_db("train", [("A", "text")], schema="wrong TEXT, text TEXT")
        with self.assertRaisesRegex(ValueError, "missing legacy"):
            inspect_legacy_dataset_copy(self.root, split="train")

    def test_rejects_sidecars_and_workpool_paths(self):
        path = self.make_db("train", [("A", "text")])
        for suffix in ("-wal", "-shm", "-journal"):
            sidecar = Path(str(path) + suffix)
            sidecar.touch()
            with self.assertRaisesRegex(ValueError, "journal or WAL"):
                inspect_legacy_dataset_copy(self.root, split="train")
            sidecar.unlink()
        blocked = self.root / "WorkPool_private"
        blocked.mkdir()
        (blocked / path.name).write_bytes(path.read_bytes())
        with self.assertRaisesRegex(ValueError, "WorkPool"):
            inspect_legacy_dataset_copy(blocked, split="train")

    def test_missing_file_and_hardlink_refused(self):
        with self.assertRaises(ValueError):
            inspect_legacy_dataset_copy(self.root, split="train")
        path = self.make_db("train", [("A", "text")])
        alias = self.root / "test.sql3"
        try:
            alias.hardlink_to(path)
        except (OSError, NotImplementedError):
            self.skipTest("hard links unavailable")
        with self.assertRaisesRegex(ValueError, "independent regular file"):
            inspect_legacy_dataset_copy(self.root, split="test")

    def test_limit_rejects_not_truncates_and_changed_copy_rejected(self):
        self.make_db("train", [("A", "text"), ("B", "text")])
        with patch("BertScript.evaluation_dataset_inventory.MAX_LABELS", 1):
            with self.assertRaisesRegex(ValueError, "label count exceeds"):
                inspect_legacy_dataset_copy(self.root, split="train")
        from BertScript.evaluation_dataset_inventory import _copy_state
        state = _copy_state(self.root / "train.sql3")
        with patch("BertScript.evaluation_dataset_inventory._copy_state",
                   side_effect=[state, state[:-1] + (state[-1] + 1,)]):
            with self.assertRaisesRegex(ValueError, "changed during"):
                inspect_legacy_dataset_copy(self.root, split="train")


if __name__ == "__main__":
    unittest.main()
