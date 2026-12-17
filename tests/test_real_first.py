"""실제 신청 우선 편성(12-17): 실제 신청이 예측 승객을 대신하고 먼저 배정되며, 기준(예측 포함·예측만·실제만)을 나눠 본다."""
import os
import tempfile
import unittest

os.environ.setdefault("JIBEURO_DB", os.path.join(tempfile.mkdtemp(), "t.sqlite3"))
from jibeuro import service  # noqa: E402

TRIP = {"workplace_id": "migliore", "destination_id": "sinseol", "ready_time": "01:30", "option": "shuttle_direct",
        "place": {"name": "면목역", "coord": [37.588579, 127.087503]}}


def _sig(d):
    p = d["plans"][0]
    return [(t["trip_id"], sorted(t["riders"])) for t in p["trips"]], sorted(u["application_id"] for u in p["unassigned"])


class RealFirstTest(unittest.TestCase):
    def setUp(self):
        service.reset()
        service.set_clock({"clock": "00:50"})

    def tearDown(self):
        service.set_clock({"clock": None})
        service.reset()

    def _apply(self, **over):
        g = service.login_guest()
        return service.apply({**TRIP, **over}, g["token"], require_login=True)["application"]

    def test_forecast_basis_is_unchanged_by_real_applications(self):
        before = service.dashboard("normal")
        self.assertEqual(before["summary"]["replaced"], 0)
        self._apply()
        self._apply()
        after = service.dashboard("normal", "forecast")
        self.assertEqual(_sig(before), _sig(after))                       # 예측만 기준은 실제 신청이 들어와도 그대로
        self.assertEqual(after["summary"]["worker"], 0)

    def test_real_application_replaces_forecast_and_rides_first(self):
        base = service.dashboard("normal")
        ids = [self._apply()["id"], self._apply()["id"]]
        d = service.dashboard("normal")
        s = d["summary"]
        self.assertEqual(s["real_shuttle"], 2)
        self.assertLessEqual(s["total"], base["summary"]["total"] + 2)
        self.assertEqual(s["total"], base["summary"]["total"] + 2 - s["replaced"])   # 대신한 만큼 예측 승객이 빠짐
        for p in d["plans"]:
            if p["kind"] != "direct":
                continue
            riders = {r for t in p["trips"] for r in t["riders"]}
            self.assertTrue(set(ids) <= riders, "실제 신청은 먼저 배정")
            self.assertEqual(p["served_real"], 2)
            self.assertEqual(sum(t["real_riders"] + t["forecast_riders"] for t in p["trips"]), p["served"])

    def test_real_basis_runs_only_with_enough_real_riders(self):
        one = self._apply()
        d = service.dashboard("normal", "real")
        self.assertEqual(d["summary"]["total"], 1)
        p = d["plans"][0]
        self.assertEqual(p["trips"], [])                                  # 실제 1명뿐이면 최소 인원 미달로 운행하지 않음
        self.assertEqual([u["application_id"] for u in p["unassigned"]], [one["id"]])
        self.assertEqual(p["unassigned"][0]["reason_code"], "below_min_riders")
        two = self._apply()
        d = service.dashboard("normal", "real")
        p = next(x for x in d["plans"] if x["kind"] == "direct")
        self.assertEqual(sorted(r for t in p["trips"] for r in t["riders"]), sorted([one["id"], two["id"]]))
        self.assertTrue(all(not t["real_short"] and t["forecast_riders"] == 0 for t in p["trips"]))
        r = service.publish({"level": "normal", "plan_id": p["plan_id"], "basis": "real"})
        self.assertTrue(r["ok"])
        pub = service.published()["published"]
        self.assertEqual(pub["basis"], "real")
        self.assertEqual(sorted(pub["application_ids"]), sorted([one["id"], two["id"]]))

    def test_trips_without_real_riders_are_marked(self):
        d = service.dashboard("normal")
        self.assertTrue(all(t["real_short"] and t["real_riders"] == 0 for p in d["plans"] for t in p["trips"]))


if __name__ == "__main__":
    unittest.main()
