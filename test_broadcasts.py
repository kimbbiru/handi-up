import unittest
from unittest.mock import patch
import broadcasts as b


class BroadcastTest(unittest.TestCase):
    def test_replay_schedule_join_requires_matching_video_id(self):
        game = {"game_no":42, "playlist_idx":7, "title_ko":"월드컵", "match_min_datetime":"2026-12-01"}
        vod = {"file_type":"REVIEW","reg_date":"2026-12-08 12:01:05","title_name":"A vs B","title_no":234}
        match = {"match_status":"FINISHED","replay_no":234,"match_datetime":"2026-12-07 22:30:00","stage_name":"FINAL-4"}
        with patch.object(b, "soop", side_effect=[{"match_list":[match]},[vod,{**vod,"title_no":235}]]):
            first,second = b.soop_replays(game)
        self.assertEqual(first["matchAt"],"2026-12-07T22:30:00+09:00")
        self.assertEqual(first["stage"],"FINAL-4")
        self.assertNotIn("matchAt",second)
        self.assertEqual(second["publishedAt"],"2026-12-08T12:01:05+09:00")

    def test_groups_by_edition_across_sources(self):
        a = b.youtube_row("abcdefghijk","김 vs 이 [우리금융캐피탈 LPBA 챔피언십 2026]","PBA TV")
        c = b.youtube_row("abcde123456","최 vs 박 [2026 우리금융캐피탈 PBA 챔피언십]","빌리어즈TV")
        self.assertEqual(a["event"],c["event"])
        self.assertEqual(a["leagues"],["LPBA"])
        self.assertEqual(c["leagues"],["PBA"])
        self.assertNotEqual(a["event"],b.canonical("우리금융캐피탈 LPBA 챔피언십 2025",""))

    def test_disability_and_nonmatch(self):
        row = b.youtube_row("abcdefghijk","김 vs 박 결승 [제5회 전국장애인당구대회]","당구TV")
        self.assertEqual(row["leagues"],["장애인"])
        stream = b.youtube_row("abcdefghijk","제5회 전국장애인당구대회","당구TV",confirmed_stream=True)
        self.assertEqual(row["event"],stream["event"])
        self.assertIsNone(b.youtube_row("abcdefghijk","[제5회 전국장애인당구대회] 결승 인터뷰","당구TV"))

    def test_only_active_soop_matches(self):
        m = dict(live_id="billiards",broad_no=7,match_datetime="2026-12-08",title_ko="2026 후르가다 월드컵")
        with patch.object(b,"soop",return_value={"official_live_list":[{**m,"match_status":s} for s in ("PLAYING","READY","FINISHED")]}):
            rows = b.soop_live()
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["url"],"https://play.sooplive.com/billiards/7")

    def test_youtube_live_uses_platform_state(self):
        import json
        def vid(id,style,title):
            return {"videoRenderer":{"videoId":id,"title":{"runs":[{"text":title}]},
                    "thumbnailOverlays":[{"thumbnailOverlayTimeStatusRenderer":{"style":style}}]}}
        items=[vid("aaaaaaaaaaa","LIVE","결승"),vid("bbbbbbbbbbb","UPCOMING","LIVE 결승")]
        html="var ytInitialData = "+json.dumps({"contents":items})
        with patch.object(b,"read",return_value=html):
            rows=b.yt_page("pbatv","streams")
        self.assertEqual(rows["aaaaaaaaaaa"][2],"live")
        self.assertEqual(rows["bbbbbbbbbbb"][2],"pending")
