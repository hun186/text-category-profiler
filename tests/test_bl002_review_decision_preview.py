"""Synthetic-only decision binding tests."""
import unittest
from unittest.mock import patch

from scripts import bl002_review_decision_preview as decision
from scripts import bl002_snapshot_wire_preview as wire
from tests.test_bl002_pair_difference_preview import tree, meta, BASE_EDGE, BASE_META
from tests.test_bl002_three_way_difference_preview import pair


def inputs(base=None, local=None, external=None):
    b, l, e = (pair() if x is None else x for x in (base, local, external))
    return dict(base_tree=b[0], base_class=b[1], expected_base_id=b[2],
                local_tree=l[0], local_class=l[1], expected_local_id=l[2],
                external_tree=e[0], external_class=e[1], expected_external_id=e[2])


def claims(packet, action="DEFER"):
    return {"PacketId": packet["PacketId"],
            "Decisions": [{"ItemId": i["ItemId"], "Action": action}
                          for i in packet["Items"]]}


class DecisionTests(unittest.TestCase):
    def setUp(self):
        self.args = inputs(external=pair(
            t=tree(BASE_EDGE, ("Child", "New", "", "contains", "")),
            c=meta(BASE_META, ("New", "新", "", ""))))
        self.packet = decision.build_decision_packet(**self.args)

    def test_complete_packet_deterministic_and_role_bound(self):
        self.assertEqual(self.packet, decision.build_decision_packet(**self.args))
        self.assertEqual(len(self.packet["Items"]), 2)
        self.assertEqual(len({i["ItemId"] for i in self.packet["Items"]}), 2)
        self.assertFalse(self.packet["MergeAuthorized"])

    def test_complete_claims_never_authorize(self):
        result = decision.validate_decision_claims(
            claims=claims(self.packet, "TAKE_EXTERNAL"), **self.args)
        self.assertEqual(result["Status"], "CLAIMS_COMPLETE_UNVERIFIED")
        self.assertFalse(result["ReviewerAuthenticated"])
        self.assertFalse(result["MergeAuthorized"])
        self.assertFalse(result["CombinedGraphValidated"])
        self.assertFalse(result["FilesModified"])

    def test_deferred_and_missing(self):
        c = claims(self.packet)
        c["Decisions"].pop()
        result = decision.validate_decision_claims(claims=c, **self.args)
        self.assertEqual(result["Status"], "CLAIMS_INCOMPLETE")
        self.assertEqual(result["Missing"]["Count"], 1)
        self.assertEqual(result["Deferred"]["Count"], 1)

    def test_changed_version_invalidates_old_claims(self):
        args = inputs(external=pair(c=meta(BASE_META, ("New", "異", "", ""))))
        with self.assertRaises(wire.SnapshotWireError):
            decision.validate_decision_claims(claims=claims(self.packet), **args)

    def test_unknown_and_duplicate_claims_rejected(self):
        for mode in ("unknown", "duplicate"):
            c = claims(self.packet)
            if mode == "unknown":
                c["Decisions"][0]["ItemId"] = "0" * 64
            else:
                c["Decisions"][1] = dict(c["Decisions"][0])
            with self.subTest(mode=mode), self.assertRaises(wire.SnapshotWireError):
                decision.validate_decision_claims(claims=c, **self.args)

    def test_unavailable_side_not_selectable(self):
        for args, unavailable in ((inputs(external=pair(c=meta(("Other", "他", "", "")))), "TAKE_EXTERNAL"),):
            packet = decision.build_decision_packet(**args)
            item = next(i for i in packet["Items"] if unavailable not in i["AllowedActions"])
            c = {"PacketId": packet["PacketId"], "Decisions": [
                {"ItemId": item["ItemId"], "Action": unavailable}]}
            with self.assertRaises(wire.SnapshotWireError):
                decision.validate_decision_claims(claims=c, **args)

    def test_reject_addition_preserves_local_absence(self):
        result = decision.validate_decision_claims(
            claims=claims(self.packet, "KEEP_LOCAL"), **self.args)
        self.assertEqual(result["Status"], "CLAIMS_COMPLETE_UNVERIFIED")
        self.assertTrue(all(not i["LocalPresent"] for i in self.packet["Items"]))

    def test_exact_long_keys_not_truncated_for_identity(self):
        common = "X" * 200
        args = inputs(external=pair(c=meta(BASE_META, (common+"a", "甲", "", ""),
                                          (common+"b", "乙", "", ""))))
        packet = decision.build_decision_packet(**args)
        a, b = packet["Items"]
        self.assertEqual(a["DisplayKey"], b["DisplayKey"])
        self.assertNotEqual(a["ItemId"], b["ItemId"])
        self.assertTrue(a["DisplayKeyTruncated"])
        self.assertEqual(a["AllowedActions"], ["DEFER"])
        with self.assertRaises(wire.SnapshotWireError):
            decision.validate_decision_claims(claims=claims(packet, "TAKE_EXTERNAL"), **args)

    def test_item_budget_fail_closed(self):
        with patch.object(decision, "MAX_ITEMS", 1):
            with self.assertRaises(wire.SnapshotWireError):
                decision.build_decision_packet(**self.args)

    def test_bad_claim_schema_rejected(self):
        for action in ("APPROVE", [], None):
            c = claims(self.packet)
            c["Decisions"][0]["Action"] = action
            with self.subTest(action=action), self.assertRaises(wire.SnapshotWireError):
                decision.validate_decision_claims(claims=c, **self.args)

    def test_empty_packet_not_approval(self):
        args = inputs()
        packet = decision.build_decision_packet(**args)
        result = decision.validate_decision_claims(claims=claims(packet), **args)
        self.assertEqual(result["ItemCount"], 0)
        self.assertFalse(result["MergeAuthorized"])


if __name__ == "__main__":
    unittest.main()
