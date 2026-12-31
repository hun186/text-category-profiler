"""Conditional evaluation of a v1 evidence pair against an offline test DB.

Every reconstructed rowid-ordered input digest must match. The true labels
are from the supplied copy, not a producer-bound truth manifest. This
strengthens positional diagnostics without claiming durable row identity,
checkpoint identity, verified ground truth or independent test status.
"""
from collections import Counter
from contextlib import closing
import hashlib
from pathlib import Path
import sqlite3

from BertScript.evaluation_dataset_inventory import _copy_state, _readonly_uri
from BertScript.autobiographical_validation import COHORT_FILE, verify_cohort
from BertScript.dataset_content_fingerprint import OrderedDatasetFingerprint
from BertScript.evaluation_legacy_results import _regular_copy_state
from BertScript.evaluation_snapshot import MAX_LABEL_BYTES, _read_labels, _label, _digest_json
from BertScript.prediction_evidence_reader import _inspect_copy
from BertScript.stage1_test_binding import binding_matches
from BertScript.training_evaluation import evaluate_training_strata

MAX_ROWS = 100_000
MAX_REVIEW_ROWS = 10_000
MAX_TEXT_BYTES = 256 * 1024
MAX_LABEL_SQL_BYTES = 4096


def evaluate_content_matched_copy(directory, evidence_path, *, split="test", include_input_hashes=False,
                                 stage1_support=None, autobiographical=False, collect_review=False):
    """Return descriptive metrics only after complete input and TSV checks.

    Explicitly selected authorized, independent quiescent copies required.
    Fixed {split}.sql3, test_results.tsv and TopicAnalysis_LabelList.txt names.
    Split is operator-declared, not authenticated by prediction evidence.
    Optional distinct input hashes are private diagnostics, not raw text.
    Exact UTF-8 hashes compare pre-tokenization texts, not token IDs.
    Repeated text with conflicting supplied truth fails closed.
    """
    if (split not in ("train", "dev", "test") or type(include_input_hashes) is not bool
            or type(collect_review) is not bool):
        raise ValueError("invalid evaluation split or hash option")
    if type(autobiographical) is not bool or (autobiographical and (split != "test" or stage1_support is not None)):
        raise ValueError("autobiographical mode requires a standalone Test cohort")
    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("offline directory required")
    database = root / (split + ".sql3")
    label_path = root / "TopicAnalysis_LabelList.txt"
    pairs = []
    seen_truth = {}
    review = []
    cut_counts = Counter()
    unlabeled_predictions = Counter()
    binding_hash = hashlib.sha256()
    population_hash = hashlib.sha256()
    stage1_hash = OrderedDatasetFingerprint() if stage1_support is not None and split == "test" else None
    try:
        before_db = _copy_state(database)
        before_labels = _regular_copy_state(label_path)
        cohort_path = root / COHORT_FILE
        before_cohort = _regular_copy_state(cohort_path) if autobiographical else None
        with label_path.open("rb") as stream:
            raw_labels = stream.read(MAX_LABEL_BYTES + 1)
        labels = _read_labels(raw_labels)
        space = set(labels)
        with closing(sqlite3.connect(_readonly_uri(database), uri=True, timeout=1)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            table = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='sampleSrc'"
            ).fetchone()
            columns = {row[1] for row in db.execute('PRAGMA table_info("sampleSrc")')}
            if table is None or not {"OutLabel", "text"} <= columns:
                raise ValueError("missing legacy sampleSrc columns")
            if {name.casefold() for name in columns} & {"rowid", "_rowid_", "oid"}:
                raise ValueError("shadowed SQLite rowid is unsupported")
            total = db.execute("SELECT COUNT(*) FROM sampleSrc").fetchone()[0]
            if total > MAX_ROWS:
                raise ValueError("content-matched evaluation row limit exceeded")
            if collect_review and total > MAX_REVIEW_ROWS:
                raise ValueError("interactive review row limit exceeded")
            truth_check = "typeof(OutLabel) NOT IN ('text', 'null')" if autobiographical else "typeof(OutLabel) != 'text'"
            invalid = db.execute(
                f"""SELECT 1 FROM sampleSrc
                   WHERE {truth_check} OR typeof(text) != 'text'
                      OR length(CAST(OutLabel AS BLOB)) > ?
                      OR length(CAST(text AS BLOB)) > ? LIMIT 1""",
                (MAX_LABEL_SQL_BYTES, MAX_TEXT_BYTES)
            ).fetchone()
            if invalid is not None:
                raise ValueError("invalid stored text or label type/length")
            source = db.execute("SELECT rowid, OutLabel, text FROM sampleSrc ORDER BY rowid")

            def visit(row):
                stored = source.fetchone()
                if stored is None:
                    raise ValueError("database/evidence count mismatch")
                rowid, truth, text = stored
                truth = None if autobiographical and truth is None else _label(truth)
                if "sqlite_rowid" in row and (row["sqlite_rowid"] != rowid or row["stored_truth"] != truth):
                    raise ValueError("captured source row or truth mismatch")
                encoded = text.encode("utf-8")
                if len(encoded) > MAX_TEXT_BYTES:
                    raise ValueError("UTF-8 text exceeds limit")
                digest = hashlib.sha256(encoded).hexdigest()
                if digest != row["input_sha256"]:
                    raise ValueError("input digest mismatch at position " + str(row["position"]))
                if digest in seen_truth and seen_truth[digest] != truth:
                    raise ValueError("conflicting truth for identical input text")
                seen_truth[digest] = truth
                if stage1_hash is not None:
                    stage1_hash.add(truth, text)
                if any(candidate["label"] not in space
                       for candidate in row["scores"]["candidates"]):
                    raise ValueError("score label outside supplied LabelList")
                pairs.append((truth, row["prediction"]))
                if truth is None:
                    unlabeled_predictions[row["prediction"]] += 1
                outcome = ("unlabeled" if truth is None else "out_of_space" if truth not in space
                           else "correct" if truth == row["prediction"] else "incorrect")
                lengths = row.get("tokens")
                if lengths is not None and lengths["after"] < lengths["before"]:
                    cut_counts[outcome] += 1
                if collect_review:
                    review.append({"position": row["position"], "sqlite_rowid": rowid, "truth": truth,
                                   "prediction": row["prediction"], "outcome": outcome,
                                   "input_sha256": digest, "tokens": lengths,
                                   "scores": row["scores"]["candidates"]})
                population_hash.update((_digest_json([rowid, digest, truth]) + "\n").encode("ascii"))
                binding_hash.update((_digest_json([rowid, digest, truth, row["prediction"]])
                                     + "\n").encode("ascii"))

            result = _inspect_copy(evidence_path, root / "test_results.tsv",
                                   offset=0, limit=1, visit=visit)
            if result["schema_version"] >= 4 and result["header"]["source_split"] != split:
                raise ValueError("captured source split mismatch")
            if result["schema_version"] >= 3 and (
                    result["header"]["model_manifest"]["ordered_labels_sha256"] != _digest_json(labels)):
                raise ValueError("captured model LabelList order mismatch")
            if source.fetchone() is not None or len(pairs) != total:
                raise ValueError("database/evidence count mismatch")
        if before_db != _copy_state(database) or before_labels != _regular_copy_state(label_path):
            raise ValueError("offline database or LabelList changed during evaluation")
        if autobiographical:
            if result["schema_version"] < 4 or len(seen_truth) != total:
                raise ValueError("autobiographical evaluation requires split evidence and distinct document text")
            cohort_sha256 = verify_cohort(root, labels, total, sum(unlabeled_predictions.values()),
                                          result["header"]["source_dataset_sha256"])
            if _regular_copy_state(cohort_path) != before_cohort:
                raise ValueError("autobiographical cohort changed during evaluation")
    except (OSError, sqlite3.Error, UnicodeError, RuntimeError) as exc:
        raise ValueError("offline content-matched copy unreadable") from exc
    match_fields = {"run_id": result["run_id"], "copy_binding_sha256": binding_hash.hexdigest(),
                    "rows_sha256": result["rows_sha256"],
                    "observed_model_manifest": result["header"].get("model_manifest")}
    matched_stage1 = (stage1_hash is not None and result["schema_version"] >= 4
                      and stage1_hash.finish()["sha256"] == stage1_support["test_sha256"]
                      and binding_matches(root, stage1_support, match_fields))
    support = ({label: stage1_support["training_counts"].get(label, {"documents": 0, "fragments": 0})
                for label in labels}
               if matched_stage1 else {})
    report = evaluate_training_strata(labels, pairs, split=split,
                                      unit="document" if autobiographical else "fragment", training_counts=support)
    output = {
        "schema_version": 1,
        "scope": "V{}_CONTENT_MATCHED_COPY_DIAGNOSTIC".format(result["schema_version"]),
        **match_fields,
        "alignment": "ROWID_ASCENDING_ALL_INPUT_DIGESTS_MATCH",
        "all_input_digests_match": True,
        "row_count": total,
        "duplicate_input_rows": total - len(seen_truth),
        "legacy_tsv_sha256": result["legacy_tsv_sha256"],
        "label_list_bytes_sha256": hashlib.sha256(raw_labels).hexdigest(),
        "population_sha256": population_hash.hexdigest(),
        "ordered_labels_sha256": _digest_json(labels),
        "row_identity_verified": False,
        "truth_provenance_verified": False,
        "model_identity_verified": False,
        "source_artifacts_verified": False,
        "independent_test_verified": False,
        "header_digest_bound": result["header_digest_bound"],
        "captured_source_rows_match": result["schema_version"] >= 2,
        "captured_model_label_order_matches": result["schema_version"] >= 3,
        "captured_source_split_matches": result["schema_version"] >= 4,
        "observed_max_length": result["header"]["max_length"],
        "split_provenance_verified": False,
        "snapshot_id": None,
        "report": report,
    }
    if include_input_hashes:
        output["distinct_input_sha256"] = sorted(seen_truth)
    if stage1_support is not None:
        output["matched_stage1_output"] = matched_stage1
    if autobiographical:
        output["autobiographical_cohort_sha256"] = cohort_sha256
        output["unlabeled_predictions"] = [{"label": label, "count": count}
                                          for label, count in sorted(unlabeled_predictions.items())]
        output["token_observation"] = ({"total_truncated": sum(cut_counts.values()),
                                        "by_outcome": dict(cut_counts)}
                                       if result["schema_version"] == 5 else None)
    if collect_review:
        output["review_rows"] = review
        output["review_source_state"] = before_db
    return output
