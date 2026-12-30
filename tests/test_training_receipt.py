import ast
import contextlib
import io
import json
import math
import os
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from BertScript.evaluation_snapshot import _digest_json
from BertScript.training_input_observation import DEV_LIMIT, observe_training_split, stage1_match
from BertScript.training_receipt import build_training_receipt, run_training_with_receipt
from BertScript.training_receipt_reader import read_training_receipt_copy


class TrainingReceiptTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "logs").mkdir()

    def prepared(self, dev=None):
        return build_training_receipt(
            labels=["A", "B", "C"], train_rows=[{"labels": 1}, {"labels": 1}, {"labels": 0}],
            dev_rows=[{"labels": 0}] if dev is None else dev, model_type="PytorchMMBERT",
            max_length=256, batch_size=12, epochs=3,
            evaluation_strategy="no" if dev == [] else "steps", save_only_model=True)

    def test_exact_prepared_counts_and_unknown_exposure(self):
        receipt = self.prepared()
        self.assertEqual([r["prepared_rows"] for r in receipt["splits"]["train"]["per_label"]],
                         [1, 2, 0])
        self.assertEqual(receipt["splits"]["dev"]["total_prepared_rows"], 1)
        self.assertIsNone(receipt["splits"]["train"]["per_label"][0]["original_documents"])
        self.assertIsNone(receipt["splits"]["train"]["per_label"][0]["actual_training_rows"])
        self.assertFalse(receipt["optimizer_exposure_verified"])
        self.assertEqual(self.prepared(dev=[])["splits"]["dev"]["total_prepared_rows"], 0)

    def test_started_and_returned_receipt(self):
        prepared = self.prepared()
        path = self.root / ("training-evidence-" + prepared["run_id"] + ".json")
        def train():
            started = json.loads(path.read_text())
            self.assertEqual(started["status"], "TRAIN_CALL_ENTERED")
        trainer = SimpleNamespace(train=train, state=SimpleNamespace(global_step=8))
        self.assertEqual(run_training_with_receipt(trainer, self.root, prepared), path)
        result = json.loads(path.read_text())
        self.assertEqual(result.pop("receipt_sha256"), _digest_json(result))
        self.assertEqual(result["status"], "TRAIN_CALL_RETURNED")
        self.assertEqual(result["reported_global_step"], 8)
        self.assertFalse(result["checkpoint_verified"])
        self.assertGreaterEqual(result["elapsed_seconds"], 0)
        with self.assertRaises(FileExistsError):
            run_training_with_receipt(trainer, self.root, prepared)

    def test_exception_receipt_does_not_store_exception_message(self):
        def train():
            raise RuntimeError("sensitive detail")
        with self.assertRaisesRegex(RuntimeError, "sensitive detail"):
            run_training_with_receipt(SimpleNamespace(train=train), self.root, self.prepared())
        path = next(self.root.glob("training-evidence-*.json"))
        self.assertNotIn("sensitive detail", path.read_text())
        result = json.loads(path.read_text())
        self.assertEqual(result["status"], "TRAIN_CALL_RAISED")
        self.assertEqual(result["exception_type"], "RuntimeError")

    def test_failed_terminal_publication_preserves_started_state(self):
        import BertScript.training_receipt as module
        real = module.os.replace
        calls = 0
        def replace(src, dst):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("injected publication failure")
            real(src, dst)
        with patch.object(module.os, "replace", side_effect=replace):
            with self.assertRaises(OSError):
                run_training_with_receipt(SimpleNamespace(train=lambda: None),
                                          self.root, self.prepared())
        path = next(self.root.glob("training-evidence-*.json"))
        self.assertEqual(json.loads(path.read_text())["status"], "TRAIN_CALL_ENTERED")
        self.assertFalse(list(self.root.glob("*.tmp")))

    def test_actual_train_entrypoint_opt_in_and_default_off(self):
        source = Path("BertScript/TextClassification_transformers.py")
        tree = ast.parse(source.read_text(encoding="utf-8"))
        nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and
                 n.name in ("trainModel", "tokenize_text", "validation_runtime_config", "optimizer_checkpoint_config")]
        for name, rows in (("train", [("B", "x" * 300), ("B", "short")]), ("dev", [("A", "sample")])):
            with contextlib.closing(sqlite3.connect(self.root / f"{name}.sql3")) as db, db:
                db.execute("CREATE TABLE sampleSrc (OutLabel TEXT, text TEXT)")
                db.executemany("INSERT INTO sampleSrc VALUES (?,?)", rows)

        def tokenize(text, truncation, max_length=None, **kwargs):
            tokens = list(text)
            return {"input_ids": tokens[:max_length] if truncation else tokens}

        for enabled in (False, True):
            received = []
            def trainer_factory(model, args, **kwargs):
                received.append(kwargs)
                return SimpleNamespace(train=lambda: None, state=SimpleNamespace(global_step=3))
            env = dict(os=os, math=math, Path=Path, outputDir=str(self.root), datasetDir=str(self.root),
                       model_checkpoint="fixture", tokenizer=tokenize, DEV_LIMIT=DEV_LIMIT,
                       observe_training_split=observe_training_split, stage1_match=stage1_match,
                       args=SimpleNamespace(ModelType="PytorchMMBERT", MaxSeqLength=256,
                                            SaveOptimizer=False, CaptureTrainingEvidence=enabled),
                       getTopicLabelList=lambda _: ["A", "B", "C"],
                       LoadSamples=lambda path, *a, **k: ([{"labels": 1}, {"labels": 1}]
                           if path.endswith("train.sql3") else [{"labels": 0}]),
                       torch=SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: False)),
                       AutoModelForSequenceClassification=SimpleNamespace(from_pretrained=lambda *a, **k: object()),
                       TrainingArguments=lambda **k: k, Trainer=trainer_factory,
                       compute_metrics=lambda p: {},
                       build_training_receipt=build_training_receipt,
                       run_training_with_receipt=run_training_with_receipt)
            exec(compile(ast.Module(body=nodes, type_ignores=[]), str(source), "exec"), env)
            with contextlib.redirect_stdout(io.StringIO()):
                env["trainModel"]()
            self.assertEqual(len(received[0]["train_dataset"]), 2)
            paths = list((self.root / "logs").glob("training-evidence-*.json"))
            self.assertEqual(len(paths), int(enabled))
            if enabled:
                result = read_training_receipt_copy(paths[0])
                self.assertEqual(result["status"], "TRAIN_CALL_RETURNED")
                self.assertEqual(result["splits"]["train"]["total_prepared_rows"], 2)
                self.assertEqual(result["schema_version"], 3)
                self.assertEqual(result["checkpoint_observation"]["status"], "NO_STEP_CHECKPOINT")
                data = result["loaded_data"]
                self.assertEqual(data["stage1"], {"status": "UNAVAILABLE"})
                self.assertEqual(data["splits"]["train"]["truncated_rows"], 1)
                self.assertEqual(data["splits"]["train"]["stored_sha256"], data["splits"]["train"]["loaded_sha256"])
                self.assertEqual(len(received[0]["train_dataset"][0]["input_ids"]), 256)

    def test_dev_cap_missing_and_invalid_storage_are_distinguished(self):
        dev = self.root / "dev.sql3"
        encode = lambda text: {"input_ids": list(text[:2])}
        rows, observed = observe_training_split(dev, {"A": 0}, encode, len, limit=2, optional=True)
        self.assertEqual((rows, observed["storage"]), ([], "ABSENT"))
        with contextlib.closing(sqlite3.connect(dev)) as db, db:
            db.execute("CREATE TABLE sampleSrc (OutLabel TEXT, text TEXT)")
            db.executemany("INSERT INTO sampleSrc VALUES (?,?)", [("A", "first"), ("A", "ok"), ("UNKNOWN", "third")])
        rows, observed = observe_training_split(dev, {"A": 0}, encode, len, limit=2, optional=True)
        self.assertEqual((len(rows), observed["stored_rows"], observed["excluded_by_limit"],
                          observed["truncated_rows"]), (2, 3, 1, 1))
        self.assertNotEqual(observed["stored_sha256"], observed["loaded_sha256"])
        with self.assertRaises(KeyError):
            observe_training_split(dev, {"A": 0}, encode, len, optional=True)


if __name__ == "__main__":
    unittest.main()
