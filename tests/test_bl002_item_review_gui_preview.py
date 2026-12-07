"""Real Dash HTTP layout and callback tests using synthetic pinned pairs."""
import unittest
from unittest.mock import patch

from scripts import bl002_item_review_gui_preview as gui
from scripts import bl002_review_decision_preview as decision
from scripts import bl002_snapshot_wire_preview as wire
from tests.test_bl002_pair_difference_preview import tree, meta, BASE_EDGE, BASE_META
from tests.test_bl002_three_way_difference_preview import pair
from tests.test_bl002_review_decision_preview import inputs


class ItemReviewGUITests(unittest.TestCase):
    def setUp(self):
        try:
            import dash
        except ImportError:
            self.skipTest("optional Dash runtime unavailable")

    def app(self, args, *, kind="CLASS_LABEL", missing_external=False):
        packet = decision.build_decision_packet(**args)
        item = next(i for i in packet["Items"] if i["Kind"] == kind
                    and (not missing_external or not i["ExternalPresent"]))
        return gui.create_item_review_app(packet_id=packet["PacketId"],
                                         item_id=item["ItemId"], **args)

    def request(self, app, action, *, count=1, changed=None):
        if changed is None:
            changed = [gui.CHECK_ID + ".n_clicks"]
        response = app.server.test_client().post("/_dash-update-component", json={
            "output": gui.RESULT_ID + ".children",
            "outputs": {"id": gui.RESULT_ID, "property": "children"},
            "inputs": [{"id": gui.CHECK_ID, "property": "n_clicks", "value": count},
                       {"id": gui.CHOICE_ID, "property": "value", "value": action}],
            "state": [], "changedPropIds": changed,
        })
        self.assertEqual(response.status_code, 200)
        return str(response.get_json())

    def layout(self, app):
        response = app.server.test_client().get("/_dash-layout")
        self.assertEqual(response.status_code, 200)
        return str(response.get_json())

    def standard(self):
        return inputs(external=pair(c=meta(("Child", "新", "外部說明", "外部備註"))))

    def test_initial_layout_shows_three_roles_and_no_default_choice(self):
        args = self.standard()
        with patch.object(gui.detail, "validate_detail_choice",
                          side_effect=AssertionError("unexpected decision")):
            app = self.app(args)
            result = self.layout(app)
        for name in ("比較基準", "主系統", "外部資料", "外部說明", "外部備註",
                     "尚未驗證決策", "未證實為共同歷史版本"):
            self.assertIn(name, result)
        self.assertIn("'value': None", result)
        for role in ("base", "local", "external"):
            self.assertIn(args["expected_" + role + "_id"], result)

    def test_explicit_choice_and_change_clears_previous_preview(self):
        app = self.app(self.standard())
        result = self.request(app, "TAKE_EXTERNAL")
        self.assertIn("單筆決策預覽", result)
        self.assertIn("未儲存決策", result)
        with patch.object(gui.detail, "validate_detail_choice",
                          side_effect=AssertionError("unexpected decision")):
            self.assertIn("尚未驗證決策", self.request(app, "KEEP_LOCAL",
                changed=[gui.CHOICE_ID + ".value"]))
        self.assertIn("保留主系統資料", self.request(app, "KEEP_LOCAL", count=2))

    def test_invalid_action_and_click_fail_closed(self):
        app = self.app(self.standard())
        for action in (None, "APPROVE", ["TAKE_EXTERNAL"]):
            self.assertIn("決策驗證未通過", self.request(app, action))
        for count in (0, True, None, "1"):
            self.assertIn("尚未驗證決策", self.request(app, "TAKE_EXTERNAL", count=count))
        self.assertIn("尚未驗證決策", self.request(app, "TAKE_EXTERNAL",
            changed=[gui.CHECK_ID + ".n_clicks", gui.CHOICE_ID + ".value"]))

    def test_truncated_details_only_defer(self):
        args = inputs(external=pair(c=meta(("Child", "新", "X"*1100, ""))))
        app = self.app(args)
        result = self.layout(app)
        self.assertIn("明細不完整", result)
        self.assertNotIn("TAKE_EXTERNAL", result)
        self.assertNotIn("KEEP_LOCAL", result)
        self.assertIn("決策驗證未通過", self.request(app, "TAKE_EXTERNAL"))
        self.assertIn("暫緩決定", self.request(app, "DEFER"))

    def test_external_absence_not_selectable_even_forged(self):
        args = inputs(external=pair(c=meta(("Other", "他", "", ""))))
        app = self.app(args, missing_external=True)
        result = self.layout(app)
        self.assertIn("資料不存在", result)
        self.assertNotIn("TAKE_EXTERNAL", result)
        self.assertIn("決策驗證未通過", self.request(app, "TAKE_EXTERNAL"))

    def test_exact_item_bound_and_stale_packet_rejected(self):
        args = self.standard()
        packet = decision.build_decision_packet(**args)
        item = packet["Items"][0]
        for pid, iid in (("0"*64, item["ItemId"]), (packet["PacketId"], "0"*64)):
            with self.assertRaises(wire.SnapshotWireError):
                gui.create_item_review_app(packet_id=pid, item_id=iid, **args)
        app = self.app(args)
        original = gui.detail.validate_detail_choice
        with patch.object(gui.detail, "validate_detail_choice", wraps=original) as call:
            self.request(app, "KEEP_LOCAL")
        self.assertEqual(call.call_args.kwargs["packet_id"], packet["PacketId"])
        self.assertEqual(call.call_args.kwargs["item_id"], item["ItemId"])

    def test_remark_markup_is_plain_text(self):
        text = "<script>alert(1)</script>"
        args = inputs(external=pair(t=tree(("Root", "Child", "", "contains", text))))
        result = self.layout(self.app(args, kind="TREE_ENDPOINT"))
        self.assertIn(text, result)
        self.assertNotIn("'type': 'Script'", result)
        self.assertNotIn("'type': 'Markdown'", result)

    def test_failed_revalidation_replaces_prior_success(self):
        app = self.app(self.standard())
        self.assertIn("單筆決策預覽", self.request(app, "KEEP_LOCAL"))
        with patch.object(gui.detail, "validate_detail_choice",
                          side_effect=wire.SnapshotWireError("private error")):
            result = self.request(app, "KEEP_LOCAL", count=2)
        self.assertIn("決策驗證未通過", result)
        self.assertNotIn("單筆決策預覽", result)
        self.assertNotIn("private error", result)


if __name__ == "__main__":
    unittest.main()
