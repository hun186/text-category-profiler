import hashlib
import json
import unittest
from unittest.mock import patch

from BertScript.evaluation_snapshot import (
    build_evaluation_snapshot, diagnose_cross_split, validate_evaluation_snapshot,
)


def row(sample, truth="A", prediction="A", document="doc-1", content=b"input"):
    return {"sample_id": sample, "document_id": document,
            "input_sha256": hashlib.sha256(content).hexdigest(),
            "truth": truth, "prediction": prediction}


def snapshot(rows, **overrides):
    options = dict(run_id="run-1", model_type="PytorchMMBERT",
                   checkpoint_sha256="a"*64, tokenizer_sha256="b"*64,
                   taxonomy_sha256="c"*64, label_list_bytes=b"B\nA\n",
                   split="test", unit="fragment", training_counts={})
    options.update(overrides)
    return build_evaluation_snapshot(rows=rows, **options)


class EvaluationSnapshotTests(unittest.TestCase):
    def test_identity_stable_under_input_order_and_json_roundtrip(self):
        rows = [row("s2", "B", "A", None), row("s1", content=b"other")]
        first = snapshot(rows)
        second = snapshot(reversed(rows))
        self.assertEqual(first, second)
        self.assertEqual(first["report"]["model_labels"], ["B", "A"])
        self.assertEqual(first["report"]["accuracy"], .5)
        self.assertEqual(first["document_id_coverage"], {"known_rows": 1, "unknown_rows": 1})
        self.assertEqual(first["model_identity"]["label_list_bytes_sha256"],
                         hashlib.sha256(b"B\nA\n").hexdigest())
        self.assertEqual(first["provenance_status"], "CALLER_DECLARED")
        self.assertFalse(first["source_artifacts_verified"])
        self.assertFalse(first["independent_test_verified"])
        payload = {key: value for key, value in first.items() if key != "snapshot_id"}
        canonical = json.dumps(payload, ensure_ascii=True, sort_keys=True,
                               separators=(",", ":"), allow_nan=False).encode("ascii")
        self.assertEqual(first["snapshot_id"], hashlib.sha256(canonical).hexdigest())
        self.assertEqual(json.loads(json.dumps(first, allow_nan=False)), first)

    def test_predictions_and_model_changes_do_not_change_dataset_identity(self):
        original = snapshot([row("s1")])
        for changed in (snapshot([row("s1", prediction="B")]),
                        snapshot([row("s1")], checkpoint_sha256="d"*64),
                        snapshot([row("s1")], training_counts={"A": {"documents": 5}}),
                        snapshot([row("s1")], run_id="run-2")):
            self.assertEqual(original["dataset_id"], changed["dataset_id"])
            self.assertNotEqual(original["snapshot_id"], changed["snapshot_id"])
        other = snapshot([row("s1")], checkpoint_sha256="d"*64)
        self.assertNotEqual(original["model_id"], other["model_id"])
        self.assertEqual(original["model_id"], snapshot([row("s1", prediction="B")])["model_id"])

    def test_dataset_truth_input_id_document_split_and_unit_are_bound(self):
        first = snapshot([row("s1")])
        for changed in (snapshot([row("s1", truth=None)]),
                        snapshot([row("s1", content=b"different")]),
                        snapshot([row("s2")]),
                        snapshot([row("s1", document="doc-2")]),
                        snapshot([row("s1")], split="dev"),
                        snapshot([row("s1")], unit="document")):
            self.assertNotEqual(first["dataset_id"], changed["dataset_id"])

    def test_label_bytes_and_index_order_are_distinct(self):
        first = snapshot([row("s1")])
        same_order = snapshot([row("s1")], label_list_bytes=b" B \r\nA\r\n")
        other_order = snapshot([row("s1")], label_list_bytes=b"A\nB\n")
        self.assertEqual(first["model_identity"]["ordered_label_sha256"],
                         same_order["model_identity"]["ordered_label_sha256"])
        self.assertNotEqual(first["model_id"], same_order["model_id"])
        self.assertNotEqual(first["model_identity"]["ordered_label_sha256"],
                            other_order["model_identity"]["ordered_label_sha256"])

    def test_invalid_evidence_and_duplicates_fail_closed(self):
        for rows, options in (([row("s"), row("s")], {}),
                              ([dict(row("s"), input_sha256="bad")], {}),
                              ([dict(row("s"), extra="text")], {}),
                              ([row("s", prediction="X")], {}),
                              ([row("s", document="")], {}),
                              ([row("s")], {"checkpoint_sha256": None}),
                              ([row("s")], {"model_type": "TF15Bert"}),
                              ([row("s")], {"label_list_bytes": b"A\nA\n"}),
                              ([row("s")], {"label_list_bytes": b"A\n\n"}),
                              ([row("s")], {"label_list_bytes": b"\xef\xbb\xbfA\n"}),
                              ([row("s")], {"label_list_bytes": b"\xff"})):
            with self.subTest(rows=rows, options=options):
                with self.assertRaises(ValueError):
                    snapshot(rows, **options)

    def test_row_limit_rejects_instead_of_truncating(self):
        with patch("BertScript.evaluation_snapshot.MAX_ROWS", 1):
            with self.assertRaisesRegex(ValueError, "row limit"):
                snapshot([row("s1"), row("s2")])



class CrossSplitDiagnosticsTests(unittest.TestCase):
    def test_recompute_accepts_roundtrip_and_rejects_rehashed_forged_metrics(self):
        original = snapshot([row("a")])
        self.assertEqual(validate_evaluation_snapshot(json.loads(json.dumps(original))),
                         original)
        forged = json.loads(json.dumps(original))
        forged["report"]["accuracy"] = .25
        payload = {key: value for key, value in forged.items() if key != "snapshot_id"}
        forged["snapshot_id"] = hashlib.sha256(json.dumps(
            payload, ensure_ascii=True, sort_keys=True, separators=(",", ":"),
            allow_nan=False).encode("ascii")).hexdigest()
        with self.assertRaisesRegex(ValueError, "evidence mismatch"):
            validate_evaluation_snapshot(forged)
        forged = json.loads(json.dumps(original))
        forged["independent_test_verified"] = True
        with self.assertRaises(ValueError):
            validate_evaluation_snapshot(forged)

    def test_each_overlap_dimension_is_independent_and_distinct(self):
        train = snapshot([row("s1", document="doc-1", content=b"a"),
                          row("s2", document="doc-1", content=b"b")], split="train")
        dev = snapshot([row("s3", document="doc-1", content=b"c"),
                        row("s4", document="doc-1", content=b"d")], split="dev")
        test = snapshot([row("s1", document="doc-2", content=b"e"),
                         row("s5", document="doc-3", content=b"b")], split="test")
        result = diagnose_cross_split([test, train, dev])
        self.assertEqual(result["status"], "EXACT_OVERLAP_DETECTED")
        self.assertEqual(list(result["splits"]), ["train", "dev", "test"])
        self.assertEqual(result["pairs"], [
            {"left": "train", "right": "dev", "shared_distinct_sample_ids": 0,
             "shared_distinct_document_ids": 1, "shared_distinct_input_hashes": 0},
            {"left": "train", "right": "test", "shared_distinct_sample_ids": 1,
             "shared_distinct_document_ids": 0, "shared_distinct_input_hashes": 1},
            {"left": "dev", "right": "test", "shared_distinct_sample_ids": 0,
             "shared_distinct_document_ids": 0, "shared_distinct_input_hashes": 0}])
        self.assertEqual(result["splits"]["train"]["distinct_document_ids"], 1)
        self.assertFalse(result["independent_test_verified"])
        self.assertFalse(result["near_duplicate_check_performed"])

    def test_no_exact_overlap_is_not_independence(self):
        items = [snapshot([row(f"s{i}", document=f"d{i}", content=bytes([i]))],
                          split=split) for i, split in enumerate(("train", "dev", "test"))]
        result = diagnose_cross_split(items)
        self.assertEqual(result["status"], "NO_EXACT_OVERLAP_OBSERVED")
        self.assertFalse(result["source_artifacts_verified"])
        self.assertFalse(result["independent_test_verified"])
        self.assertEqual(result["missing_splits"], [])
        self.assertEqual(result["splits"]["test"]["accuracy"], 1)

    def test_missing_empty_or_unknown_document_evidence_is_incomplete(self):
        train = snapshot([row("a", document=None, content=b"a")], split="train")
        dev = snapshot([], split="dev")
        test = snapshot([row("b", document="doc-2", content=b"b")])
        result = diagnose_cross_split([train, test])
        self.assertEqual(result["status"], "INCOMPLETE_EVIDENCE")
        self.assertEqual(result["missing_splits"], ["dev"])
        self.assertEqual(result["splits"]["train"]["document_id_coverage"]["unknown_rows"], 1)
        result = diagnose_cross_split([train, dev, test])
        self.assertEqual(result["status"], "INCOMPLETE_EVIDENCE")
        self.assertIsNone(result["splits"]["dev"]["accuracy"])

    def test_rejects_cross_model_unit_training_counts_and_duplicate_split(self):
        train = snapshot([row("a")], split="train")
        for other in (snapshot([row("a")], split="train"),
                      snapshot([row("a")], checkpoint_sha256="d"*64),
                      snapshot([row("a")], unit="document"),
                      snapshot([row("a")], training_counts={"A": {"documents": 2}}),
                      snapshot([row("a")], document_bounds=(3, 7))):
            with self.subTest(other=other["snapshot_id"]):
                with self.assertRaises(ValueError):
                    diagnose_cross_split([train, other])
        with self.assertRaises(ValueError):
            diagnose_cross_split([])


if __name__ == "__main__":
    unittest.main()
