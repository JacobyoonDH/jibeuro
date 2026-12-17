"""내 신청 내역·정기 신청·기사 탑승 확인·셔틀 위치·안심 귀가 공유 (service 직접 호출)."""
import datetime as dt
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("JIBEURO_DB", os.path.join(tempfile.mkdtemp(), "extras.sqlite3"))

from jibeuro import service  # noqa: E402

TRIP = {"workplace_id": "pyeonghwa", "ready_time": "03:00", "destination_id": "wangsimni", "option": "shuttle_direct"}


class ExtrasTest(unittest.TestCase):
    def setUp(self):
        service.reset()
        service.set_clock({"clock": "12:00"})
        self.tok = service.login_phone({"phone": "01055554444", "pin": "1234", "name": "김민지"})["token"]

    def tearDown(self):
        service.set_clock({"clock": None})

    def test_my_applications_and_cancel_shown(self):
        a = service.apply(TRIP, self.tok, require_login=True)["application"]
        items = service.my_applications(self.tok)["items"]
        self.assertEqual(items[0]["id"], a["id"])
        self.assertEqual(items[0]["status"], "waiting")
        service.cancel(a["id"], {}, self.tok)
        items = service.my_applications(self.tok)["items"]
        self.assertEqual([i["status"] for i in items], ["cancelled"])
        with self.assertRaises(service.AuthError):
            service.my_applications(None)

    def test_recurring_auto_apply_once(self):
        wd = dt.date.fromisoformat(service.service_date()).weekday()
        r = service.set_recurring({"days": [wd], "ready_time": "01:40", "workplace_id": "pyeonghwa",
                                   "destination_id": "wangsimni"}, self.tok)
        self.assertTrue(r["recurring"])
        items = service.my_applications(self.tok)["items"]
        self.assertEqual(len(items), 1)
        self.assertTrue(items[0]["auto"])
        # 취소한 뒤에는 같은 날 다시 자동 신청하지 않음
        service.cancel(items[0]["id"], {}, self.tok)
        service.run_auto_recurring()
        self.assertEqual([i["status"] for i in service.my_applications(self.tok)["items"]], ["cancelled"])
        self.assertIsNone(service.set_recurring({"off": True}, self.tok)["recurring"])
        with self.assertRaises(ValueError):
            service.set_recurring({"days": [], "ready_time": "01:40", "workplace_id": "pyeonghwa", "destination_id": "wangsimni"}, self.tok)

    def test_driver_live_home_share(self):
        a = service.apply(TRIP, self.tok, require_login=True)["application"]
        w = service.application_status(a["id"])["walk"]
        self.assertTrue(w["minutes"] >= 1 and w["to"])
        d = service.dashboard("normal")
        plan = next((p for p in d["plans"] if any(a["id"] in t["riders"] for t in p["trips"])), None)
        if not plan:
            self.skipTest("가상 수요로는 배정되지 않음")
        service.publish({"level": "normal", "plan_id": plan["plan_id"]})
        trips = service.driver_trips()["trips"]
        rider = next(r for t in trips for s in t["stops"] for r in s["riders"] if r["id"] == a["id"])
        self.assertEqual(rider["name"], "김**")
        lv = service.live_status(a["id"], self.tok)
        self.assertEqual(lv["shuttle"]["source"], "plan")
        self.assertEqual(service.live_status(a["id"], None)[1], 403)
        service.driver_board({"application_id": a["id"]})
        tid = next(t["trip_id"] for t in trips if any(r["id"] == a["id"] for s in t["stops"] for r in s["riders"]))
        service.driver_position({"trip_id": tid, "coord": [37.57, 127.01]})
        lv = service.live_status(a["id"], self.tok)
        self.assertTrue(lv["boarded_at"])
        self.assertEqual(lv["shuttle"]["source"], "gps")
        sh = service.make_share(a["id"], self.tok)
        self.assertEqual(service.shared_status(sh["token"])["boarded_at"], lv["boarded_at"])
        service.mark_home(a["id"], self.tok)
        self.assertTrue(service.shared_status(sh["token"])["home_at"])
        self.assertEqual(service.shared_status("nope")[1], 404)


if __name__ == "__main__":
    unittest.main()
