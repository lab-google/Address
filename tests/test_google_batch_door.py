"""Regression tests for verbatim Google results and encrypted candidates."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"google-batch"))
import google_address as g

class GoogleDoorTests(unittest.TestCase):
    def test_raw_query_and_unmodified_candidates(self):
        from urllib.parse import urlparse,parse_qs
        q="臺北市中正區示例路94巷五弄三號四F之一"
        candidates=[("100台北市中正區示例路94巷5弄5號",25.0,121.0),("100台北市中正區示例路94巷5弄3號",25.01,121.01)]
        for results in (candidates,candidates[:1],[]):
            with patch.object(g,"urlopen") as req, patch.object(g,"parse",return_value=results):
                req.return_value.__enter__.return_value.geturl.return_value="https://www.google.com/search"
                req.return_value.__enter__.return_value.read.return_value=b"[]"
                row,status,returned=g.lookup(q)
                requested=parse_qs(urlparse(req.call_args.args[0].full_url).query)["q"][0]
                self.assertEqual(requested,q)
                self.assertEqual(returned,results)
                self.assertEqual(row,[q,*results[0]] if results else [q,None,None,None])
                self.assertEqual(status,"matched" if results else "not_found")

    def test_worker_events_and_merge(self):
        import os
        import tempfile
        import json
        import git_runner as runner
        address="臺北市中正區示例路94巷五弄三號四F之一"
        key=bytes(range(32))
        job="aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
        row=[address,"臺北市中正區示例路94巷5弄3號",25.0,121.0]
        candidates=[(row[1],25.0,121.0),("Another Google candidate",25.01,121.01)]
        old=os.getcwd()
        with tempfile.TemporaryDirectory() as folder:
            try:
                os.chdir(folder)
                with patch.object(runner,"load",return_value=(job,key,[address])), patch.object(runner,"lookup",return_value=(row,"matched",candidates)), patch.dict(os.environ,{"WORKERS":"1","SHARD":"0","START":"0","END":"1"}):
                    runner.query()
                    raw=Path("shard.json").read_text()
                    self.assertNotIn(address,raw)
                    packet=runner.open_seal(key,job,json.loads(raw))
                    self.assertEqual(packet["events"][-1]["outcomes"],{"matched":1})
                    self.assertEqual(packet["events"][-1]["processed"],1)
                    self.assertEqual(packet["results"][0]["candidates"],[list(c) for c in candidates])
                    Path("shards").mkdir()
                    Path("shard.json").rename("shards/shard.json")
                    runner.merge()
                    result=runner.open_seal(key,job,json.loads(Path("merged.json").read_text()))
                    self.assertEqual(result["rows"],[row])
                    self.assertEqual(result["worker_logs"][0]["events"],packet["events"])
                    self.assertEqual(result["diagnostics"][0]["status"],"matched")
                    self.assertEqual(result["matched"],1)
                    self.assertEqual(result["diagnostics"][0]["candidates"],[list(c) for c in candidates])
            finally:
                os.chdir(old)

if __name__=="__main__":
    unittest.main()
