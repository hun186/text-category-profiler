import ast
from argparse import Namespace
from pathlib import Path
import unittest
from unittest.mock import patch
from unittest.mock import MagicMock
import importlib
import os
import sys

from BertScript.result_combination_stage import (
    ResultCombinationPlan, activate_result_combination,
    run_result_combination_stage,
)


class ResultCombinationStageTests(unittest.TestCase):
    def _combine_module(self):
        dependency_stubs = {name: MagicMock() for name in (
            "pandas", "seaborn", "numpy", "setproctitle",
            "matplotlib", "matplotlib.pyplot", "matplotlib.colors",
            "text_category_profiler.pipeline.TCF_utils",
            "text_category_profiler.core.utilities",
            "text_category_profiler.concurrency.MP_utils",
            "text_category_profiler.data.df_utils",
            "text_category_profiler.core.log_display",
            "ClassesTree.Label_utils")}
        dependency_stubs["matplotlib.colors"].LogNorm = MagicMock()
        with patch.dict(sys.modules, dependency_stubs):
            module = importlib.import_module("BertScript.CombineTestResult")
        module.PYTORCH_MODEL_TYPES = ["PytorchXLM", "PytorchRBTL3", "PytorchMMBERT"]
        return module

    def test_combination_computation_consumes_plan_canonical_inputs(self):
        CombineTestResult = self._combine_module()
        plan = ResultCombinationPlan(
            Namespace(datasetDataBaseSubDir="datasetDB", ModelType="PytorchMMBERT"),
            "/custom_rdy_for_CombineTestResult", "/output",
            source_db_glob="CUSTOM_DB_PATTERN", label_file="custom-labels.txt",
            test_database="custom-test.sql3", result_file="custom-results.tsv")
        lookups = []
        with patch.object(CombineTestResult, "MPlogger", return_value=MagicMock()), \
             patch.object(CombineTestResult, "OSWALK", side_effect=lambda root, FNrePat: lookups.append(("glob", root, FNrePat)) or ["source.sql3"]), \
             patch.object(CombineTestResult.multicoreJob, "ComputeNProcess", return_value=1), \
             patch.object(CombineTestResult.LabelListLoader, "proc", side_effect=lambda path: lookups.append(("label", path)) or ["label"]), \
             patch.object(CombineTestResult, "dfFromSQLite3", side_effect=lambda path, tableList: lookups.append(("test", path, tableList)) or MagicMock(columns=[])), \
             patch.object(CombineTestResult, "WaitUntilFileIsStable", side_effect=lambda path: lookups.append(("result", path))), \
             patch.object(CombineTestResult.pd, "read_csv", side_effect=RuntimeError("stop after input resolution")):
            with self.assertRaisesRegex(RuntimeError, "stop after input resolution"):
                run_result_combination_stage(plan, combine=CombineTestResult._combine_results,
                                             rename=lambda *_: None)
        running = "/custom_is_running_CombineTestResult"
        self.assertEqual(lookups, [
            ("glob", os.path.join(running, "datasetDB"), "CUSTOM_DB_PATTERN"),
            ("label", os.path.join(running, "custom-labels.txt")),
            ("test", os.path.join(running, "custom-test.sql3"), "sampleSrc"),
            ("result", os.path.join(running, "custom-results.tsv")),
        ])

    def test_mismatched_result_counts_stop_before_mapping_output_and_handoff(self):
        CombineTestResult = self._combine_module()
        for model in ("PytorchXLM", "PytorchRBTL3", "PytorchMMBERT"):
            for sample_count, prediction_count in ((2, 1), (1, 2), (2, 0), (0, 2)):
                with self.subTest(model=model, samples=sample_count, predictions=prediction_count):
                    samples = MagicMock(columns=["OutLabel", "text"], shape=(sample_count, 2))
                    predictions = MagicMock(shape=(prediction_count, 1))
                    logger = MagicMock()
                    activate = MagicMock()
                    handoff = MagicMock()
                    with patch.object(CombineTestResult, "MPlogger", return_value=logger), \
                         patch.object(CombineTestResult, "OSWALK", return_value=["source.sql3"]), \
                         patch.object(CombineTestResult.multicoreJob, "ComputeNProcess", return_value=1), \
                         patch.object(CombineTestResult.LabelListLoader, "proc", return_value=["label"]), \
                         patch.object(CombineTestResult, "dfFromSQLite3", return_value=samples) as read, \
                         patch.object(CombineTestResult, "WaitUntilFileIsStable"), \
                         patch.object(CombineTestResult.pd, "read_csv", return_value=predictions), \
                         patch.object(CombineTestResult.pd, "DataFrame") as mapping, \
                         patch.object(CombineTestResult, "parallel_apply") as source_lookup, \
                         patch.object(CombineTestResult, "dfOutputer") as output:
                        with self.assertRaisesRegex(ValueError, "RESULT_SAMPLE_COUNT_MISMATCH") as caught:
                            run_result_combination_stage(
                                self.plan(model), combine=CombineTestResult._combine_results,
                                activate_rename=activate, success_handoff=handoff)
                        self.assertIn(f"test samples {sample_count}", str(caught.exception))
                        self.assertIn(f"result probability for test samples {prediction_count}",
                                      str(caught.exception))
                        self.assertTrue(any("not the same" in str(call)
                                            for call in logger.logW.call_args_list))
                        read.assert_called_once_with(
                            os.path.join("/x_is_running_CombineTestResult", "test.sql3"),
                            tableList="sampleSrc")
                        mapping.assert_not_called()
                        source_lookup.assert_not_called()
                        output.assert_not_called()
                        activate.assert_called_once_with(
                            "/x_rdy_for_CombineTestResult", "/x_is_running_CombineTestResult")
                        handoff.assert_not_called()

    def test_equal_result_counts_continue_to_existing_mapping(self):
        CombineTestResult = self._combine_module()
        for model in ("PytorchXLM", "PytorchRBTL3", "PytorchMMBERT"):
            with self.subTest(model=model):
                samples = MagicMock(columns=["OutLabel", "text"], shape=(2, 2))
                predictions = MagicMock(shape=(2, 1))
                handoff = MagicMock()
                with patch.object(CombineTestResult, "MPlogger", return_value=MagicMock()), \
                     patch.object(CombineTestResult, "OSWALK", return_value=["source.sql3"]), \
                     patch.object(CombineTestResult.multicoreJob, "ComputeNProcess", return_value=1), \
                     patch.object(CombineTestResult.LabelListLoader, "proc", return_value=["label"]), \
                     patch.object(CombineTestResult, "dfFromSQLite3", return_value=samples), \
                     patch.object(CombineTestResult, "WaitUntilFileIsStable"), \
                     patch.object(CombineTestResult.pd, "read_csv", return_value=predictions), \
                     patch.object(CombineTestResult.pd, "DataFrame",
                                  side_effect=RuntimeError("mapping reached")) as mapping:
                    with self.assertRaisesRegex(RuntimeError, "mapping reached"):
                        run_result_combination_stage(
                            self.plan(model), combine=CombineTestResult._combine_results,
                            activate_rename=MagicMock(), success_handoff=handoff)
                    mapping.assert_called_once()
                    handoff.assert_not_called()

    def test_pytorch_prediction_labels_remain_literal(self):
        try:
            import pandas as pd
        except ImportError:
            self.skipTest("Optional pandas integration not available")
        import tempfile

        # Load the actual computation with dependency stubs; use real pandas
        # and private TSVs to check the read and mapping before source lookup.
        CombineTestResult = self._combine_module()
        cases = (
            ("PytorchMMBERT", "NA\nNULL\n001\n",
             ["NA", "NULL", "001"], ["NA", "NULL", "001"]),
            ("PytorchXLM", "001\n002\n",
             ["001", "002"], ["001", "002"]),
            ("PytorchRBTL3", "NaN\n中文\n",
             ["NaN", "中文"], ["NaN", "中文"]),
        )
        with tempfile.TemporaryDirectory(prefix="stage3-labels-") as tmp:
            for model, raw, labels, expected in cases:
                with self.subTest(model=model):
                    path = Path(tmp) / "prediction.tsv"
                    path.write_text(raw, encoding="utf-8")
                    samples = pd.DataFrame({
                        "OutLabel": [labels[0]] * len(expected),
                        "text": [str(i) for i in range(len(expected))],
                    })
                    plan = ResultCombinationPlan(
                        Namespace(datasetDataBaseSubDir="datasetDB", ModelType=model),
                        str(Path(tmp) / "task_is_running_CombineTestResult"),
                        tmp, result_file=str(path))
                    def inspect_mapping(frame, *_args, **_kwargs):
                        self.assertEqual(frame["pred_Type"].tolist(), expected)
                        self.assertEqual(frame["text"].tolist(),
                                         [str(i) for i in range(len(expected))])
                        raise RuntimeError("mapping checked")
                    with patch.object(CombineTestResult, "pd", pd), \
                         patch.object(CombineTestResult, "PYTORCH_MODEL_TYPES",
                                      ["PytorchMMBERT", "PytorchXLM", "PytorchRBTL3"]), \
                         patch.object(CombineTestResult, "MPlogger", return_value=MagicMock()), \
                         patch.object(CombineTestResult, "OSWALK", return_value=["source.sql3"]), \
                         patch.object(CombineTestResult.multicoreJob, "ComputeNProcess", return_value=1), \
                         patch.object(CombineTestResult.LabelListLoader, "proc", return_value=labels), \
                         patch.object(CombineTestResult, "dfFromSQLite3", return_value=samples), \
                         patch.object(CombineTestResult, "WaitUntilFileIsStable"), \
                         patch.object(CombineTestResult, "parallel_apply", side_effect=inspect_mapping) as lookup, \
                         patch.object(CombineTestResult, "dfOutputer") as output:
                        with self.assertRaisesRegex(RuntimeError, "mapping checked"):
                            CombineTestResult._combine_results(plan, tmp)
                        lookup.assert_called_once()
                        output.assert_not_called()

    def test_retired_tf_result_combination_rejects_before_inputs_or_output(self):
        CombineTestResult = self._combine_module()
        for model in ("TF15Bert", "unknown"):
            with self.subTest(model=model):
                with patch.object(CombineTestResult, "MPlogger") as logger, \
                     patch.object(CombineTestResult, "dfFromSQLite3") as samples, \
                     patch.object(CombineTestResult.pd, "read_csv") as predictions, \
                     patch.object(CombineTestResult, "dfOutputer") as output:
                    with self.assertRaisesRegex(ValueError, "Unsupported ModelType"):
                        CombineTestResult._combine_results(self.plan(model), "/private")
                    for operation in (logger, samples, predictions, output):
                        operation.assert_not_called()

    def test_combine_entrypoint_routes_through_result_combination_stage_runner(self):
        calls = []
        fake_stage = type("Stage", (), {
            "ResultCombinationPlan": lambda *values, **kwargs: ("plan", values, kwargs),
            "run_result_combination_stage": lambda plan, **kwargs: calls.append((plan, kwargs)),
        })
        dependency_stubs = {name: MagicMock() for name in (
            "pandas", "seaborn", "numpy", "setproctitle",
            "matplotlib", "matplotlib.pyplot", "matplotlib.colors",
            "text_category_profiler.pipeline.TCF_utils",
            "text_category_profiler.core.utilities",
            "text_category_profiler.concurrency.MP_utils",
            "text_category_profiler.data.df_utils",
            "text_category_profiler.core.log_display")}
        dependency_stubs["matplotlib.colors"].LogNorm = MagicMock()
        with patch.dict(sys.modules, dependency_stubs):
            CombineTestResult = importlib.import_module("BertScript.CombineTestResult")
            with patch.object(CombineTestResult, "_build_result_combination_plan",
                              return_value=(("plan", (), {}), {})):
                CombineTestResult.main([], stage_api=fake_stage)
        self.assertEqual(len(calls), 1)

    def plan(self, model="PytorchMMBERT"):
        return ResultCombinationPlan(Namespace(datasetDataBaseSubDir="datasetDB", ModelType=model), "/x_rdy_for_CombineTestResult", "/o")

    def test_plan_records_canonical_input_names(self):
        plan = self.plan()
        self.assertEqual((plan.source_db_glob, plan.label_file, plan.test_database, plan.result_file),
                         (r"dataset_total_with_filename.*\.sql3", "TopicAnalysis_LabelList.txt", "test.sql3", "test_results.tsv"))

    def test_activation_renames_ready_to_running(self):
        calls = []
        active = activate_result_combination(self.plan(), rename=lambda a, b: calls.append((a, b)))
        self.assertEqual(active.dataset_dir, "/x_is_running_CombineTestResult")

    def test_missing_sources_preserves_warning_contract(self):
        self.assertEqual(self.plan().source_db_glob, r"dataset_total_with_filename.*\.sql3")

    def test_model_type_mapping_is_unchanged(self):
        module = ast.parse(Path("text_category_profiler/pipeline/TCF_utils.py").read_text(encoding="utf-8"))
        assignments = {target.id: ast.literal_eval(node.value) for node in module.body
                       if isinstance(node, ast.Assign) for target in node.targets
                       if isinstance(target, ast.Name) and target.id == "PYTORCH_MODEL_TYPES"}
        self.assertEqual(assignments["PYTORCH_MODEL_TYPES"],
                         ["PytorchXLM", "PytorchRBTL3", "PytorchMMBERT"])
        self.assertEqual(self.plan().args.ModelType, "PytorchMMBERT")

    def test_failure_prevents_visualization_handoff(self):
        calls = []
        with self.assertRaisesRegex(RuntimeError, "failed"):
            run_result_combination_stage(self.plan(), combine=lambda *_: (_ for _ in ()).throw(RuntimeError("failed")), rename=lambda a, b: calls.append((a, b)))
        self.assertFalse(any("_rdy_for_TestResultVis" in destination for _, destination in calls))

    def test_success_uses_existing_handoff_suffix(self):
        calls = []
        result = run_result_combination_stage(self.plan(), combine=lambda *_: None, rename=lambda a, b: calls.append((a, b)))
        self.assertEqual(result, "/x_rdy_for_TestResultVis")

    def test_activation_and_success_handoff_use_distinct_adapters(self):
        calls = []
        run_result_combination_stage(
            self.plan(), combine=lambda *_: calls.append(("combine",)),
            activate_rename=lambda a, b: calls.append(("activate", a, b)),
            success_handoff=lambda a, b: calls.append(("handoff", a, b)))
        self.assertEqual([call[0] for call in calls], ["activate", "combine", "handoff"])

    def test_boundary_does_not_import_stage_four(self):
        tree = ast.parse(Path("BertScript/result_combination_stage.py").read_text())
        text = ast.unparse(tree)
        self.assertNotIn("Test_result_Vis", text)
