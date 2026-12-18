"""로그인 없이 바로 체험(본선 심사): 임시 계정으로 신청까지, 콘솔은 열되 위험한 기능은 비밀번호."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("JIBEURO_DB", os.path.join(tempfile.mkdtemp(), "t.sqlite3"))
from jibeuro import service  # noqa: E402


class OpenDemoTest(unittest.TestCase):
    def setUp(self):
        service._sandboxes.clear()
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

    def _apply(self):
        r = service.login_guest()
        return service.apply({"workplace_id": "doota", "destination_id": "wangsimni", "ready_time": "01:30", "option": "shuttle_direct"},
                             r["token"], require_login=True)["application"]

    def test_console_gate_gives_each_visitor_own_copy(self):
        with mock.patch.object(service, "admin_password", lambda: "secret"):
            g = lambda sid, tok=None, path="/api/admin/dashboard": service.admin_gate(path, tok, sid)
            a, b = g("a"), g("b")
            self.assertTrue(isinstance(a, str) and isinstance(b, str) and a != b)   # 기다림 없이 각자 사본
            self.assertEqual(g("a"), a)
            self.assertIsNone(g("b", tok="secret"))                       # 운영자는 실제 기록
            self.assertIsNone(g("b", path="/api/admin/driver/board"))     # 확정한 적 없는 사람의 기사 화면은 실제 기록
            self.assertIsInstance(g("b", path="/api/admin/reset"), str)   # 내 사본 되돌리기는 누구나
            for p in ("/api/admin/clock", "/api/admin/settings", "/api/admin/backup", "/api/admin/restore"):
                self.assertEqual(g("b", path=p)[1], 401, p)               # 실제 기록을 건드리는 기능은 여전히 비밀번호
            self.assertTrue(isinstance(g(""), str) and isinstance(g("a b/../x"), str))

    def test_sandbox_publish_and_reset_leave_real_and_others_alone(self):
        app = self._apply()
        real_before = service.published()["published"]
        self.assertIsNone(real_before)
        with mock.patch.object(service.push, "send_many", side_effect=AssertionError("알림이 나가면 안 됨")):
            with service.sandbox_scope("c:a"):
                d = service.dashboard("normal")
                self.assertIn(app["id"], [x["id"] for x in d["applications"] + d["other_applications"]])
                r = service.publish({"level": "normal", "plan_id": d["plans"][0]["plan_id"]})
                self.assertTrue(r["ok"] and r["sandbox"])
                self.assertTrue(service.published()["published"]["sandbox"])
                self.assertTrue(service.published()["mode"]["sandbox"])
        self.assertIsNone(service.published()["published"])               # 실제 기록은 그대로
        self.assertFalse(service.published()["mode"]["sandbox"])
        self.assertIsNone(service.store.load()["published"])
        with service.sandbox_scope("c:b"):
            self.assertIsNone(service.published()["published"])           # 다른 사람의 콘솔도 그대로
        late = self._apply()                                              # 그 뒤 들어온 실제 신청도 내 콘솔에 바로 보임
        with service.sandbox_scope("c:a"):
            self.assertEqual(service.published()["app_count"], 2)
            self.assertIn(late["id"], [n["id"] for n in service.published()["new_since_publish"]])
        tok = service.login_guest()["token"]
        mine = service.apply({"workplace_id": "doota", "destination_id": "wangsimni", "ready_time": "01:40", "option": "shuttle_direct"},
                             tok, require_login=True)["application"]
        service.cancel(mine["id"], {}, tok)                               # 실제 취소도 바로 반영
        with service.sandbox_scope("c:a"):
            p = service.published()
            self.assertEqual(p["app_count"], len([a for a in service.store.load()["applications"]]))
            self.assertEqual(p["cancellations"], service.store.load()["cancellations"])
            self.assertTrue(p["published"]["sandbox"])                    # 내 확정은 그대로
            self.assertEqual(service.reset(), {"ok": True, "sandbox": True})
            self.assertIsNone(service.published()["published"])           # 내 콘솔만 처음으로
        self.assertGreaterEqual(len(service.store.load()["applications"]), 2)   # 되돌려도 실제 신청은 남음

    def test_untouched_console_mirrors_real_publish(self):
        self._apply()
        with service.sandbox_scope("c:m"):
            self.assertIsNone(service.published()["published"])
        d = service.dashboard("normal")
        service.publish({"level": "normal", "plan_id": d["plans"][0]["plan_id"]})   # 운영자가 실제로 확정
        with service.sandbox_scope("c:m"):
            self.assertTrue(service.published()["published"])            # 아무것도 누르지 않은 콘솔은 실제 기록을 비춤
            self.assertTrue(service.tonight()["published"])
            service.unpublish()                                           # 여기서 취소해도
            self.assertIsNone(service.published()["published"])
        self.assertTrue(service.published()["published"])                # 실제 확정은 그대로
        service.unpublish()

    def test_driver_follows_own_sandbox_publish(self):
        self._apply()
        with mock.patch.object(service, "admin_password", lambda: "secret"):
            key = service.admin_gate("/api/admin/dashboard", None, "drv")
            with service.sandbox_scope(key):
                d = service.dashboard("normal")
                service.publish({"level": "normal", "plan_id": d["plans"][0]["plan_id"]})
            self.assertEqual(service.admin_gate("/api/admin/driver", None, "drv"), key)
            self.assertIsNone(service.admin_gate("/api/admin/driver", None, "other"))
            with service.sandbox_scope(key):
                self.assertTrue(service.driver_trips()["trips"])
                service.unpublish()
            self.assertIsNone(service.admin_gate("/api/admin/driver", None, "drv"))
        self.assertEqual(service.driver_trips()["trips"], [])

    def test_sandbox_count_is_capped(self):
        service._sandboxes.clear()
        for i in range(service.SANDBOX_MAX + 5):
            with service.sandbox_scope(f"c:n{i}"):
                service._load()
        self.assertEqual(len(service._sandboxes), service.SANDBOX_MAX)
        self.assertNotIn("c:n0", service._sandboxes)
        service._sandboxes.clear()

    def test_can_be_turned_off(self):
        with mock.patch.dict(os.environ, {"JIBEURO_OPEN_DEMO": "0"}), mock.patch.object(service, "admin_password", lambda: "secret"):
            self.assertFalse(service.admin_allowed("/api/admin/dashboard", None))
            self.assertFalse(service.meta()["open_demo"])
            with self.assertRaises(ValueError):
                service.login_guest()


if __name__ == "__main__":
    unittest.main()
