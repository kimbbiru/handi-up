import json
import unittest
from unittest.mock import patch

from lesson_quality import AUDIT, Screen, reason
from test_public_history import NOW, VID, saved, response
import youtube_readonly as yt


def card(title, vid=VID):
    return {"id":vid, "title":title, "format":"short", "shots":[], "topics":[], "channel":"당구 레슨"}


class LessonQualityTests(unittest.TestCase):
    def test_challenges_and_raw_shots(self):
        for title in ("조명우 끌어치기 챌린지 #당구레슨 #당구잘치는법",
                      "[레슨] 빈쿠션 봉인 에버2 미션", "리버스.. #3쿠션 #당구",
                      "게임 중 잘 친 샷! #레슨", "완벽한 두께조절 ㄷㄷ #pba",
                      "＃당구레슨＃당구유망주＃리버스", "당구게임 최근 스핀 메뉴 수정영상"):
            self.assertTrue(reason(card(title)), title)
        self.assertEqual(reason(card("3쿠션 당구레슨"), "끌어치기 챌린지"), "challenge")

    def test_real_lessons_and_thumbnail_rescues(self):
        for title, words in [
            ("실전 샷 분석 · 키스 빼기", "경기 하이라이트"),
            ("챌린지 배치 공략법", "성공할까"),
            ("#당구#당구레슨#초등당구선수", "회전 2팁 절반 두께"),
            ("#접시치기 #doubleRail", "접시치기 활 용 법"),
            ("실전당구, 당점별 도착지점 참조", ""),
            ("1시 반 2팁, 큐를 길게 뻗는 스트로크", ""),
            ("3 Cushion Billiards Lessons", ""),
            ("[당구][레슨] 당점", "알짜배기 당구 레슨 하이라이트")]:
            self.assertFalse(reason(card(title),words), title)

    def test_idempotent_migration_and_blocking(self):
        blocked, data = set(), saved()
        original = card("old", next(iter(AUDIT)))
        keep = card("old")
        lib, known = [original,keep], {VID,original["id"]}
        for _ in range(2):
            gate = Screen(data,blocked,NOW)
            gate.reconcile(lib,known)
            extra = {original["id"]:original}
            gate.filter(extra)
            self.assertEqual(extra,{})
            self.assertEqual(lib,[keep])
            self.assertEqual(known,{VID})
            self.assertEqual(data["heldLessonRecords"],{original["id"]:original})
        json.dumps(data)

    def test_failed_or_deferred_ocr_is_retried(self):
        s = saved()
        for limit in (0, 5):
            gate = Screen(s,set(),NOW,limit=limit)
            with patch.object(gate,"read",return_value=None):
                gate.reconcile([],set())
                batch = {VID:card("#당구 #당구레슨")}
                gate.filter(batch)
            self.assertFalse(batch)
            self.assertIn(VID,gate.pending)
            self.assertNotIn(VID,gate.held)
        lib, known = [], set()
        gate = Screen(s,set(),NOW)
        with patch.object(gate,"read",return_value="당점별 분리각 계산법"):
            gate.reconcile(lib,known)
        self.assertEqual(known,{VID})
        self.assertEqual(len(lib),1)
        self.assertFalse(gate.pending)

    def test_followup_protects_lessons_and_independent_holds(self):
        from lesson_quality import FOLLOWUP
        for title in ("실전당구 출발+도착=당점", "3쿠션 90%두께 끌어치기", "초급 1 뒤돌리기"):
            self.assertFalse(reason(card(title)))
        a,b = FOLLOWUP["recover"][:2]
        data = saved()
        data.update(heldLessonRecords={a:card("A",a),b:card("B",b)},
                    rejected=[b],lessonQuality={"reasons":{a:["first","shot"],b:["first","tags"]}})
        lib, known, blocked = [],set(),{a,b}
        for _ in range(2):
            Screen(data,blocked,NOW).reconcile(lib,known)
        self.assertEqual([r["id"] for r in lib],[a])
        self.assertEqual(known,{a})
        self.assertNotIn(a,blocked)
        self.assertIn(b,blocked)
        self.assertIn(b,data["heldLessonRecords"])

    def test_real_ocr_callback(self):
        gate = Screen(saved(),set(),NOW)
        batch = {VID:card("리버스")}
        with patch("history_thumbnails.urlopen") as url, patch("history_thumbnails.subprocess.run") as proc:
            url.return_value.__enter__.return_value.read.return_value = b"\xff\xd8mock"
            proc.return_value.returncode = 0
            proc.return_value.stdout = "리버스 계산법".encode()
            gate.filter(batch)
        self.assertIn(VID,batch)
        self.assertTrue(batch[VID]["thumbnailReviewed"])

    def test_no_credit_for_excluded_upload(self):
        s, blocked = saved(), set()
        gate = Screen(s,blocked,NOW)
        lib = []
        def api(endpoint,**args):
            result = response(endpoint,**args)
            if endpoint == "videos":
                for item in result["items"]:
                    item["snippet"]["title"] = "3쿠션 끌어치기 챌린지 #당구레슨"
            return result
        with patch.object(gate,"read",return_value="성공"), patch("pathlib.Path.read_text",return_value="{}"):
            report = yt.sync(api,s,{},lib,set(),blocked,{},NOW,screen=gate)
        self.assertIn(VID,blocked)
        self.assertIn(VID,gate.held)
        self.assertFalse(lib)
        self.assertEqual(report["added"],0)
        self.assertFalse(report["formats"])
        self.assertEqual(report["skips"]["quality"],1)
