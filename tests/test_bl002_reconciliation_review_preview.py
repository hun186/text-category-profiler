"""Synthetic review-queue tests; no real taxonomy or filesystem access."""
import unittest

from scripts import bl002_reconciliation_review_preview as review
from scripts import bl002_snapshot_wire_preview as wire
from tests.test_bl002_pair_difference_preview import tree, meta, BASE_EDGE, BASE_META
from tests.test_bl002_three_way_difference_preview import pair


def preview(base=None, local=None, external=None):
    b, l, e = (pair() if value is None else value
               for value in (base, local, external))
    return review.build_review_preview(
        base_tree=b[0], base_class=b[1], expected_base_id=b[2],
        local_tree=l[0], local_class=l[1], expected_local_id=l[2],
        external_tree=e[0], external_class=e[1], expected_external_id=e[2])


class ReviewPreviewTests(unittest.TestCase):
    def test_identical_no_approval(self):
        result = preview()
        self.assertFalse(result["CommonBaseEstablished"])
        self.assertFalse(result["MergeAuthorized"])
        self.assertFalse(result["CombinedGraphValidated"])
        self.assertFalse(result["FilesModified"])
        self.assertTrue(all(x["Count"] == 0 for x in result["MetadataQueues"].values()))

    def test_new_external_rows_only_review_candidates(self):
        e = pair(t=tree(BASE_EDGE, ("Child", "New", "", "contains", "")),
                 c=meta(BASE_META, ("New", "新", "", "")))
        result = preview(external=e)
        self.assertEqual(result["MetadataQueues"]["ADDITION_REVIEW"]["Sample"], ["New"])
        self.assertEqual(result["TreeEndpointQueues"]["ADDITION_REVIEW"]["Sample"], [("Child", "New")])
        self.assertFalse(result["MergeAuthorized"])

    def test_missing_and_modified_metadata_separate(self):
        b = pair(c=meta(BASE_META, ("Other", "他", "", "")))
        e = pair(c=meta(("Child", "新", "", "")))
        result = preview(base=b, local=b, external=e)["MetadataQueues"]
        self.assertEqual(result["MISSING_REVIEW"]["Sample"], ["Other"])
        self.assertEqual(result["MODIFICATION_REVIEW"]["Sample"], ["Child"])

    def test_divergence_precedes_missing(self):
        l = pair(c=meta(("Other", "他", "", "")))
        e = pair(c=meta(("Child", "新", "", "")))
        result = preview(local=l, external=e)["MetadataQueues"]
        self.assertEqual(result["DIVERGENCE_REVIEW"]["Sample"], ["Child"])
        self.assertEqual(result["MISSING_REVIEW"]["Count"], 0)

    def test_local_and_identical_changes_not_external_additions(self):
        l = pair(c=meta(BASE_META, ("New", "新", "", "")))
        self.assertEqual(preview(local=l)["MetadataQueues"]["LOCAL_ONLY_REVIEW"]["Sample"], ["New"])
        self.assertEqual(preview(local=l, external=l)["MetadataQueues"]["IDENTICAL_CHANGE_REVIEW"]["Sample"], ["New"])

    def test_casefold_rename_hint_never_authorized(self):
        e = pair(t=tree(("Root", "child", "", "contains", "")),
                 c=meta(("child", "子", "", "")))
        result = preview(external=e)
        self.assertEqual(result["ExternalMetadataRenameHints"]["OneToOneHints"]["Sample"], [("Child", "child")])
        self.assertEqual(result["ExternalGraphRenameHints"]["OneToOneHints"]["Sample"], [("Child", "child")])
        self.assertFalse(result["ExternalMetadataRenameHints"]["RenameAuthorized"])
        self.assertEqual(result["MetadataQueues"]["MISSING_REVIEW"]["Sample"], ["Child"])

    def test_unicode_casefold_and_ambiguity(self):
        b = pair(c=meta(("Straße", "甲", "", "")))
        e = pair(c=meta(("STRASSE", "乙", "", ""), ("strasse", "丙", "", "")))
        result = preview(base=b, local=b, external=e)["ExternalMetadataRenameHints"]
        self.assertEqual(result["OneToOneHints"]["Count"], 0)
        self.assertEqual(result["AmbiguousCasefoldGroups"]["Count"], 1)

    def test_new_edge_and_metadata_risks(self):
        e = pair(t=tree(BASE_EDGE, ("Child", "child", "", "contains", "")),
                 c=meta(BASE_META, ("Orphan", "孤", "", "")))
        risks = preview(external=e)["AdditionRiskDiagnostics"]
        self.assertEqual(risks["NewEndpointGroupsWithCaseCollision"]["Count"], 1)
        self.assertEqual(risks["NewEndpointGroupsMissingExternalMetadata"]["Count"], 1)
        self.assertEqual(risks["NewMetadataOutsideExternalGraph"]["Sample"], ["Orphan"])

    def test_both_missing_remains_review(self):
        e = pair(c=meta(("Other", "他", "", "")))
        self.assertEqual(preview(local=e, external=e)["MetadataQueues"]["MISSING_REVIEW"]["Sample"], ["Child"])

    def test_wrong_pin_and_invalid_rows_rejected(self):
        t, c, _ = pair()
        with self.assertRaises(wire.SnapshotWireError):
            preview(external=(t, c, "0" * 64))
        with self.assertRaises(wire.SnapshotWireError):
            preview(external=pair(c=meta(BASE_META, BASE_META)))


if __name__ == "__main__":
    unittest.main()
