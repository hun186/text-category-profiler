"""Synthetic candidate construction, never production data or IO."""
import unittest
from unittest.mock import patch
from scripts import bl002_memory_candidate_preview as candidate
from scripts import bl002_review_decision_preview as decision
from scripts import bl002_pair_difference_preview as diff
from scripts import bl002_snapshot_wire_preview as wire
from tests.test_bl002_pair_difference_preview import tree, meta, BASE_EDGE, BASE_META
from tests.test_bl002_three_way_difference_preview import pair
from tests.test_bl002_review_decision_preview import inputs, claims


def run(args, action="TAKE_EXTERNAL"):
    packet = decision.build_decision_packet(**args)
    c = claims(packet, action)
    return candidate.build_candidate_preview(claims=c, **args)


ROOT = ("Root", "根", "", "")


class CandidateTests(unittest.TestCase):
    def test_noop_preserves_exact_bytes_and_no_authorization(self):
        args = inputs()
        result = run(args)
        self.assertEqual(result["Status"], "CANDIDATE_PREVIEW_ONLY")
        self.assertEqual(result["Candidate"]["TreeBytes"], args["local_tree"])
        self.assertEqual(result["Candidate"]["ClassBytes"], args["local_class"])
        self.assertEqual(result["Candidate"]["VersionId"], args["expected_local_id"])
        for key in ("MergeAuthorized", "ReviewerAuthenticated", "RuntimeActivated", "FilesModified"):
            self.assertFalse(result[key])

    def test_explicit_additions_and_deterministic_identity(self):
        args = inputs(external=pair(
            t=tree(BASE_EDGE, ("Child", "New", "", "contains", "")),
            c=meta(BASE_META, ("New", "新", "", ""))))
        result = run(args)
        self.assertEqual(result, run(args))
        self.assertEqual(result["Status"], "CANDIDATE_PREVIEW_ONLY")
        self.assertEqual(diff._rows(result["Candidate"]["ClassBytes"], wire.CLASS_HEADERS, metadata=True),
                         [BASE_META, ("New", "新", "", "")])

    def test_reject_addition_keeps_original_bytes(self):
        args = inputs(external=pair(c=meta(BASE_META, ("New", "新", "", ""))))
        self.assertEqual(run(args, "KEEP_LOCAL")["Candidate"]["ClassBytes"], args["local_class"])

    def test_missing_or_deferred_claims_no_candidate(self):
        args = inputs(external=pair(c=meta(BASE_META, ("New", "新", "", ""))))
        self.assertIsNone(run(args, "DEFER")["Candidate"])
        packet = decision.build_decision_packet(**args)
        self.assertIsNone(candidate.build_candidate_preview(
            claims={"PacketId": packet["PacketId"], "Decisions": []}, **args)["Candidate"])

    def test_stale_claims_rejected(self):
        args = inputs()
        stale = claims(decision.build_decision_packet(**args))
        with self.assertRaises(wire.SnapshotWireError):
            candidate.build_candidate_preview(claims=stale,
                **inputs(external=pair(c=meta(("Child", "改", "", "")))))

    def test_existing_key_whole_group_replacement(self):
        args = inputs(external=pair(t=tree(("Root", "Child", "20261204", "contains", "remark"))))
        result = run(args)
        self.assertEqual(result["Status"], "CANDIDATE_PREVIEW_ONLY")
        self.assertEqual(diff._rows(result["Candidate"]["TreeBytes"], wire.TREE_HEADERS, metadata=False),
                         [("Root", "Child", "20261204", "contains", "remark")])

    def test_missing_external_key_cannot_delete(self):
        args = inputs(external=pair(c=meta(("Other", "他", "", ""))))
        with self.assertRaises(wire.SnapshotWireError):
            run(args)

    def test_combined_cycle_blocked(self):
        args = inputs(external=pair(t=tree(BASE_EDGE, ("Child", "Root", "", "contains", ""))))
        result = run(args)
        self.assertEqual(result["Status"], "STRUCTURAL_REVIEW_BLOCKED")
        self.assertIsNone(result["Candidate"])
        self.assertGreater(result["StructuralDiagnostics"]["HierarchyChangedWithCycleResidual"], 0)

    def test_new_metadata_gap_and_orphan_blocked(self):
        args = inputs(external=pair(t=tree(BASE_EDGE, ("Child", "New", "", "contains", "")),
                                    c=meta(BASE_META, ("Orphan", "孤", "", ""))))
        result = run(args)
        self.assertIsNone(result["Candidate"])
        self.assertEqual(result["StructuralDiagnostics"]["NewNodesWithoutMetadata"]["Count"], 1)
        self.assertEqual(result["StructuralDiagnostics"]["NewMetadataOutsideGraph"]["Count"], 1)

    def test_new_case_collision_blocked(self):
        args = inputs(external=pair(t=tree(BASE_EDGE, ("Root", "child", "", "contains", "")),
                                    c=meta(BASE_META, ("child", "子", "", ""))))
        result = run(args)
        self.assertIsNone(result["Candidate"])
        self.assertEqual(result["StructuralDiagnostics"]["NewOrChangedCaseCollisionGroups"]["Count"], 1)

    def test_new_duplicate_and_multiple_relations_blocked(self):
        for edges in ((BASE_EDGE, BASE_EDGE),
                      (BASE_EDGE, ("Root", "Child", "", "related", ""))):
            with self.subTest(edges=edges):
                self.assertIsNone(run(inputs(external=pair(t=tree(*edges))))["Candidate"])

    def test_historical_duplicate_and_gap_preserved(self):
        p = pair(t=tree(BASE_EDGE, BASE_EDGE))
        result = run(inputs(base=p, local=p, external=p))
        self.assertEqual(result["Status"], "CANDIDATE_PREVIEW_ONLY")
        self.assertEqual(result["Candidate"]["TreeBytes"], p[0])
        self.assertFalse(result["HistoricalAnomaliesAccepted"])

    def test_candidate_budget(self):
        with patch.object(wire, "MAX_ROWS", 1):
            with self.assertRaises(wire.SnapshotWireError):
                candidate._encode([BASE_META, ROOT], [BASE_META], b"original",
                                  wire.CLASS_HEADERS, metadata=True)


if __name__ == "__main__":
    unittest.main()
