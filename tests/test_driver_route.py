"""기사 화면·진행판: 운행 확정 때 정류 지점마다 내리는 사람이 적히고, 경유 순서가 그대로 내려가는지."""
import os
import tempfile
import unittest

os.environ.setdefault("JIBEURO_DB", os.path.join(tempfile.mkdtemp(), "t.sqlite3"))

from jibeuro import service  # noqa: E402


class DriverRoute(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        service.reset()
        d = service.dashboard("normal")
        r = service.publish({"level": "normal", "plan_id": d["plans"][0]["plan_id"]})
        cls.plan = (r[0] if isinstance(r, tuple) else r)["plan"]

    def test_every_rider_alights_once(self):
        for t in self.plan["trips"]:
            off = [r for s in t["stops"] for r in s["alight"]]
            self.assertEqual(sorted(off), sorted(t["riders"]), t["trip_id"])
            for s in t["stops"]:
                self.assertFalse(set(s["alight"]) & set(s.get("board", [])))

    def test_driver_and_tonight_show_stop_order(self):
        d = service.driver_trips()
        self.assertTrue(d["trips"])
        for t in d["trips"]:
            times = [s["time"] for s in t["stops"]]
            self.assertEqual(times, sorted(times))
            self.assertEqual(sum(len(s["riders"]) for s in t["stops"]), sum(s["alight"] for s in t["stops"]))
            self.assertTrue(all(len(s["alight_riders"]) == s["alight"] for s in t["stops"]))
        tn = service.tonight()
        for t in tn["trips"]:
            self.assertEqual(sum(s["board"] for s in t["stops"]), t["riders"])
            self.assertEqual(sum(s["alight"] for s in t["stops"]), t["riders"])


if __name__ == "__main__":
    unittest.main()
