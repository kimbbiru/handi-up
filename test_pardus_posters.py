from datetime import date
import unittest

from pardus_posters import extract
from briefing import apply_reviewed_editions


class PosterFieldsTest(unittest.TestCase):
    def fields(self, text):
        return extract(text, date(2026, 12, 7))

    def test_multiday_event_and_application_deadline(self):
        values = self.fields("일 시 : 2027년 1월 23일(토) ~ 24(일)\n"
                             "신 청 : 2026년 12월 21일(월) ~ 2027년 1월 15일(금) / 18시까지")
        self.assertEqual(values["start"], "2027-01-23")
        self.assertEqual(values["end"], "2027-01-24")
        self.assertEqual(values["entryDeadline"], "2027-01-15T18:00:00+09:00")

    def test_prizes_and_draw_are_not_entry_terms(self):
        values = self.fields("대회 일시 12월 13일(일) 오전 9시\n대진표 공지 12월 6일 17:00\n"
                             "1등 상금 700,000원\n참가비 팀당 6만원\n장소 빌라이크 당구클럽\n"
                             "개인핸디 18점 이상 / 합산 핸디 58점 이하")
        self.assertEqual(values, {"start":"2026-12-13","fee":"60,000원 (팀당)","place":"빌라이크 당구클럽",
                                  "individualMin":18,"teamMax":58})

    def test_poster_organizations_require_host_or_operator_label(self):
        values = self.fields("주 최 : 도봉구체육회\n주 관\n도봉구당구연맹\n후원 서울특별시당구연맹")
        self.assertEqual(values, {"posterOrganizer":"도봉구체육회","posterOperator":"도봉구당구연맹"})
        values = self.fields("주최 대전당구시니어회\n주관 대전캐롬연합회")
        self.assertEqual(values["posterOperator"], "대전캐롬연합회")
        self.assertFalse(self.fields("후원 서울특별시당구연맹\n문의 홍길동"))

    def test_no_cutoff_time_or_conflicting_price_inferred(self):
        values = self.fields("참가접수 마감일 12월 10일까지\n참가비 3만원\n참가비 5만원")
        self.assertEqual(values, {"entryUntil":"2026-12-10"})

    def test_verified_cancellation_and_nonconsecutive_divisions(self):
        cancellation = "https://cafe.naver.com/pardus/1991099"
        feed = {"items": [], "notices": [{"url": cancellation}]}
        apply_reviewed_editions(feed)
        rows = {row["postId"]: row for row in feed["items"]}
        self.assertFalse(feed["notices"])
        self.assertEqual(rows[1990170]["cancelledBy"], 1991099)
        self.assertEqual(rows[1990170]["entryState"], "closed")
        self.assertEqual(rows[1991332]["start"], "2026-12-20")
        self.assertEqual(rows[1974426]["end"], "2026-12-06")
        divisions = [rows[1990711], *rows[1990711]["otherDivisions"]]
        self.assertEqual([(r["start"], r["end"]) for r in divisions], [
            ("2026-12-19", "2026-12-20"), ("2026-12-21", "2026-12-22"),
            ("2026-12-25", "2026-12-27")])

    def test_reviewed_reposts_keep_pins_and_distinguish_draw_from_deadline(self):
        old = {"postId":1989688,"stableId":"saved-pin","start":"2026-12-18","end":"2026-12-18"}
        unrelated = {"url":"https://cafe.naver.com/pardus/9999999","name":"행신 옵티머스"}
        feed = {"items":[old],"notices":[unrelated, {"url":"https://cafe.naver.com/pardus/1988851"}]}
        apply_reviewed_editions(feed)
        self.assertEqual(feed["notices"], [unrelated])
        by_id = {r["postId"]:r for r in feed["items"]}
        self.assertEqual(by_id[1989688]["stableId"], "saved-pin")
        self.assertNotIn("entryUntil", by_id[1990270])
        self.assertEqual(by_id[1987061]["end"], "2027-01-10")
        self.assertEqual(by_id[1990170]["entryUntil"], "2026-12-09")
        self.assertEqual(by_id[1990170]["entryDeadline"], "2026-12-10T00:00:00+09:00")
        apply_reviewed_editions(feed)
        self.assertEqual(feed["items"], list(by_id.values()))


if __name__ == "__main__":
    unittest.main()
