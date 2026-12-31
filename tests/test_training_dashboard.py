import contextlib
import io
import json
import sqlite3
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from BertScript.training_receipt import build_training_receipt, run_training_with_receipt
from BertScript.training_catalog_snapshot import create_training_catalog_snapshot
from BertScript.training_dashboard import create_app, main
from BertScript.prediction_evidence import publish_prediction_evidence
from BertScript.prediction_source import load_prediction_source
from BertScript.prediction_model_identity import capture_model_manifest


class TrainingDashboardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.logs = self.root / "logs"
        self.out = self.root / "index"
        self.logs.mkdir()
        self.out.mkdir()

    def receipt(self, model="PytorchMMBERT"):
        prepared = build_training_receipt(labels=["A"], train_rows=[{"labels": 0}],
            dev_rows=[], model_type=model, max_length=256, batch_size=12, epochs=3,
            evaluation_strategy="no", save_only_model=True)
        return run_training_with_receipt(SimpleNamespace(train=lambda: None,
            state=SimpleNamespace(global_step=3)), self.logs, prepared)

    def snapshot(self):
        return create_training_catalog_snapshot([self.logs], self.out)

    def test_http_overview_filters_and_detail_from_two_real_receipts(self):
        a, b = self.receipt(), self.receipt("PytorchXLM")
        path = self.snapshot()
        app = create_app(path)
        a.unlink()
        b.unlink()
        client = app.test_client()
        with patch("BertScript.training_catalog_snapshot._collect_training_receipt_copies",
                   side_effect=AssertionError("source rescan")):
            response = client.get("/")
            self.assertEqual(response.status_code, 200)
            self.assertIn("訓練批次中控臺", response.get_data(as_text=True))
            self.assertIn("PytorchXLM", response.get_data(as_text=True))
            filtered = client.get("/?model=PytorchXLM&status=TRAIN_CALL_RETURNED")
            self.assertIn("符合 1 筆", filtered.get_data(as_text=True))
            run_id = b.stem.removeprefix("training-evidence-")
            detail = client.get("/runs/" + run_id)
            self.assertEqual(detail.status_code, 200)
            self.assertIn(run_id, detail.get_data(as_text=True))
            self.assertIn("Global Step", detail.get_data(as_text=True))

    def test_invalid_summary_visible_without_payload_and_pagination(self):
        bad = self.receipt()
        bad.write_bytes(b'{"private":"secret_payload"}')
        for _ in range(26):
            self.receipt()
        client = create_app(self.snapshot()).test_client()
        first = client.get("/").get_data(as_text=True)
        self.assertIn("下一頁", first)
        second = client.get("/?offset=25").get_data(as_text=True)
        self.assertIn("上一頁", second)
        response = client.get("/?status=INVALID_RECEIPT").get_data(as_text=True)
        self.assertIn("符合 1 筆", response)
        self.assertNotIn("secret_payload", response)
        self.assertNotIn(str(self.root), response)

    def test_request_guards_and_no_file_route(self):
        self.receipt()
        client = create_app(self.snapshot()).test_client()
        for url in ("/?path=/tmp/private", "/?offset=-1", "/?offset=1&offset=2",
                    "/?status=RUNNING", "/?model=invalid", "/runs/not-a-run"):
            with self.subTest(url=url):
                self.assertEqual(client.get(url).status_code, 400)
        self.assertEqual(client.get("/runs/" + "0"*32).status_code, 404)
        self.assertEqual(client.get("/files/private").status_code, 404)
        self.assertEqual(client.post("/").status_code, 405)
        self.assertEqual(client.get("/", headers={"Host": "external.example"}).status_code, 403)
        self.assertEqual(client.get("/", environ_overrides={"REMOTE_ADDR": "192.0.2.1"}).status_code, 403)
        self.assertEqual(client.get("/", headers={"Sec-Fetch-Site": "cross-site"}).status_code, 403)
        response = client.get("/")
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertIn("frame-ancestors 'none'", response.headers["Content-Security-Policy"])

    def test_corrupt_snapshot_fails_before_app_creation(self):
        path = self.snapshot()
        path.write_bytes(b"{}")
        with self.assertRaises(ValueError):
            create_app(path)

    def evaluation_fixture(self, manifest=None, labels=("A", "B", "C"), *,
                           name="evaluation", predictions=("A", "A", "B"), second_truth="B", split="test"):
        root = self.root / name
        root.mkdir()
        (root / "TopicAnalysis_LabelList.txt").write_text(
            "\n".join(labels) + "\n", encoding="utf-8")
        db = root / (split + ".sql3")
        with contextlib.closing(sqlite3.connect(db)) as conn:
            with conn:
                conn.execute("CREATE TABLE sampleSrc (OutLabel TEXT, text TEXT)")
                conn.executemany("INSERT INTO sampleSrc VALUES (?,?)",
                    [("A", "private source one"), (second_truth, "private source two"),
                     ("OUT", "private source three")])
        tsv = root / "test_results.tsv"
        tsv.write_bytes(("".join(label + "\n" for label in predictions)).encode("utf-8"))
        kwargs = {}
        if manifest is not None:
            _, source_rows, digest = load_prediction_source(db)
            kwargs = dict(source_rows=source_rows, source_dataset_sha256=digest,
                          model_manifest=manifest)
        path = publish_prediction_evidence(root,
            inputs=["private source one", "private source two", "private source three"],
            predictions=[{"label": label, "score": .8} for label in predictions],
            ranked=False, result_path=tsv, max_length=256, **kwargs)
        return root, path

    def test_evaluation_real_v1_metrics_coverage_and_no_rescan(self):
        pair = self.evaluation_fixture()
        snapshot = self.snapshot()
        client = create_app(snapshot, evaluation_copy=pair).test_client()
        for file in pair[0].iterdir():
            file.unlink()
        with patch("BertScript.training_dashboard.evaluate_content_matched_copy",
                   side_effect=AssertionError("source rescan")):
            page = client.get("/evaluation")
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn("50.00%", html)
        self.assertIn("66.67%", html)
        self.assertIn("未定義", html)
        self.assertIn("舊版證據", html)
        self.assertIn("模型空間外真值 1 筆", html)
        self.assertNotIn("private source", html)
        self.assertNotIn(str(self.root), html)
        self.assertIn('href="/evaluation"', client.get("/").get_data(as_text=True))
        self.assertEqual(page.headers["Cache-Control"], "no-store")

    def test_evaluation_v3_matches_only_observed_manifest(self):
        output = self.root / "model"
        output.mkdir()
        label_path = output / "TopicAnalysis_LabelList.txt"
        label_path.write_bytes(b"A\nB\nC\n")
        checkpoint = output / "checkpoint-3"

        def train():
            checkpoint.mkdir()
            (checkpoint / "model.safetensors").write_bytes(b"fixture")
            (checkpoint / "tokenizer.json").write_bytes(b"fixture tokenizer")
            (checkpoint / "config.json").write_text(
                json.dumps({"id2label": {"0":"A", "1":"B", "2":"C"}}), encoding="utf-8")

        prepared = build_training_receipt(labels=["A","B","C"], train_rows=[{"labels":0}],
            dev_rows=[], model_type="PytorchMMBERT", max_length=256, batch_size=12,
            epochs=3, evaluation_strategy="no", save_only_model=True)
        matched = run_training_with_receipt(SimpleNamespace(train=train,
            state=SimpleNamespace(global_step=3)), self.logs, prepared, output_dir=output)
        unrelated = self.receipt()
        manifest = capture_model_manifest(checkpoint, model_type="PytorchMMBERT",
                                          label_path=label_path)
        pair = self.evaluation_fixture(manifest)
        client = create_app(self.snapshot(), evaluation_copy=pair).test_client()
        html = client.get("/evaluation").get_data(as_text=True)
        self.assertIn(manifest["manifest_sha256"], html)
        self.assertIn(matched.stem.removeprefix("training-evidence-"), html)
        self.assertNotIn(unrelated.stem.removeprefix("training-evidence-"), html)
        self.assertIn("非因果血緣證明", html)

    def test_evaluation_optional_invalid_and_request_guards(self):
        snapshot = self.snapshot()
        self.assertEqual(create_app(snapshot).test_client().get("/evaluation").status_code, 404)
        pair = self.evaluation_fixture()
        client = create_app(snapshot, evaluation_copy=pair).test_client()
        for url in ("/evaluation?path=/tmp/private", "/evaluation?offset=-1",
                    "/evaluation?offset=1&offset=2"):
            self.assertEqual(client.get(url).status_code, 400)
        self.assertEqual(client.post("/evaluation").status_code, 405)
        self.assertEqual(client.get("/evaluation", headers={"Host":"external.example"}).status_code, 403)
        pair[1].write_bytes(b"{}")
        with self.assertRaises(ValueError):
            create_app(snapshot, evaluation_copy=pair)

    def test_evaluation_pagination_and_escaped_labels(self):
        pair = self.evaluation_fixture(labels=("A","B") +
            tuple("label"+str(i) for i in range(23)) + ("<script>unsafe</script>",))
        client = create_app(self.snapshot(), evaluation_copy=pair).test_client()
        self.assertIn("下一頁", client.get("/evaluation").get_data(as_text=True))
        html = client.get("/evaluation?offset=25").get_data(as_text=True)
        self.assertIn("上一頁", html)
        self.assertIn("&lt;script&gt;unsafe&lt;/script&gt;", html)
        self.assertNotIn("<script>unsafe</script>", html)

    def test_comparison_same_population_different_predictions_and_detail(self):
        first = self.evaluation_fixture()
        second = self.evaluation_fixture(name="second", predictions=("A","B","B"))
        client = create_app(self.snapshot(), evaluation_copy=first,
                            comparison_copies=[second]).test_client()
        for pair in (first, second):
            for file in pair[0].iterdir():
                file.unlink()
        with patch("BertScript.training_dashboard.evaluate_content_matched_copy",
                   side_effect=AssertionError("source rescan")):
            response = client.get("/comparison")
            second_id = second[1].stem.removeprefix("prediction-evidence-")
            detail = client.get("/evaluation?run=" + second_id)
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("相同評估列與標籤", html)
        self.assertIn("+50.00", html)
        self.assertIn("+66.67", html)
        self.assertIn("100.00%", html)
        self.assertEqual(detail.status_code, 200)
        self.assertIn(second_id, detail.get_data(as_text=True))
        self.assertNotIn("private source", html)
        self.assertNotIn(str(self.root), html)

    def test_comparison_changed_truth_or_label_order_no_delta(self):
        first = self.evaluation_fixture()
        second = self.evaluation_fixture(name="second", second_truth="A")
        third = self.evaluation_fixture(name="third", labels=("B","A","C"))
        client = create_app(self.snapshot(), evaluation_copy=first,
                            comparison_copies=[second, third]).test_client()
        html = client.get("/comparison").get_data(as_text=True)
        self.assertEqual(html.count("不可直接比較"), 2)
        self.assertNotIn("+50.00", html)

    def test_comparison_rejects_duplicate_bad_pair_and_bounds(self):
        first = self.evaluation_fixture()
        snapshot = self.snapshot()
        with self.assertRaisesRegex(ValueError, "duplicate"):
            create_app(snapshot, evaluation_copy=first, comparison_copies=[first])
        with self.assertRaisesRegex(ValueError, "at most three"):
            create_app(snapshot, evaluation_copy=first, comparison_copies=[first]*4)
        with self.assertRaises(ValueError):
            create_app(snapshot, comparison_copies=[first])
        second = self.evaluation_fixture(name="second")
        second[1].write_bytes(b"{}")
        with self.assertRaises(ValueError):
            create_app(snapshot, evaluation_copy=first, comparison_copies=[second])

    def test_comparison_http_guards_and_single_copy_compatibility(self):
        first = self.evaluation_fixture()
        second = self.evaluation_fixture(name="second")
        snapshot = self.snapshot()
        self.assertEqual(create_app(snapshot, evaluation_copy=first).test_client()
                         .get("/comparison").status_code, 404)
        client = create_app(snapshot, evaluation_copy=first,
                            comparison_copies=[second]).test_client()
        self.assertEqual(client.get("/comparison?path=/tmp/private").status_code, 400)
        self.assertEqual(client.get("/evaluation?run=bad").status_code, 400)
        self.assertEqual(client.get("/evaluation?run=" + "0"*32).status_code, 404)
        self.assertEqual(client.post("/comparison").status_code, 405)
        self.assertEqual(client.get("/comparison", headers={"Host":"example.com"}).status_code, 403)
        self.assertEqual(client.get("/comparison").headers["Cache-Control"], "no-store")

    def split_manifest(self):
        output = self.root / "model"
        output.mkdir()
        labels = output / "TopicAnalysis_LabelList.txt"
        labels.write_bytes(b"A\nB\nC\n")
        checkpoint = output / "checkpoint-3"
        checkpoint.mkdir()
        (checkpoint / "model.safetensors").write_bytes(b"fixture")
        (checkpoint / "tokenizer.json").write_bytes(b"fixture tokenizer")
        (checkpoint / "config.json").write_text(
            json.dumps({"id2label":{"0":"A","1":"B","2":"C"}}), encoding="utf-8")
        return capture_model_manifest(checkpoint, model_type="PytorchMMBERT", label_path=labels)

    def test_cross_split_same_observed_model_and_exact_overlap(self):
        manifest = self.split_manifest()
        test = self.evaluation_fixture(manifest)
        train = self.evaluation_fixture(manifest, name="train", split="train",
                                        predictions=("A","B","B"))
        dev = self.evaluation_fixture(manifest, name="dev", split="dev")
        client = create_app(self.snapshot(), evaluation_copy=test,
                            split_copies=[("train", *train), ("dev", *dev)]).test_client()
        for pair in (train, dev, test):
            for file in pair[0].iterdir():
                file.unlink()
        html = client.get("/cross-split").get_data(as_text=True)
        self.assertIn("全部相符", html)
        self.assertIn("TRAIN / DEV：3 個", html)
        self.assertIn("TRAIN − TEST：Accuracy +50.00", html)
        self.assertIn("零交集不代表獨立測試", html)
        self.assertNotIn("private source", html)
        detail = client.get("/evaluation?run=" + train[1].stem.removeprefix("prediction-evidence-"))
        self.assertIn("模型效能評估：TRAIN", detail.get_data(as_text=True))
        self.assertEqual(client.get("/comparison").status_code, 404)

    def test_cross_split_unknown_model_suppresses_gaps_and_missing_visible(self):
        test = self.evaluation_fixture()
        train = self.evaluation_fixture(name="train", split="train", predictions=("A","B","B"))
        client = create_app(self.snapshot(), evaluation_copy=test,
                            split_copies=[("train", *train)]).test_client()
        html = client.get("/cross-split").get_data(as_text=True)
        self.assertIn("不一致或未知", html)
        self.assertIn("未提供", html)
        self.assertIn("TRAIN − TEST：Accuracy —", html)
        self.assertNotIn("+50.00", html)

    def test_cross_split_rejects_invalid_duplicate_and_corrupt_pairs(self):
        test = self.evaluation_fixture()
        train = self.evaluation_fixture(name="train", split="train")
        snapshot = self.snapshot()
        for copies in ([("test", *test)], [("train", *train)]*2, [("dev", *train)]):
            with self.assertRaises(ValueError):
                create_app(snapshot, evaluation_copy=test, split_copies=copies)
        with self.assertRaises(ValueError):
            create_app(snapshot, evaluation_copy=test, comparison_copies=[train],
                       split_copies=[("train", *train)])
        train[1].write_bytes(b"{}")
        with self.assertRaises(ValueError):
            create_app(snapshot, evaluation_copy=test, split_copies=[("train", *train)])

    def test_cross_split_http_and_cli_guards(self):
        test = self.evaluation_fixture()
        train = self.evaluation_fixture(name="train", split="train")
        snapshot = self.snapshot()
        client = create_app(snapshot, evaluation_copy=test,
                            split_copies=[("train", *train)]).test_client()
        self.assertEqual(client.get("/cross-split?path=/tmp/private").status_code, 400)
        self.assertEqual(client.post("/cross-split").status_code, 405)
        self.assertEqual(client.get("/cross-split", headers={"Host":"example.com"}).status_code, 403)
        self.assertEqual(client.get("/cross-split").headers["Cache-Control"], "no-store")
        with patch("BertScript.training_dashboard.create_app") as factory:
            main(["serve", "--snapshot", str(snapshot), "--evaluation-copy", "a", "b",
                  "--split-copy", "train", "c", "d"])
            factory.assert_called_once_with(str(snapshot), evaluation_copy=["a","b"],
                                            split_copies=[["train","c","d"]])
        with self.assertRaises(SystemExit):
            main(["serve", "--snapshot", str(snapshot), "--split-copy", "train", "c", "d"])

    def training_inventory_fixture(self):
        root = self.root / "train-inventory"
        root.mkdir()
        (root / "TopicAnalysis_LabelList.txt").write_bytes(b"A\nB\nC\n")
        with contextlib.closing(sqlite3.connect(root / "train.sql3")) as db:
            with db:
                db.execute("CREATE TABLE sampleSrc (OutLabel TEXT, text TEXT)")
                db.executemany("INSERT INTO sampleSrc VALUES (?,?)",
                    [("A", "private train")] * 50 + [("B", "private train")] * 51 + [("OUT", "private train")])
        return root

    def test_train_inventory_http_counts_strata_and_no_rescan(self):
        from BertScript.training_stored_support import stored_train_support
        from BertScript.evaluation_content_matched import evaluate_content_matched_copy
        pair = self.evaluation_fixture()
        inventory = self.training_inventory_fixture()
        before = (inventory / "train.sql3").read_bytes()
        report = evaluate_content_matched_copy(*pair)["report"]
        support = stored_train_support(inventory, report)
        self.assertEqual(support["per_label"], {"A":50, "B":51, "C":0})
        self.assertEqual(support["total_stored_rows"], 102)
        self.assertEqual(support["out_of_space_stored_rows"], 1)
        self.assertIsNone(support["original_documents"])
        self.assertIsNone(support["actual_training_rows"])
        self.assertFalse(support["model_consumption_verified"])
        groups = {g["range"]: g for g in support["strata"]}
        self.assertEqual(groups["1-50"]["support"], 1)
        self.assertEqual(groups["51-100"]["support"], 1)
        self.assertAlmostEqual(groups["1-50"]["macro_f1"]["value"], 2/3)
        self.assertEqual(groups["51-100"]["macro_f1"]["value"], 0)
        self.assertIsNone(groups["0"]["macro_f1"]["value"])
        client = create_app(self.snapshot(), evaluation_copy=pair,
                            train_inventory_copy=inventory).test_client()
        self.assertEqual((inventory / "train.sql3").read_bytes(), before)
        (inventory / "train.sql3").unlink()
        html = client.get("/evaluation").get_data(as_text=True)
        self.assertIn("Train 儲存列數分層", html)
        self.assertIn("共 102 列", html)
        self.assertIn("模型空間外 1 列", html)
        self.assertIn("不是原始文件數", html)
        self.assertNotIn("private train", html)
        self.assertNotIn(str(inventory), html)

    def test_train_inventory_wrong_label_order_and_incompatible_modes(self):
        pair = self.evaluation_fixture()
        inventory = self.training_inventory_fixture()
        snapshot = self.snapshot()
        (inventory / "TopicAnalysis_LabelList.txt").write_bytes(b"B\nA\nC\n")
        with self.assertRaisesRegex(ValueError, "LabelList order mismatch"):
            create_app(snapshot, evaluation_copy=pair, train_inventory_copy=inventory)
        with self.assertRaisesRegex(ValueError, "single primary"):
            create_app(snapshot, train_inventory_copy=inventory)
        with self.assertRaisesRegex(ValueError, "single primary"):
            create_app(snapshot, evaluation_copy=pair, comparison_copies=[pair],
                       train_inventory_copy=inventory)

    def test_train_inventory_cli_opt_in_and_default_absence(self):
        snapshot = self.snapshot()
        pair = self.evaluation_fixture()
        html = create_app(snapshot, evaluation_copy=pair).test_client().get("/evaluation").get_data(as_text=True)
        self.assertNotIn("Train 儲存列數分層", html)
        with patch("BertScript.training_dashboard.create_app") as factory:
            main(["serve", "--snapshot", str(snapshot), "--evaluation-copy", "a", "b",
                  "--train-inventory-copy", "c"])
            factory.assert_called_once_with(str(snapshot), evaluation_copy=["a","b"],
                                            train_inventory_copy="c")
        with self.assertRaises(SystemExit):
            main(["serve", "--snapshot", str(snapshot), "--train-inventory-copy", "c"])

    def matched_prepared_fixture(self):
        output = self.root / "prepared-model"
        output.mkdir()
        labels = output / "TopicAnalysis_LabelList.txt"
        labels.write_bytes(b"A\nB\nC\n")
        checkpoint = output / "checkpoint-3"

        def train():
            checkpoint.mkdir()
            (checkpoint / "model.safetensors").write_bytes(b"fixture")
            (checkpoint / "tokenizer.json").write_bytes(b"fixture tokenizer")
            (checkpoint / "config.json").write_text(
                json.dumps({"id2label": {"0":"A", "1":"B", "2":"C"}}), encoding="utf-8")
        prepared = build_training_receipt(labels=["A","B","C"],
            train_rows=[{"labels":0}]*50 + [{"labels":1}]*51,
            dev_rows=[{"labels":1}], model_type="PytorchMMBERT", max_length=128,
            batch_size=12, epochs=3, evaluation_strategy="steps", save_only_model=True)
        receipt = run_training_with_receipt(SimpleNamespace(train=train,
            state=SimpleNamespace(global_step=3)), self.logs, prepared, output_dir=output)
        manifest = capture_model_manifest(checkpoint, model_type="PytorchMMBERT", label_path=labels)
        return receipt, self.evaluation_fixture(manifest)

    def test_prepared_receipt_strata_and_stored_rows_coexist(self):
        from BertScript.training_catalog_snapshot import TrainingCatalogSnapshot
        from BertScript.training_prepared_support import prepared_support
        from BertScript.evaluation_content_matched import evaluate_content_matched_copy
        receipt, pair = self.matched_prepared_fixture()
        snapshot = self.snapshot()
        support = prepared_support(receipt, TrainingCatalogSnapshot.open(snapshot),
                                   evaluate_content_matched_copy(*pair))
        self.assertEqual(support["train_per_label"], {"A":50,"B":51,"C":0})
        self.assertEqual(support["dev_per_label"], {"A":0,"B":1,"C":0})
        self.assertEqual(support["train_total"], 101)
        self.assertFalse(support["training_lineage_verified"])
        self.assertFalse(support["optimizer_exposure_verified"])
        self.assertIsNone(support["actual_training_rows"])
        groups = {g["range"]:g for g in support["strata"]}
        self.assertAlmostEqual(groups["1-50"]["macro_f1"]["value"], 2/3)
        self.assertEqual(groups["51-100"]["macro_f1"]["value"], 0)
        client = create_app(snapshot, evaluation_copy=pair,
            train_inventory_copy=self.training_inventory_fixture(),
            training_receipt_copy=receipt).test_client()
        receipt.unlink()
        html = client.get("/evaluation").get_data(as_text=True)
        for expected in ("Training Receipt 準備列數分層", "Train 準備 101 列",
                         "Dev 準備 1 列", "Train 儲存列數分層", "長度設定不同"):
            self.assertIn(expected, html)
        self.assertNotIn(str(self.root), html)

    def test_prepared_receipt_rejects_unmatched_snapshot_or_manifest(self):
        empty = self.snapshot()
        receipt, pair = self.matched_prepared_fixture()
        with self.assertRaisesRegex(ValueError, "not matched to catalog"):
            create_app(empty, evaluation_copy=pair, training_receipt_copy=receipt)
        unrelated = self.evaluation_fixture(name="legacy")
        snapshot = self.snapshot()
        with self.assertRaisesRegex(ValueError, "matching observed manifest"):
            create_app(snapshot, evaluation_copy=unrelated, training_receipt_copy=receipt)
        with self.assertRaisesRegex(ValueError, "single primary"):
            create_app(snapshot, training_receipt_copy=receipt)
        with self.assertRaisesRegex(ValueError, "single primary"):
            create_app(snapshot, evaluation_copy=pair, comparison_copies=[unrelated],
                       training_receipt_copy=receipt)

    def test_prepared_receipt_cli_opt_in(self):
        snapshot = self.snapshot()
        with patch("BertScript.training_dashboard.create_app") as factory:
            main(["serve", "--snapshot", str(snapshot), "--evaluation-copy", "a", "b",
                  "--training-receipt-copy", "c"])
            factory.assert_called_once_with(str(snapshot), evaluation_copy=["a","b"],
                                            training_receipt_copy="c")
        with self.assertRaises(SystemExit):
            main(["serve", "--snapshot", str(snapshot), "--training-receipt-copy", "c"])

    def test_cli_build_and_fixed_loopback_serve(self):
        self.receipt()
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            main(["build", "--source", str(self.logs), "--destination", str(self.out)])
        path = Path(output.getvalue().strip())
        self.assertTrue(path.is_file())
        with patch("BertScript.training_dashboard.create_app") as factory:
            main(["serve", "--snapshot", str(path), "--port", "8061"])
            factory.assert_called_once_with(str(path), evaluation_copy=None)
            factory.return_value.run.assert_called_once_with(
                host="127.0.0.1", port=8061, debug=False, use_reloader=False)
        with patch("BertScript.training_dashboard.create_app") as factory:
            main(["serve", "--snapshot", str(path), "--evaluation-copy", "copy", "evidence"])
            factory.assert_called_once_with(str(path), evaluation_copy=["copy", "evidence"])
        with patch("BertScript.training_dashboard.create_app") as factory:
            main(["serve", "--snapshot", str(path), "--evaluation-copy", "a", "b",
                  "--compare-copy", "c", "d", "--compare-copy", "e", "f"])
            factory.assert_called_once_with(str(path), evaluation_copy=["a","b"],
                                            comparison_copies=[["c","d"],["e","f"]])
        with self.assertRaises(SystemExit):
            main(["serve", "--snapshot", str(path), "--compare-copy", "c", "d"])
        with self.assertRaises(SystemExit):
            main(["serve", "--snapshot", str(path), "--port", "80"])


if __name__ == "__main__":
    unittest.main()
