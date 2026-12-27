import contextlib
import json
import shutil
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from DatasetConverter.core.dataset_count_evidence import publish_dataset_count_evidence
from BertScript.training_catalog_snapshot import create_training_catalog_snapshot
from BertScript.training_dashboard import create_app, main
from BertScript.dataset_count_dashboard import load_view, load_content_view
from BertScript.dataset_content_receipt import capture_content_baseline


def observation(counts):
    return {"rows": sum(counts.values()), "distinct_source_keys": len(counts),
            "rows_missing_source_key": 0,
            "per_label": [{"label": label, "rows": n, "distinct_source_keys": 1,
                           "rows_missing_source_key": 0} for label, n in sorted(counts.items())]}


class DatasetCountDashboardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        logs, index = self.root / "logs", self.root / "index"
        logs.mkdir()
        index.mkdir()
        self.snapshot = create_training_catalog_snapshot([logs], index)
        counts = {"<script>alert(1)</script>": 1, **{f"Label{i:02d}": 1 for i in range(30)}}
        self.record = {"schema_version": 1, "scope": "STAGE1_IN_MEMORY_FRAME_COUNTS",
            "observations": {name: observation(counts if name in (
                "regular_before_dedup", "regular_after_dedup", "train_source", "train_output") else {})
                for name in ("regular_before_dedup", "regular_after_dedup", "train_source",
                             "train_output", "dev", "test_regular", "test_fixed", "test_es", "test_output")},
            "removed_duplicate_rows": 0, "augmented_rows": 0,
            "augmentation_per_label": [{"label": label, "added_rows": 0} for label in sorted(counts)],
            "source_key_overlaps": [{"left": a, "right": b, "distinct_shared_keys": 0}
                for a,b in (("train_source","dev"),("train_source","test_output"),("dev","test_output"))],
            "original_document_counts": None, "source_identity_verified": False,
            "independent_test_verified": False, "persisted_rows_verified": False, "optimizer_exposure_verified": False}
        self.receipt = publish_dataset_count_evidence(self.root, self.record)
        with contextlib.closing(sqlite3.connect(self.root / "train.sql3")) as db:
            with db:
                db.execute("CREATE TABLE sampleSrc (OutLabel TEXT, text TEXT)")
                db.executemany("INSERT INTO sampleSrc VALUES (?,?)",
                    [(label, "private raw input") for label in counts if label != "Label00"] +
                    [("SQL_ONLY", "private raw input")])

    def test_cached_page_diff_pagination_and_escape(self):
        app = create_app(self.snapshot, dataset_count_copy=(self.root, self.receipt))
        self.receipt.unlink()
        (self.root / "train.sql3").unlink()
        client = app.test_client()
        self.assertIn("資料集統計與核對", client.get("/").get_data(as_text=True))
        with patch("BertScript.dataset_count_dashboard.read_dataset_count_evidence", side_effect=AssertionError("rescan")):
            html = client.get("/dataset-counts").get_data(as_text=True)
            self.assertIn("COUNT_MISMATCH", html)
            self.assertIn("ZERO_EXPECTED_ABSENT", html)
            self.assertIn("下一頁", html)
            self.assertIn("&lt;script&gt;", html)
            self.assertIn('<td class="label">Label00</td><td>1</td><td>1</td><td>0</td><td>0</td><td>-1</td>', html)
            self.assertNotIn("built-in method", html)
            self.assertNotIn("<script>", html)
            self.assertNotIn("private raw input", html)
            self.assertNotIn(str(self.root), html)
            second = client.get("/dataset-counts?stage=train_output&offset=25").get_data(as_text=True)
            self.assertIn("SQL_ONLY", second)
            self.assertIn("上一頁", second)
            self.assertIn("未知", client.get("/dataset-counts?stage=dev").get_data(as_text=True))

    def test_confirmed_difference_filter_keeps_missing_sql_unknown(self):
        client = create_app(self.snapshot, dataset_count_copy=(self.root, self.receipt)).test_client()
        html = client.get("/dataset-counts?stage=train_output&differences=1").get_data(as_text=True)
        self.assertIn("共 2 個類別", html)
        self.assertIn("SQL_ONLY", html)
        self.assertIn("Label00", html)
        self.assertNotIn('class="label">Label01', html)
        missing = client.get("/dataset-counts?stage=dev&differences=1").get_data(as_text=True)
        self.assertIn("不能確認逐類別差異", missing)
        self.assertNotIn("COUNT_MATCH", missing)
        for query in ("stage=train_source&differences=1", "differences=0",
                      "differences=1&differences=1"):
            self.assertEqual(client.get("/dataset-counts?" + query).status_code, 400)

    def test_cached_difference_pages_share_rows_and_discard_duplicate_receipt_detail(self):
        receipt, report, pages, difference_pages = load_view(self.root, self.receipt)
        self.assertNotIn("augmentation_per_label", receipt)
        self.assertTrue(all("per_label" not in row for row in receipt["observations"].values()))
        self.assertEqual(set(difference_pages), {"train_output", "dev", "test_output"})
        self.assertEqual(difference_pages["dev"], ())
        self.assertEqual(difference_pages["test_output"], ())
        expected = tuple(row for row in pages["train_output"] if row["delta"] != 0)
        self.assertEqual(len(expected), 2)
        self.assertEqual(difference_pages["train_output"], expected)
        for actual, original in zip(difference_pages["train_output"], expected):
            self.assertIs(actual, original)
        self.assertEqual(report["splits"][0]["status"], "COUNT_MISMATCH")

    def test_disabled_and_request_guards(self):
        self.assertEqual(create_app(self.snapshot).test_client().get("/dataset-counts").status_code, 404)
        client = create_app(self.snapshot, dataset_count_copy=(self.root, self.receipt)).test_client()
        for url in ("/dataset-counts?path=x", "/dataset-counts?stage=bad",
                    "/dataset-counts?offset=-1", "/dataset-counts?offset=1&offset=2"):
            self.assertEqual(client.get(url).status_code, 400)
        self.assertEqual(client.post("/dataset-counts").status_code, 405)
        self.assertEqual(client.get("/dataset-counts", headers={"Host":"outside.example"}).status_code, 403)
        self.assertEqual(client.get("/dataset-counts", headers={"Sec-Fetch-Site":"cross-site"}).status_code, 403)
        self.assertEqual(client.get("/dataset-counts").headers["Cache-Control"], "no-store")

    def test_cli_and_invalid_startup(self):
        with patch("BertScript.training_dashboard.create_app") as factory:
            main(["serve","--snapshot",str(self.snapshot),"--dataset-count-copy","a","b"])
            factory.assert_called_once_with(str(self.snapshot), evaluation_copy=None, dataset_count_copy=["a","b"])
        self.receipt.write_bytes(b"{}")
        with self.assertRaises(ValueError):
            create_app(self.snapshot, dataset_count_copy=(self.root, self.receipt))


    def content_fixture(self, *, empty_databases=True):
        # The default count fixture has a deliberate label mismatch.
        with contextlib.closing(sqlite3.connect(self.root / "train.sql3")) as db:
            with db:
                db.execute("UPDATE sampleSrc SET OutLabel='Label00' WHERE OutLabel='SQL_ONLY'")
        if empty_databases:
            for split in ("dev", "test"):
                with contextlib.closing(sqlite3.connect(self.root / (split + ".sql3"))) as db:
                    with db:
                        db.execute("CREATE TABLE sampleSrc (OutLabel TEXT, text TEXT)")
        reference = self.root / "reference"
        reference.mkdir()
        for path in self.root.glob("*.sql3"):
            shutil.copyfile(path, reference / path.name)
        baseline = capture_content_baseline(reference, self.receipt)
        path = self.root / "baseline.json"
        path.write_bytes((json.dumps(baseline, sort_keys=True, ensure_ascii=True, allow_nan=False)
                          + chr(10)).encode("ascii"))
        return path

    def test_content_view_match_cached_and_read_only(self):
        baseline = self.content_fixture()
        inputs = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        client = create_app(self.snapshot, dataset_count_copy=(self.root, self.receipt),
                            dataset_content_baseline=baseline).test_client()
        self.assertEqual(inputs, {p: p.read_bytes() for p in inputs})
        for p in (baseline, self.receipt, self.root / "train.sql3"):
            p.unlink()
        with patch("BertScript.dataset_count_dashboard.compare_content_baseline",
                   side_effect=AssertionError("rescan")), patch(
                       "BertScript.dataset_count_dashboard.load_view", side_effect=AssertionError("rescan")):
            response = client.get("/dataset-counts")
            html = response.get_data(as_text=True)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(html.count("ORDERED_CONTENT_MATCH"), 3)
            self.assertIn("三個實際 SQL 副本的類別數量及順序內容均相符", html)
            self.assertNotIn("private raw input", html)
            self.assertNotIn(str(self.root), html)
            self.assertEqual(client.head("/dataset-counts").status_code, 200)
            self.assertEqual(client.get("/dataset-counts?baseline=other").status_code, 400)
            self.assertEqual(client.post("/dataset-counts").status_code, 405)
            self.assertEqual(client.get("/dataset-counts", headers={"Host": "example.com"}).status_code, 403)
            self.assertEqual(response.headers["Cache-Control"], "no-store")

    def test_same_count_changed_content_and_zero_absence(self):
        baseline = self.content_fixture(empty_databases=False)
        with contextlib.closing(sqlite3.connect(self.root / "train.sql3")) as db:
            with db:
                db.execute("UPDATE sampleSrc SET text='changed private input' WHERE OutLabel='Label00'")
        html = create_app(self.snapshot, dataset_count_copy=(self.root, self.receipt),
                          dataset_content_baseline=baseline).test_client().get("/dataset-counts").get_data(as_text=True)
        self.assertIn("ORDERED_CONTENT_MISMATCH", html)
        self.assertIn("COUNT_MATCH", html)
        self.assertEqual(html.count("BOTH_ZERO_EXPECTED_ABSENT"), 2)
        self.assertIn("未達三個實際 SQL 副本全部內容及數量相符", html)
        self.assertNotIn("changed private input", html)
        # A checked empty DB is not equivalent to a previously absent DB.
        with contextlib.closing(sqlite3.connect(self.root / "dev.sql3")) as db:
            with db:
                db.execute("CREATE TABLE sampleSrc (OutLabel TEXT, text TEXT)")
        view, content = load_content_view(self.root, self.receipt, baseline)
        self.assertEqual(content["splits"][1]["content_status"], "NOT_COMPARABLE")
        self.assertEqual(content["splits"][1]["count_status"], "COUNT_MATCH")
        self.assertFalse(content["all_three_content_match"])

    def test_content_view_opt_in_and_wrong_receipt(self):
        baseline = self.content_fixture()
        html = create_app(self.snapshot, dataset_count_copy=(self.root, self.receipt)).test_client().get("/dataset-counts").get_data(as_text=True)
        self.assertIn("未指定離線內容基準", html)
        self.assertNotIn("ORDERED_CONTENT_MATCH", html)
        with self.assertRaises(ValueError):
            create_app(self.snapshot, dataset_content_baseline=baseline)
        other = publish_dataset_count_evidence(self.root, self.record)
        with self.assertRaisesRegex(ValueError, "offline dataset content view validation failed"):
            create_app(self.snapshot, dataset_count_copy=(self.root, other),
                       dataset_content_baseline=baseline)
        baseline.write_bytes(b"{}")
        with self.assertRaises(ValueError):
            create_app(self.snapshot, dataset_count_copy=(self.root, self.receipt),
                       dataset_content_baseline=baseline)

    def test_content_view_rejects_inter_observation_changes(self):
        baseline = self.content_fixture()
        from BertScript.dataset_content_receipt import compare_content_baseline

        def changed(*args):
            report = compare_content_baseline(*args)
            # A formerly present empty split disappears after comparison.
            (self.root / "dev.sql3").unlink()
            return report

        with patch("BertScript.dataset_count_dashboard.compare_content_baseline", side_effect=changed):
            with self.assertRaisesRegex(ValueError, "offline dataset content view validation failed"):
                load_content_view(self.root, self.receipt, baseline)

    def test_content_baseline_cli_requires_count_pair(self):
        with patch("BertScript.training_dashboard.create_app") as factory:
            main(["serve", "--snapshot", str(self.snapshot), "--dataset-count-copy", "a", "b",
                  "--dataset-content-baseline", "c"])
            factory.assert_called_once_with(str(self.snapshot), evaluation_copy=None,
                                            dataset_count_copy=["a", "b"], dataset_content_baseline="c")
        with patch("BertScript.training_dashboard.create_app") as factory:
            with self.assertRaises(SystemExit):
                main(["serve", "--snapshot", str(self.snapshot), "--dataset-content-baseline", "c"])
            factory.assert_not_called()
