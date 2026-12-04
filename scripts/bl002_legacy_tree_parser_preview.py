"""Read-only legacy tree parser parity diagnostic for explicitly pinned bytes.

Characterizes LoadTree, LabelNormalizer.proc and CapWords at the pinned
source checkpoint. Tests compare this projection against the actual legacy
definitions in an isolated AST harness. Does not change production parsers,
choose a tree, approve a candidate, or establish downstream model parity.
"""
from collections import Counter, defaultdict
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


def _legacy_edges(raw, only_letters_digits):
    edges = []
    # Production opens UTF-8, NOT utf-8-sig; preserve its BOM behaviour.
    for line in io.StringIO(raw.decode("utf-8"), newline=None):
        terms = [x.strip() for x in line.split("#")[0].strip().split(",")]
        if len(terms) >= 3:
            edges.append(tuple(_legacy_label(x, only_letters_digits) for x in terms[:2]))
            if len(edges) > wire.MAX_ROWS:
                raise wire.SnapshotWireError("legacy edge budget exceeded")
    return edges


def inspect_tree_parser_parity(raw, *, expected_sha256, only_letters_digits=False):
    """Compare legacy edge sequence to strict CSV endpoints, with explicit pin.

    Exact identities, normalized identities and hierarchy-only projections
    are separate diagnostics. Equality of endpoints does not establish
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
    # A legacy parser can produce blank endpoint values despite valid CSV.
    # Keep them in the parity comparison rather than silently filtering.
    report = {
        "SchemaVersion": 1,
        "TreeSha256": expected_sha256,
        "OnlyLettersDigitsLabels": only_letters_digits,
        "StrictCsvRows": len(rows),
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
                        if legacy == exact == normalized and not nonhierarchy
                        and not collisions and not report["LegacyBlankEndpointEdges"]
                        else "PARSER_OR_IDENTITY_REVIEW_REQUIRED")
    return report
