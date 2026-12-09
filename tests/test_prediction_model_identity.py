import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from BertScript.prediction_model_identity import capture_model_manifest
from BertScript.prediction_source import load_prediction_source
from BertScript.prediction_evidence import publish_prediction_evidence, _line
from BertScript.prediction_evidence_reader import inspect_prediction_evidence_copy
from BertScript.evaluation_content_matched import evaluate_content_matched_copy


class PredictionModelIdentityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.checkpoint = self.root / "checkpoint-12"
        self.checkpoint.mkdir()
        self.weights = self.checkpoint / "model.safetensors"
        self.weights.write_bytes(b"fixture weights")
        (self.checkpoint / "tokenizer.json").write_bytes(b"fixture tokenizer")
        (self.checkpoint / "config.json").write_text(
            json.dumps({"id2label": {"0": "A", "1": "B"}}), encoding="utf-8")
        self.labels = self.root / "TopicAnalysis_LabelList.txt"
        self.labels.write_bytes(b"A\nB\n")
        self.tsv = self.root / "test_results.tsv"
        self.tsv.write_bytes(b"A\n")
        self.db = self.root / "test.sql3"
        with sqlite3.connect(self.db) as db:
            db.execute("CREATE TABLE sampleSrc (OutLabel TEXT, text TEXT)")
            db.execute("INSERT INTO sampleSrc VALUES ('A', 'one')")

    def capture(self):
        return capture_model_manifest(self.checkpoint, model_type="PytorchMMBERT",
                                      label_path=self.labels)

    def publish(self, manifest):
        inputs, rows, digest = load_prediction_source(self.db)
        return publish_prediction_evidence(self.root, inputs=inputs,
            predictions=[{"label": "A", "score": .8}], ranked=False,
            result_path=self.tsv, max_length=256, source_rows=rows,
            source_dataset_sha256=digest, model_manifest=manifest)

    def test_fingerprints_exact_bytes_and_excludes_training_state(self):
        (self.checkpoint / "optimizer.pt").write_bytes(b"not inference state")
        first = self.capture()
        self.assertEqual(first, self.capture())
        weights = next(x for x in first["files"] if x["name"] == self.weights.name)
        self.assertEqual(weights["sha256"], hashlib.sha256(self.weights.read_bytes()).hexdigest())
        self.assertNotIn("optimizer.pt", [x["name"] for x in first["files"]])
        self.weights.write_bytes(b"changed weights")
        self.assertNotEqual(first["manifest_sha256"], self.capture()["manifest_sha256"])

    def test_required_local_files_and_config_order(self):
        self.labels.write_bytes(b"B\nA\n")
        with self.assertRaisesRegex(ValueError, "LabelList order"):
            self.capture()
        self.labels.write_bytes(b"A\nB\n")
        self.weights.unlink()
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.capture()

    def test_sharded_checkpoint_rejected(self):
        (self.checkpoint / "model.safetensors.index.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "sharded"):
            self.capture()

    def test_actual_v3_roundtrip_and_label_order_validation(self):
        manifest = self.capture()
        path = self.publish(manifest)
        result = inspect_prediction_evidence_copy(path, self.tsv)
        self.assertEqual(result["schema_version"], 3)
        self.assertEqual(result["header"]["model_manifest"], manifest)
        self.assertFalse(result["model_artifacts_verified"])
        report = evaluate_content_matched_copy(self.root, path)
        self.assertTrue(report["captured_model_label_order_matches"])
        self.assertFalse(report["model_identity_verified"])
        self.labels.write_bytes(b"B\nA\n")
        with self.assertRaisesRegex(ValueError, "captured model LabelList order"):
            evaluate_content_matched_copy(self.root, path)

    def test_rehashed_header_does_not_hide_invalid_manifest(self):
        path = self.publish(self.capture())
        records = [json.loads(line) for line in path.read_bytes().splitlines()]
        records[0]["model_manifest"]["files"][0]["sha256"] = "0"*64
        records[-1]["header_sha256"] = hashlib.sha256(_line(records[0])).hexdigest()
        path.write_bytes(b"".join(_line(row) for row in records))
        with self.assertRaisesRegex(ValueError, "model manifest digest"):
            inspect_prediction_evidence_copy(path, self.tsv)

    def test_file_mutation_observed_during_hash_rejected(self):
        from BertScript.prediction_model_identity import _fingerprint, _state
        state = _state(self.weights)
        with patch("BertScript.prediction_model_identity._state",
                   side_effect=[state, state[:-1] + (state[-1] + 1,)]):
            with self.assertRaisesRegex(ValueError, "changed during"):
                _fingerprint(self.weights)


if __name__ == "__main__":
    unittest.main()
