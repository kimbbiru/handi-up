import json
import tempfile
import unittest
from collections import Counter
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import discovery as d
import youtube_readonly as yt
from test_public_history import CID, NOW, VID, saved, response, video


class Discovery(unittest.TestCase):
    def test_balance_resume_and_cap(self):
        old, state = {}, {}
        jobs = list(d.search_plan(old, state, NOW.date()))
        self.assertEqual(Counter(j[0] for j in jobs), {"recent":4, "creators":3, "history":9})
        self.assertEqual(len({j[3].year for j in jobs if j[1]}), 9)
        self.assertEqual(len({j[2] for j in jobs if j[1]}), 9)
        self.assertTrue(any(j[2] in d.FOREIGN for j in jobs if j[0]=="recent"))
        key = jobs[7][1]
        old["pages"][key] = "resume"
        calls = []
        def request(endpoint, **params):
            calls.append(params)
            return {"items":[]}
        report = dict(queries=[], searches=0)
        d.search(request, old, state, NOW, lambda ids,source:None, report)
        self.assertIn("resume", [r.get("pageToken") for r in calls])
        self.assertFalse(old["pages"][key])
        self.assertNotEqual(jobs[0][2], next(d.search_plan(old, state, NOW.date()))[2])
        request.budget = {"search":d.DAILY_SEARCH}
        d.search(request, old, state, NOW, lambda ids,source:None, report)
        self.assertTrue(report["searchLimit"])
        self.assertEqual(len(calls),16)

    def test_budget_stops_before_network(self):
        reader = yt.Reader({}, {}, NOW)
        reader.budget.update(data=d.DAILY_DATA, search=d.DAILY_SEARCH)
        with patch.object(yt,"token",side_effect=AssertionError):
            for endpoint, args in (("search",dict(q="test")),("videos",dict(id=VID))):
                with self.assertRaises(yt.ApiError):
                    reader(endpoint,**args)
        yt.Reader({},reader.budget,NOW+timedelta(days=1))
        self.assertEqual(reader.budget["data"] + reader.budget["search"],0)

    def test_discovery_before_refresh_two_lessons_register_once(self):
        s = saved()
        new = "UC"+"d"*22
        first = []
        def api(endpoint, **params):
            if endpoint == "search":
                return {"items":[{"id":{"videoId":v*11}} for v in "xyz"]}
            if endpoint == "videos":
                first.append(params["id"])
                items = [video(v) for v in params["id"].split(",")]
                for item in items:
                    if item["id"][0] in "xyz":
                        item["snippet"]["channelId"] = new
                return {"items":items}
            return response(endpoint,**params)
        existing = [{"id":"j"*11,"channelId":CID}]
        with patch("pathlib.Path.read_text",return_value="{}"):
            result=yt.sync(api,s,{},existing,{"j"*11},{"z"*11},{},NOW)
        self.assertIn(new,s["official"]["channels"])
        self.assertEqual(result["newChannels"],1)
        self.assertEqual(result["sources"]["recent"],2)
        self.assertEqual(first[-1],"j"*11)
        self.assertNotIn("z"*11,[v["id"] for v in existing])
        self.assertEqual(len(existing),4)

    def test_ocr_only_with_independent_evidence(self):
        sn=video()["snippet"]
        sn["title"]="이 배치는 이렇게"
        report=dict(ocrChecks=0,skips=Counter())
        def inspect(row):
            row.update(thumbnailEvidence={"tags":["파이브앤하프 시스템"]}, topics=["파이브앤하프 시스템"])
            return True
        with patch("history_thumbnails.inspect",inspect):
            self.assertTrue(d.recover(sn, VID, report))
            sn["title"]="팀리그 결승전"
            self.assertIsNone(d.recover(sn, VID, report))
        self.assertEqual(report["ocrChecks"],1)

    def test_replay_and_merge(self):
        item=video()
        item["snippet"].update(title="하림 PBA 챔피언십 2026 결승 김가영 vs 김민아", channelTitle="PBA TV")
        stream=item["liveStreamingDetails"]={"actualStartTime":"2026-12-22T05:00:00Z"}
        self.assertIsNone(d.replay_row(item,CID,NOW))
        stream["actualEndTime"]="2026-12-22T07:00:00Z"
        row=d.replay_row(item,CID,NOW)
        self.assertEqual(row["id"],"yt:"+VID)
        item["status"]["privacyStatus"]="unlisted"
        self.assertIsNone(d.replay_row(item,CID,NOW))
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"replays.json"
            path.write_text("[]")
            for _ in range(2):
                d.merge_replays(path,{row["id"]:row})
            self.assertEqual(json.loads(path.read_text("utf8")),[row])
