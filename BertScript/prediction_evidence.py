"""Opt-in capture of actual pipeline results, without raw text or false provenance."""
import hashlib
from itertools import zip_longest
import json
import math
import os
from pathlib import Path
import tempfile
import uuid

from BertScript.prediction_source import source_line
from BertScript.prediction_model_identity import validate_model_manifest


MAX_TOP_K = 50


def _line(value):
    return (json.dumps(value, ensure_ascii=True, sort_keys=True,
                       separators=(",", ":"), allow_nan=False) + "\n").encode("ascii")


def _record(position, text, result, ranked):
    if not isinstance(text, str):
        raise ValueError("invalid input text")
    values = result if ranked else [result]
    if not isinstance(values, list) or not values:
        raise ValueError("invalid pipeline output")
    candidates, seen = [], set()
    for value in values:
        if not isinstance(value, dict):
            raise ValueError("invalid candidate")
        label, score = value.get("label"), value.get("score")
        if (not isinstance(label, str) or not label or label.strip() != label
                or any(ord(ch) < 32 or ord(ch) == 127 for ch in label)
                or label in seen):
            raise ValueError("invalid or duplicate label")
        if type(score) not in (int, float) or not 0 <= score <= 1 or not math.isfinite(score):
            raise ValueError("invalid pipeline score")
        seen.add(label)
        candidates.append({"label": label, "score": score})
    candidates.sort(key=lambda row: row["score"], reverse=True)
    return {"type": "prediction", "position": position,
            "input_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "prediction": candidates[0]["label"],
            "scores": {"kind": "pipeline_score", "candidates": candidates[:MAX_TOP_K]},
            "returned_candidate_count": len(candidates)}


def validate_token_lengths(value, max_length):
    if (not isinstance(value, dict) or set(value) != {"before", "after"}
            or type(value["before"]) is not int or type(value["after"]) is not int
            or not 0 < value["after"] <= min(max_length, value["before"])
            or value["before"] > 2**31 - 1):
        raise ValueError("invalid observed token lengths")


def publish_prediction_evidence(directory, *, inputs, predictions, ranked,
                                result_path, max_length, source_rows=None, source_dataset_sha256=None,
                                model_manifest=None, source_split=None, token_lengths=None):
    """Write a unique complete JSONL after TSV success, never raw input text.

    Loaded positions are not DB identities. Within-call order is assumed.
    Caller supplies an authorized run directory; this is not access control.
    Separate TSV publication is not a multi-file transaction. A reader must
    verify the current TSV digest before associating it with this artifact.
    """
    root, result_path = Path(directory), Path(result_path)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("evidence directory unavailable")
    if result_path.is_symlink() or not result_path.is_file():
        raise ValueError("legacy result unavailable")
    if type(ranked) is not bool or type(max_length) is not int or max_length <= 0:
        raise ValueError("invalid capture configuration")
    if source_split is not None and (source_split not in ("train", "dev", "test")
                                     or model_manifest is None):
        raise ValueError("split evidence requires a valid split and model manifest")
    version = 4 if source_split is not None else (3 if model_manifest is not None else (2 if source_rows is not None else 1))
    if token_lengths is not None:
        if version != 4 or source_split != "test":
            raise ValueError("observed token lengths require Test source evidence")
        version = 5
    if version >= 3:
        if source_rows is None:
            raise ValueError("model manifest requires source rows")
        validate_model_manifest(model_manifest)
    if (source_rows is None) != (source_dataset_sha256 is None):
        raise ValueError("incomplete source evidence")
    if version >= 2 and (not isinstance(source_dataset_sha256, str)
                         or len(source_dataset_sha256) != 64
                         or any(ch not in "0123456789abcdef" for ch in source_dataset_sha256)):
        raise ValueError("invalid source dataset digest")
    source_iter = iter(source_rows) if version >= 2 else None
    token_iter = iter(token_lengths) if version == 5 else None
    source_hash = hashlib.sha256()
    prior_rowid = None
    run_id = uuid.uuid4().hex
    final = root / ("prediction-evidence-" + run_id + ".jsonl")
    temp = None
    sentinel = object()
    rows_hash, tsv_hash = hashlib.sha256(), hashlib.sha256()
    count = 0
    try:
        with tempfile.NamedTemporaryFile(mode="wb", dir=root, prefix=".prediction-evidence-",
                                         suffix=".tmp", delete=False) as stream:
            temp = Path(stream.name)
            header = {
                "type": "header", "schema_version": version, "run_id": run_id,
                "position_scope": "LOADED_INPUT_ORDER",
                "input_digest_kind": "UTF8_PRE_TOKENIZATION",
                "max_length": max_length, "ranked_pipeline_output": ranked,
                "source_artifacts_verified": False, "row_identity_verified": False,
                "within_pipeline_order_assumed": True, "calibration_verified": False,
            }
            if version >= 2:
                header["source_dataset_sha256"] = source_dataset_sha256
                header["source_scope"] = "SQLITE_LOGICAL_LOAD_SNAPSHOT"
            if version >= 3:
                header["model_manifest"] = model_manifest
            if version >= 4:
                header["source_split"] = source_split
            header_bytes = _line(header)
            stream.write(header_bytes)
            with result_path.open("rb") as tsv:
                for pos, (text, pred, line) in enumerate(zip_longest(
                        inputs, predictions, tsv, fillvalue=sentinel)):
                    if text is sentinel or pred is sentinel or line is sentinel:
                        raise ValueError("prediction evidence row count mismatch")
                    row = _record(pos, text, pred, ranked)
                    if version >= 2:
                        origin = next(source_iter, sentinel)
                        if origin is sentinel or not isinstance(origin, (tuple, list)) or len(origin) != 3:
                            raise ValueError("source evidence count or shape mismatch")
                        rowid, truth, input_digest = origin
                        if (type(rowid) is not int or (prior_rowid is not None and rowid <= prior_rowid)
                                or input_digest != row["input_sha256"]):
                            raise ValueError("source row order or input digest mismatch")
                        prior_rowid = rowid
                        source_hash.update(source_line(rowid, truth, input_digest))
                        row["sqlite_rowid"] = rowid
                        row["stored_truth"] = truth
                    if token_iter is not None:
                        lengths = next(token_iter, sentinel)
                        validate_token_lengths(lengths, max_length)
                        row["tokens"] = lengths
                    expected = row["prediction"].encode("utf-8")
                    if line not in (expected + b"\n", expected + b"\r\n"):
                        raise ValueError("prediction evidence TSV label mismatch")
                    tsv_hash.update(line)
                    encoded = _line(row)
                    rows_hash.update(encoded)
                    stream.write(encoded)
                    count += 1
            if token_iter is not None and next(token_iter, sentinel) is not sentinel:
                raise ValueError("observed token lengths count mismatch")
            footer = {"type": "complete", "run_id": run_id,
                      "row_count": count, "rows_sha256": rows_hash.hexdigest(),
                      "legacy_tsv_sha256": tsv_hash.hexdigest()}
            if version >= 2:
                if (next(source_iter, sentinel) is not sentinel
                        or source_hash.hexdigest() != source_dataset_sha256):
                    raise ValueError("source dataset digest or count mismatch")
                footer["header_sha256"] = hashlib.sha256(header_bytes).hexdigest()
            stream.write(_line(footer))
            stream.flush()
            os.fsync(stream.fileno())
        if final.exists():
            raise FileExistsError("evidence run ID collision")
        os.replace(temp, final)
        temp = None
        return final
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
