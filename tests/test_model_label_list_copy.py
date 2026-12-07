"""Real private-directory LabelList copy checks against production Stage 2 code."""
import ast
import io
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch


def load_copy_functions():
    # Isolate actual production definitions from GPU/SQL imports, not a mock
    # reimplementation. CopyModelRelatedFiles onlyLabelFile path is exercised.
    source = Path("BertScript/RunClassfier.py").read_text(encoding="utf-8")
    parsed = ast.parse(source)
    names = {"_read_label_list_for_copy", "_check_existing_label_list",
             "_copy_or_verify_label_list", "CopyModelRelatedFiles"}
    constants = {"_LABEL_LIST_NAME", "_LABEL_LIST_MAX_BYTES"}
    body = [node for node in parsed.body if
            (isinstance(node, ast.FunctionDef) and node.name in names)
            or (isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id in constants for t in node.targets))]
    env = {"os": os, "io": io, "stat": stat}
    exec(compile(ast.Module(body=body, type_ignores=[]), "RunClassfier.py", "exec"), env)
    return env, parsed


class LabelListCopyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src = Path(tmp.name) / "model"
        self.dst = Path(tmp.name) / "dataset"
        self.src.mkdir()
        self.dst.mkdir()
        self.s = self.src / "TopicAnalysis_LabelList.txt"
        self.d = self.dst / self.s.name
        self.s.write_bytes(b"Root\nChild\n")
        self.env, self.parsed = load_copy_functions()

    def copy(self):
        self.env["CopyModelRelatedFiles"](str(self.src), str(self.dst), onlyLabelFile=True)

    def test_missing_destination_copies_exact_bytes(self):
        self.copy()
        self.assertEqual(self.d.read_bytes(), self.s.read_bytes())

    def test_equivalent_existing_order_preserves_original_bytes(self):
        self.d.write_bytes(b" Root \r\nChild\r\n")
        before = self.d.stat().st_mtime_ns
        self.copy()
        self.assertEqual(self.d.read_bytes(), b" Root \r\nChild\r\n")
        self.assertEqual(self.d.stat().st_mtime_ns, before)

    def test_reordered_or_different_labels_rejected_without_overwrite(self):
        for raw in (b"Child\nRoot\n", b"Root\nOther\n", b"Root\nChild\nNew\n"):
            with self.subTest(raw=raw):
                self.d.write_bytes(raw)
                with self.assertRaisesRegex(ValueError, "INDEX_MISMATCH"):
                    self.copy()
                self.assertEqual(self.d.read_bytes(), raw)
                self.assertEqual(self.s.read_bytes(), b"Root\nChild\n")

    def test_missing_source_even_when_destination_exists(self):
        self.d.write_bytes(b"Root\nChild\n")
        self.s.unlink()
        with self.assertRaises(FileNotFoundError):
            self.copy()
        self.assertEqual(self.d.read_bytes(), b"Root\nChild\n")

    def test_invalid_source_never_creates_destination(self):
        for raw in (b"", b"Root\nRoot\n", b"Root\n\n", b"\xff", b"\xef\xbb\xbfRoot\n", b"A\x00\n"):
            with self.subTest(raw=raw):
                self.s.write_bytes(raw)
                with self.assertRaises(ValueError):
                    self.copy()
                self.assertFalse(self.d.exists())

    def test_invalid_destination_never_replaced(self):
        self.d.write_bytes(b"Root\nRoot\n")
        with self.assertRaises(ValueError):
            self.copy()
        self.assertEqual(self.d.read_bytes(), b"Root\nRoot\n")

    def test_competing_creator_preserved_and_mismatch_rejected(self):
        original = open
        def competitor(path, mode):
            if mode == "xb":
                self.d.write_bytes(b"Other\n")
            return original(path, mode)
        with patch.dict(self.env, {"open": competitor}):
            with self.assertRaisesRegex(ValueError, "INDEX_MISMATCH"):
                self.copy()
        self.assertEqual(self.d.read_bytes(), b"Other\n")

    def test_equivalent_competing_creator_preserved(self):
        original = open
        def competitor(path, mode):
            if mode == "xb":
                self.d.write_bytes(b"Root\r\nChild\r\n")
            return original(path, mode)
        with patch.dict(self.env, {"open": competitor}):
            self.copy()
        self.assertEqual(self.d.read_bytes(), b"Root\r\nChild\r\n")

    def test_oversize_source_rejected(self):
        with patch.dict(self.env, {"_LABEL_LIST_MAX_BYTES": 3}):
            with self.assertRaisesRegex(ValueError, "SIZE"):
                self.copy()
        self.assertFalse(self.d.exists())

    def test_non_regular_destination_rejected(self):
        self.d.mkdir()
        with self.assertRaisesRegex(ValueError, "NOT_REGULAR"):
            self.copy()
        self.assertTrue(self.d.is_dir())

    def test_model_label_preflight_remains_before_copy_and_dispatch(self):
        prepare = next(n for n in self.parsed.body if
                       isinstance(n, ast.FunctionDef) and n.name == "_prepare_classifier")
        calls = [n for n in ast.walk(prepare) if isinstance(n, ast.Call)
                 and isinstance(n.func, ast.Name)]
        checks = [n.lineno for n in calls if n.func.id == "_check_existing_label_list"]
        copies = [n.lineno for n in calls if n.func.id == "CopyModelRelatedFiles"
                  and any(k.arg == "onlyLabelFile" and isinstance(k.value, ast.Constant)
                          and k.value.value is True for k in n.keywords)]
        renders = [n.lineno for n in calls if n.func.id == "render_pytorch_command"]
        self.assertTrue(checks and copies and renders)
        self.assertLess(min(checks), min(copies))
        self.assertLess(min(copies), min(renders))


if __name__ == "__main__":
    unittest.main()
