import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import patch
from urllib.error import HTTPError
from pathlib import Path
import os
import broadcasts as b
import broadcast_feed as feed
import collection_updates as updates
import public_lessons as yt

CID = "UC" + "a"*22
VID = "a"*11
NOW = datetime(2026,12,22,5,tzinfo=timezone.utc)


def xml(link="shorts/", source=CID, cid=CID, vid=VID):
    kind = "channelId" if source.startswith("UC") else "playlistId"
    return f"""<feed xmlns="{yt.ATOM[1:-1]}" xmlns:yt="{yt.YT[1:-1]}" xmlns:media="{yt.MEDIA[1:-1]}">
    <yt:{kind}>{source}</yt:{kind}><entry>
    <yt:channelId>{cid}</yt:channelId><yt:videoId>{vid}</yt:videoId><author><name>3쿠션 교실</name></author>
    <link rel="alternate" href="https://www.youtube.com/{link}{vid}"/>
    <title>당구 3쿠션 뒤돌리기 시스템 레슨</title><published>2026-12-20T23:00:00Z</published>
    <media:group><media:community><media:statistics views="17"/></media:community></media:group>
    </entry></feed>"""


class TestAtom(unittest.TestCase):
    def test_recent_rotation_and_format_budget(self):
        ids = ["UC"+str(i).zfill(22) for i in range(100)]
        primary = dict.fromkeys(ids)
        recent = ids[-24:]
        history = [dict(channelId=k) for k in recent]
        pending = {k:dict(channelId=k) for k in ids[:30]}
        queue = yt.lesson_queue(primary, {}, history, pending, {}, 100)
        self.assertEqual(queue[:3], recent[:3])
        self.assertEqual(queue[3:6], ["UULF"+k[2:] for k in recent[:3]])
        self.assertEqual(len(set(queue)), 48+24)
        self.assertIn(ids[0], queue)
        checks = {k:{"at":100} for k in queue}
        checks[recent[8]] = {"next":300}
        second = yt.lesson_queue(primary, {}, history, pending, checks, 200)
        self.assertEqual(second[:3], recent[9:12])
        self.assertNotIn(recent[8], second)
        self.assertIn(ids[40], second)

    def test_late_outage_keeps_confirmed_formats(self):
        queue = yt.lesson_queue({CID:"채널"}, {}, [dict(channelId=CID)], {}, {}, 100)
        def fetch(key, at):
            if key.startswith("bad"):
                raise OSError()
            return yt.parse(xml("watch?v=", key),key,at)
        rows, ok, errors = yt.scan(queue+["bad"]+["bad"+str(i) for i in range(5)], {}, NOW, fetch, lambda n:None)
        self.assertEqual((ok,errors),(2,4))
        self.assertEqual(yt.merge(rows, {}, set(), set(), NOW)[VID]["format"], "long")

    def test_source_and_date(self):
        row, = yt.parse(xml(),CID,NOW)
        self.assertEqual((row['views'],row['published'],row['forms']),(17,'2026-12-21',['short']))
        for sample in [xml(cid='UC'+'b'*22), xml(vid='../bad'), xml(source='UC'+'c'*22)]:
            with self.assertRaises(ValueError):
                yt.parse(sample,CID,NOW)

    def test_no_guess_or_double_publish(self):
        row, = yt.parse(xml('watch?v='),CID,NOW)
        pending = {}
        self.assertFalse(yt.merge([row],pending,set(),set(),NOW))
        self.assertIn(VID,pending)
        source = "UULF"+CID[2:]
        standard = yt.parse(xml('watch?v=',source),source,NOW)
        new = yt.merge(standard*2,pending,set(),set(),NOW)
        self.assertEqual(new[VID]['format'],'long')
        self.assertFalse(pending)
        self.assertFalse(yt.merge(standard,pending,set(new),set(),NOW))
        self.assertFalse(yt.merge(standard,pending,set(),set(new),NOW))
        self.assertFalse(yt.merge(standard+yt.parse(xml(),CID,NOW),pending,set(),set(),NOW))
        self.assertIn(VID,pending)

    def test_failures_and_cooldown(self):
        def fail(key,at):
            raise HTTPError("url",429,"slow",{"Retry-After":"86400"},None)
        state = {}
        self.assertEqual(yt.scan([CID,'x'],state,NOW,fail),([],0,1))
        self.assertEqual(state['retryAfter'],NOW.timestamp()+86400)
        self.assertEqual(yt.scan([CID],state,NOW,fail),([],0,0))
        self.assertEqual(yt.select([CID,'x'],state["checks"],1,NOW.timestamp()),['x'])

    def test_rotation_and_outage(self):
        keys = ['a','b','c','d','e']
        state = {}
        def fail(key,at):
            raise OSError()
        self.assertEqual(yt.scan(keys,state,NOW,fail,lambda n:None),([],0,4))
        self.assertEqual(yt.select(keys,state['checks'],1,NOW.timestamp()+86400),['e'])

    def test_previous_quota_does_not_trigger_api(self):
        t = NOW.astimezone(yt.c.KST)
        report = dict(lastRegularWindow=updates.window_start(t))
        state = {"official":{"cooldowns":{"search":{"until":(t-timedelta(days=1)).isoformat()}}},"atom":{}}
        self.assertEqual(updates.choose_mode("schedule",state,report,t),"skip")
        self.assertFalse(updates.pauses(state,t))
        state["atom"]["last"] = dict(checked=(t-timedelta(minutes=61)).isoformat(),errors=2)
        self.assertEqual(updates.choose_mode("schedule",state,report,t),"resume")

    def test_vod_evidence(self):
        item = dict(id='yt:'+VID, title="PBA 결승 다시보기", publishedAt=NOW.isoformat(),
                    url='https://www.youtube.com/watch?v='+VID)
        def eligible(title,board=None):
            return list(b.recorded_uploads([{**item,'title':title}],{'billiboard':board or {}}))
        self.assertTrue(eligible(item["title"]))
        for title in ['결승전','생방송 풀영상','LIVE 다시보기','풀매치 예고편','전체 중계','방송 예정 하이라이트']:
            self.assertFalse(eligible(title))
        for board in [{'tables':{'1':item["id"]}},*[{k:{item['id']:1}}for k in ('pending','retired','stopped')]]:
            self.assertFalse(eligible(item['title'],board))

    def test_archive_keeps_prior_and_skips_v3(self):
        old = dict(id='yt:'+VID, title='기존 경기', date='2025-12-05',event='대회')
        with patch.dict(os.environ,{'YOUTUBE_API_KEY':'unused'}), patch.object(b,'soop',return_value={}), \
             patch.object(yt,'fetch',side_effect=OSError()), patch.object(b,'with_checkpoint',side_effect=AssertionError):
            got = b.collect('archive',{'items':[old]}, {},public_only=True)
        self.assertEqual(got['items'],[old])
        self.assertIn("YouTube 채널 피드",got['errors'])

    def test_no_key_on_any_workflow(self):
        for f in (Path(__file__).parent/'.github/workflows').glob('*.yml'):
            text = f.read_text('utf8')
            for banned in ('YOUTUBE_API_KEY','channel_stats.py','python3 lesson_history.py','SHARED_YOUTUBE_SEARCH'):
                self.assertNotIn(banned,text)
