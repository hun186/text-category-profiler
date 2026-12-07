"""Integrated Smart Merge startup regression with real reader/merge/legacy loaders.

Synthetic committed exports and private run directories only; no production
producer, model, WorkPool or deployment acceptance is claimed.
"""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from BertScript.class_table_metadata import load_class_table
from scripts import bl002_snapshot_wire_preview as wire
from scripts.bl002_snapshot_directory_preview import SnapshotDirectoryError
from tests.test_bl002_snapshot_wire_preview import fixture
from tests.test_bl002_pair_difference_preview import tree, meta
from tests.test_bl002_legacy_tree_parser_preview import load_definitions
from text_category_profiler.pipeline.configuration import (
    PipelinePlan, prepare_startup_taxonomy, prepared_taxonomy_paths,
    load_prepared_taxonomy,
)
from text_category_profiler.pipeline.commands import (
    dataset_command, classifier_command, combine_command, visualization_command,
)


class CombinedStartupAcceptance(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.parent = Path(self.temp.name).resolve()
        self.local = Path(__file__).resolve().parents[1] / "ClassesTree" / "data"
        self.runs = self.parent / "run data"
        self.runs.mkdir()
        self.export = self.parent / "export"
        self.export.mkdir()
        self.root = "Spacetime Singularity Of Tree"
        self.first = "Bl002 Synthetic First Run Node"
        self.second = "Bl002 Synthetic Next Run Node"

    def export_pair(self, label):
        files, sid, vid = fixture(
            tree=tree((self.root, label, "", "contains", "")),
            meta=meta((label, "新增測試類別", "", "")))
        for name, raw in files.items():
            (self.export / name).write_bytes(raw)
        return PipelinePlan(argparse.Namespace(
            PreparedTaxonomy=False, TaxonomyLoadMode="SmartMerge",
            AutoCollectorSnapshotDir=str(self.export),
            AutoCollectorSnapshotId=sid, AutoCollectorVersionId=vid,
            TopicTreeDir=str(self.local),
            TopicTreeFiles="TopicTree.csv,TopicTree_AK4.csv"),
            (), (), "test", False, False)

    def consume(self, plan):
        return load_prepared_taxonomy(plan.args, tree_loader=load_definitions(),
                                      class_loader=load_class_table)

    def test_actual_acquisition_merge_publish_and_consumption(self):
        before = {p: p.read_bytes() for p in (
            self.local / "TopicTree.csv", self.local / "ClassTable.csv",
            self.local / "TopicTree_AK4.csv")}
        plan = self.export_pair(self.first)
        prepared = prepare_startup_taxonomy(plan, run_parent=self.runs)
        paths, metadata = prepared_taxonomy_paths(prepared.args)
        self.assertTrue(Path(paths[0]).read_bytes().startswith(before[self.local / "TopicTree.csv"]))
        self.assertTrue(Path(metadata).read_bytes().startswith(before[self.local / "ClassTable.csv"]))
        self.assertEqual(Path(paths[1]).read_bytes(), before[self.local / "TopicTree_AK4.csv"])
        graph, table = self.consume(prepared)
        self.assertIn([self.root, self.first], graph)
        self.assertEqual(table[self.first]["CT"], "新增測試類別")
        self.assertNotIn(self.second, table)
        # All four real command constructors forward exactly the prepared
        # directory, never external selection parameters.
        for factory in (dataset_command, classifier_command, combine_command, visualization_command):
            argv = factory(prepared.args).invocation(prepared.args)
            self.assertIn("--TopicTreeDir=" + prepared.args.TopicTreeDir, argv)
            self.assertIn("--PreparedTaxonomy=True", argv)
            self.assertFalse(any(x.startswith("--AutoCollector") for x in argv))
        # Replacing the synthetic export after startup cannot change the first
        # run; a subsequent invocation with new explicit pins sees the update.
        new_plan = self.export_pair(self.second)
        self.assertEqual(self.consume(prepared), (graph, table))
        with self.assertRaises((wire.SnapshotWireError, SnapshotDirectoryError)):
            prepare_startup_taxonomy(plan, run_parent=self.runs)
        next_run = prepare_startup_taxonomy(new_plan, run_parent=self.runs)
        self.assertNotEqual(prepared.args.TopicTreeDir, next_run.args.TopicTreeDir)
        next_graph, next_table = self.consume(next_run)
        self.assertIn([self.root, self.second], next_graph)
        self.assertNotIn(self.first, next_table)
        self.assertEqual({p:p.read_bytes() for p in before}, before)

    def test_actual_root_prepares_once_before_four_stage_dispatch(self):
        from tests.test_tcf_main_characterization import load_main, default_args
        initial = self.export_pair(self.first)
        args = default_args(**vars(initial.args),
                            _dataset_dir=str(self.parent),
                            _output_dir=str(self.parent))
        plan = PipelinePlan(args, (), (), "test", False, False)
        trace = []
        module = load_main(args=args, trace=trace)
        module.planArguments = lambda argv: plan
        module.sanitize_windows_dot_path = lambda: 0
        module.preflight_windows_dll_path = lambda: None
        module.BackupAndClean = lambda args: None
        prepared = []
        activated = []

        def prepare(actual_plan):
            self.assertIs(actual_plan, plan)
            result = prepare_startup_taxonomy(actual_plan, run_parent=self.runs)
            prepared.append(result)
            return result

        def activate(actual_plan):
            self.assertEqual(prepared, [actual_plan])
            graph, table = self.consume(actual_plan)
            self.assertIn([self.root, self.first], graph)
            self.assertIn(self.first, table)
            activated.append(actual_plan)
            return actual_plan.args

        # Real root orchestration and real preparation, with heavyweight
        # child processes intercepted by the existing characterization fixture.
        module.prepare_startup_taxonomy = prepare
        module.activateArguments = activate
        self.assertEqual(module.main([]), 0)
        self.assertEqual(len(prepared), 1)
        self.assertEqual(activated, prepared)
        self.assertEqual(len(list(self.runs.iterdir())), 1)
        commands = [entry for entry in trace if entry[0] == "command"]
        self.assertEqual(len(commands), 4)
        for command, script in zip(commands, ("DataConverter.py", "RunClassfier.py",
                                              "CombineTestResult.py", "Test_result_Vis.py")):
            _, argv, shell, check = command
            self.assertTrue(argv[1].endswith(script))
            self.assertFalse(shell)
            self.assertFalse(check)
            self.assertIn("--TopicTreeDir=" + prepared[0].args.TopicTreeDir, argv)
            self.assertIn("--PreparedTaxonomy=True", argv)
            self.assertFalse(any(x.startswith("--AutoCollector") for x in argv))
        self.assertFalse(args.PreparedTaxonomy)

    def test_cross_tree_cycle_stops_before_publication(self):
        # Each selected input is acyclic alone, but the primary and supplemental
        # tree plus new external edge form a cycle in the real runtime graph.
        self.local = self.parent / "local"
        self.local.mkdir()
        (self.local / "TopicTree.csv").write_bytes(
            tree((self.root, "Alpha", "", "contains", "")))
        (self.local / "ClassTable.csv").write_bytes(
            meta(("Alpha", "甲", "", ""), ("Beta", "乙", "", "")))
        (self.local / "TopicTree_AK4.csv").write_bytes(
            tree(("Beta", self.root, "", "related", "")))
        files, sid, vid = fixture(
            tree=tree(("Alpha", "Beta", "", "contains", "")),
            meta=meta(("Beta", "乙", "", "")))
        for name, raw in files.items():
            (self.export / name).write_bytes(raw)
        plan = PipelinePlan(argparse.Namespace(
            PreparedTaxonomy=False, TaxonomyLoadMode="SmartMerge",
            AutoCollectorSnapshotDir=str(self.export),
            AutoCollectorSnapshotId=sid, AutoCollectorVersionId=vid,
            TopicTreeDir=str(self.local),
            TopicTreeFiles="TopicTree.csv,TopicTree_AK4.csv"),
            (), (), "test", False, False)
        with self.assertRaisesRegex(wire.SnapshotWireError, "cyclic effective taxonomy graph"):
            prepare_startup_taxonomy(plan, run_parent=self.runs)
        self.assertEqual(list(self.runs.iterdir()), [])

    def test_tampered_export_stops_before_publication(self):
        plan = self.export_pair(self.first)
        target = self.export / wire.CLASS_NAME
        target.write_bytes(target.read_bytes() + b"bad")
        with self.assertRaises((wire.SnapshotWireError, SnapshotDirectoryError)):
            prepare_startup_taxonomy(plan, run_parent=self.runs)
        self.assertEqual(list(self.runs.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
