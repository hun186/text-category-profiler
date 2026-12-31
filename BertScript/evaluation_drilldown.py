"""Bounded BL-003 row drill-down over a declared v1 evaluation snapshot.

No filesystem, text lookup, model inference or authorization is performed.
All selection predicates share the existing in-model metric population.
"""
from BertScript.evaluation_snapshot import validate_evaluation_snapshot

MAX_PAGE_SIZE = 200
MAX_SEARCH_LENGTH = 256
MODES = ("all", "evaluated", "correct", "incorrect", "unlabeled",
         "out_of_space", "support", "predicted", "tp", "fp", "fn", "cell")
SORT_KEYS = ("sample_id", "document_id", "truth", "prediction")


def query_evaluation_rows(snapshot, *, mode="all", label=None, truth=None,
                          prediction=None, stratum=None, search=None,
                          sort_by="sample_id", descending=False,
                          offset=0, limit=50):
    """Return matching sample metadata and exact counts for a fixed snapshot.

    A stratum selects true-label support for evaluated/correct/incorrect;
    for support/predicted/tp/fp/fn it restricts the metric's target label,
    not the row's true label (cross-stratum false positives remain visible).
    For a confusion cell it restricts the cell's true label. Stratum-only
    requests use mode=evaluated. Search is literal over supplied IDs/labels,
    never raw text. All modes preserve unique sample IDs and exclude
    unlabeled/out-of-space rows from any in-model metric population.
    """
    if mode not in MODES or sort_by not in SORT_KEYS:
        raise ValueError("invalid drill-down mode or sort key")
    if type(descending) is not bool:
        raise ValueError("descending must be boolean")
    if type(offset) is not int or offset < 0:
        raise ValueError("invalid offset")
    if type(limit) is not int or not 1 <= limit <= MAX_PAGE_SIZE:
        raise ValueError("invalid page limit")
    if search is not None and (
            not isinstance(search, str) or not 1 <= len(search) <= MAX_SEARCH_LENGTH):
        raise ValueError("invalid literal search")
    item = validate_evaluation_snapshot(snapshot)
    report = item["report"]
    space = set(report["model_labels"])
    metric_modes = ("support", "predicted", "tp", "fp", "fn")
    if mode in metric_modes:
        if not isinstance(label, str) or label not in space:
            raise ValueError("metric mode requires a model label")
    elif label is not None:
        raise ValueError("label is only valid for a metric mode")
    if mode == "cell":
        if (not isinstance(truth, str) or truth not in space
                or not isinstance(prediction, str) or prediction not in space):
            raise ValueError("cell requires two model labels")
    elif truth is not None or prediction is not None:
        raise ValueError("truth and prediction are only valid for cell mode")

    stratum_labels = None
    if stratum is not None:
        if not isinstance(stratum, str):
            raise ValueError("invalid training stratum")
        groups = {group["key"]: set(group["labels"])
                  for group in report["training_strata"]["strata"]}
        if stratum not in groups:
            raise ValueError("unknown training stratum")
        if mode in ("all", "unlabeled", "out_of_space"):
            raise ValueError("stratum requires an in-model evaluation mode")
        stratum_labels = groups[stratum]

    def matches(row):
        actual, predicted = row["truth"], row["prediction"]
        eligible = actual in space
        if mode == "all":
            return True
        if mode == "unlabeled":
            return actual is None
        if mode == "out_of_space":
            return actual is not None and not eligible
        if not eligible:
            return False
        if stratum_labels is not None:
            target = label if mode in metric_modes else actual
            if target not in stratum_labels:
                return False
        if mode == "evaluated":
            return True
        if mode == "correct":
            return actual == predicted
        if mode == "incorrect":
            return actual != predicted
        if mode == "support":
            return actual == label
        if mode == "predicted":
            return predicted == label
        if mode == "tp":
            return actual == predicted == label
        if mode == "fp":
            return predicted == label and actual != label
        if mode == "fn":
            return actual == label and predicted != label
        return actual == truth and predicted == prediction

    selected = [row for row in item["rows"] if matches(row)]
    base_count = len(selected)
    if search is not None:
        term = search.casefold()
        selected = [row for row in selected if any(
            value is not None and term in value.casefold()
            for value in (row["sample_id"], row["document_id"],
                          row["truth"], row["prediction"]))]
    # The original snapshot has unique sample IDs in canonical order.
    # Stable secondary sort preserves ID order for ties; missing values last
    # for either direction.
    present = [row for row in selected if row[sort_by] is not None]
    absent = [row for row in selected if row[sort_by] is None]
    present.sort(key=lambda row: row[sort_by], reverse=descending)
    ordered = present + absent
    page = ordered[offset:offset + limit]
    return {
        "schema_version": 1,
        "snapshot_id": item["snapshot_id"], "dataset_id": item["dataset_id"],
        "model_id": item["model_id"], "split": report["split"], "unit": report["unit"],
        "provenance_status": item["provenance_status"],
        "source_artifacts_verified": False,
        "independent_test_verified": False,
        "mode": mode, "label": label, "truth": truth, "prediction": prediction,
        "stratum": stratum, "search": search, "sort_by": sort_by,
        "descending": descending, "base_count": base_count,
        "matched_count": len(ordered), "offset": offset, "limit": limit,
        "next_offset": offset + len(page) if offset + len(page) < len(ordered) else None,
        "rows": [dict(row) for row in page],
        "raw_text_available": False, "model_input_text_available": False,
        "scores_available": False,
    }
