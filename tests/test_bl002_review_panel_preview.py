"""Exercise real Dash serialization without starting a server or using real data."""
import unittest

from scripts import bl002_review_panel_preview as panel
from scripts import bl002_snapshot_wire_preview as wire
from tests.test_bl002_pair_difference_preview import tree, BASE_EDGE
from tests.test_bl002_three_way_difference_preview import pair
from tests.test_bl002_review_decision_preview import inputs
from tests.test_bl002_comment_state_preview import DISABLED, ACTIVE


class ReviewPanelTests(unittest.TestCase):
    def setUp(self):
        try:
            from dash import Dash
        except ImportError:
            self.skipTest("optional Dash runtime unavailable")
        self.Dash = Dash

    def render(self, args):
        app = self.Dash(__name__)
        app.layout = panel.build_review_panel(**args)
        response = app.server.test_client().get("/_dash-layout")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(app.callback_map)
        return response.get_json()

    def components(self, node):
        if isinstance(node, dict):
            if "type" in node and "props" in node:
                yield node
            for value in node.values():
                yield from self.components(value)
        elif isinstance(node, list):
            for value in node:
                yield from self.components(value)

    def test_real_layout_pins_and_read_only_controls(self):
        args = inputs()
        result = self.render(args)
        self.assertIn("智慧整合載入", str(result))
        self.assertIn("未證實共同歷史基準", str(result))
        for name in ("base", "local", "external"):
            self.assertIn(args["expected_" + name + "_id"], str(result))
        types = {c["type"] for c in self.components(result)}
        self.assertFalse(types & {"Button", "Input", "Upload", "Store", "A", "Markdown"})

    def test_disabled_and_active_present_separately(self):
        result = self.render(inputs(external=pair(t=tree(BASE_EDGE, DISABLED, ACTIVE))))
        self.assertIn("原始資料差異（含停用關係）", str(result))
        self.assertIn("有效分類端點差異", str(result))
        self.assertIn("註解狀態診斷", str(result))
        self.assertIn("#Root → Dormant", str(result))
        self.assertIn("Root → Dormant", str(result))

    def test_ambiguity_explicitly_unavailable(self):
        args = inputs(external=pair(t=tree(BASE_EDGE, ("Root", "Child, Extra", "", "contains", ""))))
        result = self.render(args)
        self.assertIn("有效端點差異不可用", str(result))
        self.assertIn("原始資料差異", str(result))

    def test_raw_examples_bounded_and_total_visible(self):
        rows = [("Root", f"Node{i:03d}", "", "contains", "") for i in range(30)]
        result = self.render(inputs(external=pair(t=tree(BASE_EDGE, *rows))))
        self.assertIn("全部差異 30 項；僅顯示前 20 項範例", str(result))
        tables = [c for c in self.components(result) if c["type"] == "Table"]
        # Versions, raw counts, raw examples, effective queues, comment summaries.
        raw_table = tables[2]
        tbody = raw_table["props"]["children"][1]
        self.assertEqual(len(tbody["props"]["children"]), 20)

    def test_bad_pin_fails_before_rendering(self):
        args = inputs()
        args["expected_local_id"] = "0" * 64
        with self.assertRaises(wire.SnapshotWireError):
            panel.build_review_panel(**args)

    def test_label_is_plain_text_not_markup(self):
        label = "<script>alert(1)</script>"
        result = self.render(inputs(external=pair(t=tree(BASE_EDGE, ("Root", label, "", "contains", "")))))
        self.assertIn(label, str(result))
        types = {c["type"] for c in self.components(result)}
        self.assertNotIn("Script", types)
        self.assertNotIn("Markdown", types)


if __name__ == "__main__":
    unittest.main()
