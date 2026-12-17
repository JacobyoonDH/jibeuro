"""로그인 없이 바로 체험(본선 심사): 임시 계정으로 신청까지, 콘솔은 열되 위험한 기능은 비밀번호."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("JIBEURO_DB", os.path.join(tempfile.mkdtemp(), "t.sqlite3"))
from jibeuro import service  # noqa: E402


class OpenDemoTest(unittest.TestCase):
    def setUp(self):
        service.reset()
        service.set_clock({"clock": "00:50"})

    def tearDown(self):
        service.set_clock({"clock": None})
        service.reset()

    def test_guest_can_apply_and_shows_in_console(self):
        r = service.login_guest()
        self.assertEqual(r["user"]["kind"], "guest")
        self.assertNotIn("pin_hash", r["user"])
        a = service.apply({"workplace_id": "doota", "destination_id": "wangsimni", "ready_time": "01:30", "option": "shuttle_direct"},
                          r["token"], require_login=True)["application"]
        d = service.dashboard("normal")
        self.assertIn(a["id"], [x["id"] for x in d["applications"] + d["other_applications"]])
        self.assertEqual(service.me(r["token"])["active_application_id"], a["id"])
        self.assertNotEqual(service.login_guest()["user"]["id"], r["user"]["id"])   # 사람마다 다른 임시 계정

    def test_console_open_but_destructive_locked(self):
        with mock.patch.object(service, "admin_password", lambda: "secret"):
            for p in ("/api/admin/dashboard", "/api/admin/publish", "/api/admin/published", "/api/admin/tonight", "/api/admin/demand_model"):
                self.assertTrue(service.admin_allowed(p, None), p)
            for p in service.ADMIN_LOCKED:
                self.assertFalse(service.admin_allowed(p, None), p)
                self.assertFalse(service.admin_allowed(p, "wrong"), p)
                self.assertTrue(service.admin_allowed(p, "secret"), p)

    def test_console_one_person_at_a_time(self):
        clock = [1000.0]
        service._seat["sid"] = None
        with mock.patch.object(service, "admin_password", lambda: "secret"), mock.patch.object(service, "_seat_now", lambda: clock[0]):
            g = lambda sid, active=True, tok=None, path="/api/admin/dashboard": service.admin_gate(path, tok, sid, active)
            self.assertIsNone(g("a"))
            no = g("b")
            self.assertEqual((no[1], no[0]["error"]), (423, "console_busy"))
            self.assertIsNone(g("b", tok="secret"))                       # 운영자는 언제나 들어감
            self.assertIsNone(g("b", path="/api/admin/driver/board"))     # 기사 화면은 자리와 무관
            self.assertEqual(g("b", path="/api/admin/reset")[1], 401)     # 잠긴 기능은 여전히 비밀번호
            clock[0] += 100
            self.assertIsNone(g("a", active=False))                       # 화면만 켜 둔 요청은 자리를 늘리지 않음
            clock[0] += 100
            self.assertIsNone(g("b"))                                     # 3분 넘게 안 만지면 다음 사람에게
            self.assertEqual(g("a")[1], 423)
            service.seat_release({"sid": "b"})
            self.assertEqual(g("a")[1], 423)                              # 새로 고침일 수 있어 잠깐은 자리를 둠
            self.assertIsNone(g("b"))                                     # 같은 사람이 돌아오면 그대로
            service.seat_release({"sid": "b"})
            clock[0] += 9
            self.assertIsNone(g("a"))                                     # 창을 닫고 몇 초 지나면 빔
            for _ in range(31):                                          # 계속 쓰더라도 기다리는 사람이 있으면 10분 뒤 넘김
                clock[0] += 20
                w = g("c"); g("a")
            w = g("c")
            self.assertIsNone(w)
            self.assertEqual(g("a")[1], 423)
            service._seat["sid"] = None

    def test_can_be_turned_off(self):
        with mock.patch.dict(os.environ, {"JIBEURO_OPEN_DEMO": "0"}), mock.patch.object(service, "admin_password", lambda: "secret"):
            self.assertFalse(service.admin_allowed("/api/admin/dashboard", None))
            self.assertFalse(service.meta()["open_demo"])
            with self.assertRaises(ValueError):
                service.login_guest()


if __name__ == "__main__":
    unittest.main()
