"""Real HTTP callback regression tests for the unserved workbench."""
import base64
import unittest
from unittest.mock import patch

from scripts import bl002_review_workbench_preview as bench
from scripts import bl002_review_demo_preview as demo
from scripts import bl002_review_decision_preview as decision
from scripts import bl002_review_draft_preview as draft_wire
from scripts import bl002_snapshot_wire_preview as wire
from scripts import bl002_multi_claim_preview as multi
from tests.test_bl002_pair_difference_preview import tree, meta, BASE_EDGE, BASE_META
from tests.test_bl002_three_way_difference_preview import pair
from tests.test_bl002_review_decision_preview import inputs


def cid(name):
    return bench.PREFIX + name


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        try:
            import dash
        except ImportError:
            self.skipTest("optional Dash runtime unavailable")
        self.args = inputs(external=pair(
            t=tree(BASE_EDGE, ("Child", "New", "", "contains", "")),
            c=meta(BASE_META, ("New", "新", "", ""))))
        self.packet = decision.build_decision_packet(**self.args)
        self.app = bench.create_workbench_app(**self.args)
        self.client = self.app.server.test_client()
        state = multi.start_review(**self.args)
        self.draft = {"Claims": state["Claims"], "ClaimsId": state["ClaimsId"]}

    def callback(self, outputs, values, states, changed):
        key = next(k for k in self.app.callback_map
                   if k.startswith(".." + cid(outputs[0][0]) + "." + outputs[0][1] + "..."))
        def encode(seq):
            return [{"id": cid(name), "property": prop, "value": value}
                    for name, prop, value in seq]
        response = self.client.post("/_dash-update-component", json={
            "output": key,
            "outputs": [{"id": cid(name), "property": prop} for name, prop in outputs],
            "inputs": encode(values), "state": encode(states),
            "changedPropIds": [cid(changed)],
        })
        self.assertEqual(response.status_code, 200)
        return response.get_json()["response"]

    def operate(self, item=None, action=None, *, preview=False, data=None,
                restore=False, upload=None):
        return self.callback(
            [("draft", "data"), ("progress", "children"), ("preview", "disabled"),
             ("candidate", "children"), ("message", "children")],
            [("edit", "n_clicks", 1), ("preview", "n_clicks", 1 if preview else 0),
             ("restore", "n_clicks", 1 if restore else 0)],
            [("item", "value", item), ("choice", "value", action),
             ("draft", "data", self.draft if data is None else data),
             ("upload", "contents", upload)],
            "restore.n_clicks" if restore else ("preview.n_clicks" if preview else "edit.n_clicks"))

    def choice(self, item, action):
        return item + ":" + self.draft["ClaimsId"] + ":" + action

    def record(self, item, action):
        result = self.operate(item, self.choice(item, action))
        self.draft = result[cid("draft")]["data"]
        return result

    def test_layout_memory_only_no_candidate_bytes(self):
        response = self.client.get("/_dash-layout")
        self.assertEqual(response.status_code, 200)
        text = str(response.get_json())
        self.assertIn("多筆審核工作台", text)
        self.assertIn("'storage_type': 'memory'", text)
        self.assertIn("已完成 0 / 2", text)
        self.assertNotIn("TreeBytes", text)

    def test_search_filters_counts_and_limit(self):
        found, total = bench.search_items(self.packet, "new", "MISSING", self.draft["Claims"])
        self.assertEqual(total, 2)
        self.assertEqual(len(found), 2)
        self.record(self.packet["Items"][0]["ItemId"], "DEFER")
        found, total = bench.search_items(self.packet, "", "DEFER", self.draft["Claims"])
        self.assertEqual(total, 1)
        self.assertEqual(len(found), 1)
        args = inputs(external=pair(c=meta(BASE_META, *[
            (f"Node{i:03d}", "新", "", "") for i in range(105)])))
        packet = decision.build_decision_packet(**args)
        found, total = bench.search_items(packet, "node", "ALL",
            {"PacketId": packet["PacketId"], "Decisions": []})
        self.assertEqual((len(found), total), (100, 105))

    def test_real_search_callback(self):
        result = self.callback([("item", "options"), ("count", "children")],
            [("query", "value", "new"), ("filter", "value", "MISSING"),
             ("draft", "data", self.draft)], [], "query.value")
        self.assertEqual(len(result[cid("item")]["options"]), 2)
        self.assertIn("符合 2 項", result[cid("count")]["children"])

    def test_real_detail_callback_binds_choices(self):
        item = self.packet["Items"][0]["ItemId"]
        result = self.callback([("detail", "children"), ("choice", "options"),
            ("choice", "value")], [("item", "value", item), ("draft", "data", self.draft)], [], "item.value")
        self.assertIn("逐筆分類差異審核", str(result))
        self.assertIsNone(result[cid("choice")]["value"])
        self.assertTrue(all(o["value"].startswith(item + ":" + self.draft["ClaimsId"] + ":")
                            for o in result[cid("choice")]["options"]))

    def test_complete_review_candidate_and_edit_clears_preview(self):
        self.assertIn("CLAIMS_INCOMPLETE", str(self.operate(preview=True)))
        for item in self.packet["Items"]:
            result = self.record(item["ItemId"], "TAKE_EXTERNAL")
        self.assertFalse(result[cid("preview")]["disabled"])
        result = self.operate(preview=True)
        self.assertIn("CANDIDATE_PREVIEW_ONLY", str(result))
        self.assertIn("候選版本", str(result))
        self.assertNotIn("'TreeBytes':", str(result))
        result = self.record(self.packet["Items"][0]["ItemId"], "REMOVE")
        self.assertTrue(result[cid("preview")]["disabled"])
        self.assertIn("尚未產生候選預覽", str(result))

    def test_stale_choice_and_forged_action_rejected(self):
        a, b = [i["ItemId"] for i in self.packet["Items"]]
        for choice in (self.choice(a, "TAKE_EXTERNAL"), self.choice(b, "APPROVE"), None):
            result = self.operate(b, choice)
            self.assertNotIn(cid("draft"), result)
            self.assertIn("操作驗證失敗", str(result))

    def test_invalid_draft_never_generates_candidate(self):
        bad = dict(self.draft, ClaimsId="0"*64)
        result = self.operate(preview=True, data=bad)
        self.assertTrue(result[cid("preview")]["disabled"])
        self.assertIn("候選預覽無效", str(result))
        self.assertNotIn("候選版本", str(result))

    def test_incomplete_details_reject_forged_choice(self):
        self.args = inputs(external=pair(c=meta(("Child", "新", "X"*1100, ""))))
        self.packet = decision.build_decision_packet(**self.args)
        self.app = bench.create_workbench_app(**self.args)
        self.client = self.app.server.test_client()
        progress = multi.start_review(**self.args)
        self.draft = {"Claims": progress["Claims"], "ClaimsId": progress["ClaimsId"]}
        item = self.packet["Items"][0]["ItemId"]
        result = self.operate(item, self.choice(item, "TAKE_EXTERNAL"))
        self.assertIn("操作驗證失敗", str(result))
        self.assertNotIn(cid("draft"), result)
        result = self.record(item, "DEFER")
        self.assertTrue(result[cid("preview")]["disabled"])

    def download(self, data=None):
        return self.callback([("download", "data"), ("export-message", "children")],
            [("export", "n_clicks", 1)], [("draft", "data",
             self.draft if data is None else data)], "export.n_clicks")

    @staticmethod
    def upload_data(raw):
        return "data:application/json;base64," + base64.b64encode(raw).decode("ascii")

    def test_download_then_restore_revalidates_and_clears_candidate(self):
        first, second = [i["ItemId"] for i in self.packet["Items"]]
        self.record(first, "TAKE_EXTERNAL")
        saved = dict(self.draft)
        raw = draft_wire.export_draft(claims=saved["Claims"],
            expected_claims_id=saved["ClaimsId"], **self.args)
        downloaded = self.download()[cid("download")]["data"]
        self.assertEqual(downloaded["filename"], bench.DRAFT_FILENAME)
        self.assertEqual(downloaded["content"].encode("ascii"), raw)
        self.assertFalse(downloaded["base64"])
        self.record(second, "TAKE_EXTERNAL")
        self.assertIn("CANDIDATE_PREVIEW_ONLY", str(self.operate(preview=True)))
        stale = self.choice(first, "REMOVE")
        result = self.operate(restore=True, upload=self.upload_data(raw))
        self.draft = result[cid("draft")]["data"]
        self.assertEqual(self.draft, saved)
        self.assertTrue(result[cid("preview")]["disabled"])
        self.assertIn("已完成 1 / 2", str(result))
        self.assertIn("尚未產生候選預覽", str(result))
        self.assertIn("候選資料須重新驗證", str(result))
        self.assertIn("操作驗證失敗", str(self.operate(first, stale)))

    def test_complete_restore_requires_explicit_candidate_preview(self):
        for item in self.packet["Items"]:
            self.record(item["ItemId"], "TAKE_EXTERNAL")
        raw = self.download()[cid("download")]["data"]["content"].encode("ascii")
        self.record(self.packet["Items"][0]["ItemId"], "REMOVE")
        with patch.object(multi.candidate, "build_candidate_preview",
                          side_effect=AssertionError("restore must not build")):
            result = self.operate(restore=True, upload=self.upload_data(raw))
        self.draft = result[cid("draft")]["data"]
        self.assertFalse(result[cid("preview")]["disabled"])
        self.assertIn("尚未產生候選預覽", str(result))
        self.assertNotIn("候選版本：", str(result))
        self.assertIn("CANDIDATE_PREVIEW_ONLY", str(self.operate(preview=True)))

    def test_bad_or_stale_import_preserves_current_draft(self):
        self.record(self.packet["Items"][0]["ItemId"], "DEFER")
        prior = dict(self.draft)
        other = inputs()
        p = multi.start_review(**other)
        raw = draft_wire.export_draft(claims=p["Claims"],
            expected_claims_id=p["ClaimsId"], **other)
        for upload in (None, "data:application/json;base64,***",
                       self.upload_data(b"{}"), self.upload_data(raw)):
            with self.subTest(upload=upload):
                result = self.operate(restore=True, upload=upload)
                self.assertNotIn(cid("draft"), result)
                self.assertIn("草稿匯入驗證失敗；保留本頁決策", str(result))
                self.assertIn("暫緩 1", str(result))
                self.assertIn("尚未產生候選預覽", str(result))
        self.assertEqual(self.draft, prior)

    def test_download_rejects_bad_revision(self):
        result = self.download(dict(self.draft, ClaimsId="0"*64))
        self.assertNotIn(cid("download"), result)
        self.assertIn("草稿驗證失敗", str(result))

    def test_upload_decoder_validates_bounds_and_encoding(self):
        self.assertEqual(bench.decode_draft_upload(self.upload_data(b"{}")), b"{}")
        for bad in (None, [], "", "data:,e30=", "data:;base64,***",
                    "data:"+"x"*129+";base64,e30=", "data:;base64,",
                    "data:;base64,中文"):
            with self.subTest(bad=bad), self.assertRaises(wire.SnapshotWireError):
                bench.decode_draft_upload(bad)
        with patch.object(draft_wire, "MAX_DRAFT_BYTES", 2):
            with self.assertRaises(wire.SnapshotWireError):
                bench.decode_draft_upload(self.upload_data(b"abc"))

    def test_selecting_file_alone_does_not_mutate_claims(self):
        self.assertEqual(len([k for k in self.app.callback_map if "draft.data" in k]), 1)
        result = self.client.get("/_dash-layout")
        self.assertIn("僅選擇檔案不會修改決策", str(result.get_json()))
        self.assertEqual(self.app.server.config["MAX_CONTENT_LENGTH"], 8_000_000)

    def setup_model_preview(self, config=None):
        self.args = demo.demo_inputs()
        self.packet = decision.build_decision_packet(**self.args)
        self.app = bench.create_workbench_app(model_preview=(
            demo.demo_model_preview() if config is None else config), **self.args)
        self.client = self.app.server.test_client()
        progress = multi.start_review(**self.args)
        self.draft = {"Claims": progress["Claims"], "ClaimsId": progress["ClaimsId"]}

    def test_model_preview_success_and_edit_invalidates_receipts(self):
        self.setup_model_preview()
        for item in self.packet["Items"]:
            self.record(item["ItemId"], "KEEP_LOCAL")
        result = self.operate(preview=True)
        self.assertIn("PRIMARY_METADATA_MATCH_WEIGHT_HEAD_UNVERIFIED", str(result))
        self.assertIn("REVIEWED_RUN_PLAN_PREVIEW_ONLY", str(result))
        self.assertIn("Plan ID", str(result))
        for stage in ("DATASET", "CLASSIFIER", "COMBINE", "VISUALIZATION"):
            self.assertIn(stage, str(result))
        self.assertIn("未執行", str(result))
        self.assertNotIn("'TreeBytes':", str(result))
        self.assertNotIn("'LabelBytes':", str(result))
        result = self.record(self.packet["Items"][0]["ItemId"], "REMOVE")
        self.assertIn("尚未產生候選預覽", str(result))
        self.assertNotIn("Plan ID", str(result))

    def test_new_class_model_coverage_gap_blocks_receipts(self):
        self.setup_model_preview()
        for item in self.packet["Items"]:
            self.record(item["ItemId"], "TAKE_EXTERNAL")
        result = self.operate(preview=True)
        self.assertIn("CANDIDATE_PREVIEW_ONLY", str(result))
        self.assertIn("PRIMARY_COVERAGE_REVIEW_REQUIRED", str(result))
        self.assertIn("MODEL_METADATA_REVIEW_BLOCKED", str(result))
        self.assertIn("未產生四階段版本回執", str(result))
        self.assertIn("Demo Added", str(result))
        self.assertNotIn("Plan ID", str(result))

    def test_bad_model_pin_fails_without_receipts(self):
        config = demo.demo_model_preview()
        config["expected_model_label_sha256"] = "0"*64
        self.setup_model_preview(config)
        for item in self.packet["Items"]:
            self.record(item["ItemId"], "KEEP_LOCAL")
        result = self.operate(preview=True)
        self.assertIn("模型中繼資料或執行計畫驗證失敗", str(result))
        self.assertNotIn("Plan ID", str(result))

    def test_fixed_model_configuration_not_affected_by_caller_mutation(self):
        config = demo.demo_model_preview()
        self.setup_model_preview(config)
        config["model_labels"] = b"changed"
        for item in self.packet["Items"]:
            self.record(item["ItemId"], "KEEP_LOCAL")
        self.assertIn("REVIEWED_RUN_PLAN_PREVIEW_ONLY", str(self.operate(preview=True)))

    def test_no_model_configuration_keeps_existing_workbench_behavior(self):
        for item in self.packet["Items"]:
            self.record(item["ItemId"], "KEEP_LOCAL")
        result = self.operate(preview=True)
        self.assertIn("未提供固定模型中繼資料", str(result))
        self.assertNotIn("Plan ID", str(result))

    def test_model_configuration_rejects_paths_and_mutable_inputs(self):
        for changes in ({"path": "model/config.json"},
                        {"model_labels": bytearray(b"labels")},
                        {"tree_order": ["primary"]}):
            with self.subTest(changes=changes), self.assertRaises(wire.SnapshotWireError):
                bench.create_workbench_app(model_preview=dict(demo.demo_model_preview(), **changes),
                                           **demo.demo_inputs())


if __name__ == "__main__":
    unittest.main()
