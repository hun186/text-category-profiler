"""Synthetic-only reviewed candidate run plan and stage receipt tests."""
from dataclasses import FrozenInstanceError, replace
import unittest
from unittest.mock import patch

from scripts import bl002_reviewed_run_plan_preview as reviewed
from scripts import bl002_candidate_model_preview as readiness
from scripts import bl002_multi_claim_preview as multi
from scripts import bl002_review_decision_preview as decision
from scripts import bl002_run_pin_preview as run
from scripts import bl002_snapshot_wire_preview as wire
from tests.test_bl002_pair_difference_preview import tree, meta, BASE_EDGE, BASE_META
from tests.test_bl002_three_way_difference_preview import pair
from tests.test_bl002_review_decision_preview import inputs, claims
from tests.test_bl002_model_index_preview import config


class ReviewedRunTests(unittest.TestCase):
    def setUp(self):
        base = pair(t=tree(BASE_EDGE), c=meta(("Root", "根", "", ""), BASE_META))
        external = pair(t=tree(BASE_EDGE),
                        c=meta(("Root", "根", "", ""), ("Child", "新", "", "")))
        self.args = inputs(base=base, local=base, external=external)
        self.state = self.complete(self.args)
        self.kwargs = self.model_inputs(self.args, self.state)
        self.diagnostic = readiness.inspect_candidate_model(**self.kwargs, **self.args)

    def complete(self, args, action="TAKE_EXTERNAL"):
        packet = decision.build_decision_packet(**args)
        return multi.review_progress(claims=claims(packet, action), **args)

    def model_inputs(self, args, state, **changes):
        preview = multi.preview_review_candidate(claims=state["Claims"],
            expected_claims_id=state["ClaimsId"], **args)
        version = preview["Candidate"]["VersionId"] if preview["Candidate"] else "0"*64
        labels = b"Root\nChild\n"
        cfg = config()
        values = dict(claims=state["Claims"], expected_claims_id=state["ClaimsId"],
            expected_candidate_id=version, model_type="PytorchMMBERT",
            model_labels=labels, expected_model_label_sha256=wire.digest(labels),
            dataset_labels=labels, expected_dataset_label_sha256=wire.digest(labels),
            checkpoint_config=cfg, expected_config_sha256=wire.digest(cfg))
        values.update(changes)
        return values

    def prepare(self, args=None, metadata=None, expected=None, **changes):
        args = self.args if args is None else args
        values = dict(self.kwargs if metadata is None else metadata)
        if expected is None:
            expected = self.diagnostic["DiagnosticId"]
        values.update(run_id="run-1", expected_diagnostic_id=expected)
        values.update(changes)
        return reviewed.prepare_reviewed_run(**values, **args)

    def receipt(self, result, stage="DATASET", plan=None, **changes):
        values = dict(stage=stage, expected_run_id=result["RunId"],
                      expected_plan_id=result["PlanId"], expected_pin_id=result["PinId"])
        values.update(changes)
        return reviewed.stage_receipt_preview(result["Plan"] if plan is None else plan, **values)

    def test_all_stages_identify_same_reviewed_candidate_and_metadata(self):
        raw = b"opaque supplementary tree"
        result = self.prepare(supplemental_trees=(("ak4", raw, wire.digest(raw)),),
                              tree_order=("primary", "ak4"))
        self.assertEqual(result["Status"], "REVIEWED_RUN_PLAN_PREVIEW_ONLY")
        for stage in run.STAGES:
            receipt = self.receipt(result, stage)
            self.assertEqual(receipt["Stage"], stage)
            for field in ("PlanId", "PinId", "ClaimsId", "DiagnosticId", "CandidateVersionId", "RunId"):
                self.assertEqual(receipt[field], result[field])
            self.assertEqual(receipt["OrderedTrees"][1],
                             {"Slot": "ak4", "Sha256": wire.digest(raw), "Bytes": len(raw)})
            self.assertEqual(receipt["LabelListSha256"], self.kwargs["expected_dataset_label_sha256"])
            for flag in ("StageConsumptionVerified", "SupplementaryParserVerified",
                         "WeightHeadVerified", "RuntimeActivated", "InferenceAuthorized",
                         "TrainingAuthorized", "MergeAuthorized", "FilesModified"):
                self.assertFalse(receipt[flag])
            self.assertNotIn("ClassBytes", receipt)
            self.assertNotIn("LabelBytes", receipt)
        self.assertEqual(result["Plan"].pin.source_mode, "CANDIDATE_PREVIEW")

    def test_order_and_run_identity_change_plan(self):
        raw = b"opaque"
        supplemental = (("ak4", raw, wire.digest(raw)),)
        a = self.prepare(supplemental_trees=supplemental, tree_order=("primary", "ak4"))
        b = self.prepare(supplemental_trees=supplemental, tree_order=("ak4", "primary"))
        c = self.prepare(supplemental_trees=supplemental, tree_order=("primary", "ak4"),
                         run_id="run-2")
        self.assertEqual(a["DiagnosticId"], b["DiagnosticId"])
        self.assertNotEqual(a["PlanId"], b["PlanId"])
        self.assertNotEqual(a["PlanId"], c["PlanId"])

    def test_wrong_diagnostic_or_candidate_pin_rejected(self):
        for changes in ({"expected_diagnostic_id": "0"*64},
                        {"expected_candidate_id": "0"*64},
                        {"expected_claims_id": "0"*64}):
            with self.subTest(changes=changes), self.assertRaises(wire.SnapshotWireError):
                self.prepare(**changes)

    def test_changed_metadata_rejects_old_diagnostic_even_if_order_matches(self):
        labels = b"Root\r\nChild\r\n"
        with self.assertRaises(wire.SnapshotWireError):
            self.prepare(dataset_labels=labels, expected_dataset_label_sha256=wire.digest(labels))

    def test_index_mismatch_blocks_plan_without_fallback(self):
        labels = b"Child\nRoot\n"
        metadata = dict(self.kwargs, dataset_labels=labels,
                        expected_dataset_label_sha256=wire.digest(labels))
        diagnostic = readiness.inspect_candidate_model(**metadata, **self.args)
        with patch.object(run, "freeze_run_preview", side_effect=AssertionError("unexpected pin")):
            result = self.prepare(metadata=metadata, expected=diagnostic["DiagnosticId"])
        self.assertEqual(result["Status"], "MODEL_METADATA_REVIEW_BLOCKED")
        self.assertEqual(result["ModelStatus"], "MODEL_INDEX_MISMATCH")
        self.assertIsNone(result["Plan"])
        self.assertIsNone(result["PinId"])

    def test_coverage_gap_blocks_plan_without_automatic_extension(self):
        args = inputs(external=pair(t=tree(BASE_EDGE, ("Child", "New", "", "contains", "")),
                                    c=meta(BASE_META, ("New", "新", "", ""))))
        metadata = self.model_inputs(args, self.complete(args))
        diagnostic = readiness.inspect_candidate_model(**metadata, **args)
        result = self.prepare(args, metadata, diagnostic["DiagnosticId"])
        self.assertEqual(result["Status"], "MODEL_METADATA_REVIEW_BLOCKED")
        self.assertEqual(result["ModelStatus"], "PRIMARY_COVERAGE_REVIEW_REQUIRED")
        self.assertIsNone(result["Plan"])

    def test_incomplete_and_structurally_blocked_claims_never_create_plan(self):
        cycle = inputs(external=pair(t=tree(BASE_EDGE, ("Child", "Root", "", "contains", ""))))
        cases = [(self.args, multi.start_review(**self.args), "CLAIMS_INCOMPLETE"),
                 (cycle, self.complete(cycle), "STRUCTURAL_REVIEW_BLOCKED")]
        for args, state, status in cases:
            metadata = self.model_inputs(args, state)
            with self.subTest(status=status), patch.object(run, "freeze_run_preview",
                    side_effect=AssertionError("unexpected pin")):
                result = self.prepare(args, metadata, "0"*64)
                self.assertEqual(result["Status"], status)
                self.assertIsNone(result["Plan"])

    def test_invalid_supplementary_identity_and_order_fail_closed(self):
        for items, order in [((("ak4", b"opaque", "0"*64),), ("primary", "ak4")),
                             ((("ak4", b"opaque", wire.digest(b"opaque")),), ("primary",))]:
            with self.subTest(order=order), self.assertRaises(wire.SnapshotWireError):
                self.prepare(supplemental_trees=items, tree_order=order)

    def test_stage_rejects_wrong_run_plan_pin_and_unknown_stage(self):
        result = self.prepare()
        for changes in ({"expected_run_id": "other"}, {"expected_plan_id": "0"*64},
                        {"expected_pin_id": "0"*64}, {"stage": "UNKNOWN"}):
            with self.subTest(changes=changes), self.assertRaises(wire.SnapshotWireError):
                self.receipt(result, **changes)

    def test_frozen_plan_and_tampering_refused(self):
        result = self.prepare()
        plan = result["Plan"]
        with self.assertRaises(FrozenInstanceError):
            plan.claims_id = "0"*64
        for altered in (replace(plan, diagnostic_id="0"*64),
                        replace(plan, pin=replace(plan.pin, class_bytes=b"changed")),
                        replace(plan, pin=replace(plan.pin, source_mode="LOCAL_ONLY"))):
            with self.subTest(altered=altered.plan_id), self.assertRaises(wire.SnapshotWireError):
                self.receipt(result, plan=altered)

    def test_explicit_output_scope_bound_to_run_plan(self):
        p = pair(t=tree(BASE_EDGE, ("Root", "Group", "", "contains", "")),
                 c=meta(("Root", "根", "", ""), BASE_META, ("Group", "群組", "", "")))
        args = inputs(base=p, local=p, external=p)
        state = self.complete(args)
        labels = b"Child\nRoot\n"
        cfg = config(("Child", "Root"))
        kwargs = self.model_inputs(args, state, model_labels=labels,
            expected_model_label_sha256=wire.digest(labels), dataset_labels=labels,
            expected_dataset_label_sha256=wire.digest(labels),
            checkpoint_config=cfg, expected_config_sha256=wire.digest(cfg),
            expected_outputs=labels, expected_outputs_sha256=wire.digest(labels))
        diag = readiness.inspect_candidate_model(**kwargs, **args)
        result = self.prepare(args, kwargs, diag["DiagnosticId"])
        self.assertEqual(result["Status"], "REVIEWED_RUN_PLAN_PREVIEW_ONLY")
        for stage in run.STAGES:
            self.assertEqual(self.receipt(result, stage)["DiagnosticId"], diag["DiagnosticId"])
        changed = b"Child\r\nRoot\r\n"
        with self.assertRaises(wire.SnapshotWireError):
            self.prepare(args, kwargs, diag["DiagnosticId"], expected_outputs=changed,
                         expected_outputs_sha256=wire.digest(changed))


if __name__ == "__main__":
    unittest.main()
