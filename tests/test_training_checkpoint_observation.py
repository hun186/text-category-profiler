import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from BertScript.training_receipt import build_training_receipt, run_training_with_receipt, _write_receipt
from BertScript.training_receipt_reader import read_training_receipt_copy, catalog_training_receipt_copies
from BertScript.prediction_evidence import publish_prediction_evidence
from BertScript.prediction_model_identity import capture_model_manifest
from BertScript.prediction_source import source_line
from BertScript.training_prediction_association import compare_training_prediction_copies
import hashlib


class TrainingCheckpointObservationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.output = self.root / "models"
        self.output.mkdir()
        self.logs = self.root / "logs"
        self.logs.mkdir()
        self.labels = self.output / "TopicAnalysis_LabelList.txt"
        self.labels.write_bytes(b"A\nB\n")
        self.tsv = self.root / "test_results.tsv"
        self.tsv.write_bytes(b"A\n")

    def prepared(self):
        return build_training_receipt(labels=["A", "B"], train_rows=[{"labels": 0}],
            dev_rows=[], model_type="PytorchMMBERT", max_length=256, batch_size=12,
            epochs=3, evaluation_strategy="no", save_only_model=True)

    def checkpoint(self, weights=b"fixture weights"):
        root = self.output / "checkpoint-3"
        root.mkdir(exist_ok=True)
        (root / "model.safetensors").write_bytes(weights)
        (root / "tokenizer.json").write_bytes(b"fixture tokenizer")
        (root / "config.json").write_text(json.dumps({"id2label": {"0": "A", "1": "B"}}))
        return root

    def train(self, callback, *, step=3, output=True):
        trainer = SimpleNamespace(train=callback, state=SimpleNamespace(global_step=step))
        return run_training_with_receipt(trainer, self.logs, self.prepared(),
                                        output_dir=self.output if output else None)

    def prediction(self, manifest=None):
        digest = hashlib.sha256(b"one").hexdigest()
        source = [(1, "A", digest)]
        source_digest = hashlib.sha256(source_line(*source[0])).hexdigest()
        return publish_prediction_evidence(
            self.logs, inputs=["one"], predictions=[{"label": "A", "score": .8}],
            ranked=False, result_path=self.tsv, max_length=256,
            source_rows=source, source_dataset_sha256=source_digest, model_manifest=manifest)

    def test_new_checkpoint_observed_and_prediction_association(self):
        path = self.train(self.checkpoint)
        receipt = read_training_receipt_copy(path)
        observation = receipt["checkpoint_observation"]
        self.assertEqual(observation["status"], "OBSERVED_NEW_STEP_CHECKPOINT")
        self.assertFalse(receipt["checkpoint_verified"])
        manifest = capture_model_manifest(self.output / "checkpoint-3",
            model_type="PytorchMMBERT", label_path=self.labels)
        prediction = self.prediction(manifest)
        result = compare_training_prediction_copies(path, prediction, self.tsv)
        self.assertEqual(result["status"], "MATCHED_OBSERVED_MANIFEST")
        self.assertFalse(result["training_lineage_verified"])
        row = catalog_training_receipt_copies([self.logs])["rows"][0]
        self.assertEqual(row["checkpoint_manifest_sha256"], manifest["manifest_sha256"])

    def test_preexisting_checkpoint_is_not_attributed_even_if_modified(self):
        self.checkpoint()
        path = self.train(lambda: self.checkpoint(b"changed"))
        receipt = read_training_receipt_copy(path)
        self.assertEqual(receipt["checkpoint_observation"],
                         {"status": "PREEXISTING_STEP", "model_manifest": None})

    def test_missing_step_and_capture_failure_preserve_return_status(self):
        path = self.train(lambda: None, step=None)
        self.assertEqual(read_training_receipt_copy(path)["checkpoint_observation"]["status"],
                         "NO_REPORTED_STEP")
        path = self.train(lambda: (self.output / "checkpoint-3").mkdir())
        receipt = read_training_receipt_copy(path)
        self.assertEqual(receipt["status"], "TRAIN_CALL_RETURNED")
        self.assertEqual(receipt["checkpoint_observation"]["status"], "CAPTURE_FAILED")

    def test_changed_weights_and_legacy_evidence_never_match(self):
        path = self.train(self.checkpoint)
        self.checkpoint(b"different")
        manifest = capture_model_manifest(self.output / "checkpoint-3",
            model_type="PytorchMMBERT", label_path=self.labels)
        prediction = self.prediction(manifest)
        self.assertEqual(compare_training_prediction_copies(path, prediction, self.tsv)["status"],
                         "OBSERVED_MANIFEST_MISMATCH")
        self.assertEqual(compare_training_prediction_copies(path, self.prediction(), self.tsv)["status"],
                         "INSUFFICIENT_OBSERVED_MANIFESTS")
        old = self.train(lambda: None, output=False)
        self.assertEqual(compare_training_prediction_copies(old, prediction, self.tsv)["status"],
                         "INSUFFICIENT_OBSERVED_MANIFESTS")

    def test_rehashed_wrong_step_rejected(self):
        path = self.train(self.checkpoint)
        receipt = read_training_receipt_copy(path)
        receipt.pop("receipt_sha256")
        receipt["reported_global_step"] = 4
        _write_receipt(path, receipt)
        with self.assertRaisesRegex(ValueError, "does not match training receipt"):
            read_training_receipt_copy(path)

    def test_baseline_bound_and_training_exception(self):
        (self.output / "other").touch()
        with patch("BertScript.training_checkpoint_observation.MAX_ENTRIES", 0):
            path = self.train(self.checkpoint)
        self.assertEqual(read_training_receipt_copy(path)["checkpoint_observation"]["status"],
                         "BASELINE_UNAVAILABLE")
        def fail():
            raise RuntimeError("private")
        with self.assertRaises(RuntimeError):
            self.train(fail)
        failed = [read_training_receipt_copy(p) for p in self.logs.glob("training-evidence-*.json")
                  if json.loads(p.read_text())["status"] == "TRAIN_CALL_RAISED"][0]
        self.assertEqual(failed["checkpoint_observation"],
                         {"status": "NOT_ATTEMPTED", "model_manifest": None})


if __name__ == "__main__":
    unittest.main()
