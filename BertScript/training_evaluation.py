"""Pure, single-label evaluation for BL-003; no model or filesystem access.

Rows are caller-supplied (truth, prediction) labels for ONE split and unit.
This computes descriptive metrics, not provenance or independent-test validity.
"""
from collections import Counter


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
