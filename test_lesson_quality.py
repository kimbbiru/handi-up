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

    def test_study_vs_practice_log(self):
        for title in ("103_4 당점의 이해", "공의 두께 조준법", "기울기=회전량?",
                      "뒤돌리기 어려운 배치 배워요", "당구 공부 세워치기 4가지 케이스",
                      "당구 공부 튜즐시스템", "스쿼트를 이용한 두께 조절", "같은 배치 다른 스트로크", "회전 찾는 법"):
            self.assertFalse(reason(card(title)),title)
        for title in ("[당구 공부 실전연습] 26년11월25일", "당구 공부 실전연습 투바운딩샷 등",
                      "유튜브 보고 따라 했어요 #당구레슨", "당구 챌린지 응용 #레슨",
                      "구장 27점 회원님의 얇은 두께로 세워치기", "선수의 정교한 두께 조절",
                      "세워치기 회전조절 성공", "당구 예술 두께조절 ㄷㄷ #pba"):
            self.assertTrue(reason(card(title)),title)
        self.assertFalse(reason(card("실전연습 26년11월25일 샷 분석")))
        clip = dict(card("베트남시스템 응용샷 #실전당구"),seconds=17)
        self.assertEqual(reason(clip,"베트남 시스템 응용샷"),"shot")
        self.assertFalse(reason(clip,"조준점 3칸, 두께 조절법"))
        self.assertEqual(reason(dict(card("2시 3팁 정회전 투뱅크"),seconds=14)),"shot")

    def test_second_ocr_pass_and_missing_thumbnail(self):
        gate = Screen(saved(),set(),NOW)
        batch = {VID:card("#기울기는회전 #당구")}
        with patch("history_thumbnails.urlopen") as url, patch("history_thumbnails.subprocess.run") as proc:
            from subprocess import CompletedProcess
            url.return_value.__enter__.return_value.read.return_value = b"\xff\xd8mock"
            proc.side_effect = [CompletedProcess([],0,b""),CompletedProcess([],0,"기울기=회전량".encode())]
            gate.filter(batch)
            self.assertEqual([c.args[0][-1] for c in proc.call_args_list],["11","6"])
            url.assert_called_once()
        self.assertIn(VID,batch)
        with patch.object(gate,"read",return_value=None):
            more = {VID:card("당구레슨 조준법")}
            gate.filter(more)
            self.assertFalse(more)
            self.assertIn(VID,gate.pending)

    def test_training_labels_need_a_lesson_or_diagram(self):
        for label in ("Billiards tips and techniques", "More english !#billiard Billiard trick tips and technique",
                      "3 Cushion Training #viral", "Billiard Training Time", "Home Shot/Billard",
                      "⚠️How to Train Billiard❓ #shorts", "Best Training SHOT 🔥"):
            self.assertEqual(reason(card(label)), "shot", label)
            self.assertFalse(reason(dict(card(label), cueDiagram=True)), label)
            self.assertFalse(reason(card(label), "두께 2팁"), label)
        self.assertFalse(reason(card("Billiards tips and techniques: how to aim")))
        self.assertEqual(reason(dict(card("3 Cushion Training #challenge"), cueDiagram=True)), "challenge")
        self.assertTrue(reason(card("How to Train Billiard #challenge")))
        self.assertTrue(reason(card("Billiard Training #trickshots")))

    def test_teaching_sequence_and_club_captions(self):
        for title, words in [
                ("두께를 먼저 설정해야 나머지가 설정된다", ""),
                ("1적구 방향에 맞춰 두께를 정하고 그에 맞는 당점을 정하자", ""),
                ("짧은 스트로크로 정확도를 올리는 배치", ""),
                ("얇은 두께", "한 시 방향 반 팁"),
                ("다른 결과 장더블 3뱅크", "2쿠션 위치만 정하고 무회전 입사 반사"),
                ("한큐 편 #실전당구", "무회전으로 두께에 집중"),
                ("한큐 편 #실전당구", "맥시멈 회전량으로 장축 타겟팅")]:
            self.assertFalse(reason(card(title), words), title)
        for title in ("#정밀하게 계산해서 굿샷", "#하프 시스템 응용 3뱅크", "키스제거를 위한 두께 설정이 중요했음",
                      "[난구풀이]제가 좋아하는 배치입니다"):
            self.assertEqual(reason(card(title)), "shot", title)
            self.assertFalse(reason(card(title), "회전 2팁"), title)
        self.assertTrue(reason(dict(card("첫번째 배치 난구입니다"), format="long", seconds=106)))
        self.assertFalse(reason(dict(card("첫번째 배치 난구입니다"), format="long"), "공략법"))
        self.assertTrue(reason(card("두께 설정 챌린지"), "한시 방향 반팁"))
        self.assertTrue(reason(card("얇은두께 #반팁")))
        self.assertFalse(reason(card("하프시스템 응용 3뱅크"), "위쪽 쿠션을 타고 올라가게"))

    def test_yellow_tip_marker_and_clock_spokes(self):
        try:
            from PIL import Image, ImageDraw
        except ImportError:
            self.skipTest("Pillow is installed with server OCR")
        from history_thumbnails import cue_diagram
        for color in ("white", "gold"):
            image = Image.new("RGB", (240, 180), "navy")
            draw = ImageDraw.Draw(image)
            draw.ellipse((90, 40, 118, 68), fill=color)
            if color == "white":
                draw.line((90,54,118,54), fill="black", width=2)
                draw.line((104,40,104,68), fill="black", width=2)
            draw.ellipse((119, 49, 124, 54), fill="red")
            self.assertFalse(cue_diagram(image))
            draw.ellipse((109, 47, 113, 51), fill="red")
            self.assertTrue(cue_diagram(image))

    def test_drill_requires_alternating_marks_on_cloth(self):
        try:
            from PIL import Image, ImageDraw
        except ImportError:
            self.skipTest("Pillow is installed with server OCR")
        from history_thumbnails import practice_line
        for cloth, expected in (("navy", True), ("grey", False)):
            image = Image.new("RGB", (480,360), cloth)
            draw = ImageDraw.Draw(image)
            for i in range(-2,3):
                x,y = 230+i*9, 180+i*2
                draw.ellipse((x-4,y-4,x+4,y+4),fill="white" if i%2 else "black")
            self.assertEqual(practice_line(image),expected)
            draw.rectangle((215,160,245,200),fill=cloth)
            self.assertFalse(practice_line(image))

    def test_yellow_caption_uses_two_lines(self):
        try:
            from PIL import Image, ImageDraw
        except ImportError:
            self.skipTest("Pillow is installed with server OCR")
        from history_thumbnails import yellow_caption
        image = Image.new("RGB", (480,360), "navy")
        draw = ImageDraw.Draw(image)
        draw.ellipse((200,42,226,68), fill="yellow")
        self.assertIsNone(yellow_caption(image))
        for y in (45,77):
            for x in range(165,317,14):
                draw.rectangle((x,y,x+9,y+14), fill="gold")
        band = yellow_caption(image)
        self.assertIsNotNone(band)
        self.assertGreater(band.width, image.width)
        self.assertLess(band.height, image.height)

    def test_lesson_cues_beyond_shot_names(self):
        for title in ("회전은 적게 두께는 두툼하게 #비껴치기", "샷을 짧게 하는 배치 볼",
                      "사이드 앵글, 1적구 위치 이동별 스트로크 연습"):
            self.assertFalse(reason(card(title)), title)
        self.assertTrue(reason(card("[16점] 연속득점, 코너쪽 공략으로 성공!")))
        self.assertTrue(reason(card("샷을 짧게 하는 배치 챌린지")))
        self.assertTrue(reason(card("당점과 회전 스트로크 연습")))
        self.assertTrue(reason(card("이런 배치는 기본이죠")))
        self.assertFalse(reason(dict(card("이런 배치는 기본이죠"), cueDiagram=True)))
        self.assertEqual(reason(dict(card("배치 챌린지"), cueDiagram=True)), "challenge")

    def test_personal_scores_and_comic_clips_retry_for_explanations(self):
        for title in ("어쩌다 이렇게 됐지? 미안해 친구 #shorts #당구",
                      "What happened? Sorry, friend!", "[16점] #옆돌리기 얇게 공략 성공",
                      "[20점] 연속2득점 코너 공략으로 성공", "동네당구 두께 당점 스트록이 어려워요"):
            self.assertEqual(reason(card(title)), "shot", title)
            self.assertFalse(reason(card(title), "1/2두께 2팁"), title)
            self.assertFalse(reason(card(title+" 원리 분석")), title)

    def test_match_day_outings_and_product_instructions(self):
        for title, why in (("오늘의 40점 경기 승리", "match"),
                           ("3 Bandas: sistema de A ⚔️ la magia de B", "match"),
                           ("초보 3인방 등산 브이로그", "other"), ("감는 당구 큐그립 사용방법", "promotion")):
            self.assertEqual(reason(dict(card(title),format="long")), why)
        self.assertFalse(reason(card("기본 그립과 브리지 교정 방법")))
        self.assertFalse(reason(card("3 Bandas Sistema de Mitades")))
        self.assertFalse(reason(card("40점 경기 승리의 원리 분석")))
        self.assertTrue(reason(dict(card("세리 연습"),channel="4구 강좌")))
        self.assertFalse(reason(dict(card("세리 연습을 3쿠션에 적용하는 방법"),channel="4구 강좌")))

    def test_contact_ball_and_guide_line(self):
        try:
            from PIL import Image, ImageDraw
        except ImportError:
            self.skipTest("Pillow is installed with server OCR")
        from history_thumbnails import cue_diagram
        image = Image.new("RGB", (240,180), (25,100,210))
        draw = ImageDraw.Draw(image)
        draw.ellipse((100,60,120,80), fill="gold")
        draw.ellipse((79,60,99,80), fill="red")
        self.assertFalse(cue_diagram(image))
        draw.line((125,20,175,125), fill="red", width=2)
        self.assertTrue(cue_diagram(image))
        draw.ellipse((79,60,99,80), fill=(25,100,210))
        self.assertFalse(cue_diagram(image))
        draw.ellipse((79,60,99,80), fill="white")
        self.assertTrue(cue_diagram(image))

    def test_faint_ring_beside_red_object_ball(self):
        try:
            from PIL import Image, ImageDraw
        except ImportError:
            self.skipTest("Pillow is installed with server OCR")
        from history_thumbnails import cue_diagram
        image = Image.new("RGB", (240,180), "black")
        draw = ImageDraw.Draw(image)
        draw.ellipse((119,60,139,80), fill="red")
        draw.ellipse((100,60,120,80), fill="white")
        self.assertFalse(cue_diagram(image))
        draw.ellipse((108,73,112,77), outline=(215,170,170))
        self.assertTrue(cue_diagram(image))

    def test_logo_with_marker_on_edge_is_not_a_cue_disc(self):
        try:
            from PIL import Image, ImageDraw
        except ImportError:
            self.skipTest("Pillow is installed with server OCR")
        from history_thumbnails import marked_disc
        mask = Image.new("L", (240,180))
        ImageDraw.Draw(mask).polygon([(50,20),(68,20),(77,54),(43,54)],fill=255)
        mark = Image.new("L", mask.size)
        ImageDraw.Draw(mark).ellipse((50,49,58,55),fill=255)
        self.assertFalse(marked_disc(mask,mark,faint=mark))

    def test_review79_changes_only_exact_automatic_holds(self):
        from lesson_quality import REVIEW79, VERIFIED_HOLDS
        recover, extra = map(set, (REVIEW79["recover"], REVIEW79["extra"]))
        self.assertEqual((len(recover),len(extra)), (6,11))
        self.assertTrue(extra <= AUDIT.keys())
        self.assertTrue(recover.isdisjoint(AUDIT))
        self.assertTrue(all(VERIFIED_HOLDS[v]=="shot" for v in recover))
        s = saved()
        a,b,c,*allowed = REVIEW79["recover"]
        s["publicSourceReviews"] = {a:{}}
        s["teamLeagueClips"] = {b:{}}
        gate = Screen(s,set(),NOW)
        for vid in recover:
            gate.hold(card("두께",vid), "manual" if vid==c else "shot")
        rows, known = [card("실전",v) for v in extra],set(extra)
        self.assertEqual(gate.reconcile(rows, known),11)
        self.assertEqual(gate.reconcile(rows, known),0)
        self.assertEqual(known, set(allowed))
        self.assertEqual({r["id"] for r in rows},known)
        self.assertTrue((extra|{a,b,c}) <= gate.held.keys())

    def test_review196_preserves_prior_decisions(self):
        from lesson_quality import REVIEW196, VERIFIED_HOLDS
        recover, extra = map(set, (REVIEW196["recover"], REVIEW196["extra"]))
        self.assertEqual((len(recover),len(extra)), (14,20))
        self.assertTrue(extra <= AUDIT.keys())
        self.assertTrue(recover.isdisjoint(AUDIT))
        self.assertTrue(all(VERIFIED_HOLDS[v]=="shot" for v in recover))
        for why, protect, restore in [("shot",False,True), ("manual",False,False), ("shot",True,False)]:
            s = saved()
            if protect:
                s["rejected"] = list(recover)
            gate = Screen(s,set(),NOW)
            for vid in recover:
                gate.hold(card("두께",vid), why)
            rows, known = [card("실전",v) for v in extra],set(extra)
            self.assertEqual(gate.reconcile(rows, known),20)
            self.assertEqual(gate.reconcile(rows, known),0)
            self.assertEqual(known, recover if restore else set())
            self.assertEqual({r["id"] for r in rows},known)
            self.assertTrue(extra <= gate.held.keys())

    def test_review214_and_original_hold_reasons(self):
        from lesson_quality import REVIEW214, REVIEW173, REVIEW196, REVIEW79, VERIFIED_HOLDS
        self.assertEqual(len(set(REVIEW214["extra"])), 30)
        self.assertEqual(len(set(REVIEW214["recover"])), 24)
        self.assertTrue(set(REVIEW214["extra"]) <= AUDIT.keys())
        self.assertEqual(len(VERIFIED_HOLDS), sum(len(v["recover"]) for v in (REVIEW173, REVIEW214, REVIEW196, REVIEW79)))
        self.assertTrue(REVIEW214["recoverReasons"].keys() <= set(REVIEW214["recover"]))
        for vid in REVIEW214["recover"]:
            why = REVIEW214["recoverReasons"].get(vid, "shot")
            for hold, allowed in [(why,True), ("manual",False), ("highlight",False)]:
                gate = Screen(saved(),set(),NOW)
                gate.hold(card("교습",vid), hold)
                catalogue, known = [],set()
                gate.reconcile(catalogue, known)
                gate.reconcile(catalogue, known)
                self.assertEqual(len(catalogue), int(allowed))
                self.assertEqual(vid in gate.held, not allowed)

    def test_highlight_and_requests_are_not_analysis(self):
        from lesson_quality import PARAM
        for title, words in [
            ("역대급 난구 풀이 | 명장면 | 하이원리조트 PBA 챔피언십", "26-27시즌 몰아보기"),
            ("왜 이렇게 쳐요? 아시는 분 설명 좀 해주세요", ""),
            ("방법을 알아도 못 치는 공입니다", ""),
            ("두께로 친 샷", "명품샷 레슨 장인"),
            ("역회전 1팁 걸치기_임팩트 접시", ""),
            ("대회전_하프시스템 투뱅_스네이크샷 응용", ""),
            ("당점 10시30분 2팁 #당구스트록연습", ""),
            ("90%두께로 강하게! #당린이", ""),
        ]:
            self.assertTrue(reason(dict(card(title),seconds=20), words), title)
        self.assertFalse(PARAM.search("26-27시즌"))
        self.assertFalse(PARAM.search("1/2시스템"))
        self.assertTrue(PARAM.search("11시반2팁"))
        for title in ("명장면 | 하이원리조트 PBA 챔피언십 해설", "대회 명장면 속 뱅크샷 원리 분석",
                      "선수 경기 샷 분석_역회전 1팁_앞돌리기", "챌린지 배치 공략법"):
            self.assertFalse(reason(card(title)),title)
        self.assertTrue(reason(dict(card("2쿠션 공략법"),channel="4구 교육")))
        self.assertFalse(reason(dict(card("2쿠션 공략법을 3쿠션에 적용"),channel="4구 교육")))

    def test_diagrams_and_coaching_beyond_shot_names(self):
        for title in ("2대1 비율의 기울기에서 단쿠션 1뱅크 넣어치기",
                      "뒤돌리기 백스윙과 팔로우는 배치마다 다르게",
                      "휘지 않게 투팁으로!", "보정할 때 쿠션날을 기준으로",
                      "30°를 활용한 3뱅크샷", "#무회전코너각"):
            self.assertFalse(reason(card(title)), title)
        self.assertFalse(reason(dict(card("이 각도가 나오나? #뱅크샷"),cueDiagram=True)))
        self.assertTrue(reason(dict(card("성공할까 #뱅크샷"),cueDiagram=True)))
        self.assertTrue(reason(card("김영원샷 배우기_앞돌대회전")))

    def test_overlap_graphic_is_not_a_pair_of_game_balls(self):
        try:
            from PIL import Image, ImageDraw
        except ImportError:
            self.skipTest("Pillow unavailable")
        from io import BytesIO
        from history_thumbnails import teaching_diagram
        for offset, expected in [(13,True),(30,False)]:
            im = Image.new("RGB",(480,360),"#347cdb")
            draw = ImageDraw.Draw(im)
            draw.ellipse((220,152,236,168),fill="red")
            draw.ellipse((220+offset,152,236+offset,168),fill="white")
            raw = BytesIO()
            im.save(raw,"PNG")
            r = card("적당한 두께로 부드럽게")
            teaching_diagram(raw.getvalue(),r)
            self.assertEqual(bool(r.get("contactIllustration")), expected)
            self.assertEqual(not reason(r), expected)
            self.assertTrue(reason(r, "챌린지"))

    def test_review173_restores_only_the_reviewed_hold(self):
        from lesson_quality import REVIEW173
        self.assertEqual(len(set(REVIEW173["recover"])), 21)
        self.assertEqual(len(set(REVIEW173["extra"])), 25)
        self.assertTrue(set(REVIEW173["extra"]) <= set(AUDIT))
        self.assertTrue(REVIEW173["recoverReasons"].keys() <= set(REVIEW173["recover"]))
        highlight, = [k for k,v in REVIEW173["recoverReasons"].items() if v=="highlight"]
        for vid, why, protected, restore in [
            (highlight, "highlight", False, True),
            (highlight, "highlight", True, False),
            (highlight, "shot", False, False),
            (highlight, "manual", False, False),
            (REVIEW173["recover"][0], "shot", False, True),
            (REVIEW173["recover"][0], "highlight", False, False),
        ]:
            state = saved()
            if protected:
                state["rejected"] = [vid]
            gate = Screen(state, set(), NOW)
            row = card("하단 당점",vid)
            gate.hold(row,why)
            catalogue, known = [], set()
            for _ in range(2):
                self.assertEqual(gate.reconcile(catalogue,known),0)
                self.assertEqual(catalogue,[row] if restore else [])
                self.assertEqual(vid in gate.held,not restore)

    def test_technical_captions_and_out_of_scope_clips(self):
        for title, words in [
            ("아코디언 시스템", "같은 당점, 같은 속도로"),
            ("실전당구 접시", "출발 위치 + 도착 위치 = 당점"),
            ("#회전량찾기", "45도"),
            ("#횡단샷", "11시 30분 3팁 상하 쿠션 활용"),
            ("신비로운 하단 당점", "6시 3팁"),
            ("4구 당구 기초 연습에서 3큐션으로 연결하는 방법",""),
            ("입문자를 위한 레슨", "두꺼운 두께로 키스 제거"),
        ]:
            self.assertFalse(reason(dict(card(title),seconds=46,thumbnailReviewed=True),words),title)
        for title, words, expected in [
            ("당구 입문 2회차 쓰리쿠션 성공 #레슨","","highlight"),
            ("하단 당점의 활용", "하단 당점의 활용", "shot"),
            ("#횡단샷", "챌린지 11시 30분 3팁 상하 쿠션 활용","challenge"),
            ("당구 레슨 프로그램 안내", "개인 레슨 50만원","promotion"),
            ("당구 레슨", "구매 문의 문자 먼저","promotion"),
            ("Dr. Cue Pool Lesson #2", "","other"),
            ("공 모으기 연습", "4구 당구 기초 연습", "other"),
        ]:
            self.assertEqual(reason(dict(card(title),seconds=20),words),expected,title)
        self.assertFalse(reason(dict(card("하단 당점의 활용"),seconds=20,cueDiagram=True)))

    def test_instruction_strip_retry(self):
        from io import BytesIO
        from history_thumbnails import caption_retry_image
        try:
            from PIL import Image, ImageDraw
        except ImportError:
            self.skipTest("Pillow unavailable")
        image = Image.new("RGB",(480,360),"black")
        draw = ImageDraw.Draw(image)
        draw.rectangle((145,45,205,51),fill="yellow")
        draw.rectangle((235,45,318,51),fill="white")
        buf = BytesIO()
        image.save(buf,"PNG")
        row = dict(card("#난구풀이 #투뱅크"),seconds=10)
        self.assertTrue(reason(row,"코너 밀집 난구"))
        with Image.open(BytesIO(caption_retry_image(buf.getvalue(),row))) as stripe:
            self.assertEqual(stripe.size,(1044,114))
        self.assertFalse(reason(row,"코너 밀집 난구"))
        self.assertTrue(reason(row,"코너 밀집 난구 챌린지"))
        self.assertTrue(reason(row,"대회 장면"))

    def test_review181_has_no_conflicts(self):
        from lesson_quality import REVIEW181, RECOVER
        self.assertEqual(len(set(REVIEW181["extra"])),13)
        self.assertEqual(len(set(REVIEW181["recover"])),41)
        self.assertTrue(set(REVIEW181["extra"]) <= set(AUDIT))
        self.assertTrue(set(RECOVER).isdisjoint(AUDIT))
        self.assertEqual(len(RECOVER),len(set(RECOVER)))

    def test_drills_and_technique_insets(self):
        for name in ("절반 두께 맞추는 요령", "수구와 1적구 이동거리, 브릿지 길이 조절",
                     "포지션 플레이도 연습해 보십시오", "죽은 공의 특징 알기",
                     "당점 무시 두깨로만 각 만들기", "속도보다는 두께!",
                     "투뱅크 장단장은 이렇게 쳐야합니다", "같은 배치 난구풀이"):
            self.assertFalse(reason(card(name)),name)
        self.assertFalse(reason(card("2025년 11월 2일"),"팔로우를 길게 해서 역회전이 끝까지"))
        self.assertFalse(reason(dict(card("엄브렐러 투뱅크 걸어치기"),cueDiagram=True)))
        row = dict(card("행운3 #당점 #speed"),evidence="specialist+technical-title")
        self.assertTrue(reason(row))
        self.assertFalse(reason(dict(row,strikePanel=True)))
        self.assertTrue(reason(dict(row,strikePanel=True),"열 번 쳐서 몇 번 가능?"))
        self.assertTrue(reason(dict(card("당구 #레슨"),strikePanel=True)))
        self.assertFalse(reason(dict(card("#칸수가당점 #당구"),thumbnailReviewed=True,seconds=60)))

    def test_attempts_clips_and_explanations(self):
        for title in ("멋진 난구풀이! LPBA 선수", "프로의 난구풀이를 완벽히 해결하는 선수",
                      "당구 초보 기본기, 두 제자들의 한 판 승부",
                      "두께씨가 33점인 이유", "뒤돌 2팁_접시 1팁", "무회전 두께로만 돌려버리기"):
            self.assertTrue(reason(card(title)),title)
        clip = dict(card("100분의 99두께로 밀어치기"),seconds=13)
        self.assertEqual(reason(clip),"challenge")
        self.assertEqual(reason(card("3팁 밀어치기"),"10번 중 몇 개 성공?"),"challenge")
        self.assertFalse(reason(card("뒤돌 2팁_접시 1팁"),"조준점 비교"))
        self.assertFalse(reason(card("100분의 1두께 도전 분석")))
        self.assertFalse(reason(dict(card("100분의 1두께 연습 방법"),seconds=17)))

    def test_strike_panel_needs_inset_and_colored_mark(self):
        try:
            from PIL import Image, ImageDraw
        except ImportError:
            self.skipTest("Pillow is installed with server OCR")
        from history_thumbnails import strike_panel
        image = Image.new("RGB",(160,120),"black")
        draw = ImageDraw.Draw(image)
        draw.rectangle((49,20,110,48),fill="blue")
        draw.ellipse((66,30,69,33),fill="red")
        self.assertFalse(strike_panel(image))
        draw.rectangle((59,54,102,64),fill="blue")
        self.assertFalse(strike_panel(image))
        rail = image.copy()
        ImageDraw.Draw(rail).rectangle((46,61,113,64),fill="red")
        self.assertFalse(strike_panel(rail))
        draw.ellipse((66,58,69,61),fill="red")
        self.assertTrue(strike_panel(image))

    def test_resumed_batch_and_instructional_context(self):
        from lesson_quality import REVIEW224
        restored, removed = map(set, (REVIEW224["recover"], REVIEW224["extra"]))
        self.assertEqual((len(restored),len(removed)),(35,20))
        self.assertTrue(removed <= set(AUDIT))
        self.assertTrue(restored.isdisjoint(AUDIT))
        for title in ("스트로크 체크포인트", "위치합으로 당점 결정", "백스윙은 작게",
                      "키스를 볼 줄 알아야 합니다", "두께 스트록 둘다 신경써야하는 배치",
                      "미션 배치 공략법", "연습LOG 그립 교정"):
            self.assertFalse(reason(card(title)),title)
        for title in ("LPBA 김예은 두께 당점 조합이 완벽하네요", "난구풀이 2",
                      "당구는 연습이 9할 [연습LOG]", "당구의 신 - 하단당점",
                      "밀어치기를 완벽히 성공시키는 가수", "6시 당점의 매력", "하단 당점으로"):
            self.assertTrue(reason(dict(card(title),seconds=18)),title)
        self.assertFalse(reason(dict(card("난구풀이 2"),seconds=16),"조준점, 두께 조절법"))
        self.assertTrue(reason(card("스트로크 체크포인트 #챌린지")))
        self.assertTrue(reason(card("당구 연습"),"예술구 도전"))
        for tag in ("#45도당점", "#비껴치기플러스2", "#기울기는두께", "#수직당점"):
            row = dict(card(tag+" #당구"),seconds=60)
            self.assertTrue(reason(row))
            row["thumbnailReviewed"] = True
            self.assertFalse(reason(row))
            self.assertTrue(reason(row,"예술구 도전"))
        self.assertTrue(reason(dict(card("#당구 #레슨"),seconds=62,thumbnailReviewed=True)))
        self.assertTrue(reason(dict(card("#45도당점"),seconds=8,thumbnailReviewed=True)))

    def test_caption_retry_image(self):
        from history_thumbnails import caption_retry_image
        from io import BytesIO
        self.assertEqual(caption_retry_image(b"bad"),b"bad")
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is optional")
        buf = BytesIO()
        Image.new("RGB",(480,360)).save(buf,"JPEG")
        with Image.open(BytesIO(caption_retry_image(buf.getvalue()))) as image:
            self.assertEqual(image.size,(960,720))
            self.assertEqual(image.mode,"L")

    def test_review171_and_challenges(self):
        from lesson_quality import REVIEW171
        self.assertEqual(len(set(REVIEW171["recover"])),15)
        self.assertEqual(len(set(REVIEW171["extra"])),23)
        self.assertTrue(set(REVIEW171["extra"]) <= set(AUDIT))
        self.assertFalse(set(REVIEW171["recover"]) & set(AUDIT))
        for title in ("집중해서 64분의1두께 도전!", "당점 조절이 기가막히네요!",
                      "난구풀이는 이렇게! 잘 쳤습니다!!", "A 🆚 B | Lección de Billar",
                      "뱅크샷 모음", "리버스 엔드와 더블", "뒤돌리기, 옆돌리기 그리고 이것은?"):
            self.assertTrue(reason(dict(card(title),format="long",seconds=200)),title)
        for title in ("스트로크는 수평이 기준! 쿠션 높이가 기준선", "당점을 많이 주지 마세요",
                      "같은 당점인데 반사각이 달라진다", "두께 도전 분석", "뱅크샷 모음과 각도 해설",
                      "세워치기와 앞돌리기 연습", "위치별 뱅크샷 모음 공략법"):
            self.assertFalse(reason(dict(card(title),format="long",seconds=140)),title)
        self.assertFalse(reason(card("#구독과좋아요"),"당점 9시반 3팁 빈쿠션"))
        self.assertFalse(reason(card("남의손 굳샷"),"하단 역회전 느낌팁 찔러주기"))
        self.assertTrue(reason(dict(card("얇은 두께 도전"),cueDiagram=True)))
        self.assertFalse(reason(dict(card("두께 잘맞는 날"),cueDiagram=True)))

    def test_diagram_requires_a_strike_mark_inside(self):
        try:
            from PIL import Image, ImageDraw
        except ImportError:
            self.skipTest("Pillow is installed with server OCR")
        from history_thumbnails import cue_diagram
        image = Image.new("RGB",(240,180),"black")
        draw = ImageDraw.Draw(image)
        draw.ellipse((50,50,72,72),fill="white")
        draw.ellipse((74,50,78,54),fill="red")
        self.assertFalse(cue_diagram(image))
        draw.ellipse((60,55,64,59),fill="red")
        self.assertTrue(cue_diagram(image))

    def test_review357(self):
        from lesson_quality import REVIEW357
        recover, drop = map(set,(REVIEW357["recover"],REVIEW357["extra"]))
        self.assertEqual((len(recover),len(drop)),(43,26))
        self.assertFalse(recover.intersection(AUDIT))
        self.assertTrue(drop.issubset(AUDIT))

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
