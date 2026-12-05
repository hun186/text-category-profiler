"""Automatic dual-table merge; synthetic committed exports, real local-pair regression."""
import unittest
from pathlib import Path
from dataclasses import FrozenInstanceError, replace
from unittest.mock import patch

from scripts import bl002_snapshot_wire_preview as wire
from scripts import bl002_comment_state_preview as comments
from tests.test_bl002_snapshot_wire_preview import fixture
from tests.test_bl002_pair_difference_preview import tree, meta, BASE_EDGE, BASE_META
from text_category_profiler.pipeline.taxonomy_merge import merge_taxonomy, merge_verified_taxonomy


def merge(local_tree, local_class, external_tree, external_class, **changes):
    payloads, sid, vid = fixture(tree=external_tree, meta=external_class)
    args = dict(local_tree=local_tree, local_class=local_class,
                external_payloads=payloads, expected_snapshot_id=sid,
                expected_version_id=vid)
    args.update(changes)
    return merge_taxonomy(**args)


class SmartMergeTests(unittest.TestCase):
    def setUp(self):
        self.t = tree(BASE_EDGE)
        self.c = meta(BASE_META)

    def test_identical_input_retains_original_bytes(self):
        result = merge(self.t, self.c, self.t, self.c)
        self.assertEqual((result.tree_bytes, result.class_bytes), (self.t, self.c))
        self.assertEqual((result.added_edges, result.added_labels), (0, 0))
        self.assertEqual(result.skipped_edge_conflicts, 0)

    def test_automatically_adds_new_edges_and_metadata_without_model(self):
        t = tree(BASE_EDGE, ("Child", "New", "", "contains", "new"))
        c = meta(BASE_META, ("New", "新", "description", ""))
        with patch("builtins.open", side_effect=AssertionError("no file access")):
            result = merge(self.t, self.c, t, c)
        self.assertEqual((result.added_edges, result.added_labels), (1, 1))
        self.assertTrue(result.tree_bytes.startswith(self.t))
        self.assertTrue(result.class_bytes.startswith(self.c))
        self.assertIn(("Child", "New"), comments.project_tree(result.tree_bytes)["active_keys"])
        self.assertEqual(result, merge(self.t, self.c, t, c))
        with self.assertRaises(FrozenInstanceError):
            result.tree_bytes = b"changed"

    def test_conflicts_preserve_local_without_manual_decisions(self):
        result = merge(self.t, self.c,
            tree(("Root", "Child", "", "other", "changed")),
            meta(("Child", "外部", "changed", "")))
        self.assertEqual(result.tree_bytes, self.t)
        self.assertEqual(result.class_bytes, self.c)
        self.assertEqual((result.skipped_edge_conflicts, result.skipped_label_conflicts), (1, 1))

    def test_disabled_local_target_stays_disabled(self):
        t = tree(BASE_EDGE, ("#Root", "Dormant", "", "contains", "disabled"))
        c = meta(BASE_META, ("Dormant", "停用", "", ""))
        result = merge(t, c, tree(BASE_EDGE, ("Root", "Dormant", "", "contains", "")), c)
        self.assertEqual(result.tree_bytes, t)
        self.assertNotIn(("Root", "Dormant"), comments.project_tree(result.tree_bytes)["active_keys"])

    def test_external_disabled_edges_are_not_activated(self):
        result = merge(self.t, self.c,
            tree(BASE_EDGE, ("#Root", "Dormant", "", "contains", "")),
            meta(BASE_META, ("Dormant", "停用", "", "")))
        self.assertEqual(result.tree_bytes, self.t)
        self.assertEqual(result.skipped_external_disabled, 1)
        self.assertEqual(result.added_labels, 1)

    def test_metadata_only_new_label_is_allowed(self):
        result = merge(self.t, self.c, self.t,
                       meta(BASE_META, ("Future", "未來", "", "")))
        self.assertEqual(result.added_labels, 1)
        self.assertEqual(result.tree_bytes, self.t)

    def test_missing_new_node_metadata_refused(self):
        with self.assertRaises(wire.SnapshotWireError):
            merge(self.t, self.c, tree(BASE_EDGE, ("Child", "New", "", "contains", "")), self.c)

    def test_new_edge_exact_duplicates_deduplicated(self):
        edge = ("Child", "New", "", "contains", "")
        result = merge(self.t, self.c, tree(BASE_EDGE, edge, edge),
                       meta(BASE_META, ("New", "新", "", "")))
        self.assertEqual(result.added_edges, 1)
        self.assertEqual(comments.project_tree(result.tree_bytes)["active_keys"][("Child", "New")], 1)

    def test_new_edge_conflicting_records_fail_closed(self):
        with self.assertRaises(wire.SnapshotWireError):
            merge(self.t, self.c, tree(BASE_EDGE, ("Child", "New", "", "contains", ""),
                ("Child", "New", "", "other", "")), meta(BASE_META, ("New", "新", "", "")))

    def test_mixed_case_alias_does_not_replace_existing_label(self):
        result = merge(self.t, self.c, tree(("root", "child", "", "contains", "")),
                       meta(("child", "外部", "", "")))
        self.assertEqual((result.tree_bytes, result.class_bytes), (self.t, self.c))

    def test_pins_and_committed_generation_required(self):
        for changes in ({"expected_snapshot_id": "0"*64},
                        {"expected_version_id": "0"*64}):
            with self.subTest(changes=changes), self.assertRaises(wire.SnapshotWireError):
                merge(self.t, self.c, self.t, self.c, **changes)
        files, sid, vid = fixture(tree=self.t, meta=self.c, Source="UNINITIALIZED_COMPATIBILITY_FALLBACK")
        with self.assertRaises(wire.SnapshotWireError):
            merge(self.t, self.c, self.t, self.c, external_payloads=files,
                  expected_snapshot_id=sid, expected_version_id=vid)

    def test_verified_reader_object_matches_wire_merge_and_rejects_changed_bytes(self):
        t = tree(BASE_EDGE, ("Child", "New", "", "contains", ""))
        c = meta(BASE_META, ("New", "新", "", ""))
        files, sid, vid = fixture(tree=t, meta=c)
        verified = wire.verify_wire_pair(files, expected_snapshot_id=sid,
                                         expected_version_id=vid)
        args = dict(local_tree=self.t, local_class=self.c,
                    external=verified, expected_snapshot_id=sid, expected_version_id=vid)
        self.assertEqual(merge_verified_taxonomy(**args), merge(self.t, self.c, t, c))
        for changes in ({"expected_snapshot_id": "0"*64},
                        {"expected_version_id": "0"*64},
                        {"external": replace(verified, tree_bytes=t+b"\n")},
                        {"external": object()}):
            with self.subTest(changes=changes), self.assertRaises(wire.SnapshotWireError):
                merge_verified_taxonomy(**dict(args, **changes))

    def test_combination_of_two_acyclic_graphs_can_create_cycle(self):
        t = tree(("Root", "Alpha", "", "contains", ""),
                 ("Alpha", "Beta", "", "contains", ""))
        c = meta(("Alpha", "甲", "", ""), ("Beta", "乙", "", ""))
        for relation in ("contains", "related"):
            with self.subTest(relation=relation), self.assertRaisesRegex(
                    wire.SnapshotWireError, "cyclic effective taxonomy graph"):
                merge(t, c, tree(("Beta", "Alpha", "", relation, "")), c)

    def test_disconnected_cycle_and_self_loop_rejected(self):
        c = meta(BASE_META, ("Alpha", "甲", "", ""), ("Beta", "乙", "", ""))
        for edges in (
            (("Alpha", "Beta", "", "contains", ""), ("Beta", "Alpha", "", "contains", "")),
            (("Alpha", "Alpha", "", "contains", ""),),
        ):
            with self.subTest(edges=edges), self.assertRaisesRegex(
                    wire.SnapshotWireError, "cyclic effective taxonomy graph"):
                merge(self.t, self.c, tree(*edges), c)

    def test_disabled_cycle_edge_does_not_activate(self):
        result = merge(self.t, self.c,
                       tree(("#Child", "Root", "", "contains", ""),), self.c)
        self.assertEqual(result.tree_bytes, self.t)
        self.assertEqual(result.skipped_external_disabled, 1)

    def test_diamond_multiple_parent_graph_remains_valid(self):
        t = tree(BASE_EDGE, ("Root", "Other", "", "contains", ""))
        c = meta(BASE_META, ("Other", "其他", "", ""), ("Leaf", "葉", "", ""))
        result = merge(t, c,
                       tree(("Child", "Leaf", "", "contains", ""),
                            ("Other", "Leaf", "", "contains", "")), c)
        self.assertEqual(result.added_edges, 2)

    def test_cycle_already_in_local_graph_fails_closed_without_rewrite(self):
        t = tree(BASE_EDGE, ("Child", "Root", "", "contains", ""))
        with self.assertRaisesRegex(wire.SnapshotWireError, "cyclic effective taxonomy graph"):
            merge(t, self.c, tree(BASE_EDGE), self.c)

    def test_repository_local_pair_accepts_addition_preserving_all_existing_bytes(self):
        source = Path(__file__).resolve().parents[1] / "ClassesTree" / "data"
        local_tree = (source / "TopicTree.csv").read_bytes()
        local_class = (source / "ClassTable.csv").read_bytes()
        before = comments.project_tree(local_tree)
        # Synthetic additions only. Never modify repository files or claim
        # the synthetic fixture represents a real Auto-Collector export.
        root = "Spacetime Singularity Of Tree"
        label = "Bl002 Synthetic Merge Regression Node"
        self.assertNotIn(label, {n for edge in before["active_keys"] for n in edge})
        external_tree = tree((root, label, "", "contains", ""))
        external_class = meta((label, "測試新增類別", "", ""))
        result = merge(local_tree, local_class, external_tree, external_class)
        self.assertEqual((result.added_edges, result.added_labels), (1, 1))
        self.assertTrue(result.tree_bytes.startswith(local_tree))
        self.assertTrue(result.class_bytes.startswith(local_class))
        after = comments.project_tree(result.tree_bytes)
        self.assertEqual(before["disabled"], after["disabled"])
        self.assertEqual(before["disabled_targets"], after["disabled_targets"])
        self.assertEqual(after["active_keys"] - before["active_keys"], {(root, label): 1})
        self.assertEqual(before["active_keys"] - after["active_keys"], {})
        self.assertEqual((source / "TopicTree.csv").read_bytes(), local_tree)
        self.assertEqual((source / "ClassTable.csv").read_bytes(), local_class)

    def test_appending_after_missing_newline_preserves_local_content(self):
        t, c = self.t.rstrip(b"\r\n"), self.c.rstrip(b"\r\n")
        result = merge(t, c, tree(BASE_EDGE, ("Child", "New", "", "contains", "")),
                       meta(BASE_META, ("New", "新", "", "")))
        self.assertTrue(result.tree_bytes.startswith(t + b"\n"))
        self.assertTrue(result.class_bytes.startswith(c + b"\n"))


if __name__ == "__main__":
    unittest.main()
