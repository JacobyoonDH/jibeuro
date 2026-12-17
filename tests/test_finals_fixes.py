"""본선 전 마무리(12-17): 먼 목적지 셔틀 거리 제한, 셔틀 없는 이유, 회차 평균 요금, 게시 뒤 새 신청."""
import os
import tempfile
import unittest

os.environ.setdefault("JIBEURO_DB", os.path.join(tempfile.mkdtemp(), "t.sqlite3"))
from jibeuro import lastmile, service  # noqa: E402

SUWON = {"name": "수원역", "coord": [37.2656, 127.0001]}
TRIP = {"workplace_id": "migliore", "destination_id": "sinseol", "ready_time": "01:30", "option": "shuttle_direct",
        "place": {"name": "면목역", "coord": [37.588579, 127.087503]}}


class FinalsFixTest(unittest.TestCase):
    def setUp(self):
        service.reset()
        service.set_clock({"clock": "00:50"})

    def tearDown(self):
        service.set_clock({"clock": None})
        service.reset()

    def test_far_destination_gets_no_shuttle(self):
        ref = service._ref()
        self.assertEqual(ref["policy"]["share_max_km"], 18)
        dest, _ = lastmile.nearest_destination(ref, SUWON["coord"])
        body = {"workplace_id": "doota", "ready_time": "01:30", "destination_id": dest["id"], "place": SUWON}
        d = service.diagnose(body)
        self.assertIn("18km", d["far_shuttle"]["message"])
        self.assertFalse(any(o["id"].startswith("shuttle") and o.get("available") for o in d["options"]))
        self.assertFalse(str(d["recommended_option_id"]).startswith("shuttle"))
        g = service.login_guest()
        for opt in ("shuttle_direct", None):
            with self.assertRaises(ValueError):
                service.apply({**body, **({"option": opt} if opt else {})}, g["token"], require_login=True)

    def test_seoul_destination_keeps_shuttle(self):
        d = service.diagnose({"workplace_id": "doota", "ready_time": "01:30", "destination_id": "sinseol",
                              "place": {"name": "도봉산역", "coord": [37.6896, 127.0461]}})   # 동대문에서 약 14km
        self.assertNotIn("far_shuttle", d)
        self.assertTrue(next(o for o in d["options"] if o["id"] == "shuttle_direct")["available"])

    def test_no_shuttle_reason_when_wait_too_long(self):
        d = service.diagnose({"workplace_id": "doota", "ready_time": "01:00", "destination_id": "sinseol"})
        self.assertFalse(any(o["id"].startswith("shuttle") and o.get("available") for o in d["options"]))
        msg = d["no_shuttle"]["message"]
        self.assertIn("01:40", msg)
        self.assertIn("01:03 이후", msg)
        ok = service.diagnose({"workplace_id": "doota", "ready_time": "01:03", "destination_id": "sinseol"})
        self.assertNotIn("no_shuttle", ok)
        self.assertTrue(any(o["id"] == "shuttle_direct" and o.get("available") for o in ok["options"]))

    def test_trip_fare_avg_matches_split(self):
        d = service.dashboard("normal")
        plan = d["plans"][0]
        riders = sum(len(t["riders"]) for t in plan["trips"])
        self.assertTrue(riders)
        for t in plan["trips"]:
            self.assertGreater(t["fare_avg"], 0)
        service.publish({"level": "normal", "plan_id": plan["plan_id"]})
        sp = service.published()["published"]["split"]
        total = sum(t["fare_avg"] * len(t["riders"]) for t in plan["trips"])
        self.assertLessEqual(abs(total - sp["worker"]), 100 * riders)   # 회차 평균은 100원 단위로 반올림

    def test_new_applications_after_publish_are_counted(self):
        d = service.dashboard("normal")
        service.publish({"level": "normal", "plan_id": d["plans"][0]["plan_id"]})
        self.assertEqual(service.published()["new_since_publish"], [])
        g = service.login_guest()
        a = service.apply(dict(TRIP), g["token"], require_login=True)["application"]
        new = service.published()["new_since_publish"]
        self.assertEqual([x["id"] for x in new], [a["id"]])
        d = service.dashboard("normal")
        service.publish({"level": "normal", "plan_id": d["plans"][0]["plan_id"]})
        self.assertEqual(service.published()["new_since_publish"], [])

    def test_route_line_side_spur_is_trimmed(self):
        # 세종대로를 남쪽으로 가다 옆길로 약 45m 들어갔다 나오는 가지(경유지가 옆길에 붙은 경우)
        main = [[37.5670 - 0.0003 * k, 126.9770] for k in range(12)]
        spur = [[main[5][0], 126.9770 - 0.00017 * k] for k in (1, 2, 3, 2, 1)]
        path = main[:6] + spur + [[main[5][0] - 0.00002, 126.9770]] + main[6:]
        out = lastmile.trim_spurs(path)
        self.assertTrue(all(abs(p[1] - 126.9770) < 1e-6 for p in out), out)
        self.assertEqual(out[0], main[0])
        self.assertEqual(out[-1], main[-1])
        # 실제로 꺾이는 길(되돌아오지 않음)과 큰 우회는 그대로 둠
        turn = main[:6] + [[main[5][0], 126.9770 - 0.0005 * k] for k in range(1, 8)]
        self.assertEqual(lastmile.trim_spurs(turn), turn)
        self.assertEqual(lastmile.trim_spurs(main), main)

    def test_far_destination_without_run_is_still_far(self):
        # 탈 회차가 없는 시각(두타몰 01:00)이어도 먼 목적지는 '몇 시 이후 퇴근하면 신청 가능'이 아니라 범위 밖 안내
        ref = service._ref()
        dest, _ = lastmile.nearest_destination(ref, SUWON["coord"])
        d = service.diagnose({"workplace_id": "doota", "ready_time": "01:00", "destination_id": dest["id"], "place": SUWON})
        self.assertIn("far_shuttle", d)
        self.assertNotIn("no_shuttle", d)
        g = service.login_guest()
        with self.assertRaises(ValueError):
            service.apply({"workplace_id": "doota", "ready_time": "01:00", "destination_id": dest["id"], "place": SUWON}, g["token"], require_login=True)

    def test_far_destination_message_does_not_offer_shuttle(self):
        for wp, t, c in (("doota", "02:05", [37.7386, 127.0459]), ("pyeonghwa", "01:30", [37.7386, 127.0459]), ("doota", "01:30", [37.4563, 126.7052])):
            dest, _ = lastmile.nearest_destination(service._ref(), c)
            d = service.diagnose({"workplace_id": wp, "ready_time": t, "destination_id": dest["id"], "place": {"name": "먼 곳", "coord": c}})
            self.assertIn("far_shuttle", d)
            if d["headline"] != "합승 셔틀 운행 범위 밖이에요":
                self.assertNotIn("셔틀", d["message"], d["message"])
            self.assertFalse(any(o["id"].startswith("shuttle") and o.get("available") for o in d["options"]))

    def test_unassigned_can_apply_again_and_noshow_cannot(self):
        g = service.login_guest()
        bus = {"workplace_id": "pyeonghwa", "destination_id": "euljiro", "ready_time": "01:30", "option": "bus_only"}
        a = service.apply(dict(bus), g["token"], require_login=True)["application"]
        with self.assertRaises(ValueError):   # 확정 전에는 하룻밤 1건
            service.apply(dict(TRIP), g["token"], require_login=True)
        d = service.dashboard("normal")
        service.publish({"level": "normal", "plan_id": d["plans"][0]["plan_id"]})
        if service.application_status(a["id"])["status"] == "assigned":
            self.skipTest("배정된 경우")
        b = service.apply(dict(TRIP), g["token"], require_login=True)["application"]   # 편성에서 빠진 뒤에는 조건을 바꿔 다시 신청
        self.assertNotEqual(a["id"], b["id"])
        self.assertEqual(service.application_status(a["id"])[1], 404)

    def test_cancel_rejects_stale_fee(self):
        g = service.login_guest()
        a = service.apply(dict(TRIP), g["token"], require_login=True)["application"]
        r = service.cancel(a["id"], {"agree_fee": True, "fee_seen": 600}, g["token"])   # 화면이 본 금액과 다르면 거절
        self.assertEqual(r[1], 400)
        self.assertEqual(r[0]["error"], "fee_changed")
        self.assertTrue(service.cancel(a["id"], {"agree_fee": False, "fee_seen": 0}, g["token"])["ok"])

    def test_odd_home_area_does_not_break_dashboard(self):
        g = service.login_guest()
        service.apply({**TRIP, "home_area": ["강남구"]}, g["token"], require_login=True)
        self.assertTrue(service.dashboard("normal")["plans"])

    def test_bus_only_new_application_is_marked(self):
        d = service.dashboard("normal")
        service.publish({"level": "normal", "plan_id": d["plans"][0]["plan_id"]})
        g = service.login_guest()
        service.apply({"workplace_id": "pyeonghwa", "destination_id": "euljiro", "ready_time": "01:30", "option": "bus_only"}, g["token"], require_login=True)
        new = service.published()["new_since_publish"]
        self.assertEqual(len(new), 1)
        self.assertFalse(new[0]["shuttle"])


if __name__ == "__main__":
    unittest.main()
