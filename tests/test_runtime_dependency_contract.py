import ast
import re
import tokenize
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class RuntimeDependencyContractTests(unittest.TestCase):
    def test_supported_runtime_manifest_does_not_require_tensorflow(self):
        requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        names = {
            re.split(r"[<>=!~\[;@\s]", line.split("#", 1)[0].strip(), 1)[0]
            .lower().replace("_", "-")
            for line in requirements.splitlines()
            if line.split("#", 1)[0].strip()
        }
        self.assertIn("torch", names)
        self.assertIn("transformers", names)
        self.assertFalse({name for name in names
                          if name.startswith(("tensorflow", "tf-nightly"))})
        self.assertFalse((ROOT / "BertScript/requirements.txt").exists())

    def test_first_party_runtime_has_no_direct_tensorflow_imports(self):
        # Audit direct imports, not external model code, notebooks, vendor
        # demos, deployment snapshots, or dynamically constructed imports.
        files = {ROOT / "TCFMain.py"}
        for directory in ("TCF_Params", "ClassesTree", "BertScript", "DatasetConverter"):
            files.update((ROOT / directory).glob("*.py"))
        for directory in ("text_category_profiler", "DatasetConverter/adapters",
                          "DatasetConverter/core", "DatasetConverter/sources",
                          "DatasetConverter/EXTConverter", "DatasetConverter/SMS",
                          "ClassesTree/review", "BertScript/pages"):
            files.update((ROOT / directory).rglob("*.py"))
        violations = []
        for path in sorted(files):
            if "dijkstra_algorithm_master" in path.parts:
                continue  # historical standalone research, not a runtime provider
            with tokenize.open(path) as source:
                tree = ast.parse(source.read(), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    modules = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    modules = [node.module or ""]
                    if node.module == "transformers":
                        modules.extend("transformers." + alias.name
                                       for alias in node.names
                                       if alias.name.startswith("TF"))
                else:
                    continue
                for name in modules:
                    if (name.split(".", 1)[0] in {"tensorflow", "tensorflow_hub"}
                            or name.startswith("transformers.TF")):
                        violations.append(f"{path.relative_to(ROOT)}:{node.lineno}: {name}")
        self.assertEqual(violations, [])

    def test_hugging_face_trainer_declares_accelerate_lower_bound(self):
        requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        declarations = {
            line.split("#", 1)[0].strip().replace(" ", "").lower()
            for line in requirements.splitlines()
            if line.split("#", 1)[0].strip()
        }

        self.assertIn("accelerate>=0.26.0", declarations)

    def test_retained_wordpiece_tokenizer_dependency_is_explicit(self):
        requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        declarations = {
            line.split("#", 1)[0].strip().replace(" ", "").lower()
            for line in requirements.splitlines()
            if line.split("#", 1)[0].strip()
        }
        self.assertIn("six", declarations)

    def test_database_datezone_legacy_import_is_explicit_dependency(self):
        # DB_utils imports pytz at module scope; it is not consistently
        # installed by recent pandas versions.
        requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        declarations = {
            line.split("#", 1)[0].strip().replace(" ", "").lower()
            for line in requirements.splitlines()
            if line.split("#", 1)[0].strip()
        }
        self.assertIn("pytz", declarations)

    def test_fresh_root_declares_direct_runtime_dependencies(self):
        requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        names = {
            re.split(r"[<>=!~\[;@\s]", line.split("#", 1)[0].strip(), 1)[0]
            .lower().replace("_", "-")
            for line in requirements.splitlines()
            if line.split("#", 1)[0].strip()
        }
        self.assertTrue({"python-slugify", "humanize", "scipy",
                         "python-dateutil", "tulip-python", "colorlover"} <= names)
        self.assertNotIn("slugify", names)
        path = ROOT / "text_category_profiler/pipeline/DataConverter_utils.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        self.assertTrue(any(
            isinstance(node, ast.ImportFrom) and node.module == "slugify"
            and any(alias.name == "slugify" and alias.asname is None
                    for alias in node.names)
            for node in tree.body
        ))

    def test_stage4_tulip_linux_x86_64_compatibility_pin(self):
        # Same-runner native SIGILL reproduction and full Layer A:
        # https://github.com/hun186/text-category-profiler/actions/runs/47789742695
        requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        declarations = [
            line.split("#", 1)[0].strip().replace(" ", "").lower()
            for line in requirements.splitlines()
            if line.split("#", 1)[0].strip().lower().startswith("tulip-python")
        ]
        self.assertCountEqual(declarations, [
            'tulip-python==6.0.0;sys_platform=="linux"andplatform_machine=="x86_64"',
            'tulip-python;sys_platform!="linux"orplatform_machine!="x86_64"',
        ])

    def test_stage4_pins_dash3_compatible_visdcc(self):
        # visdcc 0.0.50 imports a Dash 3-removed component loader.
        requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        declarations = {
            line.split("#", 1)[0].strip().replace(" ", "").lower()
            for line in requirements.splitlines()
            if line.split("#", 1)[0].strip()
        }
        self.assertIn("visdcc==0.0.63", declarations)
        self.assertIn("comm>=0.2.3", declarations)
        self.assertIn("jaal", declarations)

    def test_gpu_utility_dependency_declared_for_shared_utilities(self):
        # df_utils imports shared utilities, which unconditionally imports GPUtil.
        requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        declarations = {
            line.split("#", 1)[0].strip().replace(" ", "").lower()
            for line in requirements.splitlines()
            if line.split("#", 1)[0].strip()
        }
        self.assertIn("gputil", declarations)


if __name__ == "__main__":
    unittest.main()
