import ast
import os
from argparse import Namespace
from pathlib import Path
import unittest
from unittest.mock import patch
from unittest.mock import MagicMock
import importlib
import tempfile
import sys

from BertScript.classifier_stage import (
    ClassifierPlan, activate_classifier, render_pytorch_command,
    run_classifier_stage, configure_pytorch_transformers_backend,
)


def args(**changes):
    values = dict(train=False, test=True, ModelType="PytorchMMBERT", ActiveHTCZeroshot=False,
                  MaxSeqLength=128, SaveOptimizer=False, keep_checkpoint_max=2)
    values.update(changes)
    return Namespace(**values)


class ClassifierStageTests(unittest.TestCase):
    def _runclassifier_module(self):
        modules = ("setproctitle", "TCF_Params.TCFParameters",
                   "text_category_profiler.core.utilities",
                   "text_category_profiler.pipeline.TCF_utils",
                   "text_category_profiler.core.conformer",
                   "text_category_profiler.concurrency.MP_utils",
                   "text_category_profiler.data.DB_utils",
                   "text_category_profiler.core.log_display")
        with patch.dict(sys.modules, {name: MagicMock() for name in modules}):
            return importlib.import_module("BertScript.RunClassfier")

    def _canonical_prepare(self, model_type, renderer, system_calls,
                           classifier_path=None):
        RunClassfier = self._runclassifier_module()
        RunClassfier.PYTORCH_MODEL_TYPES = ["PytorchXLM", "PytorchRBTL3", "PytorchMMBERT"]
        if classifier_path is not None:
            RunClassfier.BertClassfierPath = classifier_path
        dataset_dir = "/x_rdy_for_RunClassfier"
        model_dir = "/model"
        plan = ClassifierPlan(
            args(ModelType=model_type, modelDir=model_dir, test=False,
                 datasetDataBaseSubDir="datasetDB", WorkPoolROOT="/pool",
                 ExecutionTime="now"), dataset_dir, model_dir, "", "pending")
        patches = (
            patch.object(RunClassfier, "HybridConformer"),
            patch.object(RunClassfier, "MPlogger", return_value=MagicMock()),
            patch.object(RunClassfier.os.path, "isfile", return_value=False),
            patch.object(RunClassfier, "get_testResFile_Name", return_value=[]),
            patch.object(RunClassfier, "CopyModelRelatedFiles"),
            patch.object(RunClassfier, "ClearOldTestResFile"),
            patch.object(RunClassfier, "_display_model_command"),
        )
        for context in patches:
            context.start()
            self.addCleanup(context.stop)
        prepare = lambda active: RunClassfier._prepare_classifier(
            active,
            render_pytorch_command=renderer)
        return plan, prepare

    def test_canonical_classifier_uses_extracted_pytorch_renderer(self):
        system_calls = []
        sentinel = "SENTINEL PYTORCH COMMAND"
        renderer = MagicMock(return_value=sentinel)
        plan, prepare = self._canonical_prepare("PytorchXLM", renderer, system_calls)
        run_classifier_stage(
            plan, prepare=prepare, system=lambda command: system_calls.append(command),
            rename=lambda *_: None, handoff=lambda *_: None)
        self.assertEqual(system_calls, [sentinel])
        renderer.assert_called_once()

    def test_retired_model_prepare_rejects_before_runtime_side_effects(self):
        module = self._runclassifier_module()
        module.PYTORCH_MODEL_TYPES = ["PytorchXLM", "PytorchRBTL3", "PytorchMMBERT"]
        plan = ClassifierPlan(args(ModelType="TF15Bert"), "/private", "/model", "", "pending")
        renderer = MagicMock()
        with patch.object(module, "HybridConformer") as gpu:
            with self.assertRaisesRegex(ValueError, "Unsupported ModelType"):
                module._prepare_classifier(plan, render_pytorch_command=renderer)
        gpu.assert_not_called()
        renderer.assert_not_called()

    def test_runclassifier_entrypoint_routes_through_classifier_stage_runner(self):
        calls = []
        fake_stage = type("Stage", (), {
            "ClassifierPlan": lambda *values, **kwargs: ("plan", values, kwargs),
            "run_classifier_stage": lambda plan, **kwargs: calls.append((plan, kwargs)),
        })
        fake_plan = type("Plan", (), {"args": args(train=False)})()
        modules = ("setproctitle", "TCF_Params.TCFParameters",
                   "text_category_profiler.core.utilities",
                   "text_category_profiler.pipeline.TCF_utils",
                   "text_category_profiler.core.conformer",
                   "text_category_profiler.concurrency.MP_utils",
                   "text_category_profiler.data.DB_utils",
                   "text_category_profiler.core.log_display")
        with patch.dict(sys.modules, {name: MagicMock() for name in modules}):
            RunClassfier = importlib.import_module("BertScript.RunClassfier")
            with patch.object(RunClassfier, "_build_classifier_plan",
                              return_value=(fake_plan, {})):
                RunClassfier.main([], stage_api=fake_stage)
        self.assertEqual(len(calls), 1)

    def test_pytorch_backend_overrides_only_in_its_own_environment(self):
        environment = {"USE_TF": "1", "USE_TORCH": "AUTO",
                       "CUSTOM_FLAG": "preserve"}
        configure_pytorch_transformers_backend(environment)
        self.assertEqual(environment, {
            "USE_TF": "0", "USE_TORCH": "1", "CUSTOM_FLAG": "preserve"})
        configure_pytorch_transformers_backend(environment)
        self.assertEqual(environment["USE_TF"], "0")

    def test_pytorch_entrypoint_configures_backend_before_ml_imports(self):
        source = Path("BertScript/TextClassification_transformers.py").read_text(
            encoding="utf-8")
        tree = ast.parse(source)
        statements = tree.body
        configure_at = next(
            i for i, node in enumerate(statements)
            if isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Name)
            and node.value.func.id == "configure_pytorch_transformers_backend")
        import_at = next(
            i for i, node in enumerate(statements)
            if isinstance(node, (ast.Import, ast.ImportFrom))
            and ((isinstance(node, ast.Import) and any(
                name.name == "torch" or name.name.startswith("transformers")
                for name in node.names))
                 or (isinstance(node, ast.ImportFrom) and (
                     node.module == "transformers" or node.module == "torch"))))
        self.assertLess(configure_at, import_at)
        self.assertTrue(any(
            isinstance(node, ast.ImportFrom)
            and node.module == "BertScript.classifier_stage"
            and any(alias.name == "configure_pytorch_transformers_backend"
                    for alias in node.names)
            for node in statements[:configure_at]))

    def test_plan_preserves_pytorch_command(self):
        command = render_pytorch_command(args(), "/work_rdy_for_RunClassfier", "/model", "./BertScript")
        self.assertEqual(command, 'python ./BertScript/TextClassification_transformers.py -ts True -mdlDir /model -BertDataDir /work_rdy_for_RunClassfier -mdlType PytorchMMBERT -ZeroShot False -MaxSeqLen 128 -SaveOptimizer False > "' + os.path.join("/work_rdy_for_RunClassfier", "logs", "RunClassfier.log") + '" 2>&1 \n\n')

    def test_activation_renames_ready_to_running(self):
        calls = []
        plan = ClassifierPlan(args(), "/x_rdy_for_RunClassfier", "/m", "cmd /x_rdy_for_RunClassfier", "pytorch")
        active = activate_classifier(plan, rename=lambda a, b: calls.append((a, b)))
        self.assertEqual(calls, [("/x_rdy_for_RunClassfier", "/x_is_running_RunClassfier")])
        self.assertIn("_is_running_", active.command)

    def _run(self, plan, returns=None, raises_at=None):
        calls = []
        def system(command):
            calls.append(("system", command))
            if raises_at and raises_at in command:
                raise OSError("boom")
            return returns or 0
        result = run_classifier_stage(plan, system=system,
            wait_until_stable=lambda path: calls.append(("wait", path)),
            result_files=["result"], rename=lambda a, b: calls.append(("rename", a, b)),
            warn=lambda msg: calls.append(("warn", msg)))
        return result, calls

    def test_retired_kind_rejects_before_activation_or_execution(self):
        plan = ClassifierPlan(args(), "/x_rdy_for_RunClassfier", "/m", "tf", "tf")
        rename, system = MagicMock(), MagicMock()
        with self.assertRaisesRegex(ValueError, "CLASSIFIER_UNSUPPORTED_MODEL_KIND"):
            run_classifier_stage(plan, rename=rename, system=system)
        rename.assert_not_called()
        system.assert_not_called()

    def test_pytorch_finalization_occurs_after_wait_and_before_handoff(self):
        calls = []
        plan = ClassifierPlan(args(), "/x_rdy_for_RunClassfier", "/m", "torch", "pytorch")
        run_classifier_stage(plan, system=lambda cmd: calls.append(("system", cmd)),
            wait_until_stable=lambda path: calls.append(("wait", path)), result_files=["result"],
            finalize=lambda active: calls.append(("finalize", active.dataset_dir)),
            rename=lambda a, b: calls.append(("rename", a, b)))
        self.assertLess(calls.index(("wait", "result")),
                        next(i for i, call in enumerate(calls) if call[0] == "finalize"))
        self.assertLess(next(i for i, call in enumerate(calls) if call[0] == "finalize"),
                        max(i for i, call in enumerate(calls) if call[0] == "rename"))

    def test_final_handoff_adapter_receives_legacy_destination(self):
        calls = []
        plan = ClassifierPlan(args(), "/x_rdy_for_RunClassfier", "/m", "torch", "pytorch")
        result = run_classifier_stage(plan, system=lambda command: 0,
                                      result_files=[], rename=lambda a, b: None,
                                      handoff=lambda a, b: calls.append((a, b)))
        self.assertEqual(calls, [("/x_is_running_RunClassfier", "/x_rdy_for_CombineTestResult")])
        self.assertEqual(result, "/x_rdy_for_CombineTestResult")

    def test_legacy_handoff_retries_five_times_and_sleeps_after_each_attempt(self):
        modules = ("setproctitle", "TCF_Params.TCFParameters",
                   "text_category_profiler.core.utilities",
                   "text_category_profiler.pipeline.TCF_utils",
                   "text_category_profiler.core.conformer",
                   "text_category_profiler.concurrency.MP_utils",
                   "text_category_profiler.data.DB_utils",
                   "text_category_profiler.core.log_display")
        with patch.dict(sys.modules, {name: MagicMock() for name in modules}):
            module = importlib.import_module("BertScript.RunClassfier")
        calls = []
        module._retry_classifier_handoff(
            "/x_is_running_RunClassfier", "/x_rdy_for_CombineTestResult",
            rename=lambda a, b: calls.append(("rename", a, b)),
            isdir=lambda path: False,
            sleep=lambda seconds: calls.append(("sleep", seconds)))
        self.assertEqual([call[0] for call in calls], ["rename", "sleep"] * 5)

    def test_legacy_handoff_stops_when_destination_exists(self):
        from BertScript import RunClassfier
        calls = []
        states = iter((False, True))
        RunClassfier._retry_classifier_handoff(
            "source", "destination", rename=lambda a, b: calls.append((a, b)),
            isdir=lambda path: next(states), sleep=lambda seconds: None)
        self.assertEqual(calls, [("source", "destination")])

    def test_pytorch_nonzero_preserves_running_workspace_without_handoff(self):
        for status in (3, 256, -1):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as directory:
                ready = Path(directory) / "work_rdy_for_RunClassfier"
                ready.mkdir()
                (ready / "test_results.tsv").write_bytes(b"partial prediction")
                plan = ClassifierPlan(args(), str(ready), "/m", "torch", "pytorch")
                wait, finalize, handoff, warn = (MagicMock() for _ in range(4))
                with self.assertRaisesRegex(RuntimeError, f"system status={status}"):
                    run_classifier_stage(plan, system=lambda _: status,
                                         result_files=["result"], wait_until_stable=wait,
                                         finalize=finalize, handoff=handoff, warn=warn)
                running = ready.with_name("work_is_running_RunClassfier")
                self.assertFalse(ready.exists())
                self.assertEqual((running / "test_results.tsv").read_bytes(),
                                 b"partial prediction")
                self.assertFalse(ready.with_name("work_rdy_for_CombineTestResult").exists())
                for callback in (wait, finalize, handoff):
                    callback.assert_not_called()
                warn.assert_called_once()

    def test_pytorch_python_exception_preserves_original_error_and_stops(self):
        plan = ClassifierPlan(args(), "/x_rdy_for_RunClassfier", "/m", "torch", "pytorch")
        failure = OSError("boom")
        wait, finalize, handoff, warn, rename = (MagicMock() for _ in range(5))
        with self.assertRaises(OSError) as caught:
            run_classifier_stage(plan, system=MagicMock(side_effect=failure),
                                 result_files=["result"], wait_until_stable=wait,
                                 finalize=finalize, handoff=handoff, warn=warn, rename=rename)
        self.assertIs(caught.exception, failure)
        for callback in (wait, finalize, handoff):
            callback.assert_not_called()
        warn.assert_called_once()
        rename.assert_called_once()

    def test_background_training_launch_status_is_not_training_completion(self):
        plan = ClassifierPlan(args(train=True, test=False),
                              "/x_rdy_for_RunClassfier", "/m", "torch &", "pytorch")
        wait, finalize, handoff = (MagicMock() for _ in range(3))
        for status in (0, 1):
            with self.subTest(status=status):
                kwargs = dict(system=lambda _: status, rename=lambda *_: None,
                              result_files=["result"], wait_until_stable=wait,
                              finalize=finalize, handoff=handoff)
                if status:
                    with self.assertRaisesRegex(RuntimeError, "system status=1"):
                        run_classifier_stage(plan, **kwargs)
                else:
                    self.assertEqual(run_classifier_stage(plan, **kwargs),
                                     "/x_is_running_RunClassfier")
        for callback in (wait, finalize, handoff):
            callback.assert_not_called()

    @staticmethod
    def _load_artifact_waiter(sleep):
        path = Path(__file__).resolve().parents[1] / "text_category_profiler/core/utilities.py"
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        function = next(node for node in tree.body
                        if isinstance(node, ast.FunctionDef)
                        and node.name == "WaitUntilFileIsStable")
        namespace = {"os": os, "Path": Path, "time": Namespace(sleep=sleep),
                     "MPlogger": MagicMock()}
        exec(compile(ast.Module(body=[function], type_ignores=[]), str(path), "exec"),
             namespace)
        return namespace["WaitUntilFileIsStable"]

    def test_classifier_artifact_missing_timeout_stops_handoff(self):
        with tempfile.TemporaryDirectory() as directory:
            ready = Path(directory) / "work_rdy_for_RunClassfier"
            ready.mkdir()
            running = ready.with_name("work_is_running_RunClassfier")
            artifact = running / "test_results.tsv"
            waiter = self._load_artifact_waiter(lambda _: None)
            plan = ClassifierPlan(args(), str(ready), "/m", "torch", "pytorch")
            finalize, handoff = MagicMock(), MagicMock()
            with self.assertRaisesRegex(TimeoutError, "has not been present"):
                run_classifier_stage(
                    plan, system=lambda _: 0, result_files=[str(artifact)],
                    wait_until_stable=lambda path: waiter(
                        path, WatchClockTime=1, WatchedTimeBound=1, raise_on_timeout=True),
                    finalize=finalize, handoff=handoff)
            self.assertTrue(running.is_dir())
            finalize.assert_not_called()
            handoff.assert_not_called()

    def test_classifier_artifact_growth_timeout_is_not_success(self):
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "test_results.tsv"
            artifact.write_bytes(b"initial")
            def grow(_):
                with artifact.open("ab") as handle:
                    handle.write(b"x")
            waiter = self._load_artifact_waiter(grow)
            with self.assertRaisesRegex(TimeoutError, "has kept changing"):
                waiter(str(artifact), WatchClockTime=1, WatchedTimeBound=1,
                       raise_on_timeout=True)

    def test_legacy_artifact_timeout_and_strict_stable_success_remain_compatible(self):
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "test_results.tsv"
            waiter = self._load_artifact_waiter(lambda _: None)
            self.assertIsNone(waiter(str(artifact), WatchClockTime=1, WatchedTimeBound=1))
            artifact.write_bytes(b"prediction")
            self.assertIsNone(waiter(str(artifact), WatchClockTime=1, WatchedTimeBound=1,
                                     raise_on_timeout=True))

    def test_test_success_handoffs_to_combine(self):
        plan = ClassifierPlan(args(), "/x_rdy_for_RunClassfier", "/m", "torch", "pytorch")
        result, _ = self._run(plan)
        self.assertEqual(result, "/x_rdy_for_CombineTestResult")

    def test_training_keeps_background_semantics(self):
        self.assertTrue(render_pytorch_command(args(train=True, test=False), "/d", "/m", "/b").endswith(" 2>&1 & \n\n"))

    def test_retired_tf_classifier_launchers_are_not_present(self):
        root = Path(__file__).resolve().parents[1]
        retired = (
            "BertScript/run_classifier_script.bat",
            "BertScript/run_classifier_script_256.bat",
            "BertScript/run_classifier_script_256_test_for_Vis.bat",
            "BertScript/run_classifier_script_256_test_only.bat",
            "BertScript/run_classifier_script_PRCDOC_256.bat",
            "BertScript/run_classifier_script_Topic_256.bat",
            "BertScript/run_classifier_script_automatic_dynamic.bat",
            "BertScript/run_classifier_script_automatic_dynamic_template.txt",
            "BertScript/Test_Call_run_classifier.py",
            "BertScript/run_classifier.py",
            "BertScript/run_classifier - 複製.py",
            "BertScript/run_classifier_edit.py",
            "BertScript/run_classifier_try_freeze.py",
            "BertScript/run_classifier_with_tfhub.py",
            "BertScript/MultiGPU/run_classifier.py",
            "BertScript/MultiGPU/optimization.py",
        )
        for filename in retired:
            with self.subTest(filename=filename):
                self.assertFalse((root / filename).exists())
        self.assertTrue((root / "BertScript/TextClassification_transformers.py").is_file())

    def test_boundary_does_not_import_later_stages(self):
        tree = ast.parse(Path("BertScript/classifier_stage.py").read_text())
        names = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
        self.assertFalse(any("CombineTestResult" in name or "Test_result_Vis" in name for name in names))
