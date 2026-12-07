"""Opt-in real Chromium acceptance of the synthetic-only review demo."""
import os
import threading
import unittest
from unittest.mock import patch

from scripts import bl002_review_demo_preview as demo
from scripts import bl002_review_decision_preview as decision
from scripts import bl002_review_workbench_preview as bench


class DemoContractTests(unittest.TestCase):
    def test_synthetic_input_is_deterministic(self):
        first, second = demo.demo_inputs(), demo.demo_inputs()
        self.assertEqual(first, second)
        packet = decision.build_decision_packet(**first)
        self.assertEqual(len(packet["Items"]), 2)
        self.assertEqual(first["expected_base_id"], first["expected_local_id"])
        self.assertNotEqual(first["expected_local_id"], first["expected_external_id"])
        self.assertTrue(all("Demo Added" in str(i["DisplayKey"]) for i in packet["Items"]))

    def test_arguments_cannot_select_files_or_host(self):
        for args in (["--host", "0.0.0.0"], ["--path", "TopicTree.csv"]):
            with self.subTest(args=args), patch.object(demo, "create_demo_app",
                    side_effect=AssertionError("unexpected server creation")):
                with self.assertRaises(SystemExit) as raised:
                    demo.main(args)
                self.assertEqual(raised.exception.code, 2)

    def test_manual_launcher_uses_fixed_loopback_no_debug(self):
        with patch.object(demo, "create_demo_app") as create:
            demo.main([])
        create.return_value.run.assert_called_once_with(
            host="127.0.0.1", port=8065, debug=False, use_reloader=False)


@unittest.skipUnless(os.environ.get("BL002_BROWSER_ACCEPTANCE") == "1",
                     "explicit synthetic browser acceptance only")
class BrowserAcceptanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        from werkzeug.serving import make_server
        cls.app = demo.create_demo_app()
        cls.server = make_server("127.0.0.1", 0, cls.app.server, threaded=True)
        cls.addClassCleanup(cls.server.server_close)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

        def stop_server():
            cls.server.shutdown()
            cls.thread.join(timeout=10)
            if cls.thread.is_alive():
                raise RuntimeError("synthetic test server did not stop")

        cls.addClassCleanup(stop_server)
        cls.pw = sync_playwright().start()
        cls.addClassCleanup(cls.pw.stop)
        cls.browser = cls.pw.chromium.launch()
        cls.addClassCleanup(cls.browser.close)
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/"

    def setUp(self):
        from playwright.sync_api import expect
        self.expect = expect
        self.context = self.browser.new_context(viewport={"width": 1280, "height": 900})
        self.addCleanup(self.context.close)
        self.page = self.context.new_page()
        self.page.set_default_timeout(20000)
        self.errors = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.page.goto(self.url)
        self.expect(self.page.locator("#bl002-demo-notice")).to_contain_text("模擬資料專用")
        self.expect(self.field("progress")).to_contain_text("已完成 0 / 2")

    def field(self, name):
        return self.page.locator("#" + bench.PREFIX + name)

    def choose(self, field, label):
        self.field(field).click()
        self.page.get_by_text(label, exact=True).last.click()

    def item(self, kind, state="待審"):
        key = "Demo Child → Demo Added" if kind == "TREE_ENDPOINT" else "Demo Added"
        self.choose("item", f"{kind} | {key} | 新增待審 | {state}")
        self.expect(self.field("detail")).to_contain_text(key)

    def record(self, action, resolved):
        self.field("choice").get_by_text(action, exact=True).click()
        self.field("edit").click()
        self.expect(self.field("progress")).to_contain_text(f"已完成 {resolved} / 2")
        self.expect(self.field("message")).to_contain_text("本頁決策已更新")

    def test_real_search_choices_candidate_withdraw_and_refresh(self):
        self.expect(self.field("preview")).to_be_disabled()
        self.field("query").fill("no such demo item")
        self.field("query").press("Enter")
        self.expect(self.field("count")).to_contain_text("符合 0 項")
        self.field("query").fill("Demo Added")
        self.field("query").press("Enter")
        self.expect(self.field("count")).to_contain_text("符合 2 項")
        self.item("TREE_ENDPOINT")
        self.record("採用外部資料列", 1)
        self.choose("filter", "待審")
        self.expect(self.field("count")).to_contain_text("符合 1 項")
        self.item("CLASS_LABEL")
        self.record("採用外部資料列", 2)
        self.expect(self.field("preview")).to_be_enabled()
        self.field("preview").click()
        self.expect(self.field("candidate")).to_contain_text("CANDIDATE_PREVIEW_ONLY")
        self.expect(self.field("candidate")).to_contain_text("未核准合併")
        self.choose("filter", "全部")
        self.expect(self.field("count")).to_contain_text("符合 2 項")
        self.item("TREE_ENDPOINT", "採用外部資料列")
        self.record("撤回已記錄決策", 1)
        self.expect(self.field("candidate")).to_contain_text("尚未產生候選預覽")
        self.expect(self.field("preview")).to_be_disabled()
        self.page.reload()
        self.expect(self.field("progress")).to_contain_text("已完成 0 / 2")
        self.expect(self.field("candidate")).to_contain_text("尚未產生候選預覽")
        self.assertFalse(self.errors)

    def test_browser_complete_decisions_cannot_bypass_structure_guard(self):
        self.item("TREE_ENDPOINT")
        self.record("採用外部資料列", 1)
        self.item("CLASS_LABEL")
        self.record("保留主系統資料（包括不存在）", 2)
        self.field("preview").click()
        self.expect(self.field("candidate")).to_contain_text("STRUCTURAL_REVIEW_BLOCKED")
        self.expect(self.field("candidate")).not_to_contain_text("候選版本：")
        self.assertFalse(self.errors)

    def test_browser_download_restore_and_resume(self):
        self.item("TREE_ENDPOINT")
        self.record("採用外部資料列", 1)
        with self.page.expect_download() as info:
            self.field("export").click()
        downloaded = info.value
        self.assertEqual(downloaded.suggested_filename, bench.DRAFT_FILENAME)
        raw = downloaded.path().read_bytes()
        self.assertNotIn(b"Demo Added", raw)
        self.item("CLASS_LABEL")
        self.record("採用外部資料列", 2)
        self.field("preview").click()
        self.expect(self.field("candidate")).to_contain_text("CANDIDATE_PREVIEW_ONLY")
        self.page.reload()
        self.expect(self.field("progress")).to_contain_text("已完成 0 / 2")
        self.field("upload").locator("input[type=file]").set_input_files(
            {"name": bench.DRAFT_FILENAME, "mimeType": "application/json", "buffer": raw})
        self.expect(self.field("upload-status")).to_contain_text("已選擇草稿")
        self.expect(self.field("progress")).to_contain_text("已完成 0 / 2")
        self.field("restore").click()
        self.expect(self.field("message")).to_contain_text("草稿已恢復")
        self.expect(self.field("progress")).to_contain_text("已完成 1 / 2")
        self.expect(self.field("candidate")).to_contain_text("尚未產生候選預覽")
        self.expect(self.field("preview")).to_be_disabled()
        self.item("CLASS_LABEL")
        self.record("採用外部資料列", 2)
        self.field("preview").click()
        self.expect(self.field("candidate")).to_contain_text("CANDIDATE_PREVIEW_ONLY")
        self.field("upload").locator("input[type=file]").set_input_files(
            {"name": "invalid.json", "mimeType": "application/json", "buffer": b"{}"})
        self.expect(self.field("upload-status")).to_contain_text("2 bytes")
        self.field("restore").click()
        self.expect(self.field("message")).to_contain_text("草稿匯入驗證失敗")
        self.expect(self.field("progress")).to_contain_text("已完成 2 / 2")
        self.expect(self.field("candidate")).to_contain_text("尚未產生候選預覽")
        self.assertFalse(self.errors)

    def test_browser_model_coverage_and_four_stage_receipt_preview(self):
        self.item("TREE_ENDPOINT")
        self.record("採用外部資料列", 1)
        self.item("CLASS_LABEL")
        self.record("採用外部資料列", 2)
        self.field("preview").click()
        diagnostics = self.field("run-diagnostics")
        self.expect(diagnostics).to_contain_text("PRIMARY_COVERAGE_REVIEW_REQUIRED")
        self.expect(diagnostics).to_contain_text("MODEL_METADATA_REVIEW_BLOCKED")
        self.expect(diagnostics).not_to_contain_text("Plan ID")
        self.item("TREE_ENDPOINT", "採用外部資料列")
        self.record("保留主系統資料（包括不存在）", 2)
        self.expect(diagnostics).to_have_count(0)
        self.item("CLASS_LABEL", "採用外部資料列")
        self.record("保留主系統資料（包括不存在）", 2)
        self.field("preview").click()
        self.expect(diagnostics).to_contain_text("PRIMARY_METADATA_MATCH_WEIGHT_HEAD_UNVERIFIED")
        self.expect(diagnostics).to_contain_text("REVIEWED_RUN_PLAN_PREVIEW_ONLY")
        self.expect(diagnostics).to_contain_text("Plan ID")
        for stage in ("DATASET", "CLASSIFIER", "COMBINE", "VISUALIZATION"):
            self.expect(diagnostics).to_contain_text(stage)
        self.expect(diagnostics.get_by_text("未執行", exact=True)).to_have_count(4)
        self.page.reload()
        self.expect(self.field("progress")).to_contain_text("已完成 0 / 2")
        self.expect(diagnostics).to_have_count(0)
        self.assertFalse(self.errors)


if __name__ == "__main__":
    unittest.main()
