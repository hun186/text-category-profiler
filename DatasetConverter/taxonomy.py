"""Dependency-light taxonomy validation for DatasetConverter."""

import os
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Tuple, Optional

from text_category_profiler.pipeline.configuration import prepared_taxonomy_paths
from text_category_profiler.filesystem.no_replace import _is_link_or_reparse


@dataclass(frozen=True)
class TaxonomyConfig:
    """Normalized input needed by the taxonomy file adapter."""

    source_files: Tuple[str, ...]
    source_directory: str
    record_directory: str
    metadata_source: Optional[str] = None


@dataclass(frozen=True)
class TaxonomyValidation:
    """Normalized taxonomy labels and their validation outcome."""

    labels: Tuple[str, ...]
    missing_info_score_labels: Tuple[str, ...]

    @property
    def is_binary(self) -> bool:
        return set(self.labels) == {"Negative", "Positive"}


@dataclass(frozen=True)
class LoadedTaxonomy:
    """Named result returned by the filesystem-backed taxonomy loader."""

    tree: Any
    info_score_table: Mapping[str, Any]
    validation: TaxonomyValidation


def taxonomy_config_from_namespace(args: Any) -> TaxonomyConfig:
    """Map the legacy argparse namespace to an immutable taxonomy config."""

    source_files = tuple(
        item.strip() for item in args.TopicTreeFiles.split(",") if item.strip()
    )
    prepared = prepared_taxonomy_paths(args)
    metadata_source = None
    if prepared is not None:
        source_files, metadata_source = prepared
    return TaxonomyConfig(
        source_files=source_files,
        source_directory=args.TopicTreeDir,
        record_directory=os.path.join(args.BertDatasetSubDir, "OnlyForRecord"),
        metadata_source=metadata_source,
    )


def _preflight_prepared_records(config):
    """Check existing record paths before legacy SetTreeFiles copies anything.

    Cooperative workspace only: this prevents ordinary stale-record and link
    conflicts, not concurrent hostile replacement of directory ancestors.
    """
    record = Path(config.record_directory)
    try:
        if _is_link_or_reparse(record) or not record.is_dir():
            raise ValueError("PREPARED_RECORD_NOT_DIRECTORY")
    except FileNotFoundError:
        pass  # Legacy adapter creates the record directory if absent.
    sources = [Path(path) for path in config.source_files]
    sources.append(Path(config.metadata_source))
    for source in sources:
        if (_is_link_or_reparse(source) or not source.is_file()
                or source.stat().st_nlink != 1):
            raise ValueError("PREPARED_SOURCE_NOT_REGULAR_FILE")
        target = record / source.name
        try:
            unsafe = (_is_link_or_reparse(target) or not target.is_file()
                      or target.stat().st_nlink != 1)
        except FileNotFoundError:
            continue
        if unsafe or target.read_bytes() != source.read_bytes():
            kind = "CLASSTABLE" if source.name == "ClassTable.csv" else "TREE"
            raise ValueError("PREPARED_" + kind + "_RECORD_MISMATCH")


def preflight_prepared_work_item(args, work_item_directory):
    """Refuse stale/linked incoming taxonomy records before WeiTech copytree.

    Only Smart Merge uses this check. The work item is read-only here; the
    normal final-dataset loader will create/verify the prepared records after
    handoff. Preflight is for a cooperative local workspace, not an atomic
    guarantee against concurrent hostile changes.
    """
    config = taxonomy_config_from_namespace(args)
    if config.metadata_source is None:
        return
    work_item = Path(work_item_directory)
    if _is_link_or_reparse(work_item) or not work_item.is_dir():
        raise ValueError("PREPARED_WORK_ITEM_NOT_DIRECTORY")
    _preflight_prepared_records(replace(
        config, record_directory=str(work_item / "OnlyForRecord")))


def _record_prepared_metadata(config):
    """Complete existing OnlyForRecord backup without replacing a record.

    Source and record directory belong to the prepared local invocation.
    The root publisher, not this helper, is responsible for safe acquisition
    and maintaining the source files for the entire invocation.
    """
    source = Path(config.metadata_source)
    record = Path(config.record_directory)
    if _is_link_or_reparse(source) or not source.is_file():
        raise ValueError("PREPARED_CLASSTABLE_NOT_REGULAR_FILE")
    if _is_link_or_reparse(record) or not record.is_dir():
        raise ValueError("PREPARED_RECORD_NOT_DIRECTORY")
    # Existing tree adapter copies with its original semantics. Verify that
    # it actually recorded each fixed tree rather than retaining stale data.
    for filename in config.source_files:
        original = Path(filename)
        target = record / original.name
        if (_is_link_or_reparse(target) or not target.is_file()
                or original.read_bytes() != target.read_bytes()):
            raise ValueError("PREPARED_TREE_RECORD_MISMATCH")
    raw = source.read_bytes()
    destination = record / "ClassTable.csv"
    try:
        with destination.open("xb") as output:
            output.write(raw)
    except FileExistsError:
        # Accept an identical prior record only, never overwrite.
        if (_is_link_or_reparse(destination) or not destination.is_file()
                or destination.read_bytes() != raw):
            raise ValueError("PREPARED_CLASSTABLE_RECORD_MISMATCH")
    if _is_link_or_reparse(destination) or destination.read_bytes() != raw:
        raise ValueError("PREPARED_CLASSTABLE_RECORD_MISMATCH")


def load_taxonomy(
    config: TaxonomyConfig,
    loader: Callable[..., Tuple[Any, Mapping[str, Any]]],
) -> LoadedTaxonomy:
    """Run an injected filesystem adapter and validate its taxonomy result."""

    if config.metadata_source is not None:
        _preflight_prepared_records(config)
    tree, info_score_table = loader(
        TreeBaseFNList=list(config.source_files),
        OutputPath=config.record_directory,
        TreeSourceDir=config.source_directory,
    )
    if config.metadata_source is not None:
        _record_prepared_metadata(config)
    return LoadedTaxonomy(
        tree=tree,
        info_score_table=info_score_table,
        validation=validate_taxonomy(tree, info_score_table),
    )


def validate_taxonomy(
    tree: Iterable[Iterable[str]], info_score_labels: Iterable[str]
) -> TaxonomyValidation:
    """Normalize tree labels and report labels absent from the score table."""

    labels = tuple(sorted({label for branch in tree for label in branch}))
    available_labels = set(info_score_labels)
    missing_labels = tuple(label for label in labels if label not in available_labels)
    return TaxonomyValidation(
        labels=labels,
        missing_info_score_labels=missing_labels,
    )
