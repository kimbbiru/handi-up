import unittest
import soop_lessons


class LessonChannels(unittest.TestCase):
    def test_station_from_vod_owner_only(self):
        row = dict(title_no=123, auth="OPEN_ALL", grade=0, file_type="NORMAL",
                   reg_date="2026-12-20", title="당구 3쿠션 뒤돌리기 레슨",
                   user_nick="당구교실", vod_category_name="당구")
        for owner in ("teacher_01", None, "", "teacher/other", "https://example.org"):
            with self.subTest(owner=owner):
                item = soop_lessons.lesson(dict(row, user_id=owner), "2026-01-01", "2026-12-31")
                self.assertEqual(item["channel"], "당구교실")
                self.assertEqual(item.get("stationId"), owner if owner == "teacher_01" else None)
