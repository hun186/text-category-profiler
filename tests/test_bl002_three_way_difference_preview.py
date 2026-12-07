"""Synthetic-only three-way diagnostics with independent expected pins."""
import hashlib
import unittest

from scripts import bl002_snapshot_wire_preview as wire
from scripts import bl002_three_way_difference_preview as three
from tests.test_bl002_pair_difference_preview import tree, meta, BASE_EDGE, BASE_META


def pair(t=None, c=None):
    t = tree(BASE_EDGE) if t is None else t
    c = meta(BASE_META) if c is None else c
    sha = lambda raw: hashlib.sha256(raw).hexdigest()
    vid = sha(("ATEI_PAIR_BACKUP_V1\n" + sha(t) + "\n" + sha(c)).encode("ascii"))
    return t, c, vid


def compare(base=None, local=None, external=None):
    b, l, e = (pair() if value is None else value
               for value in (base, local, external))
    return three.compare_three_pairs(
        base_tree=b[0], base_class=b[1], expected_base_id=b[2],
        local_tree=l[0], local_class=l[1], expected_local_id=l[2],
        external_tree=e[0], external_class=e[1], expected_external_id=e[2])


class ThreeWayDifferenceTests(unittest.TestCase):
    def test_identical_content_does_not_prove_lineage(self):
        result = compare()
        self.assertTrue(result["ComparisonBaseIdentityVerified"])
        self.assertFalse(result["CommonBaseEstablished"])
        self.assertFalse(result["LineageVerified"])
        self.assertFalse(result["MergeAuthorized"])
        self.assertFalse(result["FilesModified"])
        self.assertEqual(result["DivergentKeyCount"], 0)

    def test_all_three_role_pins_required(self):
        t, c, v = pair()
        for role in ("base", "local", "external"):
            for invalid in ("0" * 64, None):
                args = {key: (t, c, v) for key in ("base", "local", "external")}
                args[role] = (t, c, invalid)
                with self.subTest(role=role, invalid=invalid), self.assertRaises(wire.SnapshotWireError):
                    compare(**args)

    def test_one_sided_and_identical_changes(self):
        l = pair(c=meta(BASE_META, ("Local", "本", "", "")))
        e = pair(c=meta(BASE_META, ("Remote", "外", "", "")))
        result = compare(local=l, external=e)["ClassTableLabels"]["States"]
        self.assertEqual(result["LOCAL_ONLY_CHANGE"]["Sample"], ["Local"])
        self.assertEqual(result["EXTERNAL_ONLY_CHANGE"]["Sample"], ["Remote"])
        result = compare(local=l, external=l)["ClassTableLabels"]["States"]
        self.assertEqual(result["BOTH_IDENTICAL_CHANGE"]["Sample"], ["Local"])

    def test_same_new_label_different_metadata(self):
        l = pair(c=meta(BASE_META, ("New", "甲", "", "")))
        e = pair(c=meta(BASE_META, ("New", "乙", "", "")))
        result = compare(local=l, external=e)
        self.assertEqual(result["DivergentKeyCount"], 1)
        self.assertEqual(result["ClassTableLabels"]["States"]["DIVERGENT_CHANGE"]["Sample"], ["New"])

    def test_disjoint_field_edits_still_diverge(self):
        l = pair(c=meta(("Child", "甲", "", "")))
        e = pair(c=meta(("Child", "子", "private explanation", "")))
        result = compare(local=l, external=e)
        self.assertEqual(result["DivergentKeyCount"], 1)
        self.assertNotIn("private explanation", str(result))

    def test_missing_versus_edited_metadata(self):
        l = pair(c=meta(("Other", "他", "", "")))
        e = pair(c=meta(("Child", "新", "", "")))
        result = compare(local=l, external=e)["ClassTableLabels"]
        self.assertEqual(result["MissingVersusChanged"]["Sample"], ["Child"])
        self.assertEqual(result["BaseKeysMissingLocal"]["Count"], 1)

    def test_both_missing_is_not_approved_deletion(self):
        change = pair(c=meta(("Other", "他", "", "")))
        result = compare(local=change, external=change)
        self.assertEqual(result["ClassTableLabels"]["BaseKeysMissingBoth"]["Sample"], ["Child"])
        self.assertFalse(result["MergeAuthorized"])

    def test_relation_edit_vs_attribute_edit_grouped_by_endpoints(self):
        l = pair(t=tree(("Root", "Child", "", "related", "")))
        e = pair(t=tree(("Root", "Child", "20261204", "contains", "private remark")))
        result = compare(local=l, external=e)
        self.assertEqual(result["TreeEndpointGroups"]["States"]["DIVERGENT_CHANGE"]["Sample"],
                         [("Root", "Child")])
        self.assertNotIn("private remark", str(result))

    def test_duplicate_occurrences_preserved(self):
        l = pair(t=tree(BASE_EDGE, BASE_EDGE))
        result = compare(local=l)
        self.assertEqual(result["TreeEndpointGroups"]["States"]["LOCAL_ONLY_CHANGE"]["Count"], 1)

    def test_invalid_csv_with_matching_pin_rejected(self):
        invalid = pair(c=meta(BASE_META, BASE_META))
        with self.assertRaises(wire.SnapshotWireError):
            compare(external=invalid)


if __name__ == "__main__":
    unittest.main()
