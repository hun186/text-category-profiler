"""Root pipeline configuration planning and explicit runtime activation."""

import argparse
import copy
import ntpath
import os
import platform
import sys
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path

from text_category_profiler.filesystem.no_replace import (
    _handoff_rename_noreplace,
    _is_link_or_reparse,
)
from typing import Callable, Optional


def parse_trv_port(value):
    """Accept only bindable TCP ports before any pipeline runtime activation."""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise argparse.ArgumentTypeError(
            "TRVPort must be an integer between 1 and 65535"
        )
    try:
        port = int(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise argparse.ArgumentTypeError(
            "TRVPort must be an integer between 1 and 65535"
        ) from exc
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError(
            "TRVPort must be an integer between 1 and 65535"
        )
    return port


ROOT_ONLY_TAXONOMY_OPTIONS = frozenset({
    "TaxonomyLoadMode", "AutoCollectorSnapshotDir",
    "AutoCollectorSnapshotId", "AutoCollectorVersionId",
})


BASE_FINAL_OUTPUT_PATTERNS = (
    "^DFPreambleCols_df_ALL.*",
    "dataset_total_with_filename_FixedTest.sql3",
    "test.sql3",
    "test.tsv",
)


@dataclass(frozen=True)
class PipelinePlan:
    """Normalized, run-owned inputs produced without runtime activation."""

    args: argparse.Namespace
    root_paths: tuple
    final_output_patterns: tuple
    run_mode: str
    n_process_explicit: bool
    n_process_spc_explicit: bool


@dataclass(frozen=True)
class PipelineContext:
    """One activated root pipeline run."""

    args: argparse.Namespace
    root_paths: tuple
    final_output_patterns: tuple
    run_mode: str


class LocalFileSystem:
    def rename(self, source, destination):
        """Acquire a unique incoming-workspace state without replacing peers."""
        source_path = Path(source)
        target_path = Path(destination)
        if not source_path.is_dir() or _is_link_or_reparse(source_path):
            raise FileNotFoundError("WEITECH_INPUT_SOURCE_NOT_REAL_DIRECTORY")
        if os.path.lexists(destination):
            raise FileExistsError("WEITECH_INPUT_RUNNING_DESTINATION_EXISTS")
        _handoff_rename_noreplace(source, destination)
        # EXDEV fallback can leave a partial copy: preserve both and fail.
        if (os.path.lexists(source) or not target_path.is_dir()
                or _is_link_or_reparse(target_path)):
            raise RuntimeError("WEITECH_INPUT_HANDOFF_INCOMPLETE")

    def make_directory(self, path):
        from text_category_profiler.core.utilities import MKDIR
        MKDIR(path)


def _default_parser(argv):
    from text_category_profiler.pipeline.TCF_utils import ClassfierOptionParser
    return ClassfierOptionParser(argv)


def _default_clock():
    from text_category_profiler.core.utilities import timeNow
    return timeNow()


def _default_process_source():
    from text_category_profiler.concurrency.MP_utils import multicoreJob
    return multicoreJob()


def process_option_explicit(argv, aliases):
    """Return whether one of ``aliases`` occurs in the effective CLI input."""
    values = sys.argv[1:] if argv is None else argv
    return any(
        value == alias or value.startswith(alias + "=")
        for value in values
        for alias in aliases
    )


def resolve_process_counts(args, argv, process_source):
    """Preserve explicit CLI counts and auto-detect only omitted counts."""
    worker_explicit = process_option_explicit(argv, ("-nProc", "--nProcess"))
    large_explicit = process_option_explicit(
        argv, ("-nProcSPC", "--nProcessSPC")
    )
    workers = args.nProcess if worker_explicit else process_source.ComputeNProcess()
    large = (
        args.nProcessSPC
        if large_explicit
        else process_source.ComputeSPCNProcess()
    )
    return workers, large


def _root_path_policy(args, platform_value):
    if args.debugMode is True:
        return ("TopicTextCrawler/TrainSamples",), "debug"
    if args.TrainDRNDataOnly is True:
        return ("===DRNData",), "TrainDRNDataOnly"
    if "linux" in platform_value.lower():
        roots = [
            "News/THUCNews", "News/AFPBB", "News/HuffPost", "Kaggle",
            "BigDataWarehouse", "===DRNData", "Books", "C_GoogleSearch",
            "C_wikisourcePortal",
        ]
        run_mode = "linux"
        if args.trainWithMaliciousDomainDataset is True:
            roots.append("惡意網址分析")
            run_mode += "+trainWithMaliciousDomainDataset"
        return tuple(roots), run_mode
    return ("TrainSamples",), "debug"


def build_pipeline_plan(
    argv=None,
    *,
    parser: Callable = _default_parser,
    clock: Callable = _default_clock,
    platform_name: Callable = platform.system,
    filesystem=None,
    process_source=None,
):
    """Parse and normalize a plan without filesystem/process activation.

    ``filesystem`` and ``process_source`` are accepted as guard dependencies so
    callers can prove they are not consulted during planning.
    """
    del filesystem, process_source
    args = copy.deepcopy(parser(argv))
    # Even a custom parser/compatibility caller cannot enter activation
    # with an invalid port: reject it before source-directory rename,
    # process discovery, or any WorkPool stage transition.
    if hasattr(args, "TRVPort"):
        try:
            args.TRVPort = parse_trv_port(args.TRVPort)
        except argparse.ArgumentTypeError as exc:
            raise ValueError(str(exc)) from exc
    args.WeiTechworkIDPath = args.WeiTechworkIDPath.replace("\\", "/")
    if args.ExecutionTime == "":
        args.ExecutionTime = clock()
    patterns = BASE_FINAL_OUTPUT_PATTERNS
    if args.task in ("SDSMS", "SDSMS_Prediction"):
        args.ExtractionConverterTask = args.task
        patterns = patterns + ("SDSMS.*",)
    root_paths, run_mode = _root_path_policy(args, platform_name())
    return PipelinePlan(
        args=args,
        root_paths=root_paths,
        final_output_patterns=patterns,
        run_mode=run_mode,
        n_process_explicit=process_option_explicit(
            argv, ("-nProc", "--nProcess")
        ),
        n_process_spc_explicit=process_option_explicit(
            argv, ("-nProcSPC", "--nProcessSPC")
        ),
    )


def prepared_taxonomy_paths(args):
    """Resolve already-prepared, run-local files, without filesystem access.

    The internal opt-in is a consumer handoff, not external snapshot
    acquisition or verification. Legacy callers keep their existing defaults.
    All selected trees are explicit absolute paths in the prepared directory,
    so a same-named CSV in the current directory cannot shadow the run pair.
    """
    if not getattr(args, "PreparedTaxonomy", False):
        return None
    directory = args.TopicTreeDir
    if (not isinstance(directory, str) or not os.path.isabs(directory)
            or "\x00" in directory or not isinstance(args.TopicTreeFiles, str)):
        raise ValueError("PREPARED_TAXONOMY_REQUIRES_ABSOLUTE_DIRECTORY")
    names = tuple(name.strip() for name in args.TopicTreeFiles.split(","))
    if (not names or "TopicTree.csv" not in names
            or len({name.casefold() for name in names}) != len(names)
            or any(not name or name in (".", "..") or name.casefold() == "classtable.csv"
                   or any(ch in name for ch in ("/", "\\", ":", "\x00"))
                   for name in names)):
        raise ValueError("PREPARED_TAXONOMY_INVALID_TREE_NAMES")
    return (tuple(os.path.join(directory, name) for name in names),
            os.path.join(directory, "ClassTable.csv"))


def _read_local_taxonomy_file(path, limit):
    """Read a bounded, explicitly selected trusted local source file."""
    if _is_link_or_reparse(path) or not path.is_file():
        raise ValueError("LOCAL_TAXONOMY_NOT_REGULAR_FILE")
    with path.open("rb") as handle:
        raw = handle.read(limit + 1)
    if not 1 <= len(raw) <= limit:
        raise ValueError("LOCAL_TAXONOMY_INVALID_SIZE")
    return raw


def prepare_startup_taxonomy(plan, *, run_parent=None):
    """Resolve the optional Smart Merge exactly once before stage activation.

    Both external acquisition and merge implementations must be present in
    the reviewed release. No alternate external reader, missing-input
    fallback, or per-stage synchronization is permitted.
    """
    args = plan.args
    if getattr(args, "PreparedTaxonomy", False):
        raise ValueError("PreparedTaxonomy is an internal handoff")
    mode = getattr(args, "TaxonomyLoadMode", "LocalOnly")
    settings = tuple(getattr(args, name, "") for name in
        ("AutoCollectorSnapshotDir", "AutoCollectorSnapshotId", "AutoCollectorVersionId"))
    if mode == "LocalOnly":
        if any(settings):
            raise ValueError("AUTO_COLLECTOR_SETTINGS_REQUIRE_SMART_MERGE")
        return plan
    if mode != "SmartMerge":
        raise ValueError("INVALID_TAXONOMY_LOAD_MODE")

    from scripts import bl002_snapshot_wire_preview as wire
    directory, snapshot_id, version_id = settings
    if not directory or not wire.valid_id(snapshot_id) or not wire.valid_id(version_id):
        raise ValueError("SMART_MERGE_REQUIRES_EXPLICIT_SNAPSHOT_AND_TRUSTED_PINS")
    try:
        from scripts.bl002_snapshot_directory_preview import read_snapshot_preview
        from text_category_profiler.pipeline.taxonomy_merge import (
            merge_verified_taxonomy, require_acyclic_edges,
        )
    except ModuleNotFoundError as exc:
        raise RuntimeError("SMART_MERGE_DEPENDENCIES_NOT_INSTALLED") from exc

    # Local directory is selected by the operator, or uses the authoritative
    # repository data location. Never consult legacy CWD shadow files.
    local_dir = (Path(args.TopicTreeDir).absolute() if args.TopicTreeDir else
                 Path(__file__).resolve().parents[2] / "ClassesTree" / "data")
    local_args = copy.deepcopy(args)
    local_args.PreparedTaxonomy = True
    local_args.TopicTreeDir = str(local_dir)
    tree_paths, class_path = prepared_taxonomy_paths(local_args)
    if len(tree_paths) > 16:
        raise ValueError("SMART_MERGE_TOO_MANY_TREES")
    local_tree = _read_local_taxonomy_file(local_dir / "TopicTree.csv", wire.MAX_CSV_BYTES)
    local_class = _read_local_taxonomy_file(Path(class_path), wire.MAX_CSV_BYTES)
    supplementary = {Path(path).name: _read_local_taxonomy_file(Path(path), wire.MAX_CSV_BYTES)
                     for path in tree_paths if Path(path).name != "TopicTree.csv"}
    external = read_snapshot_preview(directory, expected_snapshot_id=snapshot_id,
                                     expected_version_id=version_id)
    merged = merge_verified_taxonomy(local_tree=local_tree, local_class=local_class,
                                    external=external, expected_snapshot_id=snapshot_id,
                                    expected_version_id=version_id)
    # Stage 1 and Stage 4 consume the primary AND all selected supplements.
    # The existing legacy loader treats every effective endpoint as an edge.
    # Check their union, not just each file in isolation, before publication.
    from scripts.bl002_legacy_tree_parser_preview import _legacy_edges
    effective_edges = _legacy_edges(merged.tree_bytes, False)
    for raw in supplementary.values():
        effective_edges.extend(_legacy_edges(raw, False))
        if len(effective_edges) > wire.MAX_ROWS:
            raise wire.SnapshotWireError("effective taxonomy edge budget exceeded")
    require_acyclic_edges(effective_edges)
    return publish_prepared_taxonomy(plan, tree_bytes=merged.tree_bytes,
        class_bytes=merged.class_bytes, supplementary=supplementary,
        run_parent=Path(tempfile.gettempdir()).resolve() if run_parent is None else run_parent)


def publish_prepared_taxonomy(plan, *, tree_bytes, class_bytes,
                              supplementary, run_parent):
    """Publish the already-merged local pair once, before runtime activation.

    Only trusted, acquired bytes enter this helper. It is not an external
    reader and does not authorize Smart Merge. The root caller must complete
    the approved acquisition and merge before invoking it. Retain the unique
    local directory for child processes (including detached model training);
    the existing dataset record is the long-term evidence.
    """
    from scripts import bl002_snapshot_wire_preview as wire

    args = copy.deepcopy(plan.args)
    if getattr(args, "PreparedTaxonomy", False):
        raise ValueError("PREPARED_TAXONOMY_ALREADY_FIXED")
    parent = Path(run_parent)
    if (not parent.is_absolute() or not parent.is_dir()
            or _is_link_or_reparse(parent)):
        raise ValueError("PREPARED_TAXONOMY_REQUIRES_LOCAL_RUN_PARENT")
    args.PreparedTaxonomy = True
    args.TopicTreeDir = str(parent)
    paths, _ = prepared_taxonomy_paths(args)
    names = tuple(Path(path).name for path in paths)
    reserved = {"CON", "PRN", "AUX", "NUL", *("COM"+str(i) for i in range(1, 10)),
                *("LPT"+str(i) for i in range(1, 10))}
    if any(not name.lower().endswith(".csv") or name.split(".")[0].upper() in reserved
           or any(ord(ch) < 32 or ch in '<>"|?*' for ch in name)
           for name in names):
        raise ValueError("PREPARED_TAXONOMY_INVALID_CSV_NAME")
    if type(supplementary) is not dict or set(supplementary) != set(names) - {"TopicTree.csv"}:
        raise ValueError("PREPARED_TAXONOMY_SUPPLEMENTARY_SET_MISMATCH")
    payloads = {"TopicTree.csv": tree_bytes, "ClassTable.csv": class_bytes, **supplementary}
    if any(type(raw) is not bytes or not 1 <= len(raw) <= wire.MAX_CSV_BYTES
           for raw in payloads.values()):
        raise ValueError("PREPARED_TAXONOMY_INVALID_BYTES")
    # Only the primary pair uses the strict exchange schema. Supplemental
    # graphs retain the existing loader's format and configured order.
    wire.parse_rows(tree_bytes, wire.TREE_HEADERS, metadata=False)
    wire.parse_rows(class_bytes, wire.CLASS_HEADERS, metadata=True)
    directory = Path(tempfile.mkdtemp(prefix="tcf-taxonomy-", dir=parent))
    for name, raw in payloads.items():
        target = directory / name
        with target.open("xb") as handle:
            handle.write(raw)
        if target.read_bytes() != raw:
            raise RuntimeError("PREPARED_TAXONOMY_WRITE_MISMATCH")
    args.TopicTreeDir = str(directory)
    # Return a new plan only after every file was created and checked. The
    # original plan and source settings are untouched even if a write fails.
    return replace(plan, args=args)


def load_prepared_taxonomy(args, *, tree_loader, class_loader):
    """Consume the explicitly selected local files via existing loaders.

    Do not fallback to default files if either prepared input is unreadable.
    The root startup layer must publish and retain the pair before use.
    """
    paths = prepared_taxonomy_paths(args)
    if paths is None:
        return None
    trees, metadata = paths
    return tree_loader(list(trees), TreeSourceDir=args.TopicTreeDir), class_loader(metadata)


def normalize_weitech_input_base(value):
    """Keep a literal directory *name* when appending the running-state suffix.

    A trailing separator must not turn a sibling handoff into a rename inside
    the source. An empty/drive/share root has no safe stateful sibling name.
    """
    if not isinstance(value, str):
        raise ValueError("WEITECH_INPUT_INVALID_PATH")
    cleaned = value.rstrip("/\\")
    drive, rest = ntpath.splitdrive(cleaned)
    if (not cleaned or cleaned in (".", "..")
            or (drive and not rest)):
        raise ValueError("WEITECH_INPUT_INVALID_PATH")
    return cleaned


def activate_pipeline_runtime(
    plan,
    *,
    filesystem=None,
    process_source: Optional[Callable] = None,
):
    """Perform filesystem and process discovery for one normalized plan."""
    filesystem = filesystem or LocalFileSystem()
    process_source = process_source or _default_process_source
    args = copy.deepcopy(plan.args)
    if args.WeiTechFormatInputPATH != "":
        original = normalize_weitech_input_base(args.WeiTechFormatInputPATH)
        renamed = "{}_{}_is_running_AI".format(original, args.ExecutionTime)
        filesystem.rename(original, renamed)
        filesystem.make_directory(original)
        args.WeiTechFormatInputPATH = renamed
    processes = process_source()
    if not plan.n_process_explicit:
        args.nProcess = processes.ComputeNProcess()
    if not plan.n_process_spc_explicit:
        args.nProcessSPC = processes.ComputeSPCNProcess()
    return PipelineContext(
        args=args,
        root_paths=plan.root_paths,
        final_output_patterns=plan.final_output_patterns,
        run_mode=plan.run_mode,
    )
