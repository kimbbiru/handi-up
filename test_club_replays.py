import unittest
from unittest.mock import patch

import club_replays as cr
import match_results as mr


class LateClubReplaysTest(unittest.TestCase):
    def setUp(self):
        self.team = mr.read_json(mr.ROOT/"kbf_club_6310.json")
        self.title = "최문호 : 최강민 [[생활체육선수_캐롬 단체전] 제2회 제천시 청풍호배 전국3쿠션당구대회 단체전 결승]"
        self.row = {"id":"soop:1234567","title":self.title}

    def test_rubber_and_refresh(self):
        e = self.team
        cr.attach(e, {}, {self.row["id"]:self.row})
        self.assertEqual(e["reviewedReplays"][self.row["id"]][0], 2)
        self.assertEqual(e["clubReplays"], [self.row])
        other = mr.read_json(mr.ROOT/"kbf_club_6310.json")
        cr.attach(other, e, {})
        self.assertEqual(other, e)
        other["matches"][2][4][0][0] = "changed"
        self.assertIsNone(cr.identify(other,self.title))

    def test_wrong_edition_or_round_or_division(self):
        for src,dest in [("단체전","개인전"),("결승","준결승"),("제2회","제1회"),
                         ("생활체육선수","전문선수"),("최강민","최강"),("결승","8강~결승")]:
            self.assertIsNone(cr.identify(self.team,self.title.replace(src,dest)))
        self.assertIsNone(cr.identify(self.team,"[하이라이트] "+self.title))

    def test_confirmed_links_take_precedence(self):
        for mx in [6287,6288,6289,6291,6292,6293,6295,6296,6310]:
            event = mr.read_json(mr.ROOT/f"kbf_club_{mx}.json")
            for ref,(i,title) in event["reviewedReplays"].items():
                if title.endswith("..") or ref.startswith("soop:215822299"):
                    continue
                self.assertEqual(cr.identify(event,title),i,title)
                cr.attach(event,{},{"soop:123":{"id":"soop:123","title":title}})
                self.assertNotIn("soop:123",event["reviewedReplays"])

    def test_reject_whole_table_private_and_short(self):
        item=dict(user_id="kbfsports2",file_type="REVIEW",auth="OPEN_ALL",grade="0",
                  title_no="123",vod_duration=1200000,title=self.title,reg_date="2026-12-20 15:00:00")
        batch=[item,dict(item,auth="PRIVATE"),dict(item,vod_duration=23960267),
               dict(item,vod_duration=5000),dict(item,user_id="not_kbf")]
        with patch.object(cr,"pages",return_value=[batch]):
            self.assertEqual(len(list(cr.soop("제천","2026-12-16"))),1)

    def test_youtube_requires_explicit_replay(self):
        for tag, count in [("풀영상",1),("예정",0),("생중계 다시보기",0),("",0)]:
            text=f"""<feed><entry><channelId>{cr.KBF}</channelId><videoId>abcdefghijk</videoId>
            <title>[{tag}] {self.title}</title></entry></feed>"""
            with patch.object(cr.b,"read",return_value=text):
                rows=list(cr.youtube(cr.KBF))
                self.assertEqual(len(rows),count)
                if count:
                    self.assertEqual(cr.identify(self.team,rows[0]["title"]),2)
