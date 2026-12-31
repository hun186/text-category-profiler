import ast
import contextlib
import io
import json
import os
import sqlite3
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from BertScript.prediction_alignment import indexed_prediction_batch, restore_prediction_order
from BertScript.prediction_evidence import publish_prediction_evidence
from BertScript.prediction_source import load_prediction_source
from BertScript.prediction_model_identity import capture_model_manifest
from text_category_profiler.core.collection_utils import SplitList


class PredictionAlignmentTests(unittest.TestCase):
    def test_out_of_order_worker_results_restored(self):
        first = indexed_prediction_batch(0, 2, ["A", "B"])
        second = indexed_prediction_batch(2, 1, ["C"])
        self.assertEqual(restore_prediction_order([(0, 2), (2, 1)], [second, first]),
                         ["A", "B", "C"])

    def test_missing_duplicate_wrong_id_and_count_rejected(self):
        spans = [(0, 2), (2, 1)]
        for batches in ([(0, ["A", "B"])],
                        [(0, ["A", "B"]), (0, ["A", "B"])],
                        [(0, ["A", "B"]), (3, ["C"])],
                        [(0, ["A"]), (2, ["B", "C"])],
                        [(True, ["A", "B"]), (2, ["C"])],
                        [None]):
            with self.subTest(batches=batches):
                with self.assertRaises(ValueError):
                    restore_prediction_order(spans, batches)
        for spans in ([(1, 1)], [(0, 0)], [(0, 2), (1, 1)]):
            with self.assertRaises(ValueError):
                restore_prediction_order(spans, [])

    def test_worker_output_count_and_shape_fail_closed(self):
        for result in ([], ["A", "B"], None, {"label": "A"}):
            with self.assertRaises(ValueError):
                indexed_prediction_batch(0, 1, result)

    def _production(self, root, *, missing=False, ranked=False, capture=False):
        if capture:
            checkpoint = root / "checkpoint-1"
            checkpoint.mkdir()
            (checkpoint / "model.safetensors").write_bytes(b"fixture weights")
            (checkpoint / "tokenizer.json").write_bytes(b"fixture tokenizer")
            (checkpoint / "config.json").write_text(json.dumps(
                {"id2label": {"0": "A", "1": "B", "2": "C"}}), encoding="utf-8")
            (root / "TopicAnalysis_LabelList.txt").write_bytes(b"A\nB\nC\n")
            with sqlite3.connect(root / "test.sql3") as db:
                db.execute("CREATE TABLE sampleSrc (OutLabel TEXT, text TEXT)")
                db.executemany("INSERT INTO sampleSrc VALUES (?, ?)", [(x, x) for x in ("A", "B", "C")])
        source = Path("BertScript/TextClassification_transformers.py")
        parsed = ast.parse(source.read_text(encoding="utf-8"))
        nodes = [node for node in parsed.body if
                 isinstance(node, (ast.FunctionDef, ast.ClassDef))
                 and node.name in ("classifierJob", "PredictSamples")]
        def pipeline(*args, **kwargs):
            def predict(texts):
                if ranked:
                    return [[{"label": text, "score": .8},
                             {"label": "other", "score": .2}] for text in texts]
                return [{"label": text, "score": .8} for text in texts]
            return predict

        class ReorderingScheduler:
            def __init__(self, jobs=None, **kwargs):
                self.jobs = jobs
            def ComputeSPCNProcess(self):
                return 5
            def run(self):
                values = [job.proc() for job in self.jobs]
                if missing:
                    values.pop()
                return values[::-1]

        env = dict(
            os=os, json=json, platform=SimpleNamespace(system=lambda: "Linux"),
            outputDir=str(root), datasetDir=str(root), args=SimpleNamespace(MaxSeqLength=256, ModelType="PytorchMMBERT"),
            inspect_pytorch_output_candidate=lambda path: SimpleNamespace(
                usable=True, checkpoint="checkpoint-1", model_file="model.safetensors"),
            torch=SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: False)),
            report_classifier_device=Mock(), LoadSamples=lambda *a, **k: ["A", "B", "C"],
            SplitList=SplitList, multicoreJob=ReorderingScheduler, pipeline=pipeline,
            indexed_prediction_batch=indexed_prediction_batch,
            restore_prediction_order=restore_prediction_order,
            publish_prediction_evidence=publish_prediction_evidence,
            load_prediction_source=load_prediction_source,
            capture_model_manifest=capture_model_manifest,
        )
        exec(compile(ast.Module(body=nodes, type_ignores=[]), str(source), "exec"), env)
        with contextlib.redirect_stdout(io.StringIO()):
            env["PredictSamples"](ActiveHTCZeroshot=ranked, capture_prediction_evidence=capture)

    def test_actual_prediction_entrypoint_restores_order_and_legacy_format(self):
        for ranked in (False, True):
            with self.subTest(ranked=ranked), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "logs").mkdir()
                self._production(root, ranked=ranked)
                self.assertEqual((root / "test_results.tsv").read_text(encoding="utf-8"),
                                 "A\nB\nC\n")
                self.assertFalse(list((root / "logs").glob("prediction-evidence-*.jsonl")))

    def test_actual_entrypoint_opt_in_publishes_aligned_evidence(self):
        for ranked in (False, True):
            with self.subTest(ranked=ranked), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "logs").mkdir()
                self._production(root, ranked=ranked, capture=True)
                files = list((root / "logs").glob("prediction-evidence-*.jsonl"))
                self.assertEqual(len(files), 1)
                rows = [json.loads(line) for line in files[0].read_text().splitlines()]
                self.assertEqual([row["prediction"] for row in rows[1:-1]], ["A", "B", "C"])
                self.assertEqual(rows[-1]["row_count"], 3)
                self.assertEqual(rows[0]["schema_version"], 3)
                self.assertEqual(rows[0]["model_manifest"]["checkpoint"], "checkpoint-1")
                self.assertEqual([row["sqlite_rowid"] for row in rows[1:-1]], [1, 2, 3])
                self.assertEqual(rows[0]["ranked_pipeline_output"], ranked)

    def test_actual_entrypoint_missing_batch_preserves_existing_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "logs").mkdir()
            result = root / "test_results.tsv"
            result.write_bytes(b"prior\n")
            with self.assertRaisesRegex(ValueError, "PREDICTION_BATCH_MISSING"):
                self._production(root, missing=True)
            self.assertEqual(result.read_bytes(), b"prior\n")
            self.assertFalse((root / "logs" / "pred_output.txt").exists())


if __name__ == "__main__":
    unittest.main()
