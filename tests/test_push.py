"""웹 푸시: 구독 저장, 게시 때 탑승 확정·미편성 알림, 출발 10분 전 알림(한 번만), 실제 암호화 전송."""
import base64
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("JIBEURO_DB", os.path.join(tempfile.mkdtemp(), "push.sqlite3"))

from jibeuro import push, service  # noqa: E402

TRIP = {"workplace_id": "pyeonghwa", "ready_time": "03:00", "destination_id": "wangsimni", "option": "shuttle_direct"}
SUB = {"endpoint": "https://push.example/abc", "keys": {"p256dh": "p", "auth": "a"}}


@unittest.skipUnless(push.AVAILABLE, "pywebpush 미설치")
class PushTest(unittest.TestCase):
    def setUp(self):
        service.reset()
        service.set_clock({"clock": "12:00"})
        self.tok = service.login_phone({"phone": "01055554444", "pin": "1234", "name": "김민지"})["token"]
        self.sent = []
        self._orig = push._send_one
        push._send_one = lambda sub, payload, private, on_gone: self.sent.append((sub["endpoint"], payload)) or True

    def tearDown(self):
        push._send_one = self._orig
        service.set_clock({"clock": None})

    def _wait(self):
        for t in threading.enumerate():
            if t is not threading.current_thread() and t.daemon and t is not service._ticker:
                t.join(timeout=5)

    def test_key_is_stable_and_subscribe_needs_login(self):
        k = service.push_key()
        self.assertTrue(k["enabled"])
        self.assertEqual(len(base64.urlsafe_b64decode(k["key"] + "=")), 65)   # P-256 공개키(압축 안 함)
        self.assertEqual(service.push_key()["key"], k["key"])
        with self.assertRaises(service.AuthError):
            service.push_subscribe({"subscription": SUB}, None)
        with self.assertRaises(ValueError):
            service.push_subscribe({"subscription": {"endpoint": "http://x"}}, self.tok)
        service.push_subscribe({"subscription": SUB, "hello": True}, self.tok)
        self._wait()
        self.assertEqual(self.sent[0][1]["tag"], "hello")
        service.reset()   # 데모 초기화 뒤에도 구독은 남음
        self.assertEqual(len(service._load()["push"]["subs"]), 1)
        service.push_unsubscribe({"endpoint": SUB["endpoint"]})
        self.assertEqual(service._load()["push"]["subs"], {})

    def test_publish_and_reminder(self):
        service.push_subscribe({"subscription": SUB}, self.tok)
        a = service.apply(TRIP, self.tok, require_login=True)["application"]
        d = service.dashboard("normal")
        r = service.publish({"level": "normal", "plan_id": d["plans"][0]["plan_id"]})
        self._wait()
        self.assertEqual(r["pushed"], 1)
        _, msg = self.sent[-1]
        st = service.application_status(a["id"])
        if st["status"] == "assigned":
            self.assertIn(st["board"]["time"], msg["title"])
            n = len(self.sent)
            service.set_clock({"clock": service.T.add(st["board"]["time"], -30)})
            self.assertEqual(service.push_tick(), 0)            # 아직 30분 전
            service.set_clock({"clock": service.T.add(st["board"]["time"], -8)})
            self.assertEqual(service.push_tick(), 1)            # 10분 안
            self.assertEqual(service.push_tick(), 0)            # 한 번만
            self._wait()
            self.assertIn("분 뒤", self.sent[n][1]["title"])
        else:
            self.assertIn("편성되지 않았어요", msg["title"])

    def test_gone_subscription_is_removed(self):
        service.push_subscribe({"subscription": SUB}, self.tok)
        service._push_gone(SUB["endpoint"])
        self.assertEqual(service._load()["push"]["subs"], {})


@unittest.skipUnless(push.AVAILABLE, "pywebpush 미설치")
class PushWireTest(unittest.TestCase):
    """브라우저 대신 받는 쪽 키를 만들어, 서버가 보낸 암호문을 실제로 풀어 봄(표준 aes128gcm + VAPID 서명 머리말)."""

    def test_encrypted_payload_roundtrip(self):
        import http_ece
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        got = {}

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                got["body"] = self.rfile.read(int(self.headers["Content-Length"]))
                got["headers"] = dict(self.headers)
                self.send_response(201)
                self.end_headers()

            def log_message(self, *a):
                pass
        srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.handle_request, daemon=True).start()
        recv = ec.generate_private_key(ec.SECP256R1())
        auth = os.urandom(16)
        sub = {"endpoint": f"http://127.0.0.1:{srv.server_port}/push/x",
               "keys": {"p256dh": push._b64(recv.public_key().public_bytes(serialization.Encoding.X962,
                                                                           serialization.PublicFormat.UncompressedPoint)),
                        "auth": push._b64(auth)}}
        old = {k: os.environ.pop(k, None) for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy")}
        try:
            ok = push._send_one(sub, {"title": "탑승 확정 · 01:40 승차", "body": "평화시장 정류장"}, push._new_private(), lambda e: None)
        finally:
            os.environ.update({k: v for k, v in old.items() if v})
        self.assertTrue(ok)
        hd = {k.lower(): v for k, v in got["headers"].items()}
        self.assertEqual(hd.get("content-encoding"), "aes128gcm")
        self.assertTrue(hd.get("authorization", "").startswith("vapid t="), hd)
        plain = http_ece.decrypt(got["body"], private_key=recv, auth_secret=auth, version="aes128gcm")
        self.assertEqual(json.loads(plain)["title"], "탑승 확정 · 01:40 승차")


if __name__ == "__main__":
    unittest.main()
