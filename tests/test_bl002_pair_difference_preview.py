"""Synthetic two-way taxonomy comparison tests, never real data."""
import csv
import io
import unittest
from unittest.mock import patch

from scripts import bl002_pair_difference_preview as diff
from scripts import bl002_snapshot_wire_preview as wire


def encode(header, rows, newline="\n"):
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator=newline)
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue().encode("utf-8-sig")


def tree(*rows, newline="\n"):
    return encode(wire.TREE_HEADERS, rows, newline)


def meta(*rows, newline="\n"):
    return encode(wire.CLASS_HEADERS, rows, newline)


BASE_EDGE = ("Root", "Child", "", "contains", "")
BASE_META = ("Child", "子", "", "")


def compare(lt=None, lc=None, et=None, ec=None):
    return diff.compare_pair_bytes(
        local_tree=tree(BASE_EDGE) if lt is None else lt,
        local_class=meta(BASE_META) if lc is None else lc,
        external_tree=tree(BASE_EDGE) if et is None else et,
        external_class=meta(BASE_META) if ec is None else ec)


class PairDifferenceTests(unittest.TestCase):
    def test_identical_observations_do_not_establish_lineage(self):
        result = compare()
        self.assertTrue(result["ExactBytesEqual"])
        self.assertFalse(result["CommonBaseEstablished"])
        self.assertFalse(result["MergeAuthorized"])
        self.assertFalse(result["FilesModified"])
        self.assertEqual(result["Tree"]["LocalOnlyRowOccurrences"], 0)
        self.assertEqual(result["ClassTable"]["ChangedLabelCount"], 0)

    def test_new_and_missing_rows_are_directional_not_operations(self):
        result = compare(et=tree(("Root", "Other", "", "contains", "")),
                         ec=meta(("Other", "他", "", "")))
        self.assertEqual(result["Tree"]["LocalOnlyRowOccurrences"], 1)
        self.assertEqual(result["Tree"]["ExternalOnlyRowOccurrences"], 1)
        self.assertEqual(result["ClassTable"]["LocalOnlyLabels"]["Sample"], ["Child"])
        self.assertEqual(result["ClassTable"]["ExternalOnlyLabels"]["Sample"], ["Other"])
        self.assertFalse(result["MergeAuthorized"])

    def test_duplicate_multiplicity_and_remark_change_are_preserved(self):
        result = compare(lt=tree(BASE_EDGE, BASE_EDGE),
                         et=tree(("Root", "Child", "", "contains", "private remark")))
        self.assertEqual(result["Tree"]["LocalOnlyRowOccurrences"], 2)
        self.assertEqual(result["Tree"]["ExternalOnlyRowOccurrences"], 1)
        self.assertEqual(result["Tree"]["SharedEdgeKeysWithDifferentMultiplicity"]["Count"], 1)
        self.assertEqual(result["Tree"]["SharedEdgeKeysWithDifferentRows"]["Count"], 1)
        self.assertEqual(result["LocalDiagnostics"]["ExactDuplicateTreeRows"], 1)
        self.assertNotIn("private remark", str(result))

    def test_same_edge_multiplicity_but_changed_attributes(self):
        result = compare(et=tree(("Root", "Child", "20261204", "contains", "changed")))
        self.assertEqual(result["Tree"]["SharedEdgeKeysWithDifferentRows"]["Count"], 1)
        self.assertEqual(result["Tree"]["SharedEdgeKeysWithDifferentMultiplicity"]["Count"], 0)

    def test_metadata_fields_without_value_disclosure(self):
        result = compare(ec=meta(("Child", "新", "private explanation", "private note")))
        self.assertEqual(result["ClassTable"]["ChangedLabelCount"], 1)
        self.assertEqual(result["ClassTable"]["ChangedFieldCounts"],
                         {"CT": 1, "Explanation": 1, "Notes": 1})
        self.assertNotIn("private explanation", str(result))
        self.assertNotIn("private note", str(result))

    def test_case_variants_and_graph_metadata_gaps(self):
        result = compare(et=tree(("Root", "child", "", "contains", "")),
                         ec=meta(("Child", "子", "", ""), ("Orphan", "孤", "", "")))
        self.assertEqual(result["CrossPairCaseCollisionGroups"]["Sample"], [("Child", "child")])
        self.assertEqual(result["ExternalDiagnostics"]["NodesWithoutMetadata"]["Sample"], ["Root", "child"])
        self.assertEqual(result["ExternalDiagnostics"]["MetadataOutsideGraph"]["Sample"], ["Child", "Orphan"])

    def test_hierarchy_cycle_residual_not_all_relations(self):
        result = compare(et=tree(("A", "B", "", "", ""), ("B", "A", "", "contains", ""),
                                 ("B", "C", "", "contains", ""),
                                 ("D", "D", "", "related", "")))
        self.assertEqual(result["ExternalDiagnostics"]["HierarchyCycleOrBlockedResidualNodes"], 3)

    def test_same_rows_different_line_endings(self):
        result = compare(et=tree(BASE_EDGE, newline="\r\n"),
                         ec=meta(BASE_META, newline="\r\n"))
        self.assertFalse(result["ExactBytesEqual"])
        self.assertEqual(result["Tree"]["ExternalOnlyRowOccurrences"], 0)
        self.assertEqual(result["ClassTable"]["ChangedLabelCount"], 0)

    def test_long_label_sample_is_bounded_and_marked(self):
        label = "A" * 200
        result = compare(ec=meta((label, "長", "", "")))
        sample = result["ClassTable"]["ExternalOnlyLabels"]
        self.assertEqual(sample["Count"], 1)
        self.assertTrue(sample["Truncated"])
        self.assertEqual(len(sample["Sample"][0]), diff.SAMPLE_TEXT_LIMIT + 1)

    def test_invalid_payload_and_sample_bound(self):
        with self.assertRaises(wire.SnapshotWireError):
            compare(ec=bytearray(meta(BASE_META)))
        with self.assertRaises(wire.SnapshotWireError):
            compare(ec=meta(BASE_META, BASE_META))
        with patch.object(diff, "SAMPLE_LIMIT", 1):
            result = compare(ec=meta(("B", "乙", "", ""), ("A", "甲", "", "")))
            self.assertEqual(result["ClassTable"]["ExternalOnlyLabels"],
                             {"Count": 2, "Sample": ["A"], "Truncated": True})


if __name__ == "__main__":
    unittest.main()
