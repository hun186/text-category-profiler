"""In-memory reviewed candidate run plan, not an execution or approval gate.

Only a trusted caller may supply independent content pins. Matching primary
metadata is a conservative prerequisite for this preview, not a final
runtime compatibility policy; actual weights and supplementary graph
semantics remain unverified. Never fall back to a local pair.
"""
from dataclasses import dataclass

from scripts import bl002_candidate_model_preview as readiness
from scripts import bl002_memory_candidate_preview as candidate
from scripts import bl002_multi_claim_preview as multi
from scripts import bl002_run_pin_preview as run
from scripts import bl002_snapshot_wire_preview as wire

MATCH = "PRIMARY_METADATA_MATCH_WEIGHT_HEAD_UNVERIFIED"


@dataclass(frozen=True, slots=True)
class ReviewedRunPlan:
    """Internal immutable bytes via the existing run pin; never send to GUI."""
    claims_id: str
    diagnostic_id: str
    pin: run.RunPinPreview
    plan_id: str


def _identity(claims_id, diagnostic_id, pin):
    return wire.digest(wire.canonical({
        "SchemaVersion": 1, "Kind": "BL002_REVIEWED_RUN_PLAN_PREVIEW",
        "ClaimsId": claims_id, "DiagnosticId": diagnostic_id,
        "RunId": pin.run_id, "CandidateVersionId": pin.pair_version_id,
        "PinId": pin.pin_id}))


def prepare_reviewed_run(*, run_id, claims, expected_claims_id,
                         expected_candidate_id, expected_diagnostic_id,
                         model_type, model_labels, expected_model_label_sha256,
                         dataset_labels, expected_dataset_label_sha256,
                         checkpoint_config=None, expected_config_sha256=None,
                         expected_outputs=None, expected_outputs_sha256=None,
                         supplemental_trees=(), tree_order=("primary",), **inputs):
    """Recheck reviewed bytes and metadata; create an internal stage pin.

    The expected diagnostic ID must come from the preceding inspection;
    the current diagnostic is always recomputed. A complete but conflicting
    model or incomplete primary coverage produces no run plan. Even a
    successful plan is only a preview; no execution or fallback.
    """
    if not run._slot(run_id) or not wire.valid_id(expected_diagnostic_id):
        raise wire.SnapshotWireError("explicit run and diagnostic pins required")
    diagnostic = readiness.inspect_candidate_model(
        claims=claims, expected_claims_id=expected_claims_id,
        expected_candidate_id=expected_candidate_id, model_type=model_type,
        model_labels=model_labels, expected_model_label_sha256=expected_model_label_sha256,
        dataset_labels=dataset_labels, expected_dataset_label_sha256=expected_dataset_label_sha256,
        checkpoint_config=checkpoint_config, expected_config_sha256=expected_config_sha256,
        expected_outputs=expected_outputs, expected_outputs_sha256=expected_outputs_sha256,
        **inputs)
    common = {"SchemaVersion": 1, "RunId": run_id,
              "ClaimsId": expected_claims_id, "CandidateVersionId": diagnostic["CandidateVersionId"],
              "DiagnosticId": diagnostic.get("DiagnosticId"), "Plan": None,
              "PlanId": None, "PinId": None, "ModelStatus": diagnostic["Status"],
              "RuntimeActivated": False, "TrainingAuthorized": False,
              "InferenceAuthorized": False, "MergeAuthorized": False,
              "WeightHeadVerified": False, "SupplementaryParserVerified": False,
              "StageConsumptionVerified": False, "FilesModified": False}
    if diagnostic.get("DiagnosticId") is None:
        return {**common, "Status": diagnostic["Status"]}
    if diagnostic["DiagnosticId"] != expected_diagnostic_id:
        raise wire.SnapshotWireError("model diagnostic changed")
    if diagnostic["Status"] != MATCH:
        return {**common, "Status": "MODEL_METADATA_REVIEW_BLOCKED"}
    # Rebuild through current full-detail and candidate guards. Never use
    # client-provided candidate bytes or a prior diagnostic result as input.
    progress = multi.review_progress(claims=claims, **inputs)
    if progress["ClaimsId"] != expected_claims_id:
        raise wire.SnapshotWireError("claim revision changed")
    built = candidate.build_candidate_preview(claims=progress["Claims"], **inputs)
    pair = built["Candidate"]
    if pair is None or pair["VersionId"] != expected_candidate_id:
        raise wire.SnapshotWireError("reviewed candidate changed")
    pin = run.freeze_run_preview(run_id=run_id, source_mode="CANDIDATE_PREVIEW",
        primary_tree=pair["TreeBytes"], class_bytes=pair["ClassBytes"],
        expected_pair_id=expected_candidate_id, supplemental_trees=supplemental_trees,
        tree_order=tree_order, label_bytes=dataset_labels,
        expected_label_sha256=expected_dataset_label_sha256)
    plan_id = _identity(expected_claims_id, expected_diagnostic_id, pin)
    plan = ReviewedRunPlan(expected_claims_id, expected_diagnostic_id, pin, plan_id)
    return {**common, "Status": "REVIEWED_RUN_PLAN_PREVIEW_ONLY",
            "Plan": plan, "PlanId": plan_id, "PinId": pin.pin_id}


def stage_receipt_preview(plan, *, stage, expected_run_id, expected_plan_id,
                          expected_pin_id):
    """Validate the plan and return a content receipt, not stage execution.

    The caller retains expected run/plan/pin identities independently. The
    existing stage pin verifies exact bytes. Receipts expose only identities
    and lengths, never the raw classification or model label bytes.
    """
    if (type(plan) is not ReviewedRunPlan or type(plan.pin) is not run.RunPinPreview
            or not wire.valid_id(expected_plan_id) or plan.plan_id != expected_plan_id
            or not wire.valid_id(plan.claims_id) or not wire.valid_id(plan.diagnostic_id)
            or plan.pin.source_mode != "CANDIDATE_PREVIEW"
            or _identity(plan.claims_id, plan.diagnostic_id, plan.pin) != expected_plan_id):
        raise wire.SnapshotWireError("invalid or stale reviewed run plan")
    supplied = run.stage_inputs_preview(plan.pin, stage=stage,
        expected_run_id=expected_run_id, expected_pin_id=expected_pin_id)
    return {"SchemaVersion": 1, "Status": "REVIEWED_STAGE_RECEIPT_PREVIEW_ONLY",
            "Stage": supplied["Stage"], "RunId": supplied["RunId"],
            "PlanId": plan.plan_id, "PinId": supplied["PinId"],
            "ClaimsId": plan.claims_id, "DiagnosticId": plan.diagnostic_id,
            "CandidateVersionId": plan.pin.pair_version_id,
            "OrderedTrees": [{"Slot": name, "Sha256": wire.digest(raw), "Bytes": len(raw)}
                             for name, raw in supplied["OrderedTrees"]],
            "ClassSha256": wire.digest(supplied["ClassBytes"]),
            "LabelListSha256": wire.digest(supplied["LabelBytes"]),
            "SupplementaryParserVerified": False, "WeightHeadVerified": False,
            "StageConsumptionVerified": False, "RuntimeActivated": False,
            "InferenceAuthorized": False, "TrainingAuthorized": False,
            "MergeAuthorized": False, "FilesModified": False}
