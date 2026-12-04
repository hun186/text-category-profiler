"""Synthetic-only wire contract tests, no Collector runtime or real CSVs."""
import hashlib
import json
import unittest
from dataclasses import FrozenInstanceError
from unittest.mock import patch

from scripts import bl002_snapshot_wire_preview as wire


def fixture(tree=None, meta=None, **changes):
    if tree is None:
        tree = ("#母類別,子類別,日期,關係,備註\r\n"
                "Root,Child,,contains,\r\n").encode("utf-8-sig")
    if meta is None:
        meta = ("ClassLabel,CT,Explanation,Notes\r\n"
                "Child,子,,\r\n").encode("utf-8-sig")
    def sha(data):
        return hashlib.sha256(data).hexdigest()
    def canonical(value):
        return json.dumps(value, ensure_ascii=True, sort_keys=True,
                          separators=(",", ":"), allow_nan=False).encode("ascii")
    t, c = sha(tree), sha(meta)
    version = sha(("ATEI_PAIR_BACKUP_V1\n" + t + "\n" + c).encode("ascii"))
    body = {
        "SchemaVersion": 1, "Kind": "ATEI_IMMUTABLE_PAIRED_SNAPSHOT",
        "Source": "COMMITTED_JOURNAL_PAIR", "BaselineDirectory": "/producer/base",
        "Generation": 4, "CommittedStateId": "1" * 64,
        "BackupOwnerMarkerId": "2" * 64, "BackupPath": "/producer/backup/pair.zip",
        "VersionId": version, "FrozenPerRun": True, "Approved": False,
        "Files": {"2-1.TopicTree_old.csv": {"Sha256": t, "Bytes": len(tree)},
                  "2-2.ClassTable_old.csv": {"Sha256": c, "Bytes": len(meta)}},
    }
    body.update(changes)
    sid = sha(canonical(body))
    return ({"2-1.TopicTree_old.csv": tree, "2-2.ClassTable_old.csv": meta,
             "snapshot-manifest.json": canonical({"SnapshotId": sid, "Snapshot": body})},
            sid, version)


def verify(bundle):
    files, sid, vid = bundle
    return wire.verify_wire_pair(files, expected_snapshot_id=sid, expected_version_id=vid)


class SnapshotWireTests(unittest.TestCase):
    def test_valid_committed_bytes_and_frozen_result(self):
        bundle = fixture()
        result = verify(bundle)
        self.assertEqual((result.tree_rows, result.class_rows, result.generation), (1, 1, 4))
        self.assertEqual(result.tree_bytes, bundle[0][wire.TREE_NAME])
        self.assertEqual(result.class_bytes, bundle[0][wire.CLASS_NAME])
        with self.assertRaises(FrozenInstanceError):
            result.generation = 5

    def test_cross_os_provenance_is_not_read(self):
        for baseline, backup in [(r"C:\remote\base", r"C:\remote\backup.zip"),
                                 (r"\\server\share\base", r"\\server\share\backup.zip")]:
            with self.subTest(baseline=baseline), patch("builtins.open",
                    side_effect=AssertionError("no filesystem IO")):
                self.assertEqual(verify(fixture(BaselineDirectory=baseline,
                                                BackupPath=backup)).generation, 4)

    def test_requires_independent_both_pins(self):
        files, sid, vid = fixture()
        for s, v in [(None, vid), (sid, None), ("0" * 64, vid), (sid, "0" * 64)]:
            with self.subTest(s=s, v=v), self.assertRaises(wire.SnapshotWireError):
                wire.verify_wire_pair(files, expected_snapshot_id=s, expected_version_id=v)

    def test_uncommitted_and_false_claims_rejected(self):
        for change in ({"Source": "UNINITIALIZED_COMPATIBILITY_FALLBACK", "Generation": None,
                        "CommittedStateId": None, "BackupOwnerMarkerId": None, "BackupPath": None},
                       {"Approved": True}, {"FrozenPerRun": False},
                       {"Generation": True}, {"Generation": -1},
                       {"SchemaVersion": True}, {"SchemaVersion": 2},
                       {"BaselineDirectory": "relative/path"},
                       {"BackupPath": "C:relative"}, {"CommittedStateId": "not-an-id"}):
            with self.subTest(change=change), self.assertRaises(wire.SnapshotWireError):
                verify(fixture(**change))

    def test_extra_missing_mutable_and_tampered_payloads(self):
        for change in ("extra", "missing", "mutable", "tamper", "swap"):
            files, sid, vid = fixture()
            if change == "extra":
                files["extra.txt"] = b"x"
            elif change == "missing":
                del files[wire.CLASS_NAME]
            elif change == "mutable":
                files[wire.CLASS_NAME] = bytearray(files[wire.CLASS_NAME])
            elif change == "tamper":
                files[wire.CLASS_NAME] += b"x"
            else:
                files[wire.TREE_NAME], files[wire.CLASS_NAME] = (
                    files[wire.CLASS_NAME], files[wire.TREE_NAME])
            with self.subTest(change=change), self.assertRaises(wire.SnapshotWireError):
                verify((files, sid, vid))

    def test_manifest_duplicate_noncanonical_and_nan(self):
        for mutate in (lambda raw: b" " + raw,
                       lambda raw: raw.replace(b'"Generation":4', b'"Generation":4,"Generation":4'),
                       lambda raw: raw.replace(b'"Generation":4', b'"Generation":NaN')):
            files, sid, vid = fixture()
            files[wire.MANIFEST_NAME] = mutate(files[wire.MANIFEST_NAME])
            with self.assertRaises(wire.SnapshotWireError):
                verify((files, sid, vid))

    def test_rehashed_invalid_csv_is_not_accepted(self):
        prefix = b"ClassLabel,CT,Explanation,Notes\n"
        for meta in (prefix, prefix + b"Child,CT,,\nChild,CT,,\n",
                     prefix + b" Child,CT,,\n", prefix + b"Child, ,,\n",
                     prefix + b"Child,CT,\x00,\n", prefix + b"Child,CT,\n",
                     b"other,CT,Explanation,Notes\nChild,CT,,\n",
                     prefix + b"Child,\xff,,\n"):
            with self.subTest(meta=meta), self.assertRaises(wire.SnapshotWireError):
                verify(fixture(meta=meta))

    def test_rehashed_invalid_tree_rejected(self):
        header = "#母類別,子類別,日期,關係,備註\n".encode()
        for tree in (header, header + b",Child,,contains,\n",
                     header + b"Root,Child,,contains\n"):
            with self.subTest(tree=tree), self.assertRaises(wire.SnapshotWireError):
                verify(fixture(tree=tree))

    def test_bounded_bytes_rows_and_exact_numeric_type(self):
        with patch.object(wire, "MAX_MANIFEST_BYTES", 10):
            with self.assertRaises(wire.SnapshotWireError):
                verify(fixture())
        with patch.object(wire, "MAX_CSV_BYTES", 10):
            with self.assertRaises(wire.SnapshotWireError):
                verify(fixture())
        with patch.object(wire, "MAX_ROWS", 0):
            with self.assertRaises(wire.SnapshotWireError):
                verify(fixture())
        files, _, _ = fixture()
        body = json.loads(files[wire.MANIFEST_NAME])["Snapshot"]
        body["Files"][wire.CLASS_NAME]["Bytes"] = True
        with self.assertRaises(wire.SnapshotWireError):
            verify(fixture(Files=body["Files"]))

    def test_wire_verification_not_lineage_or_graph_approval(self):
        # Historical graph/metadata asymmetry is preserved rather than silently fixed.
        result = verify(fixture())
        self.assertEqual(result.tree_rows, 1)
        self.assertFalse(hasattr(result, "approved"))
        self.assertFalse(hasattr(result, "common_base_id"))


if __name__ == "__main__":
    unittest.main()
