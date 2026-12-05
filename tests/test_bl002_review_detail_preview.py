"""Synthetic-only tests for exact, bounded item-level field review."""
import unittest
from unittest.mock import patch

from scripts import bl002_review_detail_preview as detail
from scripts import bl002_review_decision_preview as decision
from scripts import bl002_snapshot_wire_preview as wire
from tests.test_bl002_pair_difference_preview import tree, meta, BASE_EDGE, BASE_META
from tests.test_bl002_three_way_difference_preview import pair
from tests.test_bl002_review_decision_preview import inputs


class DetailTests(unittest.TestCase):
    def inspect(self, args, kind):
        packet = decision.build_decision_packet(**args)
        item = next(i for i in packet["Items"] if i["Kind"] == kind)
        return detail.inspect_review_item(packet_id=packet["PacketId"],
                                          item_id=item["ItemId"], **args)

    def test_three_way_relation_date_and_remark(self):
        args = inputs(local=pair(t=tree(("Root", "Child", "20260101", "contains", "本地"))),
                      external=pair(t=tree(("Root", "Child", "20261201", "related", "外部"))))
        result = self.inspect(args, "TREE_ENDPOINT")
        self.assertEqual(result["RoleDetails"]["Base"]["Rows"], [list(BASE_EDGE)])
        self.assertEqual(result["RoleDetails"]["Local"]["Rows"][0][2:], ["20260101", "contains", "本地"])
        self.assertEqual(result["RoleDetails"]["External"]["Rows"][0][2:], ["20261201", "related", "外部"])
        self.assertTrue(result["DetailsComplete"])
        self.assertFalse(result["MergeAuthorized"])

    def test_metadata_values_and_absent_side(self):
        args = inputs(external=pair(c=meta(BASE_META, ("New", "新", "說明", "備註"))))
        result = self.inspect(args, "CLASS_LABEL")
        self.assertFalse(result["RoleDetails"]["Local"]["Present"])
        self.assertEqual(result["RoleDetails"]["Local"]["Rows"], [])
        self.assertEqual(result["RoleDetails"]["External"]["Rows"], [["New", "新", "說明", "備註"]])
        self.assertIn("TAKE_EXTERNAL", result["AllowedActions"])

    def test_missing_external_cannot_be_selected(self):
        args = inputs(external=pair(c=meta(("Other", "他", "", ""))))
        packet = decision.build_decision_packet(**args)
        item = next(i for i in packet["Items"] if not i["ExternalPresent"])
        result = detail.inspect_review_item(packet_id=packet["PacketId"],
                                            item_id=item["ItemId"], **args)
        self.assertNotIn("TAKE_EXTERNAL", result["AllowedActions"])

    def test_truncated_long_key_never_matches_display_text(self):
        args = inputs(external=pair(c=meta(BASE_META, ("X"*200, "新", "", ""))))
        result = self.inspect(args, "CLASS_LABEL")
        self.assertIsNone(result["RoleDetails"])
        self.assertEqual(result["AllowedActions"], ["DEFER"])

    def test_truncated_field_defers_even_when_key_complete(self):
        args = inputs(external=pair(c=meta(("Child", "子", "X"*1100, ""))))
        result = self.inspect(args, "CLASS_LABEL")
        self.assertTrue(result["RoleDetails"]["External"]["Truncated"])
        self.assertEqual(len(result["RoleDetails"]["External"]["Rows"][0][2]), 1000)
        self.assertFalse(result["DetailsComplete"])
        self.assertEqual(result["AllowedActions"], ["DEFER"])
        with self.assertRaises(wire.SnapshotWireError):
            detail.validate_detail_choice(packet_id=result["PacketId"], item_id=result["ItemId"],
                                          action="TAKE_EXTERNAL", **args)

    def test_row_cap_retains_true_occurrence_count(self):
        args = inputs(external=pair(t=tree(*([BASE_EDGE]*21))))
        result = self.inspect(args, "TREE_ENDPOINT")
        role = result["RoleDetails"]["External"]
        self.assertEqual(role["RowCount"], 21)
        self.assertEqual(len(role["Rows"]), 20)
        self.assertTrue(role["Truncated"])
        self.assertEqual(result["AllowedActions"], ["DEFER"])

    def test_wrong_packet_unknown_item_and_changed_version_rejected(self):
        args = inputs(external=pair(c=meta(("Child", "改", "", ""))))
        result = self.inspect(args, "CLASS_LABEL")
        for pid, iid, source in (("0"*64, result["ItemId"], args),
                                 (result["PacketId"], "0"*64, args),
                                 (result["PacketId"], result["ItemId"], inputs())):
            with self.subTest(pid=pid, iid=iid), self.assertRaises(wire.SnapshotWireError):
                detail.inspect_review_item(packet_id=pid, item_id=iid, **source)

    def test_single_claim_is_not_approval_or_combined_validation(self):
        args = inputs(external=pair(t=tree(BASE_EDGE, ("Child", "New", "", "contains", "")),
                                    c=meta(BASE_META, ("New", "新", "", ""))))
        result = self.inspect(args, "TREE_ENDPOINT")
        claim = detail.validate_detail_choice(packet_id=result["PacketId"],
                                             item_id=result["ItemId"],
                                             action="TAKE_EXTERNAL", **args)
        self.assertEqual(claim["DecisionValidation"]["Status"], "CLAIMS_INCOMPLETE")
        self.assertEqual(claim["DecisionValidation"]["Missing"]["Count"], 1)
        self.assertFalse(claim["MergeAuthorized"])
        self.assertFalse(claim["FilesModified"])

    def test_empty_packet_has_no_inspectable_items(self):
        args = inputs()
        packet = decision.build_decision_packet(**args)
        with self.assertRaises(wire.SnapshotWireError):
            detail.inspect_review_item(packet_id=packet["PacketId"], item_id="0"*64, **args)


if __name__ == "__main__":
    unittest.main()
