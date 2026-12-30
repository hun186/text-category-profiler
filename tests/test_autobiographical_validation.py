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
from contextlib import redirect_stdout
from io import StringIO

from BertScript.autobiographical_validation import COHORT_FILE, prepare_copy
from BertScript.bl003_autobiographical_acceptance import main as acceptance_main
from BertScript.evaluation_content_matched import evaluate_content_matched_copy
from BertScript.prediction_evidence_reader import inspect_prediction_evidence_copy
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

    def test_token_observation_and_private_review_http(self):
        self.write_manifest([("A", "<script>" + " 長篇" * 160), ("B", "短文章"), (None, "未標註文章")])
        output, second = self.root / "cohort", self.root / "comparison"
        prepare_copy(self.manifest, self.labels, output)
        shutil.copytree(output, second)

        class Pipeline:
            def tokenizer(self, text, truncation, max_length, **options):
                ids = list(range(len(text) + 2))
                return {"input_ids": ids[:max_length] if truncation else ids}

            def preprocess(self, text, **kwargs):
                return {"input_ids": [self.tokenizer(text, **kwargs)["input_ids"]]}

            def __call__(self, texts, *, num_workers, top_k):
                self.prepared = [self.preprocess(text, truncation=True, max_length=128) for text in texts]
                return [[{"label": "A", "score": .8}, {"label": "B", "score": .2}] for _ in texts]

        pipeline = Pipeline()
        evidence = self.predict(output, factory=lambda *_: pipeline)
        comparison = self.predict(second, label="B")
        bound = inspect_prediction_evidence_copy(evidence, output / "test_results.tsv")
        self.assertEqual(bound["schema_version"], 5)
        self.assertEqual(len(pipeline.prepared[0]["input_ids"][0]), 128)
        self.assertIs(pipeline.preprocess.__func__, Pipeline.preprocess)
        self.assertNotIn(b"<script>", evidence.read_bytes())
        result = evaluate_content_matched_copy(output, evidence, autobiographical=True, collect_review=True)
        self.assertEqual(result["token_observation"], {"total_truncated": 1, "by_outcome": {"correct": 1}})
        self.assertEqual([row["outcome"] for row in result["review_rows"]], ["correct", "incorrect", "unlabeled"])

        logs, index = self.root / "logs", self.root / "index"
        logs.mkdir()
        index.mkdir()
        options = dict(evaluation_copy=(output, evidence), comparison_copies=[(second, comparison)],
                       autobiographical=True)
        snapshot = create_training_catalog_snapshot([logs], index)
        detail = f"/evaluation/review/{bound['run_id']}/0"
        self.assertEqual(create_app(snapshot, **options).test_client().get(detail).status_code, 404)
        private = create_app(snapshot, review_predictions=True, **options).test_client()
        self.assertNotIn("&lt;script&gt;", private.get(detail).get_data(as_text=True))
        self.assertIn("同一輸入的其他預測", private.get(detail).get_data(as_text=True))
        self.assertIn("符合 1 筆", private.get("/evaluation/review?mode=fp&predicted=A").get_data(as_text=True))
        self.assertIn("符合 1 筆", private.get("/evaluation/review?mode=unlabeled&position=3").get_data(as_text=True))
        self.assertIn("符合 2 筆", private.get("/evaluation/review?mode=all&stratum=unknown&order=tokens").get_data(as_text=True))
        self.assertEqual(private.get("/evaluation/review?path=outside").status_code, 400)
        enabled = create_app(snapshot, review_text=True, **options).test_client()
        detail_html = enabled.get(detail).get_data(as_text=True)
        self.assertIn("&lt;script&gt;", detail_html)
        self.assertNotIn("<script>", detail_html)
        self.assertNotIn("&lt;script&gt;", enabled.get("/evaluation/review?mode=all").get_data(as_text=True))
        with closing(sqlite3.connect(output / "test.sql3")) as db, db:
            db.execute("UPDATE sampleSrc SET text='modified' WHERE rowid=1")
        self.assertEqual(enabled.get(detail).status_code, 409)

    def test_acceptance_cli_uses_identical_private_copies(self):
        output = self.root / "packet"
        args = ["--manifest", str(self.manifest), "--labels", str(self.labels), "--output", str(output),
                "--model", "PytorchMMBERT", str(self.checkpoint), "128",
                "--model", "PytorchMMBERT", str(self.checkpoint), "256", "--no-serve"]
        with patch("BertScript.bl003_autobiographical_acceptance.predict_split_copy",
                   side_effect=lambda directory, **_: self.predict(directory)):
            with redirect_stdout(StringIO()) as stdout:
                self.assertEqual(acceptance_main(args), 0)
        command = json.loads(stdout.getvalue())
        self.assertIn("--compare-copy", command)
        self.assertIn("--review-predictions", command)
        self.assertNotIn("--review-text", command)
        first, second = output / "model-1", output / "model-2"
        self.assertEqual((first / "test.sql3").read_bytes(), (second / "test.sql3").read_bytes())
        with patch("BertScript.training_dashboard.create_app", wraps=create_app) as app:
            with patch("flask.Flask.run"):
                dashboard_main(command[3:])
            self.assertTrue(app.call_args.kwargs["review_predictions"])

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
