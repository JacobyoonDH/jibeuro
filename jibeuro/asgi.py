"""FastAPI 버전 서버 (배포·운영용). 기능은 server.py(표준 라이브러리 버전)와 같고, 둘 다 service.* 를 부릅니다.

  pip install -r requirements.txt
  uvicorn jibeuro.asgi:app --host 0.0.0.0 --port 8765
  → http://localhost:8765/docs 에서 API 문서(Swagger)를 볼 수 있습니다.
"""
import json
import os

from fastapi import Body, FastAPI, Header, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from . import envfile, service
from .reference import ROOT
from .server import APP_ID

envfile.load()
app = FastAPI(title="집으로(路) API", version="0.3")


@app.on_event("startup")
def _warm():
    """서버가 깨어나면 편성 계산을 한 번 미리 돌려 캐시를 채움(첫 콘솔 화면·배정 가능성 응답이 느리지 않게)."""
    import threading

    def run():
        try:
            service.dashboard("normal")
        except Exception:  # noqa: 미리 데우기 실패는 무시
            pass
    threading.Thread(target=run, daemon=True).start()
    service.start_ticker()   # 출발 10분 전 알림
app.add_middleware(GZipMiddleware, minimum_size=1024)   # 화면 파일·응답 압축
if os.environ.get("JIBEURO_ALLOW_ORIGIN"):
    app.add_middleware(CORSMiddleware, allow_origins=[os.environ["JIBEURO_ALLOW_ORIGIN"]],
                       allow_methods=["GET", "POST", "OPTIONS"], allow_headers=["Content-Type", "X-Admin-Token", "X-User-Token", "X-Console-Session", "X-Console-Active"])


# 화면 파일(글자 파일)은 압축한 결과를 메모리에 두고 다시 씀. 무료 서버는 CPU가 아주 작아서,
# 여러 명이 한꺼번에 열 때 요청마다 다시 압축하면 그것만으로 몇 초씩 밀림. 파일이 바뀌면(수정 시각·크기) 새로 만듦.
_WEB = os.path.realpath(os.path.join(ROOT, "web"))
_ZIP_TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".html": "text/html; charset=utf-8",
              ".json": "application/json", ".svg": "image/svg+xml"}
_zip_cache = {}


def _static_gz(path: str):
    """(압축 바이트, 종류, etag) 또는 None(화면 글자 파일이 아니거나 없음)."""
    import gzip
    rel = path.lstrip("/")
    full = os.path.realpath(os.path.join(_WEB, rel))
    if os.path.isdir(full):
        full = os.path.join(full, "index.html")
    ext = os.path.splitext(full)[1].lower()
    if ext not in _ZIP_TYPES or not (full == _WEB or full.startswith(_WEB + os.sep)) or not os.path.isfile(full):
        return None
    st = os.stat(full)
    key = (st.st_mtime_ns, st.st_size)
    hit = _zip_cache.get(full)
    if not hit or hit[0] != key:
        with open(full, "rb") as f:
            raw = f.read()
        hit = (key, gzip.compress(raw, 6), f'"{st.st_mtime_ns:x}-{st.st_size:x}"')
        _zip_cache[full] = hit
    return hit[1], _ZIP_TYPES[ext], hit[2]


@app.middleware("http")
async def _static_fast(request: Request, call_next):
    p = request.url.path
    if (request.method == "GET" and not p.startswith("/api/") and p not in ("/", "/config.js") and (p.endswith("/") or "." in p.rsplit("/", 1)[-1])
            and "gzip" in request.headers.get("accept-encoding", "")):
        try:
            hit = _static_gz(p)
        except OSError:
            hit = None
        if hit:
            body, ctype, etag = hit
            head = {"ETag": etag, "Cache-Control": "no-cache", "Vary": "Accept-Encoding"}
            if request.headers.get("if-none-match") == etag:
                return Response(status_code=304, headers=head)
            return Response(body, media_type=ctype, headers={**head, "Content-Encoding": "gzip"})
    return await call_next(request)


@app.middleware("http")
async def _admin_guard(request: Request, call_next):
    if request.url.path.startswith("/api/admin/") and request.method != "OPTIONS":
        h = request.headers
        no = service.admin_gate(request.url.path, h.get("X-Admin-Token"), h.get("X-Console-Session"), h.get("X-Console-Active") != "0")
        if no:
            return JSONResponse(no[0], status_code=no[1])
    return await call_next(request)


@app.middleware("http")
async def _no_stale_pages(request: Request, call_next):
    """화면 파일은 매번 새 버전을 확인(배포 뒤 옛 CSS·JS가 남지 않게)."""
    resp = await call_next(request)
    if not request.url.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


def _out(r):
    if isinstance(r, tuple):
        return JSONResponse(r[0], status_code=r[1])
    return r


@app.exception_handler(service.AuthError)
async def _auth(_: Request, e: Exception):
    return JSONResponse({"error": "login_required", "detail": str(e)}, status_code=401)


@app.exception_handler(ValueError)
async def _bad(_: Request, e: Exception):
    return JSONResponse({"error": "bad_request", "detail": service.user_error(e)}, status_code=400)


@app.exception_handler(KeyError)
@app.exception_handler(TypeError)
@app.exception_handler(AttributeError)
@app.exception_handler(IndexError)
async def _bad_shape(_: Request, e: Exception):
    return JSONResponse({"error": "bad_request", "detail": "요청 내용을 다시 확인해 주세요"}, status_code=400)


@app.get("/api/health")
def health():
    return {"app": APP_ID, "ok": True}


_meta_gz = [None, b""]


@app.get("/api/meta")
def meta(request: Request):
    """첫 화면 설정. 서비스가 같은 결과를 다시 줄 때(몇 초 동안)는 글자·압축 변환도 다시 하지 않음."""
    out = service.meta()
    if "gzip" not in request.headers.get("accept-encoding", ""):
        return out
    if _meta_gz[0] is not out:
        import gzip
        import json as _json
        _meta_gz[0], _meta_gz[1] = out, gzip.compress(_json.dumps(out, ensure_ascii=False).encode("utf-8"), 5)
    return Response(_meta_gz[1], media_type="application/json", headers={"Content-Encoding": "gzip", "Vary": "Accept-Encoding"})


@app.post("/api/assistant")
def assistant(body: dict = Body(...)):
    return service.assistant(body)


@app.post("/api/transit_hint")
def transit_hint(body: dict = Body(...)):
    return service.transit_hint(body)


@app.post("/api/diagnose")
def diagnose(body: dict = Body(...)):
    return service.diagnose(body)


@app.post("/api/applications")
def apply(body: dict = Body(...), x_user_token: str = Header(None)):
    return service.apply(body, x_user_token, require_login=service.login_required())


# ---- 로그인 ----
@app.post("/api/auth/phone")
def login_phone(body: dict = Body(...)):
    return service.login_phone(body)


@app.post("/api/auth/guest")
def login_guest():
    return service.login_guest()


@app.post("/api/auth/logout")
def logout(x_user_token: str = Header(None)):
    return service.logout(x_user_token)


@app.get("/api/me")
def me(x_user_token: str = Header(None)):
    return _out(service.me(x_user_token))


def _redirect_uri(request: Request) -> str:
    base = os.environ.get("JIBEURO_PUBLIC_URL")
    if not base:
        proto = request.headers.get("x-forwarded-proto") or request.url.scheme
        base = f"{proto}://{request.headers.get('host') or request.url.netloc}"
    return base.rstrip("/") + "/api/auth/kakao/callback"


@app.get("/api/auth/kakao/start", include_in_schema=False)
def kakao_start(request: Request, next: str = "/worker/"):
    return RedirectResponse(service.kakao_start(_redirect_uri(request), next))


@app.get("/api/auth/kakao/callback", include_in_schema=False)
def kakao_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    if error or not code:
        return RedirectResponse("/worker/#login_error=kakao")
    try:
        tok, nxt = service.kakao_finish(code, state, _redirect_uri(request))
    except Exception:   # noqa: 실패 사유(키 등)는 화면에 내보내지 않음
        return RedirectResponse("/worker/#login_error=kakao")
    return RedirectResponse(f"{nxt}#login={tok}")


@app.get("/api/applications/{app_id}")
def status(app_id: str, x_user_token: str = Header(None)):
    return _out(service.application_status_for(app_id, x_user_token))


@app.post("/api/applications/{app_id}/board")
def board(app_id: str, x_user_token: str = Header(None)):
    return _out(service.board(app_id, x_user_token))


@app.get("/api/applications/{app_id}/cancel_quote")
def cancel_quote(app_id: str, x_user_token: str = Header(None)):
    return _out(service.cancel_quote_for(app_id, x_user_token))


@app.post("/api/applications/{app_id}/cancel")
def cancel(app_id: str, body: dict = Body(None), x_user_token: str = Header(None)):
    return _out(service.cancel(app_id, body or {}, x_user_token))


@app.get("/api/admin/dashboard")
def dashboard(level: str = "normal", basis: str = "mixed"):
    return service.dashboard(level, basis)


@app.post("/api/assign_chance")
def assign_chance(body: dict = Body(...)):
    return _out(service.assign_chance(body))


@app.get("/api/admin/variants")
def variants(level: str = "normal", basis: str = "mixed"):
    return service.budget_variants(level, basis)


@app.get("/api/admin/tonight")
def tonight():
    return service.tonight()


@app.get("/api/admin/copilot")
def copilot(level: str = "normal", basis: str = "mixed"):
    return service.copilot(level, basis)


@app.get("/api/admin/sensitivity")
def sensitivity(level: str = "normal", basis: str = "mixed"):
    return service.sensitivity(level, basis)


@app.post("/api/admin/publish")
def publish(body: dict = Body(...)):
    return _out(service.publish(body))


@app.post("/api/admin/unpublish")
def unpublish():
    return service.unpublish()


@app.post("/api/admin/settings")
def settings(body: dict = Body(...)):
    return service.update_settings(body)


@app.post("/api/admin/clock")
def clock(body: dict = Body(...)):
    return service.set_clock(body)


@app.get("/api/admin/backup")
def backup():
    return service.backup()


@app.post("/api/admin/restore")
async def restore(request: Request):
    return _out(service.restore(await request.json()))


@app.post("/api/admin/seat/release")
async def seat_release(request: Request):
    try:
        body = json.loads(await request.body() or b"{}")
    except ValueError:
        body = {}
    return service.seat_release(body)


@app.post("/api/admin/reset")
def reset():
    return service.reset()


@app.get("/api/admin/published")
def published():
    return service.published()


@app.get("/api/me/applications")
def my_applications(request: Request):
    return _out(service.my_applications(request.headers.get("X-User-Token")))


@app.post("/api/me/recurring")
async def set_recurring(request: Request):
    return _out(service.set_recurring(await request.json(), request.headers.get("X-User-Token")))


@app.get("/api/applications/{app_id}/live")
def live(app_id: str, request: Request):
    return _out(service.live_status(app_id, request.headers.get("X-User-Token")))


@app.post("/api/applications/{app_id}/home")
def home(app_id: str, request: Request):
    return _out(service.mark_home(app_id, request.headers.get("X-User-Token")))


@app.post("/api/applications/{app_id}/share")
def share(app_id: str, request: Request):
    return _out(service.make_share(app_id, request.headers.get("X-User-Token")))


@app.get("/api/share/{tok}")
def shared(tok: str):
    return _out(service.shared_status(tok))


@app.get("/api/admin/arrival-check")
def arrival_check():
    return service.arrival_check()


@app.get("/api/admin/llm-check")
def llm_check():
    return service.llm_check()


@app.get("/api/admin/driver")
def driver():
    return service.driver_trips()


@app.post("/api/admin/driver/board")
async def driver_board(request: Request):
    return _out(service.driver_board(await request.json()))


@app.post("/api/admin/driver/run")
async def driver_run(request: Request):
    return _out(service.driver_run(await request.json()))


@app.post("/api/admin/driver/alight")
async def driver_alight(request: Request):
    return _out(service.driver_alight(await request.json()))


@app.post("/api/admin/driver/position")
async def driver_position(request: Request):
    return _out(service.driver_position(await request.json()))


@app.get("/api/admin/demand_model")
def demand_model():
    return _out(service.demand_model())


@app.get("/api/push/key")
def push_key():
    return _out(service.push_key())


@app.post("/api/push/subscribe")
def push_subscribe(body: dict = Body(...), x_user_token: str = Header(None)):
    return _out(service.push_subscribe(body, x_user_token))


@app.post("/api/push/unsubscribe")
def push_unsubscribe(body: dict = Body(...), x_user_token: str = Header(None)):
    return _out(service.push_unsubscribe(body, x_user_token))


@app.get("/driver", include_in_schema=False)
def _d():
    return RedirectResponse("/driver/")


@app.get("/worker", include_in_schema=False)
def _w():
    return RedirectResponse("/worker/")


@app.get("/", include_in_schema=False)
def _root():
    return RedirectResponse("/worker/")   # 고객은 바로 귀가 신청 앱으로. 운영 콘솔은 /console/, 바로가기는 /intro/


@app.get("/admin", include_in_schema=False)
def _admin():
    return RedirectResponse("/console/")


@app.get("/console", include_in_schema=False)
def _c():
    return RedirectResponse("/console/")


app.mount("/", StaticFiles(directory=os.path.join(ROOT, "web"), html=True), name="web")
