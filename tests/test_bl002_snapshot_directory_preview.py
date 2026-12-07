"""Synthetic local directory acquisition checks, no production snapshots."""
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import stat

from scripts import bl002_snapshot_directory_preview as reader
from scripts import bl002_snapshot_wire_preview as wire
from tests.test_bl002_snapshot_wire_preview import fixture


class SnapshotDirectoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "snapshot"
        self.root.mkdir()
        self.files, self.sid, self.vid = fixture()
        for name, raw in self.files.items():
            (self.root / name).write_bytes(raw)

    def read(self, root=None):
        return reader.read_snapshot_preview(self.root if root is None else root,
                                            expected_snapshot_id=self.sid,
                                            expected_version_id=self.vid)

    def test_valid_pair_returns_immutable_bytes_without_writes(self):
        before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns)
                  for p in self.root.iterdir()}
        result = self.read()
        self.assertEqual(result.tree_bytes, self.files[wire.TREE_NAME])
        self.assertEqual(result.class_bytes, self.files[wire.CLASS_NAME])
        self.assertEqual(before, {p.name: (p.read_bytes(), p.stat().st_mtime_ns)
                                  for p in self.root.iterdir()})

    def test_invalid_pins_before_directory_io(self):
        with patch.object(reader, "_directory_chain", side_effect=AssertionError("IO")):
            with self.assertRaises(reader.SnapshotDirectoryError):
                reader.read_snapshot_preview(self.root, expected_snapshot_id="",
                                             expected_version_id=self.vid)

    def test_relative_parent_and_missing_paths_rejected(self):
        for path in (Path("snapshot"), self.base / "x" / ".." / "snapshot",
                     self.base / "missing"):
            with self.subTest(path=path), self.assertRaises(reader.SnapshotDirectoryError):
                self.read(path)

    def test_extra_missing_and_directory_member_rejected(self):
        extra = self.root / "extra.txt"
        extra.write_bytes(b"x")
        with self.assertRaises(reader.SnapshotDirectoryError):
            self.read()
        extra.unlink()
        target = self.root / wire.CLASS_NAME
        target.unlink()
        with self.assertRaises(reader.SnapshotDirectoryError):
            self.read()
        target.mkdir()
        with self.assertRaises(reader.SnapshotDirectoryError):
            self.read()

    def test_real_hardlink_member_rejected(self):
        target = self.root / wire.CLASS_NAME
        os.link(target, self.base / "other.csv")
        with self.assertRaises(reader.SnapshotDirectoryError):
            self.read()

    def test_reparse_and_symlink_types_rejected(self):
        for info, directory in (
            (SimpleNamespace(st_mode=stat.S_IFREG, st_file_attributes=0x400), False),
            (SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=0x400), True),
            (SimpleNamespace(st_mode=stat.S_IFLNK), False),
            (SimpleNamespace(st_mode=stat.S_IFLNK), True),
        ):
            with self.subTest(info=info), self.assertRaises(reader.SnapshotDirectoryError):
                reader._plain(info, directory=directory)

    def test_real_symlink_ancestor_and_member_when_supported(self):
        alias = self.base / "alias"
        try:
            alias.symlink_to(self.root, target_is_directory=True)
        except OSError:
            self.skipTest("host does not permit creating symbolic links")
        with self.assertRaises(reader.SnapshotDirectoryError):
            self.read(alias)
        target = self.root / wire.CLASS_NAME
        outside = self.base / "outside.csv"
        target.rename(outside)
        target.symlink_to(outside)
        with self.assertRaises(reader.SnapshotDirectoryError):
            self.read()

    def test_oversized_member_rejected_before_open(self):
        with patch.object(wire, "MAX_CSV_BYTES", 1), patch.object(
                reader, "_read_one", side_effect=AssertionError("read")):
            with self.assertRaises(reader.SnapshotDirectoryError):
                self.read()

    def test_mid_read_mutation_rejected(self):
        original = reader._read_one
        target = self.root / wire.CLASS_NAME
        def mutate(path, limit, stamp):
            raw = original(path, limit, stamp)
            if path.name == wire.MANIFEST_NAME:
                target.write_bytes(target.read_bytes() + b"x")
            return raw
        with patch.object(reader, "_read_one", side_effect=mutate):
            with self.assertRaises(reader.SnapshotDirectoryError):
                self.read()

    def test_repeat_read_disagreement_rejected(self):
        original = reader._read_one
        seen = set()
        def disagree(path, limit, stamp):
            raw = original(path, limit, stamp)
            if path in seen:
                return raw + b"x"
            seen.add(path)
            return raw
        with patch.object(reader, "_read_one", side_effect=disagree):
            with self.assertRaises(reader.SnapshotDirectoryError):
                self.read()

    def test_stable_but_tampered_payload_fails_wire_check(self):
        (self.root / wire.CLASS_NAME).write_bytes(self.files[wire.CLASS_NAME] + b"x")
        with self.assertRaises(wire.SnapshotWireError):
            self.read()


if __name__ == "__main__":
    unittest.main()
