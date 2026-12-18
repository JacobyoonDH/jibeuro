"""QR 승차권(서명·기사 스캔)과 알림 3종(접수·탑승 확정·미편성 취소)."""
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("JIBEURO_DB", os.path.join(tempfile.mkdtemp(), "qr.sqlite3"))

from jibeuro import push, service  # noqa: E402

TRIP = {"workplace_id": "pyeonghwa", "ready_time": "03:00", "destination_id": "wangsimni", "option": "shuttle_direct"}
SUB = {"endpoint": "https://push.example/qr", "keys": {"p256dh": "p", "auth": "a"}}


class QrBoardTest(unittest.TestCase):
    def setUp(self):
        service.reset()
        service.set_clock({"clock": "12:00"})
        self.tok = service.login_phone({"phone": "01055553333", "pin": "1234", "name": "박서준"})["token"]
        self.a = service.apply(TRIP, self.tok, require_login=True)["application"]
        d = service.dashboard("normal")
        service.publish({"level": "normal", "plan_id": d["plans"][0]["plan_id"]})
        self.st = service.application_status(self.a["id"])

    def tearDown(self):
        service.set_clock({"clock": None})

    def test_qr_boards_rider(self):
        if self.st["status"] != "assigned":
            self.skipTest("이 자료에서는 편성되지 않음")
        qr = self.st["qr"]
        self.assertTrue(qr.startswith("JB1." + self.a["id"] + "."))
        r = service.driver_board({"qr": qr, "trip_id": self.st["trip"]["trip_id"]})
        self.assertTrue(r["ok"])
        self.assertEqual(r["rider"]["id"], self.a["id"])
        self.assertEqual(r["rider"]["name"], "박**")
        self.assertTrue(service.application_status(self.a["id"])["boarded_at"])
        self.assertTrue(service.driver_board({"qr": qr})["rider"]["already"])

    def test_bad_or_old_qr_rejected(self):
        if self.st["status"] != "assigned":
            self.skipTest("이 자료에서는 편성되지 않음")
        body, code = service.driver_board({"qr": self.st["qr"][:-1] + ("0" if self.st["qr"][-1] != "0" else "1")})
        self.assertEqual((code, body["error"]), (400, "bad_qr"))
        body, code = service.driver_board({"qr": "https://example.com"})
        self.assertEqual(code, 400)
        body, code = service.driver_board({"qr": self.st["qr"], "trip_id": "다른차"})
        self.assertEqual((code, body["error"]), (409, "other_trip"))
        self.assertFalse(service.application_status(self.a["id"])["boarded_at"])
        # 다시 운행 확정하면 예전 QR은 못 씀
        d = service.dashboard("normal")
        service.publish({"level": "normal", "plan_id": d["plans"][0]["plan_id"]})
        body, code = service.driver_board({"qr": self.st["qr"]})
        self.assertEqual(code, 400)


@unittest.skipUnless(push.AVAILABLE, "pywebpush 미설치")
class NotifyTest(unittest.TestCase):
    def setUp(self):
        service.reset()
        service.set_clock({"clock": "12:00"})
        self.sent = []
        self._orig = push._send_one
        push._send_one = lambda sub, payload, private, on_gone: self.sent.append((sub["endpoint"], payload)) or True

    def tearDown(self):
        push._send_one = self._orig
        service.push_unsubscribe({"endpoint": SUB["endpoint"]})
        service.set_clock({"clock": None})

    def _wait(self):
        for t in threading.enumerate():
            if t is not threading.current_thread() and t.daemon and t is not service._ticker:
                t.join(timeout=5)

    def test_apply_sends_receipt(self):
        tok = service.login_phone({"phone": "01055552222", "pin": "1234", "name": "이하늘"})["token"]
        service.push_subscribe({"subscription": SUB}, tok)
        r = service.apply(TRIP, tok, require_login=True)
        self._wait()
        msg = self.sent[-1][1]
        self.assertIn("접수", msg["title"])
        self.assertIn(r["run"], msg["title"])
        self.assertIn(r["apply_deadline"], msg["body"])

    def test_unassigned_messages(self):
        st = {"published": {"plan": {"trips": [], "unassigned": [{"application_id": "W0002", "reason": "같은 시간대·방향 신청이 적어요."}]},
                            "application_ids": ["W0002"], "walk_ids": ["W0003"], "bus_ids": ["W0004"]},
              "applications": [{"id": i, "user_id": "u" + i} for i in ("W0002", "W0003", "W0004")]}
        msgs = {uid: m for uid, m in service._publish_messages(st)}
        self.assertIn("취소", msgs["uW0002"]["title"])
        self.assertIn("사유: 같은 시간대·방향 신청이 적어요.", msgs["uW0002"]["body"])
        self.assertIn("걸어", msgs["uW0003"]["title"])
        self.assertIn("심야버스", msgs["uW0004"]["title"])
        for m in msgs.values():
            self.assertIn("수수료는 없어요", m["body"])


if __name__ == "__main__":
    unittest.main()
