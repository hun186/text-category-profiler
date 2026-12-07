"""Isolated model-label index diagnostic, no checkpoint loading or runtime use.

Existing model label ordering comes from TopicAnalysis_LabelList.txt, not
ClassTable. HF configuration is metadata evidence only; this does not
inspect weight tensors, authenticate artifacts or authorize model reuse.
"""
import io
import json

from scripts import bl002_snapshot_wire_preview as wire
from scripts import bl002_pair_difference_preview as diff
from scripts import bl002_three_way_difference_preview as three

MAX_LABEL_BYTES = 16_000_000
MAX_CONFIG_BYTES = 16_000_000
PYTORCH_TYPES = ("PytorchXLM", "PytorchRBTL3", "PytorchMMBERT")


def _labels(raw):
    if type(raw) is not bytes or not 1 <= len(raw) <= MAX_LABEL_BYTES:
        raise wire.SnapshotWireError("invalid label list byte budget")
    try:
        # Match production's utf-8 text reading / universal newlines / strip.
        # Refuse BOM rather than silently interpreting it as a different name.
        text = raw.decode("utf-8")
        if text.startswith("\ufeff"):
            raise wire.SnapshotWireError("unexpected label list BOM")
        labels = tuple(line.strip() for line in io.StringIO(text, newline=None))
    except UnicodeError as exc:
        raise wire.SnapshotWireError("invalid label list encoding") from exc
    if (not 1 <= len(labels) <= wire.MAX_ROWS or len(set(labels)) != len(labels)
            or any(not label or "\x00" in label for label in labels)):
        raise wire.SnapshotWireError("invalid or duplicate model labels")
    return labels


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise wire.SnapshotWireError("duplicate checkpoint config key")
        result[key] = value
    return result


def _constant(_):
    raise wire.SnapshotWireError("invalid checkpoint config constant")


def _hf_mapping_matches(raw, labels):
    if type(raw) is not bytes or not 1 <= len(raw) <= MAX_CONFIG_BYTES:
        raise wire.SnapshotWireError("invalid checkpoint config byte budget")
    try:
        config = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique,
                            parse_constant=_constant)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise wire.SnapshotWireError("invalid checkpoint config") from exc
    if type(config) is not dict:
        raise wire.SnapshotWireError("invalid checkpoint config object")
    by_id = config.get("id2label")
    by_name = config.get("label2id")
    if type(by_id) is not dict or type(by_name) is not dict:
        raise wire.SnapshotWireError("checkpoint label maps required")
    if any(type(value) is not int for value in by_name.values()):
        raise wire.SnapshotWireError("invalid checkpoint label index type")
    if "num_labels" in config and (type(config["num_labels"]) is not int
                                  or config["num_labels"] != len(labels)):
        return False
    return (by_id == {str(i): label for i, label in enumerate(labels)}
            and by_name == {label: i for i, label in enumerate(labels)})


def inspect_model_index(*, model_type, model_labels, dataset_labels,
                        candidate_tree, candidate_class, expected_candidate_id,
                        checkpoint_config=None):
    """Check current label-map consistency and primary-pair coverage only.

    Candidate bytes are pinned; inputs are supplied by a trusted caller.
    Supplementary TopicTree_AK4 / explicit trees, model weight dimensions,
    dataset rows and actual inference are outside this diagnostic.
    """
    if model_type not in (*PYTORCH_TYPES, "TF15Bert"):
        raise wire.SnapshotWireError("unsupported model type")
    trained, dataset = _labels(model_labels), _labels(dataset_labels)
    edges, metadata = three._pair(candidate_tree, candidate_class, expected_candidate_id)
    nodes = {label for key in edges for label in key}
    same = trained == dataset
    config_matches = None
    if model_type in PYTORCH_TYPES:
        config_matches = _hf_mapping_matches(checkpoint_config, trained)
    elif checkpoint_config is not None:
        raise wire.SnapshotWireError("TF15Bert config is not an HF mapping")
    trained_set, dataset_set = set(trained), set(dataset)
    index = {label: i for i, label in enumerate(trained)}
    if not same or config_matches is False:
        status = "INDEX_MISMATCH"
    elif config_matches is None:
        status = "LABEL_LIST_MATCH_TF_HEAD_UNVERIFIED"
    else:
        status = "LABEL_MAPS_MATCH_WEIGHT_HEAD_UNVERIFIED"
    return {
        "SchemaVersion": 1, "Status": status, "ModelType": model_type,
        "CandidateVersionId": expected_candidate_id,
        "ModelLabelListSha256": wire.digest(model_labels),
        "DatasetLabelListSha256": wire.digest(dataset_labels),
        "CheckpointConfigSha256": (wire.digest(checkpoint_config)
                                   if checkpoint_config is not None else None),
        "ModelLabelCount": len(trained), "DatasetLabelCount": len(dataset),
        "OrderedLabelListsMatch": same, "CheckpointLabelMapsMatch": config_matches,
        "ModelOnlyLabels": diff._summary(trained_set - dataset_set),
        "DatasetOnlyLabels": diff._summary(dataset_set - trained_set),
        "SharedLabelsWithDifferentIndices": diff._summary(
            {label for i, label in enumerate(dataset)
             if label in trained_set and index[label] != i}),
        "ModelLabelsMissingPrimaryTree": diff._summary(trained_set - nodes),
        "ModelLabelsMissingPrimaryMetadata": diff._summary(trained_set - set(metadata)),
        "PrimaryTreeLabelsOutsideModel": diff._summary(nodes - trained_set),
        "PrimaryMetadataLabelsOutsideModel": diff._summary(set(metadata) - trained_set),
        "SupplementaryTreesVerified": False, "WeightHeadVerified": False,
        "ArtifactAuthenticityVerified": False, "InferenceAuthorized": False,
        "RuntimeActivated": False, "FilesModified": False,
    }
