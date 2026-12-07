"""Comment-aware diagnostics and conservative candidate transition guard.

The wire pair remains raw, immutable CSV bytes. Effective graph checks
exclude unambiguously suppressed physical rows; no rewrite or uncomment.
Leading-hash targets are hints, not proof of identity or authorization.
Quoted/multiline discrepancies remain blocked, even if aggregate counts match.
"""
from collections import Counter
import csv
import io

from scripts import bl002_pair_difference_preview as diff
from scripts import bl002_legacy_tree_parser_preview as legacy
from scripts import bl002_snapshot_wire_preview as wire
from scripts import bl002_three_way_difference_preview as three


def project_tree(raw):
    """Internal projection of strict CSV records against legacy line semantics."""
    rows = diff._rows(raw, wire.TREE_HEADERS, metadata=False)
    text = raw.decode("utf-8-sig")
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    lines = iter(io.StringIO(text, newline=""))
    next(reader)
    prior = reader.line_num
    for _ in range(prior):
        next(lines)
    active, disabled, ambiguous = [], [], []
    active_keys, disabled_targets = Counter(), Counter()
    unresolved = 0
    for i, _ in enumerate(reader):
        span = reader.line_num - prior
        prior = reader.line_num
        first = next(lines)
        for _ in range(span - 1):
            next(lines)
        row = rows[i]
        normal = tuple(legacy._legacy_label(x.strip(), False) for x in row[:2])
        before = legacy._line_edge(first, False, strip_comment=False)
        after = legacy._line_edge(first, False)
        if span != 1 or before != normal or not all(normal):
            ambiguous.append(i + 1)
        elif after == normal:
            active.append(row)
            active_keys[normal] += 1
        elif after is None and "#" in first:
            disabled.append(row)
            stripped = first.lstrip()
            target = (legacy._line_edge(stripped[1:], False)
                      if stripped.startswith("#") else None)
            if target is not None and all(target):
                disabled_targets[target] += 1
            else:
                unresolved += 1
        else:
            ambiguous.append(i + 1)
    # Per-record checks above are primary; verify the complete effective
    # sequence as well, including legacy header handling.
    sequence_matches = (
        legacy._legacy_edges(raw, False)
        == [tuple(legacy._legacy_label(x.strip(), False) for x in row[:2])
            for row in active])
    return {"active": active, "disabled": disabled, "ambiguous": ambiguous,
            "active_keys": active_keys, "disabled_targets": disabled_targets,
            "unresolved": unresolved, "sequence_matches": sequence_matches}


def _summary(p):
    return {"ActiveRows": len(p["active"]), "DisabledRows": len(p["disabled"]),
            "AmbiguousRows": len(p["ambiguous"]),
            "UnresolvedDisabledTargets": p["unresolved"],
            "EffectiveSequenceMatchesLegacy": p["sequence_matches"]}


def _transitions(before, after):
    a, b = before["active_keys"], after["active_keys"]
    old_disabled, new_disabled = before["disabled_targets"], after["disabled_targets"]
    increased, decreased = b - a, a - b
    return {
        "ActiveEndpointOccurrenceIncrease": sum(increased.values()),
        "ActiveEndpointOccurrenceDecrease": sum(decreased.values()),
        "PossibleActivationTargets": diff._summary(set(increased) & set(old_disabled)),
        "PossibleDeactivationTargets": diff._summary(set(decreased) & set(new_disabled)),
        "DisabledRowOccurrencesRemovedOrChanged": sum(
            (Counter(before["disabled"]) - Counter(after["disabled"])).values()),
        "DisabledRowOccurrencesAddedOrChanged": sum(
            (Counter(after["disabled"]) - Counter(before["disabled"])).values()),
        "ActiveChangesWithUnresolvedDisabledTargets": bool(
            (increased or decreased) and (before["unresolved"] or after["unresolved"])),
    }


def compare_comment_states(*, base_tree, base_class, expected_base_id,
                           local_tree, local_class, expected_local_id,
                           external_tree, external_class, expected_external_id):
    """Three pinned raw pairs, active/disabled diagnostics only, no ancestry."""
    for t, c, pin in ((base_tree, base_class, expected_base_id),
                      (local_tree, local_class, expected_local_id),
                      (external_tree, external_class, expected_external_id)):
        three._pair(t, c, pin)
    base, local, external = map(project_tree, (base_tree, local_tree, external_tree))
    return {
        "SchemaVersion": 1, "Status": "COMMENT_STATE_DIAGNOSTIC_ONLY",
        "PairVersionIds": {"Base": expected_base_id, "Local": expected_local_id,
                           "External": expected_external_id},
        "Base": _summary(base), "Local": _summary(local), "External": _summary(external),
        "BaseToLocal": _transitions(base, local),
        "BaseToExternal": _transitions(base, external),
        "LocalToExternal": _transitions(local, external),
        "CommonBaseEstablished": False, "MergeAuthorized": False,
        "RuntimeActivated": False, "FilesModified": False,
    }


def candidate_guard(local, candidate):
    """Reject ambiguous projections or unapproved comment-state transitions.

    Inputs are projections from project_tree, not untrusted claims. This guard
    is deliberately conservative: adding a suppressed row is allowed, but
    modifying/removing a historical suppressed row or changing its potential
    active endpoint multiplicity requires a separate policy. No automatic
    activation or deactivation is authorized, even by generic row decisions.
    """
    transitions = _transitions(local, candidate)
    blocked = (
        bool(local["ambiguous"] or candidate["ambiguous"])
        or not local["sequence_matches"] or not candidate["sequence_matches"]
        or bool(transitions["PossibleActivationTargets"]["Count"])
        or bool(transitions["PossibleDeactivationTargets"]["Count"])
        or bool(transitions["DisabledRowOccurrencesRemovedOrChanged"])
        or transitions["ActiveChangesWithUnresolvedDisabledTargets"])
    return {"Local": _summary(local), "Candidate": _summary(candidate),
            "Transitions": transitions, "Blocked": blocked,
            "CommentActivationAuthorized": False}
