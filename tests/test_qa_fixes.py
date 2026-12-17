"""자체 QA(12-16)에서 나온 오류의 회귀 검사."""
import datetime as dt
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("JIBEURO_DB", os.path.join(tempfile.mkdtemp(), "t.sqlite3"))
from jibeuro import service  # noqa: E402

TRIP = {"workplace_id": "migliore", "destination_id": "sinseol", "ready_time": "01:30", "option": "shuttle_direct",
        "place": {"name": "면목역", "coord": [37.588579, 127.087503]}}


class QaFixTest(unittest.TestCase):
    def setUp(self):
        service.reset()
        service.set_clock({"clock": "00:50"})

    def tearDown(self):
        service.set_clock({"clock": None})
        service.reset()

    def _apply(self, body=TRIP):
        g = service.login_guest()
        return g["token"], service.apply(dict(body), g["token"], require_login=True)["application"]

    def _publish(self):
        d = service.dashboard("normal")
        return service.publish({"level": "normal", "plan_id": d["plans"][0]["plan_id"]})

    def test_board_needs_owner_and_assignment(self):
        tok, a = self._apply()
        self.assertEqual(service.board("nope")[1], 404)
        self.assertEqual(service.board(a["id"], None)[1], 403)
        self.assertEqual(service.board(a["id"], tok)[1], 400)          # 확정 전에는 탑승 확인 안 됨
        self._publish()
        if service.application_status(a["id"])["status"] == "assigned":
            self.assertTrue(service.board(a["id"], tok)["ok"])

    def test_status_is_private(self):
        tok, a = self._apply()
        other = service.login_guest()["token"]
        self.assertEqual(service.application_status_for(a["id"], other)[1], 403)
        self.assertEqual(service.cancel_quote_for(a["id"], None)[1], 403)
        self.assertEqual(service.application_status_for(a["id"], tok)["status"], "waiting")

    def test_cancel_removes_rider_from_published_plan(self):
        tok, a = self._apply()
        self._publish()
        if service.application_status(a["id"])["status"] != "assigned":
            self.skipTest("배정되지 않은 경우")
        service.cancel(a["id"], {"agree_fee": True}, tok)
        pub = service.published()["published"]
        self.assertFalse(any(a["id"] in t["riders"] or any(a["id"] in (s.get("board") or []) for s in t["stops"]) for t in pub["plan"]["trips"]))
        self.assertFalse(any(r["id"] == a["id"] for t in service.driver_trips()["trips"] for s in t["stops"] for r in s["riders"]))

    def test_cancel_fee_uses_actual_boarding_time(self):
        tok, a = self._apply()
        self._publish()
        st = service.application_status(a["id"])
        if st["status"] != "assigned":
            self.skipTest("배정되지 않은 경우")
        board = st["board"]["time"]
        service.set_clock({"clock": service.T.add(board, -25)})
        self.assertEqual(service.cancel_quote(a["id"])["pct"], 30)
        service.set_clock({"clock": service.T.add(board, -15)})
        self.assertEqual(service.cancel_quote(a["id"])["pct"], 50)

    def test_publish_rejects_bad_input(self):
        self._apply()
        self.assertEqual(service.publish({"level": "normal", "plan_id": "B@1"})[1], 400)
        d = service.dashboard("normal")
        service.publish({"level": "bogus", "plan_id": d["plans"][0]["plan_id"]})
        self.assertEqual(service.published()["published"]["level"], "normal")

    def test_driver_can_check_any_rider_in_plan(self):
        self._publish()
        trips = service.driver_trips()["trips"]
        rid = next(r["id"] for t in trips for s in t["stops"] for r in s["riders"])
        self.assertTrue(service.driver_board({"application_id": rid}).get("ok"))
        self.assertEqual(service.driver_board({"application_id": "ZZZ"})[1], 404)
        self.assertEqual(service.driver_position({"trip_id": "nope", "coord": [37.57, 127.0]})[1], 404)
        with self.assertRaises(ValueError):
            service.driver_position({"trip_id": trips[0]["trip_id"], "coord": [1, 2]})

    def test_morning_visitor_sees_trip_as_not_departed(self):
        trip = {"stops": [{"time": "01:40", "coord": [37.57, 127.0], "name": "두타 앞"}, {"time": "02:10", "coord": [37.56, 127.04], "name": "왕십리"}], "path": None}
        for now in ("08:30", "15:00", "23:50", "01:00"):
            self.assertEqual(service._trip_estimate(trip, now)["phase"], "before", now)
        self.assertEqual(service._trip_estimate(trip, "01:50")["phase"], "moving")
        self.assertEqual(service._trip_estimate(trip, "03:00")["phase"], "done")

    def test_yesterday_does_not_leak_into_tonight(self):
        tok, a = self._apply()
        self._publish()
        real = service.now_kst
        with mock.patch.object(service, "now_kst", lambda: real() + dt.timedelta(days=1)):
            self.assertIsNone(service.published()["published"])
            d = service.dashboard("normal")
            self.assertNotIn(a["id"], [x["id"] for x in d["applications"] + d.get("other_applications", [])])
            self.assertEqual(service.driver_trips()["trips"], [])

    def test_assistant_input_is_bounded(self):
        import time
        t = time.time()
        r = service.assistant({"text": "두타 1시 반 왕십리 " + "가" * 50000, "context": "x"})
        self.assertLess(time.time() - t, 3)
        self.assertIn("parse", r)
        self.assertIn("parse", service.assistant({"text": None, "context": {"place_ask": {"name": "x", "coord": [1]}}}))

    def test_assistant_out_of_hours_explains_service_hours(self):
        r = service.assistant({"text": "밀리오레에서 밤 10시에 끝나고 왕십리 가요", "context": {}})
        if r["parse"]["intent"] == "trip":
            self.assertIsNone(r["diagnosis"])
            self.assertIn("이용 시간", r["parse"]["reply"])
            self.assertNotIn("ready_time", r["context"])
        r = service.assistant({"text": "", "context": {"workplace_id": "migliore", "destination_id": "wangsimni", "ready_time": "22:00"}})
        r = service.assistant({"text": "밀리오레에서 1시 반에 끝나고 왕십리 가요", "context": {}})
        self.assertIsNotNone(r["diagnosis"])

    def test_exit_of_long_station_name(self):
        self.assertEqual(service._place_core("동대문역사문화공원역 1번출구"), "동대문역사문화공원역")
        self.assertEqual(service._place_core("역삼역 3번출구"), "역삼역")
        self.assertEqual(service._place_core("안암역 6번출구"), "안암역")
        for no in ("어 아닌데", "네 아닌 것 같아요", "어 잠깐만요", "맞아요? 거기 어디예요"):
            self.assertFalse(service._affirms(no), no)
        for yes in ("네", "네 맞아요", "응", "맞아요", "넹"):
            self.assertTrue(service._affirms(yes), yes)

    def test_guest_cannot_set_recurring(self):
        g = service.login_guest()
        with self.assertRaises(ValueError):
            service.set_recurring({"days": [0], "ready_time": "01:30", "workplace_id": "doota", "destination_id": "wangsimni"}, g["token"])

    def test_bus_plan_never_wraps_past_morning(self):
        d = service.diagnose({"workplace_id": "pyeonghwa", "destination_id": "euljiro", "ready_time": "00:50",
                              "place": {"name": "김포공항", "coord": [37.5623, 126.8013]}})
        for o in d["options"]:
            for leg in o.get("legs") or []:
                self.assertGreaterEqual(leg.get("minutes", 0), 0, leg)
                self.assertLess(leg.get("minutes", 0), 200, leg)


if __name__ == "__main__":
    unittest.main()
