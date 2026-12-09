import unittest
from datetime import date, datetime, timedelta
from unittest.mock import patch

import collection_updates as updates
import youtube_history_api as api


class CollectionUpdatesTest(unittest.TestCase):
    def test_other_scheduled_ticks_recover_only_due_work(self):
        now = datetime.fromisoformat("2026-12-08T12:09+09:00")
        report = {"lastRegularWindow": updates.window_start(now),
                  "menus": {"social": {"checked":"2026-12-08T10:47+09:00"}}}
        self.assertEqual(updates.scheduled_plan({}, report, {"news":["큐스포츠"]}, now),
                         ("auxiliary", True, "retry"))
        report["menus"]["social"]["checked"] = now.isoformat()
        self.assertEqual(updates.scheduled_plan({}, report, {}, now), ("skip", False, "skip"))
        self.assertEqual(updates.scheduled_plan({}, report, {}, now+timedelta(hours=7)), ("regular", True, "full"))

    def test_queued_recovery_retries_failed_sources_only_once_per_tick(self):
        now = datetime.fromisoformat("2026-12-10T07:38+09:00")
        report = {"lastRegularWindow": updates.window_start(now),
                  "menus": {"social": {"checked": now.isoformat()}, "news": {"checked": "2026-12-09T22:10+00:00"}}}
        failed = {"news": ["큐스포츠"]}
        self.assertEqual(updates.scheduled_plan({}, report, failed, now), ("skip", False, "skip"))
        self.assertEqual(updates.scheduled_plan({}, report, failed, now + timedelta(minutes=1)),
                         ("auxiliary", False, "retry"))
        self.assertEqual(updates.scheduled_plan({}, report, {"calendar": ["KBF"]}, now),
                         ("auxiliary", False, "retry"))

    def test_legacy_window_finishes_before_new_schedule_boundary(self):
        report={"windows":[{"start":"2026-12-08T03:17+09:00"}]}
        for minute, expected in [(22,"03:17"),(23,"09:23")]:
            self.assertIn(expected,updates.window_start(datetime.fromisoformat(f"2026-12-08T09:{minute}+09:00"),report))

    def test_push_recovers_an_overdue_regular_window_only_once(self):
        now=datetime.fromisoformat("2026-12-09T03:25+09:00")
        report={"lastRegularWindow":"2026-12-08T21:17+09:00"}
        self.assertEqual(updates.choose_mode("push",{},report,now),"regular")
        report["lastRegularWindow"]=updates.window_start(now)
        self.assertEqual(updates.choose_mode("push",{},report,now),"publish")

    def test_recovered_formats_still_require_lesson_content(self):
        from lesson_history import is_team_league_clip, relevant
        clip="앞돌리기 포지션 플레이로 깔끔하게 3득점하며 2세트를 마무리하는 사카이![웰컴저축은행 PBA 팀리그 2023-2024] 1라운드"
        self.assertFalse(relevant(clip,"PBA TV"))
        self.assertFalse(is_team_league_clip("앞돌리기 득점 원리 해설 [PBA 팀리그 2023-2024]","PBA TV"))
        self.assertFalse(is_team_league_clip(clip,"당구레슨"))

    def test_pre_extension_standard_videos_and_unknown_modern_formats(self):
        self.assertEqual(api.lesson_format("",61,date(2024,10,14)),"long")
        self.assertEqual(api.lesson_format("",60,date(2024,10,14)),"")
        self.assertEqual(api.lesson_format("",180,date(2024,10,15)),"")
        self.assertEqual(api.lesson_format("short",80,date(2024,10,15)),"short")

    def test_saved_format_backlog_is_rechecked_in_batches(self):
        first,second="aaa12345678","bbb12345678"
        state={"official":{"awaitingFormat":{first:"old",second:"old"}}, "pending":{}}
        library={}
        def response(_,endpoint,**params):
            if endpoint=="playlistItems":
                return {"items":[]}
            self.assertEqual(endpoint,"videos")
            return {"items":[{"id":vid,"snippet":{"publishedAt":"2020-06-01T00:00:00Z",
                              "title":"3쿠션 레슨","channelTitle":"당구","channelId":"old"},
                              "status":{"privacyStatus":"public"},"contentDetails":{"duration":duration},
                              "statistics":{"viewCount":"0"}} for vid,duration in [(first,"PT2M"),(second,"PT30S")]]}
        with patch.object(api,"get",side_effect=response) as calls:
            for _ in range(2):
                api.run("test",state,library,{},set(),date(2016,12,9),date(2026,12,9),lambda *_:True,[],lambda:None,discover_recent=False)
            self.assertEqual(sum(call.args[1]=="videos" for call in calls.call_args_list),1)
        self.assertEqual(library[first]["format"],"long")
        self.assertEqual(set(state["official"]["awaitingFormat"]),{second})
        self.assertEqual(state["official"]["lastFormatReview"]["resolved"],1)

    def test_official_division_requires_matching_event_name(self):
        from briefing import attach_entry_division
        row={"name":"도쿄 오픈"}
        html="<th>대회명</th><td>다른 오픈(전문체육)</td>"
        attach_entry_division(row,html)
        self.assertNotIn("audiences",row)
        attach_entry_division(row,html.replace("다른","도쿄"))
        self.assertEqual(row["audiences"],["선수 출전"])

    def test_dense_month_splits_into_days_including_leap_day(self):
        dense={"search/2024/q":True,"search/2024/q/02":True}
        jobs=api.historical_search_jobs(date(2024,2,28),date(2024,3,1),["q"],dense)
        days=[(key,start,end) for key,_,start,end in jobs if key.count("/")==4]
        self.assertEqual([key[-2:] for key,_,_ in days],["28","29"])
        self.assertTrue(all(start==end for _,start,end in days))

    def test_exact_format_membership_rejects_wrong_ids_and_conflicts(self):
        channel="UC"+"z"*22
        vid="aaa12345678"
        def lookup(valid):
            def request(endpoint,**params):
                pid=params["playlistId"]
                self.assertEqual((endpoint,params["videoId"]),("playlistItems",vid))
                if pid.startswith("UULF") and valid=="missing":
                    raise api.ApiError("playlistNotFound")
                found=vid if valid=="both" or pid.startswith("UUSH") else "bbb12345678"
                return {"items":[{"snippet":{"resourceId":{"videoId":found},"playlistId":pid}}]}
            return api.playlist_form(request,vid,channel)
        self.assertEqual(lookup("one"),"short")
        self.assertEqual(lookup("both"),"")
        self.assertEqual(lookup("missing"),"short")

    def test_ocr_only_attributes_image_text(self):
        import history_thumbnails as thumbnails
        import io
        import subprocess
        row={"thumbnailUrl":"https://i.ytimg.com/test","shots":[],"topics":["당점"]}
        with patch.object(thumbnails,"urlopen",return_value=io.BytesIO(bytes.fromhex("ffd8"))), \
             patch.object(thumbnails.subprocess,"run",return_value=subprocess.CompletedProcess([],0,"두께".encode())):
            self.assertTrue(thumbnails.inspect(row))
        self.assertEqual(row["thumbnailEvidence"],{"tags":["두께"],"url":row["thumbnailUrl"]})
        self.assertIn("당점",row["topics"])

    def test_thumbnail_formats_and_size_limit(self):
        import io
        import subprocess
        import history_thumbnails as thumbnails
        for data, accepted in [(bytes.fromhex("89504e470d0a1a0a"),True),
                               (b"RIFF1234WEBP",True),(b"RIFF1234WAVE",False),
                               (b"RIFF1234WEBP"+bytes(2_000_000),False)]:
            row={"thumbnailUrl":"https://i.ytimg.com/example"}
            with patch.object(thumbnails,"urlopen",return_value=io.BytesIO(data)), \
                 patch.object(thumbnails.subprocess,"run",return_value=subprocess.CompletedProcess([],0,b"")) as run, \
                 patch.object(thumbnails.c,"use_ocr"):
                self.assertEqual(thumbnails.inspect(row),accepted)
                self.assertEqual(run.called,accepted)

    def test_entry_detail_requires_known_numeric_identifiers(self):
        import briefing
        row="<tr><td>1</td><td>도쿄 오픈</td><td>도쿄</td><td>2027.01.16 ~ 2027.01.17</td><td>26.11.26 00:00 ~ 12.23 23:00</td><td>{}</td></tr>"
        detail,=briefing.entry_board(row.format("""<button onclick="fnEventInfo('42','202700001')">모집중</button>"""))
        self.assertTrue(detail["entryUrl"].endswith("classCd=42&toCd=202700001"))
        portal,=briefing.entry_board(row.format("모집중"))
        self.assertEqual(portal["entryPortal"],briefing.ENTRY_BOARD)
        self.assertNotIn("entryUrl",portal)

    def test_six_hour_boundaries_and_id_counts(self):
        start = "2026-12-08T03:23+09:00"
        now = datetime.fromisoformat(start)
        self.assertEqual(updates.window_start(now), start)
        self.assertEqual(updates.window_start(now - timedelta(seconds=1)), "2026-12-07T21:23+09:00")
        report = {"windows": []}
        seen = set()
        after = {"old": "short", "new": "long"}
        updates.add_window(report, start, {"old", "removed"}, after, start, "limited", seen=seen)
        updates.add_window(report, start, set(after), {**after, "resumed": "short"}, start, "checked", seen=seen)
        updates.add_window(report, start, set(after) | {"resumed"}, after, start, "checked", seen=seen)
        self.assertEqual([(r["short"], r["long"]) for r in report["windows"]], [(1, 1)])
        updates.add_window(report, start, {"old"}, after, start, "limited", seen=seen)
        self.assertEqual(report["windows"][0]["long"], 1)
        tomorrow = now + timedelta(hours=6)
        updates.add_window(report, updates.window_start(tomorrow), {"old"}, after, start, "checked", seen=seen)
        self.assertEqual((report["windows"][0]["short"], report["windows"][0]["long"]), (0,0))

    def test_added_video_evidence_keeps_first_format_and_legacy_totals(self):
        report={"windows":[{"start":"slot","short":1,"long":2}]}
        seen={"legacy"}
        updates.add_window(report,"slot",{"legacy"},{"a":"short","b":"long"},"now","checked",seen=seen)
        updates.add_window(report,"slot",set(),{"a":"long","b":"long"},"later","checked",seen=seen)
        row=report["windows"][0]
        self.assertEqual(row["addedIds"],{"short":["a"],"long":["b"]})
        self.assertEqual((row["short"],row["long"]),(2,3))

    def test_window_keeps_separate_verified_run_links(self):
        report={"windows":[]}
        for source, run in [("schedule","100"),("push","101"),("schedule","102"),("schedule","bad")]:
            updates.add_window(report,"slot",set(),{},"now","checked",seen=set(),event=source,run_id=run)
        runs=report["windows"][0]["lastRuns"]
        self.assertEqual({k:v["id"] for k,v in runs.items()},{"schedule":"102","push":"101"})

    def test_upload_history_gets_a_turn_before_second_format_pages(self):
        jobs=[("short","short"),("long","long"),("uploads","")]
        self.assertEqual(api.next_playlist(jobs,{"short":3,"long":1}),("uploads",""))
        self.assertTrue(api.next_playlist(jobs,{})[1])

    def test_existing_lessons_gain_cue_tip_topic(self):
        import collect
        row={"title":"상단 원팁으로 뒤돌리기", "tagReview":"ocr","topics":["스트로크"],"shots":[]}
        for _ in range(2):
            collect.supplement_title_shots(row)
        self.assertEqual(row["topics"],["스트로크","당점"])

    def test_gate_waits_until_due_and_handles_missed_regular_slot(self):
        now = datetime.fromisoformat("2026-12-08T03:25+09:00")
        report = {"lastRegularWindow": updates.window_start(now)}
        state = {"official": {"cooldowns": {"search": {"until": (now+timedelta(minutes=10)).isoformat()}}}}
        self.assertEqual(updates.choose_mode("schedule", state, report, now), "skip")
        self.assertEqual(updates.choose_mode("schedule", state, report, now+timedelta(minutes=10)), "resume")
        self.assertEqual(updates.choose_mode("schedule", state, report, now+timedelta(hours=7)), "regular")
        self.assertEqual(updates.choose_mode("push", {}, report, now), "publish")

    def test_server_retry_header_and_independent_endpoint(self):
        now = datetime.fromisoformat("2026-12-08T03:00+09:00")
        self.assertEqual(api.resume_time("429", "900", 3, now), now + timedelta(minutes=15))
        self.assertEqual(api.resume_time("429", "Mon, 07 Dec 2026 18:30:00 GMT", 1, now), now + timedelta(minutes=30))
        state = {}
        request = api.with_checkpoint("test", state)
        with patch.object(api, "get", side_effect=[api.ApiError("429", "900"), {"items": []}]) as get:
            with self.assertRaises(api.ApiError):
                request("search")
            with self.assertRaises(api.ApiError):
                request("search")
            self.assertEqual(request("videos"), {"items": []})
            self.assertEqual(get.call_count, 2)
            self.assertIn("search", state["cooldowns"])

    def test_resume_uses_failed_page_token_and_retains_pending_ids(self):
        key = "search/2026/carom"
        state = {"official":{"pages":{key:"next-50"}}, "pending":{}, "rejected":[]}
        library, rejected, calls = {}, set(), []
        def run(upper=date(2026,12,8)):
            api.run("test", state, library, {}, rejected, date(2026,1,1), upper,
                    lambda *_: True, ["carom"], lambda: None, discover_recent=False)
        def limited(_, endpoint, **params):
            calls.append(params.get("pageToken"))
            raise api.ApiError("rateLimitExceeded", "900")
        with patch.object(api, "get", side_effect=limited):
            run()
        self.assertEqual(calls, ["next-50"])
        self.assertEqual(state["official"]["pages"][key], "next-50")
        wait = state["official"]["cooldowns"]["search"]
        wait["until"] = (datetime.now(updates.KST)-timedelta(seconds=1)).isoformat()
        vid = "aaa12345678"
        def restored(_, endpoint, **params):
            if endpoint == "search":
                self.assertEqual(params["pageToken"], "next-50")
                self.assertEqual(params["publishedBefore"],"2026-12-09T00:00:00+09:00")
                return {"items":[{"id":{"videoId":vid},"snippet":{"title":"3쿠션 레슨","channelTitle":"당구"}}]}
            self.assertEqual(endpoint, "videos")
            return {"items":[{"id":vid, "snippet":{"title":"3쿠션 레슨","channelTitle":"당구","channelId":"test",
                    "publishedAt":"2026-06-01T01:00:00Z"}, "status":{"privacyStatus":"public"},
                    "contentDetails":{"duration":"PT5M"}}]}
        with patch.object(api, "get", side_effect=restored):
            run(date(2026,12,9))
        self.assertFalse(state["official"]["pages"][key])
        self.assertFalse(state["official"]["cooldowns"])
        progress=state["official"]["historicalProgress"]
        self.assertEqual(progress["pagesRead"],1)
        self.assertEqual(progress["lastResume"]["query"],"carom")
        self.assertTrue(progress["lastResume"]["finished"])
        self.assertEqual(library[vid]["format"], "long")

    def test_history_coverage_includes_unstarted_and_dense_months(self):
        cid = "UC" + "a"*22
        year = "search/2025/당구 3쿠션 레슨"
        state = {"official":{"denseSearch":{year:True}, "channels":{cid:"연습"},
                 "pages":{year:False, year+"/01":"next", "UU"+cid[2:]:False}}}
        result = updates.history_coverage(state, date(2026,12,8))
        self.assertEqual(len(result["years"]), 11)
        self.assertEqual(result["years"]["2025"], {"total":26,"done":1,"started":1})
        self.assertEqual(result["channels"], [{"name":"연습","total":3,"done":1,"started":0,
            "playlists":{"uploads":"ended","short":"pending","long":"pending"}}])
        state["official"]["missingPlaylists"]={"UU"+cid[2:]:True}
        channel=updates.history_coverage(state,date(2026,12,8))["channels"][0]
        self.assertEqual(channel["playlists"]["uploads"],"unavailable")
        self.assertEqual((channel["done"],channel["unavailable"],channel["total"]),(0,1,3))

    def test_pending_query_reports_frozen_search_dates_without_tokens(self):
        from lesson_history import QUERIES
        task="search/2024/"+QUERIES[0]
        state={"official":{"pages":{task:"private-page-token"},"searchWindows":{task:["2024-02-01","2024-04-01"]}}}
        self.assertEqual(updates.history_coverage(state,date(2026,12,9))["resumeQueue"],
                         [{"query":QUERIES[0],"start":"2024-02-01","end":"2024-03-31"}])

    def test_only_completed_regular_passes_record_regular_trigger(self):
        report={"windows":[]}
        for event,regular in [("push",True),("schedule",False),("workflow_dispatch",True)]:
            updates.add_window(report,"slot",set(),{},"now","checked",seen=set(),event=event,run_id="421",regular=regular)
        self.assertEqual(set(report["windows"][0]["regularRuns"]),{"push","workflow_dispatch"})
        self.assertIn("schedule",report["windows"][0]["lastRuns"])

    def test_no_english_terms_in_existing_titles(self):
        from collect import supplement_title_shots
        for title in ["노 잉글리시 투뱅크","노잉글리쉬 시스템","무시네루"]:
            row={"title":title,"shots":[],"topics":[]}
            supplement_title_shots(row)
            self.assertIn("회전",row["topics"])
            self.assertIn("무회전",row["topics"])

    def test_thickness_tag_in_archived_titles(self):
        from collect import supplement_title_shots
        for title,expected in [("얇은 끌어 뒤돌려치기",True),("두꺼운 뒤돌리기",True),("35와 1/2 시스템",False)]:
            row={"title":title,"topics":[],"shots":[]}
            supplement_title_shots(row)
            self.assertEqual("두께" in row["topics"],expected)

    def test_scotch_notice_keeps_its_own_fee_and_application_method(self):
        from briefing import gyeonggi_notice, GYEONGGI_NOTICE
        page="""<th>대회기간</th><td>2026-12-09 ~ 2026-12-12</td><th>대회명</th><td>3쿠션</td>
        <th>장소</th><td>시흥</td><th>신청기간</th><td>2026-11-01 ~ 2026-11-30</td>
        <tr><td>캐롬 3쿠션 등록선수</td><td>30,000 원</td></tr>
        생활체육선수부 3쿠션 스카치 2026.12.12 폐회식 동호인선수 마감 12월 1일
        네이버밴드 빌리존당구대회에서 참가신청 후 계좌입금"""
        pro, club=gyeonggi_notice(page)
        self.assertEqual(pro["fee"],"1인 30,000원")
        self.assertNotIn("fee",club)
        self.assertIn("빌리존당구대회",club["entryNote"])
        self.assertEqual(club["deadlineSource"],GYEONGGI_NOTICE)

    def test_missing_metric_and_hidden_video_are_retried_without_erasing_values(self):
        rows = {"a":{"id":"a","views":7,"viewsChecked":"2026-12-08"},
                "b":{"id":"b","seconds":10}, "c":{"id":"c","seconds":15}}
        def request(endpoint, **params):
            self.assertEqual(set(params["id"].split(",")), set(rows))
            return {"items":[{"id":"a","contentDetails":{"duration":"PT42S"}},
                             {"id":"c","statistics":{}}]}
        api.refresh_metrics(request,rows,{},date(2026,12,8))
        self.assertEqual((rows["a"]["views"],rows["a"]["seconds"]), (7,42))
        self.assertEqual(rows["b"]["metricsStatus"],"noResult")
        self.assertEqual(rows["c"]["metricsStatus"],"missingFields")
        api.refresh_metrics(lambda *a, **k:self.fail("duplicate retry"),rows,{},date(2026,12,8))
        api.refresh_metrics(lambda *a, **k:{"items":[{"id":"b","statistics":{"viewCount":"0"}}]},rows,{},date(2026,12,9))
        self.assertEqual(rows["b"]["views"],0)
        self.assertNotIn("metricsStatus",rows["b"])

    def test_stale_public_count_is_preserved_without_requerying_same_day(self):
        item = {"id":"a","seconds":15,"views":0,"viewsChecked":"2026-08-01"}
        calls = []
        def hidden(endpoint, **params):
            calls.append(params["id"])
            return {"items":[{"id":"a","statistics":{}}]}
        for day in (8, 8, 9):
            api.refresh_metrics(hidden, {"a":item}, {}, date(2026,12,day))
        self.assertEqual(calls, ["a","a"])
        self.assertEqual((item["views"],item["viewsChecked"]), (0,"2026-08-01"))
        self.assertEqual(item["viewsStatus"],"previous")
        api.refresh_metrics(lambda *a,**kw:{"items":[{"id":"a","statistics":{"viewCount":"0"}}]},
                            {"a":item},{},date(2026,12,10))
        self.assertNotIn("viewsStatus",item)

    def test_backfill_shot_aliases_without_overwriting_ocr_or_manual_tags(self):
        import collect
        row={"title":"빈 쿠션과 2뱅 뒤로 돌리기", "shots":["리버스"], "topics":["회전"], "tagReview":"ocr"}
        for _ in range(2):
            collect.supplement_title_shots(row)
        self.assertEqual(row["shots"],["리버스","뒤돌리기","뱅크샷"])
        self.assertEqual(row["topics"],["회전"])
        row.update(tagReview="manual",shots=[])
        collect.supplement_title_shots(row)
        self.assertFalse(row["shots"])

    def test_archived_thumbnail_without_api_image_is_reviewable(self):
        from history_thumbnails import review_url
        self.assertEqual(review_url({"id":"aaa12345678","remoteThumb":True}),
                         "https://i.ytimg.com/vi/aaa12345678/hqdefault.jpg")
        self.assertEqual(review_url({"id":"../x","remoteThumb":True}),"")
        self.assertEqual(review_url({"id":"aaa12345678"}),"")
