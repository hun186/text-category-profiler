"""Synthetic-only reviewed candidate/model metadata integration regressions."""
import unittest
from unittest.mock import patch

from scripts import bl002_candidate_model_preview as ready
from scripts import bl002_multi_claim_preview as multi
from scripts import bl002_review_decision_preview as decision
from scripts import bl002_snapshot_wire_preview as wire
from tests.test_bl002_pair_difference_preview import tree, meta, BASE_EDGE, BASE_META
from tests.test_bl002_three_way_difference_preview import pair
from tests.test_bl002_review_decision_preview import inputs, claims
from tests.test_bl002_model_index_preview import config


class CandidateModelTests(unittest.TestCase):
    def setUp(self):
        self.args = inputs(external=pair(
            t=tree(BASE_EDGE, ("Child", "New", "", "contains", "")),
            c=meta(BASE_META, ("New", "新", "", ""))))
        self.state = self.complete(self.args)

    def complete(self, args, action="TAKE_EXTERNAL"):
        packet = decision.build_decision_packet(**args)
        return multi.review_progress(claims=claims(packet, action), **args)

    def inspect(self, args=None, state=None, **overrides):
        args = self.args if args is None else args
        state = self.state if state is None else state
        preview = multi.preview_review_candidate(claims=state["Claims"],
            expected_claims_id=state["ClaimsId"], **args)
        version = preview["Candidate"]["VersionId"] if preview["Candidate"] else "0"*64
        labels = b"Root\nChild\n"
        cfg = config()
        kwargs = dict(claims=state["Claims"], expected_claims_id=state["ClaimsId"],
            expected_candidate_id=version, model_type="PytorchMMBERT",
            model_labels=labels, expected_model_label_sha256=wire.digest(labels),
            dataset_labels=labels, expected_dataset_label_sha256=wire.digest(labels),
            checkpoint_config=cfg, expected_config_sha256=wire.digest(cfg))
        kwargs.update(overrides)
        return ready.inspect_candidate_model(**kwargs, **args)

    def test_candidate_growth_never_implicitly_extends_model(self):
        result = self.inspect()
        self.assertEqual(result["Status"], "PRIMARY_COVERAGE_REVIEW_REQUIRED")
        self.assertEqual(result["EffectivePrimaryCoverage"]["ActiveEndpointLabelsMissingFromModel"]["Sample"], ["New"])
        self.assertTrue(result["ModelDiagnostics"]["OrderedLabelListsMatch"])
        for flag in ("InferenceAuthorized", "TrainingAuthorized", "WeightHeadVerified",
                     "SupplementaryTreesVerified", "RuntimeActivated", "MergeAuthorized", "FilesModified"):
            self.assertFalse(result[flag])

    def test_all_primary_metadata_matches_still_not_weight_acceptance(self):
        p = pair(t=tree(BASE_EDGE), c=meta(("Root", "根", "", ""), BASE_META))
        args = inputs(base=p, local=p, external=p)
        result = self.inspect(args, self.complete(args))
        self.assertEqual(result["Status"], "PRIMARY_METADATA_MATCH_WEIGHT_HEAD_UNVERIFIED")
        self.assertFalse(result["InferenceAuthorized"])
        self.assertFalse(result["EffectivePrimaryCoverage"]["FullGraphVerified"])

    def test_reordered_dataset_labels_block_index(self):
        labels = b"Child\nRoot\n"
        result = self.inspect(dataset_labels=labels,
                              expected_dataset_label_sha256=wire.digest(labels))
        self.assertEqual(result["Status"], "MODEL_INDEX_MISMATCH")
        self.assertEqual(result["ModelDiagnostics"]["SharedLabelsWithDifferentIndices"]["Count"], 2)

    def test_disabled_rows_not_active_coverage(self):
        p = pair(t=tree(BASE_EDGE, ("#Root", "Dormant", "", "contains", "")),
                 c=meta(BASE_META, ("Dormant", "停用", "", "")))
        args = inputs(base=p, local=p, external=p)
        labels = b"Root\nChild\nDormant\n"
        cfg = config(("Root", "Child", "Dormant"))
        result = self.inspect(args, self.complete(args), model_labels=labels,
            expected_model_label_sha256=wire.digest(labels), dataset_labels=labels,
            expected_dataset_label_sha256=wire.digest(labels), checkpoint_config=cfg,
            expected_config_sha256=wire.digest(cfg))
        self.assertEqual(result["EffectivePrimaryCoverage"]["ModelLabelsMissingActivePrimaryTree"]["Sample"], ["Dormant"])
        self.assertEqual(result["EffectivePrimaryCoverage"]["DisabledRows"], 1)
        self.assertEqual(result["ModelDiagnostics"]["ModelLabelsMissingPrimaryTree"]["Count"], 0)

    def test_each_pin_required(self):
        for field in ("expected_claims_id", "expected_candidate_id",
                      "expected_model_label_sha256", "expected_dataset_label_sha256",
                      "expected_config_sha256"):
            with self.subTest(field=field), self.assertRaises(wire.SnapshotWireError):
                self.inspect(**{field: "0"*64})

    def test_stale_claims_cannot_use_prior_candidate(self):
        state = self.complete(self.args, "KEEP_LOCAL")
        original = self.inspect()
        with self.assertRaises(wire.SnapshotWireError):
            self.inspect(state=state, expected_candidate_id=original["CandidateVersionId"])

    def test_blocked_or_incomplete_never_inspects_model(self):
        incomplete = multi.start_review(**self.args)
        cycle = inputs(external=pair(t=tree(BASE_EDGE, ("Child", "Root", "", "contains", ""))))
        with patch.object(ready.model, "inspect_model_index", side_effect=AssertionError("model diagnostic unexpected")):
            self.assertEqual(self.inspect(state=incomplete)["Status"], "CLAIMS_INCOMPLETE")
            result = self.inspect(cycle, self.complete(cycle))
            self.assertEqual(result["Status"], "STRUCTURAL_REVIEW_BLOCKED")
            self.assertIsNone(result["ModelDiagnostics"])

    def test_tf_requires_no_hf_config_and_remains_unverified(self):
        result = self.inspect(model_type="TF15Bert", checkpoint_config=None,
                              expected_config_sha256=None)
        self.assertIsNone(result["ModelDiagnostics"]["CheckpointLabelMapsMatch"])
        self.assertFalse(result["WeightHeadVerified"])
        with self.assertRaises(wire.SnapshotWireError):
            self.inspect(model_type="TF15Bert")

    def test_digest_binds_raw_metadata_and_no_bytes_returned(self):
        a = self.inspect()
        labels = b"Root\r\nChild\r\n"
        b = self.inspect(dataset_labels=labels, expected_dataset_label_sha256=wire.digest(labels))
        self.assertNotEqual(a["DiagnosticId"], b["DiagnosticId"])
        self.assertEqual(a, self.inspect())
        self.assertNotIn("TreeBytes", a)
        self.assertNotIn("ClassBytes", a)
        self.assertFalse(a["ModelDiagnostics"]["ArtifactAuthenticityVerified"])

    def test_bad_detail_choice_cannot_enter_model_diagnostic(self):
        args = inputs(external=pair(c=meta(("Child", "新", "X"*1100, ""))))
        packet = decision.build_decision_packet(**args)
        with self.assertRaises(wire.SnapshotWireError):
            ready.inspect_candidate_model(claims=claims(packet, "TAKE_EXTERNAL"),
                expected_claims_id="0"*64, expected_candidate_id="0"*64,
                model_type="TF15Bert", model_labels=b"Child\n",
                expected_model_label_sha256="0"*64, dataset_labels=b"Child\n",
                expected_dataset_label_sha256="0"*64, **args)


if __name__ == "__main__":
    unittest.main()
