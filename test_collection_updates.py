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

    def test_six_hour_boundaries_and_id_counts(self):
        start = "2026-12-08T03:17+09:00"
        now = datetime.fromisoformat(start)
        self.assertEqual(updates.window_start(now), start)
        self.assertEqual(updates.window_start(now - timedelta(seconds=1)), "2026-12-07T21:17+09:00")
        report = {"windows": []}
        after = {"old": "short", "new": "long"}
        updates.add_window(report, start, {"old", "removed"}, after, start, "limited")
        updates.add_window(report, start, set(after), {**after, "resumed": "short"}, start, "checked")
        updates.add_window(report, start, set(after) | {"resumed"}, after, start, "checked")
        self.assertEqual([(r["short"], r["long"]) for r in report["windows"]], [(1, 1)])
        tomorrow = now + timedelta(hours=6)
        updates.add_window(report, updates.window_start(tomorrow), set(after), after, start, "checked")
        self.assertEqual(report["windows"][0]["short"], 0)

    def test_gate_waits_until_due_and_handles_missed_regular_slot(self):
        now = datetime.fromisoformat("2026-12-08T03:20+09:00")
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
        def run():
            api.run("test", state, library, {}, rejected, date(2026,1,1), date(2026,12,8),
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
                return {"items":[{"id":{"videoId":vid},"snippet":{"title":"3쿠션 레슨","channelTitle":"당구"}}]}
            self.assertEqual(endpoint, "videos")
            return {"items":[{"id":vid, "snippet":{"title":"3쿠션 레슨","channelTitle":"당구","channelId":"test",
                    "publishedAt":"2026-06-01T01:00:00Z"}, "status":{"privacyStatus":"public"},
                    "contentDetails":{"duration":"PT5M"}}]}
        with patch.object(api, "get", side_effect=restored):
            run()
        self.assertFalse(state["official"]["pages"][key])
        self.assertFalse(state["official"]["cooldowns"])
        self.assertEqual(library[vid]["format"], "long")
