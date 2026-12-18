"""표준 라이브러리만 쓰는 API + 정적 파일 서버 (설치 없이 python run.py 로 실행).
실서비스로 옮길 때는 같은 경로로 FastAPI 라우터를 만들고 service.* 함수를 그대로 부르면 됩니다.
"""
import json
import mimetypes
import os
import socket
import traceback
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import service
from .reference import ROOT

WEB = os.path.join(ROOT, "web")

APP_ID = "jibeuro-mvp"
ALLOW_ORIGIN = os.environ.get("JIBEURO_ALLOW_ORIGIN", "")  # 프론트를 다른 도메인에서 직접 부를 때만 설정

GET = {   # (쿼리, 사용자 토큰) → 응답
    "/api/health": lambda q, t: {"app": APP_ID, "ok": True},
    "/api/meta": lambda q, t: service.meta(),
    "/api/me": lambda q, t: service.me(t),
    "/api/admin/dashboard": lambda q, t: service.dashboard(q.get("level", ["normal"])[0], q.get("basis", ["mixed"])[0]),
    "/api/admin/copilot": lambda q, t: service.copilot(q.get("level", ["normal"])[0], q.get("basis", ["mixed"])[0]),
    "/api/admin/variants": lambda q, t: service.budget_variants(q.get("level", ["normal"])[0], q.get("basis", ["mixed"])[0]),
    "/api/admin/tonight": lambda q, t: service.tonight(),
    "/api/admin/published": lambda q, t: service.published(),
    "/api/admin/sensitivity": lambda q, t: service.sensitivity(q.get("level", ["normal"])[0], q.get("basis", ["mixed"])[0]),
    "/api/me/applications": lambda q, t: service.my_applications(t),
    "/api/admin/driver": lambda q, t: service.driver_trips(),
    "/api/admin/llm-check": lambda q, t: service.llm_check(),
    "/api/admin/arrival-check": lambda q, t: service.arrival_check(),
    "/api/admin/backup": lambda q, t: service.backup(),
    "/api/push/key": lambda q, t: service.push_key(),
    "/api/admin/demand_model": lambda q, t: service.demand_model(),
}
POST = {  # (본문, 사용자 토큰) → 응답
    "/api/assistant": lambda b, t: service.assistant(b),
    "/api/diagnose": lambda b, t: service.diagnose(b),
    "/api/assign_chance": lambda b, t: service.assign_chance(b),
    "/api/transit_hint": lambda b, t: service.transit_hint(b),
    "/api/applications": lambda b, t: service.apply(b, t, require_login=service.login_required()),
    "/api/auth/phone": lambda b, t: service.login_phone(b),
    "/api/auth/guest": lambda b, t: service.login_guest(),
    "/api/auth/logout": lambda b, t: service.logout(t),
    "/api/admin/publish": lambda b, t: service.publish(b),
    "/api/admin/unpublish": lambda b, t: service.unpublish(),
    "/api/admin/seat/release": lambda b, t: service.seat_release(b),
    "/api/admin/reset": lambda b, t: service.reset(),
    "/api/admin/restore": lambda b, t: service.restore(b),
    "/api/admin/settings": lambda b, t: service.update_settings(b),
    "/api/admin/clock": lambda b, t: service.set_clock(b),
    "/api/me/recurring": lambda b, t: service.set_recurring(b, t),
    "/api/admin/driver/board": lambda b, t: service.driver_board(b),
    "/api/admin/driver/position": lambda b, t: service.driver_position(b),
    "/api/admin/driver/run": lambda b, t: service.driver_run(b),
    "/api/admin/driver/alight": lambda b, t: service.driver_alight(b),
    "/api/push/subscribe": lambda b, t: service.push_subscribe(b, t),
    "/api/push/unsubscribe": lambda b, t: service.push_unsubscribe(b, t),
}


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=WEB, **kw)

    def log_message(self, fmt, *args):
        first = str(args[0]) if args else ""
        if "/api/" in first or fmt.startswith("code"):
            super().log_message(fmt, *args)

    def _cors(self):
        if ALLOW_ORIGIN:
            self.send_header("Access-Control-Allow-Origin", ALLOW_ORIGIN)
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Admin-Token, X-User-Token, X-Console-Session, X-Console-Active")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def _json(self, obj, code=200):
        if isinstance(obj, tuple):
            obj, code = obj
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-App", APP_ID)
        self._cors()
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _run(self, fn, *args):
        try:
            self._json(fn(*args))
        except service.AuthError as e:
            self._json({"error": "login_required", "detail": str(e)}, 401)
        except ValueError as e:
            self._json({"error": "bad_request", "detail": service.user_error(e)}, 400)
        except (KeyError, TypeError, AttributeError, IndexError):
            self._json({"error": "bad_request", "detail": "요청 내용을 다시 확인해 주세요"}, 400)
        except Exception:  # noqa
            traceback.print_exc()
            self._json({"error": "server_error", "detail": "잠시 문제가 생겼어요. 다시 시도해 주세요"}, 500)

    def do_GET(self):
        u = urlparse(self.path)
        service._sandbox_var.set(None)
        q = parse_qs(u.query)
        if u.path.startswith("/api/admin/"):
            h = self.headers
            no = service.admin_gate(u.path, h.get("X-Admin-Token"), h.get("X-Console-Session"), h.get("X-Console-Active") != "0")
            if isinstance(no, tuple):
                return self._json(no[0], no[1])
            service._sandbox_var.set(no)   # 비밀번호 없이 연 콘솔은 접속자마다 따로 쓰는 사본에서 처리
        tok = self.headers.get("X-User-Token")
        if u.path in GET:
            return self._run(GET[u.path], q, tok)
        parts = u.path.strip("/").split("/")
        if len(parts) == 3 and parts[:2] == ["api", "applications"]:
            return self._run(service.application_status_for, parts[2], tok)
        if len(parts) == 4 and parts[:2] == ["api", "applications"] and parts[3] == "cancel_quote":
            return self._run(service.cancel_quote_for, parts[2], tok)
        if len(parts) == 4 and parts[:2] == ["api", "applications"] and parts[3] == "live":
            return self._run(service.live_status, parts[2], tok)
        if len(parts) == 3 and parts[:2] == ["api", "share"]:
            return self._run(service.shared_status, parts[2])
        if u.path == "/":
            self.path = "/index.html"
        return super().do_GET()

    def do_POST(self):
        u = urlparse(self.path)
        service._sandbox_var.set(None)
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except json.JSONDecodeError:
            return self._json({"error": "bad_json", "detail": "요청 형식이 올바르지 않아요"}, 400)
        if not isinstance(body, dict):
            return self._json({"error": "bad_json", "detail": "요청 형식이 올바르지 않아요"}, 400)
        if u.path.startswith("/api/admin/"):
            h = self.headers
            no = service.admin_gate(u.path, h.get("X-Admin-Token"), h.get("X-Console-Session"), h.get("X-Console-Active") != "0")
            if isinstance(no, tuple):
                return self._json(no[0], no[1])
            service._sandbox_var.set(no)   # 비밀번호 없이 연 콘솔은 접속자마다 따로 쓰는 사본에서 처리
        tok = self.headers.get("X-User-Token")
        if u.path in POST:
            return self._run(POST[u.path], body, tok)
        parts = u.path.strip("/").split("/")
        if len(parts) == 4 and parts[:2] == ["api", "applications"]:
            if parts[3] == "board":
                return self._run(service.board, parts[2], tok)
            if parts[3] == "cancel":
                return self._run(service.cancel, parts[2], body, tok)
            if parts[3] == "home":
                return self._run(service.mark_home, parts[2], tok)
            if parts[3] == "share":
                return self._run(service.make_share, parts[2], tok)
        self._json({"error": "not_found"}, 404)

    def end_headers(self):
        if not self.path.startswith("/api/"):
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()


class Server(ThreadingHTTPServer):
    """다른 프로그램이 이미 쓰는 포트를 같이 붙잡지 않도록 한다.
    (Windows 에서 SO_REUSEADDR 를 켜면 이미 8000 을 쓰는 다른 서버와 포트를 '공유'해서,
     브라우저 요청이 엉뚱한 서버로 가 Not Found 가 나는 문제가 있었음)"""
    allow_reuse_address = os.name != "nt"
    daemon_threads = True

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def serve(host="0.0.0.0", port=8765, tries=20):
    """port 가 사용 중이면 다음 번호로 자동으로 넘어간다. (httpd, 실제 포트) 반환."""
    mimetypes.add_type("application/javascript", ".js")
    mimetypes.add_type("text/css", ".css")
    last = None
    service.start_ticker()
    for p in range(port, port + tries):
        try:
            return Server((host, p), Handler), p
        except OSError as e:
            last = e
    raise last
