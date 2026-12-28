from contextlib import closing
import json
from pathlib import Path
from unittest.mock import patch
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from BertScript.autobiographical_validation import COHORT_FILE, prepare_copy
from BertScript.evaluation_content_matched import evaluate_content_matched_copy
from BertScript.split_prediction import main as prediction_main, predict_split_copy
from BertScript.training_catalog_snapshot import create_training_catalog_snapshot
from BertScript.training_dashboard import create_app, main as dashboard_main


class AutobiographicalValidationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.labels = self.root / "labels.txt"
        self.labels.write_text("A\nB\n", encoding="utf-8")
        self.checkpoint = self.root / "checkpoint-1"
        self.checkpoint.mkdir()
        (self.checkpoint / "config.json").write_text(json.dumps({"id2label": {"0": "A", "1": "B"}}))
        (self.checkpoint / "model.safetensors").write_bytes(b"synthetic checkpoint bytes")
        (self.checkpoint / "tokenizer.json").write_bytes(b"synthetic tokenizer bytes")
        self.documents = [("A", "synthetic first autobiography\nwith a second paragraph"),
                          ("B", "synthetic second autobiography"),
                          (None, "synthetic unlabelled autobiography"),
                          ("OUTSIDE", "synthetic out-of-space autobiography")]
        self.manifest = self.root / "documents.jsonl"
        self.write_manifest(self.documents)

    def write_manifest(self, rows):
        self.manifest.write_text("".join(json.dumps({"label": label, "text": text}) + "\n"
                                         for label, text in rows), encoding="utf-8")

    def invoke_prepare(self, path):
        return subprocess.run([sys.executable, "-m", "BertScript.autobiographical_validation",
            "--manifest", str(self.manifest), "--labels", str(self.labels), "--output", str(path)],
            capture_output=True, text=True, timeout=60)

    def predict(self, directory, label="A", factory=None):
        def fixture(_checkpoint, _max_length):
            return lambda inputs: [{"label": label, "score": .7} for _ in inputs]

        return predict_split_copy(directory, split="test", checkpoint=self.checkpoint,
            model_type="PytorchMMBERT", max_length=128, autobiographical=True,
            predictor_factory=factory or fixture)

    def test_cli_to_prediction_and_dashboard_preserves_document_units(self):
        output = self.root / "cohort"
        run = self.invoke_prepare(output)
        self.assertEqual(run.returncode, 0, run.stderr)
        with closing(sqlite3.connect(output / "test.sql3")) as db:
            self.assertEqual(db.execute("SELECT OutLabel, text FROM sampleSrc ORDER BY rowid").fetchall(), self.documents)
        self.assertEqual(self.invoke_prepare(output).returncode, 2)
        second = self.root / "compare"
        shutil.copytree(output, second)
        before = (output / COHORT_FILE).read_bytes(), (output / "test.sql3").read_bytes()
        self.assertNotIn(b"synthetic", before[0])
        evidence = self.predict(output)
        comparison = self.predict(second, label="B")
        with self.assertRaisesRegex(ValueError, "stored text or label"):
            evaluate_content_matched_copy(output, evidence)
        result = evaluate_content_matched_copy(output, evidence, autobiographical=True)
        report = result["report"]
        self.assertEqual(report["unit"], "document")
        self.assertEqual((report["total_rows"], report["evaluated_rows"], report["unlabeled_rows"],
                          report["out_of_space_rows"]), (4, 2, 1, 1))
        self.assertEqual(report["accuracy"], .5)
        self.assertEqual(result["unlabeled_predictions"], [{"label": "A", "count": 1}])
        self.assertFalse(result["independent_test_verified"])
        self.assertEqual(before, ((output / COHORT_FILE).read_bytes(), (output / "test.sql3").read_bytes()))

        logs, index = self.root / "logs", self.root / "index"
        logs.mkdir()
        index.mkdir()
        snapshot = create_training_catalog_snapshot([logs], index)
        client = create_app(snapshot, evaluation_copy=(output, evidence),
                            comparison_copies=[(second, comparison)], autobiographical=True).test_client()
        web = client.get("/evaluation").get_data(as_text=True)
        self.assertIn("自傳文本泛化評估", web)
        self.assertIn("未標註文件的預測分布", web)
        self.assertIn("128 token", web)
        self.assertNotIn("synthetic first autobiography", web)
        self.assertIn("相同評估列與標籤", client.get("/comparison").get_data(as_text=True))

    def test_duplicate_and_tampered_cohorts_fail_closed(self):
        self.write_manifest([("A", "duplicate text"), ("B", "duplicate text")])
        output = self.root / "duplicates"
        self.assertEqual(self.invoke_prepare(output).returncode, 2)
        self.assertFalse(output.exists())
        self.write_manifest(self.documents)
        output = self.root / "fresh"
        cohort = prepare_copy(self.manifest, self.labels, output)
        with closing(sqlite3.connect(output / "test.sql3")) as db, db:
            db.execute("UPDATE sampleSrc SET text='replacement' WHERE rowid=1")
        with self.assertRaisesRegex(ValueError, "cohort does not match"):
            self.predict(output, factory=lambda *_: self.fail("model must not load for changed cohort"))
        self.assertFalse((output / "test_results.tsv").exists())
        self.assertTrue(cohort.is_file())

    def test_no_truth_has_no_document_accuracy_score(self):
        self.write_manifest([(None, "synthetic unlabeled document")])
        output = self.root / "unlabelled"
        prepare_copy(self.manifest, self.labels, output)
        evidence = self.predict(output)
        result = evaluate_content_matched_copy(output, evidence, autobiographical=True)
        self.assertEqual(result["report"]["unlabeled_rows"], 1)
        self.assertEqual(result["report"]["evaluated_rows"], 0)
        self.assertIsNone(result["report"]["accuracy"])
        self.assertIsNone(result["report"]["macro"]["f1"]["value"])

    def test_prediction_and_dashboard_cli_pass_explicit_modes(self):
        with patch("BertScript.split_prediction.predict_split_copy", return_value=Path("evidence.jsonl")) as predict:
            prediction_main(["--directory", "copy", "--split", "test", "--checkpoint", "checkpoint-1",
                             "--model-type", "PytorchMMBERT", "--max-length", "128", "--autobiographical"])
            self.assertTrue(predict.call_args.kwargs["autobiographical"])
        with patch("BertScript.training_dashboard.create_app") as create:
            dashboard_main(["serve", "--snapshot", "catalog.json", "--evaluation-copy", "copy", "evidence.jsonl",
                            "--autobiographical-validation"])
            self.assertTrue(create.call_args.kwargs["autobiographical"])
            self.assertEqual(create.call_args.kwargs["evaluation_copy"], ["copy", "evidence.jsonl"])
