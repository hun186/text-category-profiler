"""Synthetic-only multi-item review progress and candidate guard tests."""
import copy
import unittest
from unittest.mock import patch

from scripts import bl002_multi_claim_preview as multi
from scripts import bl002_review_decision_preview as decision
from scripts import bl002_review_detail_preview as detail
from scripts import bl002_snapshot_wire_preview as wire
from tests.test_bl002_pair_difference_preview import tree, meta, BASE_EDGE, BASE_META
from tests.test_bl002_three_way_difference_preview import pair
from tests.test_bl002_review_decision_preview import inputs, claims


class MultiClaimTests(unittest.TestCase):
    def setUp(self):
        self.args = inputs(external=pair(
            t=tree(BASE_EDGE, ("Child", "New", "", "contains", "")),
            c=meta(BASE_META, ("New", "新", "", ""))))
        self.packet = decision.build_decision_packet(**self.args)

    def edit(self, state, item, action, **args):
        return multi.edit_claim(claims=state["Claims"], expected_claims_id=state["ClaimsId"],
                                item_id=item, action=action, **(args or self.args))

    def preview(self, state, **args):
        return multi.preview_review_candidate(claims=state["Claims"],
            expected_claims_id=state["ClaimsId"], **(args or self.args))

    def complete(self, args, action="TAKE_EXTERNAL"):
        packet = decision.build_decision_packet(**args)
        return multi.review_progress(claims=claims(packet, action), **args)

    def test_empty_start_has_no_implicit_claims(self):
        state = multi.start_review(**self.args)
        self.assertEqual(state["MissingCount"], 2)
        self.assertEqual(state["ResolvedCount"], 0)
        self.assertFalse(state["CandidatePreviewEligible"])
        self.assertEqual(state["Claims"]["Decisions"], [])
        self.assertFalse(state["MergeAuthorized"])

    def test_edit_replace_remove_without_mutating_prior(self):
        start = multi.start_review(**self.args)
        snapshot = copy.deepcopy(start)
        item = self.packet["Items"][0]["ItemId"]
        first = self.edit(start, item, "KEEP_LOCAL")
        self.assertEqual(start, snapshot)
        self.assertEqual(first["KeepLocalCount"], 1)
        deferred = self.edit(first, item, "DEFER")
        self.assertEqual(deferred["KeepLocalCount"], 0)
        self.assertEqual(deferred["DeferredCount"], 1)
        self.assertEqual(deferred["ResolvedCount"], 0)
        removed = self.edit(deferred, item, None)
        self.assertEqual(removed, start)

    def test_order_independent_digest_and_copy(self):
        payload = claims(self.packet, "KEEP_LOCAL")
        a = multi.review_progress(claims=payload, **self.args)
        payload["Decisions"].reverse()
        b = multi.review_progress(claims=payload, **self.args)
        self.assertEqual(a, b)
        payload["Decisions"][0]["Action"] = "DEFER"
        self.assertEqual(a["KeepLocalCount"], 2)
        self.assertTrue(all(c["Action"] == "KEEP_LOCAL" for c in a["Claims"]["Decisions"]))

    def test_wrong_revision_or_unknown_item_refused(self):
        state = multi.start_review(**self.args)
        for revision, item in (("0"*64, self.packet["Items"][0]["ItemId"]),
                               (state["ClaimsId"], "0"*64)):
            with self.assertRaises(wire.SnapshotWireError):
                multi.edit_claim(claims=state["Claims"], expected_claims_id=revision,
                    item_id=item, action=None, **self.args)
        with self.assertRaises(wire.SnapshotWireError):
            multi.preview_review_candidate(claims=state["Claims"],
                expected_claims_id="0"*64, **self.args)

    def test_changed_source_and_duplicate_claim_rejected(self):
        payload = claims(self.packet, "KEEP_LOCAL")
        with self.assertRaises(wire.SnapshotWireError):
            multi.review_progress(claims=payload, **inputs())
        payload["Decisions"].append(dict(payload["Decisions"][0]))
        with self.assertRaises(wire.SnapshotWireError):
            multi.review_progress(claims=payload, **self.args)

    def test_incomplete_or_deferred_never_builds_candidate(self):
        start = multi.start_review(**self.args)
        deferred = self.complete(self.args, "DEFER")
        with patch.object(multi.candidate, "build_candidate_preview",
                          side_effect=AssertionError("unexpected build")):
            for state in (start, deferred):
                result = self.preview(state)
                self.assertEqual(result["Status"], "CLAIMS_INCOMPLETE")
                self.assertIsNone(result["Candidate"])

    def test_complete_candidate_summary_never_exposes_bytes_or_approval(self):
        state = self.complete(self.args)
        self.assertTrue(state["CandidatePreviewEligible"])
        result = self.preview(state)
        self.assertEqual(result["Status"], "CANDIDATE_PREVIEW_ONLY")
        self.assertEqual(set(result["Candidate"]), {"VersionId", "TreeBytesCount",
            "ClassBytesCount", "EqualsLocalVersion"})
        self.assertFalse(result["Candidate"]["EqualsLocalVersion"])
        for key in ("MergeAuthorized", "ReviewerAuthenticated", "RuntimeActivated", "FilesModified"):
            self.assertFalse(result[key])
        self.assertEqual(result, self.preview(state))

    def test_complete_choices_still_block_structural_failure(self):
        args = inputs(external=pair(t=tree(BASE_EDGE, ("Child", "Root", "", "contains", ""))))
        result = self.preview(self.complete(args), **args)
        self.assertEqual(result["Status"], "STRUCTURAL_REVIEW_BLOCKED")
        self.assertIsNone(result["Candidate"])

    def test_comment_guard_still_blocks_disabled_edit(self):
        disabled = ("#Root", "Dormant", "", "contains", "")
        original = pair(t=tree(BASE_EDGE, disabled))
        changed = pair(t=tree(BASE_EDGE, ("#Root", "Dormant", "", "contains", "edited")))
        args = inputs(base=original, local=original, external=changed)
        result = self.preview(self.complete(args), **args)
        self.assertEqual(result["Status"], "COMMENT_REVIEW_BLOCKED")
        self.assertIsNone(result["Candidate"])

    def test_detail_limits_apply_to_all_non_deferred_claims(self):
        for args in (inputs(external=pair(c=meta(("Child", "新", "X"*1100, "")))),
                     inputs(external=pair(t=tree(*([BASE_EDGE]*21)))),
                     inputs(external=pair(c=meta(BASE_META, ("X"*200, "新", "", ""))))):
            packet = decision.build_decision_packet(**args)
            for action in ("KEEP_LOCAL", "TAKE_EXTERNAL"):
                with self.subTest(action=action), self.assertRaises(wire.SnapshotWireError):
                    multi.review_progress(claims=claims(packet, action), **args)
            self.assertFalse(self.complete(args, "DEFER")["CandidatePreviewEligible"])

    def test_bulk_detail_validation_matches_individual_choices(self):
        for args in (self.args, inputs(external=pair(c=meta(("Child", "新", "X"*1100, ""))))):
            packet = decision.build_decision_packet(**args)
            for item in packet["Items"]:
                model = detail.inspect_review_item(packet_id=packet["PacketId"],
                    item_id=item["ItemId"], **args)
                for action in decision.ACTIONS:
                    payload = {"PacketId": packet["PacketId"], "Decisions": [
                        {"ItemId": item["ItemId"], "Action": action}]}
                    if action in model["AllowedActions"]:
                        multi.review_progress(claims=payload, **args)
                    else:
                        with self.assertRaises(wire.SnapshotWireError):
                            multi.review_progress(claims=payload, **args)

    def test_empty_packet_noop_is_not_authorization(self):
        args = inputs()
        state = multi.start_review(**args)
        result = self.preview(state, **args)
        self.assertEqual(result["Status"], "CANDIDATE_PREVIEW_ONLY")
        self.assertTrue(result["Candidate"]["EqualsLocalVersion"])
        self.assertFalse(result["MergeAuthorized"])


if __name__ == "__main__":
    unittest.main()
