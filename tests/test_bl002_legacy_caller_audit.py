"""Synthetic regression tests for the ATEI caller evidence tool."""
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.bl002_legacy_caller_audit import audit, in_scope, role, scan


class LegacyCallerAuditTests(unittest.TestCase):
    def test_imports_relative_and_literals(self):
        rows, error = scan("BertScript/example.py",
            "from . import article_text_review\n"
            "from BertScript.class_table_ai_proposals import main\n"
            "import article_ollama_review\n"
            "importlib.import_module('BertScript.article_semantic_review')\n"
            "importlib.import_module(variable)\n"
            "# article_relevance_review\n")
        self.assertIsNone(error)
        pairs = {(x["kind"], x["target"]) for x in rows}
        self.assertIn(("import_candidate", "article_text_review"), pairs)
        self.assertIn(("import_candidate", "class_table_ai_proposals"), pairs)
        self.assertIn(("import_candidate", "article_ollama_review"), pairs)
        self.assertIn(("loader_literal_candidate", "article_semantic_review"), pairs)
        self.assertIn(("unresolved_loader_candidate", ""), pairs)
        self.assertIn(("text_candidate", "article_relevance_review"), pairs)
        self.assertNotIn(("import_candidate", "article_relevance_review"), pairs)

    def test_path_loader_uses_second_argument(self):
        rows, _ = scan("demo.py",
            "importlib.util.spec_from_file_location('name', 'BertScript/article_text_review.py')")
        self.assertTrue(any(x["kind"] == "loader_literal_candidate" for x in rows))

    def test_scope_and_roles(self):
        self.assertFalse(in_scope("BertScript/TRV_deploy/example.py"))
        self.assertFalse(in_scope("vendor/example.py"))
        self.assertFalse(in_scope(".codex/archive/example.md"))
        self.assertFalse(in_scope("ClassesTree/data/ClassTable.csv"))
        self.assertTrue(in_scope(".github/workflows/class-table-metadata.yml"))
        self.assertTrue(in_scope("run.bat"))
        self.assertEqual(role("BertScript/article_text_review.py"), "retained_provider")
        self.assertEqual(role("tests/test_legacy.py"), "test_or_experiment")
        self.assertEqual(role(".github/workflows/example.yml"), "ci")

    def test_non_python_and_broken_python(self):
        rows, error = scan("run.bat", "python -m BertScript.class_table_ai_proposals")
        self.assertIsNone(error)
        self.assertEqual([x["kind"] for x in rows], ["text_candidate"])
        rows, error = scan("bad.py", "# article_text_review\nif :")
        self.assertEqual(error, "SyntaxError")
        self.assertEqual(rows[0]["kind"], "text_candidate")

    def test_committed_snapshot_not_worktree(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def git(*args):
                subprocess.run(["git", *args], cwd=root, check=True,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            git("init")
            p = root / "demo.py"
            p.write_text("import article_text_review\n", encoding="utf-8")
            (root / "dataset.csv").write_text("class_table_ai_proposals", encoding="utf-8")
            git("add", ".")
            git("-c", "user.name=Audit", "-c", "user.email=audit@example.invalid",
                "commit", "-m", "fixture")
            p.write_text("import article_ollama_review\n", encoding="utf-8")
            report = audit(root)
            self.assertEqual(report["scanned"], 1)
            self.assertEqual(report["errors"], [])
            self.assertEqual({x["target"] for x in report["candidates"]}, {"article_text_review"})
            self.assertFalse(report["external_callers_verified"])
            self.assertFalse(report["removal_authorized"])


if __name__ == "__main__":
    unittest.main()
