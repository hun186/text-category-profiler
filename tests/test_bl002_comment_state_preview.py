"""Synthetic-only comment-state and candidate guard regression checks."""
import unittest
from scripts import bl002_comment_state_preview as comments
from scripts import bl002_memory_candidate_preview as candidate
from scripts import bl002_review_decision_preview as decision
from scripts import bl002_snapshot_wire_preview as wire
from tests.test_bl002_pair_difference_preview import tree, meta, BASE_EDGE, BASE_META
from tests.test_bl002_three_way_difference_preview import pair
from tests.test_bl002_review_decision_preview import inputs, claims
from tests.test_bl002_memory_candidate_preview import run

DISABLED = ("#Root", "Dormant", "", "contains", "")
ACTIVE = ("Root", "Dormant", "", "contains", "")


class CommentStateTests(unittest.TestCase):
    def test_project_excludes_disabled_not_inline_after_endpoints(self):
        raw = tree(BASE_EDGE, DISABLED, ("Root", "Other", "date#remark", "", ""))
        p = comments.project_tree(raw)
        self.assertEqual(len(p["active"]), 2)
        self.assertEqual(p["disabled"], [DISABLED])
        self.assertEqual(p["disabled_targets"][("Root", "Dormant")], 1)
        self.assertTrue(p["sequence_matches"])

    def test_three_pins_and_activation_hint(self):
        b = pair(t=tree(BASE_EDGE, DISABLED))
        e = pair(t=tree(BASE_EDGE, ACTIVE))
        args = inputs(base=b, local=b, external=e)
        result = comments.compare_comment_states(**args)
        self.assertEqual(result["BaseToExternal"]["PossibleActivationTargets"]["Count"], 1)
        self.assertEqual(result["Base"]["DisabledRows"], 1)
        self.assertFalse(result["MergeAuthorized"])
        args["expected_external_id"] = "0"*64
        with self.assertRaises(wire.SnapshotWireError):
            comments.compare_comment_states(**args)

    def test_deactivation_hint(self):
        b = pair(t=tree(BASE_EDGE, ACTIVE))
        e = pair(t=tree(BASE_EDGE, DISABLED))
        result = comments.compare_comment_states(**inputs(base=b, local=b, external=e))
        self.assertEqual(result["LocalToExternal"]["PossibleDeactivationTargets"]["Count"], 1)

    def test_candidate_cannot_reactivate_even_if_disabled_row_retained(self):
        b = pair(t=tree(BASE_EDGE, DISABLED))
        e = pair(t=tree(BASE_EDGE, DISABLED, ACTIVE),
                 c=meta(BASE_META, ("Dormant", "停", "", "")))
        result = run(inputs(base=b, local=b, external=e))
        self.assertEqual(result["Status"], "COMMENT_REVIEW_BLOCKED")
        self.assertIsNone(result["Candidate"])
        self.assertEqual(result["CommentDiagnostics"]["Transitions"]["PossibleActivationTargets"]["Count"], 1)

    def test_new_disabled_row_needs_no_active_endpoint_metadata(self):
        e = pair(t=tree(BASE_EDGE, DISABLED))
        result = run(inputs(external=e))
        self.assertEqual(result["Status"], "CANDIDATE_PREVIEW_ONLY")
        self.assertEqual(result["CommentDiagnostics"]["Candidate"]["DisabledRows"], 1)
        self.assertEqual(result["StructuralDiagnostics"]["NewNodesWithoutMetadata"]["Count"], 0)

    def test_preserve_disabled_row_during_unrelated_addition(self):
        b = pair(t=tree(BASE_EDGE, DISABLED))
        e = pair(t=tree(BASE_EDGE, DISABLED, ("Child", "New", "", "contains", "")),
                 c=meta(BASE_META, ("New", "新", "", "")))
        result = run(inputs(base=b, local=b, external=e))
        self.assertEqual(result["Status"], "CANDIDATE_PREVIEW_ONLY")
        self.assertEqual(comments.project_tree(result["Candidate"]["TreeBytes"])["disabled"], [DISABLED])

    def test_disabled_edit_blocked(self):
        b = pair(t=tree(BASE_EDGE, DISABLED))
        e = pair(t=tree(BASE_EDGE, ("#Root", "Dormant", "", "contains", "changed")))
        result = run(inputs(base=b, local=b, external=e))
        self.assertEqual(result["Status"], "COMMENT_REVIEW_BLOCKED")

    def test_inline_suppressed_target_unknown_blocks_active_change(self):
        b = pair(t=tree(BASE_EDGE, ("Root", "Dormant#note", "", "contains", "")))
        e = pair(t=tree(BASE_EDGE, ("Root", "Dormant#note", "", "contains", ""), ACTIVE),
                 c=meta(BASE_META, ("Dormant", "停", "", "")))
        result = run(inputs(base=b, local=b, external=e))
        self.assertEqual(result["Status"], "COMMENT_REVIEW_BLOCKED")
        self.assertTrue(result["CommentDiagnostics"]["Transitions"]["ActiveChangesWithUnresolvedDisabledTargets"])

    def test_quoted_or_multiline_ambiguous_blocked_even_on_noop(self):
        for row in (("Root", "Child, Extra", "", "contains", ""),
                    ("#Root", "Dormant", "", "contains", "line1\nFake,Edge,Date")):
            with self.subTest(row=row):
                p = pair(t=tree(BASE_EDGE, row))
                result = run(inputs(base=p, local=p, external=p))
                self.assertEqual(result["Status"], "COMMENT_REVIEW_BLOCKED")
                self.assertIsNone(result["Candidate"])

    def test_disabled_cycle_not_active_structure(self):
        e = pair(t=tree(BASE_EDGE, ("#Child", "Root", "", "contains", "")))
        result = run(inputs(external=e))
        self.assertEqual(result["Status"], "CANDIDATE_PREVIEW_ONLY")
        self.assertEqual(result["StructuralDiagnostics"]["CandidateHierarchyCycleOrBlockedResidualNodes"], 0)

    def test_active_cycle_still_blocked(self):
        e = pair(t=tree(BASE_EDGE, DISABLED, ("Child", "Root", "", "contains", "")))
        result = run(inputs(external=e))
        self.assertEqual(result["Status"], "STRUCTURAL_REVIEW_BLOCKED")

    def test_noop_retains_raw_comment_bytes(self):
        b = pair(t=tree(BASE_EDGE, DISABLED))
        result = run(inputs(base=b, local=b, external=b))
        self.assertEqual(result["Candidate"]["TreeBytes"], b[0])
        self.assertFalse(result["CommentDiagnostics"]["CommentActivationAuthorized"])


if __name__ == "__main__":
    unittest.main()
