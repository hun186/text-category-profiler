"""Isolated ATEI-004 v1 wire verifier; no filesystem or runtime integration.

Contract pinned to Collector PR #30 (bb82f210643a6c027a4afad86d76625aa6028881).
Only immutable byte payloads supplied by the caller are inspected. Expected
identities must come from a separate trusted channel; this module does not
authenticate provenance, establish lineage, reconcile taxonomies or approve
a snapshot for use. Uninitialized producer fallback is intentionally refused.
"""
from dataclasses import dataclass
import csv
import hashlib
import io
import json
from pathlib import PurePosixPath, PureWindowsPath
import re

TREE_NAME = "2-1.TopicTree_old.csv"
CLASS_NAME = "2-2.ClassTable_old.csv"
MANIFEST_NAME = "snapshot-manifest.json"
TREE_HEADERS = ("#母類別", "子類別", "日期", "關係", "備註")
CLASS_HEADERS = ("ClassLabel", "CT", "Explanation", "Notes")
MAX_CSV_BYTES = 16_000_000
MAX_MANIFEST_BYTES = 16_384
MAX_ROWS = 100_000
ID = re.compile(r"[0-9a-f]{64}")
BODY_KEYS = {"SchemaVersion", "Kind", "Source", "BaselineDirectory",
             "Generation", "CommittedStateId", "BackupOwnerMarkerId",
             "BackupPath", "VersionId", "Files", "FrozenPerRun", "Approved"}


class SnapshotWireError(ValueError):
    """The supplied bytes do not satisfy the isolated committed-wire contract."""


@dataclass(frozen=True)
class VerifiedWirePair:
    snapshot_id: str
    version_id: str
    generation: int
    tree_bytes: bytes
    class_bytes: bytes
    tree_rows: int
    class_rows: int


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True,
                      separators=(",", ":"), allow_nan=False).encode("ascii")


def valid_id(value):
    return isinstance(value, str) and ID.fullmatch(value) is not None


def absolute_provenance(value):
    return (isinstance(value, str) and bool(value)
            and not any(ord(ch) < 32 for ch in value)
            and (PurePosixPath(value).is_absolute()
                 or PureWindowsPath(value).is_absolute()))


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise SnapshotWireError("duplicate manifest key")
        result[key] = value
    return result


def reject_constant(_value):
    raise SnapshotWireError("invalid manifest constant")


def parse_rows(raw, header, *, metadata):
    count = 0
    labels = set()
    try:
        reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""),
                            strict=True)
        if tuple(next(reader, [])) != header:
            raise SnapshotWireError("unexpected CSV header")
        for row in reader:
            count += 1
            if count > MAX_ROWS:
                raise SnapshotWireError("CSV row budget exceeded")
            if len(row) != len(header) or any("\x00" in cell for cell in row):
                raise SnapshotWireError("malformed CSV row")
            if not row[0].strip() or not row[1].strip():
                raise SnapshotWireError("blank required CSV field")
            if metadata:
                if row[0] != row[0].strip() or row[0] in labels:
                    raise SnapshotWireError("invalid or duplicate ClassLabel")
                labels.add(row[0])
    except (UnicodeError, csv.Error) as exc:
        raise SnapshotWireError("invalid CSV encoding or syntax") from exc
    if not count:
        raise SnapshotWireError("empty CSV table")
    return count


def verify_wire_pair(payloads, *, expected_snapshot_id, expected_version_id):
    """Verify committed v1 bytes against independently supplied identity pins.

    No IO, no fallback, no approval or runtime selection. All payloads must
    already have been safely acquired by the caller; directory race checks
    and graph/metadata reconciliation belong to separate acceptance stages.
    """
    if not valid_id(expected_snapshot_id) or not valid_id(expected_version_id):
        raise SnapshotWireError("both expected identities are required")
    if type(payloads) is not dict:
        raise SnapshotWireError("expected an explicit three-file dictionary")
    files = dict(payloads)
    if set(files) != {TREE_NAME, CLASS_NAME, MANIFEST_NAME}:
        raise SnapshotWireError("unexpected snapshot file set")
    for name, limit in ((TREE_NAME, MAX_CSV_BYTES),
                        (CLASS_NAME, MAX_CSV_BYTES),
                        (MANIFEST_NAME, MAX_MANIFEST_BYTES)):
        raw = files[name]
        if type(raw) is not bytes or not 1 <= len(raw) <= limit:
            raise SnapshotWireError("invalid immutable payload or byte budget")

    try:
        record = json.loads(files[MANIFEST_NAME].decode("ascii"),
                            object_pairs_hook=unique_object,
                            parse_constant=reject_constant)
    except (UnicodeError, json.JSONDecodeError, RecursionError, ValueError) as exc:
        raise SnapshotWireError("invalid snapshot manifest") from exc
    if type(record) is not dict or set(record) != {"SnapshotId", "Snapshot"}:
        raise SnapshotWireError("invalid snapshot envelope")
    body = record["Snapshot"]
    if (type(body) is not dict or set(body) != BODY_KEYS
            or type(body["SchemaVersion"]) is not int
            or body["SchemaVersion"] != 1
            or body["Kind"] != "ATEI_IMMUTABLE_PAIRED_SNAPSHOT"
            or body["Source"] != "COMMITTED_JOURNAL_PAIR"
            or body["FrozenPerRun"] is not True
            or body["Approved"] is not False):
        raise SnapshotWireError("unsupported or uncommitted snapshot")
    if (type(body["Generation"]) is not int
            or not 0 <= body["Generation"] <= 10**12
            or not absolute_provenance(body["BaselineDirectory"])
            or not absolute_provenance(body["BackupPath"])
            or not all(valid_id(body[k]) for k in
                       ("VersionId", "CommittedStateId", "BackupOwnerMarkerId"))):
        raise SnapshotWireError("invalid committed provenance")
    entries = body["Files"]
    if type(entries) is not dict or set(entries) != {TREE_NAME, CLASS_NAME}:
        raise SnapshotWireError("invalid file metadata set")
    hashes = {}
    for name in (TREE_NAME, CLASS_NAME):
        entry = entries[name]
        raw = files[name]
        if (type(entry) is not dict or set(entry) != {"Sha256", "Bytes"}
                or type(entry["Bytes"]) is not int
                or entry["Bytes"] != len(raw) or not valid_id(entry["Sha256"])):
            raise SnapshotWireError("invalid file metadata")
        hashes[name] = digest(raw)
        if entry["Sha256"] != hashes[name]:
            raise SnapshotWireError("file digest mismatch")
    version_id = digest(("ATEI_PAIR_BACKUP_V1\n" + hashes[TREE_NAME]
                         + "\n" + hashes[CLASS_NAME]).encode("ascii"))
    if body["VersionId"] != version_id or expected_version_id != version_id:
        raise SnapshotWireError("pair version identity mismatch")
    snapshot_id = digest(canonical(body))
    if record["SnapshotId"] != snapshot_id or expected_snapshot_id != snapshot_id:
        raise SnapshotWireError("snapshot identity mismatch")
    if files[MANIFEST_NAME] != canonical(record):
        raise SnapshotWireError("noncanonical snapshot manifest")
    return VerifiedWirePair(
        snapshot_id, version_id, body["Generation"],
        files[TREE_NAME], files[CLASS_NAME],
        parse_rows(files[TREE_NAME], TREE_HEADERS, metadata=False),
        parse_rows(files[CLASS_NAME], CLASS_HEADERS, metadata=True),
    )
