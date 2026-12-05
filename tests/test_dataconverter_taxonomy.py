import ast
import os
from tempfile import TemporaryDirectory
from unittest.mock import Mock
import unittest
from pathlib import Path
from types import SimpleNamespace

from DatasetConverter.taxonomy import load_taxonomy
from DatasetConverter.taxonomy import taxonomy_config_from_namespace
from DatasetConverter.taxonomy import validate_taxonomy
from BertScript.class_table_metadata import load_class_table
from text_category_profiler.pipeline.configuration import (prepared_taxonomy_paths, load_prepared_taxonomy,
    publish_prepared_taxonomy, PipelinePlan)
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
            with self.assertRaisesRegex(ValueError, "PREPARED_CLASSTABLE_RECORD_MISMATCH"):
                load_taxonomy(taxonomy_config_from_namespace(args), loader=loader)
            self.assertEqual((record_dir / "ClassTable.csv").read_bytes(), b"stale")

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
