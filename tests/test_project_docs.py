from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ProjectDocumentationTests(unittest.TestCase):
    def test_full_pipeline_smoke_profiles_and_issue_statuses_are_current(self):
        workflows = (ROOT / ".codex" / "workflows.md").read_text(encoding="utf-8")
        known_issues = (ROOT / ".codex" / "known_issues.md").read_text(encoding="utf-8")
        memory = (ROOT / ".codex" / "memory.md").read_text(encoding="utf-8")

        for opt_in in ["TCP_RUN_FULL_PIPELINE_SMOKE", "TCP_RUN_REAL_PIPELINE_SMOKE"]:
            self.assertIn(opt_in, workflows)
        self.assertIn(
            "python -m compileall TCFMain.py TCF_Params DatasetConverter BertScript text_category_profiler",
            workflows,
        )
        for issue in ["KI-003", "KI-002"]:
            self.assertIn(issue, known_issues)
            self.assertIn(issue, memory)
        self.assertRegex(known_issues, r"`KI-003`[^\n]*\| Open \|")
        self.assertNotRegex(known_issues, r"`KI-002`[^\n]*\| Open \|")
        self.assertRegex(known_issues, r"Recently Resolved[\s\S]*`KI-002`")

    def test_dash_runtime_acceptance_keeps_unverified_ui_work_open(self):
        known_issues = (ROOT / ".codex" / "known_issues.md").read_text(
            encoding="utf-8",
        )
        memory = (ROOT / ".codex" / "memory.md").read_text(
            encoding="utf-8",
        )
        open_section = known_issues.split("## Open Issues", 1)[1].split(
            "## Recently Resolved", 1
        )[0]
        resolved_section = known_issues.split("## Recently Resolved", 1)[1]
        self.assertNotIn("| `KI-007` |", open_section)
        self.assertIn("| `KI-007` |", resolved_section)
        self.assertIn("| `KI-008` |", open_section)
        self.assertIn("| `KI-003` |", open_section)
        self.assertIn("KI-007 Dash import/startup blocker is Resolved", memory)
        self.assertIn("KI-008", memory)

    def test_current_focus_bounded_and_historical_handoffs_preserved(self):
        memory = (ROOT / ".codex" / "memory.md").read_text(encoding="utf-8")
        current = memory.split("## Current Focus", 1)[1].split(
            "## Durable Outcomes", 1
        )[0]
        items = [line for line in current.splitlines() if line.startswith("- ")]
        self.assertGreaterEqual(len(items), 1)
        self.assertLessEqual(len(items), 10, "Current Focus is not a PR activity log")
        self.assertLessEqual(len(memory.encode("utf-8")), 24 * 1024)
        archive_path = (
            ROOT / ".codex" / "archive"
            / "memory-focus-history-2026-10-31.md"
        )
        archive = archive_path.read_text(encoding="utf-8")
        index = (ROOT / ".codex" / "archive" / "README.md").read_text(
            encoding="utf-8"
        )
        self.assertIn(archive_path.name, index)
        self.assertIn("Historical Current Focus", archive)
        self.assertIn("PR #165", archive)
        self.assertIn("PR #162", archive)
        self.assertIn("KI-003", memory)
        self.assertIn("KI-008", memory)
        self.assertIn("KI-006", memory)
        self.assertIn("BL-001", memory)
        self.assertIn("BL-002", memory)


    def test_codex_contract_tables_keep_each_row_on_its_own_line(self):
        for path in (".codex/workflows.md", ".codex/contracts.md"):
            with self.subTest(path=path):
                text = (ROOT / path).read_text(encoding="utf-8")
                self.assertNotIn("|\\n|", text, "Literal \\n escaped table separator")

    def test_known_issues_agrees_with_lightweight_smoke_command(self):
        known_issues = (ROOT / ".codex" / "known_issues.md").read_text(encoding="utf-8")

        self.assertIn("python -m unittest discover -s tests", known_issues)
        self.assertNotIn("沒有已確認的安裝、lint、test 或 smoke test 命令", known_issues)

    def test_root_requirements_exists_with_core_sections(self):
        requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        for expected in [
            "numpy",
            "pandas",
            "dash",
            "torch",
            "transformers",
        ]:
            self.assertIn(expected, requirements)

    def test_readme_documents_install_and_lightweight_tests(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("python -m pip install -r requirements.txt", readme)
        for model in ("PytorchMMBERT", "PytorchXLM", "PytorchRBTL3"):
            self.assertIn(model, readme)
        self.assertIn("TF15Bert 已退役", readme)
        self.assertIn("python -m unittest discover -s tests", readme)
        self.assertIn("完整 `python TCFMain.py ...` 流程仍需本機資料", readme)

    def test_readme_example_port_is_valid_and_acceptance_is_not_production(self):
        import re
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        # Guard against the former invalid 8099999 example. More important,
        # do not invite operators to run a mutating production command with
        # an unbindable TCP port, or mistake private preflight for deployment.
        self.assertNotIn("-p 8099999", readme)
        example_ports = [
            int(match) for match in re.findall(r"-p (\d+)", readme)
        ]
        self.assertTrue(example_ports)
        self.assertTrue(all(1 <= p <= 65535 for p in example_ports))
        self.assertIn("run-bl001-sqlite-release-preflight.bat", readme)
        self.assertIn("PASS_PARTIAL_NO_REAL_MODEL", readme)
        self.assertIn("不代表故障或可刪除", readme)
        self.assertIn("不是唯讀命令", readme)

    def test_readme_presents_scoring_recommendation_methodology(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        asset = ROOT / "docs" / "assets" / "text-scoring-recommendation.svg"

        self.assertIn("docs/assets/text-scoring-recommendation.svg", readme)
        for concept in ["切片策略", "評分治理", "文件彙總", "推薦決策"]:
            self.assertIn(concept, readme)
        self.assertTrue(asset.is_file())

    def test_readme_presents_dataset_optimization_loop(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        asset = ROOT / "docs" / "assets" / "dataset-optimization-loop.svg"

        self.assertIn("docs/assets/dataset-optimization-loop.svg", readme)
        self.assertIn("TextClassificationDatasetOptimization/", readme)
        for concept in ["覆蓋盤點", "即時議題查核", "Taxonomy 治理", "正文資料化", "品質閉環"]:
            self.assertIn(concept, readme)
        self.assertTrue(asset.is_file())

    def test_readme_keeps_core_content_expanded(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")

        self.assertNotIn("<details>", readme)
        self.assertNotIn("<summary>", readme)
        self.assertIn("### 功能特色", readme)


if __name__ == "__main__":
    unittest.main()
