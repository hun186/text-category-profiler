"""Isolated ATEI-004 directory acquisition preview, not runtime integration.

Read an explicitly selected, already exported, cooperative local directory.
Detect ordinary concurrent changes; this is not a sandbox against a hostile
filesystem or same-account writer. No writes, no provenance path traversal,
no network requests and no fallback. Do not connect to production callers
until separate acceptance.
"""
import os
from pathlib import Path
import stat

from scripts import bl002_snapshot_wire_preview as wire


class SnapshotDirectoryError(ValueError):
    pass


def _plain(info, *, directory):
    if (getattr(info, "st_file_attributes", 0) & 0x400
            or not (stat.S_ISDIR(info.st_mode) if directory
                    else stat.S_ISREG(info.st_mode))):
        raise SnapshotDirectoryError("unsafe directory or file type")
    if not directory and info.st_nlink != 1:
        raise SnapshotDirectoryError("expected a single-link regular file")
    if not info.st_ino:
        raise SnapshotDirectoryError("filesystem lacks usable file identity")


def _identity(info):
    return info.st_dev, info.st_ino


def _stamp(info):
    return (_identity(info), info.st_mode, info.st_nlink, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def _directory_chain(root):
    # Do not resolve symlinks or collapse parent traversal before checking.
    chain = []
    for path in (*reversed(root.parents), root):
        info = path.lstat()
        _plain(info, directory=True)
        chain.append(_identity(info))
    return tuple(chain)


def _inventory(root, limits):
    # Bounded enumeration: stop at the first extra entry.
    names = set()
    with os.scandir(root) as entries:
        for entry in entries:
            if entry.name not in limits or entry.name in names:
                raise SnapshotDirectoryError("unexpected snapshot directory contents")
            names.add(entry.name)
    if names != set(limits):
        raise SnapshotDirectoryError("missing snapshot directory entry")
    stamps = {}
    for name, limit in limits.items():
        info = (root / name).lstat()
        _plain(info, directory=False)
        if not 1 <= info.st_size <= limit:
            raise SnapshotDirectoryError("snapshot file exceeds size bounds")
        stamps[name] = _stamp(info)
    if len({value[0] for value in stamps.values()}) != len(limits):
        raise SnapshotDirectoryError("snapshot file identities overlap")
    return stamps


def _read_one(path, limit, expected_stamp):
    before = path.lstat()
    _plain(before, directory=False)
    if _stamp(before) != expected_stamp:
        raise SnapshotDirectoryError("snapshot entry changed before read")
    flags = (os.O_RDONLY | getattr(os, "O_BINARY", 0)
             | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    fd = os.open(path, flags)
    try:
        opened = os.fstat(fd)
        _plain(opened, directory=False)
        if _stamp(opened) != expected_stamp:
            raise SnapshotDirectoryError("snapshot entry changed while opening")
        chunks, remaining = [], limit + 1
        while remaining:
            chunk = os.read(fd, min(remaining, 65536))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        raw = b"".join(chunks)
        after = os.fstat(fd)
        _plain(after, directory=False)
        if (not 1 <= len(raw) <= limit or len(raw) != before.st_size
                or _stamp(after) != expected_stamp):
            raise SnapshotDirectoryError("snapshot entry changed during read")
    finally:
        os.close(fd)
    named = path.lstat()
    _plain(named, directory=False)
    if _stamp(named) != expected_stamp:
        raise SnapshotDirectoryError("snapshot entry changed after read")
    return raw


def read_snapshot_preview(directory, *, expected_snapshot_id, expected_version_id):
    """Return pinned immutable bytes from an explicit cooperative local export.

    Never follows manifest provenance strings. Requires both trusted pins
    before opening the directory. Detects ordinary replacement or mutation,
    but not all hostile ancestor races; use only an isolated, trusted root.
    Neither graph reconciliation nor approval follows from this result.
    """
    if not wire.valid_id(expected_snapshot_id) or not wire.valid_id(expected_version_id):
        raise SnapshotDirectoryError("both expected identities are required")
    root = Path(directory)
    if (not root.is_absolute() or ".." in root.parts or root == Path(root.anchor)
            or root.drive.startswith("\\\\")):
        raise SnapshotDirectoryError("explicit absolute local snapshot directory required")
    limits = {wire.MANIFEST_NAME: wire.MAX_MANIFEST_BYTES,
              wire.TREE_NAME: wire.MAX_CSV_BYTES,
              wire.CLASS_NAME: wire.MAX_CSV_BYTES}
    try:
        chain = _directory_chain(root)
        initial = _inventory(root, limits)

        def checkpoint():
            if _directory_chain(root) != chain or _inventory(root, limits) != initial:
                raise SnapshotDirectoryError("snapshot directory changed during acquisition")

        first = {}
        for name, limit in limits.items():
            checkpoint()
            first[name] = _read_one(root / name, limit, initial[name])
        for name, limit in limits.items():
            checkpoint()
            if _read_one(root / name, limit, initial[name]) != first[name]:
                raise SnapshotDirectoryError("snapshot payload changed between reads")
        checkpoint()
    except OSError as exc:
        raise SnapshotDirectoryError("snapshot directory unavailable or changed") from exc
    return wire.verify_wire_pair(first, expected_snapshot_id=expected_snapshot_id,
                                 expected_version_id=expected_version_id)
