"""Offline tests for summarize-digest.py: account errors and catch-up dates (stdlib only)."""
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).parent))
spec = importlib.util.spec_from_file_location(
    "summarize_digest", Path(__file__).with_name("summarize-digest.py")
)
summ = importlib.util.module_from_spec(spec)
spec.loader.exec_module(summ)


def http_error(code):
    return HTTPError("https://api.deepseek.com", code, "x", {}, io.BytesIO(b'{"error":"Insufficient Balance"}'))


class AccountErrorTests(unittest.TestCase):
    def setUp(self):
        summ._account_error.clear()
        summ._account_detail.clear()
        patch.object(summ, "warn").start()
        patch.object(summ.time, "sleep").start()
        self.addCleanup(patch.stopall)
        self.addCleanup(summ._account_error.clear)
        self.addCleanup(summ._account_detail.clear)

    def test_insufficient_balance_stops_every_later_call(self):
        with patch.object(summ.urllib.request, "urlopen", side_effect=http_error(402)) as urlopen:
            self.assertIsNone(summ.call_deepseek("k", {"id": "1"}, ""))
            self.assertIsNone(summ.call_deepseek("k", {"id": "2"}, ""))
            summ.route_embodied("k", [{"id": "3"}])
        self.assertEqual(urlopen.call_count, 1)  # 不重试,后面的论文也不再调用
        self.assertTrue(summ._account_error.is_set())
        self.assertIn("402", summ._account_detail[0])

    def test_ordinary_errors_still_retry_per_paper(self):
        with patch.object(summ.urllib.request, "urlopen", side_effect=http_error(503)) as urlopen:
            self.assertIsNone(summ.call_deepseek("k", {"id": "1"}, ""))
        self.assertEqual(urlopen.call_count, summ.RETRIES + 1)
        self.assertFalse(summ._account_error.is_set())

    def test_main_keeps_data_and_exits_with_account_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            digest = {"date": "2026-12-01", "hf": [{"id": "h", "title": "H"}], "arxiv": [], "candidates": []}
            path = Path(tmp) / "2026-12-01.json"
            path.write_text(json.dumps(digest))
            argv = ["summarize-digest.py", "2026-12-01", "--output-dir", tmp]
            with patch.object(sys, "argv", argv), patch.object(summ, "load_env_key", return_value="k"), patch.object(
                summ.urllib.request, "urlopen", side_effect=http_error(402)
            ), self.assertRaises(SystemExit) as exit_:
                summ.main()
            self.assertEqual(exit_.exception.code, summ.ACCOUNT_EXIT)
            self.assertEqual(json.loads(path.read_text())["hf"][0]["id"], "h")


class UnfinishedDatesTests(unittest.TestCase):
    def test_lists_recent_days_with_unjudged_or_unsummarized_papers(self):
        done = {"titleZh": "标题", "summaryZh": "导读", "score": 7}
        digests = {
            "2026-11-28": {"hf": [done], "arxiv": [done], "candidates": []},  # 完成
            "2026-11-29": {"hf": [done], "arxiv": [done], "candidates": [{"id": "c"}]},  # 有待判候选
            "2026-11-30": {"hf": [{"id": "h"}], "arxiv": []},  # HF 没导读
            "2026-12-01": {"hf": [], "arxiv": [{**done, "score": None}]},  # 没分数
            "2026-11-10": {"hf": [{"id": "old"}]},  # 超出窗口
        }
        with tempfile.TemporaryDirectory() as tmp:
            for day, digest in digests.items():
                (Path(tmp) / f"{day}.json").write_text(json.dumps(digest))
            (Path(tmp) / "index.json").write_text("{}")
            result = summ.unfinished_dates(tmp, 14, today=date(2026, 12, 3))
        self.assertEqual(result, ["2026-11-29", "2026-11-30", "2026-12-01"])


if __name__ == "__main__":
    unittest.main()
