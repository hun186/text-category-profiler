import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from BertScript.evaluation_content_matched import evaluate_content_matched_copy
from BertScript.prediction_evidence_reader import inspect_prediction_evidence_copy
from BertScript.split_prediction import predict_split_copy


class SplitPredictionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.copy = self.root / "copy"
        self.copy.mkdir()
        self.db = self.copy / "train.sql3"
        with sqlite3.connect(self.db) as db:
            db.execute("CREATE TABLE sampleSrc (OutLabel TEXT, text TEXT)")
            db.executemany("INSERT INTO sampleSrc VALUES (?, ?)", [("A", "private one"), ("B", "private two")])
        self.labels = self.copy / "TopicAnalysis_LabelList.txt"
        self.labels.write_bytes(b"A\nB\n")
        self.checkpoint = self.root / "checkpoint-1"
        self.checkpoint.mkdir()
        (self.checkpoint / "config.json").write_text(json.dumps({"id2label": {"0": "A", "1": "B"}}))
        (self.checkpoint / "model.safetensors").write_bytes(b"fixture weights")
        (self.checkpoint / "tokenizer.json").write_bytes(b"fixture tokenizer")

    def run_copy(self, factory=None, **overrides):
        options = dict(split="train", checkpoint=self.checkpoint, model_type="PytorchMMBERT",
                       max_length=256, predictor_factory=factory or (lambda cp, ml: lambda xs:
                           [{"label": "A" if x.endswith("one") else "B", "score": .8} for x in xs]))
        options.update(overrides)
        return predict_split_copy(self.copy, **options)

    def test_split_roundtrip_preserves_inputs_and_legacy_result_contract(self):
        before = self.db.read_bytes(), self.labels.read_bytes()
        path = self.run_copy()
        tsv = self.copy / "test_results.tsv"
        result = inspect_prediction_evidence_copy(path, tsv)
        self.assertEqual(result["schema_version"], 4)
        self.assertEqual(result["header"]["source_split"], "train")
        self.assertTrue(result["header_digest_bound"])
        self.assertFalse(result["model_execution_verified"])
        self.assertNotIn(b"private one", path.read_bytes())
        report = evaluate_content_matched_copy(self.copy, path, split="train")
        self.assertTrue(report["captured_source_split_matches"])
        self.assertFalse(report["split_provenance_verified"])
        self.assertEqual(report["report"]["accuracy"], 1)
        (self.copy / "dev.sql3").write_bytes(self.db.read_bytes())
        with self.assertRaisesRegex(ValueError, "source split mismatch"):
            evaluate_content_matched_copy(self.copy, path, split="dev")
        self.assertEqual((self.db.read_bytes(), self.labels.read_bytes()), before)
        self.assertFalse((self.copy / "pred_output.txt").exists())

    def test_existing_output_not_overwritten(self):
        tsv = self.copy / "test_results.tsv"
        tsv.write_bytes(b"prior")
        with self.assertRaises(FileExistsError):
            self.run_copy(factory=lambda *a: self.fail("model must not load"))
        self.assertEqual(tsv.read_bytes(), b"prior")

    def test_failed_prediction_and_post_validation_leave_no_results(self):
        with self.assertRaisesRegex(ValueError, "chunk count"):
            self.run_copy(factory=lambda *a: lambda xs: [])
        with patch("BertScript.split_prediction.evaluate_content_matched_copy", side_effect=ValueError("injected")):
            with self.assertRaisesRegex(ValueError, "injected"):
                self.run_copy()
        self.assertFalse((self.copy / "test_results.tsv").exists())
        self.assertFalse(list(self.copy.glob("prediction-evidence-*")))

    def test_bounds_before_model_load(self):
        with patch("BertScript.split_prediction.MAX_INPUT_BYTES", 1):
            with self.assertRaisesRegex(ValueError, "row/byte limits"):
                self.run_copy(factory=lambda *a: self.fail("model must not load"))
        with self.assertRaises(ValueError):
            self.run_copy(split="../test")

    def test_source_and_model_change_fail_before_publication(self):
        def factory(*a):
            def predict(xs):
                (self.checkpoint / "model.safetensors").write_bytes(b"changed")
                return [{"label": "A", "score": .8} for _ in xs]
            return predict
        with self.assertRaisesRegex(ValueError, "model changed"):
            self.run_copy(factory=factory)
        self.assertFalse((self.copy / "test_results.tsv").exists())


if __name__ == "__main__":
    unittest.main()
