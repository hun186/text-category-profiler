"""Explicit, private offline split prediction; never a WorkPool stage.

The operator supplies an independent quiescent copy and a trusted local
checkpoint. The split header is a producer declaration, not authentication.
Default legacy classifier entrypoints and handoff remain unchanged.
"""
import argparse
from contextlib import closing
import os
from pathlib import Path
import sqlite3

from BertScript.evaluation_content_matched import (
    MAX_ROWS, MAX_TEXT_BYTES, MAX_LABEL_SQL_BYTES, evaluate_content_matched_copy,
)
from BertScript.evaluation_dataset_inventory import _copy_state, _readonly_uri
from BertScript.evaluation_legacy_results import _regular_copy_state
from BertScript.autobiographical_validation import COHORT_FILE, verify_cohort
from BertScript.evaluation_snapshot import MAX_LABEL_BYTES, MODEL_TYPES, _read_labels
from BertScript.prediction_evidence import _record, publish_prediction_evidence
from BertScript.prediction_model_identity import capture_model_manifest
from BertScript.prediction_source import load_prediction_source
from BertScript.stage1_test_binding import BINDING_FILE, binding_payload, select_stage1_test

MAX_INPUT_BYTES = 64 * 1024 * 1024
PREDICTION_CHUNK = 128


def _bound_source(database, *, allow_unlabeled=False):
    truth_check = "typeof(OutLabel) NOT IN ('text', 'null')" if allow_unlabeled else "typeof(OutLabel) != 'text'"
    with closing(sqlite3.connect(_readonly_uri(database), uri=True, timeout=1)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        count, size, invalid = db.execute(
            f"""SELECT COUNT(*), COALESCE(SUM(length(CAST(text AS BLOB))), 0),
               COALESCE(SUM(CASE WHEN typeof(text) != 'text' OR {truth_check}
                 OR length(CAST(text AS BLOB)) > ? OR length(CAST(OutLabel AS BLOB)) > ?
                 THEN 1 ELSE 0 END), 0) FROM sampleSrc""",
            (MAX_TEXT_BYTES, MAX_LABEL_SQL_BYTES)).fetchone()
    if not 0 < count <= MAX_ROWS or size > MAX_INPUT_BYTES or invalid:
        raise ValueError("offline split exceeds row/byte limits or has invalid rows")


def _local_predictor(checkpoint, max_length):
    # Lazy runtime: no model imports for help or offline regression tests.
    from BertScript.classifier_stage import configure_pytorch_transformers_backend
    configure_pytorch_transformers_backend()
    from transformers import AutoModelForSequenceClassification, AutoTokenizer, pipeline
    model = AutoModelForSequenceClassification.from_pretrained(
        str(checkpoint), local_files_only=True, trust_remote_code=False)
    tokenizer = AutoTokenizer.from_pretrained(
        str(checkpoint), local_files_only=True, trust_remote_code=False)
    classifier = pipeline("text-classification", model=model, tokenizer=tokenizer,
                          device=-1, batch_size=8, truncation=True, max_length=max_length)
    return classifier


def _observe_pipeline_chunk(predict, inputs):
    """Measure the actual pipeline-preprocessed ids before model execution."""
    original = predict.preprocess
    lengths = []

    def preprocess(text, **kwargs):
        if len(lengths) >= len(inputs) or inputs[len(lengths)] != text:
            raise ValueError("pipeline input order differs from the observed cohort")
        prepared = original(text, **kwargs)
        options = dict(kwargs, truncation=False, padding=False, verbose=False)
        before = len(predict.tokenizer(text, **options)["input_ids"])
        lengths.append({"before": before, "after": len(prepared["input_ids"][0])})
        return prepared

    predict.preprocess = preprocess
    try:
        predictions = predict(inputs, num_workers=0, top_k=5)
    finally:
        predict.preprocess = original
    if len(lengths) != len(inputs):
        raise ValueError("pipeline preprocess did not observe every document")
    return predictions, lengths


def predict_split_copy(directory, *, split, checkpoint, model_type, max_length,
                       predictor_factory=_local_predictor, stage1_output_evidence=None, autobiographical=False):
    """Generate one new evidence pair in an explicitly selected offline copy.

    Refuse existing results rather than replace them. Only top-1 CPU inference;
    a successful pair is independently content-matched before return.
    Not a hostile filesystem sandbox; use a private quiescent directory.
    """
    if split not in ("train", "dev", "test") or model_type not in MODEL_TYPES:
        raise ValueError("invalid split or model type")
    if type(autobiographical) is not bool or (autobiographical and (split != "test" or stage1_output_evidence is not None)):
        raise ValueError("autobiographical prediction requires a standalone Test cohort")
    if type(max_length) is not int or not 1 <= max_length <= 4096:
        raise ValueError("invalid max_length")
    root, checkpoint = Path(directory), Path(checkpoint)
    if root.is_symlink() or not root.is_dir() or checkpoint.is_symlink():
        raise ValueError("independent offline directory and local checkpoint required")
    database = root / (split + ".sql3")
    labels = root / "TopicAnalysis_LabelList.txt"
    tsv = root / "test_results.tsv"
    binding_path = root / BINDING_FILE
    if tsv.exists() or tsv.is_symlink() or any(root.glob("prediction-evidence-*")):
        raise FileExistsError("offline result already exists; use a fresh copy")
    if stage1_output_evidence is not None and (
            split != "test" or binding_path.exists() or binding_path.is_symlink()):
        raise ValueError("Stage 1 output binding requires a fresh Test copy")
    before = _copy_state(database), _regular_copy_state(labels)
    cohort_path = root / COHORT_FILE
    cohort_state = _regular_copy_state(cohort_path) if autobiographical else None
    _bound_source(database, allow_unlabeled=autobiographical)
    inputs, rows, digest = load_prediction_source(database)
    if (len(inputs) > MAX_ROWS or sum(len(t.encode("utf-8")) for t in inputs) > MAX_INPUT_BYTES
            or (_copy_state(database), _regular_copy_state(labels)) != before):
        raise ValueError("offline source changed or exceeds limits")
    if autobiographical:
        with labels.open("rb") as stream:
            model_labels = _read_labels(stream.read(MAX_LABEL_BYTES + 1))
        if len({row[2] for row in rows}) != len(rows):
            raise ValueError("autobiographical cohort contains duplicate document text")
        verify_cohort(root, model_labels, len(rows), sum(row[1] is None for row in rows), digest)
        if (_regular_copy_state(cohort_path) != cohort_state or _regular_copy_state(labels) != before[1]):
            raise ValueError("autobiographical cohort or LabelList changed before prediction")
    stage1, stage1_state = None, None
    if stage1_output_evidence is not None:
        stage1_path = Path(stage1_output_evidence)
        stage1_state = _regular_copy_state(stage1_path)
        stage1 = select_stage1_test(stage1_path, inputs, rows)
        if _regular_copy_state(stage1_path) != stage1_state:
            raise ValueError("Stage 1 evidence changed during selection")
    manifest = capture_model_manifest(checkpoint, model_type=model_type, label_path=labels)
    predict = predictor_factory(checkpoint.resolve(strict=True), max_length)
    predictions = []
    ranked = autobiographical and hasattr(predict, "preprocess") and hasattr(predict, "tokenizer")
    token_lengths = [] if ranked else None
    for start in range(0, len(inputs), PREDICTION_CHUNK):
        chunk = inputs[start:start + PREDICTION_CHUNK]
        if ranked:
            result, lengths = _observe_pipeline_chunk(predict, chunk)
            token_lengths.extend(lengths)
        else:
            result = predict(chunk)
        if not isinstance(result, list) or len(result) != len(chunk):
            raise ValueError("prediction chunk count mismatch")
        for pos, (value, text) in enumerate(zip(result, chunk), start):
            _record(pos, text, value, ranked)
        predictions.extend(result)
    if (capture_model_manifest(checkpoint, model_type=model_type, label_path=labels) != manifest
            or (_copy_state(database), _regular_copy_state(labels)) != before):
        raise ValueError("offline source or observed model changed")
    owned_tsv = False
    owned_binding = False
    evidence = None
    try:
        with tsv.open("xb") as stream:
            owned_tsv = True
            for value in predictions:
                if ranked:
                    value = max(value, key=lambda candidate: candidate["score"])
                stream.write(value["label"].encode("utf-8") + b"\n")
            stream.flush()
            os.fsync(stream.fileno())
        evidence = publish_prediction_evidence(
            root, inputs=inputs, predictions=predictions, ranked=ranked,
            result_path=tsv, max_length=max_length, source_rows=rows,
            source_dataset_sha256=digest, model_manifest=manifest, source_split=split, token_lengths=token_lengths)
        evaluation = evaluate_content_matched_copy(root, evidence, split=split, autobiographical=autobiographical)
        if (_copy_state(database), _regular_copy_state(labels)) != before:
            raise ValueError("offline source changed during publication")
        if autobiographical and _regular_copy_state(cohort_path) != cohort_state:
            raise ValueError("autobiographical cohort changed during prediction")
        if stage1 is not None:
            if _regular_copy_state(stage1_path) != stage1_state:
                raise ValueError("Stage 1 evidence changed during prediction")
            with binding_path.open("xb") as stream:
                owned_binding = True
                stream.write(binding_payload(stage1, evaluation))
                stream.flush()
                os.fsync(stream.fileno())
        return evidence
    except BaseException:
        if owned_binding:
            binding_path.unlink(missing_ok=True)
        if evidence is not None:
            evidence.unlink(missing_ok=True)
        if owned_tsv:
            tsv.unlink(missing_ok=True)
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", required=True, help="Authorized fresh offline split copy")
    parser.add_argument("--split", choices=("train", "dev", "test"), required=True)
    parser.add_argument("--checkpoint", required=True, help="Trusted local checkpoint-N directory")
    parser.add_argument("--model-type", choices=sorted(MODEL_TYPES), required=True)
    parser.add_argument("--max-length", type=int, required=True)
    parser.add_argument("--stage1-output-evidence", help="Bind Test prediction to this producer output-content.json")
    parser.add_argument("--autobiographical", action="store_true", help="Use the explicit autobiographical Test cohort")
    args = parser.parse_args(argv)
    options = {"stage1_output_evidence": args.stage1_output_evidence} if args.stage1_output_evidence else {}
    if args.autobiographical:
        options["autobiographical"] = True
    evidence = predict_split_copy(args.directory, split=args.split, checkpoint=args.checkpoint,
                                  model_type=args.model_type, max_length=args.max_length, **options)
    print(evidence.name)


if __name__ == "__main__":
    main()
