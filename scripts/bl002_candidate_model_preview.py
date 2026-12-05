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
                            expected_outputs=None, expected_outputs_sha256=None,
                            **inputs):
    """Rebuild reviewed candidate and bind diagnostic to exact metadata bytes.

    Candidate identity must be retained from an explicit preceding preview.
    No implicit fallback to local data, automatic label index extension or
    inference readiness claim. Returns summaries only, never source bytes.
    """
    # Optional explicit direct-taxonomy output scope, not inferred from
    # graph topology. Caller must independently establish intended scope
    # (e.g. actual converted train OutLabel export); no DB is read here.
    output_scope = None
    if expected_outputs is not None or expected_outputs_sha256 is not None:
        _verify_blob(expected_outputs, expected_outputs_sha256, model.MAX_LABEL_BYTES)
        output_scope = model._labels(expected_outputs)
        if len(output_scope) < 2 or output_scope != tuple(sorted(output_scope)):
            raise wire.SnapshotWireError("expected output labels must be sorted distinct training labels")
    progress = multi.review_progress(claims=claims, **inputs)
    if (not wire.valid_id(expected_claims_id)
            or expected_claims_id != progress["ClaimsId"]
            or not wire.valid_id(expected_candidate_id)):
        raise wire.SnapshotWireError("explicit current claims and candidate pins required")
    common = {"SchemaVersion": 1, "PacketId": progress["PacketId"],
              "ClaimsId": progress["ClaimsId"], "PairVersionIds": progress["PairVersionIds"],
              "CandidateVersionId": None, "ModelDiagnostics": None,
              "EffectivePrimaryCoverage": None, "ExplicitOutputScope": None, "InferenceAuthorized": False,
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
    scope = None
    if output_scope is None:
        coverage_gap = any(isinstance(v, dict) and v["Count"] for v in coverage.values())
    else:
        outputs = set(output_scope)
        parents = {parent for parent, _ in projection["active_keys"]}
        children = {child for _, child in projection["active_keys"]}
        non_outputs = nodes - outputs
        scope = {"Policy": "EXPLICIT_DIRECT_TAXONOMY_OUTPUTS",
                 "ExpectedOutputsSha256": expected_outputs_sha256,
                 "ExpectedOutputCount": len(output_scope),
                 "OutputOrderMatchesModel": output_scope == model._labels(model_labels),
                 "OutputOrderMatchesDataset": output_scope == model._labels(dataset_labels),
                 "ExpectedOutputsMissingModel": diff._summary(outputs - trained),
                 "UnexpectedModelOutputs": diff._summary(trained - outputs),
                 "ExpectedOutputsMissingActivePrimaryTree": diff._summary(outputs - nodes),
                 "ExpectedOutputsMissingPrimaryMetadata": diff._summary(outputs - metadata),
                 "NonOutputParentNodes": diff._summary(non_outputs & parents),
                 "NonOutputLeafNodes": diff._summary(non_outputs & (children - parents)),
                 "OutputParentNodes": diff._summary(outputs & parents),
                 "MetadataOutsideExpectedOutputs": diff._summary(metadata - outputs),
                 "TrainingRowsVerified": False, "OutputScopeAuthenticated": False,
                 "LabelConversionModeVerified": False}
        # Non-output taxonomy nodes are informational, not missing indices.
        # Required outputs still need primary graph and exact metadata.
        coverage_gap = bool(scope["ExpectedOutputsMissingActivePrimaryTree"]["Count"]
                            or scope["ExpectedOutputsMissingPrimaryMetadata"]["Count"])
    scope_mismatch = scope is not None and not (
        scope["OutputOrderMatchesModel"] and scope["OutputOrderMatchesDataset"])
    status = ("MODEL_INDEX_MISMATCH" if diagnostic["Status"] == "INDEX_MISMATCH" or scope_mismatch
              else "PRIMARY_COVERAGE_REVIEW_REQUIRED" if coverage_gap
              else "PRIMARY_METADATA_MATCH_WEIGHT_HEAD_UNVERIFIED")
    identity_body = {
        "SchemaVersion": 1, "ClaimsId": progress["ClaimsId"],
        "CandidateVersionId": expected_candidate_id, "ModelType": model_type,
        "ModelLabelListSha256": expected_model_label_sha256,
        "DatasetLabelListSha256": expected_dataset_label_sha256,
        "CheckpointConfigSha256": expected_config_sha256}
    if scope is not None:
        identity_body["ExpectedOutputScopeSha256"] = expected_outputs_sha256
    identity = wire.digest(wire.canonical(identity_body))
    return {**common, "Status": status, "DiagnosticId": identity,
            "CandidateVersionId": expected_candidate_id,
            "ModelDiagnostics": diagnostic, "EffectivePrimaryCoverage": coverage,
            "ExplicitOutputScope": scope}
