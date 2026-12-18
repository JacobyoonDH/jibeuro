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

    def test_run_start_end_and_alight(self):
        tid = self.plan["trips"][0]["trip_id"]
        service.driver_run({"trip_id": tid, "action": "start"})
        t = next(x for x in service.tonight()["trips"] if x["trip_id"] == tid)
        self.assertTrue(t["run"].get("started"))
        k = next(i for i, s in enumerate(self.plan["trips"][0]["stops"]) if s["alight"])
        service.driver_alight({"trip_id": tid, "stop": k})
        t = next(x for x in service.tonight()["trips"] if x["trip_id"] == tid)
        self.assertGreater(t["alight_done"], 0)
        service.driver_run({"trip_id": tid, "action": "end"})
        t = next(x for x in service.tonight()["trips"] if x["trip_id"] == tid)
        self.assertEqual(t["position"]["phase"], "done")
        service.driver_run({"trip_id": tid, "action": "undo"})
        service.driver_run({"trip_id": tid, "action": "undo"})
        t = next(x for x in service.tonight()["trips"] if x["trip_id"] == tid)
        self.assertEqual(t["run"], {})
        self.assertEqual(service.tonight()["checks"]["total"], 0)

    def test_split_has_taxi_and_per_run(self):
        sp = service.dashboard("normal")["plans"][0]["split"]
        self.assertGreater(sp["taxi_total"], 0)
        self.assertGreater(sp["per_run"], 0)

    def test_sensitivity_and_copilot_follow_basis(self):
        # 콘솔이 '실제 신청만'을 보고 있으면 운행 조건 비교·코파일럿도 실제 신청만으로 계산
        mixed = service.sensitivity("normal", "mixed")
        real = service.sensitivity("normal", "real")
        self.assertEqual(real["basis"], "real")
        self.assertEqual(real["total_applications"], service.dashboard("normal", "real")["summary"]["total"])
        self.assertLess(real["total_applications"], mixed["total_applications"])
        self.assertIn("bullets", service.copilot("normal", "real"))


if __name__ == "__main__":
    unittest.main()
