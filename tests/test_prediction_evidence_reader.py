import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from BertScript.prediction_evidence import publish_prediction_evidence, _line
from BertScript.prediction_evidence_reader import inspect_prediction_evidence_copy


class PredictionEvidenceReaderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.tsv = self.root / "test_results.tsv"
        self.tsv.write_bytes(b"A\r\nB\r\nA\r\n")
        self.path = publish_prediction_evidence(
            self.root, inputs=["one", "two", "three"],
            predictions=[{"label": "A", "score": .8}, {"label": "B", "score": .7},
                         {"label": "A", "score": .6}],
            ranked=False, result_path=self.tsv, max_length=256)
        self.original = self.path.read_bytes()

    def read(self, **kwargs):
        return inspect_prediction_evidence_copy(self.path, self.tsv, **kwargs)

    def records(self):
        return [json.loads(line) for line in self.original.splitlines()]

    def rewrite(self, records, rehash=False):
        if rehash:
            records[-1]["rows_sha256"] = hashlib.sha256(
                b"".join(_line(row) for row in records[1:-1])).hexdigest()
        self.path.write_bytes(b"".join(_line(row) for row in records))

    def test_actual_writer_roundtrip_and_pagination(self):
        first = self.read(limit=2)
        self.assertEqual(first["status"], "V1_ROWS_AND_TSV_CONSISTENT")
        self.assertEqual(first["row_count"], 3)
        self.assertEqual([r["position"] for r in first["rows"]], [0, 1])
        self.assertEqual(first["next_offset"], 2)
        last = self.read(offset=2, limit=2)
        self.assertEqual([r["position"] for r in last["rows"]], [2])
        self.assertIsNone(last["next_offset"])
        self.assertEqual(self.read(offset=99)["rows"], [])
        self.assertFalse(first["header_digest_bound"])
        self.assertFalse(first["model_execution_verified"])
        self.assertFalse(first["row_identity_verified"])
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_truncation_trailing_and_changes_beyond_page_fail(self):
        for raw in (self.original.rsplit(b"\n", 2)[0] + b"\n",
                    self.original + b"{}\n", self.original[:-1]):
            self.path.write_bytes(raw)
            with self.assertRaises(ValueError):
                self.read(limit=1)
        records = self.records()
        records[3]["scores"]["candidates"][0]["score"] = .2
        self.rewrite(records)
        with self.assertRaisesRegex(ValueError, "completion digest"):
            self.read(limit=1)

    def test_rehashed_invalid_rows_still_rejected(self):
        for field, value in (("position", 1), ("input_sha256", "bad"),
                             ("returned_candidate_count", 2), ("prediction", "B")):
            records = self.records()
            records[1][field] = value
            self.rewrite(records, rehash=True)
            with self.assertRaises(ValueError):
                self.read()
        records = self.records()
        records[1]["scores"]["candidates"][0]["score"] = True
        self.rewrite(records, rehash=True)
        with self.assertRaises(ValueError):
            self.read()

    def test_tsv_change_reorder_line_endings_and_extra_rows(self):
        for raw in (b"B\r\nA\r\nA\r\n", b"A\nB\nA\n",
                    b"A\r\nB\r\n", b"A\r\nB\r\nA\r\nA\r\n"):
            self.tsv.write_bytes(raw)
            with self.assertRaises(ValueError):
                self.read()

    def test_header_scope_and_filename_and_bounds(self):
        records = self.records()
        records[0]["source_artifacts_verified"] = True
        self.rewrite(records)
        with self.assertRaisesRegex(ValueError, "header"):
            self.read()
        self.path.write_bytes(self.original)
        for args in ({"limit": 201}, {"offset": -1}, {"limit": True}):
            with self.assertRaises(ValueError):
                self.read(**args)
        with patch("BertScript.prediction_evidence_reader.MAX_ROWS", 2):
            with self.assertRaisesRegex(ValueError, "row limit"):
                self.read()
        with patch("BertScript.prediction_evidence_reader.MAX_LINE_BYTES", 20):
            with self.assertRaisesRegex(ValueError, "line exceeds"):
                self.read()
        other = self.root / "unfinished.tmp"
        other.write_bytes(self.original)
        with self.assertRaises(ValueError):
            inspect_prediction_evidence_copy(other, self.tsv)

    def test_observed_copy_change_rejected(self):
        from BertScript.evaluation_legacy_results import _regular_copy_state
        a, b = _regular_copy_state(self.path), _regular_copy_state(self.tsv)
        with patch("BertScript.prediction_evidence_reader._regular_copy_state",
                   side_effect=[a, b, a[:-1] + (a[-1] + 1,), b]):
            with self.assertRaisesRegex(ValueError, "changed during"):
                self.read()

    def test_ranked_writer_roundtrip_and_empty_pair(self):
        ranked = publish_prediction_evidence(
            self.root, inputs=["one", "two", "three"],
            predictions=[[{"label": label, "score": .8}, {"label": "C", "score": .2}]
                         for label in ("A", "B", "A")],
            ranked=True, result_path=self.tsv, max_length=256)
        result = inspect_prediction_evidence_copy(ranked, self.tsv)
        self.assertEqual(result["rows"][0]["returned_candidate_count"], 2)
        self.tsv.write_bytes(b"")
        empty = publish_prediction_evidence(self.root, inputs=[], predictions=[],
                                             ranked=False, result_path=self.tsv, max_length=256)
        self.assertEqual(inspect_prediction_evidence_copy(empty, self.tsv)["row_count"], 0)


if __name__ == "__main__":
    unittest.main()
