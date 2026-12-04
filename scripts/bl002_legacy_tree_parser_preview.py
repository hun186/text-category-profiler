"""Read-only legacy tree parser parity diagnostic for explicitly pinned bytes.

Characterizes LoadTree, LabelNormalizer.proc and CapWords at the pinned
source checkpoint. Tests compare this projection against the actual legacy
definitions in an isolated AST harness. Does not change production parsers,
choose a tree, approve a candidate, or establish downstream model parity.
"""
from collections import Counter, defaultdict
import csv
import io
import re

from scripts import bl002_pair_difference_preview as diff
from scripts import bl002_snapshot_wire_preview as wire


def _legacy_label(value, only_letters_digits):
    # LabelNormalizer splits on literal spaces, and CapWords(ignorePreposition=False)
    # independently uppercases the first character of each whitespace-split word.
    value = " ".join(" ".join(word[0].upper() + word[1:] for word in part.split())
                     for part in value.split(" "))
    if only_letters_digits:
        value = re.sub(r"\W+", "", value).replace("_", "")
    return value


def _line_edge(line, only_letters_digits, *, strip_comment=True):
    prefix = line.split("#", 1)[0] if strip_comment else line
    terms = [x.strip() for x in prefix.strip().split(",")]
    return (tuple(_legacy_label(x, only_letters_digits) for x in terms[:2])
            if len(terms) >= 3 else None)


def _comment_suppressed_indices(raw, normalized, only_letters_digits):
    """Identify unambiguous single-physical-line comment suppression only.

    Never excuse a quoted/multiline parsing discrepancy merely because a
    hash occurs somewhere in the record. Raw CSV validity is a separate
    wire requirement; arbitrary standalone comments outside that schema
    are not accepted by this diagnostic.
    """
    text = raw.decode("utf-8-sig")
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    lines = iter(io.StringIO(text, newline=""))
    next(reader)
    prior = reader.line_num
    for _ in range(prior):
        next(lines)
    suppressed = set()
    for index, _ in enumerate(reader):
        span = reader.line_num - prior
        prior = reader.line_num
        first = next(lines)
        for _ in range(span - 1):
            next(lines)
        if (span == 1 and "#" in first
                and _line_edge(first, only_letters_digits) is None
                and _line_edge(first, only_letters_digits, strip_comment=False)
                    == normalized[index]):
            suppressed.add(index)
    return suppressed


def _legacy_edges(raw, only_letters_digits):
    edges = []
    # Production opens UTF-8, NOT utf-8-sig; preserve its BOM behaviour.
    for line in io.StringIO(raw.decode("utf-8"), newline=None):
        edge = _line_edge(line, only_letters_digits)
        if edge is not None:
            edges.append(edge)
            if len(edges) > wire.MAX_ROWS:
                raise wire.SnapshotWireError("legacy edge budget exceeded")
    return edges


def inspect_tree_parser_parity(raw, *, expected_sha256, only_letters_digits=False):
    """Compare legacy edge sequence to strict CSV endpoints, with explicit pin.

    Raw strict rows and comment-adjusted active endpoints are separate
    diagnostics. The owner confirmed that first-hash physical-line truncation
    is intentional. Only unambiguous single-line suppression is excluded
    from active expectations; ambiguous quoting/multiline still needs review. Equality of endpoints does not establish
    equality of downstream graph algorithms or the treatment of relations.
    The result never contains complete graph data, notes, or approved changes.
    """
    if (type(only_letters_digits) is not bool or not wire.valid_id(expected_sha256)
            or type(raw) is not bytes or not 1 <= len(raw) <= wire.MAX_CSV_BYTES
            or wire.digest(raw) != expected_sha256):
        raise wire.SnapshotWireError("invalid tree parser input or pin")
    rows = diff._rows(raw, wire.TREE_HEADERS, metadata=False)
    exact = [row[:2] for row in rows]
    normalized = [tuple(_legacy_label(x.strip(), only_letters_digits)
                        for x in row[:2]) for row in rows]
    legacy = _legacy_edges(raw, only_letters_digits)
    suppressed = _comment_suppressed_indices(raw, normalized, only_letters_digits)
    active_exact = [edge for i, edge in enumerate(exact) if i not in suppressed]
    active_normalized = [edge for i, edge in enumerate(normalized) if i not in suppressed]
    active_expected = Counter(active_normalized)
    expected, actual = Counter(normalized), Counter(legacy)
    groups = defaultdict(set)
    for before, after in zip(exact, normalized):
        for raw_label, mapped in zip(before, after):
            groups[mapped].add(raw_label)
    changed = {name for mapped, originals in groups.items()
               for name in originals if name != mapped}
    collisions = {name for name, originals in groups.items() if len(originals) > 1}
    nonhierarchy = sum(row[3].strip().casefold() not in ("", "contains")
                       for row in rows)
    active_groups = defaultdict(set)
    for before, after in zip(active_exact, active_normalized):
        for raw_label, mapped in zip(before, after):
            active_groups[mapped].add(raw_label)
    active_collisions = sum(len(names) > 1 for names in active_groups.values())
    active_nonhierarchy = sum(
        i not in suppressed and row[3].strip().casefold() not in ("", "contains")
        for i, row in enumerate(rows))
    # A legacy parser can produce blank endpoint values despite valid CSV.
    # Keep them in the parity comparison rather than silently filtering.
    report = {
        "SchemaVersion": 1,
        "TreeSha256": expected_sha256,
        "OnlyLettersDigitsLabels": only_letters_digits,
        "StrictCsvRows": len(rows),
        "CommentSuppressedRows": len(suppressed),
        "ActiveStrictCsvRows": len(active_exact),
        "ActiveExactEndpointSequenceMatches": legacy == active_exact,
        "ActiveNormalizedEndpointSequenceMatches": legacy == active_normalized,
        "ActiveStrictNormalizedOnlyOccurrences": sum((active_expected - actual).values()),
        "ActiveLegacyOnlyOccurrences": sum((actual - active_expected).values()),
        "ActiveNormalizationCollisionGroups": active_collisions,
        "ActiveStrictNonHierarchyRows": active_nonhierarchy,
        "LegacyEdges": len(legacy),
        "ExactEndpointSequenceMatches": legacy == exact,
        "NormalizedEndpointSequenceMatches": legacy == normalized,
        "NormalizedEndpointMultisetMatches": actual == expected,
        "StrictNormalizedOnlyOccurrences": sum((expected - actual).values()),
        "LegacyOnlyOccurrences": sum((actual - expected).values()),
        "NormalizedIdentityChanges": diff._summary(changed),
        "NormalizationCollisionGroups": len(collisions),
        "LegacyBlankEndpointEdges": sum(not a or not b for a, b in legacy),
        "StrictNonHierarchyRows": nonhierarchy,
        "LegacyDuplicateOccurrences": len(legacy) - len(actual),
        "StrictNormalizedDuplicateOccurrences": len(normalized) - len(expected),
        "RuntimeActivated": False,
        "DownstreamGraphParityVerified": False,
        "MergeAuthorized": False,
        "FilesModified": False,
    }
    report["Status"] = ("ENDPOINTS_MATCH_ONLY"
                        if legacy == active_exact == active_normalized and not active_nonhierarchy
                        and not active_collisions and not report["LegacyBlankEndpointEdges"]
                        else "PARSER_OR_IDENTITY_REVIEW_REQUIRED")
    return report
