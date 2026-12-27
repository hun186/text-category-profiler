"""Opt-in aggregate observations of Stage 1, before metadata projection.

Legacy file keys may be paths, titles or imported identifiers. Distinct keys
are not authenticated document identities. Never export keys or raw text.
Counts describe in-memory frames, not verified persisted or consumed rows.
"""
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import tempfile
import uuid

from DatasetConverter.core.dataset_lineage import DatasetLineage

MAX_SOURCE_KEYS = 1_000_000
MAX_LABELS = 100_000


def _valid(value):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= 4096


class DatasetCountEvidence:
    def __init__(self, *, capture_lineage=False):
        self._observations = {}
        self._keys = {}
        self._key_count = 0
        self.lineage = DatasetLineage(valid_label=_valid, max_labels=MAX_LABELS) if capture_lineage else None

    def observe(self, name, frame):
        if name not in ("regular_before_dedup", "regular_after_dedup",
                        "train_source", "train_output", "dev", "test_regular",
                        "test_fixed", "test_es", "test_output") or name in self._observations:
            raise ValueError("invalid or repeated dataset observation")
        if not {"file", "OutLabel"} <= set(frame.columns):
            raise ValueError("dataset observation requires source and label columns")
        counts = Counter()
        by_label = {}
        all_keys = set()
        missing = Counter()
        for label, key in frame[["OutLabel", "file"]].itertuples(index=False, name=None):
            if not _valid(label):
                raise ValueError("invalid dataset observation label")
            counts[label] += 1
            if len(counts) > MAX_LABELS:
                raise ValueError("dataset evidence label limit exceeded")
            if not _valid(key):
                missing[label] += 1
                continue
            # Keep private digests only in memory, not in the artifact.
            digest = hashlib.sha256(key.encode("utf-8")).digest()
            if digest not in all_keys:
                all_keys.add(digest)
                self._key_count += 1
            group = by_label.setdefault(label, set())
            if digest not in group:
                group.add(digest)
                self._key_count += 1
            if self._key_count > MAX_SOURCE_KEYS:
                raise ValueError("dataset evidence source-key limit exceeded")
        self._keys[name] = all_keys
        # Per-label sets no longer needed after this observation.
        self._key_count -= sum(len(group) for group in by_label.values())
        self._observations[name] = {
            "rows": len(frame), "distinct_source_keys": len(all_keys),
            "rows_missing_source_key": sum(missing.values()),
            "per_label": [{"label": label, "rows": n,
                           "distinct_source_keys": len(by_label.get(label, ())),
                           "rows_missing_source_key": missing[label]}
                          for label, n in sorted(counts.items())],
        }
        if self.lineage is not None:
            self.lineage.observe_frame(name, frame, counts)

    def finish(self):
        required = {"regular_before_dedup", "regular_after_dedup", "train_source",
                    "train_output", "dev", "test_regular", "test_fixed", "test_es", "test_output"}
        if set(self._observations) != required:
            raise ValueError("incomplete dataset observations")
        obs = self._observations
        n = lambda name: obs[name]["rows"]
        if (n("regular_before_dedup") < n("regular_after_dedup")
                or n("regular_after_dedup") != n("train_source") + n("dev") + n("test_regular")
                or n("train_output") < n("train_source")
                or n("test_output") != n("test_regular") + n("test_fixed") + n("test_es")):
            raise ValueError("inconsistent dataset observation totals")
        before = {r["label"]: r["rows"] for r in obs["train_source"]["per_label"]}
        after = {r["label"]: r["rows"] for r in obs["train_output"]["per_label"]}
        if set(before) != set(after) or any(after[k] < v for k, v in before.items()):
            raise ValueError("inconsistent augmentation counts")
        keys = self._keys
        result = {
            "schema_version": 1, "scope": "STAGE1_IN_MEMORY_FRAME_COUNTS",
            "observations": obs, "removed_duplicate_rows": n("regular_before_dedup") - n("regular_after_dedup"),
            "augmented_rows": n("train_output") - n("train_source"),
            "augmentation_per_label": [{"label": k, "added_rows": after[k] - v}
                                       for k, v in sorted(before.items())],
            "source_key_overlaps": [
                {"left": a, "right": b, "distinct_shared_keys": len(keys[a] & keys[b])}
                for a, b in (("train_source", "dev"), ("train_source", "test_output"),
                             ("dev", "test_output"))],
            "original_document_counts": None, "source_identity_verified": False,
            "independent_test_verified": False, "persisted_rows_verified": False,
            "optimizer_exposure_verified": False,
        }
        if self.lineage is not None:
            result.update(schema_version=2, lineage=self.lineage.finish())
        return result


def publish_dataset_count_evidence(directory, evidence):
    """Publish a unique completed JSON after the caller's output jobs return."""
    root = Path(directory)
    run_id = uuid.uuid4().hex
    record = dict(evidence, run_id=run_id)
    encoded = json.dumps(record, sort_keys=True, ensure_ascii=True, allow_nan=False).encode("ascii")
    record["receipt_sha256"] = hashlib.sha256(encoded).hexdigest()
    payload = (json.dumps(record, sort_keys=True, ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")
    path = root / ("dataset-count-evidence-" + run_id + ".json")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=root, prefix=".dataset-count-", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return path
