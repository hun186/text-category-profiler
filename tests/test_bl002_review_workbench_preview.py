"""Real HTTP callback regression tests for the unserved workbench."""
import unittest

from scripts import bl002_review_workbench_preview as bench
from scripts import bl002_review_decision_preview as decision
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

    def operate(self, item=None, action=None, *, preview=False, data=None):
        return self.callback(
            [("draft", "data"), ("progress", "children"), ("preview", "disabled"),
             ("candidate", "children"), ("message", "children")],
            [("edit", "n_clicks", 1), ("preview", "n_clicks", 1 if preview else 0)],
            [("item", "value", item), ("choice", "value", action),
             ("draft", "data", self.draft if data is None else data)],
            "preview.n_clicks" if preview else "edit.n_clicks")

    def record(self, item, action):
        result = self.operate(item, item + ":" + action)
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
            ("choice", "value")], [("item", "value", item)], [], "item.value")
        self.assertIn("逐筆分類差異審核", str(result))
        self.assertIsNone(result[cid("choice")]["value"])
        self.assertTrue(all(o["value"].startswith(item + ":")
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
        for choice in (a + ":TAKE_EXTERNAL", b + ":APPROVE", None):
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
        result = self.operate(item, item + ":TAKE_EXTERNAL")
        self.assertIn("操作驗證失敗", str(result))
        self.assertNotIn(cid("draft"), result)
        result = self.record(item, "DEFER")
        self.assertTrue(result[cid("preview")]["disabled"])


if __name__ == "__main__":
    unittest.main()
