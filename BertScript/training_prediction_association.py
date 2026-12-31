"""Compare explicit offline training and prediction evidence, not names."""
from BertScript.training_receipt_reader import read_training_receipt_copy
from BertScript.prediction_evidence_reader import inspect_prediction_evidence_copy


def compare_training_prediction_copies(training_receipt, evidence_path, result_path):
    """Validate both artifacts and match observed known-file manifests exactly.

    Matching manifests support an observed-file association only. They do not
    authenticate authorship, prove causal training lineage or model execution.
    """
    training = read_training_receipt_copy(training_receipt)
    prediction = inspect_prediction_evidence_copy(evidence_path, result_path, limit=1)
    observation = training.get("checkpoint_observation", {})
    train_manifest = observation.get("model_manifest")
    pred_manifest = prediction["header"].get("model_manifest")
    if train_manifest is None or pred_manifest is None:
        status = "INSUFFICIENT_OBSERVED_MANIFESTS"
    elif train_manifest == pred_manifest:
        status = "MATCHED_OBSERVED_MANIFEST"
    else:
        status = "OBSERVED_MANIFEST_MISMATCH"
    return {
        "schema_version": 1, "status": status,
        "training_run_id": training["run_id"], "prediction_run_id": prediction["run_id"],
        "training_receipt_sha256": training["receipt_sha256"],
        "prediction_rows_sha256": prediction["rows_sha256"],
        "training_manifest_sha256": train_manifest["manifest_sha256"] if train_manifest else None,
        "prediction_manifest_sha256": pred_manifest["manifest_sha256"] if pred_manifest else None,
        "training_lineage_verified": False, "model_execution_verified": False,
        "source_authenticity_verified": False, "independent_test_verified": False,
    }
