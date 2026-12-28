import json
import unittest
from unittest.mock import patch
from collections import Counter

import creator_scan as cs
import youtube_readonly as yt
from test_public_history import CID, VID, NOW, saved, video, response

NEW = "UC"+"d"*22
PL = "PL"+"t"*28


def playlist(vid):
    return {"items":[{"contentDetails":{"videoId":vid},"status":{"privacyStatus":"public"}}]}


class CreatorTests(unittest.TestCase):
    def sync(self, api, data=None, existing=None, blocked=None):
        self.data = data if data is not None else saved()
        self.lib = existing or []
        with patch("pathlib.Path.read_text", return_value="{}"):
            self.report = yt.sync(api,self.data,{},self.lib,{x["id"] for x in self.lib},
                                  blocked or set(),{},NOW)
        self.state = self.data["atom"]["officialRead"]
        json.dumps(self.data)

    def test_direct_and_playlist_search_are_distinct(self):
        def api(op,**p):
            if op == "search":
                field = p["type"]
                if field == "channel":
                    return {"items":[{"id":{"channelId":NEW},"snippet":{"title":"당구 레슨"}}]}
                if field == "playlist":
                    return {"items":[{"id":{"playlistId":PL}}]}
                return {"items":[]}
            if op == "playlistItems":
                return playlist("d"*11) if p["playlistId"] == PL else {"items":[]}
            if op == "videos":
                return {"items":[video(p["id"])]}
            return response(op,**p)
        self.sync(api)
        self.assertEqual(self.report["channelQueries"],3)
        self.assertEqual(self.report["playlistQueries"],1)
        self.assertEqual(self.report["directCandidates"],1)
        self.assertEqual(self.report["foundLists"],1)
        self.assertEqual(self.report["sources"]["playlist"],1)
        self.assertNotIn(NEW,self.data["official"]["channels"])
        self.assertIn(NEW,self.state["prospects"])

    def test_one_lesson_triggers_probe_then_enrollment(self):
        def api(op,**p):
            if op=="search":
                return {"items":[{"id":{"videoId":VID}}]} if p["type"]=="video" else {"items":[]}
            if op=="playlistItems":
                if p["playlistId"]=="UU"+NEW[2:]:
                    return playlist("e"*11)
                return {"items":[]}
            if op=="videos":
                v=video(p["id"])
                v["snippet"].update(channelId=NEW,channelTitle="테스트 당구")
                return {"items":[v]}
            return response(op,**p)
        self.sync(api)
        self.assertEqual(self.report["scannedChannels"],1)
        self.assertEqual(self.report["newChannels"],1)
        self.assertEqual(self.report["sources"]["probe"],1)
        self.assertEqual(len(self.lib),2)
        self.assertNotIn(NEW,self.state["prospects"])
        self.assertTrue(self.state["uploads"][NEW]["done"])

    def test_previous_automated_miss_and_feed_outage(self):
        data=saved()
        data["atom"].update(failedFeeds=[CID], officialRead={"reviewed":{"r"*11:"2026-12-22","h"*11:"2026-12-22"}})
        self.sync(response,data,blocked={"h"*11})
        self.assertEqual(self.report["fallbackPages"],1)
        self.assertEqual(self.report["sources"]["fallback"],1)
        self.assertEqual(self.report["sources"]["recheck"],1)
        self.assertNotIn("h"*11,[x["id"] for x in self.lib])
        self.assertEqual(self.state["decisions"]["r"*11][-1],"added")

    def test_format_queue_cap(self):
        data=saved()
        data["atom"]["officialRead"]={"formatQueue":{f"{i:011}":CID for i in range(220)}}
        with patch.object(yt,"playlist_form",return_value="") as lookup:
            self.sync(response,data)
        self.assertEqual(lookup.call_count,200)
        self.assertEqual(self.report["waitingFormat"],220)
        self.assertEqual(next(iter(self.state["formatQueue"])),"00000000200")

    def test_thumbnail_limit_and_retry(self):
        report={"skips":Counter(),"ocrChecks":0}
        scout=cs.Scout({}, {}, NOW,report)
        for i in range(1002):
            scout.queue({"title":"당구 배치","channelTitle":"당구 레슨"},f"{i:011}",CID,"history")
        with patch("history_thumbnails.inspect",return_value=False):
            scout.thumbnails(lambda *a:None,lambda:500,set())
        self.assertEqual(report["ocrChecks"],1000)
        self.assertEqual(len(scout.pending),1002)
        self.assertEqual(report["skips"]["thumbnailUnavailable"],1000)

    def test_specialist_requires_technical_evidence(self):
        sn={"title":"두께와 당점","channelTitle":"당구 레슨"}
        self.assertFalse(cs.specialty(sn,1))
        self.assertTrue(cs.specialty(sn,5))
        sn["title"]="결승전 하이라이트 두께와 당점"
        self.assertFalse(cs.specialty(sn,50))

    def test_rotation_reaches_all_phrases(self):
        all_terms=set(cs.GLOBAL+cs.LOCAL)
        self.assertGreaterEqual(len(all_terms),500)
        self.assertEqual(all_terms,{q for i in range(len(cs.LOCAL)) for q in cs.video_queries(i)})

    def test_probe_does_not_advance_on_failure(self):
        s=cs.Scout({}, {}, NOW,{})
        s.track(NEW,"channel","당구")
        s.leads[NEW]["cursor"]="keep"
        with self.assertRaises(yt.ApiError):
            def limit(*a,**k):
                raise yt.ApiError("quotaExceeded")
            s.probe(response,limit,lambda:10)
        self.assertEqual(s.leads[NEW]["cursor"],"keep")
