"""Isolated, dependency-free regression of BL-001 duplicate-provider evidence."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.bl001_duplicate_provider_audit import (
    FAMILIES, ROOT, _public_definitions, _source_imports, audit,
)


class DuplicateProviderEvidenceTests(unittest.TestCase):
    def test_three_real_families_remain_structurally_distinct(self):
        report = audit(ROOT, [])
        self.assertEqual(report["family_count"], 3)
        self.assertEqual(report["provider_count"], 9)
        self.assertFalse(report["runtime_verified"])
        self.assertFalse(report["external_callers_verified"])
        self.assertEqual([x["family"] for x in report["families"]],
                         ["df_utils", "MP_utils", "utilities"])
        for family in report["families"]:
            self.assertEqual(len(family["versions"]), 3)
            self.assertEqual(family["versions"][0]["role"], "package_domain_owner")
            self.assertFalse(family["safe_to_consolidate"])
            self.assertFalse(family["source_bytes_all_identical"])
            for row in family["versions"]:
                self.assertTrue(row["sha256"])
                self.assertGreater(row["byte_length"], 0)
                self.assertFalse(row["runtime_authority_verified"])
        self.assertIn(
            "dfOutputer",
            next(x for x in report["families"] if x["family"] == "df_utils")[
                "common_public_definitions"
            ],
        )

    def test_ast_comparison_and_scoped_import_matches_without_importing_targets(self):
        names = {
            "text_category_profiler.data.df_utils",
            "DatasetConverter.df_utils",
        }
        self.assertEqual(
            _source_imports(
                "from DatasetConverter import df_utils\n"
                "import text_category_profiler.data.df_utils\n"
                "x = 'DatasetConverter.df_utils'\n",
                names,
            ),
            names,
        )
        self.assertEqual(
            _source_imports("importlib.import_module('DatasetConverter.df_utils')\n", names),
            set(),
        )
        import ast
        parsed = ast.parse("def public(): pass\ndef _private(): pass\nclass Example: pass\n")
        self.assertEqual(set(_public_definitions(parsed)), {"public", "Example"})

    def test_missing_registered_provider_fails_closed(self):
        with TemporaryDirectory() as temp:
            with self.assertRaisesRegex(AssertionError, "provider source missing"):
                audit(Path(temp), [])

    def test_in_repository_explicit_callers_are_labeled_not_runtime_verified(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            for paths in FAMILIES.values():
                for path in paths:
                    dest = root / path
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_text("def shared(): return 1\n", encoding="utf-8")
            caller = root / "TCFMain.py"
            caller.write_text(
                "from text_category_profiler.data.df_utils import shared\n",
                encoding="utf-8",
            )
            report = audit(root, ["TCFMain.py"])
            row = next(x for x in report["families"] if x["family"] == "df_utils")
            self.assertEqual(row["versions"][0]["explicit_first_party_import_sources"],
                             ["TCFMain.py"])
            self.assertEqual(row["versions"][1]["explicit_first_party_import_sources"],
                             [])
            self.assertTrue(row["source_bytes_all_identical"])
            self.assertEqual(row["all_versions_ast_identical_definitions"], ["shared"])
            self.assertFalse(row["safe_to_consolidate"])

    def test_corrupt_caller_is_not_ignored(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "bad.py"
            source.write_text("from \n", encoding="utf-8")
            with self.assertRaisesRegex(AssertionError, "caller syntax errors"):
                audit(root, ["bad.py"])

    def test_schema_is_json_serializable_without_runtime_evidence(self):
        report = audit(ROOT, [])
        decoded = json.loads(json.dumps(report))
        self.assertFalse(decoded["runtime_verified"])
        self.assertTrue(any("external" in s.lower() for s in decoded["limitations"]))


class SharedCollectionHelperTests(unittest.TestCase):
    def exports(self, provider):
        import ast
        tree = ast.parse((ROOT / provider).read_text(encoding="utf-8-sig"))
        nodes = [node for node in tree.body if (
            isinstance(node, ast.ImportFrom)
            and node.module == "text_category_profiler.core.collection_utils"
        ) or (
            isinstance(node, ast.FunctionDef) and node.name == "ListDiff"
        )]
        scope = {}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), provider, "exec"),
             scope)
        return scope

    def test_all_three_providers_share_ordered_unique_and_intersection(self):
        from text_category_profiler.core import collection_utils as shared
        for provider in FAMILIES["utilities"]:
            with self.subTest(provider=provider):
                exports = self.exports(provider)
                self.assertIs(exports["UniqueList"], shared.UniqueList)
                self.assertIs(exports["ListCap"], shared.ListCap)
                original = [[1], [2], [1], {"a": 1}, {"a": 1}]
                result = exports["UniqueList"](InputList=iter(original))
                self.assertEqual(result, [[1], [2], {"a": 1}])
                self.assertIs(result[0], original[0])
                self.assertEqual(set(exports["ListCap"](List1=[1, 2, 2], List2=[2, 3])), {2})
                self.assertEqual(exports["UniqueList"]([]), [])
                with self.assertRaises(TypeError):
                    exports["ListCap"]([[1]], [[1]])

    def test_difference_preserves_order_duplicates_and_dataset_logging(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from text_category_profiler.core import collection_utils as shared
        for provider in FAMILIES["utilities"]:
            with self.subTest(provider=provider):
                exports = self.exports(provider)
                out = StringIO()
                with redirect_stdout(out):
                    result = exports["ListDiff"](List1=[3, 1, 3, 2], List2=[1])
                self.assertEqual(result, [3, 3, 2])
                if provider == "DatasetConverter/old_utilities.py":
                    self.assertIsNot(exports["ListDiff"], shared.ListDiff)
                    self.assertEqual(out.getvalue(), "List1, List2 [3, 1, 3, 2] [1]\n")
                else:
                    self.assertIs(exports["ListDiff"], shared.ListDiff)
                    self.assertEqual(out.getvalue(), "")


class SharedHashContractTests(unittest.TestCase):
    def legacy_function(self, provider, hashlib):
        import ast
        name = "hasher" if provider.startswith("text_category_profiler/") else "hash"
        tree = ast.parse((ROOT / provider).read_text(encoding="utf-8-sig"))
        nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                 and node.name == name]
        self.assertEqual(len(nodes), 1)
        scope = {"hashlib": hashlib}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), provider, "exec"), scope)
        return scope[name]

    def test_digest_values_and_legacy_failure_behavior(self):
        import hashlib
        for provider in FAMILIES["utilities"]:
            with self.subTest(provider=provider):
                fn = self.legacy_function(provider, hashlib)
                self.assertEqual(fn("中文"), hashlib.sha512("中文".encode()).hexdigest())
                for method in ("sha1", "sha256", "sha512", "md5"):
                    self.assertEqual(fn(b"abc", method=method),
                                     getattr(hashlib, method)(b"abc").hexdigest())
                    self.assertEqual(fn(bytearray(b"abc"), method),
                                     getattr(hashlib, method)(b"abc").hexdigest())
                self.assertIsNone(fn(None))
                with self.assertRaises(AttributeError):
                    fn(None, "unknown_algorithm")
                with self.assertRaises(AttributeError):
                    fn(123)
                with self.assertRaises(TypeError):
                    fn(b"abc", "shake_128")

    def test_wrappers_delegate_with_original_algorithm_provider(self):
        import hashlib
        from unittest.mock import patch
        for provider in FAMILIES["utilities"]:
            fn = self.legacy_function(provider, hashlib)
            with patch("text_category_profiler.core.hashing.digest", return_value="sentinel") as shared:
                self.assertEqual(fn(data="abc", method="sha256"), "sentinel")
                shared.assert_called_once_with("abc", "sha256", hashlib)


class SharedTimingAndSliceTests(unittest.TestCase):
    def exports(self, provider, clock):
        import ast
        import math
        tree = ast.parse((ROOT / provider).read_text(encoding="utf-8-sig"))
        nodes = [node for node in tree.body if (
            isinstance(node, ast.FunctionDef)
            and node.name in ("timeNow", "ShowElapsedTime", "wrap", "OffsetWrap")
        ) or (
            isinstance(node, ast.ImportFrom)
            and node.module == "text_category_profiler.core.collection_utils"
        )]
        scope = {"time": clock, "math": math}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), provider, "exec"),
             scope)
        return scope

    def test_time_format_and_distinct_elapsed_contracts(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from unittest.mock import Mock
        clock = Mock()
        clock.localtime.return_value = "local"
        clock.strftime.return_value = "stamp"
        clock.time.return_value = 15.25
        for provider in FAMILIES["utilities"]:
            with self.subTest(provider=provider):
                api = self.exports(provider, clock)
                self.assertEqual(api["timeNow"](), "stamp")
                clock.strftime.assert_called_with("%Y%m%d%H%M%S", "local")
                self.assertEqual(api["timeNow"](FMT="%H:%M"), "stamp")
                clock.strftime.assert_called_with("%H:%M", "local")
                out = StringIO()
                with redirect_stdout(out):
                    result = api["ShowElapsedTime"](10)
                if provider.startswith("text_category_profiler/"):
                    self.assertEqual(result, 5.25)
                    self.assertEqual(out.getvalue(), "Elapsed time · 5.25 seconds\n")
                    self.assertIsNone(api["ShowElapsedTime"]())
                else:
                    self.assertIsNone(result)
                    self.assertEqual(out.getvalue(), "It has been passed for 5.2500 seconds\n")
                    with self.assertRaises(TypeError):
                        api["ShowElapsedTime"]()

    def test_slice_semantics_and_shared_implementations(self):
        from text_category_profiler.core import collection_utils as shared
        for provider in FAMILIES["utilities"]:
            with self.subTest(provider=provider):
                api = self.exports(provider, None)
                self.assertIs(api["OffsetWrap"], shared.OffsetWrap)
                self.assertEqual(api["OffsetWrap"]("甲乙丙丁戊", 2, 3),
                                 ["甲乙丙", "丙丁戊", "戊"])
                self.assertEqual(api["OffsetWrap"]([1, 2, 3], 1, 2),
                                 [[1, 2], [2, 3], [3]])
                self.assertEqual(api["OffsetWrap"]("abc", -1, 2), [])
                with self.assertRaises(ValueError):
                    api["OffsetWrap"]("abc", 0, 2)
                self.assertEqual(api["wrap"]("甲乙丙丁戊", 2), ["甲乙", "丙丁", "戊"])
                self.assertEqual(api["wrap"]("", 2), [])
                with self.assertRaises(ValueError):
                    api["wrap"]("abc", 0)
                if provider.startswith("text_category_profiler/"):
                    self.assertEqual(api["wrap"]("abcdef", 2, pieceUBD=1), ["ab"])
                else:
                    self.assertIs(api["wrap"], shared.wrap)
                    self.assertEqual(api["wrap"]("abc", -1), [])
                    with self.assertRaises(TypeError):
                        api["wrap"]("abc", 2, pieceUBD=1)


class SharedPatternMatchingTests(unittest.TestCase):
    def exports(self, path):
        import ast
        tree = ast.parse((ROOT / path).read_text(encoding="utf-8-sig"))
        nodes = [node for node in tree.body
                 if isinstance(node, ast.ImportFrom)
                 and node.module == "text_category_profiler.text.pattern_matching"]
        scope = {}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), path, "exec"), scope)
        return scope

    def providers(self):
        return ("DatasetConverter/old_utilities.py", "BertScript/utilities.py",
                "text_category_profiler/text/TextProcessor_utils.py")

    def test_literal_first_match_order_identity_and_no_match(self):
        from text_category_profiler.text import pattern_matching as shared
        for path in self.providers():
            with self.subTest(path=path):
                fn = self.exports(path)["CheckStringWithPatterns"]
                self.assertIs(fn, shared.CheckStringWithPatterns)
                self.assertEqual(fn(string="中文分類", PatternList=["分類", "中文"]),
                                 (True, "分類"))
                self.assertEqual(fn("Abc", ["abc"]), (False, None))
                self.assertEqual(fn("abc", ["", "abc"]), (True, ""))
                self.assertEqual(fn("abc", iter(())), (False, None))
                with self.assertRaises(TypeError):
                    fn("abc", [None])

    def test_regex_keeps_key_order_match_not_search_and_errors(self):
        import re
        from text_category_profiler.text import pattern_matching as shared
        for path in self.providers():
            with self.subTest(path=path):
                fn = self.exports(path)["CheckStringWithRePatterns"]
                self.assertIs(fn, shared.CheckStringWithRePatterns)
                url = "https://example.org/分類"
                first = re.compile(r"https://.*")
                self.assertEqual(fn(url, {"org": [first, r".*"], "example": [r".*"]}),
                                 (True, first))
                self.assertEqual(fn(url, {"org": [r"example"]}), (False, None))
                self.assertEqual(fn(url, {"absent": ["["]}), (False, None))
                self.assertEqual(fn(url, {"org": [r"nomatch", r".*分類"]}),
                                 (True, r".*分類"))
                with self.assertRaises(re.error):
                    fn(url, {"org": ["["]})


class SharedPathAndGroupingTests(unittest.TestCase):
    def load(self, path, names, scope):
        import ast
        tree = ast.parse((ROOT / path).read_text(encoding="utf-8-sig"))
        nodes = [node for node in tree.body if (
            isinstance(node, ast.FunctionDef) and node.name in names
        ) or (
            isinstance(node, ast.ImportFrom)
            and node.module == "text_category_profiler.core.collection_utils"
            and any(alias.name in names for alias in node.names)
        )]
        exec(compile(ast.Module(body=nodes, type_ignores=[]), path, "exec"), scope)
        return scope

    def test_path_wrappers_preserve_separator_precedence_and_latex_replacement(self):
        import os
        import sys
        from types import ModuleType
        from unittest.mock import patch
        canonical = "text_category_profiler/core/utilities_path.py"
        legacy = "DatasetConverter/old_utilities.py"
        names = ("PathSEP", "RemoveIlleagalCharForFileNameForLatex")
        actual = self.load(canonical, names, {"os": os})
        facade = ModuleType("text_category_profiler.core.utilities_path")
        for name in names:
            setattr(facade, name, actual[name])
        exports = self.load(legacy, names, {})
        with patch.dict(sys.modules, {facade.__name__: facade}):
            for path, expected in (
                ("C:\\a\\b", "\\"), ("C:\\a/b", "/"),
                ("/a/b", "/"), ("filename", os.path.sep),
            ):
                self.assertEqual(exports["PathSEP"](filePath=path), expected)
                self.assertEqual(actual["PathSEP"](path), expected)
            value = '中文/a\\b:c?d"e<f>g|h\n\xa0\t*j'
            expected = "中文_a_b_c_d_e_f_g_h____j"
            self.assertEqual(exports[names[1]](text=value), expected)
            self.assertEqual(actual[names[1]](value), expected)
            with self.assertRaises(TypeError):
                exports["PathSEP"](None)

    def test_grouping_and_dict_copy_keep_legacy_edge_contracts(self):
        from text_category_profiler.core import collection_utils as shared
        for path in ("DatasetConverter/old_utilities.py",
                     "text_category_profiler/core/utilities.py"):
            with self.subTest(path=path):
                api = self.load(path, ("SplitList", "removekey"), {})
                self.assertIs(api["SplitList"], shared.SplitList)
                self.assertIs(api["removekey"], shared.removekey)
                self.assertEqual(api["SplitList"](data=[1, 2, 3, 4, 5], nChunks=3),
                                 [[1, 2], [3, 4], [5]])
                self.assertEqual(api["SplitList"]("abc", 5), ["a", "b", "c", "", ""])
                self.assertEqual(api["SplitList"]([], 2), [[], []])
                self.assertEqual(api["SplitList"]([1], -1), [])
                with self.assertRaises(ZeroDivisionError):
                    api["SplitList"]([1], 0)
                original = {"a": [1], "b": 2}
                result = api["removekey"](d=original, key="b")
                self.assertEqual(result, {"a": [1]})
                self.assertIs(result["a"], original["a"])
                self.assertEqual(original, {"a": [1], "b": 2})
                with self.assertRaises(KeyError):
                    api["removekey"](original, "missing")


class SharedLegacyTextAndSortTests(unittest.TestCase):
    def exports(self, path, clock=None):
        import ast
        tree = ast.parse((ROOT / path).read_text(encoding="utf-8-sig"))
        nodes = [node for node in tree.body if (
            isinstance(node, ast.ImportFrom)
            and node.module in ("text_category_profiler.text.pattern_matching",
                                "text_category_profiler.core.collection_utils")
        ) or (
            isinstance(node, ast.FunctionDef)
            and node.name in ("CapWords", "ShowStepCostTime")
        )]
        scope = {"time": clock}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), path, "exec"), scope)
        return scope

    def test_legacy_url_and_capitalization_contract(self):
        from text_category_profiler.text import pattern_matching as shared
        base = "https://example.org/a/page#old"
        cases = (("./b", "https://example.org/a/b"),
                 ("../b", "https://example.org/a./b"),
                 ("/b", "https://example.org/b"),
                 ("#new#extra", "https://example.org/a/page#new"),
                 ("b", "https://example.org/b"),
                 ("https://other.org/b", "https://other.org/b"))
        for path in FAMILIES["utilities"]:
            with self.subTest(path=path):
                api = self.exports(path)
                self.assertIs(api["LinkFillerOld"], shared.LinkFillerOld)
                for link, expected in cases:
                    self.assertEqual(api["LinkFillerOld"](Link=link, CtrlPath=base),
                                     expected)
                if path == "BertScript/utilities.py":
                    self.assertEqual(api["CapWords"]("and"), "And")
                    with self.assertRaises(TypeError):
                        api["CapWords"]("and", ignorePreposition=False)
                else:
                    from unittest.mock import patch
                    with patch.object(shared, "CapWords", return_value="delegate") as call:
                        self.assertEqual(api["CapWords"]("and"), "delegate")
                        call.assert_called_once_with("and", ignorePreposition=True)
                    self.assertEqual(api["CapWords"]("and"), "and")
                    self.assertEqual(api["CapWords"]("and", ignorePreposition=False), "And")
                    self.assertEqual(api["CapWords"]("  中文  aBC  "), "中文 ABC")

    def test_natural_sort_and_step_cost_contract(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from unittest.mock import Mock
        from text_category_profiler.core import collection_utils as shared
        clock = Mock()
        clock.time.return_value = 15.25
        for path in ("DatasetConverter/old_utilities.py",
                     "text_category_profiler/core/utilities.py"):
            with self.subTest(path=path):
                api = self.exports(path, clock)
                self.assertIs(api["atoi"], shared.atoi)
                self.assertIs(api["natural_keys"], shared.natural_keys)
                self.assertEqual(sorted(["項目10", "項目2", "項目1"],
                                        key=api["natural_keys"]),
                                 ["項目1", "項目2", "項目10"])
                self.assertEqual(api["atoi"]("002"), 2)
                self.assertEqual(api["atoi"]("abc"), "abc")
                with self.assertRaises(ValueError):
                    api["atoi"]("²")
                out = StringIO()
                with redirect_stdout(out):
                    result = api["ShowStepCostTime"](10, JobName="分類")
                self.assertIsNone(result)
                self.assertEqual(out.getvalue(), "It cost 5.2500 seconds for this job 分類\n")


if __name__ == "__main__":
    unittest.main()
