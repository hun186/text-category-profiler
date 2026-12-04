"""Non-authorizing in-memory candidate construction from explicit decisions.

No file IO, runtime selection, source mutation or cross-repository acceptance.
Preserve local key order; replace whole selected endpoint groups or metadata
rows, append new keys deterministically. No deletion of existing local keys.
Structural checks are conservative previews, not model/class-index acceptance.
"""
from collections import Counter, defaultdict
import csv
import io

from scripts import bl002_pair_difference_preview as diff
from scripts import bl002_comment_state_preview as comments
from scripts import bl002_review_decision_preview as decision
from scripts import bl002_snapshot_wire_preview as wire


def _key(row, metadata):
    return row[0] if metadata else row[:2]


def _select(local, external, selected, *, metadata):
    # Keep all untouched rows in original order, including repeated rows.
    groups = defaultdict(list)
    for row in external:
        key = _key(row, metadata)
        if key in selected:
            groups[key].append(row)
    if set(groups) != selected:
        raise wire.SnapshotWireError("selected external key missing")
    result, seen = [], set()
    for row in local:
        key = _key(row, metadata)
        if key not in selected:
            result.append(row)
        elif key not in seen:
            result.extend(groups[key])
            seen.add(key)
    for key in sorted(selected - seen):
        result.extend(groups[key])
    return result


def _encode(rows, original_rows, original_bytes, header, *, metadata):
    if rows == original_rows:
        return original_bytes
    if len(rows) > wire.MAX_ROWS:
        raise wire.SnapshotWireError("candidate row budget exceeded")
    # Output size is bounded while encoding; preserve original bytes on no-op.
    out = io.BytesIO()
    line = io.StringIO(newline="")
    writer = csv.writer(line, lineterminator="\r\n")
    for row in (header, *rows):
        line.seek(0)
        line.truncate(0)
        writer.writerow(row)
        raw = line.getvalue().encode("utf-8")
        if out.tell() + len(raw) > wire.MAX_CSV_BYTES:
            raise wire.SnapshotWireError("candidate byte budget exceeded")
        out.write(raw)
    data = out.getvalue()
    wire.parse_rows(data, header, metadata=metadata)
    return data


def _hierarchy(rows):
    return {(r[0], r[1]) for r in rows if r[3].strip().casefold() in ("", "contains")}


def _issues(local_tree, local_meta, candidate_tree, candidate_meta):
    ln, cn = diff._nodes(local_tree), diff._nodes(candidate_tree)
    lm, cm = {r[0] for r in local_meta}, {r[0] for r in candidate_meta}
    lc, cc = diff._case_groups(ln | lm), diff._case_groups(cn | cm)
    # A changed collision group is conservatively blocked, even if smaller.
    lr, cr = Counter(local_tree), Counter(candidate_tree)
    le, ce = diff._edge_counts(local_tree), diff._edge_counts(candidate_tree)
    def multi_relations(rows):
        rels = defaultdict(set)
        for parent, child, _, rel, _ in rows:
            rels[parent, child].add(rel.strip().casefold() or "contains")
        return {(key, tuple(sorted(values))) for key, values in rels.items() if len(values) > 1}
    # When hierarchy changes, require a completely acyclic candidate.
    # An unchanged historical hierarchy is not silently declared clean.
    residual = diff._cycle_residual_count(candidate_tree)
    return {
        "NewNodesWithoutMetadata": diff._summary((cn - cm) - (ln - lm)),
        "NewMetadataOutsideGraph": diff._summary((cm - cn) - (lm - ln)),
        "NewOrChangedCaseCollisionGroups": diff._summary(cc - lc),
        "IncreasedExactDuplicateRows": sum(
            max(0, n - max(1, lr[row])) for row, n in cr.items()),
        "IncreasedRepeatedEdgeKeys": diff._summary(
            {key for key, n in ce.items() if n > max(1, le[key])}),
        "NewOrChangedMultiRelationGroups": len(
            multi_relations(candidate_tree) - multi_relations(local_tree)),
        "HierarchyChangedWithCycleResidual": (
            residual if _hierarchy(local_tree) != _hierarchy(candidate_tree) else 0),
        "CandidateHierarchyCycleOrBlockedResidualNodes": residual,
    }


def _blocked(issues):
    return any((value["Count"] if isinstance(value, dict) else value)
               for key, value in issues.items()
               if key != "CandidateHierarchyCycleOrBlockedResidualNodes")


def build_candidate_preview(*, claims, **inputs):
    """Return a blocked report or immutable candidate bytes in memory only.

    Only explicit complete claims accepted. Claims do not authenticate the
    reviewer or authorize deletion/rename, publication, training or inference.
    The caller must not mutate inputs concurrently.
    """
    verdict = decision.validate_decision_claims(claims=claims, **inputs)
    packet = decision.build_decision_packet(**inputs)
    common = {"SchemaVersion": 1, "PacketId": packet["PacketId"],
              "PairVersionIds": packet["PairVersionIds"],
              "MergeAuthorized": False, "ReviewerAuthenticated": False,
              "CommonBaseEstablished": False, "RuntimeActivated": False,
              "FilesModified": False}
    if verdict["Status"] != "CLAIMS_COMPLETE_UNVERIFIED":
        return {**common, "Status": "CLAIMS_INCOMPLETE",
                "Candidate": None, "DecisionValidation": verdict}
    actions = {c["ItemId"]: c["Action"] for c in claims["Decisions"]}
    selected = {"TREE_ENDPOINT": set(), "CLASS_LABEL": set()}
    for item in packet["Items"]:
        if actions[item["ItemId"]] == "TAKE_EXTERNAL":
            if item["DisplayKeyTruncated"] or not item["ExternalPresent"]:
                raise wire.SnapshotWireError("unavailable candidate key")
            selected[item["Kind"]].add(item["DisplayKey"])
    lt = diff._rows(inputs["local_tree"], wire.TREE_HEADERS, metadata=False)
    lm = diff._rows(inputs["local_class"], wire.CLASS_HEADERS, metadata=True)
    et = diff._rows(inputs["external_tree"], wire.TREE_HEADERS, metadata=False)
    em = diff._rows(inputs["external_class"], wire.CLASS_HEADERS, metadata=True)
    ct = _select(lt, et, selected["TREE_ENDPOINT"], metadata=False)
    cm = _select(lm, em, selected["CLASS_LABEL"], metadata=True)
    common["DecisionClaimsId"] = wire.digest(wire.canonical({
        "PacketId": packet["PacketId"], "Actions": sorted(actions.items())}))
    t = _encode(ct, lt, inputs["local_tree"], wire.TREE_HEADERS, metadata=False)
    local_projection = comments.project_tree(inputs["local_tree"])
    candidate_projection = comments.project_tree(t)
    guard = comments.candidate_guard(local_projection, candidate_projection)
    common["CommentDiagnostics"] = guard
    if guard["Blocked"]:
        return {**common, "Status": "COMMENT_REVIEW_BLOCKED", "Candidate": None}
    issues = _issues(local_projection["active"], lm, candidate_projection["active"], cm)
    common["StructuralDiagnostics"] = issues
    if _blocked(issues):
        return {**common, "Status": "STRUCTURAL_REVIEW_BLOCKED", "Candidate": None}
    c = _encode(cm, lm, inputs["local_class"], wire.CLASS_HEADERS, metadata=True)
    version = wire.digest(("ATEI_PAIR_BACKUP_V1\n" + wire.digest(t)
                           + "\n" + wire.digest(c)).encode("ascii"))
    return {**common, "Status": "CANDIDATE_PREVIEW_ONLY",
            "Candidate": {"TreeBytes": t, "ClassBytes": c, "VersionId": version},
            "HistoricalAnomaliesAccepted": False}
