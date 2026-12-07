import argparse
import importlib.util
import os
from pathlib import Path
import runpy
import subprocess as stdlib_subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def _module(name, **attributes):
    module = types.ModuleType(name)
    vars(module).update(attributes)
    return module


def default_args(**overrides):
    values = dict(
        train=False, test=True, task="", ExecutionTime="20260915120000",
        WeiTechworkIDPath="", WeiTechWorkPoolPATH="", WeiTechworkID="",
        WeiTechFormatInputPATH="", WeiTechFormatOutputPATH="",
        WeiTechFormatSepWorkPool=False, TRVWebHost=True,
        RemoveBertDataDir=False,
        doctor=False, self_test=None, require_cuda=False,
    )
    values.update(overrides)
    return argparse.Namespace(**values)


class RecordingPicker:
    calls = []

    def __init__(self, args, rdy_for_stage):
        self.args = args
        self.stage = rdy_for_stage

    def proc(self):
        self.calls.append(self.stage)
        return self.args._dataset_dir, self.args._output_dir


def fake_modules(args=None, completed_codes=None, trace=None):
    args = args or default_args()
    trace = trace if trace is not None else []
    codes = iter(completed_codes or [])

    def subprocess_run(command, shell, check):
        trace.append(("command", command, shell, check))
        return types.SimpleNamespace(returncode=next(codes, 0))

    def forward(namespace):
        ignored = {"_dataset_dir", "_output_dir", "doctor", "self_test", "require_cuda"}
        return "".join(f" --{key} {value}" for key, value in vars(namespace).items()
                       if value != "" and key not in ignored)

    no_op = lambda *a, **k: None
    # A Windows platform.system() call may lazily use multiple functions
    # from subprocess; mirror the complete stdlib surface in this fixture
    # and replace ONLY run() to intercept the root pipeline invocation.
    subprocess_stub = types.ModuleType("subprocess")
    subprocess_stub.__dict__.update(vars(stdlib_subprocess))
    subprocess_stub.run = subprocess_run
    return {
        "setproctitle": _module("setproctitle", setproctitle=no_op),
        "subprocess": subprocess_stub,
        "TCF_Params.TCFParameters": _module(
            "TCFParameters", setArguments=lambda: args,
            planArguments=lambda *unused: types.SimpleNamespace(args=args),
            activateArguments=lambda plan: plan.args, WorkPoolROOT="WorkPool",
            BertClassfierPath="BertScript",
            FinalOfferedOutputFNrePatList=["^DFPreambleCols_df_ALL.*",
                                          "dataset_total_with_filename_FixedTest.sql3",
                                          "test.sql3", "test.tsv"],
        ),
        "text_category_profiler.core.utilities": _module(
            "utilities", OSWALK=lambda path: [], MKDIR=no_op,
            ShowElapsedTime=no_op, exit_program=lambda: trace.append(("exit",)),
            chownPath=no_op,
        ),
        "text_category_profiler.core.conformer": _module(
            "conformer", HybridConformer=lambda **kwargs: types.SimpleNamespace(proc=no_op)
        ),
        "text_category_profiler.pipeline.TCF_utils": _module(
            "TCF_utils", BackupAIPredictResultAndDelTempFile=no_op,
            convert_to_args_str=forward, datasetDirOutputDirPickers=RecordingPicker,
        ),
        "text_category_profiler.pipeline.DataConverter_utils": _module(
            "DataConverter_utils", CheckDatasetFiles=lambda path: {"test": True},
            RawAndPredictionMerger=lambda **kwargs: types.SimpleNamespace(
                proc=lambda: trace.append(("merge",))
            ),
        ),
        "text_category_profiler.concurrency.MP_utils": _module(
            "MP_utils", MPlogger=lambda **kwargs: types.SimpleNamespace(logW=no_op)
        ),
        "text_category_profiler.core.log_display": _module(
            "log_display", **{name: no_op for name in
            ("info", "print_args_summary", "print_command", "stage_banner",
             "stage_done", "stage_failed", "warning")}
        ),
    }


def load_main(args=None, completed_codes=None, trace=None):
    name = "_phase0_tcf_main"
    spec = importlib.util.spec_from_file_location(name, ROOT / "TCFMain.py")
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, fake_modules(args, completed_codes, trace)):
        spec.loader.exec_module(module)
    return module


class RootPipelineCharacterizationTests(unittest.TestCase):
    def setUp(self):
        RecordingPicker.calls = []

    def test_root_dll_path_check_happens_before_runtime_activation(self):
        actions = []
        module = load_main(args=default_args(test=True))
        module.sanitize_windows_dot_path = lambda: actions.append("sanitize") or 2
        def reject():
            actions.append("preflight")
            raise RuntimeError("TULIP_WINDOWS_PATH_RELATIVE")
        module.preflight_windows_dll_path = reject
        module.activateArguments = lambda plan: actions.append("ACTIVATE")
        with self.assertRaisesRegex(
            RuntimeError, "TULIP_WINDOWS_PATH_RELATIVE"
        ):
            module.main([])
        self.assertEqual(actions, ["sanitize", "preflight"])

    def test_root_training_only_mode_skips_tulip_dll_check(self):
        module = load_main(args=default_args(test=False))
        module.sanitize_windows_dot_path = lambda: self.fail(
            "training-only mode must not change PATH"
        )
        module.preflight_windows_dll_path = lambda: self.fail(
            "training-only mode must not preflight optional Tulip"
        )
        module.activateArguments = lambda plan: (_ for _ in ()).throw(
            RuntimeError("runtime activated")
        )
        with self.assertRaisesRegex(RuntimeError, "runtime activated"):
            module.main([])

    def test_root_no_longer_rewrites_dot_as_relative_backslash_dot(self):
        source = (ROOT / "TCFMain.py").read_text(encoding="utf-8")
        tree = __import__("ast").parse(source)
        self.assertNotIn("os.environ['PATH'].replace", source)
        root = next(node for node in tree.body
                    if isinstance(node, __import__("ast").FunctionDef)
                    and node.name == "main")
        checks = [
            node for node in __import__("ast").walk(root)
            if isinstance(node, __import__("ast").Call)
            and isinstance(node.func, __import__("ast").Name)
        ]
        names = [node.func.id for node in checks]
        self.assertIn("sanitize_windows_dot_path", names)
        self.assertIn("preflight_windows_dll_path", names)
        self.assertIn("activateArguments", names)

    def test_run_stage_command_uses_legacy_shell_flags(self):
        trace = []
        module = load_main(trace=trace)
        module.run_stage_command("python stage.py --path a b", "stage")
        self.assertEqual([("command", "python stage.py --path a b", True, False)], trace)

    def test_prepared_argument_vector_disables_shell(self):
        trace = []
        module = load_main(trace=trace)
        argv = ("python", "stage.py", "--TopicTreeDir=folder with spaces & literal")
        module.run_stage_command(argv, "stage")
        self.assertEqual([("command", argv, False, False)], trace)

    def test_explicit_keyboard_interrupt_records_stage_and_preserves_exception(self):
        with tempfile.TemporaryDirectory() as temp:
            trace = []
            args = default_args(_dataset_dir=temp, _output_dir=temp)
            module = load_main(args, trace=trace)
            evidence = []
            module.record_operator_interrupt = lambda stage: evidence.append(stage) or (
                Path(temp) / "logs" / "tcf_operator_interruptions.jsonl"
            )

            def stage_command(command, stage):
                trace.append(("stage_called", stage))
                if stage == "Test_result_Vis":
                    raise KeyboardInterrupt()

            module.run_stage_command = stage_command
            with self.assertRaises(KeyboardInterrupt):
                module.main([])
            self.assertEqual(
                [("stage_called", "DataConverter"),
                 ("stage_called", "RunClassfier"),
                 ("stage_called", "CombineTestResult"),
                 ("stage_called", "Test_result_Vis")],
                [x for x in trace if x[0] == "stage_called"],
            )
            self.assertEqual(evidence, ["TestResultVis"])

    def test_subprocess_nonzero_code_never_masquerades_as_ctrl_c(self):
        with tempfile.TemporaryDirectory() as temp:
            args = default_args(_dataset_dir=temp, _output_dir=temp)
            module = load_main(args, completed_codes=[130])
            module.record_operator_interrupt = lambda stage: self.fail(
                "child subprocess nonzero is not a confirmed operator Ctrl+C"
            )
            with self.assertRaisesRegex(
                RuntimeError, "exit code 130"
            ) as caught:
                module.main([])
            self.assertIn("operator interruption UNCONFIRMED", str(caught.exception))

    def test_regular_pipeline_success_never_creates_interrupt_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            args = default_args(_dataset_dir=temp, _output_dir=temp)
            module = load_main(args)
            module.record_operator_interrupt = lambda stage: self.fail(
                "normal success must not create interruption evidence"
            )
            self.assertEqual(module.main([]), 0)

    def test_nonzero_stage_aborts_with_command_and_code(self):
        trace = []
        module = load_main(completed_codes=[7], trace=trace)
        with self.assertRaisesRegex(RuntimeError, r"stage failed with exit code 7.*python bad.py"):
            module.run_stage_command("python bad.py", "stage")
        self.assertEqual(1, len(trace))

    def test_canonical_stage_order_for_test_run(self):
        trace = []
        with tempfile.TemporaryDirectory() as temp:
            args = default_args(_dataset_dir=temp, _output_dir=temp)
            with patch.dict(sys.modules, fake_modules(args, trace=trace)):
                runpy.run_path(str(ROOT / "TCFMain.py"), run_name="__main__")
        prefixes = [entry[1].split(" --", 1)[0] for entry in trace if entry[0] == "command"]
        self.assertEqual([
            "python DatasetConverter/DataConverter.py",
            "python BertScript/RunClassfier.py",
            "python BertScript/CombineTestResult.py",
            "python BertScript/Test_result_Vis.py",
        ], prefixes)

    def test_doctor_exits_before_activation_and_pipeline_execution(self):
        trace = []
        args = default_args(doctor=True)
        modules = fake_modules(args, trace=trace)
        parameters = modules["TCF_Params.TCFParameters"]
        parameters.activateArguments = lambda plan: self.fail(
            "doctor must not activate pipeline runtime"
        )
        modules["text_category_profiler.diagnostics"] = _module(
            "diagnostics", run_doctor=lambda selected: trace.append(
                ("doctor", selected.ModelType if hasattr(selected, "ModelType") else "selected")
            ) or 0,
        )
        with patch.dict(sys.modules, modules):
            runpy.run_path(str(ROOT / "TCFMain.py"), run_name="__main__")
        self.assertEqual([("doctor", "selected")], trace)

    def test_self_test_exits_before_activation_and_pipeline_execution(self):
        for profile in ("isolated", "real"):
            with self.subTest(profile=profile):
                trace = []
                args = default_args(self_test=profile)
                modules = fake_modules(args, trace=trace)
                modules["TCF_Params.TCFParameters"].activateArguments = lambda plan: self.fail(
                    "self-test must not activate pipeline runtime")
                modules["text_category_profiler.diagnostics"] = _module(
                    "diagnostics", run_self_test=lambda selected: trace.append(
                        ("self-test", selected.self_test)) or 0,
                )
                with patch.dict(sys.modules, modules):
                    runpy.run_path(str(ROOT / "TCFMain.py"), run_name="__main__")
                self.assertEqual([("self-test", profile)], trace)

    def test_article_analysis_is_skipped_when_test_false(self):
        trace = []
        with tempfile.TemporaryDirectory() as temp:
            args = default_args(test=False, _dataset_dir=temp, _output_dir=temp)
            with patch.dict(sys.modules, fake_modules(args, trace=trace)):
                runpy.run_path(str(ROOT / "TCFMain.py"), run_name="__main__")
        self.assertEqual(2, sum(entry[0] == "command" for entry in trace))

    def test_sdsms_merge_is_conditional(self):
        for task, expected in (("", 0), ("SDSMS", 1), ("SDSMS_Prediction", 1)):
            with self.subTest(task=task), tempfile.TemporaryDirectory() as temp:
                trace = []
                args = default_args(task=task, _dataset_dir=temp, _output_dir=temp)
                module = load_main(args, trace=trace)
                module.ArticleAnalysis(args, {"start": 0})
                self.assertEqual(expected, trace.count(("merge",)))

    def test_stage_command_prefixes_and_forwarding(self):
        trace = []
        with tempfile.TemporaryDirectory() as temp:
            args = default_args(task="BDS", _dataset_dir=temp, _output_dir=temp)
            module = load_main(args, trace=trace)
            module.DataConvert(args, {"start": 0})
            module.RunClassfier(args, {"start": 0})
            module.CombineTestResult(args, {"start": 0})
        commands = [entry[1] for entry in trace]
        forwarded = " --train False --test True --task BDS --ExecutionTime 20260915120000 --WeiTechFormatSepWorkPool False --TRVWebHost True --RemoveBertDataDir False"
        self.assertEqual([
            "python DatasetConverter/DataConverter.py" + forwarded,
            "python BertScript/RunClassfier.py" + forwarded,
            "python BertScript/CombineTestResult.py" + forwarded,
        ], commands)

    def test_visualization_runs_once_and_forwards_weitech_arguments(self):
        trace = []
        args = default_args(
            WeiTechFormatInputPATH="input-path",
            WeiTechFormatOutputPATH="output-path",
            WeiTechFormatSepWorkPool=True,
        )
        module = load_main(args, trace=trace)
        module.TestResultVis(args, {"start": 0})
        commands = [entry[1] for entry in trace]
        self.assertEqual(1, len(commands))
        self.assertIn(" --WeiTechFormatInputPATH input-path", commands[0])
        self.assertIn(" --WeiTechFormatOutputPATH output-path", commands[0])
        self.assertIn(" --WeiTechFormatSepWorkPool True", commands[0])

    def test_nonzero_aborts_before_downstream_stage(self):
        trace = []
        with tempfile.TemporaryDirectory() as temp:
            args = default_args(_dataset_dir=temp, _output_dir=temp)
            with patch.dict(sys.modules, fake_modules(args, [3], trace)):
                with self.assertRaises(RuntimeError):
                    runpy.run_path(str(ROOT / "TCFMain.py"), run_name="__main__")
        self.assertEqual(1, sum(entry[0] == "command" for entry in trace))

    def test_contract_assertions_detect_controlled_trace_drift(self):
        expected = ["DataConverter", "RunClassfier", "CombineTestResult", "Vis"]
        drifts = [
            ["RunClassfier", "DataConverter", "CombineTestResult", "Vis"],
            ["DataConverter", "RunClassfier", "CombineTestResult", "Vis", "Vis"],
            ["DataConverter", "RunClassfier", "CombineChanged", "Vis"],
        ]
        for drift in drifts:
            with self.subTest(drift=drift), self.assertRaises(AssertionError):
                self.assertEqual(expected, drift)


if __name__ == "__main__":
    unittest.main()
