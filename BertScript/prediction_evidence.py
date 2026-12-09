"""Opt-in capture of actual pipeline results, without raw text or false provenance."""
import hashlib
from itertools import zip_longest
import json
import math
import os
from pathlib import Path
import tempfile
import uuid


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


def publish_prediction_evidence(directory, *, inputs, predictions, ranked,
                                result_path, max_length):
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
            stream.write(_line({
                "type": "header", "schema_version": 1, "run_id": run_id,
                "position_scope": "LOADED_INPUT_ORDER",
                "input_digest_kind": "UTF8_PRE_TOKENIZATION",
                "max_length": max_length, "ranked_pipeline_output": ranked,
                "source_artifacts_verified": False, "row_identity_verified": False,
                "within_pipeline_order_assumed": True, "calibration_verified": False,
            }))
            with result_path.open("rb") as tsv:
                for pos, (text, pred, line) in enumerate(zip_longest(
                        inputs, predictions, tsv, fillvalue=sentinel)):
                    if text is sentinel or pred is sentinel or line is sentinel:
                        raise ValueError("prediction evidence row count mismatch")
                    row = _record(pos, text, pred, ranked)
                    expected = row["prediction"].encode("utf-8")
                    if line not in (expected + b"\n", expected + b"\r\n"):
                        raise ValueError("prediction evidence TSV label mismatch")
                    tsv_hash.update(line)
                    encoded = _line(row)
                    rows_hash.update(encoded)
                    stream.write(encoded)
                    count += 1
            stream.write(_line({"type": "complete", "run_id": run_id,
                                "row_count": count, "rows_sha256": rows_hash.hexdigest(),
                                "legacy_tsv_sha256": tsv_hash.hexdigest()}))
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
