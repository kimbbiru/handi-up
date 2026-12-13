import unittest
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import briefing
import social


class FeedRecoveryTest(unittest.TestCase):
    def test_open_organizer_notice_discovered_from_board(self):
        board = '<tr><td><a href="competition_view.php?bc_id=430&amp;">포천 3쿠션</a></td><td>신청가능</td></tr>'
        detail = "".join("<tr><th>"+k+"</th><td>"+v+"</td></tr>" for k,v in
                         [("대회명","포천 3쿠션"),("장소","포천체육관"),("주최","포천시체육회"),
                          ("대회기간","2026-12-21 ~ 2026-12-22"),("신청기간","2026-11-26 00시 ~ 2026-12-14 23시")])
        url = "https://www.gbpa.or.kr/gbpa/competition_view.php?bc_id=430"
        with patch.object(briefing,"read",side_effect={briefing.GYEONGGI_BOARD:board,briefing.GYEONGGI_NOTICE:detail,url:detail}.__getitem__):
            feed=briefing.gyeonggi_calendar("2026-12-09",{})
        row=next(r for r in feed["items"] if r["url"]==url)
        self.assertEqual((row["entryDeadline"],row["entryState"],row["region"]),("2026-12-14T23:00:00+09:00","open","경기"))

    def test_closed_registration_remains_visible_until_event_ends(self):
        board='<tr><td><a href="competition_view.php?bc_id=427&amp;">제천 3쿠션</a></td><td>26-12-16 ~ 26-12-20</td><td>마감</td></tr>'
        url="https://www.gbpa.or.kr/gbpa/competition_view.php?bc_id=427"
        detail="".join("<tr><th>"+k+"</th><td>"+v+"</td></tr>" for k,v in [
            ("대회명","제천 3쿠션"),("장소","제천체육관"),("대회기간","2026-12-16 ~ 2026-12-20"),
            ("신청기간","2026-11-09 00시 ~ 2026-11-30 14시")])
        with patch.object(briefing,"read",side_effect={briefing.GYEONGGI_BOARD:board,briefing.GYEONGGI_NOTICE:detail,url:detail}.__getitem__):
            rows=briefing.gyeonggi_calendar("2026-12-09",{})["items"]
        self.assertEqual(next(r for r in rows if r["url"]==url)["entryState"],"closed")

    def test_named_billiards_systems_in_bilingual_titles(self):
        from collect import tags,TOPICS
        for t in ("Plus System","half system","Billiards Systems","파이브 & 하프"):
            self.assertIn("시스템",tags(t,TOPICS))
        for t in ("Operating system update","Sound system","System requirements"):
            self.assertNotIn("시스템",tags(t,TOPICS))

    def test_tuzul_system_matches_titles_and_thumbnail_text(self):
        from collect import TOPICS, tags, supplement_title_shots, use_ocr
        for name in ("튀줄", "튀즐", "튜줄", "튜즐", "TUZUL", "Tüzül", "투즐", "투줄 시스템"):
            with self.subTest(name=name):
                item = {"title": name, "shots": [], "topics": ["종합 레슨"]}
                supplement_title_shots(item)
                use_ocr(item, "튜 즐 시 스 템")
                self.assertEqual(item["topics"], ["시스템", "튀줄 시스템"])
                self.assertIn("튀줄 시스템", tags(name, TOPICS))
        for title in ("플러스투 줄 수 있는 최대회전", "격자시스템", "하프 시스템"):
            self.assertNotIn("튀줄 시스템", tags(title, TOPICS))

    def test_system_spellings_are_shared_and_unambiguous(self):
        from collect import SYSTEM_TAGS, system_tags
        for label, aliases in SYSTEM_TAGS.items():
            for term in (label, *aliases):
                with self.subTest(term=term):
                    self.assertEqual(system_tags(term), [label])
        for text in ("파이브 앤 하프 시스템", "5 & Half System", "F&H 응용"):
            self.assertEqual(system_tags(text), ["파이브앤하프 시스템"])
        self.assertEqual(system_tags("하프 시스템과 파이브앤하프"), ["하프 시스템", "파이브앤하프 시스템"])
        self.assertEqual(system_tags("플러스투 #플러스2 #Plus Two"), ["플러스투 시스템"])
        self.assertEqual(system_tags("접시 시스템(플레이트 시스템)"), ["접시 시스템"])
        self.assertEqual(system_tags("35와 2분의 1 시스템"), ["35와 1/2 시스템"])
        self.assertEqual(system_tags("터키 시스템(2/3시스템)"), ["2/3 시스템"])
        self.assertEqual(system_tags("하프타임, 15점, 7번 테이블, 115시스템"), [])

    def test_named_systems_supplement_existing_lessons_and_ocr(self):
        from collect import supplement_title_shots, use_ocr
        item = {"title":"기본기 #플러스 2", "topics":["종합 레슨"], "shots":[]}
        supplement_title_shots(item)
        for _ in range(2):
            use_ocr(item, "플러스투 시스템과 S I D System")
        self.assertEqual(item["topics"].count("플러스투 시스템"), 1)
        self.assertIn("시드 시스템", item["topics"])
        self.assertIn("시스템", item["topics"])

    def test_partial_thumbnail_does_not_duplicate_system_suffix(self):
        from collect import use_ocr
        item = {"shots": [], "topics": ["파이브앤하프 시스템"]}
        evidence = use_ocr(item, "하프 시스템 + 플러스 2")
        self.assertNotIn("하프 시스템", evidence)
        self.assertNotIn("하프 시스템", item["topics"])
        self.assertIn("플러스투 시스템", item["topics"])
        self.assertNotIn("종합 레슨", item["topics"])

    def test_offline_detail_keeps_dates_without_renewing_old_open_status(self):
        saved={"items":[{"name":"공고","url":briefing.GYEONGGI_NOTICE,"entryState":"open","end":"2026-12-22"}]}
        board='<tr><td><a href="competition_view.php?bc_id=429&amp;">공고</a></td><td>신청가능</td></tr>'
        with patch.object(briefing,"read",side_effect=[board,OSError("unavailable")]):
            feed=briefing.gyeonggi_calendar("2026-12-09",saved)
        self.assertTrue(feed["partial"])
        self.assertEqual(feed["items"][0]["entryState"],"unknown")
        self.assertEqual(feed["items"][0]["end"],"2026-12-22")

    def test_curated_token_restarts_and_filters_child_videos(self):
        from youtube_history_api import ApiError,curated_candidates
        seen=[]
        state={"sources":{"channel":{"token":"expired"}}}
        def request(endpoint,**params):
            if params.get("pageToken"):
                raise ApiError("invalidPageToken")
            if endpoint=="playlists":
                return {"items":[{"snippet":{"title":"당구 기초 강좌"},"id":"list"}]}
            return {"items":[{"snippet":{"title":t,"resourceId":{"videoId":t}}} for t in ("두께 레슨","경기 결과")]}
        curated_candidates(request,{"channel":"당구"},state,lambda title,owner:title=="두께 레슨",
                           lambda vid,_:seen.append(vid),datetime.now(timezone.utc))
        self.assertEqual(seen,["두께 레슨"])
        self.assertIsNone(state["sources"]["channel"]["token"])

    def test_failed_token_restart_preserves_checkpoint(self):
        from youtube_history_api import ApiError,curated_candidates
        state={"sources":{"channel":{"token":"expired"}}}
        def request(endpoint,**params):
            raise ApiError("invalidPageToken" if params.get("pageToken") else "quotaExceeded")
        with self.assertRaisesRegex(ApiError,"quotaExceeded"):
            curated_candidates(request,{"channel":"당구"},state,None,None,datetime.now(timezone.utc))
        self.assertEqual(state["sources"]["channel"],{"token":"expired"})

    def test_legacy_ocr_only_needs_evidence_once(self):
        from history_thumbnails import needs_evidence
        row=dict(thumbnailReviewed=True,tagReview="ocr",shots=["앞돌리기"])
        self.assertTrue(needs_evidence(row))
        self.assertFalse(needs_evidence(dict(row,thumbnailEvidenceChecked=True)))
        self.assertFalse(needs_evidence(dict(row,tagReview="manual")))

    def test_contact_point_height_is_tagged_only_with_a_cueing_context(self):
        from collect import tags, TOPICS, supplement_title_shots
        for title in ("중상단 무회전으로","하단 2 tip 뒤돌리기","중하단회전"):
            self.assertIn("당점",tags(title,TOPICS))
        for title in ("생중계 중단","하단 메뉴에서 확인","상단 카메라"):
            self.assertNotIn("당점",tags(title,TOPICS))
        row={"title":"중단 무회전","tagReview":"manual","topics":["연습법"]}
        supplement_title_shots(row)
        self.assertEqual(row["topics"],["연습법"])

    def test_customer_interviews_are_not_drills(self):
        from lesson_history import relevant
        for title in ("스크린당구연습기 BPS 구입 이유 (고객인터뷰)", "전문가용 당구레슨시스템 고객 사용 후기 및 인터뷰"):
            self.assertFalse(relevant(title,"당구 연습방"))
        self.assertTrue(relevant("3쿠션 당구연습기로 뒤돌리기 두께 연습하는 방법","당구 연습방"))

    def test_organizer_corrections_keep_the_same_pin_and_separate_scotch_dates(self):
        html = """<table><tr><th>대회명</th><td>의장배</td></tr>
        <tr><th>대회기간</th><td>2026-12-09 ~ 2026-12-11</td></tr>
        <tr><th>장소</th><td>시흥시당구아카데미</td></tr>
        <tr><th>신청기간</th><td>2026-11-11 00시 ~ 2026-11-30 23시까지</td></tr></table>
        생활체육선수부 3 쿠션 스카치 예선 2026.12.12. 본선 2026.12.13. 폐회식
        동호인선수 마감 12 월 01 일"""
        pro,club=briefing.gyeonggi_notice(html)
        self.assertEqual((club["start"],club["end"],club["entryUntil"]),("2026-12-12","2026-12-13","2026-12-01"))
        self.assertNotIn("entryDeadline",club)
        revised=html.replace("12-09","12-08").replace("23시","18시 30분").replace("시흥시당구아카데미","정정 장소")
        updated,scotch=briefing.gyeonggi_notice(revised)
        self.assertEqual((updated["start"],updated["place"],updated["entryDeadline"]),("2026-12-08","정정 장소","2026-11-30T18:30:00+09:00"))
        self.assertEqual(pro["url"],updated["url"])
        self.assertEqual(club["stableId"],scotch["stableId"])

    def test_public_posts_include_image_without_loading_article_pages(self):
        row = {"link":"https://cuesports.kr/lesson/","title":{"rendered":"당구"},
               "excerpt":{"rendered":"<p>요약</p>"},"date":"2026-12-08T10:00:00",
               "_embedded":{"wp:featuredmedia":[{"source_url":"https://cuesports.kr/photo.jpg"}]}}
        with patch.object(briefing, "read", return_value=json.dumps([row])) as read:
            result = briefing.articles("큐스포츠", briefing.PUBLISHERS["큐스포츠"], "now", {})
        self.assertEqual(read.call_count, 1)
        self.assertEqual(result["items"][0]["summary"],"요약")
        self.assertEqual(result["items"][0]["image"],"https://cuesports.kr/photo.jpg")

    def test_mk_uses_published_date_from_article(self):
        base, pattern = briefing.PUBLISHERS["MK빌리어드뉴스"]
        page = '<meta property="og:title" content="당구"><meta property="og:description" content="기사"><meta property="og:image" content="/picture.jpg"><li class="lasttime">기사입력:2026.12.08 09:19:13</li>'
        with patch.object(briefing, "read", side_effect=['<a href="/news/sports/123">기사</a>',page]):
            result = briefing.articles("MK빌리어드뉴스", (base,pattern), "now", {})
        self.assertEqual(result["items"][0]["date"],"2026-12-08")

    def test_retry_only_replaces_failed_source_after_success(self):
        old = {"checked":"old","items":[{"title":"saved"}]}
        data = {"news":{"큐스포츠":old,"빌리어즈":old},"calendar":{},"ranks":{},
                "failedSources":{"news":["큐스포츠"]}}
        with TemporaryDirectory() as folder, patch.object(briefing, "FILE", Path(folder)/"feed.js"), \
                patch.object(briefing, "articles") as fetch, patch.object(briefing, "ranking") as ranks:
            briefing.FILE.write_text(briefing.PREFIX+json.dumps(data)+";", encoding="utf8")
            def saved():
                return json.loads(briefing.FILE.read_text("utf8")[len(briefing.PREFIX):].strip().rstrip(";"))
            fetch.side_effect = OSError("source unavailable")
            briefing.main(True)
            self.assertEqual(saved()["news"], data["news"])
            self.assertEqual(saved()["failedSources"]["news"], ["큐스포츠"])
            fetch.side_effect = None
            fetch.return_value = {"checked":"new","items":[{"title":"new article"}]}
            briefing.main(True)
            self.assertEqual(saved()["failedSources"]["news"], [])
            self.assertEqual(saved()["news"]["빌리어즈"], old)
            self.assertEqual(saved()["attemptedSources"]["news"], ["큐스포츠"])
            ranks.assert_not_called()

    def test_publisher_rss_discovers_articles_with_korean_slugs(self):
        url = "https://cuesports.kr/%eb%8b%b9-test/"
        feed = f"<rss><channel><item><link>{url}</link></item><item><link>https://elsewhere.test/</link></item></channel></rss>"
        page = '<meta property="og:title" content="당구 뉴스"><meta property="og:description" content="요약"><meta property="og:image" content="/news.jpg">'
        with patch.object(briefing, "read", side_effect={"https://cuesports.kr/feed/":feed, url:page}.__getitem__):
            result = briefing.articles("큐스포츠", briefing.PUBLISHERS["큐스포츠"], "now", {"items":[]})
        self.assertEqual([row["url"] for row in result["items"]],[url])
        self.assertEqual(result["items"][0]["image"],"https://cuesports.kr/news.jpg")

    def test_rss_preview_survives_unavailable_article(self):
        url = "https://cuesports.kr/news/"
        feed = f"""<rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel><item>
        <title>당구</title><link>{url}</link><description>기사 요약</description>
        <pubDate>Mon, 07 Dec 2026 21:18:23 +0000</pubDate>
        <content:encoded><![CDATA[<img src="https://cuesports.kr/news.jpg">]]></content:encoded>
        </item></channel></rss>"""
        with patch.object(briefing, "read", side_effect=[OSError("unavailable"),feed]) as read:
            result = briefing.articles("큐스포츠", briefing.PUBLISHERS["큐스포츠"], "now", {})
        self.assertEqual(read.call_count, 2)
        self.assertEqual(result["items"][0]["date"], "2026-12-08")

    def test_instagram_retry_after_respects_provider_interval(self):
        now = datetime(2026,12,8,tzinfo=timezone.utc)
        for header, delta in [("7200",7200),(None,3600),("Tue, 08 Dec 2026 03:00:00 GMT",10800)]:
            self.assertEqual(social.instagram_retry_at(header,now),(now+timedelta(seconds=delta)).isoformat())
