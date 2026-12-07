"""Real Dash callback contract tests on synthetic immutable inputs."""
import unittest
from unittest import mock

from scripts import bl002_review_app_preview as entry
from scripts import bl002_snapshot_wire_preview as wire
from tests.test_bl002_pair_difference_preview import tree, BASE_EDGE
from tests.test_bl002_three_way_difference_preview import pair
from tests.test_bl002_review_decision_preview import inputs
from tests.test_bl002_comment_state_preview import DISABLED


class ReviewAppTests(unittest.TestCase):
    def setUp(self):
        try:
            import dash
        except ImportError:
            self.skipTest("optional Dash runtime unavailable")

    def click(self, app, count=1):
        result = app.server.test_client().post("/_dash-update-component", json={
            "output": entry.RESULT_ID + ".children",
            "outputs": {"id": entry.RESULT_ID, "property": "children"},
            "inputs": [{"id": entry.OPEN_ID, "property": "n_clicks", "value": count}],
            "state": [],
            "changedPropIds": [entry.OPEN_ID + ".n_clicks"],
        })
        self.assertEqual(result.status_code, 200)
        return result.get_json()

    def test_initial_layout_never_computes_review(self):
        with mock.patch.object(entry.panel, "build_review_panel",
                               side_effect=AssertionError("premature review")):
            app = entry.create_review_app(**inputs())
            response = app.server.test_client().get("/_dash-layout")
            self.assertEqual(response.status_code, 200)
            self.assertIn("尚未產生報告", str(response.get_json()))
            self.assertNotIn("原始資料差異", str(response.get_json()))
            dependencies = app.server.test_client().get("/_dash-dependencies").get_json()
            self.assertEqual(len(dependencies), 1)
            self.assertTrue(dependencies[0]["prevent_initial_call"])

    def test_explicit_click_renders_real_panel(self):
        args = inputs(external=pair(t=tree(BASE_EDGE, DISABLED)))
        app = entry.create_review_app(**args)
        result = self.click(app)
        self.assertIn("原始資料差異", str(result))
        self.assertIn("#Root", str(result))
        for role in entry.ROLES:
            self.assertIn(args["expected_" + role + "_id"], str(result))

    def test_bad_version_fails_without_fallback(self):
        args = inputs()
        args["expected_external_id"] = "0" * 64
        result = self.click(entry.create_review_app(**args))
        self.assertIn("版本或資料驗證未通過", str(result))
        self.assertNotIn("原始資料差異", str(result))
        self.assertNotIn("0" * 64, str(result))

    def test_missing_extra_or_mutable_inputs_rejected(self):
        for change in ("missing", "extra", "mutable", "bad_pin"):
            args = inputs()
            if change == "missing":
                args.pop("base_tree")
            elif change == "extra":
                args["path"] = "unexpected"
            elif change == "mutable":
                args["local_tree"] = bytearray(args["local_tree"])
            else:
                args["expected_base_id"] = None
            with self.subTest(change=change), self.assertRaises(wire.SnapshotWireError):
                entry.create_review_app(**args)

    def test_invalid_click_never_computes_review(self):
        app = entry.create_review_app(**inputs())
        with mock.patch.object(entry.panel, "build_review_panel",
                               side_effect=AssertionError("unexpected review")):
            for count in (None, 0, -1, True, "1"):
                with self.subTest(count=count):
                    self.assertIn("尚未產生報告", str(self.click(app, count)))

    def test_app_instances_do_not_share_captured_inputs(self):
        first = inputs()
        second = inputs(external=pair(t=tree(BASE_EDGE, DISABLED)))
        one = entry.create_review_app(**first)
        two = entry.create_review_app(**second)
        result_one, result_two = str(self.click(one)), str(self.click(two))
        self.assertNotIn("#Root", result_one)
        self.assertIn("#Root", result_two)
        self.assertIn(first["expected_external_id"], result_one)
        self.assertIn(second["expected_external_id"], result_two)

    def test_repeat_click_replaces_result_and_failure_does_not_keep_old_panel(self):
        app = entry.create_review_app(**inputs())
        self.assertIn("原始資料差異", str(self.click(app)))
        with mock.patch.object(entry.panel, "build_review_panel",
                               side_effect=wire.SnapshotWireError("private detail")):
            result = str(self.click(app, 2))
        self.assertIn("版本或資料驗證未通過", result)
        self.assertNotIn("private detail", result)
        self.assertNotIn("原始資料差異", result)


if __name__ == "__main__":
    unittest.main()
