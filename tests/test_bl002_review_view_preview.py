"""Synthetic tests of the non-authorizing integration review view."""
import unittest

from scripts import bl002_review_view_preview as view
from scripts import bl002_review_decision_preview as decision
from scripts import bl002_snapshot_wire_preview as wire
from tests.test_bl002_pair_difference_preview import tree, BASE_EDGE
from tests.test_bl002_three_way_difference_preview import pair
from tests.test_bl002_review_decision_preview import inputs
from tests.test_bl002_comment_state_preview import DISABLED, ACTIVE


class ReviewViewTests(unittest.TestCase):
    def test_disabled_addition_is_raw_not_effective(self):
        args = inputs(external=pair(t=tree(BASE_EDGE, DISABLED)))
        result = view.build_review_view(**args)
        self.assertEqual(result["RawDecisionPacket"], decision.build_decision_packet(**args))
        self.assertEqual(len(result["RawDecisionPacket"]["Items"]), 1)
        self.assertEqual(result["EffectiveEndpointOccurrenceQueues"]["ADDITION_REVIEW"]["Count"], 0)
        self.assertEqual(result["CommentDiagnostics"]["External"]["DisabledRows"], 1)

    def test_active_addition_is_effective(self):
        result = view.build_review_view(**inputs(external=pair(t=tree(BASE_EDGE, ACTIVE))))
        self.assertEqual(result["EffectiveEndpointOccurrenceQueues"]["ADDITION_REVIEW"]["Count"], 1)
        self.assertEqual(result["EffectiveEndpointOccurrenceQueues"]["ADDITION_REVIEW"]["Sample"], [("Root", "Dormant")])

    def test_possible_activation_separate_from_raw_decisions(self):
        b = pair(t=tree(BASE_EDGE, DISABLED))
        result = view.build_review_view(**inputs(base=b, local=b, external=pair(t=tree(BASE_EDGE, ACTIVE))))
        self.assertEqual(result["CommentDiagnostics"]["LocalToExternal"]["PossibleActivationTargets"]["Count"], 1)
        self.assertFalse(result["EffectiveQueuesActionable"])
        self.assertFalse(result["CommentActivationAuthorized"])

    def test_ambiguous_any_side_withholds_effective_queues(self):
        bad = pair(t=tree(BASE_EDGE, ("Root", "Child, Extra", "", "contains", "")))
        for role in ("base", "local", "external"):
            with self.subTest(role=role):
                args = inputs(**{role: bad})
                result = view.build_review_view(**args)
                self.assertEqual(result["Status"], "EFFECTIVE_REVIEW_UNAVAILABLE")
                self.assertIsNone(result["EffectiveEndpointOccurrenceQueues"])
                self.assertEqual(result["RawDecisionPacket"], decision.build_decision_packet(**args))

    def test_duplicate_active_occurrence_is_modification(self):
        result = view.build_review_view(**inputs(external=pair(t=tree(BASE_EDGE, BASE_EDGE))))
        self.assertEqual(result["EffectiveEndpointOccurrenceQueues"]["MODIFICATION_REVIEW"]["Count"], 1)

    def test_inline_remark_edit_not_effective_endpoint_change(self):
        args = inputs(external=pair(t=tree(BASE_EDGE[:4] + ("edited",))))
        result = view.build_review_view(**args)
        self.assertEqual(len(result["RawDecisionPacket"]["Items"]), 1)
        self.assertEqual(sum(v["Count"] for v in result["EffectiveEndpointOccurrenceQueues"].values()), 0)

    def test_wrong_pin_rejected(self):
        args = inputs()
        args["expected_external_id"] = "0" * 64
        with self.assertRaises(wire.SnapshotWireError):
            view.build_review_view(**args)

    def test_deterministic_no_authorization(self):
        args = inputs()
        result = view.build_review_view(**args)
        self.assertEqual(result, view.build_review_view(**args))
        for key in ("EffectiveQueuesActionable", "CommentActivationAuthorized",
                    "CommonBaseEstablished", "MergeAuthorized", "RuntimeActivated", "FilesModified"):
            self.assertFalse(result[key])


if __name__ == "__main__":
    unittest.main()
