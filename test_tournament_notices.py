import unittest
from datetime import date

from tournament_notices import Bulletin, Sources, add_title_handicap, facts_in_text, link_calendar_sources, merge_editions, refresh_cuesco_entries, refresh_notices

NOW = "2026-12-08T12:00:00+09:00"
DAY = "2026-12-27"
NAME = "당구매니아 23~28점 개인전 64강"
RULES = "https://club.example/events/123"
POSTER = "https://cafefiles.pstatic.net/notice.jpg"


def notice(aid, **fields):
    return dict({"postId": aid, "url": f"https://cafe.naver.com/pardus/{aid}", "name": NAME,
                 "posted": "2026-12-07"}, **fields)


class SourcesStub:
    def __init__(self):
        self.body = f'<a href="{RULES}">공식 대회 요강</a><img src="{POSTER}">'
        self.terms = {"start": DAY}
        self.visits = []

    def article(self, aid):
        self.visits.append(aid)
        return Bulletin(self.body, RULES)

    def discover(self, row, posted):
        return ""

    def rules(self, url, posted):
        return self.terms.copy()


class Posters:
    digests = {POSTER:"abc"}

    def read(self, url, posted):
        return {"start":DAY}


class TournamentRefreshTest(unittest.TestCase):
    def test_cuesco_refresh_verifies_current_edition_and_enabled_application(self):
        rules = "https://tour.cuesco.co.kr/c/1000235"
        url = rules + "/join"
        name = "2027 큐스코파크투어 스카치더블"
        for title, badge, action, disabled, expected in [
            (name, "접수중", url, "", "open"),
            (name, "접수중", url, "disabled", "unknown"),
            (name, "접수중", "/c/17/join", "", "unknown"),
            ("다른 대회", "접수중", url, "", "unknown"),
            (name, "접수마감", url, "disabled", "closed"),
            ("", "", "", "", "unknown"),
        ]:
            with self.subTest(title=title, badge=badge, action=action, disabled=disabled):
                row = dict(name=name, end=DAY, rulesUrl=rules, entryUrl=url, entryState="open", entryChecked="previous")
                html = f'<h1>{title} <span>{badge}</span></h1><form method="post" action="{action}"><button type="submit" {disabled}>참가 신청하기</button></form>'
                refresh_cuesco_entries([row], NOW, lambda _: (html.encode(), "text/html", "utf8"))
                self.assertEqual(row["entryState"], expected)
                self.assertEqual(row["entryChecked"], "previous" if expected == "unknown" else NOW)

    def test_sms_application_requires_instructions_and_an_sms_link(self):
        source=Sources.__new__(Sources)
        for text, scheme, expected in [("문자접수","sms",True),("문의","sms",False),("문자접수","tel",False)]:
            page=text+' <a href="'+scheme+':01000000000">문자 신청</a>'
            source.fetch=lambda url:(page.encode(),"text/html","utf8")
            url="https://example.org/notice"
            facts=source.rules(url,DAY)
            self.assertEqual(facts.get("smsEntryGuide"),url if expected else None)
            self.assertNotIn("entryState",facts)

    def test_organizer_rulebook_keeps_attachment_url(self):
        sources = Sources()
        sources.fetch = lambda url: (b'<a href="/terms.pdf">PDF</a>', "text/html", "utf8")
        sources.attachment = lambda url, posted: {"start": DAY, "entryUntil": "2026-12-25"}
        terms = sources.rules("https://example.org/event", DAY)
        self.assertEqual(terms["deadlineSource"], "https://example.org/terms.pdf")

    def test_poster_deadline_cites_image_not_announcement(self):
        sources=SourcesStub()
        class DeadlinePoster(Posters):
            def read(self,url,posted):
                return {"start":DAY,"entryUntil":"2026-12-25","entryDeadline":"2026-12-25T16:00:00+09:00"}
        result=refresh_notices({"checked":NOW,"items":[notice(1,start=DAY)],"notices":[]},{},DeadlinePoster(),sources)
        self.assertEqual(result["items"][0]["deadlineSource"],POSTER)

    def test_related_announcement_keeps_its_own_cutoff_link(self):
        class Related(SourcesStub):
            def article(self,aid):
                text="신청 마감 12월 25일" if aid==2 else ""
                return Bulletin(text,RULES)
        result=refresh_notices({"checked":NOW,"items":[notice(1,start=DAY,repostIds=[2])],"notices":[]},{},Posters(),Related())
        row=result["items"][0]
        self.assertEqual(row["entryUntil"],"2026-12-25")
        self.assertEqual(row["deadlineSource"],"https://cafe.naver.com/pardus/2")

    def test_deadline_appears_after_notice_leaves_list(self):
        sources = SourcesStub()
        first = refresh_notices({"checked":NOW,"items":[],"notices":[notice(1)]}, {}, Posters(), sources)
        event, = first["items"]
        self.assertNotIn("entryUntil", event)
        self.assertEqual(event["deadlineCheck"], NOW)
        self.assertEqual(event["rulesUrl"], RULES)
        pin = event["stableId"]
        sources.terms.update(entryUntil="2026-12-24",entryDeadline="2026-12-24T18:00:00+09:00")
        from briefing import pardus
        from unittest.mock import patch
        with patch("briefing.read", side_effect=OSError), patch("briefing.refresh_notices",side_effect=lambda f,p,_:refresh_notices(f,p,Posters(),sources)),patch("briefing.PosterReader.finish"):
            again = pardus(NOW, first)
        event = next(r for r in again["items"] if r["postId"]==1)
        self.assertEqual(event["entryUntil"],"2026-12-24")
        self.assertEqual(event["stableId"],pin)
        self.assertNotIn("deadlineCheck",event)
        self.assertEqual(sources.visits.count(1),2)

    def test_reviewed_post_links_merge_one_edition_and_keep_saved_ids(self):
        from briefing import reconcile_pardus_editions
        from copy import deepcopy
        a = notice(71, start=DAY, stableId="first")
        b = notice(72, start=DAY, stableId="second", cancelledBy=72)
        review = dict(postId=71, related=[72, 73], start=DAY, name=NAME)
        feed = dict(items=[a, b], notices=[notice(73)], boardPosts=[dict(postId=73, posted=DAY)])
        reconcile_pardus_editions(feed, [review])
        event, = feed["items"]
        self.assertEqual((event["repostIds"], event["pinAliases"], event["entryState"]), ([72, 73], ["second"], "closed"))
        self.assertFalse(feed["notices"])
        snapshot = deepcopy(feed)
        self.assertEqual(reconcile_pardus_editions(feed, [review]), snapshot)
        feed["items"][0]["start"] = "2027-02-01"
        self.assertEqual(reconcile_pardus_editions(feed, [review])["items"][0]["start"], "2027-02-01")

    def test_same_edition_and_different_brackets(self):
        a = notice(1, start=DAY, stableId="saved")
        b = notice(2, start=DAY, name=NAME+" 참가접수", entryUntil="2026-12-25")
        c = notice(3, start=DAY, name=NAME.replace("64강","32강"))
        other_day = notice(4,start="2027-01-03")
        result = merge_editions(NOW,[b,c,other_day,a],{1:a})
        self.assertEqual(len(result["items"]),3)
        row = next(r for r in result["items"] if r["stableId"]=="saved")
        self.assertEqual(row["repostIds"],[2])
        self.assertEqual(row["entryUntil"],"2026-12-25")

    def test_unknown_dates_and_conflicting_terms(self):
        s = SourcesStub()
        s.body = "<p>신청 마감 12월 20일</p>"
        s.terms = {"start":DAY, "entryUntil":"2026-12-25"}
        row = notice(1,start=DAY,rulesUrl="https://www.dangumap.com/대회/123")
        result = refresh_notices({"checked":NOW,"items":[row],"notices":[]},{},Posters(),s)
        self.assertNotIn("entryUntil",result["items"][0])
        self.assertNotIn("entryUntil",facts_in_text("참가 접수\n대진표 12월 26일까지 공지\n신청기간 12월 1일부터",date(2026,12,7)))
        terms = facts_in_text("참가 접수\n12월 9일 24시 마감",date(2026,12,7))
        self.assertEqual(terms["entryDeadline"],"2026-12-10T00:00:00+09:00")

    def test_organizer_calendar_match_can_supply_cutoff(self):
        a = notice(1,start=DAY,end=DAY)
        b = dict(a,name=NAME+" 대회",entryUntil="2026-12-23",url=RULES)
        link_calendar_sources({"파두스":{"items":[a]},"대대당구":{"items":[b]}})
        self.assertEqual(a["calendarMatch"], b["name"])
        self.assertEqual(a["deadlineSource"], RULES)


class TitleHandicapTest(unittest.TestCase):
    def test_title_limit_with_unclear_basis_is_display_only(self):
        row={"name":"JMB배 24점이하 3쿠션당구대회 48강"}
        add_title_handicap(row)
        self.assertIn("24점 이하",row["eligibility"])
        self.assertNotIn("individual",row)
        self.assertNotIn("team",row)

    def test_explicit_basis_and_source_precedence(self):
        for title, key, bounds in [("합산 핸디 52점 이하", "team", {"max":52}),
                                   ("20점 이상 개인전", "individual", {"min":20})]:
            row={"name":title}
            add_title_handicap(row)
            self.assertEqual(row[key],bounds)
        for row in [{"name":"23~28점 이하 개인전"}, {"name":"24점 이하 개인전","eligibility":"주최 측 개정 요강"},
                    {"name":"24점 이하 18점 이상 개인전"}]:
            before=dict(row)
            add_title_handicap(row)
            self.assertEqual(row,before)
