import contextlib
import io
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from BertScript.training_receipt import build_training_receipt, run_training_with_receipt
from BertScript.training_catalog_snapshot import create_training_catalog_snapshot
from BertScript.training_dashboard import create_app, main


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

    def test_cli_build_and_fixed_loopback_serve(self):
        self.receipt()
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            main(["build", "--source", str(self.logs), "--destination", str(self.out)])
        path = Path(output.getvalue().strip())
        self.assertTrue(path.is_file())
        with patch("BertScript.training_dashboard.create_app") as factory:
            main(["serve", "--snapshot", str(path), "--port", "8061"])
            factory.return_value.run.assert_called_once_with(
                host="127.0.0.1", port=8061, debug=False, use_reloader=False)
        with self.assertRaises(SystemExit):
            main(["serve", "--snapshot", str(path), "--port", "80"])


if __name__ == "__main__":
    unittest.main()
