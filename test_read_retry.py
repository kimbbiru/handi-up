from datetime import datetime, timedelta
import os
import unittest
from unittest.mock import patch

import collection_updates as updates
import youtube_readonly as yt


class ReadRetry(unittest.TestCase):
    def setUp(self):
        self.now = datetime.fromisoformat("2026-12-28T15:47:20+09:00")
        self.reset = datetime.fromisoformat("2026-12-28T17:00:00+09:00")
        self.report = {"lastRegularWindow": updates.window_start(self.now)}
        self.reader = {"after": int(self.now.timestamp()),
                       "budget": {"day":"2026-12-27","data":yt.discovery.DAILY_DATA,
                                  "search":yt.discovery.DAILY_SEARCH}}
        self.atom = {"last":{"oauth":{"status":"paused"}}, "officialRead":self.reader}

    def mode(self, now):
        return updates.choose_mode("schedule", {"atom":self.atom}, self.report, now)

    def test_local_budget_and_once_at_next_scheduled_tick(self):
        self.assertEqual(self.mode(self.now),"skip")
        self.assertEqual(self.mode(self.reset - timedelta(seconds=1)),"skip")
        self.assertEqual(self.mode(self.reset),"resume")
        self.assertEqual(self.mode(self.reset + timedelta(minutes=9)),"resume")
        self.reader["budget"].update(day="2026-12-28", data=120)
        self.atom["last"]["oauth"]["status"] = "ok"
        self.assertEqual(self.mode(self.reset + timedelta(minutes=39)),"skip")
        self.assertEqual(self.mode(self.reset + timedelta(hours=5)),"regular")

    def test_rate_limit_or_feed_retry_does_not_ignore_budget(self):
        self.reader["after"] = int(self.reset.timestamp()) + 3600
        self.assertFalse(yt.resume_due(self.atom,self.reset))
        self.atom["last"].update(errors=1,checked=self.now.isoformat())
        self.assertEqual(self.mode(self.reset),"resume")
        self.assertFalse(yt.resume_due(self.atom,self.reset))
        self.assertTrue(yt.resume_due(self.atom,self.reset+timedelta(hours=1)))
        with patch.dict(os.environ,{yt.SECRET:"{}"}), patch.object(yt,"Reader") as reader:
            result = yt.run_optional({"atom":self.atom},{},[],set(),set(),self.reset)
            reader.assert_not_called()
        self.assertEqual(result["status"],"paused")
        self.assertEqual(datetime.fromisoformat(result["retryAt"]), self.reset+timedelta(hours=1))

    def test_search_cap_alone_does_not_block_data(self):
        self.reader["budget"]["data"] = 42
        self.assertEqual(self.mode(self.now),"resume")
        self.atom["last"]["oauth"]["status"] = "ok"
        self.assertEqual(self.mode(self.now),"skip")

    def test_summer_pacific_midnight(self):
        self.reader["budget"]["day"] = "2026-07-21"
        self.reader.pop("after")
        self.assertEqual(yt.read_retry_at(self.reader),
                         datetime.fromisoformat("2026-07-22T16:00:00+09:00").timestamp())
