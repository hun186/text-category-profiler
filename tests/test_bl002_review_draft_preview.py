"""Synthetic-only portable draft serialization and restoration contracts."""
import json
import unittest
from unittest.mock import patch

from scripts import bl002_review_draft_preview as draft
from scripts import bl002_multi_claim_preview as multi
from scripts import bl002_review_decision_preview as decision
from scripts import bl002_snapshot_wire_preview as wire
from tests.test_bl002_pair_difference_preview import tree, meta, BASE_EDGE, BASE_META
from tests.test_bl002_three_way_difference_preview import pair
from tests.test_bl002_review_decision_preview import inputs, claims


class DraftTests(unittest.TestCase):
    def setUp(self):
        self.args = inputs(external=pair(
            t=tree(BASE_EDGE, ("Child", "New", "", "contains", "private remark")),
            c=meta(BASE_META, ("New", "新", "private explanation", ""))))
        self.packet = decision.build_decision_packet(**self.args)
        self.progress = multi.review_progress(
            claims=claims(self.packet, "KEEP_LOCAL"), **self.args)

    def export(self, progress=None, args=None):
        p = self.progress if progress is None else progress
        return draft.export_draft(claims=p["Claims"], expected_claims_id=p["ClaimsId"],
                                  **(self.args if args is None else args))

    def test_complete_roundtrip_does_not_restore_candidate_or_authority(self):
        raw = self.export()
        with patch.object(multi.candidate, "build_candidate_preview",
                          side_effect=AssertionError("unexpected candidate")):
            restored = draft.restore_draft(raw, **self.args)
        self.assertEqual(restored["Status"], "DRAFT_RESTORED_UNVERIFIED")
        self.assertEqual(restored["Progress"], self.progress)
        self.assertIsNone(restored["Candidate"])
        for key in ("ReviewerAuthenticated", "MergeAuthorized", "RuntimeActivated", "FilesModified"):
            self.assertFalse(restored[key])
        self.assertEqual(self.export(restored["Progress"]), raw)

    def test_partial_and_deferred_progress_restored(self):
        p = multi.start_review(**self.args)
        p = multi.edit_claim(claims=p["Claims"], expected_claims_id=p["ClaimsId"],
            item_id=self.packet["Items"][0]["ItemId"], action="DEFER", **self.args)
        restored = draft.restore_draft(self.export(p), **self.args)["Progress"]
        self.assertEqual(restored, p)
        self.assertEqual(restored["DeferredCount"], 1)
        self.assertEqual(restored["MissingCount"], 1)
        self.assertFalse(restored["CandidatePreviewEligible"])

    def test_wire_is_deterministic_and_no_classification_text(self):
        raw = self.export()
        self.assertEqual(raw, self.export())
        self.assertEqual(set(json.loads(raw)), {"DraftId", "Draft"})
        self.assertEqual(set(json.loads(raw)["Draft"]), draft.BODY_KEYS)
        for value in (b"private remark", b"private explanation", b"Child", b"TreeBytes",
                      b"ClassBytes", b"MergeAuthorized", b"Candidate", b"ReviewerAuthenticated"):
            self.assertNotIn(value, raw)

    def test_each_source_role_change_invalidates_restore(self):
        for role in ("base", "local", "external"):
            modified = dict(self.args)
            t, c, pin = pair(c=meta(("Child", "改", "", "")))
            modified.update({role+"_tree": t, role+"_class": c,
                             "expected_"+role+"_id": pin})
            with self.subTest(role=role), self.assertRaises(wire.SnapshotWireError):
                draft.restore_draft(self.export(), **modified)

    def test_stale_claim_digest_rejected_on_export(self):
        with self.assertRaises(wire.SnapshotWireError):
            draft.export_draft(claims=self.progress["Claims"],
                               expected_claims_id="0"*64, **self.args)

    def test_tampered_ids_schema_and_extra_keys_rejected(self):
        for field, value in (("ClaimsId", "0"*64), ("SchemaVersion", True),
                             ("Kind", "APPROVED"), ("PairVersionIds", {}),
                             ("Approved", True)):
            record = json.loads(self.export())
            record["Draft"][field] = value
            record["DraftId"] = wire.digest(wire.canonical(record["Draft"]))
            with self.subTest(field=field), self.assertRaises(wire.SnapshotWireError):
                draft.restore_draft(wire.canonical(record), **self.args)
        record = json.loads(self.export())
        record["DraftId"] = "0"*64
        with self.assertRaises(wire.SnapshotWireError):
            draft.restore_draft(wire.canonical(record), **self.args)

    def test_duplicate_keys_and_noncanonical_encoding_rejected(self):
        raw = self.export()
        for invalid in (raw+b"\n", b'{"DraftId":"duplicate",'+raw[1:],
                        b"\xff", b'{"Draft":NaN}', b"["*1500+b"]"*1500):
            with self.subTest(length=len(invalid)), self.assertRaises(wire.SnapshotWireError):
                draft.restore_draft(invalid, **self.args)

    def test_bound_and_immutable_bytes_required(self):
        raw = self.export()
        for invalid in (bytearray(raw), raw.decode(), b"", b"x"*(draft.MAX_DRAFT_BYTES+1)):
            with self.assertRaises(wire.SnapshotWireError):
                draft.restore_draft(invalid, **self.args)
        with patch.object(draft, "MAX_DRAFT_BYTES", 10):
            with self.assertRaises(wire.SnapshotWireError):
                self.export()

    def test_recomputed_digest_does_not_bypass_detail_validation(self):
        args = inputs(external=pair(c=meta(("Child", "改", "x"*1100, ""))))
        packet = decision.build_decision_packet(**args)
        payload = claims(packet, "TAKE_EXTERNAL")
        body = {"SchemaVersion": 1, "Kind": draft.KIND,
                "PairVersionIds": packet["PairVersionIds"],
                "ClaimsId": wire.digest(wire.canonical(payload)), "Claims": payload}
        raw = wire.canonical({"DraftId": wire.digest(wire.canonical(body)), "Draft": body})
        with self.assertRaises(wire.SnapshotWireError):
            draft.restore_draft(raw, **args)

    def test_valid_recomputed_draft_is_unverified_not_signature(self):
        # A person who can rewrite the draft can also recompute its digest.
        # Restoring a structurally valid altered claim proves no identity.
        p = multi.review_progress(claims=claims(self.packet, "TAKE_EXTERNAL"), **self.args)
        restored = draft.restore_draft(self.export(p), **self.args)
        self.assertFalse(restored["ReviewerAuthenticated"])
        self.assertFalse(restored["MergeAuthorized"])

    def test_restored_complete_draft_requires_fresh_candidate_guard(self):
        args = inputs(external=pair(t=tree(BASE_EDGE, ("Child", "Root", "", "contains", ""))))
        packet = decision.build_decision_packet(**args)
        p = multi.review_progress(claims=claims(packet, "TAKE_EXTERNAL"), **args)
        restored = draft.restore_draft(self.export(p, args), **args)
        self.assertIsNone(restored["Candidate"])
        result = multi.preview_review_candidate(claims=restored["Progress"]["Claims"],
            expected_claims_id=restored["Progress"]["ClaimsId"], **args)
        self.assertEqual(result["Status"], "STRUCTURAL_REVIEW_BLOCKED")


if __name__ == "__main__":
    unittest.main()
