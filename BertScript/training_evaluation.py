"""Pure, single-label evaluation for BL-003; no model or filesystem access.

Rows are caller-supplied (truth, prediction) labels for ONE split and unit.
This computes descriptive metrics, not provenance or independent-test validity.
"""
from collections import Counter
from collections.abc import Mapping


def _label(value):
    return isinstance(value, str) and bool(value.strip()) and value == value.strip()


def _ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def _aggregate(rows, metric, weighted=False):
    # Only supported labels can be evaluated. Undefined values stay excluded,
    # with their exact denominators exposed rather than silently filled with 0.
    valid = [row for row in rows if row["support"] and row[metric] is not None]
    weights = [row["support"] if weighted else 1 for row in valid]
    denominator = sum(weights)
    return {
        "value": _ratio(sum(row[metric] * weight for row, weight in zip(valid, weights)),
                        denominator),
        "defined_labels": len(valid),
        "denominator": denominator,
    }


def evaluate_single_label(model_labels, rows, *, split, unit):
    """Evaluate explicit, exact label strings without changing their order.

    Truth None is unlabeled; a nonempty truth outside the model label space is
    counted separately. Both are excluded from in-model metrics. Predictions
    must belong to the supplied model labels, even for excluded rows. The
    caller must establish the label order, split, unit and row provenance.
    No inference, score calibration, document aggregation or training counts
    are performed here. The returned data is JSON-compatible.
    """
    if split not in ("train", "dev", "test"):
        raise ValueError("split must be train, dev or test")
    if unit not in ("fragment", "document"):
        raise ValueError("unit must be fragment or document")
    if not isinstance(model_labels, (list, tuple)) or not model_labels:
        raise ValueError("model_labels must be a nonempty ordered list or tuple")
    if any(not _label(label) for label in model_labels):
        raise ValueError("invalid model label")
    labels = tuple(model_labels)
    space = set(labels)
    if len(space) != len(labels):
        raise ValueError("duplicate model label")

    truth_counts = Counter()
    prediction_counts = Counter()
    pairs = Counter()
    out_of_space = Counter()
    unlabeled = 0
    total = 0
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) != 2:
            raise ValueError("each row must contain exactly truth and prediction")
        truth, prediction = row
        if not _label(prediction) or prediction not in space:
            raise ValueError("prediction is outside model label space")
        total += 1
        if truth is None:
            unlabeled += 1
            continue
        if not _label(truth):
            raise ValueError("invalid truth label")
        if truth not in space:
            out_of_space[truth] += 1
            continue
        truth_counts[truth] += 1
        prediction_counts[prediction] += 1
        pairs[truth, prediction] += 1

    per_label = []
    for label in labels:
        support = truth_counts[label]
        predicted = prediction_counts[label]
        tp = pairs[label, label]
        per_label.append({
            "label": label, "support": support, "predicted": predicted,
            "tp": tp, "fp": predicted - tp, "fn": support - tp,
            "precision": _ratio(tp, predicted),
            "recall": _ratio(tp, support),
            "f1": _ratio(2 * tp, support + predicted) if support else None,
            "support_status": "EVALUABLE" if support else "NO_SUPPORT",
        })

    evaluated = sum(truth_counts.values())
    correct = sum(row["tp"] for row in per_label)
    accuracy = _ratio(correct, evaluated)
    label_order = {label: index for index, label in enumerate(labels)}
    confusion = [
        {"truth": truth, "prediction": prediction, "count": count}
        for (truth, prediction), count in sorted(
            pairs.items(), key=lambda entry: (label_order[entry[0][0]],
                                              label_order[entry[0][1]]))
    ]
    return {
        "schema_version": 1,
        "split": split,
        "unit": unit,
        "model_labels": list(labels),
        "total_rows": total,
        "evaluated_rows": evaluated,
        "unlabeled_rows": unlabeled,
        "out_of_space_rows": sum(out_of_space.values()),
        "out_of_space_truth": [
            {"label": label, "support": count}
            for label, count in sorted(out_of_space.items())
        ],
        "coverage": _ratio(evaluated, total),
        "supported_labels": sum(row["support"] > 0 for row in per_label),
        "accuracy": accuracy,
        "micro": {metric: accuracy for metric in ("precision", "recall", "f1")},
        "macro": {metric: _aggregate(per_label, metric)
                  for metric in ("precision", "recall", "f1")},
        "weighted": {metric: _aggregate(per_label, metric, weighted=True)
                     for metric in ("precision", "recall", "f1")},
        "per_label": per_label,
        "confusion": confusion,
    }


DEFAULT_DOCUMENT_BOUNDS = (5, 10, 20, 50, 100)
TRAINING_COUNT_FIELDS = ("documents", "fragments", "training_rows")


def evaluate_training_strata(model_labels, rows, *, split, unit,
                             training_counts, document_bounds=DEFAULT_DOCUMENT_BOUNDS):
    """Add descriptive training-document support strata to single-label metrics.

    Counts are explicit caller-supplied evidence, not inferred from eval rows.
    Missing labels or null fields mean unknown, not zero. Only documents
    determine the strata; fragments and actual training rows are independent
    fields (e.g. repeated samples may increase training_rows).
    """
    if not isinstance(document_bounds, (tuple, list)) or not 1 <= len(document_bounds) <= 32:
        raise ValueError("document_bounds must contain 1 to 32 positive integers")
    bounds = tuple(document_bounds)
    if any(type(value) is not int or value <= 0 for value in bounds):
        raise ValueError("document bounds must be positive integers")
    if any(left >= right for left, right in zip(bounds, bounds[1:])):
        raise ValueError("document bounds must be strictly increasing")
    if not isinstance(training_counts, Mapping):
        raise ValueError("training_counts must be a mapping")
    # Validate model labels and metadata before consuming evaluation rows.
    if (not isinstance(model_labels, (list, tuple)) or not model_labels
            or any(not _label(label) for label in model_labels)
            or len(set(model_labels)) != len(model_labels)):
        raise ValueError("model_labels must be unique ordered exact labels")
    if any(label not in model_labels for label in training_counts):
        raise ValueError("training count label outside model label space")
    counts = {}
    for label in model_labels:
        values = training_counts.get(label, {})
        if not isinstance(values, Mapping) or any(
                field not in TRAINING_COUNT_FIELDS for field in values):
            raise ValueError("invalid training count fields")
        known = {field: values.get(field) for field in TRAINING_COUNT_FIELDS}
        if any(value is not None and (type(value) is not int or value < 0)
               for value in known.values()):
            raise ValueError("training counts must be nonnegative integers or null")
        counts[label] = known

    report = evaluate_single_label(model_labels, rows, split=split, unit=unit)
    # Stable, mutually exclusive ranges; unknown and zero are separate.
    ranges = [("unknown", None, None), ("zero", 0, 0)]
    lower = 1
    for upper in bounds:
        ranges.append((f"{lower}-{upper}", lower, upper))
        lower = upper + 1
    ranges.append((f"{lower}+", lower, None))
    grouped = {key: [] for key, _, _ in ranges}
    for label_row in report["per_label"]:
        label_counts = counts[label_row["label"]]
        documents = label_counts["documents"]
        if documents is None:
            key = "unknown"
        elif documents == 0:
            key = "zero"
        else:
            key = next(key for key, low, high in ranges[2:]
                       if documents >= low and (high is None or documents <= high))
        label_row["training_counts"] = label_counts
        label_row["training_document_stratum"] = key
        grouped[key].append(label_row)

    strata = []
    for key, low, high in ranges:
        group = grouped[key]
        strata.append({
            "key": key, "min_documents": low, "max_documents": high,
            "labels": [row["label"] for row in group],
            "label_count": len(group),
            "supported_labels": sum(row["support"] > 0 for row in group),
            "support": sum(row["support"] for row in group),
            "tp": sum(row["tp"] for row in group),
            "fp": sum(row["fp"] for row in group),
            "fn": sum(row["fn"] for row in group),
            "macro": {metric: _aggregate(group, metric)
                      for metric in ("precision", "recall", "f1")},
            "weighted": {metric: _aggregate(group, metric, weighted=True)
                         for metric in ("precision", "recall", "f1")},
        })
    report["training_strata"] = {
        "schema_version": 1,
        "basis": "caller_supplied_training_documents",
        "document_bounds": list(bounds),
        "strata": strata,
        "unknown_document_labels": len(grouped["unknown"]),
        "known_document_labels": len(model_labels) - len(grouped["unknown"]),
        # Fragment correlations, sampling and run provenance are not established.
        "confidence_intervals": None,
    }
    return report
