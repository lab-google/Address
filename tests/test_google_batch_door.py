"""Regression tests for explicit Taiwanese door components; synthetic/public fixtures only."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"google-batch"))
import google_address as g

class GoogleDoorTests(unittest.TestCase):
    def test_components(self):
        self.assertEqual(g.taiwan_components("臺北市中正區忠孝西路一段四十九號四F之一"),
                         ("臺北市中正區忠孝西路1段49號","4樓之1"))
        self.assertEqual(g.taiwan_components("臺北市中正區示例路94巷五弄三號四F之一"),
                         ("臺北市中正區示例路94巷5弄3號","4樓之1"))
        self.assertEqual(g.taiwan_components("臺北市中正區三民路12號"),("臺北市中正區三民路12號",""))
        self.assertEqual(g.taiwan_components("New York 5F"),("New York 5F",""))
    def test_strict_door(self):
        q="臺北市中正區示例路94巷五弄三號"
        ok=("100台北市中正區示例路94巷5弄3號",25.0,121.0)
        wrong=("100台北市中正區示例路94巷5弄5號",25.0,121.0)
        self.assertEqual(g.choose(q,[ok,wrong]),(ok,"matched"))
        self.assertEqual(g.choose(q,[wrong]),(None,"review"))
        self.assertEqual(g.choose(q,[ok,(ok[0],25.01,121.0)]),(None,"ambiguous"))
    def test_floor_preserved_only_after_building_match(self):
        q="臺北市中正區示例路94巷五弄三號四F之一"
        with patch.object(g,"urlopen") as req, patch.object(g,"parse",return_value=[("100台北市中正區示例路94巷5弄3號",25.0,121.0)]):
            req.return_value.__enter__.return_value.geturl.return_value="https://www.google.com/search"
            req.return_value.__enter__.return_value.read.return_value=b"[]"
            row,status,_=g.lookup(q)
            self.assertEqual(status,"matched")
            self.assertTrue(row[1].endswith("3號4樓之1"))
            self.assertEqual(row[2:],[25.0,121.0])
            from urllib.parse import urlparse,parse_qs
            requested=parse_qs(urlparse(req.call_args.args[0].full_url).query)["q"][0]
            self.assertEqual(requested,"臺北市中正區示例路94巷5弄3號")
        with patch.object(g,"urlopen") as req, patch.object(g,"parse",return_value=[("100台北市中正區示例路94巷5弄5號",25.0,121.0)]):
            req.return_value.__enter__.return_value.geturl.return_value="https://www.google.com/search"
            req.return_value.__enter__.return_value.read.return_value=b"[]"
            row,status,_=g.lookup(q)
            self.assertEqual(status,"review")
            self.assertEqual(row[1:],[None,None,None])

    def test_worker_events_and_merge(self):
        import os
        import tempfile
        import json
        import git_runner as runner
        address="臺北市中正區示例路94巷五弄三號四F之一"
        key=bytes(range(32))
        job="aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
        row=[address,"臺北市中正區示例路94巷5弄3號4樓之1",25.0,121.0]
        old=os.getcwd()
        with tempfile.TemporaryDirectory() as folder:
            try:
                os.chdir(folder)
                with patch.object(runner,"load",return_value=(job,key,[address])), patch.object(runner,"lookup",return_value=(row,"matched",[(row[1],25.0,121.0)])), patch.dict(os.environ,{"WORKERS":"1","SHARD":"0","START":"0","END":"1"}):
                    runner.query()
                    raw=Path("shard.json").read_text()
                    self.assertNotIn(address,raw)
                    packet=runner.open_seal(key,job,json.loads(raw))
                    self.assertEqual(packet["events"][-1]["outcomes"],{"matched":1})
                    self.assertEqual(packet["events"][-1]["processed"],1)
                    self.assertTrue(packet["results"][0]["building_only"])
                    Path("shards").mkdir()
                    Path("shard.json").rename("shards/shard.json")
                    runner.merge()
                    result=runner.open_seal(key,job,json.loads(Path("merged.json").read_text()))
                    self.assertEqual(result["rows"],[row])
                    self.assertEqual(result["worker_logs"][0]["events"],packet["events"])
                    self.assertEqual(result["diagnostics"][0]["status"],"matched")
                    self.assertEqual(result["matched"],1)
            finally:
                os.chdir(old)

if __name__=="__main__":
    unittest.main()
