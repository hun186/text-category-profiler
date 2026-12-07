import argparse
import sys
from dataclasses import FrozenInstanceError
import unittest

from text_category_profiler.pipeline.commands import (
    StageCommand,
    classifier_command,
    combine_command,
    dataset_command,
    visualization_command,
)


def forwarding_args(**overrides):
    values = dict(
        train=False,
        test=True,
        task="BDS",
        FixedTestFileBound=0,
        optional=None,
        modelDir="directory with spaces",
        WeiTechFormatInputPATH="",
        WeiTechFormatOutputPATH="",
        WeiTechFormatSepWorkPool=False,
    )
    values.update(overrides)
    return argparse.Namespace(**values)


FORWARDED = (
    " --train False --test True --task BDS --FixedTestFileBound 0"
    " --optional None --modelDir directory with spaces"
    " --WeiTechFormatSepWorkPool False"
)


class StageCommandTests(unittest.TestCase):
    def test_stage_command_is_frozen_and_renders_literal_components(self):
        command = StageCommand(
            stage="example", executable="python", script="stage.py",
            forwarded_args=" --flag False", suffixes=(" -extra 0",),
        )
        self.assertEqual(
            "python stage.py --flag False -extra 0", command.render_shell()
        )
        with self.assertRaises(FrozenInstanceError):
            command.stage = "changed"

    def test_dataset_command_matches_characterized_shell_string(self):
        self.assertEqual(
            "python DatasetConverter/DataConverter.py" + FORWARDED,
            dataset_command(forwarding_args()).render_shell(),
        )

    def test_classifier_command_matches_characterized_shell_string(self):
        self.assertEqual(
            "python BertScript/RunClassfier.py" + FORWARDED,
            classifier_command(forwarding_args()).render_shell(),
        )

    def test_combine_command_matches_characterized_shell_string(self):
        self.assertEqual(
            "python BertScript/CombineTestResult.py" + FORWARDED,
            combine_command(forwarding_args()).render_shell(),
        )

    def test_visualization_command_forwards_namespace_once(self):
        command = visualization_command(forwarding_args())
        self.assertEqual(
            "python BertScript/Test_result_Vis.py" + FORWARDED,
            command.render_shell(),
        )

    def test_prepared_invocations_preserve_literal_windows_paths_and_skip_root_flags(self):
        path = r"C:\\Work Folder\\分類 & (資料) %PATH% !"
        args = forwarding_args(PreparedTaxonomy=True, TopicTreeDir=path,
            TopicTreeFiles="TopicTree.csv,TopicTree_AK4.csv",
            doctor=False, self_test=None, require_cuda=False)
        for factory in (dataset_command, classifier_command, combine_command, visualization_command):
            with self.subTest(factory=factory.__name__):
                command = factory(args)
                argv = command.invocation(args)
                self.assertEqual(argv[:2], (sys.executable, command.script))
                self.assertIn("--TopicTreeDir=" + path, argv)
                self.assertIn("--PreparedTaxonomy=True", argv)
                self.assertIn("--modelDir=directory with spaces", argv)
                self.assertFalse(any(x.startswith(("--doctor=", "--self_test=", "--require_cuda="))
                                     for x in argv))

    def test_local_only_invocation_keeps_characterized_shell_string(self):
        args = forwarding_args()
        command = dataset_command(args)
        self.assertEqual(command.invocation(args), command.render_shell())

    def test_visualization_command_forwards_weitech_options(self):
        args = forwarding_args(
            WeiTechFormatInputPATH="input path",
            WeiTechFormatOutputPATH="output path",
            WeiTechFormatSepWorkPool="separate pool",
        )
        forwarded = (
            " --train False --test True --task BDS --FixedTestFileBound 0"
            " --optional None --modelDir directory with spaces"
            " --WeiTechFormatInputPATH input path"
            " --WeiTechFormatOutputPATH output path"
            " --WeiTechFormatSepWorkPool separate pool"
        )
        command = visualization_command(args)
        self.assertEqual(
            "python BertScript/Test_result_Vis.py" + forwarded,
            command.render_shell(),
        )


if __name__ == "__main__":
    unittest.main()
