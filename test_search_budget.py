import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

import youtube_history_api as api
from search_budget import HISTORY_RUN_LIMIT, SearchLedger, SearchWait, reserve


class BudgetTest(unittest.TestCase):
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

    def test_recent_allowance_and_daily_limit(self):
        now = datetime(2026,12,8,10,tzinfo=timezone.utc)
        state = {"day":"2026-12-08","used":70,"historical":5}
        with self.assertRaisesRegex(SearchWait,"searchBudget"):
            reserve(state,now,"lesson",True)
        state["used"] = 89
        reserve(state,now,"live",False)
        with self.assertRaisesRegex(SearchWait,"searchBudget"):
            reserve(state,now+timedelta(minutes=2),"archive",False)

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
