"""Characterization against actual legacy definitions, private fixtures only."""
import ast
import hashlib
import os
from pathlib import Path
import re
import tempfile
import unittest
import warnings

from scripts import bl002_legacy_tree_parser_preview as preview
from scripts import bl002_snapshot_wire_preview as wire
from tests.test_bl002_pair_difference_preview import tree, BASE_EDGE


def load_definitions():
    # Compile the actual definitions without importing pandas, SQL, model,
    # or workspace modules. Restrict file lookup to the supplied fixture.
    env = {"os": os, "re": re}
    def forbidden(**kwargs):
        raise AssertionError("legacy fallback must not be called")
    env["GetTreeFilePath"] = forbidden
    for path, name in (
        ("text_category_profiler/core/utilities.py", "CapWords"),
        ("ClassesTree/Label_utils.py", "LabelNormalizer"),
        ("ClassesTree/ClassesTree_utils.py", "LoadTree"),
    ):
        source = ast.parse(Path(path).read_text(encoding="utf-8"))
        nodes = [n for n in source.body
                 if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name == name]
        if len(nodes) != 1:
            raise AssertionError("legacy definition changed")
        exec(compile(ast.Module(body=nodes, type_ignores=[]), path, "exec"), env)
    return env["LoadTree"]


def inspect(raw, **kwargs):
    return preview.inspect_tree_parser_parity(
        raw, expected_sha256=hashlib.sha256(raw).hexdigest(), **kwargs)


class LegacyParserPreviewTests(unittest.TestCase):
    def test_legacy_normalizer_warning_free_preserves_existing_semantics(self):
        load = load_definitions()
        normalizer = load.__globals__["LabelNormalizer"]
        with warnings.catch_warnings():
            warnings.simplefilter("error", DeprecationWarning)
            self.assertEqual(
                normalizer.proc(["climate and resource security", "", "AK4", "a_b"],
                                UniqueSorted=False),
                ["Climate And Resource Security", "", "AK4", "A_b"])
            self.assertEqual(normalizer.proc(["x", "x", ""], UniqueSorted=True),
                             ["", "X"])
            self.assertEqual(normalizer.proc(["a-b", "a_b"], UniqueSorted=False,
                                             OnlyLettersDigits=True),
                             ["Ab", "Ab"])

    def test_actual_legacy_projection_equivalence(self):
        load = load_definitions()
        fixtures = [
            tree(BASE_EDGE),
            tree(("parent and child", "node_name", "", "contains", "")),
            tree(("Root", "Child, Extra", "", "contains", "")),
            tree(("Root", "Child#Tag", "", "contains", "")),
            tree(("Root", "Child", "", "contains", "line1\nFake,Edge,Date")),
            tree(("Root", "Child", "", "related", ""), BASE_EDGE),
            tree(("a-b", "a_b", "", "contains", "")),
            tree(("Root", "Child", "", "contains", "")).replace(b"\n", b"\r\n"),
        ]
        with tempfile.TemporaryDirectory() as parent:
            path = Path(parent) / "fixture.csv"
            for raw in fixtures:
                path.write_bytes(raw)
                for mode in (False, True):
                    with self.subTest(raw=raw, mode=mode):
                        actual = [tuple(x) for x in load(str(path), OnlyLettersDigitsLabels=mode)]
                        self.assertEqual(preview._legacy_edges(raw, mode), actual)

    def test_tracked_primary_and_ak4_parser_characterization(self):
        # Checked-in fixtures only. Neither production WorkPool nor external
        # snapshot paths are accepted. Report counts, never actual labels.
        load = load_definitions()
        for name in ("TopicTree.csv", "TopicTree_AK4.csv"):
            path = Path("ClassesTree/data") / name
            raw = path.read_bytes()
            report = inspect(raw)
            actual = [tuple(x) for x in load(str(path))]
            self.assertEqual(preview._legacy_edges(raw, False), actual)
            self.assertEqual(report["LegacyEdges"], len(actual))
            self.assertFalse(report["RuntimeActivated"])
            fields = ("TreeSha256", "StrictCsvRows", "LegacyEdges",
                      "ExactEndpointSequenceMatches", "NormalizedEndpointSequenceMatches",
                      "StrictNormalizedOnlyOccurrences", "LegacyOnlyOccurrences",
                      "CommentSuppressedRows", "ActiveStrictCsvRows",
                      "ActiveNormalizedEndpointSequenceMatches",
                      "ActiveStrictNormalizedOnlyOccurrences", "ActiveLegacyOnlyOccurrences",
                      "NormalizationCollisionGroups", "StrictNonHierarchyRows",
                      "LegacyBlankEndpointEdges", "Status")
            print("TRACKED_TREE_PARSER_PREVIEW", name,
                  {key: report[key] for key in fields})

    def test_simple_edges_match_but_not_runtime_approval(self):
        report = inspect(tree(BASE_EDGE))
        self.assertEqual(report["Status"], "ENDPOINTS_MATCH_ONLY")
        self.assertTrue(report["ExactEndpointSequenceMatches"])
        self.assertFalse(report["DownstreamGraphParityVerified"])
        self.assertFalse(report["MergeAuthorized"])

    def test_quoted_comma_changes_endpoints(self):
        report = inspect(tree(("Root", "Child, Extra", "", "contains", "")))
        self.assertFalse(report["NormalizedEndpointSequenceMatches"])
        self.assertEqual(report["StrictNormalizedOnlyOccurrences"], 1)
        self.assertEqual(report["LegacyOnlyOccurrences"], 1)

    def test_hash_in_label_truncates_legacy_row(self):
        report = inspect(tree(("Root", "Child#Tag", "", "contains", "")))
        self.assertEqual(report["LegacyEdges"], 0)
        self.assertFalse(report["NormalizedEndpointMultisetMatches"])
        self.assertEqual(report["CommentSuppressedRows"], 1)
        self.assertEqual(report["ActiveStrictNormalizedOnlyOccurrences"], 0)

    def test_commented_rows_are_not_active_missing_edges(self):
        raw = tree(BASE_EDGE, ("#Root", "Disabled", "", "contains", ""),
                   ("  #Root", "Disabled2", "", "related", ""))
        report = inspect(raw)
        self.assertEqual(report["StrictCsvRows"], 3)
        self.assertEqual(report["CommentSuppressedRows"], 2)
        self.assertEqual(report["ActiveStrictCsvRows"], 1)
        self.assertTrue(report["ActiveExactEndpointSequenceMatches"])
        self.assertEqual(report["ActiveStrictNonHierarchyRows"], 0)
        self.assertEqual(report["Status"], "ENDPOINTS_MATCH_ONLY")

    def test_inline_comment_after_endpoints_does_not_disable_edge(self):
        raw = tree(("Root", "Child", "date#comment", "contains", ""),
                   ("Root", "Other", "", "contains", "#remark"))
        report = inspect(raw)
        self.assertEqual(report["CommentSuppressedRows"], 0)
        self.assertEqual(report["ActiveStrictCsvRows"], 2)
        self.assertTrue(report["ActiveExactEndpointSequenceMatches"])

    def test_quoted_or_multiline_hash_does_not_excuse_other_parser_difference(self):
        for row in (("Root", "Child,#Tag", "", "contains", ""),
                    ("#Root", "Child", "", "contains", "line1\nFake,Edge,Date")):
            with self.subTest(row=row):
                report = inspect(tree(row))
                self.assertEqual(report["CommentSuppressedRows"], 0)
                self.assertEqual(report["Status"], "PARSER_OR_IDENTITY_REVIEW_REQUIRED")

    def test_multiline_remarks_can_create_legacy_edge(self):
        report = inspect(tree(("Root", "Child", "", "contains", "line1\nFake,Edge,Date")))
        self.assertEqual(report["LegacyEdges"], 2)
        self.assertEqual(report["LegacyOnlyOccurrences"], 1)

    def test_case_normalization_collision_is_not_exact_parity(self):
        report = inspect(tree(BASE_EDGE, ("Root", "child", "", "contains", "")))
        self.assertTrue(report["NormalizedEndpointSequenceMatches"])
        self.assertFalse(report["ExactEndpointSequenceMatches"])
        self.assertEqual(report["NormalizationCollisionGroups"], 1)
        self.assertEqual(report["LegacyDuplicateOccurrences"], 1)

    def test_nonhierarchy_is_review_even_when_endpoints_equal(self):
        report = inspect(tree(("Root", "Child", "", "related", "")))
        self.assertTrue(report["ExactEndpointSequenceMatches"])
        self.assertEqual(report["StrictNonHierarchyRows"], 1)
        self.assertEqual(report["Status"], "PARSER_OR_IDENTITY_REVIEW_REQUIRED")

    def test_only_letters_digits_mode_collision(self):
        report = inspect(tree(("Root", "A-B", "", "contains", ""),
                              ("Root", "A_B", "", "contains", "")),
                         only_letters_digits=True)
        self.assertEqual(report["NormalizationCollisionGroups"], 1)
        self.assertFalse(report["ExactEndpointSequenceMatches"])

    def test_blank_normalized_endpoint_is_review(self):
        report = inspect(tree(("Root", "---", "", "contains", "")),
                         only_letters_digits=True)
        self.assertEqual(report["LegacyBlankEndpointEdges"], 1)

    def test_invalid_csv_and_wrong_pin_fail_closed(self):
        for raw in (b"not csv", tree(BASE_EDGE) + b"bad\n"):
            with self.subTest(raw=raw), self.assertRaises(wire.SnapshotWireError):
                inspect(raw)
        with self.assertRaises(wire.SnapshotWireError):
            preview.inspect_tree_parser_parity(tree(BASE_EDGE), expected_sha256="0"*64)


if __name__ == "__main__":
    unittest.main()
