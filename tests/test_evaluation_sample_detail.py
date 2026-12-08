import hashlib
import json
import unittest
from unittest.mock import patch

from BertScript.evaluation_snapshot import build_evaluation_snapshot
from BertScript.evaluation_sample_detail import inspect_evaluation_sample


TEXT = "測試文本：能源供應"


def make_snapshot(text=TEXT, split="test"):
    return build_evaluation_snapshot(
        run_id="run-1", model_type="PytorchMMBERT",
        checkpoint_sha256="a"*64, tokenizer_sha256="b"*64,
        taxonomy_sha256="c"*64, label_list_bytes=b"A\nB\nC\n",
        split=split, unit="fragment", training_counts={},
        rows=[dict(sample_id="s1", document_id="d1", truth="B",
                   prediction="A", input_sha256=hashlib.sha256(text.encode()).hexdigest())])


def evidence(item, **overrides):
    result = dict(snapshot_id=item["snapshot_id"], sample_id="s1", input_text=TEXT,
                  scores={"kind": "softmax", "candidates": [
                      {"label": "A", "score": .7}, {"label": "B", "score": .2}]})
    result.update(overrides)
    return result


class EvaluationSampleDetailTests(unittest.TestCase):
    def setUp(self):
        self.item = make_snapshot()

    def detail(self, **overrides):
        return inspect_evaluation_sample(self.item, "s1",
                                         evidence=evidence(self.item, **overrides))

    def test_matching_utf8_and_scores_are_distinct_evidence(self):
        result = self.detail()
        self.assertEqual(result["input_text"], TEXT)
        self.assertEqual(result["input_text_status"], "UTF8_DIGEST_MATCH")
        self.assertEqual(result["original_text_status"], "UNAVAILABLE")
        self.assertEqual(result["tokenized_input_status"], "UNAVAILABLE")
        self.assertEqual(result["truncation_status"], "UNKNOWN")
        self.assertEqual(result["sample"]["truth"], "B")
        self.assertEqual(result["sample"]["prediction"], "A")
        self.assertAlmostEqual(result["scores"]["top1_minus_top2"], .5)
        self.assertEqual(result["scores_status"], "CALLER_DECLARED")
        self.assertFalse(result["scores"]["calibration_verified"])
        self.assertFalse(result["scores"]["full_ranking_verified"])
        self.assertFalse(result["source_artifacts_verified"])
        self.assertEqual(result, self.detail())
        self.assertEqual(result, json.loads(json.dumps(result, allow_nan=False)))

    def test_historical_missing_evidence_not_fabricated(self):
        result = inspect_evaluation_sample(self.item, "s1")
        self.assertIsNone(result["input_text"])
        self.assertIsNone(result["scores"])
        self.assertEqual(result["input_text_status"], "UNAVAILABLE")
        self.assertEqual(result["scores_status"], "UNAVAILABLE")
        self.assertEqual(result, self.detail(input_text=None, scores=None))
        scores = self.detail(input_text=None, scores={
            "kind": "logit", "candidates": [{"label": "A", "score": -1.5}]})
        self.assertIsNone(scores["scores"]["top1_minus_top2"])
        self.assertEqual(scores["scores"]["kind"], "logit")
        self.assertIsNone(self.detail(scores=None)["scores"])

    def test_cross_snapshot_sample_and_input_changes_rejected(self):
        for overrides in ({"snapshot_id": make_snapshot(split="dev")["snapshot_id"]},
                          {"sample_id": "s2"}, {"input_text": TEXT + " "},
                          {"input_text": b"bytes"}, {"input_text": "\ud800"}):
            with self.subTest(overrides=overrides):
                with self.assertRaises(ValueError):
                    self.detail(**overrides)
        with self.assertRaises(ValueError):
            inspect_evaluation_sample(self.item, "s2")

    def test_reject_invalid_rankings_labels_and_scores(self):
        for kind, candidates in (
            ("unknown", [("A", .5)]), ("softmax", []),
            ("softmax", [("A", .3), ("B", .4)]),
            ("softmax", [("B", .7), ("A", .3)]),
            ("softmax", [("A", .6), ("A", .4)]),
            ("softmax", [("A", .6), ("outside", .4)]),
            ("softmax", [("A", .8), ("B", .7)]),
            ("pipeline_score", [("A", 1.1)]),
            ("logit", [("A", float("nan"))]),
            ("logit", [("A", float("inf"))]),
            ("logit", [("A", True)]),
            ("logit", [("A", 10**400)]),
            ("logit", [("A", 1e308), ("B", -1e308)]),
        ):
            with self.subTest(kind=kind, candidates=candidates):
                with self.assertRaises(ValueError):
                    self.detail(scores={"kind": kind, "candidates": [
                        {"label": label, "score": score} for label, score in candidates]})

    def test_bounded_text_bytes_and_top_k_no_truncation(self):
        with patch("BertScript.evaluation_sample_detail.MAX_TEXT_BYTES", len(TEXT)):
            with self.assertRaisesRegex(ValueError, "byte limit"):
                self.detail()
        with patch("BertScript.evaluation_sample_detail.MAX_TOP_K", 1):
            with self.assertRaisesRegex(ValueError, "top-k length"):
                self.detail()

    def test_detail_identity_changes_without_rewriting_snapshot(self):
        initial = self.detail()
        other = self.detail(scores={"kind": "logit", "candidates": [
            {"label": "A", "score": 3}, {"label": "B", "score": 1}]})
        self.assertNotEqual(initial["detail_id"], other["detail_id"])
        self.assertEqual(initial["snapshot_id"], other["snapshot_id"])
        initial["sample"]["truth"] = "changed"
        self.assertEqual(self.detail()["sample"]["truth"], "B")
        self.item["report"]["accuracy"] = 1
        with self.assertRaises(ValueError):
            self.detail()


if __name__ == "__main__":
    unittest.main()
