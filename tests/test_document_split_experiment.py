from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest

import pandas as pd

from BertScript.dataset_content_receipt import capture_content_baseline, read_content_baseline
from BertScript.prediction_evidence import publish_prediction_evidence
from BertScript.prediction_source import load_prediction_source
from BertScript.split_prediction import predict_split_copy
from BertScript.stage1_output_capture import capture_generated_output
from BertScript.training_catalog_snapshot import create_training_catalog_snapshot
from BertScript.training_dashboard import create_app
from BertScript.training_input_observation import observe_training_split, stage1_match
from BertScript.training_receipt import build_training_receipt, run_training_with_receipt
from DatasetConverter.core.dataset_lineage import DOCUMENT_COLUMN, document_content_key
from DatasetConverter.core.dataset_split import build_split_plan
from DatasetConverter.core.document_split import split_document_groups


class DocumentSplitTests(unittest.TestCase):
    def test_cross_label_group_fixed_reservation_unknown_and_train_coverage(self):
        ids = [document_content_key(value) for value in ("alpha", "beta", "gamma")]
        rows = pd.DataFrame({"OutLabel": ["A", "B", "A", "C", "D", "A"],
                             DOCUMENT_COLUMN: [ids[0], ids[0], ids[1], None, ids[2], ids[1]]},
                            index=[0, 0, 1, 1, 2, 2])
        fixed = pd.DataFrame({DOCUMENT_COLUMN: [ids[0], None]})
        plan = build_split_plan(len(rows), train_ratio=.5, test_ratio=.2)
        splits, diagnostics = split_document_groups(rows, fixed, plan, seed=17)
        assigned = dict(splits)
        self.assertEqual(assigned["test"]["OutLabel"].tolist(), ["A", "B"])
        self.assertEqual(set(assigned["train"]["OutLabel"]), {"A", "C", "D"})
        self.assertEqual(sum(len(frame) for _, frame in splits), len(rows))
        self.assertEqual(diagnostics, {"unknown_regular_rows_in_train": 1,
            "regular_rows_reserved_for_fixed_test": 2, "labels_missing_train": ["B"]})
        reordered, _ = split_document_groups(rows.iloc[::-1], fixed, plan, seed=17)
        self.assertEqual([set(frame[DOCUMENT_COLUMN]) for _, frame in splits],
                         [set(frame[DOCUMENT_COLUMN]) for _, frame in reordered])


class DocumentSplitExperimentTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.source = self.root / "source"
        self.fixed = self.root / "fixed"
        self.labels = self.root / "labels.txt"
        self.labels.write_text("A\nB\n", encoding="utf-8")
        self.write_source(self.source, "A", "shared.txt", "abcdefghABCDEFGHijklmnopQRSTUVWX")
        self.write_source(self.source, "A", "other.txt", "ijklQRSTaaBBAABBxyxyxyxy")
        self.write_source(self.source, "B", "separate.txt", "STABSTABXYZXYZXYZABCDEFG")
        self.write_source(self.fixed, "A", "renamed.txt", "abcdefghABCDEFGHijklmnopQRSTUVWX")
        with closing(sqlite3.connect(self.source / "CZJ_SamplesFile_import.sql3")) as db, db:
            db.execute("CREATE TABLE sampleSrc (file TEXT, InLabel TEXT, OutLabel TEXT, text TEXT, PartNO INTEGER)")
            db.execute("INSERT INTO sampleSrc VALUES ('path-displays-like-a-doc', 'B', 'B', 'legacy imported piece', 0)")

    def write_source(self, root, label, name, text):
        folder = root / f"#T#[{label}]"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")

    def invoke(self, output, *extra):
        return subprocess.run([sys.executable, "-m", "DatasetConverter.document_split_experiment",
            "--source", str(self.source), "--fixed-source", str(self.fixed), "--labels", str(self.labels),
            "--output", str(output), "--seed", "17", "--width", "8", "--train-ratio", ".5",
            "--test-ratio", ".2", "--augment-to", "6", *extra], capture_output=True, text=True, timeout=90)

    def prepare_evaluation(self, source, name, *, changed=False, captured=True, binding=None):
        root = self.root / name
        root.mkdir()
        for basename in ("test.sql3", "TopicAnalysis_LabelList.txt"):
            shutil.copyfile(source / basename, root / basename)
        with closing(sqlite3.connect(root / "test.sql3")) as db, db:
            if changed:
                db.execute("UPDATE sampleSrc SET text='changed fixture' WHERE rowid=(SELECT min(rowid) FROM sampleSrc)")
            labels = [row[0] for row in db.execute("SELECT OutLabel FROM sampleSrc ORDER BY rowid")]
        if binding is not None:
            checkpoint = root / "checkpoint-1"
            checkpoint.mkdir()
            (checkpoint / "config.json").write_text(json.dumps({"id2label": {"0": "A", "1": "B"}}))
            (checkpoint / "model.safetensors").write_bytes(name.encode())
            (checkpoint / "tokenizer.json").write_bytes(b"fixture tokenizer")
            ordered_predictions = iter(labels)
            evidence = predict_split_copy(root, split="test", checkpoint=checkpoint,
                model_type="PytorchMMBERT", max_length=256, stage1_output_evidence=binding,
                predictor_factory=lambda *_: lambda xs: [{"label": next(ordered_predictions), "score": .8} for _ in xs])
            return root, evidence
        inputs, source_rows, digest = load_prediction_source(root / "test.sql3")
        tsv = root / "test_results.tsv"
        tsv.write_text("".join(label + "\n" for label in labels), encoding="utf-8")
        capture = dict(source_rows=source_rows, source_dataset_sha256=digest) if captured else {}
        evidence = publish_prediction_evidence(root, inputs=inputs,
            predictions=[{"label": label, "score": .8} for label in labels],
            ranked=False, result_path=tsv, max_length=256, **capture)
        return root, evidence

    def test_cli_comparison_writers_and_joint_dashboard_binding(self):
        source_before = {p: p.read_bytes() for p in self.source.rglob("*") if p.is_file()}
        output = self.root / "compare"
        documents = self.root / "full-documents.jsonl"
        documents.write_text(
            '{"id":"doc_01","split":"train","text":"相同文本可跨集合出現"}\n'
            '{"id":"doc_02","split":"test","text":"相同文本可跨集合出現"}\n', encoding="utf-8")
        result = self.invoke(output, "--near-document-manifest", str(documents))
        self.assertEqual(result.returncode, 0, result.stdout[-4000:] + result.stderr)
        near = json.loads((output / "near-document-overlap.json").read_bytes())
        self.assertEqual(near["matching_candidates"], 1)
        report = json.loads((output / "comparison.json").read_bytes())
        self.assertEqual(set(report["strategies"]), {"legacy", "grouped"})
        self.assertGreater(report["peak_process_rss_bytes"], 0)
        self.assertGreater(report["output_bytes"], 0)
        grouped = report["strategies"]["grouped"]
        legacy = report["strategies"]["legacy"]
        self.assertTrue(any(pair["documents"] for pair in legacy["exact_document_overlaps"]))
        self.assertTrue(all(pair["documents"] == 0 for pair in grouped["exact_document_overlaps"]))
        self.assertEqual(grouped["regular_rows_reserved_for_fixed_test"], 4)
        self.assertEqual(grouped["unknown_regular_rows_in_train"], 1)
        self.assertEqual(grouped["final_splits"]["test_output"]["unverified_rows"], 0)
        self.assertGreater(grouped["augmented_rows"], 0)
        self.assertNotIn("legacy imported piece", (output / "comparison.json").read_text())
        self.assertEqual(source_before, {p: p.read_bytes() for p in self.source.rglob("*") if p.is_file()})
        self.assertEqual(self.invoke(output).returncode, 2)
        self.assertEqual(report, json.loads((output / "comparison.json").read_bytes()))
        again = self.root / "again"
        self.assertEqual(self.invoke(again, "--strategy", "grouped").returncode, 0)
        content = output / grouped["content_evidence"]
        self.assertEqual(read_content_baseline(content)["splits"],
                         read_content_baseline(again / "grouped/output-content.json")["splits"])

        train = output / "grouped"
        produced = capture_generated_output(train, output / grouped["count_evidence"])
        self.assertEqual(read_content_baseline(produced), read_content_baseline(content))
        observed, prepared = {}, {}
        for split in ("train", "dev"):
            prepared[split], observed[split] = observe_training_split(train / f"{split}.sql3", {"A": 0, "B": 1},
                lambda text: {"input_ids": list(text[:8])}, len, optional=split == "dev")
        self.assertEqual(stage1_match(train, observed)["status"], "AMBIGUOUS")
        content.rename(self.root / "original-producer.json")
        self.assertEqual(stage1_match(train, observed)["status"], "MATCHED")
        changed = {**observed, "train": {**observed["train"], "stored_sha256": "f" * 64}}
        self.assertEqual(stage1_match(train, changed)["status"], "MISMATCH")
        content = produced
        with closing(sqlite3.connect(train / "train.sql3")) as db:
            self.assertEqual({r[1] for r in db.execute("PRAGMA table_info(sampleSrc)")}, {"index", "OutLabel", "text"})
            self.assertEqual(db.execute("SELECT count(*) FROM sampleSrc").fetchone()[0],
                             grouped["final_splits"]["train_output"]["rows"])
        logs, index = self.root / "logs", self.root / "index"
        logs.mkdir()
        index.mkdir()
        snapshot = create_training_catalog_snapshot([logs], index)
        primary = self.prepare_evaluation(train, "model-a", binding=content)
        exact = self.prepare_evaluation(train, "model-b", binding=content)
        wrong = self.prepare_evaluation(train, "different-test", changed=True)
        older = self.prepare_evaluation(train, "v1-evidence", captured=False)
        count_copy = (train, output / grouped["count_evidence"])
        trained = self.root / "trainer-output"
        trained.mkdir()
        shutil.copyfile(primary[0] / "TopicAnalysis_LabelList.txt", trained / "TopicAnalysis_LabelList.txt")
        receipt = build_training_receipt(labels=["A", "B"], train_rows=prepared["train"], dev_rows=prepared["dev"],
            model_type="PytorchMMBERT", max_length=8, batch_size=2, epochs=1,
            evaluation_strategy="steps" if prepared["dev"] else "no", save_only_model=True,
            loaded_data={"splits": observed, "stage1": stage1_match(train, observed)})
        copy_checkpoint = lambda: shutil.copytree(primary[0] / "checkpoint-1", trained / "checkpoint-1")
        training_receipt = run_training_with_receipt(SimpleNamespace(train=copy_checkpoint,
            state=SimpleNamespace(global_step=1)), logs, receipt, output_dir=trained)
        linked_snapshot = create_training_catalog_snapshot([logs], index)
        linked = create_app(linked_snapshot, evaluation_copy=primary, training_receipt_copy=training_receipt,
            dataset_count_copy=count_copy, dataset_content_baseline=content).test_client()
        linked_page = linked.get("/evaluation").get_data(as_text=True)
        self.assertIn("載入前處理", linked_page)
        self.assertIn("已核對同一產製批次", linked_page)
        self.assertIn("Optimizer 實際曝光量未驗證", linked_page)
        client = create_app(snapshot, evaluation_copy=primary, comparison_copies=[exact, wrong, older],
                            dataset_count_copy=count_copy, dataset_content_baseline=content).test_client()
        page = client.get("/evaluation").get_data(as_text=True)
        self.assertIn("來源與模型效能聯合診斷", page)
        self.assertIn("按可追溯 Train 文件數分層", page)
        self.assertIn("筆文件身分未驗證", page)
        self.assertIn("Precision", page)
        self.assertNotIn("legacy imported piece", page)
        for pair in (wrong, older):
            run = pair[1].stem.removeprefix("prediction-evidence-")
            unmatched = client.get("/evaluation?run=" + run).get_data(as_text=True)
            self.assertIn("聯合診斷未驗證", unmatched)
            self.assertNotIn("按可追溯 Train 文件數分層", unmatched)
        self.assertEqual(client.get("/comparison").get_data(as_text=True).count("已配對 Stage 1 Test"), 2)
        baseline = self.root / "operator.json"
        baseline.write_text(json.dumps(capture_content_baseline(*count_copy), sort_keys=True,
                                       ensure_ascii=True) + "\n", encoding="ascii")
        client = create_app(snapshot, evaluation_copy=primary, dataset_count_copy=count_copy,
                            dataset_content_baseline=baseline).test_client()
        self.assertIn("聯合診斷未驗證", client.get("/evaluation").get_data(as_text=True))
        # Identical Test text and labels from a separate experiment do not
        # authorize attaching that experiment's Train diagnostics to a run.
        alternate = again / "grouped"
        alternate_count, = (alternate / "OnlyForRecord").glob("dataset-count-evidence-*.json")
        client = create_app(snapshot, evaluation_copy=primary, dataset_count_copy=(alternate, alternate_count),
                            dataset_content_baseline=alternate / "output-content.json").test_client()
        self.assertIn("聯合診斷未驗證", client.get("/evaluation").get_data(as_text=True))
        with self.assertRaisesRegex(ValueError, "Stage 1 Test content does not match"):
            self.prepare_evaluation(train, "binding-with-wrong-test", changed=True, binding=content)
