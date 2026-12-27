import contextlib
from copy import deepcopy
import io
from pathlib import Path
import pickle
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest

from BertScript.dataset_content_receipt import capture_content_baseline
from BertScript.dataset_count_evidence_reader import _validate_lineage_overlaps, read_dataset_count_evidence
from BertScript.training_catalog_snapshot import create_training_catalog_snapshot
from BertScript.training_dashboard import create_app
from DatasetConverter import DataConverter
from DatasetConverter.core.dataset_count_evidence import DatasetCountEvidence, publish_dataset_count_evidence
from DatasetConverter.core.dataset_lineage import DOCUMENT_COLUMN, SPLIT_PAIRS, TracedRows, document_content_key


class DatasetLineageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dataset = self.root / "dataset"
        self.records = self.dataset / "OnlyForRecord"
        self.records.mkdir(parents=True)
        logs = self.root / "logs"
        catalog = self.root / "catalog"
        logs.mkdir()
        catalog.mkdir()
        self.snapshot = create_training_catalog_snapshot([logs], catalog)
        self.args = SimpleNamespace(CaptureDatasetEvidence=True)
        self.settings = {
            "LabelList": ["A", "B", "C"], "tpcTree": [], "tokenizationWrap": False,
            "WIDTH": 8, "RBActive": False,
            "sampleMethod": {"nBound": {"default": 99}, "RandomSample": False, "LenLBD": 4},
        }

    def text_file(self, parent, label, name, text):
        directory = parent / f"#T#[{label}]"
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / name
        path.write_text(text, encoding="utf-8")
        return path

    def build(self, regular, fixed=None):
        evidence = DatasetCountEvidence(capture_lineage=True)
        output = str(self.dataset / "all")
        with contextlib.chdir(self.root), contextlib.redirect_stdout(io.StringIO()):
            frame = DataConverter.BuildSamplesDfFromPaths(
                datasetSubDir=str(self.dataset), ROOTPATHList=[str(regular)], OUTPUTMAIN=output,
                DCkwargs=self.settings, cli_args=self.args, evidence=evidence,
                RemoveDumpArticle=False,
            )
            generator = DataConverter.DatasetGenerator(
                frame, OUTPUTMAIN=output, datasetSubDir=str(self.dataset),
                datasetCountOFN=str(self.records / "dataset.txt"), IndexCols=["text", "Src"],
                DatasetRatio={"Train": .34, "Test": .34}, DataAugmentationGoal=4,
                FixedTestPATHList=[str(fixed)] if fixed else [],
                DCkwargs=self.settings, cli_args=self.args, evidence=evidence,
            )
            generator.run()
        receipt, = self.records.glob("dataset-count-evidence-*.json")
        return receipt, read_dataset_count_evidence(receipt)

    def test_local_document_through_splits_sql_and_dashboard_with_legacy_fixed_rows(self):
        regular = self.root / "regular"
        fixed = self.root / "FixedTest_fixture"
        document = "abcdefghabcdefghijklmnopqrstuvwxz"
        first = self.text_file(regular, "A", "original.txt", document)
        self.text_file(regular, "A", "too-short.txt", "v")
        self.text_file(fixed, "B", "copied-under-another-label.txt", document)
        # An existing sample has the *same* display path as the typed source.
        # It has no observed parent and must contribute only an unknown row.
        with contextlib.closing(sqlite3.connect(fixed / "CZJ_SamplesFile_legacy.sql3")) as db, db:
            db.execute("CREATE TABLE sampleSrc (file TEXT, InLabel TEXT, OutLabel TEXT, text TEXT, PartNO INTEGER)")
            db.execute("INSERT INTO sampleSrc VALUES (?, 'C', 'C', 'older unlinked piece', 9)", (str(first),))

        receipt, report = self.build(regular, fixed)
        lineage = report["lineage"]
        self.assertEqual(report["schema_version"], 2)
        self.assertEqual(report["removed_duplicate_rows"], 1)
        self.assertEqual(report["augmented_rows"], 3)
        reader = {r["label"]: r for r in lineage["reader_per_label"]}
        self.assertEqual(reader["A"], {"label": "A", "documents": 2, "unverified_reads": 0,
                                       "segments": 6, "emitted_rows": 4})
        self.assertEqual(reader["C"]["documents"], 0)
        self.assertEqual(lineage["source_reads"]["presliced"], 1)
        train = lineage["observations"]["train_output"]
        self.assertEqual(train["per_label"], [{"label": "A", "documents": 1, "unverified_rows": 0,
                                                "max_rows_from_document": 4}])
        test = lineage["observations"]["test_output"]
        self.assertEqual((test["documents"], test["unverified_rows"]), (1, 1))
        self.assertEqual(lineage["overlaps"][1]["per_label"], [
            {"label": "A", "documents": 1}, {"label": "B", "documents": 1},
        ])
        self.assertFalse(report["independent_test_verified"])
        self.assertFalse(report["optimizer_exposure_verified"])

        invalid = deepcopy(report)
        invalid.pop("receipt_sha256")
        incomplete = invalid["lineage"]["observations"]["test_output"]
        incomplete["unverified_rows"] = 0
        imported = next(row for row in incomplete["per_label"] if row["label"] == "C")
        imported.update(documents=1, unverified_rows=0, max_rows_from_document=1)
        with self.assertRaisesRegex(ValueError, "inconsistent per-label split lineage"):
            read_dataset_count_evidence(publish_dataset_count_evidence(self.records, invalid))

        invalid = deepcopy(report)
        invalid.pop("receipt_sha256")
        for pair in invalid["lineage"]["overlaps"]:
            pair.update(documents=0, per_label=[])
        with self.assertRaisesRegex(ValueError, "underreported split lineage overlap"):
            read_dataset_count_evidence(publish_dataset_count_evidence(self.records, invalid))

        invalid = deepcopy(report)
        invalid.pop("receipt_sha256")
        pair = invalid["lineage"]["overlaps"][1]
        pair["per_label"] = [{"label": "B", "documents": 1}]
        with self.assertRaisesRegex(ValueError, "impossible per-label overlap count"):
            read_dataset_count_evidence(publish_dataset_count_evidence(self.records, invalid))

        for split, expected in (("train", 4), ("dev", 1), ("test", 6)):
            with contextlib.closing(sqlite3.connect(self.dataset / f"{split}.sql3")) as db:
                columns = {row[1] for row in db.execute("PRAGMA table_info(sampleSrc)")}
                self.assertEqual(columns, {"index", "OutLabel", "text"})
                self.assertEqual(db.execute("SELECT count(*) FROM sampleSrc").fetchone()[0], expected)
        baseline = capture_content_baseline(self.dataset, receipt)
        self.assertEqual(baseline["count_receipt_sha256"], report["receipt_sha256"])
        self.assertNotIn(DOCUMENT_COLUMN, receipt.read_text())
        self.assertNotIn(document_content_key(document).hex(), receipt.read_text())

        client = create_app(self.snapshot, dataset_count_copy=(self.dataset, receipt)).test_client()
        self.assertIn("/dataset-counts/lineage", client.get("/dataset-counts").get_data(as_text=True))
        receipt.unlink()
        (self.dataset / "test.sql3").unlink()
        page = client.get("/dataset-counts/lineage")
        html = page.get_data(as_text=True)
        for value in ("6 個已觀測切片", "增廣 +3", "100.0% → 100.0%", "Train / Test 1 份",
                      "1 筆文件未驗證", "數量一致"):
            self.assertIn(value, html)
        for private in (str(self.root), document, "older unlinked piece"):
            self.assertNotIn(private, html)
        self.assertEqual(page.headers["Cache-Control"], "no-store")
        self.assertEqual(client.get("/dataset-counts/lineage?offset=1&offset=2").status_code, 400)
        self.assertEqual(client.get("/dataset-counts/lineage", headers={"Host": "outside.example"}).status_code, 403)

    def test_empty_stage_and_legacy_receipt(self):
        empty = self.root / "empty"
        empty.mkdir()
        receipt, report = self.build(empty)
        self.assertEqual(report["lineage"]["reader_per_label"], [])
        client = create_app(self.snapshot, dataset_count_copy=(self.dataset, receipt)).test_client()
        html = client.get("/dataset-counts/lineage").get_data(as_text=True)
        self.assertIn("零樣本，無副本", html)
        self.assertIn("無此頁資料", html)
        report.pop("lineage")
        report.pop("receipt_sha256")
        legacy = publish_dataset_count_evidence(self.records, dict(report, schema_version=1))
        client = create_app(self.snapshot, dataset_count_copy=(self.dataset, legacy)).test_client()
        self.assertIn("此版證據未擷取", client.get("/dataset-counts/lineage").get_data(as_text=True))

    def test_reject_resealed_invalid_lineage(self):
        regular = self.root / "regular"
        self.text_file(regular, "A", "original.txt", "abcdefghijklmnop")
        _, report = self.build(regular)
        report.pop("receipt_sha256")
        invalid = deepcopy(report)
        invalid["lineage"]["observations"]["train_output"]["per_label"][0]["max_rows_from_document"] = 5
        with self.assertRaisesRegex(ValueError, "impossible document concentration"):
            read_dataset_count_evidence(publish_dataset_count_evidence(self.records, invalid))
        invalid = deepcopy(report)
        # The overall number of identities stays plausible. The independently
        # plausible coverage of Dev and the pre-split rows must still agree.
        dev = invalid["lineage"]["observations"]["dev"]
        dev.update(documents=0, unverified_rows=1)
        dev["per_label"][0].update(documents=0, unverified_rows=1, max_rows_from_document=0)
        with self.assertRaisesRegex(ValueError, "inconsistent per-label split lineage"):
            read_dataset_count_evidence(publish_dataset_count_evidence(self.records, invalid))
        report["lineage"]["overlaps"][1]["documents"] = 1
        with self.assertRaisesRegex(ValueError, "invalid lineage overlap"):
            read_dataset_count_evidence(publish_dataset_count_evidence(self.records, report))

    def test_reader_keeps_private_trace_on_worker_round_trip_and_empty_is_unknown(self):
        self.assertIsNone(document_content_key("\n\t"))
        self.assertNotEqual(document_content_key("abcdefg"), document_content_key("ABCDEFG"))
        source = self.text_file(self.root, "A", "one.txt", "abcdefgh")
        with contextlib.chdir(self.root):
            reader = DataConverter.SampleReader(file=str(source), LabelList=["A"], width=8,
                sampleMethod=self.settings["sampleMethod"], capture_lineage=True)
            rows, _ = pickle.loads(pickle.dumps(reader.run()))
        self.assertIsInstance(rows, TracedRows)
        self.assertEqual(rows.source.document, document_content_key("abcdefgh"))
        self.assertNotIn(DOCUMENT_COLUMN, rows[0])

    def test_three_split_union_can_require_overlap_even_without_pairwise_minimum(self):
        observations = {stage: {"documents": 2} for stage in (
            "train_source", "train_output", "dev", "test_regular", "test_output",
        )}
        observations["regular_after_dedup"] = {"documents": 4}
        per_label = {stage: {"A": count} for stage, count in observations.items()}
        overlaps = [{"left": left, "right": right, "documents": 0, "per_label": []}
                    for left, right in SPLIT_PAIRS]
        with self.assertRaisesRegex(ValueError, "underreported combined split lineage overlap"):
            _validate_lineage_overlaps(overlaps, observations, per_label)
