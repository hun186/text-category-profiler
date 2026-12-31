"""Prepare one offline cohort, evaluate up to four local checkpoints and open its dashboard."""

import argparse
import json
from pathlib import Path
import shutil
import sqlite3
import sys

from BertScript.autobiographical_validation import COHORT_FILE, prepare_copy
from BertScript.evaluation_snapshot import MODEL_TYPES
from BertScript.split_prediction import predict_split_copy
from BertScript.training_catalog_snapshot import create_training_catalog_snapshot
from BertScript.training_dashboard import main as dashboard
from scripts.bl001_stage_sqlite_audit import _has_workpool_ancestor


def run_acceptance(args):
    output = Path(args.output).absolute()
    if (output.parent.resolve(strict=True) != output.parent or _has_workpool_ancestor(output / "test.sql3")):
        raise ValueError("use an independent output directory")
    output.mkdir(mode=0o700)
    cohort = output / "cohort"
    prepare_copy(args.manifest, args.labels, cohort)
    index = output / "catalog"
    index.mkdir()
    sources = args.logs
    if not sources:
        empty = output / "empty-catalog-source"
        empty.mkdir()
        sources = [str(empty)]
    snapshot = create_training_catalog_snapshot(sources, index)
    pairs = []
    for number, (model_type, checkpoint, maximum) in enumerate(args.model, 1):
        target = output / f"model-{number}"
        target.mkdir(mode=0o700)
        for name in ("test.sql3", "TopicAnalysis_LabelList.txt", COHORT_FILE):
            shutil.copyfile(cohort / name, target / name)
        evidence = predict_split_copy(target, split="test", checkpoint=checkpoint, model_type=model_type,
                                       max_length=int(maximum), autobiographical=True)
        pairs.append((str(target), str(evidence)))
    command = ["serve", "--snapshot", str(snapshot), "--autobiographical-validation",
               "--review-predictions", "--port", str(args.port), "--evaluation-copy", *pairs[0]]
    for pair in pairs[1:]:
        command.extend(("--compare-copy", *pair))
    if args.review_text:
        command.append("--review-text")
    return command


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, help="Explicit authorized autobiography JSONL")
    parser.add_argument("--labels", required=True, help="Ordered LabelList shared by all checkpoints")
    parser.add_argument("--output", required=True, help="New private directory outside WorkPool")
    parser.add_argument("--model", required=True, action="append", nargs=3, metavar=("TYPE", "CHECKPOINT", "MAX_LENGTH"),
                        help="Trusted local model and explicit input cap, repeat up to four times")
    parser.add_argument("--logs", action="append", default=[], help="Optional sealed offline training log directory")
    parser.add_argument("--review-text", action="store_true", help="Explicitly permit local display of source text")
    parser.add_argument("--port", type=int, default=8060)
    parser.add_argument("--no-serve", action="store_true", help="Print dashboard argument list without listening")
    args = parser.parse_args(argv)
    if (not 1024 <= args.port <= 65535 or len(args.model) > 4
            or any(kind not in MODEL_TYPES or len(length) > 4 or not length.isascii() or not length.isdigit()
                   or not 1 <= int(length) <= 4096 for kind, _, length in args.model)):
        parser.error("invalid model configuration or local port")
    try:
        command = run_acceptance(args)
    except (OSError, ValueError, sqlite3.Error, RuntimeError, UnicodeError):
        print("ERROR: offline autobiographical acceptance stopped. Use a new output for retries.", file=sys.stderr)
        return 2
    if args.no_serve:
        print(json.dumps(["python", "-m", "BertScript.training_dashboard", *command]))
    else:
        dashboard(command)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
