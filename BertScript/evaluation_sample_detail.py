"""BL-003 sample detail for caller-supplied, snapshot-bound evidence.

This module does not fetch texts or scores, authorize access, or execute a
model. Matching an input digest checks supplied bytes, not source authenticity.
"""
import hashlib
import json
import math

from BertScript.evaluation_snapshot import validate_evaluation_snapshot

MAX_TEXT_BYTES = 256 * 1024
MAX_TOP_K = 50
SCORE_KINDS = ("logit", "softmax", "sigmoid", "pipeline_score")
EVIDENCE_FIELDS = frozenset(("snapshot_id", "sample_id", "input_text", "scores"))


def _validated_scores(scores, labels, prediction):
    if scores is None:
        return None
    if not isinstance(scores, dict) or set(scores) != {"kind", "candidates"}:
        raise ValueError("invalid score evidence fields")
    kind = scores["kind"]
    candidates = scores["candidates"]
    if kind not in SCORE_KINDS:
        raise ValueError("unsupported score kind")
    if not isinstance(candidates, list) or not 1 <= len(candidates) <= MAX_TOP_K:
        raise ValueError("invalid top-k length")
    seen = set()
    result = []
    for candidate in candidates:
        if not isinstance(candidate, dict) or set(candidate) != {"label", "score"}:
            raise ValueError("invalid score candidate")
        label = candidate["label"]
        score = candidate["score"]
        if not isinstance(label, str) or label not in labels or label in seen:
            raise ValueError("invalid or duplicate score label")
        if type(score) not in (float, int):
            raise ValueError("score must be a finite number")
        try:
            score = float(score)
        except OverflowError as exc:
            raise ValueError("score must be a finite number") from exc
        if not math.isfinite(score):
            raise ValueError("score must be a finite number")
        if kind != "logit" and not 0 <= score <= 1:
            raise ValueError("declared normalized score outside [0,1]")
        if result and score > result[-1]["score"]:
            raise ValueError("scores must be ranked descending")
        seen.add(label)
        result.append({"label": label, "score": score})
    if result[0]["label"] != prediction:
        raise ValueError("top-ranked label disagrees with snapshot prediction")
    if kind == "softmax" and math.fsum(row["score"] for row in result) > 1.000001:
        raise ValueError("softmax candidates exceed total mass")
    margin = result[0]["score"] - result[1]["score"] if len(result) > 1 else None
    if margin is not None and not math.isfinite(margin):
        raise ValueError("nonfinite score margin")
    return {
        "kind": kind, "candidates": result, "top_k": len(result),
        "top1_minus_top2": margin,
        "score_provenance": "CALLER_DECLARED",
        "calibration_verified": False,
        "full_ranking_verified": False,
    }


def inspect_evaluation_sample(snapshot, sample_id, *, evidence=None):
    """Return one sample and optional matching evidence, with explicit gaps.

    input_text, when present, must hash as exact UTF-8 bytes to the snapshot's
    input_sha256. This only supports a text representation; no tokenizer,
    truncation, token-ID or original-document equivalence is inferred.
    Scores are ranked caller claims; no omitted scores or probabilities are
    invented. Never use this function as an access-control boundary.
    """
    item = validate_evaluation_snapshot(snapshot)
    if not isinstance(sample_id, str):
        raise ValueError("invalid sample ID")
    row = next((row for row in item["rows"] if row["sample_id"] == sample_id), None)
    if row is None:
        raise ValueError("sample not found in snapshot")
    input_text = None
    scores = None
    if evidence is not None:
        if not isinstance(evidence, dict) or set(evidence) != EVIDENCE_FIELDS:
            raise ValueError("invalid sample evidence fields")
        if evidence["snapshot_id"] != item["snapshot_id"] or evidence["sample_id"] != sample_id:
            raise ValueError("sample evidence identity mismatch")
        input_text = evidence["input_text"]
        if input_text is not None:
            if not isinstance(input_text, str) or len(input_text) > MAX_TEXT_BYTES:
                raise ValueError("invalid input text")
            try:
                encoded = input_text.encode("utf-8")
            except UnicodeError as exc:
                raise ValueError("invalid UTF-8 input text") from exc
            if len(encoded) > MAX_TEXT_BYTES:
                raise ValueError("input text exceeds byte limit")
            if hashlib.sha256(encoded).hexdigest() != row["input_sha256"]:
                raise ValueError("input text digest mismatch")
        scores = _validated_scores(evidence["scores"],
                                   set(item["report"]["model_labels"]),
                                   row["prediction"])
    payload = {
        "schema_version": 1, "snapshot_id": item["snapshot_id"],
        "model_id": item["model_id"], "dataset_id": item["dataset_id"],
        "run_id": item["run_id"], "split": item["report"]["split"],
        "unit": item["report"]["unit"], "sample": dict(row),
        "input_text": input_text,
        "input_text_status": "UTF8_DIGEST_MATCH" if input_text is not None else "UNAVAILABLE",
        "original_text": None, "original_text_status": "UNAVAILABLE",
        "tokenized_input_status": "UNAVAILABLE",
        "truncation_status": "UNKNOWN",
        "scores": scores,
        "scores_status": "CALLER_DECLARED" if scores is not None else "UNAVAILABLE",
        "source_artifacts_verified": False,
        "independent_test_verified": False,
    }
    canonical = json.dumps(payload, ensure_ascii=True, sort_keys=True,
                           separators=(",", ":"), allow_nan=False).encode("ascii")
    return {"detail_id": hashlib.sha256(canonical).hexdigest(), **payload}
