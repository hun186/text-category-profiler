"""Compare the real Stage 1 writers on explicit isolated source copies."""

import argparse
from contextlib import chdir
from copy import deepcopy
import json
from pathlib import Path
import random
import sqlite3
import sys
import time
from types import SimpleNamespace

from BertScript.dataset_content_receipt import _canonical, capture_stage1_output
from BertScript.dataset_count_evidence_reader import read_dataset_count_evidence
from BertScript.evaluation_snapshot import MAX_LABEL_BYTES, _read_labels
from DatasetConverter.core.dataset_split import build_split_plan
from DatasetConverter.core.document_split import split_document_groups
from DatasetConverter.near_document_overlap import audit_near_documents
from DatasetConverter.sources.sample_sources import open_offline_source_sqlite
from scripts.bl001_stage_sqlite_audit import _has_workpool_ancestor
from text_category_profiler.filesystem.no_replace import _is_link_or_reparse


def _isolated_paths(inputs, output):
    output = Path(output).absolute()
    parent = output.parent.resolve(strict=True)
    if parent != output.parent or _has_workpool_ancestor(output / "train.sql3"):
        raise ValueError("output needs an explicit independent parent directory")
    for value in inputs:
        path = Path(value).absolute()
        if (path.resolve(strict=True) != path or _is_link_or_reparse(path) or not path.is_dir()
                or _has_workpool_ancestor(path / "sample.sql3")
                or output == path or output.is_relative_to(path)):
            raise ValueError("independent input directories required")
        if any(_is_link_or_reparse(entry) or not (entry.is_dir() or entry.is_file()) for entry in path.rglob("*")):
            raise ValueError("linked or nonregular source entries are unsupported")
    return output


def _peak_rss():
    if sys.platform == "win32":
        from psutil import Process
        return getattr(Process().memory_info(), "peak_wset", None)
    import resource
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak if sys.platform == "darwin" else peak * 1024


def _write_json(path, payload):
    with path.open("xb") as stream:
        stream.write(_canonical(payload) + b"\n")


def _summarize(receipt, directory):
    stage_names = ("train_source", "dev", "test_regular")
    observations = receipt["observations"]
    lineage = receipt["lineage"]
    per_label = {}
    for name in stage_names:
        for row in observations[name]["per_label"]:
            per_label.setdefault(row["label"], dict.fromkeys(stage_names, 0))[name] = row["rows"]
    return {
        "regular_rows_by_split": {name: observations[name]["rows"] for name in stage_names},
        "regular_rows_by_label": per_label,
        "final_splits": {
            name: {"rows": observations[name]["rows"], "documents": stage["documents"],
                   "unverified_rows": stage["unverified_rows"]}
            for name, stage in lineage["observations"].items() if name in ("train_output", "dev", "test_output")
        },
        "source_reads": lineage["source_reads"],
        "exact_document_overlaps": lineage["overlaps"],
        "labels_missing_train": sorted(label for label, counts in per_label.items() if not counts["train_source"]),
        "augmented_rows": receipt["augmented_rows"],
        "output_bytes": sum(path.stat().st_size for path in directory.rglob("*") if path.is_file()),
    }


def run_experiment(args):
    started = time.perf_counter()
    from DatasetConverter.DataConverter import BuildSamplesDfFromPaths, DatasetGenerator, RemoveDumpArticle_FT
    from DatasetConverter.core.dataset_count_evidence import DatasetCountEvidence

    for value in (*args.source, *args.fixed_source):
        if not Path(value).is_absolute():
            raise ValueError("source directories must be absolute")
    output = _isolated_paths([*args.source, *args.fixed_source], args.output)
    with Path(args.labels).open("rb") as stream:
        labels_raw = stream.read(MAX_LABEL_BYTES + 1)
    labels = _read_labels(labels_raw)
    build_split_plan(0, args.train_ratio, args.test_ratio)
    if not (0 <= args.seed <= 2**32 - 1 and 0 <= args.augment_to and 1 <= args.min_length <= args.width):
        raise ValueError("invalid seed, width, minimum length or augmentation goal")

    near_manifest = getattr(args, "near_document_manifest", None)
    near_overlap = audit_near_documents(near_manifest) if near_manifest else None
    output.mkdir()
    if near_overlap is not None:
        _write_json(output / "near-document-overlap.json", near_overlap)
    capture = SimpleNamespace(CaptureDatasetEvidence=True)
    settings = {
        "LabelList": labels, "tpcTree": [], "WIDTH": args.width,
        "tokenizationWrap": False, "RBActive": False, "stable_source_order": True,
        "source_connection": open_offline_source_sqlite,
        "sampleMethod": {"nBound": {"default": 5000}, "RandomSample": False, "LenLBD": args.min_length},
    }
    random_state = random.getstate()
    try:
        with chdir(output):
            source_started = time.perf_counter()
            random.seed(args.seed)
            inputs = output / "source-observations"
            (inputs / "OnlyForRecord").mkdir(parents=True)
            evidence = DatasetCountEvidence(capture_lineage=True)
            build_options = dict(datasetSubDir=str(inputs), cli_args=capture,
                                 DCkwargs=settings, evidence=evidence)
            regular = BuildSamplesDfFromPaths(ROOTPATHList=args.source, RemoveDumpArticle=False,
                OUTPUTMAIN=str(inputs / "regular_with_filename"), **build_options)
            fixed = BuildSamplesDfFromPaths(ROOTPATHList=args.fixed_source,
                RemoveDumpArticle=RemoveDumpArticle_FT, sourceRole="fixed test source",
                Count_SQL_table="sampleCount_FixedTest", OUTPUTMAIN=str(inputs / "fixed_with_filename"), **build_options)
            source_seconds = time.perf_counter() - source_started
            results = {}
            for name in (("legacy", "grouped") if args.strategy == "compare" else (args.strategy,)):
                phase_started = time.perf_counter()
                directory = output / name
                records = directory / "OnlyForRecord"
                records.mkdir(parents=True)
                (directory / "TopicAnalysis_LabelList.txt").write_bytes(labels_raw)
                diagnostics = {}

                def assign(frame, plan):
                    splits, detail = split_document_groups(frame, fixed, plan, seed=args.seed)
                    diagnostics.update(detail)
                    return splits

                random.seed(args.seed)
                DatasetGenerator(regular, OUTPUTMAIN=str(directory / "dataset_total_with_filename"),
                    datasetSubDir=str(directory), datasetCountOFN=str(records / "dataset.txt"),
                    DatasetRatio={"Train": args.train_ratio, "Test": args.test_ratio},
                    DataAugmentationGoal=args.augment_to, IndexCols=["text", "Src"],
                    prepared_fixed_test=fixed, cli_args=capture, evidence=deepcopy(evidence),
                    split_seed=args.seed, split_documents=assign if name == "grouped" else None).run()
                receipt_path, = records.glob("dataset-count-evidence-*.json")
                receipt = read_dataset_count_evidence(receipt_path)
                _write_json(directory / "output-content.json", capture_stage1_output(directory, receipt_path))
                summary = _summarize(receipt, directory)
                target = build_split_plan(receipt["observations"]["regular_after_dedup"]["rows"],
                                          args.train_ratio, args.test_ratio)
                summary["target_regular_rows"] = dict(zip(summary["regular_rows_by_split"],
                                                           (target.train, target.validation, target.test)))
                summary["row_delta_from_target"] = {
                    key: value - summary["target_regular_rows"][key]
                    for key, value in summary["regular_rows_by_split"].items()
                }
                summary["labels_absent_in_targeted_splits"] = {
                    stage: sorted(label for label, counts in summary["regular_rows_by_label"].items()
                                  if not counts[stage])
                    for stage, target_rows in summary["target_regular_rows"].items() if target_rows
                }
                results[name] = dict(summary, **diagnostics, elapsed_seconds=time.perf_counter() - phase_started,
                                     count_evidence=str(receipt_path.relative_to(output)),
                                     content_evidence=f"{name}/output-content.json")
            _write_json(output / "comparison.json", {
                "schema_version": 1, "seed": args.seed, "train_ratio": args.train_ratio, "test_ratio": args.test_ratio,
                "width": args.width, "min_length": args.min_length, "augment_to": args.augment_to,
                "source_elapsed_seconds": source_seconds, "elapsed_seconds": time.perf_counter() - started,
                "peak_process_rss_bytes": _peak_rss(), "output_bytes": sum(
                    path.stat().st_size for path in output.rglob("*") if path.is_file()), "strategies": results,
            })
    finally:
        random.setstate(random_state)
    return output / "comparison.json"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", action="append", required=True, help="Absolute authorized local source copy")
    parser.add_argument("--fixed-source", action="append", default=[], help="Absolute authorized FixedTest source copy")
    parser.add_argument("--labels", required=True, help="Explicit UTF-8 LabelList")
    parser.add_argument("--output", required=True, help="New independent output directory")
    parser.add_argument("--strategy", choices=("compare", "legacy", "grouped"), default="compare")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--train-ratio", type=float, default=.7)
    parser.add_argument("--test-ratio", type=float, default=.1)
    parser.add_argument("--width", type=int, default=256)
    parser.add_argument("--min-length", type=int, default=1)
    parser.add_argument("--augment-to", type=int, default=0)
    parser.add_argument("--near-document-manifest", help="Optional independent export with explicit document split assignments")
    args = parser.parse_args(argv)
    try:
        result = run_experiment(args)
    except (ValueError, OSError, sqlite3.Error, RuntimeError, UnicodeError):
        print("ERROR: isolated dataset experiment failed; no completed comparison was published", file=sys.stderr)
        return 2
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
