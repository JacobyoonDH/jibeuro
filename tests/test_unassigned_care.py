"""미편성 줄이기: 연속 미편성 우선, 신청 전 배정 가능성, 미편성 택시 합승 안내."""
import os
import tempfile
import unittest

os.environ.setdefault("JIBEURO_DB", os.path.join(tempfile.mkdtemp(), "t.db"))

from jibeuro import service  # noqa: E402


class UnassignedCare(unittest.TestCase):
    def test_miss_count_excludes_today_and_old(self):
        m = {"u1": ["2026-12-01", "2026-12-07", "2026-12-08", "2026-11-01"]}
        self.assertEqual(service._miss_count(m, "u1", "2026-12-08"), 2)
        self.assertEqual(service._miss_count(m, None, "2026-12-08"), 0)

    def test_record_misses_resets_on_assignment(self):
        st = {"applications": [{"id": "W1", "user_id": "u1", "service_date": "2026-12-08"},
                               {"id": "W2", "user_id": "u2", "service_date": "2026-12-08"}],
              "misses": {"u2": ["2026-12-07"]}}
        plan = {"unassigned": [{"application_id": "W1"}], "trips": [{"riders": ["W2"]}]}
        service._record_misses(st, plan, "2026-12-08")
        self.assertEqual(st["misses"], {"u1": ["2026-12-08"]})

    def test_assign_chance_shape(self):
        r = service.assign_chance({"workplace_id": "migliore", "ready_time": "02:40", "destination_id": "sinseol",
                                   "place": {"name": "의정부역", "coord": [37.7385, 127.0459]}})
        self.assertIn(r["level"], ("high", "low"))
        self.assertTrue(r["message"])


if __name__ == "__main__":
    unittest.main()
