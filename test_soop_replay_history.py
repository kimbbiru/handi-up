import unittest
from unittest.mock import patch

import soop_replay_history as h


class SoopReplayTest(unittest.TestCase):
    def test_public_carom_match_grouped_by_event(self):
        row = dict(user_id="kbfsports3", title_no="12345", grade="0", auth="OPEN_ALL", file_type="REVIEW",
                   title="김 : 박 [[전문선수_캐롬] 제21회 대한체육회장배 2026 전국당구대회 일반부(남) 개인전 16강]",
                   reg_date="2026-12-09 13:30:00", vod_duration="1800000")
        parsed = h.replay(row,"kbfsports3")
        self.assertEqual(parsed["event"],"2026 제21회 대한체육회장배 전국당구대회")
        self.assertEqual(parsed["leagues"],["KBF"])
        self.assertIsNone(h.replay({**row,"auth":"PRIVATE"},"kbfsports3"))
        self.assertIsNone(h.replay({**row,"title":row["title"]+" 포켓볼"},"kbfsports3"))
        self.assertIsNone(h.replay(row,"pba01"))

    def test_different_matches_share_the_nested_kbf_event(self):
        tail = " [[캐롬] 2026 K-Billiards 디비전리그 클럽팀 챔피언십 캐롬 D1-D3 16강]"
        event = h.bracketed_event("황봉주 이정희 : 정연철 김휘동"+tail,"2026-11-14")
        self.assertEqual(event,"2026 K-Billiards 디비전리그 클럽팀 챔피언십 캐롬 D1-D3")
        self.assertEqual(h.bracketed_event("김 : 박"+tail.replace("16강","8강"),"2026-11-15"),event)

    def test_resume_and_stop_on_last_page(self):
        def page(owner,number):
            return dict(DATA=[{"title_no":str(number)}],HAS_MORE_LIST=number<7,TOTAL_CNT=7)
        with patch.object(h,"OWNERS",("pba01",)), patch.object(h,"station_page",side_effect=page), patch.object(h,"search_result",side_effect=page) as req:
            state,errors=h.collect({}, {})
            self.assertFalse(errors)
            self.assertEqual(state["pba01"]["page"],6)
            state,errors=h.collect(state,{})
            self.assertFalse(errors)
            self.assertTrue(state["pba01"]["done"])
            h.collect(state,{})
            self.assertEqual(req.call_count,7)
