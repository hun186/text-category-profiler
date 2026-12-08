import hashlib
import unittest

from BertScript.evaluation_snapshot import build_evaluation_snapshot
from BertScript.evaluation_drilldown import query_evaluation_rows


def make_snapshot(split="test"):
    data = [
        ("s1", "d1", "A", "A"), ("s2", "d2", "A", "B"),
        ("s3", "d3", "B", "A"), ("s4", "d4", "B", "B"),
        ("s5", None, None, "A"), ("s6", "d6", "outside", "A"),
        ("s7", "d2", "B", "A"), ("s8", None, "C", "A"),
    ]
    return build_evaluation_snapshot(
        run_id="run-1", model_type="PytorchMMBERT",
        checkpoint_sha256="a"*64, tokenizer_sha256="b"*64,
        taxonomy_sha256="c"*64, label_list_bytes=b"A\nB\nC\n",
        split=split, unit="fragment",
        rows=[dict(sample_id=s, document_id=d, truth=t, prediction=p,
                   input_sha256=hashlib.sha256(s.encode()).hexdigest())
              for s, d, t, p in data],
        training_counts={"A": {"documents": 3}, "B": {"documents": 30}},
    )


class EvaluationDrilldownTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = make_snapshot()

    def query(self, **kwargs):
        return query_evaluation_rows(self.snapshot, **kwargs)

    def test_every_metric_matches_report_including_cross_stratum_fp(self):
        for label_row in self.snapshot["report"]["per_label"]:
            label = label_row["label"]
            for mode in ("support", "predicted", "tp", "fp", "fn"):
                with self.subTest(label=label, mode=mode):
                    result = self.query(mode=mode, label=label,
                                        stratum=label_row["training_document_stratum"])
                    self.assertEqual(result["matched_count"], label_row[mode])
                    self.assertEqual(len(result["rows"]), label_row[mode])
        self.assertEqual([r["sample_id"] for r in self.query(
            mode="fp", label="A", stratum="1-5")["rows"]], ["s3", "s7", "s8"])

    def test_every_confusion_cell_and_empty_cell(self):
        report = self.snapshot["report"]
        cells = {(r["truth"], r["prediction"]): r["count"] for r in report["confusion"]}
        for truth in report["model_labels"]:
            for prediction in report["model_labels"]:
                result = self.query(mode="cell", truth=truth, prediction=prediction)
                self.assertEqual(result["matched_count"], cells.get((truth, prediction), 0))

    def test_excluded_rows_and_stratum_support_are_separate(self):
        for mode, count in (("all", 8), ("evaluated", 6), ("correct", 2),
                            ("incorrect", 4), ("unlabeled", 1), ("out_of_space", 1)):
            self.assertEqual(self.query(mode=mode)["matched_count"], count)
        for group in self.snapshot["report"]["training_strata"]["strata"]:
            self.assertEqual(self.query(mode="evaluated", stratum=group["key"])["matched_count"],
                             group["support"])

    def test_pagination_and_stable_sort_nulls_last(self):
        ids = []
        offset = 0
        while offset is not None:
            result = self.query(sort_by="document_id", descending=True, offset=offset, limit=3)
            self.assertEqual(result["matched_count"], 8)
            ids.extend(row["sample_id"] for row in result["rows"])
            offset = result["next_offset"]
        self.assertEqual(ids, ["s6", "s4", "s3", "s2", "s7", "s1", "s5", "s8"])
        self.assertEqual(self.query(offset=99)["rows"], [])
        self.assertIsNone(self.query(offset=99)["next_offset"])

    def test_literal_search_separate_counts_and_snapshot_identity(self):
        result = self.query(mode="fp", label="A", search="D2")
        self.assertEqual(result["base_count"], 3)
        self.assertEqual(result["matched_count"], 1)
        self.assertEqual(result["rows"][0]["sample_id"], "s7")
        self.assertEqual(result["snapshot_id"], self.snapshot["snapshot_id"])
        self.assertEqual(result["split"], "test")
        self.assertFalse(result["raw_text_available"])
        self.assertFalse(result["scores_available"])
        self.assertFalse(result["independent_test_verified"])
        result["rows"][0]["truth"] = "changed"
        self.assertEqual(self.query(mode="fp", label="A")["matched_count"], 3)
        self.assertEqual(self.query(search=".*")["matched_count"], 0)

    def test_invalid_queries_or_tampered_snapshot_fail(self):
        for options in ({"mode": "fp"}, {"mode": "tp", "label": "outside"},
                        {"label": "A"}, {"mode": "cell", "truth": "A"},
                        {"mode": "unlabeled", "stratum": "unknown"},
                        {"mode": "evaluated", "stratum": "missing"},
                        {"limit": 201}, {"limit": True}, {"offset": -1},
                        {"descending": 1}, {"search": ""}, {"search": "x"*257},
                        {"sort_by": "text"}):
            with self.subTest(options=options):
                with self.assertRaises(ValueError):
                    self.query(**options)
        self.snapshot["report"]["accuracy"] = 1
        with self.assertRaises(ValueError):
            self.query()


if __name__ == "__main__":
    unittest.main()
