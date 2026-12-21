import re
import unittest
from unittest.mock import patch
import tempfile

import match_results as mr


class MatchResultsTest(unittest.TestCase):
    def test_official_draw_survives_partial_refresh(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(mr, "ROOT", mr.Path(tmp)):
            e = dict(id="kbf:event:1", organization="KBF", division="MEN",
                     display_title="2026 테스트", year=2026, start_date="2026-12-16")
            path = mr.ROOT / (mr.file_id(e) + ".json")
            before = {"kbfResult":"official", "draw":[{"match":"early"},{"match":"final"}]}
            mr.save(path, before)
            early = dict(id="early", event_id=e["id"], status="finished", round="R128",
                         format="points", sides=[dict(name="A", score=40),dict(name="B", score=20)])
            mr.store(e, [early])
            self.assertEqual(mr.read_json(path), before)
            mr.store(e, [early, dict(early, id="final", round="F")])
            self.assertEqual(mr.read_json(path)["matches"][-1][1], "결승")

    def test_extra_replays_are_unique_and_reviewed(self):
        reviews = {}
        for matches in mr.reviewed_replays().values():
            for _, _, videos in matches.values():
                for ref, title in videos:
                    video, _, chapter = ref.partition("@")
                    reviews.setdefault(video, []).append((chapter, title))
        seen = set()
        for row in mr.read_json(mr.ROOT / "extra" / "replays.json"):
            video = row["id"]
            self.assertNotIn(video, seen)
            seen.add(video)
            for chapter, title in reviews[video]:
                self.assertEqual(title, row["title"])
                if chapter:
                    start = int(chapter.lstrip("~").split("+")[0])
                    self.assertTrue(0 < start < row["seconds"])
            platform, key = video.split(":")
            prefix = {"yt": "https://www.youtube.com/watch?v=",
                      "soop": "https://vod.sooplive.com/player/"}[platform]
            self.assertEqual(row["url"], prefix + key)
            self.assertTrue(row.get("publishedAt") or row.get("verifiedReplayAt"))

    def test_separate_chapters_of_one_table(self):
        links = {}
        for index, second in enumerate((1844, 10834)):
            result = ["토너먼트", "32강", "", None, [["A"], ["B"]]]
            review = [result[:3], ["A", "B"], [[f"yt:5l5AvWT9FI4@{second}", "T4"]]]
            mr.attach_review(links, review, index, result)
        self.assertEqual(links["yt:5l5AvWT9FI4@1844"], [0, "T4"])
        self.assertEqual(links["yt:5l5AvWT9FI4@10834"], [1, "T4"])

    def test_public_files(self):
        keys = set()
        for files in mr.read_json(mr.ROOT / "index.json").values():
            keys.update(files)
        for key in keys:
            event = mr.read_json(mr.ROOT / (key + ".json"))
            self.assertEqual(mr.file_id(event), key)
            self.assertTrue(0 < len(event["matches"]) <= event["total"])
            draw = event["draw"]
            expected = [i for i, m in enumerate(event["matches"]) if m[0] == "토너먼트"]
            self.assertEqual([row["index"] for row in draw], expected)
            for row in draw:
                self.assertEqual(len(row["entrants"]), 2)
                self.assertEqual(len(row["high"]), 2)
                match = event["matches"][row["index"]]
                scores = match[3] or [p[2] for p in match[4]]
                if row.get("scoreSheetVerified"):
                    self.assertTrue(event["id"].startswith("kbf:club:") and row["kbf"])
                    self.assertIn(row["winner"], (0, 1))
                    self.assertLess(scores[row["winner"]], max(scores))
                elif row["winner"] is not None:
                    self.assertEqual(scores[row["winner"]], max(scores))
                if match[3]:
                    self.assertEqual(row["match"],match[5]["match"])
            for phase, label, group, sets, players, *details in event["matches"]:
                self.assertTrue(phase and label)
                self.assertEqual(len(players), 2)
                if sets:
                    self.assertEqual(len(sets), 2)
                    frames = details[0]["frames"]
                    self.assertEqual(sum(sets), len(frames))
                    self.assertEqual(sets, [sum(stats[i][0] > stats[1-i][0] for _, _, stats in frames)
                                            for i in range(2)])
                    self.assertEqual(sorted(f[0] for f in frames), list(range(1,len(frames)+1)))
                for name, inn, pts, avg in players:
                    self.assertTrue(name)
                    self.assertTrue(inn is None or inn > 0)
                    self.assertGreaterEqual(pts, 0)
                    self.assertTrue(avg is None or avg >= 0)

    def test_world_and_regular_tour(self):
        for code, expected in [(253, "리그"), (276, "토너먼트")]:
            event = mr.read_json(mr.ROOT / f"pba_tour_{code}.json")
            phases = {p for p, r, *_ in event["matches"] if r.startswith("32강")}
            self.assertEqual(phases, {expected})

    def test_league_entrants(self):
        for code in ("pba_tour_253", "pba_tour_254", "umb-event_308"):
            event = mr.read_json(mr.ROOT / (code + ".json"))
            league = event["leagueEntrants"]
            expected = {str(i) for i, m in enumerate(event["matches"]) if m[0] == "리그"}
            self.assertEqual(set(league), expected)
            self.assertTrue(all(len(pair) == 2 for pair in league.values()))
            self.assertTrue(any(str(p) in event["playerNames"] for pair in league.values() for p in pair))

    def test_reject_review_and_cross_event(self):
        event = {"id":"test"}
        self.assertIsNone(mr.compact(event, dict(event_id="test", sides=[], status="needs_review")))
        with self.assertRaises(ValueError):
            mr.compact(event, dict(event_id="other"))

    def test_shootout_and_namesakes(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(mr, "ROOT", mr.Path(tmp)):
            event = dict(id="fixture", organization="KBF", year=2026, division="MEN",
                         display_title="2026 테스트", start_date="2026-01-01")
            sides = [dict(name="동명", score=20, innings=10, match_points=i, player_id=str(i))
                     for i in (1, 2)]
            row = dict(event_id="fixture", id="m1", sides=sides, format="points",
                       status="finished", round="R16")
            mr.store(event, [row])
            draw = mr.read_json(mr.ROOT / "fixture.json")["draw"][0]
            self.assertNotEqual(*draw["entrants"])
            self.assertEqual(draw["winner"], 1)

    def test_reviewed_links_follow_the_match(self):
        review = [["토너먼트", "16강", ""], ["A", "B"], [["soop:12", "A vs B"]]]
        result = ["토너먼트", "16강", "", None, [["A"], ["B"]]]
        links = {}
        mr.attach_review(links, review, 1, [*result[:4], [["A"], ["C"]]])
        mr.attach_review(links, review, 2, ["토너먼트", "8강", *result[2:]])
        self.assertFalse(links)
        mr.attach_review(links, review, 7, result)
        self.assertEqual(links, {"soop:12": [7, "A vs B"]})
        with self.assertRaises(ValueError):
            mr.attach_review(links, review, 8, result)

    def test_clock_link_needs_original_game_time(self):
        result = ["토너먼트", "준결승", "", None, [["A"], ["B"]]]
        video = "yt:RG8SD99LM48@~9740+1760416371"
        review = [result[:3], ["A", "B"], [[video, "T2"]]]
        links = {}
        for start in (None, "bad", "2025-10-14T13:32:51", "2025-10-14T13:38:51+09:00"):
            mr.attach_review(links, review, 0, result, start)
        self.assertFalse(links)
        mr.attach_review(links, review, 0, result, "2025-10-14T13:32:51.720000+09:00")
        self.assertIn(video, links)

    def test_trimmed_replay_still_requires_original_game_clock(self):
        match = ["토너먼트", "512강", "", None, [["A"], ["B"]]]
        key = "yt:63LIfBH7jME@~3540+8598+1722657896"
        review = [match[:3], ["A", "B"], [[key, "T3"]]]
        links = {}
        mr.attach_review(links, review, 0, match, "2024-08-03T13:00:00+09:00")
        self.assertFalse(links)
        mr.attach_review(links, review, 0, match, "2024-08-03T13:04:56+09:00")
        self.assertIn(key, links)

    def test_reviewed_video_ids_are_unique(self):
        seen = set()
        for reviews in mr.reviewed_replays().values():
            for stage, players, videos in reviews.values():
                self.assertEqual(len(players), 2)
                self.assertIn(stage[0], ("토너먼트", "리그", "세부 경기"))
                for video, title in videos:
                    self.assertRegex(video, r"^(?:yt:[\w-]{11}(?:@(?:[1-9]\d*|~[1-9]\d*\+(?:[1-9]\d*\+)?\d{10}))?|soop:\d+(?:@[1-9]\d*)?)$")
                    key = re.sub(r"@~(\d+)\+(?:\d+\+)?\d+$", r"@\1", video)
                    self.assertNotIn(key, seen)
                    self.assertTrue(title.strip())
                    seen.add(key)

    def test_incomplete_fetch_preserves_file(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(mr, "ROOT", mr.Path(tmp)):
            event = dict(id="test", organization="UMB", year=2026, display_title="양구 월드컵",
                         end_date="2099-01-01", match_count=2)
            path = mr.ROOT / "test.json"
            mr.save(path, {"previous":True})
            with patch.object(mr, "get", side_effect=[[event], {"items":[{}],"total":1}]), patch.object(mr.time,"sleep"):
                mr.refresh()
            self.assertEqual(mr.read_json(path), {"previous":True})
