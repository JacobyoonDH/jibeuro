"""간편 로그인·취소 수수료·노쇼 제한 규칙 (service 직접 호출)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("JIBEURO_DB", os.path.join(tempfile.mkdtemp(), "rules.sqlite3"))

from jibeuro import service  # noqa: E402

TRIP = {"workplace_id": "pyeonghwa", "ready_time": "01:40", "destination_id": "wangsimni", "option": "shuttle_direct"}


class RulesTest(unittest.TestCase):
    def setUp(self):
        service.reset()
        service.set_clock({"clock": "12:00"})
        self.tok = service.login_phone({"phone": "01077778888", "pin": "1234", "name": "테스트"})["token"]

    def tearDown(self):
        service.set_clock({"clock": None})

    def test_login(self):
        with self.assertRaises(service.AuthError):
            service.apply(TRIP, None, require_login=True)
        with self.assertRaises(ValueError):
            service.login_phone({"phone": "01077778888", "pin": "9999"})
        again = service.login_phone({"phone": "010-7777-8888", "pin": "1234"})
        self.assertEqual(again["user"]["name"], "테스트")
        self.assertEqual(service.me(again["token"])["user"]["id"], service.me(self.tok)["user"]["id"])

    def test_one_application_per_night_and_drop_shown(self):
        a = service.apply(TRIP, self.tok, require_login=True)
        self.assertTrue(a["application"]["run"])
        self.assertTrue(a["application"]["drop_est"])
        with self.assertRaises(ValueError):
            service.apply(TRIP, self.tok, require_login=True)
        self.assertEqual(service.me(self.tok)["active_application_id"], a["application"]["id"])

    def test_deadline(self):
        run = service.diagnose(TRIP)["run"]
        service.set_clock({"clock": service.T.add(run, -15)})
        with self.assertRaises(ValueError):
            service.apply(TRIP, self.tok, require_login=True)

    def test_cancel_free_before_confirmation(self):
        # 탑승 확정 전에는 마감 뒤라도 언제 취소해도 무료
        a = service.apply(TRIP, self.tok, require_login=True)["application"]
        run = a["run"]
        for before in (70, 30, 15, 5):
            service.set_clock({"clock": service.T.add(run, -before)})
            q = service.cancel_quote(a["id"])
            self.assertEqual((q["pct"], q["fee"], q["tier_idx"]), (0, 0, "pre"), before)
        r = service.cancel(a["id"], {}, self.tok)
        self.assertEqual(r["pct"], 0)

    def test_cancel_tiers(self):
        # 확정 뒤: 출발 1시간 전까지 무료, 마감(20분 전)까지 30%, 10분 전까지 50%, 그 뒤 100%
        a = service.apply(TRIP, self.tok, require_login=True)["application"]
        run = a["run"]
        real_status, real_board = service.application_status, service._board_time
        service.application_status = lambda app_id, *x, **k: {**real_status(app_id, *x, **k), "status": "assigned", "fare": 4000}
        service._board_time = lambda st, app_id: run
        try:
            for before, pct in ((70, 0), (60, 0), (45, 30), (20, 30), (15, 50), (10, 50), (5, 100), (-3, 100)):
                service.set_clock({"clock": service.T.add(run, -before)})
                q = service.cancel_quote(a["id"])
                self.assertEqual(q["pct"], pct, before)
                self.assertEqual(q["fee"], 4000 * pct // 100, before)
            service.set_clock({"clock": service.T.add(run, -15)})
            r = service.cancel(a["id"], {}, self.tok)
            self.assertEqual(r[1], 400)   # 수수료 동의 없이는 취소 안 됨
            r = service.cancel(a["id"], {"agree_fee": True}, self.tok)
            self.assertEqual(r["pct"], 50)
            self.assertEqual(service.published()["cancellations"][-1]["pct"], 50)
        finally:
            service.application_status, service._board_time = real_status, real_board

    def test_noshow_blocks_after_limit(self):
        uid = service.me(self.tok)["user"]["id"]
        for i in range(2):
            a = service.apply(TRIP, self.tok, require_login=True)["application"]
            d = service.dashboard("normal")
            plan = next((p for p in d["plans"] if any(a["id"] in t["riders"] for t in p["trips"])), None)
            if not plan:
                self.skipTest("가상 수요로는 배정되지 않음")
            service.publish({"level": "normal", "plan_id": plan["plan_id"]})
            st = service.application_status(a["id"])
            service.set_clock({"clock": service.T.add(st["board"]["time"], 10)})
            self.assertTrue(service.application_status(a["id"])["noshow"])
            self.assertFalse(service.cancel_quote(a["id"])["can_cancel"])
            # 다음 날 신청처럼: 오늘 신청을 지우고 시계를 되돌림
            with service._lock:
                s = service._load()
                s["applications"] = [x for x in s["applications"] if x["id"] != a["id"]]
                s["published"] = None
                service._save(s)
            service.set_clock({"clock": "12:00"})
        info = service.me(self.tok)["noshow"]
        self.assertEqual(info["noshow_recent"], 2)
        self.assertTrue(info["blocked_until"])
        with self.assertRaises(ValueError):
            service.apply(TRIP, self.tok, require_login=True)
        self.assertTrue(uid)


if __name__ == "__main__":
    unittest.main()
