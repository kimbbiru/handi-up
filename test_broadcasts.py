import unittest
from unittest.mock import patch
import broadcasts as b


class BroadcastTest(unittest.TestCase):
    def test_keyless_partial_roster_recovery_and_late_stop(self):
        table = dict(channelNumber=4, liveYN="Y", liveUrl="https://youtu.be/abcdefghijk", player1="가", player2="나")
        other = dict(table, channelNumber=6, liveUrl="https://www.youtube.com/watch?v=12345678901")
        def run(previous, rows):
            def source(url):
                if "billiboard" in url:
                    return b.json.dumps({"result":"success", "channel":rows})
                raise OSError("title unavailable")
            with patch.object(b, "read", side_effect=source):
                return b.keyless_live(previous)
        with patch.object(b, "CHANNELS", {"test":("cid","test")}), patch.object(b, "recent_channel_matches", return_value=[]), \
             patch.object(b, "calendar", return_value={}), patch.object(b, "soop_live", return_value=[]), \
             patch.object(b, "with_checkpoint", side_effect=AssertionError("Data API used")):
            live = run({}, [table, other])
            key = "yt:abcdefghijk"
            self.assertEqual(len(live["items"]), 2)
            partial = run(live, [other])
            self.assertEqual([r["table"] for r in partial["items"]], ["6"])
            self.assertIn("빌리보드", partial["errors"])
            self.assertEqual(partial["billiboard"]["pending"][key]["lastLiveAt"], live["billiboard"]["checked"])
            for rows in ([], [dict(table, player1="")], [table, dict(table, liveYN="N")]):
                partial = run(partial, rows)
                self.assertNotIn(key, partial["billiboard"]["retired"])
                self.assertNotIn(key, partial["billiboard"]["stopped"])
                self.assertIn(key, partial["billiboard"]["pending"])
                self.assertFalse(partial["items"])
            restored = run(partial, [dict(table, player1="새선수"), other])
            self.assertFalse(restored["errors"])
            self.assertFalse(restored["billiboard"]["pending"])
            self.assertIn("새선수", next(r["title"] for r in restored["items"] if r["id"] == key))
            ended = run(partial, [dict(table, liveYN="N"), other])
            self.assertIn(key, ended["billiboard"]["stopped"])
            self.assertFalse(ended["billiboard"]["pending"])
            switched = run(partial, [dict(table, liveUrl="https://www.youtube.com/live/12345123456"), other])
            self.assertFalse(switched["billiboard"]["pending"])
            self.assertNotIn(key, switched["billiboard"]["stopped"])

    def test_billiboard_delayed_title_recovers_without_stale_opponents(self):
        url = "https://www.youtube.com/watch?v=abcdefghijk"
        table = dict(channelNumber=4, liveYN="Y", liveUrl=url, player1="가", player2="나")
        def run(old, stamp, title):
            def source(u):
                if "billiboard" in u:
                    return b.json.dumps({"result":"success", "channel":[table]})
                return b.json.dumps({"title":title, "author_name":"PBA LIVE"})
            data = {"items":[], "youtubeState":{}, "errors":[], "checked":stamp}
            with patch.object(b, "read", side_effect=source), patch.object(b,"calendar",return_value={}):
                b.apply_billiboard(data,old)
            return data
        live = run({}, "2026-12-21T01:00:00+00:00", "")
        self.assertEqual(live["items"][0]["url"], url)
        self.assertIn("확인 중", live["items"][0]["event"])
        title = "[PBA 드림투어 6차전] 가 vs 나"
        result = run(live, "2026-12-21T01:03:00+00:00", title)
        self.assertEqual(result["items"][0]["title"], title)
        table.update(player1="다",player2="라")
        changed = run(result, "2026-12-21T01:04:00+00:00", title)
        self.assertIn("다 vs 라", changed["items"][0]["title"])
        self.assertEqual(changed["items"][0]["event"], result["items"][0]["event"])

    def test_table_reuses_watch_url_without_reusing_opponents_or_upload_day(self):
        row = b.youtube_row("a"*11, "[PBA 챔피언십 2026] 김선수 vs 이선수", "PBA LIVE", "2026-12-20")
        row["table"] = "4"
        table = dict(channelNumber=4, liveYN="Y", liveUrl=row["url"], player1="박선수", player2="최선수")
        def source(url):
            if "billiboard" in url:
                return b.json.dumps({"result":"success", "channel":[table]})
            return b.json.dumps({"title":"[PBA 챔피언십 2026] 박선수 vs 최선수", "author_name":"PBA LIVE"})
        data = {"items":[], "youtubeState":{}, "errors":[], "checked":"2026-12-20T23:00:00+00:00", "candidates":[row]}
        with patch.object(b, "read", side_effect=source):
            b.apply_billiboard(data, {"items":[row]})
        self.assertEqual(data["items"][0]["date"], "2026-12-21")
        self.assertIn("최선수", data["items"][0]["title"])
        self.assertNotIn("김선수", data["items"][0]["title"])

    def test_keyless_live_survives_outage_and_requires_table_evidence(self):
        cid, owner = next(iter(b.CHANNELS.values()))
        vid = "a"*11
        clip = b.youtube_row(vid, "[PBA 챔피언십 2026] 32강 가 vs 나", owner, "2026-12-21")
        clip["publishedAt"] = b.now()
        table = dict(channelNumber=4, liveYN="Y", liveUrl=clip["url"], player1="가", player2="나")
        def run(prior, tables):
            source = b.json.dumps({"result":"success", "channel": tables})
            with patch.object(b, "read", return_value=source):
                return b.keyless_live(prior)
        with patch.object(b,"CHANNELS",{"example":(cid,owner)}), patch.object(b,"soop_live",return_value=[]), \
             patch.object(b,"recent_channel_matches",return_value=[clip,clip]) as read, \
             patch.object(b,"with_checkpoint", side_effect=AssertionError("Data API used")):
            start = run({}, [])
            self.assertFalse(start["items"])
            self.assertEqual(len(start["candidates"]), 1)
            live = run(start, [table])
            self.assertFalse(live["candidates"])
            self.assertEqual([r["id"] for r in live["items"]],[clip["id"]])
            with patch.object(b, "read", side_effect=OSError):
                failed = b.keyless_live(live)
            self.assertEqual(failed["tableLastSuccess"], live["tableLastSuccess"])
            self.assertIn("빌리보드", failed["errors"])
            self.assertFalse(failed["billiboard"]["stopped"])
            self.assertFalse(run(failed, [])["billiboard"]["stopped"])
            ended = run(failed, [{**table, "liveYN":"N"}])
            self.assertIn(clip["id"], ended["billiboard"]["stopped"])
            self.assertFalse(ended["items"])
            read.assert_called_once()

    def test_recent_never_uses_api_even_with_inherited_key(self):
        import broadcast_feed as feed
        ended, other, active = ["yt:"+v*11 for v in "abc"]
        live = {"checked": b.now(), "candidates":[{"id":other},{"id":active}],
                "billiboard":{"tables":{"4":active},"retired":{ended:1}}}
        with patch.object(b, "match_ids", side_effect=AssertionError("No search")), \
             patch.dict(b.os.environ, {"YOUTUBE_API_KEY":"unit-test"}), \
             patch.object(b, "with_checkpoint") as factory, patch.object(feed, "previous", return_value={}), patch.object(feed, "publish_recent") as publish:
            factory.return_value.return_value = {"items":[]}
            feed.refresh_replays(live, None)
            factory.assert_not_called()
            self.assertNotIn(other, publish.call_args.args[0])
            self.assertIsNone(publish.call_args.args[0][active])

    def test_billiboard_replaces_finished_tables_without_channel_feed_or_key(self):
        event = "2026 하림 The미식 장인라면 PBA·LPBA 챔피언십"
        def table(n, vid, flag):
            return {"channelNumber": str(n), "liveYN": flag, "player1": "가", "player2": "나",
                    "liveUrl": "https://www.youtube.com/watch?v=" + vid}
        def snapshot():
            return {"items": [], "youtubeState": {}, "errors": [], "checked": "2026-12-10T03:00:00+00:00"}
        def check(tables, feed, old):
            def source(url):
                if "billiboard.co.kr" in url:
                    return b.json.dumps({"result":"success", "channel": tables})
                return b.json.dumps({"title":"[하림 The미식 장인라면 PBA 챔피언십 2026] 32강 가 vs 나", "author_name":"PBA LIVE"})
            with patch.dict(b.os.environ, {}, clear=True), patch.object(b, "read", side_effect=source):
                b.apply_billiboard(feed, old)
        first, second = snapshot(), snapshot()
        check([table(4, "a"*11, "Y"), table(6, "b"*11, "Y")], first, {})
        self.assertEqual(len(first["items"]), 2)
        second["items"] = first["items"].copy()  # a lagging second source still reports the old streams
        check([table(4, "a"*11, "N"), table(6, "c"*11, "Y")], second, first)
        self.assertEqual([(r["id"],r["event"]) for r in second["items"]], [("yt:"+"c"*11, event)])
        self.assertEqual(second["billiboard"]["tables"], {"6": "yt:"+"c"*11})
        following = snapshot()
        following["items"] = first["items"].copy()
        check([table(6, "c"*11, "Y")], following, second)
        self.assertEqual([r["id"] for r in following["items"]], ["yt:"+"c"*11])
        failed = snapshot()
        with patch.object(b, "read", side_effect=OSError):
            b.apply_billiboard(failed, second)
        self.assertIsNone(failed["billiboard"]["checked"])
        self.assertFalse(failed["items"])

    def test_outage_separates_verified_and_unverified_matches(self):
        cid, owner = next(iter(b.CHANNELS.values()))
        stamp = "2026-12-10T02:35:28+00:00"
        xml = f'''<feed xmlns="http://www.w3.org/2005/Atom" xmlns:yt="http://www.youtube.com/xml/schemas/2015">
          <yt:channelId>{cid[2:]}</yt:channelId><entry><yt:channelId>{cid}</yt:channelId>
          <yt:videoId>bbbbbbbbbbb</yt:videoId><title>[PBA 챔피언십 2026] 32강 김 vs 이</title>
          <published>{stamp}</published></entry></feed>'''
        old = {"items":[{"id":"yt:aaaaaaaaaaa"}], "checked":stamp, "health":{"success":stamp}}
        data = {"errors":["YouTube 방송 상태"], "checked":stamp, "items":[],
                "youtubeState":{"pendingLive":["aaaaaaaaaaa"]}}
        with patch.object(b,"CHANNELS",{"pbatv":(cid,owner)}), patch.object(b,"read",return_value=xml) as read:
            b.live_fallback(data, old)
            self.assertEqual({r["id"] for r in data["candidates"]},{"yt:aaaaaaaaaaa","yt:bbbbbbbbbbb"})
            self.assertEqual(data["items"], [])
            self.assertEqual(data["youtubeLastSuccess"], stamp)
            follow = {**data,"items":[{"id":"yt:bbbbbbbbbbb"}],"youtubeState":{"endedStreams":["aaaaaaaaaaa"]}}
            b.live_fallback(follow, data)
            self.assertEqual(follow["candidates"], [])
            read.assert_called_once()
            recovered = {"errors":[],"checked":stamp,"items":[]}
            b.live_fallback(recovered, follow)
            self.assertNotIn("candidates", recovered)
            self.assertEqual(recovered["youtubeLastSuccess"],stamp)

    def test_live_rechecks_candidates_after_status_fetch_recovers(self):
        old = {"items":[{"id":"yt:aaaaaaaaaaa"}]}
        with patch.dict(b.os.environ, {"YOUTUBE_API_KEY":"test"}), patch.object(b, "soop_live", return_value=[]), \
                patch.object(b, "match_ids", side_effect=lambda *_:set()), patch.object(b, "with_checkpoint") as connect:
            request = connect.return_value
            request.side_effect = [b.ApiError("rateLimitExceeded"), {"items":[]}]
            first = b.collect("live", old)
            self.assertEqual(first["items"], [])
            self.assertEqual(first["youtubeState"]["pendingLive"], ["aaaaaaaaaaa"])
            second = b.collect("live", first)
            self.assertEqual(request.call_args.kwargs["id"],"aaaaaaaaaaa")
            self.assertNotIn("pendingLive",second["youtubeState"])

    def test_scheduled_match_survives_discovery_rotation_and_api_failure(self):
        vid = "aaaaaaaaaaa"
        source = {"id":vid, "snippet":{"channelId":b.CHANNELS["pbatv"][0], "channelTitle":"PBA TV",
                  "title":"김 vs 이 PBA 챔피언십 결승", "publishedAt":"2026-12-09T08:00:00Z",
                  "liveBroadcastContent":"upcoming"}, "status":{"privacyStatus":"public"},
                  "liveStreamingDetails":{"scheduledStartTime":"2026-12-09T12:00:00Z"}}
        with patch.dict(b.os.environ, {"YOUTUBE_API_KEY":"test"}), patch.object(b,"soop_live",return_value=[]), \
             patch.object(b,"match_ids",side_effect=[{vid},set(),set(),set(),set()]), \
             patch.object(b,"with_checkpoint") as api, patch.object(b.time,"time",return_value=1000) as clock:
            request = api.return_value
            request.return_value = {"items":[source]}
            scheduled = b.collect("live")
            self.assertFalse(scheduled["items"])
            self.assertEqual(scheduled["youtubeState"]["upcomingChecks"], {vid:1300})
            clock.return_value = 1050
            waiting = b.collect("live", scheduled)
            self.assertEqual(request.call_count, 1)
            clock.return_value = 1300
            request.side_effect = b.ApiError("rateLimitExceeded")
            failed = b.collect("live", waiting)
            self.assertIn(vid, failed["youtubeState"]["upcomingChecks"])
            request.side_effect = None
            source["snippet"]["liveBroadcastContent"] = "live"
            active = b.collect("live", failed)
            self.assertEqual([row["id"] for row in active["items"]], ["yt:"+vid])
            self.assertEqual(active["youtubeState"]["upcomingChecks"], {})
            source["liveStreamingDetails"]["actualEndTime"] = "2026-12-09T13:00:00Z"
            ended = b.collect("live", active)
            self.assertFalse(ended["items"])
            self.assertIn(vid, ended["youtubeState"]["endedStreams"])

    def test_publish_reuses_blob_sha_and_recovers_from_conflict(self):
        import broadcast_feed as feed
        from urllib.error import HTTPError
        with patch.object(feed, "github") as api, patch.object(feed.time, "sleep"):
            api.side_effect = [{"sha":"old"}, {"content":{"sha":"first"}}, {"content":{"sha":"second"}}]
            first = feed.publish("broadcast-live.json", {"items":[]})
            self.assertEqual(feed.publish("broadcast-live.json", {"items":[]}, first), "second")
            self.assertEqual(api.call_count, 3)
            self.assertEqual(api.call_args.args[1]["sha"], "first")
            api.reset_mock()
            api.side_effect = [HTTPError("url",409,"Conflict",{},None), {"sha":"reloaded"}, {"content":{"sha":"third"}}]
            self.assertEqual(feed.publish("broadcast-live.json", {"items":[]}, "stale"), "third")
            self.assertEqual(api.call_args.args[1]["sha"], "reloaded")

    def test_carom_channel_disciplines(self):
        row = b.youtube_row("aaaaaaaaaaa", "Jaspers vs Kim | 3-Cushion World Cup 2026", "Kozoom Carom")
        self.assertEqual(row["leagues"], ["UMB"])
        self.assertIsNone(b.youtube_row("aaaaaaaaaaa", "Final | 5-Pins World Championship", "Kozoom Carom"))

    def test_archive_backfills_and_retries_unverified_videos(self):
        calls, details = [], []
        def request(endpoint, **params):
            if endpoint == "search":
                return {"items": []}
            if endpoint == "videos":
                details.append(params["id"])
                if len(details) == 1:
                    raise b.ApiError("quotaExceeded")
                return {"items": []}
            token = params.get("pageToken")
            calls.append(token)
            vid = "aaaaaaaaaaa" if not token else "bbbbbbbbbbb"
            page = {"items": [{"snippet": {"resourceId": {"videoId": vid}}, "contentDetails": {"videoId": vid}}]}
            if token != "page3":
                page["nextPageToken"] = "page3" if token else "page2"
            return page
        with patch.dict(b.os.environ, {"YOUTUBE_API_KEY": "test"}), patch.object(b, "soop", return_value={}), \
                patch.object(b, "with_checkpoint", return_value=request), patch.dict(b.CHANNELS, {"ch": ("UCabc","test")}, clear=True):
            feed = b.collect("archive")
            self.assertEqual(feed["youtubeState"]["pendingDetails"], ["aaaaaaaaaaa", "bbbbbbbbbbb"])
            feed = b.collect("archive", feed)
            self.assertEqual(details[0], details[1])
            self.assertNotIn("pendingDetails", feed["youtubeState"])
            self.assertEqual(calls, [None, "page2", "page3"])
            feed = b.collect("archive", feed)
            self.assertTrue(feed["youtubeState"]["ch"]["history"]["done"])
            self.assertEqual(calls[-1], "page3")

    def test_archive_page_limit_and_saved_cursor(self):
        tokens = []
        def request(endpoint, **params):
            if endpoint != "playlistItems":
                return {"items": []}
            token = int(params.get("pageToken") or 0)
            tokens.append(token)
            return {"items": [], "nextPageToken": str(token + 1)}
        state = {"ch": {"recent": {"head": ["v"]}, "next": 9999999999,
                        "history": {"next": 9999999999, "token": "3"}}}
        with patch.dict(b.CHANNELS, {"ch": ("UCabc", "test")}, clear=True):
            for _ in range(2):
                b.match_ids(request, False, state, lambda name, fn: fn())
        end = 3 + 2 * b.ARCHIVE_PAGES_PER_CHANNEL
        self.assertEqual(tokens, list(range(3, end)))
        self.assertEqual(state["ch"]["history"]["token"], str(end))

    def test_team_league_is_distinct_from_individual_tours(self):
        for event in ("웰컴저축은행 PBA 팀리그","PBA 팀 리그","PBA TEAM LEAGUE"):
            self.assertEqual(b.leagues(event,"팀 A vs 팀 B","PBA TV"),["PBA 팀리그"])
        self.assertEqual(b.leagues("PBA 챔피언십","개인전 결승","PBA TV"),["PBA"])
        self.assertEqual(b.leagues("KBF 팀리그","팀 A vs 팀 B",""),["KBF"])

    def test_replay_schedule_join_requires_matching_video_id(self):
        game = {"game_no":42, "playlist_idx":7, "title_ko":"월드컵", "match_min_datetime":"2026-12-01"}
        vod = {"file_type":"REVIEW","reg_date":"2026-12-08 12:01:05","title_name":"A vs B","title_no":234,"total_file_duration":"5261550","read_cnt":0}
        match = {"match_status":"FINISHED","replay_no":234,"match_datetime":"2026-12-07 22:30:00","stage_name":"FINAL-4"}
        with patch.object(b, "soop", side_effect=[{"match_list":[match]},[vod,{**vod,"title_no":235}]]):
            first,second = b.soop_replays(game)
        self.assertEqual(first["matchAt"],"2026-12-07T22:30:00+09:00")
        self.assertEqual(first["stage"],"FINAL-4")
        self.assertEqual((first["seconds"],first["views"]),(5261,0))
        self.assertNotIn("matchAt",second)
        self.assertEqual(second["publishedAt"],"2026-12-08T12:01:05+09:00")

    def test_groups_by_edition_across_sources(self):
        a = b.youtube_row("abcdefghijk","김 vs 이 [우리금융캐피탈 LPBA 챔피언십 2026]","PBA TV")
        c = b.youtube_row("abcde123456","최 vs 박 [2026 우리금융캐피탈 PBA 챔피언십]","빌리어즈TV")
        self.assertEqual(a["event"],c["event"])
        self.assertEqual(a["leagues"],["LPBA"])
        self.assertEqual(c["leagues"],["PBA"])
        self.assertNotEqual(a["event"],b.canonical("우리금융캐피탈 LPBA 챔피언십 2025",""))

    def test_disability_and_nonmatch(self):
        row = b.youtube_row("abcdefghijk","김 vs 박 결승 [제5회 전국장애인당구대회]","당구TV")
        self.assertEqual(row["leagues"],["장애인"])
        stream = b.youtube_row("abcdefghijk","제5회 전국장애인당구대회","당구TV",confirmed_stream=True)
        self.assertEqual(row["event"],stream["event"])
        self.assertIsNone(b.youtube_row("abcdefghijk","[제5회 전국장애인당구대회] 결승 인터뷰","당구TV"))

    def test_only_active_soop_matches(self):
        m = dict(live_id="billiards",broad_no=7,match_datetime="2026-12-08",title_ko="2026 후르가다 월드컵")
        with patch.object(b,"soop",return_value={"official_live_list":[{**m,"match_status":s} for s in ("PLAYING","READY","FINISHED")]}):
            rows = b.soop_live()
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["url"],"https://play.sooplive.com/billiards/7")

    def test_soop_pba_station_live_without_official_match(self):
        title = "하림 The미식 장인라면 PBA 챔피언십 2026 LIVE 32강 선지훈 vs 최성원"
        channel = dict(user_id="pba01", broad_no=17, is_password="N", broad_grade=0,
                       broad_title=title, broad_start="2026-12-10 11:15:27")
        listing = {"official_live_list":[], "billiard_live_list":[channel, channel,
                   {**channel, "broad_no":18, "user_id":"other"},
                   {**channel, "broad_no":19, "is_password":"Y"},
                   {**channel, "broad_no":20, "broad_title":title+" 다시보기"}]}
        with patch.object(b,"soop",return_value=listing):
            rows = b.soop_live()
            self.assertEqual([r["id"] for r in rows], ["soop-live:17"])
            self.assertEqual(rows[0]["event"], "2026 하림 The미식 장인라면 PBA·LPBA 챔피언십")
            self.assertEqual(rows[0]["title"], "32강 선지훈 vs 최성원")
            listing["official_live_list"] = [{"broad_no":17, "match_status":"FINISHED"}]
            self.assertEqual(b.soop_live(), [])
            listing.update(official_live_list=[], billiard_live_list=[])
            self.assertEqual(b.soop_live(), [])

    def test_youtube_live_uses_platform_state(self):
        statuses = {"aaaaaaaaaaa": "live", "bbbbbbbbbbb": "upcoming", "ccccccccccc": "none"}
        def request(endpoint, **params):
            if endpoint != "videos":
                return {"items": []}
            return {"items": [{"id": vid, "snippet": {"title": "김 vs 박 결승 [전국장애인당구대회]",
                "channelTitle": "중계", "publishedAt": "2026-12-07T15:00:00Z", "liveBroadcastContent": status},
                "status": {"privacyStatus": "public"}} for vid, status in statuses.items()]}
        with patch.dict(b.os.environ, {"YOUTUBE_API_KEY":"test"}), patch.object(b,"with_checkpoint",return_value=request), \
             patch.object(b,"soop_live", return_value=[]), patch.object(b,"match_ids",return_value=set(statuses)):
            result = b.collect("live")
        self.assertEqual([r["id"] for r in result["items"]], ["yt:aaaaaaaaaaa"])

    def test_broadcast_moves_from_live_to_replay_only_after_confirmed_end(self):
        vid = "aaaaaaaaaaa"
        start = "2026-12-07T04:00:00Z"
        end = "2026-12-07T05:00:00Z"
        snippet = {"title": "김 vs 박 결승 [전국장애인당구대회]", "channelTitle": "PBA LIVE",
                   "channelId": b.CHANNELS["TV-ou4mv"][0], "publishedAt": start, "liveBroadcastContent": "live"}
        stream = {"actualStartTime": start}
        item = {"id": vid, "snippet": snippet, "status": {"privacyStatus": "public"}, "liveStreamingDetails": stream}
        def request(endpoint, **params):
            self.assertEqual(endpoint, "videos")
            return {"items": [item]}
        with patch.dict(b.os.environ, {"YOUTUBE_API_KEY": "test"}), patch.object(b, "soop", return_value={}), \
             patch.object(b, "soop_live", return_value=[]), patch.object(b, "with_checkpoint", return_value=request), \
             patch.object(b, "match_ids", side_effect=lambda *args: {vid}):
            live = b.collect("live")
            self.assertEqual([r["id"] for r in live["items"]], ["yt:" + vid])
            bad_archive = {"items": live["items"]}
            self.assertFalse(b.collect("archive", bad_archive, live)["items"])
            with patch.dict(b.os.environ, {"YOUTUBE_API_KEY": ""}):
                self.assertFalse(b.collect("archive", bad_archive, live)["items"])
            # A stream in transition is not yet a replay.
            snippet["liveBroadcastContent"] = "none"
            self.assertFalse(b.collect("archive", {}, live)["items"])
            with patch.object(b, "match_ids", side_effect=lambda *args: set()):
                transition = b.collect("live", live)
                self.assertFalse(transition["items"])
                self.assertIn(vid, transition["youtubeState"]["awaitingEnd"])
                item.pop("liveStreamingDetails")
                self.assertFalse(b.collect("archive", {}, transition)["items"])
                item["liveStreamingDetails"] = stream
                stream["actualEndTime"] = end
                ended = b.collect("live", transition)
                self.assertNotIn(vid, ended["youtubeState"]["awaitingEnd"])
                self.assertFalse(ended["items"])
                self.assertIn(vid, ended["youtubeState"]["endedStreams"])
                replay, = b.collect("archive", {}, ended)["items"]
                self.assertEqual((replay["id"], replay["endedAt"]), ("yt:"+vid, end))

    def test_missing_key_preserves_archive_and_still_checks_soop(self):
        row = {"id":"yt:aaaaaaaaaaa","event":"대회","date":"2026-12-07"}
        with patch.dict(b.os.environ, {}, clear=True), patch.object(b, "soop", return_value={}), \
             patch.object(b, "with_checkpoint", side_effect=AssertionError):
            result = b.collect("archive", {"items":[row]})
        self.assertEqual(result["items"], [row])
        self.assertTrue(result["errors"])


class FastReplayTest(unittest.TestCase):
    def test_korean_dates_overlap_and_late_uploads(self):
        from datetime import datetime
        def window(stamp):
            return b.replay_window(datetime.fromisoformat(stamp))
        game = {"start":"2026-12-12", "end":"2026-12-13"}
        for tour in ("PBA","LPBA","KBF","UMB"):
            with self.subTest(tour=tour), patch.object(b,"calendar",return_value={tour:{"items":[game]}}):
                self.assertIsNone(window("2026-12-11T14:59:59+00:00"))
                self.assertEqual(window("2026-12-11T15:00:00+00:00").isoformat(),"2026-12-14T03:00:00+09:00")
                self.assertTrue(window("2026-12-14T02:59:59+09:00"))
                self.assertIsNone(window("2026-12-14T03:00:00+09:00"))
        with patch.object(b,"calendar",return_value={"파두스":{"items":[game]},
                "KBF":{"items":[{**game,"cancelledBy":123},{"start":"미정"}]}}):
            self.assertIsNone(window("2026-12-12T12:00:00+09:00"))
        with patch.object(b,"calendar",return_value={"LPBA":{"items":[game]},
                "UMB":{"items":[{"start":"2026-12-14"}]}}):
            self.assertEqual(window("2026-12-14T01:00:00+09:00").day,15)

    def test_verified_live_covers_a_missing_calendar_entry_without_sliding_forever(self):
        from datetime import datetime, timedelta
        at=datetime.fromisoformat("2026-12-12T10:00:00+09:00")
        live={"checked":at.isoformat(),"items":[{"leagues":["UMB"]}]}
        with patch.object(b,"calendar",return_value={}):
            until=b.replay_window(at,live)
            self.assertEqual(until,at+timedelta(hours=3))
            live.update(items=[],replayUntil=until.isoformat())
            self.assertEqual(b.replay_window(at+timedelta(hours=1),live),until)
            self.assertIsNone(b.replay_window(until,live))

    def test_reuse_one_lookup_for_live_and_verified_vods_only(self):
        from unittest.mock import Mock
        def video(letter, status, stream=None, length="PT45M", public=True):
            return {"id":letter*11,"snippet":{"title":"가 vs 나 결승 [전국당구대회]",
                    "channelTitle":"PBA TV","channelId":b.CHANNELS["pbatv"][0],
                    "publishedAt":"2026-12-12T10:00:00Z","liveBroadcastContent":status},
                    "status":{"privacyStatus":"public" if public else "private"},
                    "liveStreamingDetails":stream or {},"contentDetails":{"duration":length}}
        started={"actualStartTime":"2026-12-12T10:00:00Z"}
        ended={**started,"actualEndTime":"2026-12-12T10:45:00Z"}
        videos=[video("a","live",started),video("b","upcoming"),video("c","none",started),
                video("d","none",ended),video("e","none"),video("f","none",ended,"PT0S"),
                video("g","none",public=False),video("h","none")]
        api=Mock(return_value={"items":videos})
        updates={}
        with patch.dict(b.os.environ, {"YOUTUBE_API_KEY":"test"}), patch.object(b,"soop_live",return_value=[]), \
             patch.object(b,"with_checkpoint",return_value=api), patch.object(b,"match_ids",return_value={v["id"] for v in videos}):
            data=b.collect("live",{"items":[{"id":"yt:"+"h"*11}]},recent=updates)
        self.assertEqual(api.call_count,1)
        self.assertEqual(api.call_args.args[0],"videos")
        self.assertEqual([r["id"] for r in data["items"]],["yt:"+"a"*11])
        self.assertEqual({k for k,v in updates.items() if v},{"yt:"+"d"*11,"yt:"+"e"*11})
        self.assertEqual(updates["yt:"+"d"*11]["endedAt"],ended["actualEndTime"])

    def test_recent_preserves_verified_rows_on_soop_failure_and_merges_once(self):
        import broadcast_feed as feed
        from datetime import datetime
        now=datetime.now(b.KST)
        row={"id":"soop:123","event":"대회","date":now.date().isoformat()}
        other={**row,"id":"soop:456"}
        prior={"items":[row,other,{**row,"id":"soop:789","date":"2000-01-01"}]}
        with patch.object(feed,"previous",return_value=prior),patch.object(feed,"publish") as publish, \
             patch.object(b,"soop",side_effect=OSError):
            feed.publish_recent({other["id"]:None},now,[])
        filename,recent=publish.call_args.args
        self.assertEqual(filename,"broadcast-recent.json")
        self.assertEqual(recent["items"],[row])
        self.assertEqual(recent["errors"],["SOOP"])
        snapshot={"items":[other]}
        self.assertEqual(feed.include_recent(feed.include_recent(snapshot,recent),recent)["items"],[other,row])
        snapshot["checked"]=recent["checked"]
        self.assertIs(feed.include_recent(snapshot,recent),snapshot)


class LiveContinuityTest(unittest.TestCase):
    def test_dispatches_only_if_no_live_replacement(self):
        import broadcast_feed as feed
        active = {"id":42, "status":"in_progress", "event":"push"}
        other = {"id":43, "status":"queued", "event":"schedule"}
        for jobs, dispatch in (([{"name":"live","status":"queued"}], False),
                               ([{"name":"archive","status":"in_progress"}], True),
                               ([{"name":"live","status":"completed"}], True)):
            with self.subTest(jobs=jobs), patch.dict(feed.os.environ, {"GITHUB_RUN_ID":"42"}), patch.object(feed,"github") as api:
                api.side_effect = [{"workflow_runs":[active,other]}, {"jobs":jobs}, None]
                feed.queue_successor()
                self.assertEqual(api.call_count, 3 if dispatch else 2)
                if dispatch:
                    api.assert_called_with("actions/workflows/broadcasts.yml/dispatches", {"ref":"main","inputs":{"live_only":"true"}}, "POST")

    def test_freshness_counts_unpublished_intervals_and_clips_window(self):
        import broadcast_feed as feed
        from datetime import datetime, timezone
        iso = lambda stamp: datetime.fromtimestamp(stamp,timezone.utc).isoformat()
        previous = {"checked":iso(1000)}
        first = feed.freshness_window(previous, iso(1300), 1302)
        self.assertEqual(first, {"since":1000,"gaps":[[1180,1302]]})
        previous = {"checked":iso(1300),"freshness":first}
        self.assertEqual(feed.freshness_window(previous,iso(1380),1380), first)
        previous["checked"] = iso(87700)
        self.assertEqual(feed.freshness_window(previous,iso(87720),87720), {"since":1320,"gaps":[]})
