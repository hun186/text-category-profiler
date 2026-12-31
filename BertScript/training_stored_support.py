"""Descriptive evaluation by stored TRAIN rows, not documents or exposure."""
from pathlib import Path

from BertScript.evaluation_dataset_inventory import inspect_legacy_dataset_copy, _copy_state
from BertScript.evaluation_legacy_results import _regular_copy_state
from BertScript.evaluation_snapshot import MAX_LABEL_BYTES, _read_labels
from BertScript.training_evaluation import _aggregate

BOUNDS = (50, 100, 200, 500, 1000)


def stored_train_support(directory, report):
    """Join explicit offline Train copy to one already validated evaluation.

    Exact ordered LabelList required. Missing label in a complete inventory
    is zero stored rows, not proof of unseen training examples.
    """
    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("offline training directory required")
    database = root / "train.sql3"
    label_file = root / "TopicAnalysis_LabelList.txt"
    before = _copy_state(database), _regular_copy_state(label_file)
    with label_file.open("rb") as stream:
        labels = _read_labels(stream.read(MAX_LABEL_BYTES + 1))
    if labels != report["model_labels"]:
        raise ValueError("training copy LabelList order mismatch")
    inventory = inspect_legacy_dataset_copy(root, split="train")
    if (_copy_state(database), _regular_copy_state(label_file)) != before:
        raise ValueError("training copy changed during support inspection")
    counts = {item["label"]: item["stored_rows"] for item in inventory["labels"]}
    space = set(labels)
    outside = sum(n for label, n in counts.items() if label not in space)
    per_label, strata = group_support(report, counts)
    return {"basis": "OFFLINE_TRAIN_STORED_ROWS", "total_stored_rows": inventory["total_stored_rows"],
            "out_of_space_stored_rows": outside, "per_label": per_label, "strata": strata,
            "original_documents": None, "actual_training_rows": None,
            "model_consumption_verified": False}


def group_support(report, counts):
    """Descriptive F1 strata using the complete evaluation confusion metrics."""
    ranges = [("0", 0, 0)]
    lower = 1
    for upper in BOUNDS:
        ranges.append((f"{lower}-{upper}", lower, upper))
        lower = upper + 1
    ranges.append((f"{lower}+", lower, None))
    groups = {key: [] for key, _, _ in ranges}
    per_label = {}
    for row in report["per_label"]:
        n = counts.get(row["label"], 0)
        key = next(key for key, low, high in ranges if n >= low and (high is None or n <= high))
        groups[key].append(row)
        per_label[row["label"]] = n
    strata = []
    for key, _, _ in ranges:
        group = groups[key]
        strata.append({"range": key, "label_count": len(group),
                       "supported_labels": sum(row["support"] > 0 for row in group),
                       "support": sum(row["support"] for row in group),
                       "macro_f1": _aggregate(group, "f1"),
                       "weighted_f1": _aggregate(group, "f1", weighted=True),
                       "tp": sum(row["tp"] for row in group),
                       "fp": sum(row["fp"] for row in group),
                       "fn": sum(row["fn"] for row in group)})
    return per_label, strata
