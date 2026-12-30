"""Associate explicitly selected offline receipt with observed model evidence."""
from BertScript.training_receipt_reader import read_training_receipt_copy
from BertScript.training_stored_support import group_support
from BertScript.dataset_content_receipt import PRODUCER_SCOPE


def prepared_support(receipt_path, catalog, evidence, *, content=None):
    """Require a complete, internally valid receipt present in the catalog.

    Matching observed files and receipt digest do not prove training lineage,
    model execution or optimizer exposure. Never select a receipt implicitly.
    """
    receipt = read_training_receipt_copy(receipt_path)
    row = catalog.get(receipt["run_id"])
    if (row is None or row.get("integrity") != "INTERNALLY_CONSISTENT"
            or row.get("receipt_sha256") != receipt["receipt_sha256"]):
        raise ValueError("training receipt not matched to catalog snapshot")
    manifest = receipt.get("checkpoint_observation", {}).get("model_manifest")
    if (receipt["status"] != "TRAIN_CALL_RETURNED" or manifest is None
            or manifest != evidence["observed_model_manifest"]):
        raise ValueError("completed training receipt and matching observed manifest required")
    report = evidence["report"]
    train, dev = (receipt["splits"][split] for split in ("train", "dev"))
    if [item["label"] for item in train["per_label"]] != report["model_labels"]:
        raise ValueError("prepared receipt LabelList order mismatch")
    counts = {item["label"]: item["prepared_rows"] for item in train["per_label"]}
    per_label, strata = group_support(report, counts)
    loaded = receipt.get("loaded_data")
    stage1 = loaded["stage1"] if loaded else {}
    matched_stage1 = bool(content and content["baseline_scope"] == PRODUCER_SCOPE
                          and stage1.get("status") == "MATCHED"
                          and stage1["content_receipt_sha256"] == content["content_receipt_sha256"]
                          and stage1["count_receipt_sha256"] == content["count_receipt_sha256"]
                          and all(row["content_status"] in ("ORDERED_CONTENT_MATCH", "BOTH_ZERO_EXPECTED_ABSENT")
                                  for row in content["splits"]))
    if matched_stage1:
        matched_stage1 = all(
            (row["declared_rows"], row["sha256"]) ==
            (loaded["splits"][row["split"]]["stored_rows"], loaded["splits"][row["split"]]["stored_sha256"])
            for row in content["splits"] if row["split"] in ("train", "dev"))
    return {
        "basis": "RECEIPT_PREPARED_TRAINER_INPUTS",
        "run_id": receipt["run_id"], "receipt_sha256": receipt["receipt_sha256"],
        "train_total": train["total_prepared_rows"], "dev_total": dev["total_prepared_rows"],
        "train_per_label": per_label,
        "dev_per_label": {item["label"]: item["prepared_rows"] for item in dev["per_label"]},
        "strata": strata, "train_max_length": receipt["configuration"]["max_length"],
        "prediction_max_length": evidence["observed_max_length"],
        "loaded_data": loaded, "matched_stage1": matched_stage1,
        "original_documents": None, "actual_training_rows": None,
        "training_lineage_verified": False, "optimizer_exposure_verified": False,
    }
