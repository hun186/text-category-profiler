import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from BertScript.prediction_evidence import publish_prediction_evidence
from BertScript.classifier_stage import render_pytorch_command


class PredictionEvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.tsv = self.root / "test_results.tsv"
        self.tsv.write_bytes(b"A\r\nB\r\n")
        self.inputs = ["private text", "other private text"]
        self.predictions = [{"label": "A", "score": .8}, {"label": "B", "score": .7}]

    def publish(self, **overrides):
        options = dict(inputs=self.inputs, predictions=self.predictions, ranked=False,
                       result_path=self.tsv, max_length=256)
        options.update(overrides)
        return publish_prediction_evidence(self.root, **options)

    def test_completed_artifact_has_no_raw_text_and_exact_hashes(self):
        path = self.publish()
        raw = path.read_bytes()
        lines = raw.splitlines(keepends=True)
        rows = [json.loads(line) for line in lines]
        self.assertNotIn(b"private text", raw)
        self.assertEqual(rows[1]["input_sha256"], hashlib.sha256(self.inputs[0].encode()).hexdigest())
        self.assertEqual(rows[1]["position"], 0)
        self.assertEqual(rows[1]["scores"]["candidates"], [self.predictions[0]])
        self.assertEqual(rows[-1]["rows_sha256"], hashlib.sha256(b"".join(lines[1:-1])).hexdigest())
        self.assertEqual(rows[-1]["legacy_tsv_sha256"], hashlib.sha256(self.tsv.read_bytes()).hexdigest())
        self.assertEqual(rows[-1]["row_count"], 2)
        self.assertFalse(rows[0]["row_identity_verified"])
        self.assertFalse(rows[0]["source_artifacts_verified"])
        self.assertNotEqual(path, self.publish())

    def test_ranked_output_retains_returned_scores(self):
        ranked = [[{"label": "B", "score": .1}, {"label": "A", "score": .8}],
                  [{"label": "B", "score": .7}, {"label": "A", "score": .3}]]
        rows = [json.loads(line) for line in self.publish(
            predictions=ranked, ranked=True).read_text().splitlines()]
        self.assertEqual(rows[1]["scores"]["candidates"], ranked[0][::-1])
        self.assertEqual(rows[1]["returned_candidate_count"], 2)

    def test_mismatch_invalid_scores_leave_no_artifact(self):
        for pred in (self.predictions[:1], self.predictions[::-1],
                     [{"label": "A", "score": float("nan")}, self.predictions[1]],
                     [{"label": "A", "score": True}, self.predictions[1]]):
            with self.subTest(pred=pred):
                with self.assertRaises(ValueError):
                    self.publish(predictions=pred)
                self.assertEqual(list(self.root.iterdir()), [self.tsv])

    def test_publish_failure_cleans_temp_preserves_prior(self):
        prior = self.publish()
        original = prior.read_bytes()
        with patch("BertScript.prediction_evidence.os.replace", side_effect=OSError("injected")):
            with self.assertRaises(OSError):
                self.publish()
        self.assertEqual(prior.read_bytes(), original)
        self.assertEqual(set(self.root.iterdir()), {self.tsv, prior})

    def test_command_forwarding_explicit_opt_in(self):
        args = SimpleNamespace(train=False, test=True, ModelType="PytorchMMBERT",
                               ActiveHTCZeroshot=False, MaxSeqLength=256, SaveOptimizer=False)
        self.assertNotIn("--CapturePredictionEvidence", render_pytorch_command(args, "/d", "/m", "/b"))
        args.CapturePredictionEvidence = True
        self.assertIn("--CapturePredictionEvidence", render_pytorch_command(args, "/d", "/m", "/b"))


if __name__ == "__main__":
    unittest.main()
