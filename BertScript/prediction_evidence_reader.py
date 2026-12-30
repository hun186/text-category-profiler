"""Read-only verification of completed v1 prediction evidence on offline copies.

A matching row digest and TSV prove internal consistency, not model execution,
source identity or authentic authorship. v1 header metadata is not included
in the producer's row digest. No raw text or model/database access here.
"""
import hashlib
import json
import math
from pathlib import Path
import re

from BertScript.evaluation_legacy_results import _regular_copy_state
from BertScript.prediction_evidence import validate_token_lengths, MAX_TOP_K, _line
from BertScript.prediction_source import source_line
from BertScript.prediction_model_identity import validate_model_manifest

MAX_LINE_BYTES = 1024 * 1024
MAX_PAGE = 200
MAX_ROWS = 10_000_000
_NAME = re.compile(r"prediction-evidence-([0-9a-f]{32})\.jsonl")
_SHA = re.compile(r"[0-9a-f]{64}")
_HEADER = {"type", "schema_version", "run_id", "position_scope", "input_digest_kind",
           "max_length", "ranked_pipeline_output", "source_artifacts_verified",
           "row_identity_verified", "within_pipeline_order_assumed", "calibration_verified"}
_ROW = {"type", "position", "input_sha256", "prediction", "scores",
        "returned_candidate_count"}
_FOOTER = {"type", "run_id", "row_count", "rows_sha256", "legacy_tsv_sha256"}


def _bounded_line(stream):
    raw = stream.readline(MAX_LINE_BYTES + 1)
    if len(raw) > MAX_LINE_BYTES:
        raise ValueError("evidence line exceeds limit")
    return raw


def _object(raw):
    if not raw or not raw.endswith(b"\n"):
        raise ValueError("missing or incomplete evidence record")
    # The writer produces canonical ASCII JSON. Exact re-encoding rejects
    # duplicate keys, ambiguous encodings and noncanonical numeric values.
    value = json.loads(raw)
    if not isinstance(value, dict) or _line(value) != raw:
        raise ValueError("noncanonical evidence record")
    return value


def _hash(value):
    return isinstance(value, str) and _SHA.fullmatch(value) is not None


def _label(value):
    if (not isinstance(value, str) or not value or value.strip() != value
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in value)):
        raise ValueError("invalid evidence label")
    return value.encode("utf-8")


def _header(value, run_id):
    version = value.get("schema_version")
    if type(version) is not int or version not in (1, 2, 3, 4, 5):
        raise ValueError("unsupported evidence version")
    expected = _HEADER if version == 1 else _HEADER | {"source_dataset_sha256", "source_scope"}
    if version >= 3:
        expected = expected | {"model_manifest"}
    if version >= 4:
        expected = expected | {"source_split"}
    if (set(value) != expected or value["type"] != "header"
            or value["run_id"] != run_id
            or value["position_scope"] != "LOADED_INPUT_ORDER"
            or value["input_digest_kind"] != "UTF8_PRE_TOKENIZATION"
            or type(value["max_length"]) is not int or value["max_length"] <= 0
            or type(value["ranked_pipeline_output"]) is not bool
            or value["within_pipeline_order_assumed"] is not True
            or any(value[field] is not False for field in (
                "source_artifacts_verified", "row_identity_verified", "calibration_verified"))):
        raise ValueError("invalid evidence header")
    if version >= 2 and (not _hash(value["source_dataset_sha256"])
                         or value["source_scope"] != "SQLITE_LOGICAL_LOAD_SNAPSHOT"):
        raise ValueError("invalid source header")
    if version >= 3:
        validate_model_manifest(value["model_manifest"])
    if version >= 4 and value["source_split"] not in ("train", "dev", "test"):
        raise ValueError("invalid source split")
    if version == 5 and value["source_split"] != "test":
        raise ValueError("token observations require Test")


def _validate_row(value, position, ranked, version=1, max_length=None):
    expected = _ROW if version == 1 else _ROW | {"sqlite_rowid", "stored_truth"}
    if version == 5:
        expected = expected | {"tokens"}
    if (set(value) != expected or value["type"] != "prediction"
            or type(value["position"]) is not int or value["position"] != position
            or not _hash(value["input_sha256"])):
        raise ValueError("invalid evidence row identity")
    if version == 5:
        validate_token_lengths(value["tokens"], max_length)
    prediction = _label(value["prediction"])
    scores = value["scores"]
    count = value["returned_candidate_count"]
    if (not isinstance(scores, dict) or set(scores) != {"kind", "candidates"}
            or scores["kind"] != "pipeline_score" or type(count) is not int or count <= 0):
        raise ValueError("invalid evidence scores")
    candidates = scores["candidates"]
    if (not isinstance(candidates, list) or len(candidates) != min(count, MAX_TOP_K)
            or (not ranked and count != 1)):
        raise ValueError("invalid evidence candidate count")
    seen = set()
    prior = None
    for candidate in candidates:
        if not isinstance(candidate, dict) or set(candidate) != {"label", "score"}:
            raise ValueError("invalid score candidate")
        label = _label(candidate["label"])
        score = candidate["score"]
        if (label in seen or type(score) not in (int, float)
                or not 0 <= score <= 1 or not math.isfinite(score)
                or (prior is not None and score > prior)):
            raise ValueError("invalid score rank or value")
        seen.add(label)
        prior = score
    if candidates[0]["label"] != value["prediction"]:
        raise ValueError("top prediction mismatch")
    return prediction


def inspect_prediction_evidence_copy(evidence_path, result_path, *, offset=0, limit=50):
    """Stream the entire pair before returning a bounded page.

    Caller supplies authorized, independent, quiescent offline copies. The
    reader rejects observed file changes and noncompleted names. It never
    opens a database, mutates files or authorizes access to production data.
    """
    return _inspect_copy(evidence_path, result_path, offset=offset, limit=limit)


def _inspect_copy(evidence_path, result_path, *, offset, limit, visit=None):
    """Internal streaming consumer. Visitor state is provisional until return.

    Only use visitors that accumulate private in-memory diagnostics; do not
    publish side effects before the entire artifact pair passes verification.
    """
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= MAX_PAGE:
        raise ValueError("invalid evidence page")
    evidence, result = Path(evidence_path), Path(result_path)
    match = _NAME.fullmatch(evidence.name)
    if match is None or result.name != "test_results.tsv":
        raise ValueError("completed evidence and legacy TSV names required")
    run_id = match.group(1)
    rows_hash, tsv_hash = hashlib.sha256(), hashlib.sha256()
    page = []
    count = 0
    try:
        before = (_regular_copy_state(evidence), _regular_copy_state(result))
        with evidence.open("rb") as stream, result.open("rb") as tsv:
            header_raw = _bounded_line(stream)
            header = _object(header_raw)
            _header(header, run_id)
            version = header["schema_version"]
            source_hash = hashlib.sha256()
            prior_rowid = None
            while True:
                raw = _bounded_line(stream)
                value = _object(raw)
                if value.get("type") == "complete":
                    footer = value
                    break
                if count >= MAX_ROWS:
                    raise ValueError("evidence row limit exceeded")
                prediction = _validate_row(value, count, header["ranked_pipeline_output"], version,
                                           header["max_length"])
                if version >= 2:
                    rowid = value["sqlite_rowid"]
                    if type(rowid) is not int or (prior_rowid is not None and rowid <= prior_rowid):
                        raise ValueError("invalid source row order")
                    prior_rowid = rowid
                    source_hash.update(source_line(rowid, value["stored_truth"], value["input_sha256"]))
                line = _bounded_line(tsv)
                if line not in (prediction + b"\n", prediction + b"\r\n"):
                    raise ValueError("legacy TSV label or count mismatch")
                rows_hash.update(raw)
                tsv_hash.update(line)
                if visit is not None:
                    visit(value)
                if offset <= count < offset + limit:
                    page.append(value)
                count += 1
            if _bounded_line(stream) or _bounded_line(tsv):
                raise ValueError("unexpected trailing evidence or TSV rows")
        if before != (_regular_copy_state(evidence), _regular_copy_state(result)):
            raise ValueError("offline evidence changed during read")
        expected_footer = _FOOTER if version == 1 else _FOOTER | {"header_sha256"}
        if (set(footer) != expected_footer or footer["run_id"] != run_id
                or type(footer["row_count"]) is not int or footer["row_count"] != count
                or footer["rows_sha256"] != rows_hash.hexdigest()
                or footer["legacy_tsv_sha256"] != tsv_hash.hexdigest()):
            raise ValueError("evidence completion digest or count mismatch")
        if version >= 2 and (footer["header_sha256"] != hashlib.sha256(header_raw).hexdigest()
                             or source_hash.hexdigest() != header["source_dataset_sha256"]):
            raise ValueError("source or header digest mismatch")
    except (OSError, UnicodeError, RecursionError, OverflowError) as exc:
        raise ValueError("offline prediction evidence unreadable") from exc
    return {
        "schema_version": version, "run_id": run_id,
        "status": "V1_ROWS_AND_TSV_CONSISTENT" if version == 1 else ("V2_SOURCE_ROWS_AND_TSV_CONSISTENT" if version == 2 else ("V3_MODEL_MANIFEST_SOURCE_ROWS_AND_TSV_CONSISTENT" if version == 3 else "V4_SPLIT_MODEL_MANIFEST_SOURCE_ROWS_AND_TSV_CONSISTENT")),
        "model_artifacts_verified": False,
        "row_count": count, "rows_sha256": rows_hash.hexdigest(),
        "legacy_tsv_sha256": tsv_hash.hexdigest(),
        "header": header, "header_digest_bound": version >= 2,
        "source_artifacts_verified": False, "row_identity_verified": False,
        "independent_test_verified": False, "model_execution_verified": False,
        "offset": offset, "limit": limit,
        "next_offset": offset + len(page) if offset + len(page) < count else None,
        "rows": page,
    }
