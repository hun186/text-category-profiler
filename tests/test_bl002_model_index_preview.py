"""Synthetic index-map diagnostics, no model loading or real data."""
import json
import unittest

from scripts import bl002_model_index_preview as idx
from scripts import bl002_snapshot_wire_preview as wire
from tests.test_bl002_pair_difference_preview import tree, meta, BASE_EDGE, BASE_META
from tests.test_bl002_three_way_difference_preview import pair


def config(labels=("Root", "Child"), **changes):
    body = {"id2label": {str(i): name for i, name in enumerate(labels)},
            "label2id": {name: i for i, name in enumerate(labels)}}
    body.update(changes)
    return json.dumps(body).encode()


def inspect(model=b"Root\nChild\n", dataset=b"Root\nChild\n",
            checkpoint=None, model_type="PytorchMMBERT", p=None):
    t, c, vid = pair() if p is None else p
    if checkpoint is None and model_type != "TF15Bert":
        checkpoint = config()
    return idx.inspect_model_index(model_type=model_type, model_labels=model,
        dataset_labels=dataset, checkpoint_config=checkpoint,
        candidate_tree=t, candidate_class=c, expected_candidate_id=vid)


class ModelIndexTests(unittest.TestCase):
    def test_matching_maps_never_authorize_inference(self):
        result = inspect()
        self.assertEqual(result["Status"], "LABEL_MAPS_MATCH_WEIGHT_HEAD_UNVERIFIED")
        self.assertTrue(result["OrderedLabelListsMatch"])
        self.assertTrue(result["CheckpointLabelMapsMatch"])
        for key in ("WeightHeadVerified", "ArtifactAuthenticityVerified",
                    "InferenceAuthorized", "RuntimeActivated", "FilesModified"):
            self.assertFalse(result[key])

    def test_same_labels_reordered_are_mismatch(self):
        result = inspect(dataset=b"Child\nRoot\n")
        self.assertEqual(result["Status"], "INDEX_MISMATCH")
        self.assertEqual(result["SharedLabelsWithDifferentIndices"]["Count"], 2)

    def test_new_dataset_label_not_old_model_index(self):
        result = inspect(dataset=b"Root\nChild\nNew\n")
        self.assertEqual(result["Status"], "INDEX_MISMATCH")
        self.assertEqual(result["DatasetOnlyLabels"]["Sample"], ["New"])

    def test_checkpoint_maps_must_agree_both_directions(self):
        for raw in (config(("Child", "Root")),
                    config(label2id={"Root": 1, "Child": 0}),
                    config(num_labels=3)):
            with self.subTest(raw=raw):
                self.assertEqual(inspect(checkpoint=raw)["Status"], "INDEX_MISMATCH")

    def test_exact_label_case_preserved(self):
        result = inspect(dataset=b"Root\nchild\n")
        self.assertEqual(result["DatasetOnlyLabels"]["Sample"], ["child"])
        self.assertEqual(result["ModelOnlyLabels"]["Sample"], ["Child"])

    def test_crlf_and_whitespace_match_production_loader(self):
        result = inspect(dataset=b" Root \r\nChild\r\n")
        self.assertTrue(result["OrderedLabelListsMatch"])
        self.assertNotEqual(result["ModelLabelListSha256"], result["DatasetLabelListSha256"])

    def test_invalid_labels_rejected(self):
        for raw in (b"", b"Root\n\n", b"Root\nRoot\n", b"\xef\xbb\xbfRoot\n", b"Root\x00\n", b"\xff"):
            with self.subTest(raw=raw), self.assertRaises(wire.SnapshotWireError):
                inspect(dataset=raw)

    def test_invalid_checkpoint_claims_rejected(self):
        for raw in (b"{}", b'{"id2label":{},"id2label":{},"label2id":{}}',
                    config(label2id={"Root": False, "Child": 1}), b'{"x":NaN}'):
            with self.subTest(raw=raw), self.assertRaises(wire.SnapshotWireError):
                inspect(checkpoint=raw)

    def test_tf_label_match_does_not_verify_head(self):
        result = inspect(model_type="TF15Bert")
        self.assertEqual(result["Status"], "LABEL_LIST_MATCH_TF_HEAD_UNVERIFIED")
        self.assertIsNone(result["CheckpointLabelMapsMatch"])
        self.assertFalse(result["WeightHeadVerified"])

    def test_candidate_growth_not_index_extension(self):
        p = pair(t=tree(BASE_EDGE, ("Child", "New", "", "contains", "")),
                 c=meta(BASE_META, ("New", "新", "", "")))
        result = inspect(p=p)
        self.assertTrue(result["OrderedLabelListsMatch"])
        self.assertEqual(result["PrimaryMetadataLabelsOutsideModel"]["Sample"], ["New"])
        self.assertFalse(result["SupplementaryTreesVerified"])

    def test_primary_graph_gap_not_full_taxonomy_verdict(self):
        result = inspect(p=pair(t=tree(("Other", "Child", "", "contains", ""))))
        self.assertEqual(result["ModelLabelsMissingPrimaryTree"]["Sample"], ["Root"])
        self.assertFalse(result["SupplementaryTreesVerified"])
        self.assertFalse(result["InferenceAuthorized"])

    def test_candidate_pin_mismatch_rejected(self):
        t, c, _ = pair()
        with self.assertRaises(wire.SnapshotWireError):
            inspect(p=(t, c, "0" * 64))


if __name__ == "__main__":
    unittest.main()
