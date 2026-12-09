import unittest
from unittest.mock import Mock

from dangumap import apply_reviews, collect, detail, event_path, link_editions
from tournament_notices import MAP


class DangumapTests(unittest.TestCase):
    url = MAP.rstrip("/") + "/20261205-여성대회/"
    html = """<h1>여성 3쿠션 대회</h1><h2>다른 일정 추천</h2><div>추천</div>
    <table><tr><th>일시</th><td>2026년 12월 5일 (토)</td></tr>
    <tr><th>참가비</th><td>2인 팀당 80,000원</td></tr></table>
    <h2>경기 방식</h2><ul><li>12월 5일(토)~6일(일) 이틀</li>
    <li>전국 순수 동호인(등록 선수 제외)</li></ul>
    <h2>참가 접수</h2><ul><li>12월 3일 대진 추첨</li></ul>
    <a href="https://organizer.example/notice">공고 원문 보기</a>
    <img alt="대회 포스터" src="https://organizer.example/poster.jpg">"""

    def test_facts_keep_units_and_separate_draw_from_deadline(self):
        row = detail(self.html, self.url)
        self.assertEqual(row["end"], "2026-12-06")
        self.assertEqual(row["fee"], "2인 팀당 80,000원")
        self.assertIn("등록 선수 제외", row["eligibility"])
        self.assertEqual(row["originalNoticeUrl"], "https://organizer.example/notice")
        self.assertEqual(row["posterUrl"], "https://organizer.example/poster.jpg")
        self.assertNotIn("entryUntil", row)
        dated = detail(self.html.replace("12월 3일 대진 추첨", "12월 3일 18시까지 신청"), self.url)
        self.assertEqual(dated["entryUntil"], "2026-12-03")
        self.assertEqual(dated["deadlineSource"], self.url)
        self.assertNotIn("entryState", dated)

    def test_repeat_and_failed_reads_preserve_rows(self):
        self.assertTrue(event_path(self.url))
        index = f'<a href="{self.url}">대회</a>' * 2
        fetch = Mock(side_effect=[index, self.html])
        prior = collect("2026-12-07", {}, fetch)
        self.assertEqual(len(prior["items"]), 1)
        self.assertEqual(fetch.call_count, 2)
        cached = collect("2026-12-07", prior, Mock(side_effect=[index]))
        self.assertEqual(cached["items"], prior["items"])
        partial = collect("2026-12-08", prior, Mock(side_effect=[index, OSError()]))
        self.assertTrue(partial["partial"])
        self.assertEqual(partial["items"], prior["items"])
        self.assertEqual(partial["checked"], prior["checked"])

    def test_review_must_match_edition_and_must_not_reuse_an_old_cutoff_time(self):
        event = detail(self.html, self.url)
        event.update(entryUntil="2026-12-02", entryDeadline="2026-12-02T12:00:00+09:00")
        other = dict(event, start="2027-12-05")
        review = {"start": event["start"], "entryUntil": "2026-12-04", "deadlineSource": "https://example.org/poster"}
        apply_reviews({"items": [event, other]}, {event_path(self.url): review})
        self.assertEqual(event["entryUntil"], "2026-12-04")
        self.assertNotIn("entryDeadline", event)
        self.assertEqual(other["entryUntil"], "2026-12-02")

    def test_shared_rules_do_not_match_a_different_date(self):
        row = detail(self.html, self.url)
        other = dict(row, start="2026-12-06", url="https://organizer.example/day2")
        calendar = {"당구맵": {"items": [row]}, "파두스": {"items": [other]}}
        link_editions(calendar)
        self.assertNotIn("matchedUrls", row)
        other["start"] = row["start"]
        link_editions(calendar)
        self.assertEqual(row["matchedUrls"], [other["url"]])
