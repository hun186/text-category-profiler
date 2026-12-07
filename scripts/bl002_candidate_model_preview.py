"""Bind a reviewed candidate to explicit model metadata diagnostics.

No model weights, filesystem acquisition, Stage 2 caller, inference or
authorization. Primary effective endpoint coverage is distinct from raw
CSV coverage; supplementary graphs and weight dimensions remain unverified.
"""
from scripts import bl002_comment_state_preview as comments
from scripts import bl002_memory_candidate_preview as candidate
from scripts import bl002_model_index_preview as model
from scripts import bl002_multi_claim_preview as multi
from scripts import bl002_pair_difference_preview as diff
from scripts import bl002_snapshot_wire_preview as wire


def _verify_blob(raw, expected, limit):
    if (type(raw) is not bytes or not 1 <= len(raw) <= limit
            or not wire.valid_id(expected) or wire.digest(raw) != expected):
        raise wire.SnapshotWireError("invalid or stale model metadata pin")


def inspect_candidate_model(*, claims, expected_claims_id, expected_candidate_id,
                            model_type, model_labels, expected_model_label_sha256,
                            dataset_labels, expected_dataset_label_sha256,
                            checkpoint_config=None, expected_config_sha256=None,
                            **inputs):
    """Rebuild reviewed candidate and bind diagnostic to exact metadata bytes.

    Candidate identity must be retained from an explicit preceding preview.
    No implicit fallback to local data, automatic label index extension or
    inference readiness claim. Returns summaries only, never source bytes.
    """
    progress = multi.review_progress(claims=claims, **inputs)
    if (not wire.valid_id(expected_claims_id)
            or expected_claims_id != progress["ClaimsId"]
            or not wire.valid_id(expected_candidate_id)):
        raise wire.SnapshotWireError("explicit current claims and candidate pins required")
    common = {"SchemaVersion": 1, "PacketId": progress["PacketId"],
              "ClaimsId": progress["ClaimsId"], "PairVersionIds": progress["PairVersionIds"],
              "CandidateVersionId": None, "ModelDiagnostics": None,
              "EffectivePrimaryCoverage": None, "InferenceAuthorized": False,
              "TrainingAuthorized": False, "WeightHeadVerified": False,
              "SupplementaryTreesVerified": False, "RuntimeActivated": False,
              "ReviewerAuthenticated": False, "MergeAuthorized": False,
              "FilesModified": False}
    if not progress["CandidatePreviewEligible"]:
        return {**common, "Status": "CLAIMS_INCOMPLETE"}
    built = candidate.build_candidate_preview(claims=progress["Claims"], **inputs)
    if built["Candidate"] is None:
        return {**common, "Status": built["Status"]}
    pair = built["Candidate"]
    if pair["VersionId"] != expected_candidate_id:
        raise wire.SnapshotWireError("candidate version changed")
    _verify_blob(model_labels, expected_model_label_sha256, model.MAX_LABEL_BYTES)
    _verify_blob(dataset_labels, expected_dataset_label_sha256, model.MAX_LABEL_BYTES)
    if model_type in model.PYTORCH_TYPES:
        _verify_blob(checkpoint_config, expected_config_sha256, model.MAX_CONFIG_BYTES)
    elif checkpoint_config is not None or expected_config_sha256 is not None:
        raise wire.SnapshotWireError("unexpected checkpoint configuration pin")
    diagnostic = model.inspect_model_index(model_type=model_type,
        model_labels=model_labels, dataset_labels=dataset_labels,
        checkpoint_config=checkpoint_config, candidate_tree=pair["TreeBytes"],
        candidate_class=pair["ClassBytes"], expected_candidate_id=expected_candidate_id)
    projection = comments.project_tree(pair["TreeBytes"])
    if projection["ambiguous"] or not projection["sequence_matches"]:
        raise wire.SnapshotWireError("effective endpoint coverage unavailable")
    nodes = {label for key in projection["active_keys"] for label in key}
    trained = set(model._labels(model_labels))
    dataset = set(model._labels(dataset_labels))
    metadata = {row[0] for row in diff._rows(pair["ClassBytes"],
                                            wire.CLASS_HEADERS, metadata=True)}
    coverage = {"ActiveEndpointLabelsMissingFromModel": diff._summary(nodes - trained),
                "ModelLabelsMissingActivePrimaryTree": diff._summary(trained - nodes),
                "DatasetLabelsMissingActivePrimaryTree": diff._summary(dataset - nodes),
                "ModelLabelsMissingPrimaryMetadata": diff._summary(trained - metadata),
                "DatasetLabelsMissingPrimaryMetadata": diff._summary(dataset - metadata),
                "PrimaryMetadataLabelsOutsideModel": diff._summary(metadata - trained),
                "DisabledRows": len(projection["disabled"]),
                "EffectiveEndpointSequenceMatchesLegacy": True,
                "FullGraphVerified": False}
    status = ("MODEL_INDEX_MISMATCH" if diagnostic["Status"] == "INDEX_MISMATCH"
              else "PRIMARY_COVERAGE_REVIEW_REQUIRED"
              if any(isinstance(v, dict) and v["Count"] for v in coverage.values())
              else "PRIMARY_METADATA_MATCH_WEIGHT_HEAD_UNVERIFIED")
    identity = wire.digest(wire.canonical({
        "SchemaVersion": 1, "ClaimsId": progress["ClaimsId"],
        "CandidateVersionId": expected_candidate_id, "ModelType": model_type,
        "ModelLabelListSha256": expected_model_label_sha256,
        "DatasetLabelListSha256": expected_dataset_label_sha256,
        "CheckpointConfigSha256": expected_config_sha256}))
    return {**common, "Status": status, "DiagnosticId": identity,
            "CandidateVersionId": expected_candidate_id,
            "ModelDiagnostics": diagnostic, "EffectivePrimaryCoverage": coverage}
