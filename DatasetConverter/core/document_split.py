"""Deterministic, opt-in assignment of rows by observed document content."""

from collections import Counter, defaultdict
from itertools import repeat
import random

from DatasetConverter.core.dataset_lineage import DOCUMENT_COLUMN


def document_key(value):
    return value if isinstance(value, bytes) and len(value) == 32 else None


def split_document_groups(frame, fixed, plan, *, seed):
    """Keep known groups intact and reserve FixedTest matches for Test.

    Unknown regular rows stay in Train. Coverage takes priority over the
    requested ratios, followed by a greedy fit to global and per-label targets.
    Outputs use positional selection, including for non-unique input indices.
    """
    names = tuple(name for name, _ in plan.items())
    fixed_keys = {document_key(key) for key in fixed.get(DOCUMENT_COLUMN, ())}
    fixed_keys.discard(None)
    labels = frame["OutLabel"].tolist()
    keys = frame[DOCUMENT_COLUMN] if DOCUMENT_COLUMN in frame else repeat(None, len(frame))
    groups = defaultdict(list)
    positions = {name: [] for name in names}
    unknown_rows = 0
    for pos, value in enumerate(keys):
        key = document_key(value)
        if key is None:
            positions["train"].append(pos)
            unknown_rows += 1
        elif key in fixed_keys:
            positions["test"].append(pos)
        else:
            groups[key].append(pos)

    reserved_test_rows = len(positions["test"])
    totals = Counter(labels)
    per_split = {name: Counter(labels[pos] for pos in positions[name]) for name in names}
    group_labels = {key: Counter(labels[pos] for pos in members) for key, members in groups.items()}
    by_label = defaultdict(list)
    shuffled = sorted(groups)
    random.Random(seed).shuffle(shuffled)
    order = {key: idx for idx, key in enumerate(shuffled)}
    for key, counts in group_labels.items():
        for label in counts:
            by_label[label].append(key)

    def allocate(key, name):
        positions[name].extend(groups.pop(key))
        per_split[name].update(group_labels[key])

    # Start with the scarcest labels. A selected group can cover several.
    for label in sorted(totals, key=lambda label: (len(by_label[label]), label)):
        if per_split["train"][label] or not by_label[label]:
            continue
        key = min(by_label[label], key=lambda key: (
            -sum(not per_split["train"][item] for item in group_labels[key]),
            len(groups[key]), order[key],
        ))
        allocate(key, "train")

    targets = dict(plan.items())
    available = tuple(name for name in names if targets[name])

    def cost(name, size, counts):
        target = targets[name]
        delta = size * (2 * (len(positions[name]) - target) + size) / max(1, target)
        for label, added in counts:
            target_label = totals[label] * target / len(frame)
            delta += added * (2 * (per_split[name][label] - target_label) + added) / max(1, target_label)
        return delta

    for key in sorted(groups, key=lambda key: (-len(groups[key]), order[key])):
        size = len(groups[key])
        counts = sorted(group_labels[key].items())
        allocate(key, min(available, key=lambda name: cost(name, size, counts)))

    splits = tuple((name, frame.iloc[sorted(positions[name])].copy()) for name in names)
    return splits, {
        "unknown_regular_rows_in_train": unknown_rows,
        "regular_rows_reserved_for_fixed_test": reserved_test_rows,
        "labels_missing_train": sorted(totals.keys() - per_split["train"].keys()),
    }
