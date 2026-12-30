import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from DatasetConverter.near_document_overlap import LIMITS, audit_near_documents


class NearDocumentOverlapTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.manifest = Path(temp.name) / "documents.jsonl"

    def write(self, rows):
        self.manifest.write_text("".join(
            json.dumps({"id": name, "split": split, "text": text}, ensure_ascii=False) + "\n"
            for name, split, text in rows), encoding="utf-8")

    def test_cli_chinese_repost_partial_and_unrelated_documents(self):
        text = "臺灣植物調查報告記載潮濕森林內的原生樹種和山區溪流"
        rows = [
            ("original", "train", text),
            ("repost", "test", "臺灣植物調查報告記載潮濕山林內的原生樹種和山區溪流"),
            ("quote", "dev", "潮濕森林內的原生樹種"),
            ("long", "test", "舊資料前言與觀察方法詳見下文：" + text + "。附註收錄十個研究地點並附參考資料"),
            ("unrelated", "dev", "一般運動員在比賽當天使用了新的跑鞋造型"),
            ("short", "test", "太短"),
            ("same_split", "train", text),
        ]
        self.write(rows)
        run = subprocess.run([sys.executable, "-m", "DatasetConverter.near_document_overlap",
                              "--manifest", str(self.manifest)], check=True, capture_output=True, timeout=20)
        report = json.loads(run.stdout)
        pairs = {(item["first_id"], item["second_id"]): item for item in report["candidates"]}
        self.assertIn(("original", "repost"), pairs)
        self.assertEqual(pairs["long", "quote"]["shorter_containment"], 1)
        self.assertNotIn(("original", "same_split"), pairs)
        self.assertFalse(any("unrelated" in pair for pair in pairs))
        self.assertEqual(report["documents_with_fewer_than_three_trigrams"], 1)
        self.assertNotIn(text, run.stdout.decode("utf-8"))
        self.write(reversed(rows))
        self.assertEqual(audit_near_documents(self.manifest), report)

    def test_invalid_manifest_and_budget_fail_or_disclose(self):
        self.write([("a", "train", "first"), ("a", "dev", "second")])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            audit_near_documents(self.manifest)
        self.write([("a", "train", "common"), ("b", "test", "common"), ("c", "dev", "common")])
        with patch.dict(LIMITS, {"scored_pairs": 1}):
            self.assertTrue(audit_near_documents(self.manifest)["work_limit_reached"])
        with patch.dict(LIMITS, {"anchor_postings": 1}):
            result = audit_near_documents(self.manifest)
            self.assertGreater(result["common_anchors_skipped"], 0)
            self.assertEqual(result["scored_pairs"], 0)
        with patch.dict(LIMITS, {"documents": 1}):
            with self.assertRaisesRegex(ValueError, "document limit"):
                audit_near_documents(self.manifest)
