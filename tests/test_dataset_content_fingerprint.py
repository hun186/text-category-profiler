import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import struct
import subprocess
import sys
import traceback
import tempfile
import unittest
from unittest.mock import patch

from BertScript.dataset_content_fingerprint import (
    ALGORITHM, fingerprint_rows, fingerprint_dataset_copy, compare_dataset_copies, main,
)


class DatasetContentFingerprintTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def db(self, name, rows, *, split="train", offset=0, encoding="UTF-8"):
        root = self.root / name
        root.mkdir()
        with contextlib.closing(sqlite3.connect(root / (split + ".sql3"))) as db:
            with db:
                db.execute("PRAGMA encoding='" + encoding + "'")
                db.execute("CREATE TABLE sampleSrc (OutLabel TEXT, text TEXT)")
                db.executemany("INSERT INTO sampleSrc(rowid,OutLabel,text) VALUES (?,?,?)",
                    [(i + offset + 1, label, text) for i, (label, text) in enumerate(rows)])
        return root

    def test_known_digest_single_pass_and_utf8_framing(self):
        rows = [("A", "bc"), ("漢", "字\x00"), ("A", "")]
        expected = hashlib.sha256(b"TCP:ordered-label-text:utf8:v1\x00")
        for row in rows:
            for field in row:
                encoded = field.encode("utf-8")
                expected.update(struct.pack(">Q", len(encoded)) + encoded)
        class Once:
            consumed = False
            def __iter__(self):
                if self.consumed:
                    raise AssertionError("second traversal")
                self.consumed = True
                yield from rows
        self.assertEqual(fingerprint_rows(Once()),
            {"algorithm": ALGORITHM, "rows": 3, "sha256": expected.hexdigest()})
        self.assertNotEqual(fingerprint_rows([("a","bc")]), fingerprint_rows([("ab","c")]))
        self.assertNotEqual(fingerprint_rows(rows), fingerprint_rows(rows[::-1]))
        self.assertNotEqual(fingerprint_rows(rows), fingerprint_rows(rows + [rows[0]]))

    def test_same_counts_text_replacement_and_order_mismatch(self):
        a = self.db("a", [("A","first"),("A","second")])
        b = self.db("b", [("A","first"),("A","changed")])
        c = self.db("c", [("A","second"),("A","first")])
        for candidate in (b,c):
            result = compare_dataset_copies(a, candidate, split="train")
            self.assertEqual(result["status"], "ORDERED_CONTENT_MISMATCH")
            self.assertEqual(result["reference"]["rows"], result["candidate"]["rows"])
            self.assertFalse(result["authenticated_lineage_verified"])
            self.assertNotIn("changed", json.dumps(result))

    def test_logical_copy_independent_of_rowid_gaps_encoding_and_bytes(self):
        rows = [("A","first"),("漢","字\x00"),("A","first")]
        a = self.db("a", rows, offset=10)
        b = self.db("b", rows, offset=300, encoding="UTF-16le")
        before = {p:p.read_bytes() for p in (a/"train.sql3", b/"train.sql3")}
        result = compare_dataset_copies(a,b,split="train")
        self.assertEqual(result["status"], "ORDERED_CONTENT_MATCH")
        self.assertEqual(result["reference"]["sha256"], fingerprint_rows(rows)["sha256"])
        self.assertNotEqual(*before.values())
        self.assertEqual(before, {p:p.read_bytes() for p in before})
        self.assertFalse(result["model_consumption_verified"])

    def test_empty_and_bad_rows_fail_closed(self):
        root = self.db("empty", [], split="dev")
        self.assertEqual(fingerprint_dataset_copy(root,split="dev")["rows"], 0)
        for row in (("", "x"), (" A ", "x"), ("A",None), ("A",b"bytes"), ("A","\ud800")):
            with self.subTest(row=repr(row)), self.assertRaises(ValueError):
                fingerprint_rows([row])
        with patch("BertScript.dataset_content_fingerprint.MAX_TEXT_BYTES", 4):
            with self.assertRaises(ValueError):
                fingerprint_rows([("A","漢漢")])
            big = self.db("big", [("A","x"*9)])
            with self.assertRaises(ValueError):
                fingerprint_dataset_copy(big,split="train")

    def test_sidecar_hardlink_and_schema_refused(self):
        root = self.db("a", [("A","text")])
        sidecar = root/"train.sql3-wal"
        sidecar.touch()
        with self.assertRaises(ValueError):
            fingerprint_dataset_copy(root,split="train")
        sidecar.unlink()
        link = root/"alias"
        try:
            os.link(root/"train.sql3", link)
        except OSError:
            pass
        else:
            with self.assertRaises(ValueError):
                fingerprint_dataset_copy(root,split="train")
            link.unlink()
        shadow = self.root/"shadow"
        shadow.mkdir()
        with contextlib.closing(sqlite3.connect(shadow/"train.sql3")) as db:
            with db:
                db.execute("CREATE TABLE sampleSrc (rowid INT, OutLabel TEXT, text TEXT)")
        with self.assertRaises(ValueError):
            fingerprint_dataset_copy(shadow,split="train")

    def test_cli_reports_mismatch_and_no_raw_text(self):
        a = self.db("a",[("A","PRIVATE_INPUT_A")])
        b = self.db("b",[("A","PRIVATE_INPUT_B")])
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = main(["--directory",str(b),"--split","train","--reference-directory",str(a)])
        self.assertEqual(code,1)
        self.assertEqual(json.loads(out.getvalue())["status"],"ORDERED_CONTENT_MISMATCH")
        self.assertNotIn("PRIVATE_INPUT",out.getvalue())
        self.assertNotIn(str(self.root),out.getvalue())

    def test_malformed_sqlite_text_has_no_payload_in_cli_or_public_traceback(self):
        bad = self.db("private_directory", [("A", "ok")])
        with contextlib.closing(sqlite3.connect(bad / "train.sql3")) as db:
            with db:
                db.execute("UPDATE sampleSrc SET text=CAST(? AS TEXT)",
                           (b"PRIVATE_PAYLOAD" + bytes([255]),))
                self.assertEqual(db.execute("SELECT hex(CAST(text AS BLOB)) FROM sampleSrc").fetchone()[0],
                                 "505249564154455F5041594C4F4144FF")
        try:
            fingerprint_dataset_copy(bad, split="train")
        except ValueError:
            trace = traceback.format_exc()
            self.assertNotIn("PRIVATE_PAYLOAD", trace)
            self.assertIn("offline fingerprint copy unreadable", trace)
        else:
            self.fail("malformed UTF-8 accepted")
        good = self.db("good", [("A", "ok")])
        for args in ([ "--directory", str(bad), "--split", "train"],
                     ["--directory", str(good), "--split", "train", "--reference-directory", str(bad)],
                     ["--directory", str(self.root / "private_missing"), "--split", "train"]):
            with self.subTest(args=args):
                completed = subprocess.run(
                    [sys.executable, "-m", "BertScript.dataset_content_fingerprint", *args],
                    capture_output=True, text=True, check=False,
                    cwd=Path(__file__).resolve().parents[1])
                self.assertEqual(completed.returncode, 2)
                self.assertEqual(completed.stdout, "")
                self.assertEqual(completed.stderr.strip(),
                    "ERROR: offline dataset fingerprint validation failed")
                self.assertNotIn("PRIVATE_PAYLOAD", completed.stderr)
                self.assertNotIn(str(self.root), completed.stderr)

    def test_cli_masks_underlying_error_text_and_no_partial_json(self):
        with patch("BertScript.dataset_content_fingerprint.fingerprint_dataset_copy",
                   side_effect=sqlite3.OperationalError("PRIVATE_PAYLOAD")):
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                code = main(["--directory", "private_directory", "--split", "train"])
        self.assertEqual(code, 2)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(err.getvalue().strip(),
                         "ERROR: offline dataset fingerprint validation failed")

    def test_streaming_many_rows_deterministic_without_materialization(self):
        result = fingerprint_rows(("A", str(i)) for i in range(100_000))
        self.assertEqual(result["rows"],100_000)
        self.assertEqual(result, fingerprint_rows(("A", str(i)) for i in range(100_000)))
