import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

try:
    import pandas as pd
except ModuleNotFoundError:
    pd = None

from DatasetConverter.core.dataset_count_evidence import DatasetCountEvidence, publish_dataset_count_evidence
from DatasetConverter.core.dataset_split import augment_training_rows, deduplicate_dataset_rows


@unittest.skipIf(pd is None, "pandas is not installed")
class DatasetCountEvidenceTests(unittest.TestCase):
    def fixture(self):
        frame = pd.DataFrame({"file":["private/source","private/source","other","private/source","other"],
                              "OutLabel":["A","A","B","A","B"], "text":["one","one","two","three","four"]})
        unique = deduplicate_dataset_rows(frame)
        train, dev, test = unique.iloc[:2], unique.iloc[2:3], unique.iloc[3:]
        augmented, _ = augment_training_rows(train, 2, str.upper)
        empty = frame.iloc[:0]
        return {"regular_before_dedup":frame,"regular_after_dedup":unique,
                "train_source":train,"train_output":augmented,"dev":dev,
                "test_regular":test,"test_fixed":empty,"test_es":empty,"test_output":test}

    def test_real_dedup_augmentation_and_key_overlap(self):
        obs = DatasetCountEvidence()
        for key, value in self.fixture().items():
            obs.observe(key, value)
        report = obs.finish()
        self.assertEqual(report["removed_duplicate_rows"], 1)
        self.assertEqual(report["augmented_rows"], 2)
        self.assertEqual(report["augmentation_per_label"], [{"label":"A","added_rows":1},{"label":"B","added_rows":1}])
        self.assertEqual([x["distinct_shared_keys"] for x in report["source_key_overlaps"]], [1,1,0])
        self.assertIsNone(report["original_document_counts"])
        self.assertFalse(report["independent_test_verified"])
        self.assertFalse(report["persisted_rows_verified"])
        with tempfile.TemporaryDirectory() as root:
            path = publish_dataset_count_evidence(root, report)
            raw = path.read_bytes()
            self.assertNotIn(b"private/source", raw)
            self.assertNotIn(b'"text"', raw)
            record = json.loads(raw)
            digest = record.pop("receipt_sha256")
            self.assertEqual(digest, hashlib.sha256(json.dumps(record,sort_keys=True,ensure_ascii=True,
                allow_nan=False).encode("ascii")).hexdigest())
            self.assertNotEqual(path, publish_dataset_count_evidence(root, report))

    def test_missing_keys_not_counted_as_documents(self):
        frame = pd.DataFrame({"file":[None,"","same","same"], "OutLabel":["A"]*4})
        obs = DatasetCountEvidence()
        obs.observe("train_source", frame)
        row = obs._observations["train_source"]
        self.assertEqual(row["rows_missing_source_key"], 2)
        self.assertEqual(row["distinct_source_keys"], 1)
        with self.assertRaises(ValueError):
            obs.finish()

    def test_bounds_and_duplicate_observation_fail_closed(self):
        obs = DatasetCountEvidence()
        frame = self.fixture()["train_source"]
        with patch("DatasetConverter.core.dataset_count_evidence.MAX_SOURCE_KEYS", 1):
            with self.assertRaisesRegex(ValueError, "source-key limit"):
                obs.observe("train_source", frame)
        obs = DatasetCountEvidence()
        obs.observe("train_source", frame)
        with self.assertRaises(ValueError):
            obs.observe("train_source", frame)

    def test_publish_failure_cleans_temporary_file(self):
        obs = DatasetCountEvidence()
        for key, value in self.fixture().items():
            obs.observe(key, value)
        with tempfile.TemporaryDirectory() as root:
            with patch("DatasetConverter.core.dataset_count_evidence.os.replace", side_effect=OSError("injected")):
                with self.assertRaises(OSError):
                    publish_dataset_count_evidence(root, obs.finish())
            self.assertEqual(list(Path(root).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
