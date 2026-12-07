import json
import unittest

from BertScript.training_evaluation import evaluate_single_label


class TrainingEvaluationTests(unittest.TestCase):
    def test_confusion_counts_and_independent_expected_metrics(self):
        # Order deliberately differs from alphabetical order.
        report = evaluate_single_label(
            ["B", "A", "C", "D"],
            [("A", "A"), ("A", "B"), ("A", "C"),
             ("B", "B"), ("B", "B"), ("C", "B")],
            split="test", unit="fragment")
        self.assertEqual(report["model_labels"], ["B", "A", "C", "D"])
        self.assertEqual(report["evaluated_rows"], 6)
        self.assertEqual(report["accuracy"], 0.5)
        self.assertEqual(report["micro"], {"precision": .5, "recall": .5, "f1": .5})
        b, a, c, d = report["per_label"]
        self.assertEqual((b["tp"], b["fp"], b["fn"]), (2, 2, 0))
        self.assertEqual((a["tp"], a["fp"], a["fn"]), (1, 0, 2))
        self.assertEqual((c["tp"], c["fp"], c["fn"]), (0, 1, 1))
        self.assertAlmostEqual(b["f1"], 2 / 3)
        self.assertEqual(a["f1"], .5)
        self.assertEqual(c["f1"], 0)
        self.assertIsNone(d["f1"])
        self.assertAlmostEqual(report["macro"]["f1"]["value"], (2 / 3 + .5) / 3)
        self.assertAlmostEqual(report["weighted"]["f1"]["value"], (2 * (2 / 3) + 3 * .5) / 6)
        self.assertEqual(report["macro"]["f1"]["denominator"], 3)
        self.assertEqual(report["weighted"]["f1"]["denominator"], 6)
        self.assertEqual(sum(cell["count"] for cell in report["confusion"]), 6)
        for row in report["per_label"]:
            label = row["label"]
            self.assertEqual(sum(c["count"] for c in report["confusion"]
                                 if c["truth"] == label), row["support"])
            self.assertEqual(sum(c["count"] for c in report["confusion"]
                                 if c["prediction"] == label), row["predicted"])
        self.assertEqual(json.loads(json.dumps(report, allow_nan=False)), report)

    def test_excluded_truth_is_visible_not_counted_as_correct(self):
        report = evaluate_single_label(
            ["A", "B"], iter([("A", "A"), ("new", "B"), (None, "A")]),
            split="dev", unit="document")
        self.assertEqual(report["total_rows"], 3)
        self.assertEqual(report["evaluated_rows"], 1)
        self.assertEqual(report["unlabeled_rows"], 1)
        self.assertEqual(report["out_of_space_rows"], 1)
        self.assertEqual(report["out_of_space_truth"], [{"label": "new", "support": 1}])
        self.assertEqual(report["coverage"], 1 / 3)
        self.assertEqual(report["accuracy"], 1)
        self.assertEqual(report["per_label"][1]["support_status"], "NO_SUPPORT")
        self.assertEqual(report["per_label"][1]["predicted"], 0)

    def test_zero_support_and_zero_predictions_are_not_fabricated(self):
        report = evaluate_single_label(["A", "B"], [("A", "B")],
                                       split="train", unit="fragment")
        a, b = report["per_label"]
        self.assertIsNone(a["precision"])
        self.assertEqual(a["recall"], 0)
        self.assertEqual(a["f1"], 0)
        self.assertEqual(b["precision"], 0)
        self.assertIsNone(b["recall"])
        self.assertIsNone(b["f1"])
        self.assertIsNone(report["macro"]["precision"]["value"])
        self.assertEqual(report["macro"]["precision"]["defined_labels"], 0)
        self.assertEqual(report["macro"]["f1"]["value"], 0)

    def test_empty_and_no_eligible_rows(self):
        for rows in ([], [(None, "A"), ("new", "A")]):
            with self.subTest(rows=rows):
                report = evaluate_single_label(["A"], rows, split="test", unit="fragment")
                self.assertEqual(report["evaluated_rows"], 0)
                self.assertIsNone(report["accuracy"])
                self.assertIsNone(report["micro"]["f1"])
                self.assertIsNone(report["weighted"]["recall"]["value"])
                self.assertEqual(report["confusion"], [])
                self.assertEqual(report["coverage"], 0 if rows else None)

    def test_invalid_inputs_fail_closed(self):
        for labels, rows, split, unit in (
            ("A", [], "test", "fragment"),
            ([], [], "test", "fragment"),
            (["A", "A"], [], "test", "fragment"),
            ([" A"], [], "test", "fragment"),
            (["A"], [("A", "B")], "test", "fragment"),
            (["A"], [(None, "B")], "test", "fragment"),
            (["A"], [("", "A")], "test", "fragment"),
            (["A"], ["AA"], "test", "fragment"),
            (["A"], [("A", "A", "A")], "test", "fragment"),
            (["A"], [], "all", "fragment"),
            (["A"], [], "test", "mixed"),
        ):
            with self.subTest(labels=labels, rows=rows, split=split, unit=unit):
                with self.assertRaises(ValueError):
                    evaluate_single_label(labels, rows, split=split, unit=unit)


if __name__ == "__main__":
    unittest.main()
