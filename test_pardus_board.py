from datetime import date, datetime, timezone
import unittest

from briefing import PARDUS_DATE, PARDUS_NOTICES, pardus_board, pardus_date


class PardusBoardTest(unittest.TestCase):
    today = date(2026, 12, 10)

    def article(self, aid, day, title, menu=265):
        timestamp = datetime(2026, 12, day, tzinfo=timezone.utc).timestamp()
        return {"type": "ARTICLE", "item": {"articleId": aid, "subject": title,
                "menuId": menu, "writeDateTimestamp": int(timestamp * 1000)}}

    def test_pages_pinned_posts_and_followups(self):
        pin = self.article(1, 1, "여성 당구 대회")
        pages = iter([[self.article(200-i, 9, "개인전") for i in range(50)],
                      [self.article(150-i, 8, "스카치 대회") for i in range(50)],
                      [self.article(80, 7, "12월 18일 동호인 대회"), self.article(79, 7, "25이하 대진표"),
                       self.article(78, 7, "모두 응원 부탁드립니다"), pin]])
        def load(url):
            if url == PARDUS_NOTICES:
                return [dict(pin, type="CAFE_MAIN_NOTICE"), self.article(2, 1, "타 게시판 대회", 47)]
            return next(pages)
        posts, candidates, complete = pardus_board(self.today, {}, load)
        self.assertTrue(complete)
        self.assertTrue(posts[0]["pinned"])
        self.assertEqual(len(posts), 103)
        self.assertEqual({p["postId"] for p in posts if p["postId"] < 100}, {1, 79, 80})
        self.assertIn(80, {p["articleId"] for p in candidates})
        self.assertNotIn(79, {p["articleId"] for p in candidates})

    def test_partial_list_preserves_prior_public_posts(self):
        def fail(url):
            raise OSError("unavailable")
        old = [{"postId": 7, "name": "공고", "posted": "2026-12-01"}]
        posts, _, complete = pardus_board(self.today, {"boardPosts": old}, fail)
        self.assertFalse(complete)
        self.assertEqual(posts, old)

    def test_short_date_requires_matching_weekday(self):
        def parse(title):
            return pardus_date(PARDUS_DATE.search(title), self.today)
        self.assertEqual(parse("(01/16) 토요일"), "2027-01-16")
        self.assertIsNone(parse("(01/16) 일요일"))
