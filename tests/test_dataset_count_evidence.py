import ast
from copy import deepcopy
import hashlib
import os
from types import SimpleNamespace
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

try:
    import pandas as pd
except ModuleNotFoundError:
    pd = None

from DatasetConverter.core.dataset_count_evidence import DatasetCountEvidence, publish_dataset_count_evidence
from DatasetConverter.core.dataset_split import augment_training_rows, deduplicate_dataset_rows


@unittest.skipIf(pd is None, "pandas is not installed")
class DatasetCountEvidenceTests(unittest.TestCase):
    def fixture(self):
        frame = pd.DataFrame({"file":["private/source","private/source","other","private/source","other"],
                              "OutLabel":["A","A","B","A","B"], "text":["one","one","two","three","four"]})
        unique = deduplicate_dataset_rows(frame)
        train, dev, test = unique.iloc[:2], unique.iloc[2:3], unique.iloc[3:]
        augmented, _ = augment_training_rows(train, 2, str.upper)
        empty = frame.iloc[:0]
        return {"regular_before_dedup":frame,"regular_after_dedup":unique,
                "train_source":train,"train_output":augmented,"dev":dev,
                "test_regular":test,"test_fixed":empty,"test_es":empty,"test_output":test}

    def test_real_dedup_augmentation_and_key_overlap(self):
        obs = DatasetCountEvidence()
        for key, value in self.fixture().items():
            obs.observe(key, value)
        report = obs.finish()
        self.assertEqual(report["removed_duplicate_rows"], 1)
        self.assertEqual(report["augmented_rows"], 2)
        self.assertEqual(report["augmentation_per_label"], [{"label":"A","added_rows":1},{"label":"B","added_rows":1}])
        self.assertEqual([x["distinct_shared_keys"] for x in report["source_key_overlaps"]], [1,1,0])
        self.assertIsNone(report["original_document_counts"])
        self.assertFalse(report["independent_test_verified"])
        self.assertFalse(report["persisted_rows_verified"])
        with tempfile.TemporaryDirectory() as root:
            path = publish_dataset_count_evidence(root, report)
            raw = path.read_bytes()
            self.assertNotIn(b"private/source", raw)
            self.assertNotIn(b'"text"', raw)
            record = json.loads(raw)
            digest = record.pop("receipt_sha256")
            self.assertEqual(digest, hashlib.sha256(json.dumps(record,sort_keys=True,ensure_ascii=True,
                allow_nan=False).encode("ascii")).hexdigest())
            self.assertNotEqual(path, publish_dataset_count_evidence(root, report))

    def test_missing_keys_not_counted_as_documents(self):
        frame = pd.DataFrame({"file":[None,"","same","same"], "OutLabel":["A"]*4})
        obs = DatasetCountEvidence()
        obs.observe("train_source", frame)
        row = obs._observations["train_source"]
        self.assertEqual(row["rows_missing_source_key"], 2)
        self.assertEqual(row["distinct_source_keys"], 1)
        with self.assertRaises(ValueError):
            obs.finish()

    def test_bounds_and_duplicate_observation_fail_closed(self):
        obs = DatasetCountEvidence()
        frame = self.fixture()["train_source"]
        with patch("DatasetConverter.core.dataset_count_evidence.MAX_SOURCE_KEYS", 1):
            with self.assertRaisesRegex(ValueError, "source-key limit"):
                obs.observe("train_source", frame)
        obs = DatasetCountEvidence()
        obs.observe("train_source", frame)
        with self.assertRaises(ValueError):
            obs.observe("train_source", frame)

    def test_generator_actual_class_with_private_writers_opt_in_and_default(self):
        # Execute the actual generator class body, with explicit local adapters
        # instead of importing optional ML/network/production runtime modules.
        from DatasetConverter.core import dataset_split
        from DatasetConverter.core.sample_schema import preserve_empty_source_metadata_schema
        source = Path(__file__).resolve().parents[1] / "DatasetConverter" / "DataConverter.py"
        tree = ast.parse(source.read_text(encoding="utf-8"))
        node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "DatasetGenerator")
        for enabled in (False, True):
            for fail in (False, True):
                with self.subTest(enabled=enabled, writer_failure=fail), tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    (root / "OnlyForRecord").mkdir()
                    events = []

                    class Writer:
                        def __init__(self, frame, path, **kwargs):
                            self.frame, self.path = frame, path
                        def run(self):
                            if fail and Path(self.path).name == "train":
                                raise RuntimeError("fixture writer failure")
                            self.frame.to_csv(self.path + ".tsv", sep="\t", index=False)
                            events.append(Path(self.path).name)

                    class Jobs:
                        def __init__(self, jobs, **kwargs):
                            self.jobs = jobs
                        def run(self):
                            for job in self.jobs:
                                job.run()

                    def publish(path, evidence):
                        self.assertIn("train", events)
                        return publish_dataset_count_evidence(path, evidence)

                    ns = {name: getattr(dataset_split, name) for name in (
                        "augment_training_rows", "build_split_plan", "deduplicate_dataset_rows",
                        "ensure_train_covers_labels", "expand_train_to_cover_labels", "iter_dataset_splits")}
                    ns.update(os=os, json=json, deepcopy=deepcopy,
                        DatasetCountEvidence=DatasetCountEvidence, publish_dataset_count_evidence=publish,
                        dfOutputer=Writer, multicoreJob=Jobs,
                        MPlogger=lambda **kwargs: SimpleNamespace(logW=lambda **kw: None),
                        key_values=lambda *a, **k: None, info=lambda *a, **k: None,
                        warning=lambda *a, **k: None, summarize_sequence=lambda *a, **k: "",
                        SourceSpec=lambda **kw: kw, SourceRole=SimpleNamespace(FIXED_TEST="fixed"),
                        discover_source_spec=lambda *a, **k: [], walk_files=lambda *a, **k: [],
                        empty_dataframe=pd.DataFrame, concat_dataframes=pd.concat,
                        preserve_empty_source_metadata_schema=preserve_empty_source_metadata_schema,
                        random_replace=lambda text, **kw: text)
                    exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), "exec"), ns)
                    frame = self.fixture()["regular_before_dedup"].copy()
                    generator = ns["DatasetGenerator"](frame, OUTPUTMAIN=str(root / "all"),
                        datasetSubDir=str(root), datasetCountOFN=str(root / "dataset.txt"),
                        DatasetRatio={"Train": .5, "Test": .25},
                        DataAugmentationGoal=2, cli_args=SimpleNamespace(CaptureDatasetEvidence=enabled))
                    if fail:
                        with self.assertRaisesRegex(RuntimeError, "fixture writer failure"):
                            generator.run()
                    else:
                        result = generator.run()
                        self.assertEqual(result["train"], 4)
                    artifacts = list((root / "OnlyForRecord").glob("dataset-count-evidence-*"))
                    self.assertEqual(len(artifacts), int(enabled and not fail))
                    if artifacts:
                        record = json.loads(artifacts[0].read_bytes())
                        self.assertEqual(record["observations"]["train_output"]["rows"], 4)
                        self.assertEqual(record["removed_duplicate_rows"], 1)
                        self.assertEqual(record["augmented_rows"], 2)
                        self.assertEqual(list(pd.read_csv(root / "train.tsv", sep="\t").columns),
                                         ["OutLabel", "text"])

    def test_publish_failure_cleans_temporary_file(self):
        obs = DatasetCountEvidence()
        for key, value in self.fixture().items():
            obs.observe(key, value)
        with tempfile.TemporaryDirectory() as root:
            with patch("DatasetConverter.core.dataset_count_evidence.os.replace", side_effect=OSError("injected")):
                with self.assertRaises(OSError):
                    publish_dataset_count_evidence(root, obs.finish())
            self.assertEqual(list(Path(root).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
