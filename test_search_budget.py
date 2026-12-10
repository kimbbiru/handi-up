import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

import youtube_history_api as api
from search_budget import HISTORY_RUN_LIMIT, SearchLedger, SearchWait, reserve


class BudgetTest(unittest.TestCase):
    def test_history_waits_for_busy_collector_but_stops_on_budget(self):
        ledger = object.__new__(SearchLedger)
        until = (datetime.now(timezone.utc)+timedelta(seconds=90)).isoformat()
        with patch.object(ledger,"change",side_effect=[SearchWait("searchBusy",until),0,None]), patch("search_budget.time.sleep"):
            self.assertEqual(ledger.call(lambda:"one page",True,None,None),"one page")
        with patch.object(ledger,"change",side_effect=SearchWait("searchBudget",until)), patch("search_budget.time.sleep") as sleep:
            with self.assertRaisesRegex(SearchWait,"searchBudget"):
                ledger.call(lambda:self.fail("unexpected fetch"),True,None,None)
            sleep.assert_not_called()

    def test_curated_discovery_uses_original_creator_and_resumes_playlist(self):
        now = datetime.now(timezone.utc)
        found, state = [], {}
        def request(endpoint, **params):
            if endpoint == "playlists":
                return {"items": [{"id": "lesson-list", "snippet": {"title": "lessons"}}]}
            token = params.get("pageToken")
            item = {"snippet": {"title": "lesson", "videoOwnerChannelTitle": "original coach",
                                "resourceId": {"videoId": "second" if token else "first"}}}
            return {"items": [item], **({} if token else {"nextPageToken": "next"})}
        for stamp in (now, now + timedelta(hours=6)):
            api.curated_candidates(request, {"known": "curator"}, state,
                                   lambda title, owner: title == "lessons" or owner == "original coach",
                                   lambda vid, _: found.append(vid), stamp)
        self.assertEqual(found, ["first", "second"])
        self.assertIsNone(state["lists"]["lesson-list"]["token"])

    def test_recent_uploads_resume_until_previous_head(self):
        now = datetime.now(timezone.utc)
        state = {"head": ["old"], "checked": (now - timedelta(hours=6)).isoformat()}
        calls = []
        def request(endpoint, **params):
            index = int(params.get("pageToken") or 0)
            calls.append(index)
            vid = "old" if index == 4 else str(index)
            return {"items": [{"snippet": {"resourceId": {"videoId": vid}}}], "nextPageToken": str(index + 1)}
        self.assertEqual(len(list(api.recent_playlist_pages(request, "UU", state, now))), 3)
        self.assertEqual(state["head"], ["old"])
        self.assertEqual(len(list(api.recent_playlist_pages(request, "UU", state, now))), 2)
        self.assertEqual(calls, [0, 1, 2, 3, 4])
        self.assertEqual(state["head"], ["0"])
        self.assertNotIn("scan", state)

    def test_expired_page_token_restarts_without_losing_previous_head(self):
        now = datetime.now(timezone.utc)
        state = {"head": ["old"], "checked": now.isoformat(), "scan": {"token": "expired", "started": now.isoformat()}}
        def request(*args, **kwargs):
            raise api.ApiError("invalidPageToken")
        self.assertEqual(list(api.recent_playlist_pages(request, "UU", state, now)), [])
        self.assertEqual(state, {"head": ["old"], "checked": now.isoformat()})

    def test_provider_backoff_is_shared_with_another_collector(self):
        state = {}
        def change(update,seed=None):
            return update(state)
        def limited():
            raise api.ApiError("rateLimitExceeded")
        until = datetime.now(timezone.utc)+timedelta(minutes=15)
        with patch.object(SearchLedger,"__init__",return_value=None), patch.object(SearchLedger,"change",side_effect=change):
            with self.assertRaisesRegex(SearchWait,"rateLimitExceeded"):
                SearchLedger().call(limited,True,None,lambda exc,tries: until)
            with self.assertRaisesRegex(SearchWait,"rateLimitExceeded"):
                SearchLedger().call(lambda:self.fail("second probe"),False,None,None)
        self.assertEqual((state["used"],state["attempts"]),(1,1))

    def test_single_probe_and_existing_backoff_survive_pacific_midnight(self):
        now = datetime(2026,12,8,8,1,tzinfo=timezone.utc)
        state = {"day":"2026-12-07","used":90,"until":(now+timedelta(minutes=5)).isoformat(),
                 "reason":"rateLimitExceeded"}
        with self.assertRaisesRegex(SearchWait,"rateLimitExceeded"):
            reserve(state,now,"live",False)
        now += timedelta(minutes=6)
        reserve(state,now,"lesson",True)
        with self.assertRaisesRegex(SearchWait,"searchBusy"):
            reserve(state,now,"archive",False)
        self.assertEqual((state["used"],state["historical"]),(1,1))

    def test_recent_success_keeps_history_checkpoint_wait(self):
        now=datetime.now(timezone.utc)
        cutoff=(now+timedelta(hours=3)).isoformat()
        state={"cooldowns":{"search":{"reason":"searchBudget","until":cutoff}}}
        with patch.object(api,"get",return_value={"items":[]}) as get:
            request=api.with_checkpoint("test",state)
            request("search")
            self.assertEqual(state["cooldowns"]["historySearch"]["until"],cutoff)
            with self.assertRaisesRegex(api.ApiError,"searchBudget"):
                request("search",historical=True)
            self.assertEqual(get.call_count,1)
        ledger={"day":now.astimezone(api.ZoneInfo("America/Los_Angeles")).date().isoformat(),"used":70,"historical":40}
        with self.assertRaises(SearchWait) as history:
            reserve(ledger,now,"test",True)
        self.assertTrue(history.exception.history_only)
        ledger["used"]=90
        with self.assertRaises(SearchWait) as full:
            reserve(ledger,now,"test",True)
        self.assertFalse(full.exception.history_only)

    def test_recent_allowance_and_daily_limit(self):
        now = datetime(2026,12,8,10,tzinfo=timezone.utc)
        state = {"day":"2026-12-08","used":70,"historical":5}
        with self.assertRaisesRegex(SearchWait,"searchBudget"):
            reserve(state,now,"lesson",True)
        state["used"] = 89
        reserve(state,now,"live",False)
        with self.assertRaisesRegex(SearchWait,"searchBudget"):
            reserve(state,now+timedelta(minutes=2),"archive",False)

    def test_new_year_slot_balances_query_and_year_without_taking_resume_cursor(self):
        jobs=list(api.historical_search_jobs(date(2024,1,1),date(2026,12,9),["A","B","C"],{}))
        pages={"search/2024/A":False,"search/2025/A":"token","search/2024/B":False}
        self.assertEqual(api.next_unstarted_year(jobs,pages)[0],"search/2026/C")
        self.assertEqual(api.resume_queue(jobs,pages,{})[0][0],"search/2025/A")
        self.assertIsNone(api.next_unstarted_year(jobs,{j[0]:False for j in jobs}))

    def test_resume_queue_rotates_only_jobs_with_saved_pages(self):
        jobs=[("a",),("b",),("c",),("d",)]
        pages={"a":"token-a","b":"token-b","c":False}
        self.assertEqual(api.resume_queue(jobs,pages,{}),jobs[:2])
        self.assertEqual(api.resume_queue(jobs,pages,{"a":"2026-12-09"}),[("b",),("a",)])
        self.assertEqual(pages["a"],"token-a")

    def test_requested_cursor_batch_survives_a_partial_budget(self):
        keys = ["search/2026/" + q for q in ("A", "B", "C")]
        cursors = dict(zip(keys, ("one", "two", "three")))
        state = {"pending": {}, "rejected": [], "official": {
            "pages": {**cursors, keys[0]: "already-advanced"}, "prioritySearchCursors": cursors.copy()}}
        calls = []
        def search(key, endpoint, **params):
            calls.append(params.get("pageToken"))
            return {"items": [], "nextPageToken": "next-" + str(len(calls))}
        with patch.object(api, "get", side_effect=search), patch.object(api, "HISTORY_RUN_LIMIT", 1):
            for _ in range(2):
                api.run("test", state, {}, {}, set(), date(2026,1,1), date(2026,12,10),
                        lambda *_: True, ["A","B","C"], lambda: None, discover_recent=False)
        self.assertEqual(calls, ["two", "three"])
        self.assertNotIn("prioritySearchCursors", state["official"])

    def test_history_budget_across_both_loops_and_token_resume(self):
        state = {"pending":{},"rejected":[]}
        seen = []
        def page(key,endpoint,**params):
            self.assertEqual(endpoint,"search")
            seen.append(params.get("pageToken"))
            return {"items":[],"nextPageToken":str(len(seen))}
        with patch.object(api,"get",side_effect=page):
            for _ in range(2):
                api.run("test",state,{},{},set(),date(2026,1,1),date(2026,12,8),
                        lambda *_:True,["lesson"],lambda:None,discover_recent=False)
        self.assertEqual(len(seen),2*HISTORY_RUN_LIMIT)
        self.assertEqual(seen[HISTORY_RUN_LIMIT],str(HISTORY_RUN_LIMIT))
