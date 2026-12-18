"""FastAPI 버전(jibeuro.asgi)이 표준 라이브러리 서버와 같은 API를 주는지 확인. fastapi 가 없으면 건너뜁니다."""
import os, tempfile, unittest

try:
    from fastapi.testclient import TestClient
except Exception:  # pragma: no cover
    TestClient = None


@unittest.skipIf(TestClient is None, "fastapi 미설치")
class AsgiTest(unittest.TestCase):
    def setUp(self):
        os.environ["JIBEURO_DB"] = os.path.join(tempfile.mkdtemp(), "t.sqlite3")
        from jibeuro.asgi import app
        self.c = TestClient(app)
        self.c.post("/api/admin/reset")

    def test_pages_and_flow(self):
        for u in ["/api/health", "/worker/", "/console/", "/api/meta"]:
            self.assertEqual(self.c.get(u).status_code, 200, u)
        self.c.post("/api/admin/clock", json={"clock": "12:00"})
        body = {"workplace_id": "pyeonghwa", "ready_time": "01:40", "destination_id": "wangsimni", "option": "shuttle_direct"}
        self.assertEqual(self.c.post("/api/applications", json=body).status_code, 401)   # 로그인 필요
        tok = self.c.post("/api/auth/phone", json={"phone": "010-1234-5678", "pin": "1234", "name": "시연"}).json()["token"]
        h = {"X-User-Token": tok}
        self.assertEqual(self.c.get("/api/me", headers=h).json()["user"]["phone_mask"], "010-****-5678")
        a = self.c.post("/api/applications", json=body, headers=h).json()["application"]
        q = self.c.get(f"/api/applications/{a['id']}/cancel_quote", headers=h).json()
        self.assertEqual(q["pct"], 0)
        self.assertEqual(self.c.post(f"/api/applications/{a['id']}/cancel").status_code, 403)   # 남의 신청
        self.assertEqual(self.c.post(f"/api/applications/{a['id']}/cancel", headers=h).status_code, 200)
        a = self.c.post("/api/applications", json=body, headers=h).json()["application"]
        d = self.c.get("/api/admin/dashboard?level=normal").json()
        r = self.c.post("/api/admin/publish", json={"level": "normal", "plan_id": d["plans"][0]["plan_id"]})
        self.assertEqual(r.status_code, 200)
        s = self.c.get(f"/api/applications/{a['id']}", headers=h).json()
        self.assertIn(s["status"], ("assigned", "unassigned"))
        self.assertEqual(self.c.get("/api/applications/NOPE").status_code, 404)
        self.assertEqual(self.c.post("/api/diagnose", json={"workplace_id": "xx", "ready_time": "01:40",
                                                            "destination_id": "wangsimni"}).status_code, 400)


@unittest.skipIf(TestClient is None, "fastapi 미설치")
class AdminGuardTest(unittest.TestCase):
    def test_password(self):
        os.environ["JIBEURO_ADMIN_PASSWORD"] = "pw1"
        os.environ["JIBEURO_OPEN_DEMO"] = "0"   # 바로 체험을 끈 상태에서만 콘솔이 비밀번호로 잠김
        try:
            from jibeuro.asgi import app
            c = TestClient(app)
            self.assertEqual(c.get("/api/admin/dashboard").status_code, 401)
            self.assertEqual(c.get("/api/admin/dashboard", headers={"X-Admin-Token": "pw1"}).status_code, 200)
            self.assertEqual(c.get("/api/meta").status_code, 200)   # 근로자 쪽은 잠그지 않음
        finally:
            del os.environ["JIBEURO_ADMIN_PASSWORD"]
            del os.environ["JIBEURO_OPEN_DEMO"]


@unittest.skipIf(TestClient is None, "fastapi 미설치")
class SandboxConsoleTest(unittest.TestCase):
    """비밀번호 없이 연 콘솔은 접속자마다 따로 쓰는 사본: 실제 서버 요청 경로로 확인."""
    def test_each_visitor_has_own_console(self):
        os.environ["JIBEURO_ADMIN_PASSWORD"] = "pw1"
        os.environ["JIBEURO_DB"] = os.path.join(tempfile.mkdtemp(), "sb.sqlite3")
        from jibeuro import service, store
        old_db, store.DB_PATH = store.DB_PATH, os.environ["JIBEURO_DB"]
        try:
            from jibeuro.asgi import app
            c = TestClient(app)
            A, B, OP = {"X-Console-Session": "aaa"}, {"X-Console-Session": "bbb"}, {"X-Admin-Token": "pw1"}
            d = c.get("/api/admin/dashboard", headers=A).json()
            r = c.post("/api/admin/publish", headers=A, json={"level": "normal", "plan_id": d["plans"][0]["plan_id"]})
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.json()["sandbox"])
            self.assertTrue(c.get("/api/admin/published", headers=A).json()["published"])
            self.assertIsNone(c.get("/api/admin/published", headers=B).json()["published"])      # 다른 접속자
            self.assertIsNone(c.get("/api/admin/published", headers=OP).json()["published"])     # 실제 기록(운영자)
            self.assertFalse(c.get("/api/admin/published", headers=OP).json()["mode"]["sandbox"])
            self.assertTrue(c.get("/api/admin/tonight", headers=A).json()["published"])
            self.assertTrue(c.get("/api/admin/driver", headers=A).json()["trips"])               # 내 콘솔에서 확정한 운행의 기사 화면
            self.assertEqual(c.get("/api/admin/driver", headers=B).json()["trips"], [])
            self.assertEqual(c.post("/api/admin/reset", headers=A, json={}).json(), {"ok": True, "sandbox": True})
            self.assertIsNone(c.get("/api/admin/published", headers=A).json()["published"])
            self.assertEqual(c.post("/api/admin/clock", headers=A, json={"clock": "01:00"}).status_code, 401)
            self.assertEqual(c.get("/api/admin/backup", headers=A).status_code, 401)
            self.assertEqual(c.post("/api/admin/seat/release", headers=A, json={"sid": "aaa"}).status_code, 200)
            self.assertIsNone(service._sandbox_var.get())
        finally:
            del os.environ["JIBEURO_ADMIN_PASSWORD"]
            store.DB_PATH = old_db
            service._sandboxes.clear()


@unittest.skipIf(TestClient is None, "fastapi 미설치")
class StaticCacheTest(unittest.TestCase):
    def setUp(self):
        os.environ["JIBEURO_DB"] = os.path.join(tempfile.mkdtemp(), "t.sqlite3")
        from jibeuro.asgi import app
        self.c = TestClient(app)

    def test_static_files_are_served_compressed_from_cache(self):
        r = self.c.get("/worker/worker.js", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["content-encoding"], "gzip")
        self.assertIn("function showDiag", r.text)
        self.assertEqual(self.c.get("/worker/worker.js", headers={"Accept-Encoding": "gzip", "If-None-Match": r.headers["etag"]}).status_code, 304)
        self.assertIn("guest-btn", self.c.get("/worker/", headers={"Accept-Encoding": "gzip"}).text)
        root = self.c.get("/", follow_redirects=False, headers={"Accept-Encoding": "gzip"})  # 첫 주소는 귀가 신청 앱·운영 콘솔을 고르는 화면
        self.assertEqual(root.status_code, 200)
        self.assertTrue('href="/worker/"' in root.text and 'href="/console/"' in root.text)
        self.assertEqual(self.c.get("/", follow_redirects=False, headers={"Accept-Encoding": "identity"}).status_code, 200)
        self.assertEqual(self.c.get("/worker/../../data/reference.json").status_code, 404)   # 화면 폴더 밖은 주지 않음
        self.assertEqual(self.c.get("/worker/media/icon-192.png").status_code, 200)          # 그림은 예전 방식 그대로
        m = self.c.get("/api/meta", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(m.headers["content-encoding"], "gzip")
        self.assertIn("open_demo", m.json())
        self.assertEqual(self.c.get("/api/meta", headers={"Accept-Encoding": "identity"}).json()["service"], m.json()["service"])

