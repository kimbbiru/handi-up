import unittest
from datetime import datetime
from unittest.mock import patch

import broadcasts
import kbf_clubs as clubs
import match_results as mr


class ClubTest(unittest.TestCase):
    def test_club_archive(self):
        index = mr.read_json(mr.ROOT / "index.json")
        directory = {k: v for k, v in index.items() if k.startswith("KBF 생활체육 · ")}
        self.assertGreaterEqual(len(directory), 9)
        for title, files in directory.items():
            for key in files:
                e = mr.read_json(mr.ROOT / (key + ".json"))
                self.assertIn(e["start"], title)
                self.assertEqual(e["title"].split(" · 생활체육 ")[0], title.split(" · ", 2)[2])
                if not e.get("soopReviewedThrough"):
                    continue
                refs = e.pop("reviewedReplays", {})
                clubs.attach_replays(e)
                self.assertEqual(refs, e.get("reviewedReplays", {}))
                if "rubbers" in e:
                    self.assertTrue(all(str(i) in e["rubbers"] for i, _ in refs.values()))
                    self.assertEqual(len(e["draw"]), 63)

    def test_goseong_final_and_handicap(self):
        e = mr.read_json(mr.ROOT / "kbf_club_6199.json")
        final = e["draw"][0]
        self.assertEqual(e["matches"][final["index"]][1], "결승")
        self.assertEqual([e["matches"][int(i)][2] for i, r in e["rubbers"].items()
                          if r["tie"] == final["match"]], ["경기 277", "경기 279", "경기 281"])
        self.assertEqual(final["entrants"][final["winner"]], "B3 billiardsA")
        self.assertTrue(clubs.lower_score_win([["A", 17, 19], ["B", 17, 14]], 1))

    def test_club_replays_follow_official_game_ids(self):
        refs = set()
        for mx in (6287,6288,6289,6291,6292,6293,6295,6296,6310):
            event = mr.read_json(mr.ROOT / f"kbf_club_{mx}.json")
            expected = event.pop("reviewedReplays")
            clubs.attach_replays(event)
            self.assertEqual(event["reviewedReplays"], expected)
            for ref, (i, title) in expected.items():
                self.assertNotIn(ref, refs)
                self.assertIn("생활체육", title)
                refs.add(ref)
                if mx == 6310:
                    self.assertIn(str(i), event["rubbers"])
                    self.assertTrue(event["rubbers"][str(i)]["tie"])
            # The same position may now hold a different match.
            event.pop("reviewedReplays")
            i = next(iter(expected.values()))[0]
            event["matches"][i][4][0][0] = "changed"
            clubs.attach_replays(event)
            self.assertFalse(any(idx == i for idx, _ in event.get("reviewedReplays", {}).values()))
        self.assertGreaterEqual(len(refs),189)
        self.assertEqual(sum(ref.startswith("soop:215822299@") for ref in refs),5)

    def test_window(self):
        tour = {"start":"2026-12-16", "end":"2026-12-20"}
        for org in ["KBF", "PBA", "LPBA", "UMB"]:
            calendar = {org: {"items":[tour]}}
            with patch.object(broadcasts, "calendar", return_value=calendar), \
                    patch.object(clubs, "refresh") as club, patch.object(mr, "refresh") as pro, \
                    patch.object(mr, "manifest"):
                for day, hour, count in [(15,23,0), (16,0,1), (20,23,2), (21,2,3), (21,3,3)]:
                    mr.run(True, datetime(2026,12,day,hour,59,tzinfo=clubs.KST))
                    self.assertEqual(club.call_count, count)
                    self.assertEqual(pro.call_count, count)
                self.assertEqual(pro.call_args.args[0].isoformat(), "2026-12-20")
                with patch.dict(tour, cancelledBy="notice"):
                    mr.run(True, datetime(2026,12,17,tzinfo=clubs.KST))
                    self.assertEqual(club.call_count, 3)

    def test_club_formats(self):
        listing = ('<a href="info?gx=7&sx=8">[전문선수_캐롬]</a>'
                   '<a href="info?gx=7&sx=9">[생활체육선수_캐롬]</a>')
        options = ('<option value="10">[캐롬 - 3쿠션] 여자 개인전 B조</option>'
                   '<option value="11">[캐롬 - 1쿠션] 개인전</option>')
        with patch.object(clubs,"fetch",side_effect=[listing, options]):
            self.assertEqual(list(clubs.divisions("7")), [
                ("10","여자 개인전 B조",clubs.BASE+"result?gx=7&sx=9&mx=10")])

    def test_jecheon(self):
        results = [mr.read_json(mr.ROOT / f"kbf_club_{i}.json")
                   for i in [6287,6288,6289,6291,6292,6293,6295,6296]]
        for event in results:
            self.assertEqual(event["matches"][0][1],"결승")
            self.assertTrue(all(any(p[2] for p in m[4]) for m in event["matches"]))
        self.assertGreaterEqual(sum(len(e["matches"]) for e in results),365)
        self.assertEqual(results[0]["matches"][0][4][0],["김진우",13,22,1.692])
        self.assertEqual(results[3]["matches"][0][4][0],["조종현",26,16,.615])
        team = mr.read_json(mr.ROOT / "kbf_club_6310.json")
        self.assertGreaterEqual(len(team["draw"]),78)
        self.assertGreaterEqual(len(team["rubbers"]),232)
        self.assertEqual([p[2] for p in team["matches"][0][4]],[1,2])
        rubbers = {r["match"]:team["matches"][int(i)] for i,r in team["rubbers"].items()}
        self.assertEqual(len(rubbers),len(team["rubbers"]))
        self.assertEqual(rubbers["137125"][4][0][1:],[30,8,.267])
        self.assertEqual([r["winner"] for r in team["rubbers"].values()
                          if r["tie"] == team["draw"][0]["match"]], [0,1,1])
