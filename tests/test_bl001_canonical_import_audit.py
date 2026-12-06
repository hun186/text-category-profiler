"""Focused AST characterization for bounded canonical-module import evidence."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.bl001_canonical_import_audit import (
    ROOT, LIMITATIONS, ACTIVE_ENTRYPOINTS, active_entrypoint_inventory,
    audit, canonical_modules, resolve_from,
    scan_source, source_area,
)


class CanonicalImportEvidenceTests(unittest.TestCase):
    def test_canonical_modules_are_inventory_derived_and_exclude_legacy(self):
        targets = canonical_modules(ROOT)
        self.assertEqual(len(targets), 55)
        self.assertIn("text_category_profiler.core.collection_utils", targets)
        self.assertIn("text_category_profiler.core.hashing", targets)
        self.assertIn("text_category_profiler.core.timing", targets)
        self.assertIn("text_category_profiler.text.pattern_matching", targets)
        self.assertIn("text_category_profiler.execution.operator_interrupt", targets)
        self.assertIn("text_category_profiler.data.stage_tsv", targets)
        self.assertIn("text_category_profiler.data.stage_xlsx", targets)
        self.assertIn("text_category_profiler.data.stage_sql", targets)
        self.assertIn("text_category_profiler.pipeline.taxonomy_merge", targets)
        self.assertIn("text_category_profiler.visualization.tulip_graph_builder", targets)
        self.assertNotIn("text_category_profiler.ArtCluESJobTemplate", targets)
        self.assertNotIn("text_category_profiler.core", targets)


    def test_canonical_five_entrypoints_have_structural_ast_evidence_only(self):
        entries = active_entrypoint_inventory(ROOT)
        self.assertEqual(len(entries), 5)
        self.assertEqual(
            [x["path"] for x in entries],
            [path for _, path in ACTIVE_ENTRYPOINTS],
        )
        self.assertEqual(len({x["role"] for x in entries}), 5)
        self.assertTrue(all(x["ast_parse"] == "ok" for x in entries))
        self.assertTrue(all(not x["runtime_execution_verified"] for x in entries))
        self.assertTrue(all(not x["external_caller_verified"] for x in entries))
        report = audit(ROOT, [])
        self.assertEqual(report["summary"]["canonical_entrypoints_tracked"], 5)
        self.assertEqual(report["canonical_entrypoint_inventory"], entries)
        self.assertFalse(report["runtime_verified"])

    def test_canonical_entrypoint_audit_fails_closed_on_missing_or_invalid(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for _, path in ACTIVE_ENTRYPOINTS:
                file = root / path
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text("if __name__ == '__main__':\n    pass\n",
                                encoding="utf-8")
            self.assertEqual(len(active_entrypoint_inventory(root)), 5)
            bad = root / ACTIVE_ENTRYPOINTS[1][1]
            bad.write_text("from \n", encoding="utf-8")
            with self.assertRaisesRegex(AssertionError, "not parseable"):
                active_entrypoint_inventory(root)
            bad.unlink()
            with self.assertRaisesRegex(AssertionError, "missing"):
                active_entrypoint_inventory(root)

    def test_explicit_absolute_imports_and_from_package_resolve(self):
        src = (
            "import text_category_profiler.core.utilities as u\n"
            "from text_category_profiler.data import DB_utils as db\n"
            "from text_category_profiler.visualization.tulip_graph_builder "
            "import BuildGraph\n"
            "from text_category_profiler.core import model_paths\n"
        )
        q, d, b, u, err = scan_source(
            "DatasetConverter/stage.py", src, canonical_modules(ROOT)
        )
        self.assertIsNone(err)
        self.assertEqual(d, [])
        self.assertEqual(b, [])
        self.assertEqual(u, [])
        self.assertEqual(
            {edge["target_module"] for edge in q},
            {
                "text_category_profiler.core.utilities",
                "text_category_profiler.data.DB_utils",
                "text_category_profiler.visualization.tulip_graph_builder",
                "text_category_profiler.core.model_paths",
            },
        )
        self.assertTrue(all(x["area"] == "dataset_converter_workspace" for x in q))

    def test_relative_imports_inside_package_are_resolved_but_not_cross_stage(self):
        source = "from . import model_paths\nfrom ..data import json_utils\n"
        q, d, b, u, err = scan_source(
            "text_category_profiler/core/progress_utils.py",
            source, canonical_modules(ROOT),
        )
        self.assertIsNone(err)
        self.assertEqual(
            {x["target_module"] for x in q},
            {"text_category_profiler.core.model_paths", "text_category_profiler.data.json_utils"},
        )
        self.assertTrue(all(x["area"] == "package_internal" for x in q))

    def test_stage_package_relative_migration_import_is_not_falsely_unresolved(self):
        # Syntax under if __package__ is valid for python -m execution;
        # this does not certify the standalone CLI runtime path.
        source = (
            "if __package__:\n"
            "    from .class_table_metadata import load_class_table\n"
            "else:\n"
            "    from class_table_metadata import load_class_table\n"
        )
        import ast
        statement = ast.parse(source).body[0].body[0]
        self.assertEqual(
            resolve_from("BertScript/migrate_class_table.py", statement),
            "BertScript.class_table_metadata",
        )
        self.assertIsNone(resolve_from("DatasetConverter/legacy.py", statement))
        q, dynamic, bare, unresolved, error = scan_source(
            "BertScript/migrate_class_table.py", source, canonical_modules(ROOT)
        )
        self.assertEqual((q, dynamic, bare, unresolved), ([], [], [], []))
        self.assertIsNone(error)
        real = audit(ROOT, ["BertScript/migrate_class_table.py"])
        self.assertEqual(real["unresolved_relative_imports"], [])
        self.assertFalse(real["runtime_verified"])

    def test_dynamic_and_bare_candidates_never_count_as_qualified_edges(self):
        src = (
            "import importlib\n"
            "importlib.import_module('text_category_profiler.core.utilities')\n"
            "from utilities import MKDIR\n"
            "s = 'text_category_profiler.data.DB_utils'\n"
        )
        q, dynamic, bare, _, err = scan_source(
            "BertScript/RunClassfier.py", src, canonical_modules(ROOT)
        )
        self.assertIsNone(err)
        self.assertEqual(q, [])
        self.assertEqual(len(dynamic), 1)
        self.assertEqual(dynamic[0]["target_module"], "text_category_profiler.core.utilities")
        self.assertTrue(any("text_category_profiler.core.utilities" in x["possible_targets"] for x in bare))

    def test_non_python_sources_and_entrypoint_roles_are_not_exaggerated(self):
        self.assertEqual(source_area("TCFMain.py"), "root_composition")
        self.assertEqual(source_area("DatasetConverter/DataConverter.py"), "dataset_converter_workspace")
        self.assertEqual(source_area("BertScript/Test_result_Vis.py"), "bert_stage_workspace")
        self.assertEqual(source_area("scripts/bl001_legacy_root_audit.py"), "maintenance_script")
        self.assertEqual(source_area("text_category_profiler/core/utilities.py"), "package_internal")
        self.assertEqual(source_area("ClassesTree/ClassesTree_utils.py"), "taxonomy_workspace")
        self.assertTrue(any("runtime" in x.lower() for x in LIMITATIONS))

    def test_stage4_live_source_has_explicit_tulip_import_syntax(self):
        report = audit(ROOT, ["BertScript/Test_result_Vis.py"])
        target = "text_category_profiler.visualization.tulip_graph_builder"
        matches = [
            item for item in report["qualified_imports"]
            if item["target_module"] == target
        ]
        self.assertTrue(matches)
        self.assertTrue(all(x["area"] == "bert_stage_workspace" for x in matches))

    def test_db_utils_manual_import_is_observed_without_execution(self):
        report = audit(ROOT, ["text_category_profiler/data/DB_utils.py"])
        target = "text_category_profiler.integrations.es_job_template"
        self.assertTrue(any(x["target_module"] == target for x in report["qualified_imports"]))
        self.assertEqual(report["summary"]["unresolved_bare_imports"], 0)
        self.assertFalse(report["runtime_verified"])

    def test_full_audit_tracks_every_canonical_module_even_without_import(self):
        data = audit(ROOT, ["BertScript/Test_result_Vis.py"])
        self.assertEqual(data["summary"]["canonical_modules"], 55)
        self.assertEqual(len(data["module_evidence"]), 55)
        self.assertEqual(
            sum(x["has_explicit_scoped_qualified_import"] for x in data["module_evidence"])
            + data["summary"]["modules_without_scoped_import_syntax"], 55
        )
        self.assertFalse(data["external_callers_verified"])

    def test_syntax_failure_is_reported_not_swallowed(self):
        q, d, b, u, err = scan_source(
            "TCFMain.py", "from \n", canonical_modules(ROOT)
        )
        self.assertEqual((q, d, b, u), ([], [], [], []))
        self.assertEqual(err, "SyntaxError")


    def test_nearby_provider_classification_is_filename_only(self):
        from scripts.bl001_canonical_import_audit import nearby_provider_evidence

        available = {
            "BertScript/MP_utils.py", "BertScript/utilities.py",
            "BertScript/reusable_components.py",
            "text_category_profiler/concurrency/istarmap.py",
        }
        same = nearby_provider_evidence("BertScript/df_utils.py", "utilities", available)
        self.assertEqual(same["provider_filename_evidence"], "same_directory_provider_filename")
        self.assertEqual(same["same_directory_provider_paths"], ["BertScript/utilities.py"])
        parent = nearby_provider_evidence(
            "BertScript/pages/labelViewer/layout_interactivity.py",
            "reusable_components", available,
        )
        self.assertEqual(parent["provider_filename_evidence"], "ancestor_directory_provider_filename")
        self.assertEqual(parent["ancestor_directory_provider_paths"], ["BertScript/reusable_components.py"])
        no_provider = nearby_provider_evidence("DatasetConverter/df_utils.py", "MP_utils", available)
        self.assertEqual(no_provider["provider_filename_evidence"], "no_nearby_first_party_provider_filename")
        self.assertFalse(no_provider["runtime_provider_resolved"])

    def test_seven_unreferenced_modules_have_entrypoint_syntax_report(self):
        data = audit(ROOT, [])
        missing = {
            "text_category_profiler.concurrency.patch_mp_connection",
            "text_category_profiler.data.json_utils",
            "text_category_profiler.diagnostics.python_dispatch",
            "text_category_profiler.diagnostics.smoke_classifier",
            "text_category_profiler.integrations.Email_utils",
            "text_category_profiler.integrations.FTP_utils",
            "text_category_profiler.visualization.DataVisualization_utils",
        }
        rows = {row["module"]: row for row in data["module_evidence"]}
        self.assertEqual(set(missing) - set(rows), set())
        guard = {name for name in missing if rows[name]["top_level_main_guard_present"]}
        self.assertEqual(guard, {
            "text_category_profiler.data.json_utils",
            "text_category_profiler.diagnostics.python_dispatch",
            "text_category_profiler.diagnostics.smoke_classifier",
        })
        self.assertTrue(all(not rows[name]["direct_run_verified"] for name in missing))
        self.assertFalse(data["runtime_verified"])

    def test_bare_imports_reflect_real_provider_paths_without_claiming_resolution(self):
        data = audit(ROOT)
        candidates = data["unresolved_bare_import_candidates"]
        self.assertEqual(len(candidates), 0)
        self.assertEqual(
            data["summary"]["bare_same_directory_provider"]
            + data["summary"]["bare_ancestor_directory_provider"]
            + data["summary"]["bare_no_nearby_first_party_provider"], 0,
        )
        self.assertEqual(data["summary"]["bare_no_nearby_first_party_provider"], 0)
        self.assertFalse(any(
            item["source"] == "DatasetConverter/old_MP_utils.py"
            and item["bare_name"] == "utilities"
            for item in candidates
        ))
        self.assertFalse(any(
            item["source"] == "text_category_profiler/visualization/Graph_utils.py"
            for item in candidates
        ))
        self.assertTrue(all(not c["runtime_provider_resolved"] for c in candidates))
        self.assertFalse(any(
            item["source"] in {"BertScript/df_utils.py", "BertScript/MP_utils.py"}
            for item in candidates
        ))
        self.assertFalse(any(
            item["source"] in {
                "BertScript/pages/labelViewer/layout_interactivity.py",
                "text_category_profiler/concurrency/MP_utils.py",
            }
            for item in candidates
        ))
        self.assertFalse(any(
            item["source"] in {"DatasetConverter/df_utils.py", "DatasetConverter/old_MP_utils.py"}
            for item in candidates
        ))

    def test_main_guard_detector_rejects_function_local_false_positive(self):
        from scripts.bl001_canonical_import_audit import has_top_level_main_guard

        self.assertFalse(has_top_level_main_guard(
            "def wrapped():\n    if __name__ == '__main__':\n        pass\n"
        ))
        self.assertTrue(has_top_level_main_guard(
            "if '__main__' == __name__:\n    pass\n"
        ))
        self.assertFalse(has_top_level_main_guard("if __name__ == 'other':\n    pass\n"))


if __name__ == "__main__":
    unittest.main()
