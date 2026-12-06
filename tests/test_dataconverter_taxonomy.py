import ast
import os
import shutil
from tempfile import TemporaryDirectory
from unittest.mock import Mock
import unittest
from pathlib import Path
from types import SimpleNamespace

from DatasetConverter.taxonomy import load_taxonomy, preflight_prepared_work_item
from DatasetConverter.taxonomy import taxonomy_config_from_namespace
from DatasetConverter.taxonomy import validate_taxonomy
from BertScript.class_table_metadata import load_class_table
from text_category_profiler.pipeline.configuration import (prepared_taxonomy_paths, load_prepared_taxonomy,
    publish_prepared_taxonomy, prepare_startup_taxonomy, PipelinePlan)
from tests.test_bl002_pair_difference_preview import tree, meta, BASE_EDGE, BASE_META


class TaxonomyValidationTests(unittest.TestCase):
    def test_normalizes_labels_and_reports_missing_score_entries(self):
        result = validate_taxonomy(
            [["TopicB", "TopicA"], ["TopicA", "TopicC"]],
            ["TopicA", "TopicC"],
        )

        self.assertEqual(result.labels, ("TopicA", "TopicB", "TopicC"))
        self.assertEqual(result.missing_info_score_labels, ("TopicB",))
        self.assertFalse(result.is_binary)

    def test_identifies_binary_taxonomy_independent_of_branch_order(self):
        result = validate_taxonomy(
            [["Positive"], ["Negative"]],
            ["Negative", "Positive"],
        )

        self.assertTrue(result.is_binary)
        self.assertEqual(result.missing_info_score_labels, ())

    def test_maps_namespace_to_immutable_loader_config(self):
        config = taxonomy_config_from_namespace(
            SimpleNamespace(
                TopicTreeFiles=" TopicTree.csv, custom.csv ,,",
                TopicTreeDir="taxonomy-input",
                BertDatasetSubDir="dataset-output",
            )
        )

        self.assertEqual(config.source_files, ("TopicTree.csv", "custom.csv"))
        self.assertEqual(config.source_directory, "taxonomy-input")
        self.assertEqual(
            config.record_directory, os.path.join("dataset-output", "OnlyForRecord")
        )
        with self.assertRaises(AttributeError):
            config.source_directory = "changed"

    def test_loader_receives_normalized_config_and_returns_named_result(self):
        calls = []

        def fake_loader(**kwargs):
            calls.append(kwargs)
            return [["Root", "Child"]], {"Root": 1.0}

        config = taxonomy_config_from_namespace(
            SimpleNamespace(
                TopicTreeFiles="tree.csv",
                TopicTreeDir="source",
                BertDatasetSubDir="output",
            )
        )
        result = load_taxonomy(config, loader=fake_loader)

        self.assertEqual(calls, [{
            "TreeBaseFNList": ["tree.csv"],
            "OutputPath": os.path.join("output", "OnlyForRecord"),
            "TreeSourceDir": "source",
        }])
        self.assertEqual(result.tree, [["Root", "Child"]])
        self.assertEqual(result.validation.labels, ("Child", "Root"))
        self.assertEqual(result.validation.missing_info_score_labels, ("Child",))

    def test_load_labels_has_no_mutable_default_and_uses_named_loader(self):
        source = Path("DatasetConverter/DataConverter.py").read_text(encoding="utf-8")
        module = ast.parse(source)
        functions = {
            node.name: node
            for node in module.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }

        load_labels = functions["loadLabels"]
        self.assertIsInstance(load_labels.args.defaults[-1], ast.Constant)
        self.assertIsNone(load_labels.args.defaults[-1].value)
        calls = [
            node.func.id
            for node in ast.walk(load_labels)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        ]
        self.assertIn("load_taxonomy", calls)
        self.assertNotIn("SetTreeFiles", calls)

    def test_prepared_pair_uses_exact_paths_and_existing_stage1_record_location(self):
        with TemporaryDirectory() as directory:
            args = SimpleNamespace(PreparedTaxonomy=True, TopicTreeDir=directory,
                TopicTreeFiles="TopicTree_AK4.csv,TopicTree.csv",
                BertDatasetSubDir="dataset-output")
            paths, metadata = prepared_taxonomy_paths(args)
            self.assertEqual(paths, (os.path.join(directory, "TopicTree_AK4.csv"),
                                     os.path.join(directory, "TopicTree.csv")))
            self.assertEqual(metadata, os.path.join(directory, "ClassTable.csv"))
            args.BertDatasetSubDir = os.path.join(directory, "dataset-output")
            record_dir = Path(args.BertDatasetSubDir, "OnlyForRecord")
            raw_meta = b"ClassLabel,CT,Explanation,Notes\nNew,New,,\n"
            Path(metadata).write_bytes(raw_meta)
            for i, path in enumerate(paths):
                Path(path).write_bytes(f"tree-{i}".encode())
            def copy_trees(**kwargs):
                record_dir.mkdir(parents=True, exist_ok=True)
                for path in kwargs["TreeBaseFNList"]:
                    (record_dir / Path(path).name).write_bytes(Path(path).read_bytes())
                return [["Root", "New"]], {"Root": 1, "New": 1}
            loader = Mock(side_effect=copy_trees)
            result = load_taxonomy(taxonomy_config_from_namespace(args), loader=loader)
            loader.assert_called_once_with(TreeBaseFNList=list(paths),
                OutputPath=str(record_dir),
                TreeSourceDir=directory)
            self.assertEqual(result.validation.labels, ("New", "Root"))
            self.assertEqual((record_dir / "ClassTable.csv").read_bytes(), raw_meta)
            load_taxonomy(taxonomy_config_from_namespace(args), loader=loader)
            (record_dir / "ClassTable.csv").write_bytes(b"stale")
            loader.reset_mock()
            with self.assertRaisesRegex(ValueError, "PREPARED_CLASSTABLE_RECORD_MISMATCH"):
                load_taxonomy(taxonomy_config_from_namespace(args), loader=loader)
            self.assertEqual((record_dir / "ClassTable.csv").read_bytes(), b"stale")
            loader.assert_not_called()
            (record_dir / "ClassTable.csv").write_bytes(raw_meta)
            stale_tree = record_dir / Path(paths[0]).name
            stale_tree.write_bytes(b"stale tree")
            with self.assertRaisesRegex(ValueError, "PREPARED_TREE_RECORD_MISMATCH"):
                load_taxonomy(taxonomy_config_from_namespace(args), loader=loader)
            loader.assert_not_called()
            self.assertEqual(stale_tree.read_bytes(), b"stale tree")

    def _run_work_item_handoff(self, parent, *, prepared=True, incoming=None,
                               copy_error=False, calls=None):
        # Execute the actual main() statements from the initial taxonomy load
        # through the WeiTech handoff, stopping before dataset generation.
        # Use real private directories/copytree and existing taxonomy adapter;
        # substitute only heavyweight score calculation/logging/extraction.
        source = parent / "fixed"
        source.mkdir()
        primary = tree(BASE_EDGE)
        metadata = meta(BASE_META)
        supplemental = tree(("AK4", "Extra", "", "contains", ""))
        payloads = {"TopicTree.csv": primary, "ClassTable.csv": metadata,
                    "TopicTree_AK4.csv": supplemental}
        for name, raw in payloads.items():
            (source / name).write_bytes(raw)
        work = parent / "incoming"
        work.mkdir()
        (work / "test.tsv").write_bytes(b"input")
        if incoming is not None:
            record = work / "OnlyForRecord"
            record.mkdir()
            for name, raw in incoming.items():
                (record / name).write_bytes(raw)
        dataset = parent / "dataset"
        dataset.mkdir()
        (dataset / "initial").write_bytes(b"initial")
        args = SimpleNamespace(PreparedTaxonomy=prepared, TopicTreeDir=str(source),
            TopicTreeFiles="TopicTree.csv,TopicTree_AK4.csv",
            BertDatasetSubDir=str(dataset))
        context = SimpleNamespace(
            mode_config=SimpleNamespace(wei_tech_work_id="id1", extraction_enabled=False),
            workspace_config=SimpleNamespace(work_item_directory=str(work),
                                             work_pool_directory=str(parent)),
            output_config=SimpleNamespace(output_main="unused",
                labels_count_output="unused", fixed_test_output="unused"))
        calls = [] if calls is None else calls

        def load_labels(args, DCkwargs):
            calls.append(("load", (dataset / "test.tsv").exists()))
            if args.PreparedTaxonomy:
                def adapter(**kwargs):
                    record = Path(kwargs["OutputPath"])
                    record.mkdir(parents=True, exist_ok=True)
                    for path in kwargs["TreeBaseFNList"]:
                        shutil.copyfile(path, record / Path(path).name)
                    return [["Root", "Child"]], {"Root": 1, "Child": 1}
                load_taxonomy(taxonomy_config_from_namespace(args), loader=adapter)
            return DCkwargs

        def copy_tree(src, dst):
            calls.append(("copy", Path(dst).exists()))
            if copy_error:
                raise OSError("handoff copy failed")
            return shutil.copytree(src, dst)

        def remove_tree(path):
            calls.append(("remove", Path(path).exists()))
            shutil.rmtree(path)

        module = ast.parse(Path("DatasetConverter/DataConverter.py").read_text(encoding="utf-8"))
        main = next(n for n in module.body if isinstance(n, ast.FunctionDef) and n.name == "main")
        start = next(i for i, n in enumerate(main.body) if isinstance(n, ast.Assign)
                     and any(isinstance(t, ast.Name) and t.id == "defer_taxonomy"
                             for t in n.targets))
        end = next(i for i, n in enumerate(main.body) if isinstance(n, ast.Expr)
                   and isinstance(n.value, ast.Call) and isinstance(n.value.func, ast.Name)
                   and n.value.func.id == "section" and n.value.args
                   and isinstance(n.value.args[0], ast.Constant)
                   and n.value.args[0].value == "Dataset file generation")
        env = dict(args=args, context=context, converter_settings={}, os=os,
            shutil=SimpleNamespace(copytree=copy_tree, rmtree=remove_tree),
            loadLabels=load_labels, preflight_prepared_work_item=preflight_prepared_work_item,
            tcf_main_logger=SimpleNamespace(logW=lambda *a: None),
            key_values=lambda *a, **k: None)
        exec(compile(ast.Module(body=main.body[start:end], type_ignores=[]),
                     "DatasetConverter/DataConverter.py", "exec"), env)
        return dataset, work, payloads, calls

    def test_prepared_work_item_records_after_handoff(self):
        for incoming in (None, {"TopicTree.csv": tree(BASE_EDGE),
                                "ClassTable.csv": meta(BASE_META)}):
            with self.subTest(incoming=incoming), TemporaryDirectory() as directory:
                dataset, work, payloads, calls = self._run_work_item_handoff(
                    Path(directory), incoming=incoming)
                self.assertEqual(calls, [("remove", True), ("copy", False), ("load", True)])
                self.assertEqual((dataset / "test.tsv").read_bytes(), b"input")
                for name, raw in payloads.items():
                    self.assertEqual((dataset / "OnlyForRecord" / name).read_bytes(), raw)
                actual = {p.name: p.read_bytes() for p in (work / "OnlyForRecord").glob("*")}
                self.assertEqual(actual, incoming or {})

    def test_prepared_work_item_refuses_incoming_stale_records_before_removal(self):
        for name in ("TopicTree.csv", "TopicTree_AK4.csv", "ClassTable.csv"):
            with self.subTest(name=name), TemporaryDirectory() as directory:
                parent = Path(directory)
                calls = []
                with self.assertRaisesRegex(ValueError, "PREPARED_.*_RECORD_MISMATCH"):
                    self._run_work_item_handoff(parent, incoming={name: b"stale"}, calls=calls)
                self.assertEqual(calls, [])
                self.assertEqual((parent / "dataset" / "initial").read_bytes(), b"initial")
                self.assertEqual((parent / "incoming" / "OnlyForRecord" / name).read_bytes(), b"stale")

    def test_prepared_work_item_copy_failure_aborts_before_load(self):
        with TemporaryDirectory() as directory:
            calls = []
            with self.assertRaisesRegex(OSError, "handoff copy failed"):
                self._run_work_item_handoff(Path(directory), copy_error=True, calls=calls)
            self.assertEqual(calls, [("remove", True), ("copy", False)])

    def test_local_only_work_item_keeps_legacy_order_and_exception_behavior(self):
        for failure in (False, True):
            with self.subTest(failure=failure), TemporaryDirectory() as directory:
                _, _, _, calls = self._run_work_item_handoff(
                    Path(directory), prepared=False, copy_error=failure)
                self.assertEqual(calls, [("load", False), ("remove", True), ("copy", False)])

    def test_prepared_pair_consumes_actual_metadata_file_without_default_fallback(self):
        with TemporaryDirectory() as directory:
            args = SimpleNamespace(PreparedTaxonomy=True, TopicTreeDir=directory,
                TopicTreeFiles="TopicTree.csv")
            Path(directory, "TopicTree.csv").write_text("Root,New,,contains,\n", encoding="utf-8")
            Path(directory, "ClassTable.csv").write_text(
                "ClassLabel,CT,Explanation,Notes\nNew,新類別,,\n", encoding="utf-8")
            def read_tree(files, **kwargs):
                self.assertEqual(kwargs["TreeSourceDir"], directory)
                return [Path(file).read_text(encoding="utf-8") for file in files]
            tree, table = load_prepared_taxonomy(args, tree_loader=read_tree,
                                               class_loader=load_class_table)
            self.assertEqual(tree, ["Root,New,,contains,\n"])
            self.assertEqual(table["New"]["CT"], "新類別")
            Path(directory, "ClassTable.csv").unlink()
            with self.assertRaises(FileNotFoundError):
                load_prepared_taxonomy(args, tree_loader=read_tree, class_loader=load_class_table)
            Path(directory, "TopicTree.csv").unlink()
            with self.assertRaises(FileNotFoundError):
                load_prepared_taxonomy(args, tree_loader=read_tree, class_loader=load_class_table)

    def test_local_only_does_not_use_prepared_pair_or_read_files(self):
        args = SimpleNamespace(TopicTreeDir="old-source", TopicTreeFiles="custom.csv")
        unexpected = Mock(side_effect=AssertionError("unexpected loader"))
        self.assertIsNone(prepared_taxonomy_paths(args))
        self.assertIsNone(load_prepared_taxonomy(args, tree_loader=unexpected,
                                                class_loader=unexpected))
        unexpected.assert_not_called()

    def test_prepared_paths_reject_missing_primary_and_path_escape(self):
        with TemporaryDirectory() as directory:
            for names in ("TopicTree_AK4.csv", "TopicTree.csv,../escape.csv",
                          "TopicTree.csv,sub\\\\tree.csv", "TopicTree.csv,",
                          "TopicTree.csv,topictree.csv", "TopicTree.csv,ClassTable.csv"):
                with self.subTest(names=names), self.assertRaises(ValueError):
                    prepared_taxonomy_paths(SimpleNamespace(PreparedTaxonomy=True,
                        TopicTreeDir=directory, TopicTreeFiles=names))
            with self.assertRaises(ValueError):
                prepared_taxonomy_paths(SimpleNamespace(PreparedTaxonomy=True,
                    TopicTreeDir="relative", TopicTreeFiles="TopicTree.csv"))

    def test_startup_local_only_has_no_io_and_rejects_manual_prepared_flag(self):
        args = SimpleNamespace(PreparedTaxonomy=False, TaxonomyLoadMode="LocalOnly")
        plan = PipelinePlan(args, (), (), "test", False, False)
        with __import__("unittest.mock", fromlist=["patch"]).patch(
                "text_category_profiler.pipeline.configuration._read_local_taxonomy_file",
                side_effect=AssertionError("LocalOnly must not read new files")):
            self.assertIs(prepare_startup_taxonomy(plan), plan)
            args.AutoCollectorSnapshotDir = "unexpected"
            with self.assertRaisesRegex(ValueError, "REQUIRE_SMART_MERGE"):
                prepare_startup_taxonomy(plan)
            args.PreparedTaxonomy = True
            with self.assertRaisesRegex(ValueError, "internal handoff"):
                prepare_startup_taxonomy(plan)

    def test_smart_merge_startup_reads_once_and_publishes_fixed_pair(self):
        import sys
        from types import ModuleType
        from unittest.mock import patch
        from scripts import bl002_snapshot_wire_preview as wire
        from tests.test_bl002_snapshot_wire_preview import fixture
        with TemporaryDirectory() as directory:
            parent = Path(directory)
            source = parent / "local"
            source.mkdir()
            runs = parent / "runs"
            runs.mkdir()
            primary, metadata = tree(BASE_EDGE), meta(BASE_META)
            merged_tree = tree(BASE_EDGE, ("Child", "New", "", "contains", ""))
            merged_class = meta(BASE_META, ("New", "新", "", ""))
            (source / "TopicTree.csv").write_bytes(primary)
            (source / "ClassTable.csv").write_bytes(metadata)
            supplemental = tree(("AK4", "Extra", "", "contains", ""))
            (source / "TopicTree_AK4.csv").write_bytes(supplemental)
            files, sid, vid = fixture(tree=merged_tree, meta=merged_class)
            verified = wire.verify_wire_pair(files, expected_snapshot_id=sid,
                                             expected_version_id=vid)
            acquisition = ModuleType("scripts.bl002_snapshot_directory_preview")
            acquisition.read_snapshot_preview = Mock(return_value=verified)
            merger = ModuleType("text_category_profiler.pipeline.taxonomy_merge")
            merger.merge_verified_taxonomy = Mock(return_value=SimpleNamespace(
                tree_bytes=merged_tree, class_bytes=merged_class))
            merger.require_acyclic_edges = Mock()
            args = SimpleNamespace(PreparedTaxonomy=False, TaxonomyLoadMode="SmartMerge",
                TopicTreeDir=str(source), TopicTreeFiles="TopicTree.csv,TopicTree_AK4.csv",
                AutoCollectorSnapshotDir=str(parent / "export"),
                AutoCollectorSnapshotId=sid, AutoCollectorVersionId=vid)
            plan = PipelinePlan(args, (), (), "test", False, False)
            with patch.dict(sys.modules, {acquisition.__name__: acquisition,
                                         merger.__name__: merger}):
                prepared = prepare_startup_taxonomy(plan, run_parent=runs)
                acquisition.read_snapshot_preview.assert_called_once_with(
                    args.AutoCollectorSnapshotDir, expected_snapshot_id=sid, expected_version_id=vid)
                merger.merge_verified_taxonomy.assert_called_once_with(
                    local_tree=primary, local_class=metadata, external=verified,
                    expected_snapshot_id=sid, expected_version_id=vid)
                paths, class_path = prepared_taxonomy_paths(prepared.args)
                self.assertEqual(Path(paths[0]).read_bytes(), merged_tree)
                self.assertEqual(Path(paths[1]).read_bytes(), supplemental)
                merger.require_acyclic_edges.assert_called_once_with(
                    [("Root", "Child"), ("Child", "New"), ("AK4", "Extra")])
                # A guard failure must stop before publishing another run.
                merger.require_acyclic_edges.side_effect = wire.SnapshotWireError("cyclic effective taxonomy graph")
                (source / "TopicTree_AK4.csv").write_bytes(tree(("New", "Root", "", "related", "")))
                with self.assertRaisesRegex(wire.SnapshotWireError, "cyclic effective taxonomy graph"):
                    prepare_startup_taxonomy(plan, run_parent=runs)
                merger.require_acyclic_edges.assert_called_with(
                    [("Root", "Child"), ("Child", "New"), ("New", "Root")])
                self.assertEqual(Path(class_path).read_bytes(), merged_class)
                self.assertEqual((source / "TopicTree.csv").read_bytes(), primary)
                with self.assertRaisesRegex(ValueError, "internal handoff"):
                    prepare_startup_taxonomy(prepared, run_parent=runs)
            self.assertEqual(len(list(runs.iterdir())), 1)
            self.assertFalse(plan.args.PreparedTaxonomy)

    def test_smart_merge_missing_pins_rejected_without_acquisition(self):
        args = SimpleNamespace(PreparedTaxonomy=False, TaxonomyLoadMode="SmartMerge",
                               AutoCollectorSnapshotDir="export")
        plan = PipelinePlan(args, (), (), "test", False, False)
        with self.assertRaisesRegex(ValueError, "TRUSTED_PINS"):
            prepare_startup_taxonomy(plan)

    def test_startup_publication_retains_unique_complete_pair_and_order(self):
        with TemporaryDirectory() as directory:
            parent = Path(directory, "run data 中文 & spaces")
            parent.mkdir()
            args = SimpleNamespace(PreparedTaxonomy=False, TopicTreeDir="original",
                TopicTreeFiles="TopicTree_AK4.csv,TopicTree.csv")
            plan = PipelinePlan(args, (), (), "test", False, False)
            primary, metadata = tree(BASE_EDGE), meta(BASE_META)
            supplement = {"TopicTree_AK4.csv": b"supplement unchanged"}
            options = dict(tree_bytes=primary, class_bytes=metadata,
                           supplementary=supplement, run_parent=parent)
            first = publish_prepared_taxonomy(plan, **options)
            second = publish_prepared_taxonomy(plan, **options)
            self.assertFalse(plan.args.PreparedTaxonomy)
            self.assertEqual(plan.args.TopicTreeDir, "original")
            self.assertTrue(first.args.PreparedTaxonomy)
            self.assertNotEqual(first.args.TopicTreeDir, second.args.TopicTreeDir)
            files, class_file = prepared_taxonomy_paths(first.args)
            self.assertEqual(tuple(Path(p).name for p in files),
                             ("TopicTree_AK4.csv", "TopicTree.csv"))
            self.assertEqual(Path(files[0]).read_bytes(), supplement["TopicTree_AK4.csv"])
            self.assertEqual(Path(files[1]).read_bytes(), primary)
            self.assertEqual(Path(class_file).read_bytes(), metadata)
            supplement["TopicTree_AK4.csv"] = b"next run"
            self.assertEqual(Path(files[0]).read_bytes(), b"supplement unchanged")
            with self.assertRaisesRegex(ValueError, "ALREADY_FIXED"):
                publish_prepared_taxonomy(first, **options)

    def test_startup_publication_rejects_incomplete_or_unsafe_input_before_creating_run(self):
        with TemporaryDirectory() as directory:
            args = SimpleNamespace(PreparedTaxonomy=False, TopicTreeDir="original",
                TopicTreeFiles="TopicTree.csv,TopicTree_AK4.csv")
            plan = PipelinePlan(args, (), (), "test", False, False)
            options = dict(tree_bytes=tree(BASE_EDGE), class_bytes=meta(BASE_META),
                supplementary={"TopicTree_AK4.csv": b"valid"}, run_parent=directory)
            for changes in ({"supplementary": {}},
                            {"supplementary": {"TopicTree_AK4.csv": b"valid", "../bad.csv": b"bad"}},
                            {"tree_bytes": b"malformed"}, {"class_bytes": bytearray(b"mutable")}):
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    publish_prepared_taxonomy(plan, **dict(options, **changes))
                self.assertEqual(list(Path(directory).iterdir()), [])
            args.TopicTreeFiles = "TopicTree.csv,NUL.csv"
            with self.assertRaises(ValueError):
                publish_prepared_taxonomy(plan, **dict(options, supplementary={"NUL.csv": b"bad"}))
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_actual_stage4_and_report_export_call_prepared_loader(self):
        # Check actual consumer functions, not a new simulated stage pipeline.
        for filename, name in (("BertScript/Test_result_Vis.py", "_run_visualization_application"),
                               ("text_category_profiler/pipeline/DataConverter_utils.py", "GetInfoScoreTable")):
            module = ast.parse(Path(filename).read_text(encoding="utf-8"))
            fn = next(node for node in ast.walk(module)
                      if isinstance(node, ast.FunctionDef) and node.name == name)
            calls = [node for node in ast.walk(fn) if isinstance(node, ast.Call)
                     and isinstance(node.func, ast.Name) and node.func.id == "load_prepared_taxonomy"]
            self.assertEqual(len(calls), 1)
            self.assertEqual({kw.arg: kw.value.id for kw in calls[0].keywords},
                             {"tree_loader": "LoadTree", "class_loader": "load_class_table"})


if __name__ == "__main__":
    unittest.main()
