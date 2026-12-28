import unittest
from unittest.mock import patch
from datetime import datetime, timezone
from urllib.error import HTTPError

import broadcasts
import public_history as history
import youtube_readonly as yt

CID = "UC"+"a"*22
PID = "UULF"+CID[2:]
VID = "a"*11
NOW = datetime(2026,12,22,8,tzinfo=timezone.utc)
TITLE = "당구 3쿠션 뒤돌리기 시스템 레슨"


def saved():
    return {"atom":{"pending":{}}, "official":{"channels":{CID:"당구교실"}}}


def video(vid=VID, visibility="public",live="none"):
    return dict(id=vid,snippet=dict(channelId=CID,channelTitle="당구교실",title=TITLE,
        liveBroadcastContent=live,publishedAt="2013-01-01T01:00:00Z"),
        status=dict(privacyStatus=visibility),contentDetails=dict(duration="PT3M20S"),statistics=dict(viewCount="345"))


def response(endpoint,**kwargs):
    if endpoint=="channels":
        return dict(items=[dict(id=CID,statistics={"subscriberCount":"36"},
                               contentDetails={"relatedPlaylists":{"uploads":"UU"+CID[2:]}})])
    if endpoint=="playlistItems":
        return dict(items=[dict(contentDetails={"videoId":VID},status={"privacyStatus":"public"})])
    if endpoint=="videos":
        return dict(items=[video(vid) for vid in kwargs["id"].split(",")])
    if endpoint=="search":
        return dict(items=[])
    raise AssertionError()


class History(unittest.TestCase):
    def test_conflicting_evidence(self):
        source = {"recentPlaylists":{PID:{"head":[VID,"invalid"]}}}
        self.assertEqual(history.evidence(source,{}),{VID:PID})
        self.assertEqual(history.evidence(source,{"UUSH"+CID[2:]:[VID]}),{})

    def test_oembed_recheck(self):
        s = saved()
        def fetch(vid,now):
            return [dict(id=vid,title=TITLE,channel="당구교실")]
        def run():
            return history.review(s,{VID:PID},set(),set(),NOW,fetch)
        row = run()[VID]
        self.assertEqual((row["format"],row["published"]),("long",""))
        self.assertNotIn("seconds",row)
        self.assertFalse(run())
        for field,value in (("channel","비슷한 당구교실"),("title","결승전 "+TITLE)):
            result=history.review(saved(),{VID:PID},set(),set(),NOW,
                                  lambda v,n:[{**fetch(v,n)[0],field:value}])
            self.assertFalse(result)

    def test_stop_on_limit(self):
        def limited(*args):
            raise HTTPError("feed",429,"wait",{"Retry-After":"30000"},None)
        s = saved()
        history.review(s,{VID:PID},set(),set(),NOW,limited)
        self.assertEqual(s["atom"]["backfill"]["last"]["remaining"],1)
        self.assertEqual(s["atom"]["backfill"]["retryAfter"],NOW.timestamp()+30000)

    def test_no_secret_or_wrong_scopes(self):
        with patch.dict("os.environ",{},clear=True), patch.object(yt,"read_json",side_effect=AssertionError):
            self.assertEqual(yt.run_optional({}, {},[],set(),set(),NOW)["status"],"off")
        with patch.object(yt,"read_json",return_value={"scope":"other","access_token":"x"}):
            with self.assertRaises(yt.ApiError):
                yt.token(dict(client_id="x",client_secret="y",refresh_token="z"))

    def test_no_key_or_writes(self):
        budget = {}
        reader = yt.Reader({},budget,NOW,limit=1)
        with patch.object(yt,"token",return_value="test"),patch.object(yt,"read_json",return_value={"items":[]}) as r:
            for op,args in [("subscriptions",{"id":VID}),("channels",{"mine":True})]:
                with self.assertRaises(ValueError):
                    reader(op,**args)
            reader("videos",id=VID,part="snippet")
            req = r.call_args.args[0]
            self.assertEqual(req.get_method(),"GET")
            self.assertEqual(req.get_header("Authorization"),"Bearer test")
            self.assertNotIn("key=",req.full_url)
            self.assertNotIn("test",str(budget))
            with self.assertRaises(yt.ApiError):
                reader("videos",id=VID)
            self.assertEqual(r.call_count,1)

    def test_empty_channel_response_does_not_block_other_uploads(self):
        other = "UC"+"c"*22
        saved_state = saved()
        saved_state["official"]["channels"][other] = "Missing channel"
        uploads = {CID: {"id":"UU"+CID[2:], "cursor":"next"}}
        saved_state["atom"]["officialRead"] = {"uploads":uploads}
        stats = {CID:{"checked":NOW.date().isoformat()}, other:{"count":38,"checked":"2026-12-20"}}
        def fake(endpoint,**params):
            if endpoint == "channels":
                self.assertIn(other, params["id"])
                raise ValueError("Incomplete list")
            if endpoint == "playlistItems" and params["playlistId"] == uploads[CID]["id"]:
                self.assertEqual(params["pageToken"], "next")
            return response(endpoint,**params)
        with patch("pathlib.Path.read_text", return_value="{}"):
            report = yt.sync(fake,saved_state,{},[],set(),set(),stats,NOW)
        self.assertEqual(report["completed"],1)
        self.assertEqual(report["searches"],16)
        self.assertEqual(report["pendingChannels"],1)
        self.assertEqual(stats[other]["count"],38)
        self.assertNotIn(other,uploads)
        def recovered(endpoint,**params):
            self.assertIn(other,params["id"])
            return {"items":[dict(id=other,statistics=dict(subscriberCount="40"),
                                  contentDetails=dict(relatedPlaylists=dict(uploads="UU"+other[2:])))]}
        yt.channels(recovered,{other:"Missing channel"},stats,saved_state["atom"]["officialRead"],NOW)
        self.assertIn(other,uploads)
        self.assertEqual(stats[other]["count"],40)

    def test_empty_list_requires_evidence(self):
        reader = yt.Reader({}, {}, NOW)
        reader.access = "test"
        with patch.object(yt,"read_json",return_value={"kind":"youtube#channelListResponse","pageInfo":{"totalResults":0}}):
            self.assertEqual(reader("channels",id=CID)["items"],[])
        with patch.object(yt,"read_json",return_value={"pageInfo":{"totalResults":1}}):
            with self.assertRaises(ValueError):
                reader("channels",id=CID)
        def limited(*args,**kwargs):
            raise yt.ApiError("quotaExceeded")
        with self.assertRaises(yt.ApiError):
            yt.channels(limited,{CID:"당구교실"},{},{},NOW)

    def test_old_video_refresh_and_stats(self):
        s = saved()
        stats = {}
        existing = [{"id":"b"*11,"channelId":CID,"tagReview":"manual"}]
        result = yt.sync(response,s,{},existing,{"b"*11},set(),stats,NOW)
        self.assertEqual((result["pages"],result["completed"],result["searches"]),(1,1,16))
        self.assertEqual(stats[CID]["count"],36)
        self.assertEqual(existing[0]["tagReview"],"manual")
        self.assertEqual(existing[0]["seconds"],200)
        self.assertEqual(existing[1]["published"],"2013-01-01")
        self.assertEqual(existing[1]["id"],VID)

    def test_interrupt_then_resume(self):
        s = saved()
        def fake(endpoint,**params):
            if endpoint=="playlistItems":
                return {**response(endpoint),"nextPageToken":"cursor"}
            if endpoint=="videos":
                raise yt.ApiError("quotaExceeded")
            return response(endpoint,**params)
        with self.assertRaises(yt.ApiError):
            yt.sync(fake,s,{},[],set(),set(),{},NOW)
        page=s["atom"]["officialRead"]["uploads"][CID]
        self.assertNotIn("cursor",page)
        def next_page(endpoint,**params):
            if endpoint=="playlistItems":
                return {**response(endpoint),"nextPageToken":"cursor"}
            return response(endpoint,**params)
        yt.sync(next_page,s,{},[],set(),set(),{},NOW)
        self.assertEqual(page["cursor"],"cursor")
        def last_page(endpoint,**params):
            if endpoint=="playlistItems":
                self.assertEqual(params["pageToken"],"cursor")
            return response(endpoint,**params)
        yt.sync(last_page,s,{},[],set(),set(),{},NOW)
        self.assertTrue(page["done"])

    def test_no_private_or_live_lessons(self):
        for item in [video(visibility="private"),video(visibility="unlisted"),video(live="upcoming"),video(live="live")]:
            self.assertFalse(yt.public_video(item))

    @patch.dict(broadcasts.CHANNELS,{"pba":(CID,"PBA TV")},clear=True)
    def test_live_start_and_end(self):
        state={}
        data=dict(candidates=[],items=[])
        live=video(live="live")
        live["snippet"]["title"]="하림 PBA 챔피언십 2026 결승 김가영 vs 김민아"
        def req(endpoint,**params):
            if endpoint=="videos":
                return dict(items=[live])
            return response(endpoint,**params)
        yt.confirm_live(data,state,req,NOW)
        self.assertFalse(state["items"])
        live["liveStreamingDetails"]={"actualStartTime":"2026-12-22T07:00:00Z"}
        yt.confirm_live(data,state,req,NOW)
        self.assertEqual([r["id"] for r in state["items"]],["yt:"+VID])
        live["liveStreamingDetails"]["actualEndTime"]="2026-12-22T07:59:00Z"
        yt.confirm_live(data,state,req,NOW)
        self.assertFalse(state["items"])
        self.assertEqual(state["ended"],[VID])
