import unittest
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import briefing
import social


class FeedRecoveryTest(unittest.TestCase):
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

    def test_instagram_retry_after_respects_provider_interval(self):
        now = datetime(2026,12,8,tzinfo=timezone.utc)
        for header, delta in [("7200",7200),(None,3600),("Tue, 08 Dec 2026 03:00:00 GMT",10800)]:
            self.assertEqual(social.instagram_retry_at(header,now),(now+timedelta(seconds=delta)).isoformat())
