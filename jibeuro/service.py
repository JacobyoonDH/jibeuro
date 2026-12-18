"""화면이 쓰는 기능을 엔진 조합으로 구현합니다. 알고리즘은 여기서 registry.get(...) 으로만 불립니다."""
import copy
import datetime as dt
import hashlib
import hmac
import json
import secrets
import os
import re
import threading
import time
from collections import Counter

from . import accounts, fares, hangul_keys, lastmile, potential, push, routing, destinations, registry, schedule, store
from . import timeutil as T
from .contracts import Application, DispatchInput, TripQuery, to_dict
from .schedule import in_service_hours, route_label
from .reference import ROOT, destination, index, load_reference, pickup, workplace

KST = dt.timezone(dt.timedelta(hours=9))
_lock = threading.RLock()
WEEK = "월화수목금토일"


# ---------------------------------------------------------------------------
# 저장소: SQLite (store.py). 운영 확장 시 store.load/save 만 PostgreSQL 로 바꾸면 됩니다.
# ---------------------------------------------------------------------------
_empty = store.empty
def _load():
    """저장된 상태. 운행일이 바뀌면(06:00) 전날 게시한 운행안은 끝난 것으로 봄.
    따로 쓰는 콘솔(sandbox) 요청이면 그 사람의 사본을 돌려줌."""
    sid = _sandbox_var.get()
    st = _sandbox_load(sid) if sid else store.load()
    pub = st.get("published")
    if pub and pub.get("service_date") and pub["service_date"] != service_date():
        st["published"] = None
    return st


def _ref() -> dict:
    """기준 정보 + 운영자 설정(신청 가능 퇴근 시각 등). 엔진에는 이 값을 넘깁니다."""
    base = load_reference()
    settings = (_load().get("settings") or {})
    if not settings:
        return base
    return {**base, "service": {**base["service"], **settings}}


# ---------------------------------------------------------------------------
# 따로 쓰는 콘솔(sandbox): 비밀번호 없이 연 콘솔은 접속한 브라우저마다 따로 움직임.
# - 신청 내역·취소 기록·사용자·운영 시각·설정은 언제나 실제 기록을 그대로 읽음(실제 신청·취소가 바로 보임).
# - 운행 확정·확정 취소·탑승/하차 확인·알림 기록처럼 콘솔에서 누른 결과만 그 사람 몫으로 메모리에 따로 둠.
#   아직 아무것도 누르지 않은 콘솔은 실제 기록을 그대로 비춤.
# - 따로 쓰는 콘솔에서는 저장 파일을 바꾸지 않고 알림도 보내지 않음. 오래 안 쓰면 지움.
# ---------------------------------------------------------------------------
_sandbox_var = __import__("contextvars").ContextVar("jibeuro_sandbox", default=None)
_sandboxes = {}                 # sid -> {"own": 콘솔에서 누른 결과(없으면 None), "noshow": 이 콘솔에서 노쇼로 본 신청, "at": 마지막 사용}
_sandbox_lock = threading.Lock()
SANDBOX_MAX = 60
SANDBOX_IDLE_SEC = 3 * 3600
_SANDBOX_SKIP = ("sessions", "push")                                  # 내주지 않는 것(로그인 토큰·알림 구독)
_SANDBOX_OWN = ("published", "boardings", "notifications", "live", "misses")   # 콘솔마다 따로 두는 것


class sandbox_scope:
    """with sandbox_scope(sid): 안에서 부르는 기능은 그 사람의 콘솔 기록만 읽고 씀. sid 가 없으면 실제 기록."""
    def __init__(self, sid):
        self.sid = sid or None

    def __enter__(self):
        self.tok = _sandbox_var.set(self.sid)
        return self.sid

    def __exit__(self, *a):
        _sandbox_var.reset(self.tok)


def in_sandbox() -> bool:
    return bool(_sandbox_var.get())


def _sandbox_box(sid, now):
    box = _sandboxes.get(sid)
    if box is None:
        for k in [k for k, b in _sandboxes.items() if now - b["at"] > SANDBOX_IDLE_SEC]:
            del _sandboxes[k]
        while len(_sandboxes) >= SANDBOX_MAX:   # 가장 오래 안 쓴 것부터 비움
            del _sandboxes[min(_sandboxes, key=lambda k: _sandboxes[k]["at"])]
        box = _sandboxes[sid] = {"own": None, "noshow": set(), "at": now}
    box["at"] = now
    return box


def _sandbox_load(sid):
    st = store.load()                       # 실제 기록(방금 읽은 것이라 이 요청만 씀)
    for k in _SANDBOX_SKIP:
        st[k] = {}
    with _sandbox_lock:
        box = _sandbox_box(sid, time.monotonic())
        if box["own"] is not None:
            st.update(copy.deepcopy(box["own"]))
            for a in st["applications"]:
                if a["id"] in box["noshow"]:
                    a["noshow"] = True
    return st


def _sandbox_save(sid, st):
    real = store.load()
    with _sandbox_lock:
        box = _sandbox_box(sid, time.monotonic())
        if box["own"] is None and all(st.get(k) == real.get(k) for k in _SANDBOX_OWN):
            return                           # 콘솔에서 누른 것이 없으면 계속 실제 기록을 비춤
        box["own"] = copy.deepcopy({k: st.get(k) for k in _SANDBOX_OWN})
        box["noshow"] = {a["id"] for a in st["applications"] if a.get("noshow")} - {a["id"] for a in real["applications"] if a.get("noshow")}


def sandbox_reset():
    """내 콘솔만 처음으로: 여기서 누른 결과를 버리고 다시 실제 기록을 비춤."""
    with _sandbox_lock:
        _sandboxes.pop(_sandbox_var.get(), None)
    return {"ok": True, "sandbox": True}


def console_mode():
    """콘솔이 지금 실제 기록을 다루는지(운영자), 따로 쓰는 콘솔인지."""
    return {"sandbox": in_sandbox(), "password": bool(admin_password())}


def reset():
    if in_sandbox():
        return sandbox_reset()
    with _lock:
        old = _load()
        st = _empty()
        st["settings"] = old.get("settings") or {}
        st["sessions"] = old.get("sessions") or {}
        st["clock"] = old.get("clock")
        st["users"] = {k: {**u, "noshows": []} for k, u in (old.get("users") or {}).items()}
        st["live"] = {}
        st["push"] = {**(old.get("push") or {}), "sent": {}}   # 알림 구독은 유지
        _save(st)
    return {"ok": True}


def backup():
    """무료 서버는 다시 시작될 때 저장 파일이 지워짐 → 운영 콘솔이 이 내용을 운영자 PC에 보관했다가 되돌림."""
    with _lock:
        st = _load()
    return {"kind": "jibeuro-backup", "version": 1, "saved_at": dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M"),
            "counts": {"users": len(st.get("users") or {}), "applications": len(st.get("applications") or [])},
            "state": st}


def restore(body: dict):
    if not isinstance(body, dict) or body.get("kind") != "jibeuro-backup" or not isinstance(body.get("state"), dict):
        raise ValueError("집으로 백업 파일이 아니에요")
    src = body["state"]
    st = _empty()
    for k, v in src.items():
        if k in st and (v is None or isinstance(v, type(st[k])) or st[k] is None):
            st[k] = v
    if not all(isinstance(a, dict) and a.get("id") for a in st["applications"]):
        raise ValueError("신청 기록 형식이 맞지 않아요")
    with _lock:
        _save(st)
    return {"ok": True, "counts": {"users": len(st["users"]), "applications": len(st["applications"])}}


def _check_hhmm(v):
    T.raw_min(v)
    if len(v) != 5:
        raise ValueError(f"시각 형식은 HH:MM 이에요: {v}")
    return v


def update_settings(body: dict):
    """운영자: 신청 가능 퇴근 시각(service_hours) 조정. {"service_hours": ["00:00", "04:30"]}"""
    hours = body.get("service_hours")
    if not (isinstance(hours, list) and len(hours) == 2):
        raise ValueError("service_hours 는 [시작, 끝] 이어야 해요")
    a, b = (_check_hhmm(x) for x in hours)
    if T.to_min(a) >= T.to_min(b):
        raise ValueError(f"시작({a})이 끝({b})보다 늦어요 (하루 운행 시작 {load_reference()['service']['service_day_start']} 기준)")
    with _lock:
        st = _load()
        st["settings"] = {**(st.get("settings") or {}), "service_hours": [a, b]}
        _save(st)
    return {"ok": True, "service_hours": [a, b]}


def now_kst():
    return dt.datetime.now(KST)


def service_date() -> str:
    load_reference()  # 운행일 경계(service_day_start) 반영
    n = now_kst()
    d = n.date() if n.hour * 60 + n.minute >= T.DAY_START_MIN else n.date() - dt.timedelta(days=1)
    return d.isoformat()


def service_date_label(d: str) -> str:
    x = dt.date.fromisoformat(d)
    return f"{x.month}월 {x.day}일({WEEK[x.weekday()]}) 심야 운행"


# ---------------------------------------------------------------------------
# 공통
# ---------------------------------------------------------------------------
_meta_cache = [0.0, None]


def _save(st):
    """상태 저장. 저장할 때마다 첫 화면 설정 캐시를 비움(운영 시각·설정이 바뀌면 바로 반영)."""
    sid = _sandbox_var.get()
    if sid:
        return _sandbox_save(sid, st)
    _meta_cache[1] = None
    return store.save(st)


def meta():
    """첫 화면 설정. 여러 명이 한꺼번에 열 때를 위해 몇 초 동안은 만든 결과를 다시 씀."""
    env = (open_demo(), os.environ.get("JIBEURO_DB"))   # 환경이 바뀌면(체험 끔 등) 바로 새로 만듦
    if _meta_cache[1] is not None and _meta_cache[1][0] == env and time.monotonic() - _meta_cache[0] < 3:
        return _meta_cache[1][1]
    out = _meta()
    _meta_cache[0], _meta_cache[1] = time.monotonic(), (env, out)
    return out


def _meta():
    try:
        run_auto_recurring()
    except Exception:   # 정기 신청 처리 실패가 첫 화면을 막지 않게
        pass
    ref = _ref()
    sd = service_date()
    return {
        "service": ref["service"], "service_date": sd, "service_date_label": service_date_label(sd),
        "workplaces": ref["workplaces"], "destinations": [{k: v for k, v in d.items()} for d in ref["destinations"]],
        "pickup_points": ref["pickup_points"], "hub": ref["hub"], "vehicles": ref["vehicles"], "policy": ref["policy"],
        "demand_levels": ref["demand_levels"], "shuttle_loop_path": ref["shuttle_loop_path"],
        "engines": registry.describe(),
        "kakao_js_key": kakao_js_key(),
        "lan_url": os.environ.get("JIBEURO_LAN_URL", ""),
        "home_areas": destinations.SEOUL_GU + ["서울 외"],
        "route_labels": {k: v.get("label", k) for k, v in ref.get("bus_timetables", {}).items() if not k.startswith("_")},
        "routing": routing.status(),
        "auth": {"kakao": accounts.kakao_enabled(), "phone": True},
        "push": {"enabled": push.AVAILABLE},
        "open_demo": open_demo(),
        "clock": clock_info(),
        "runs": ref.get("candidate_runs") or [],
    }


# ---------------------------------------------------------------------------
# 운영 시각: 실제 한국 시각. 운영자가 리허설·시연용으로 맞추면 그 시각부터 흘러감.
# ---------------------------------------------------------------------------
def clock_info(st=None):
    st = st if st is not None else _load()
    c = st.get("clock")
    real = now_kst()
    if not c:
        return {"now": real.strftime("%H:%M"), "custom": False}
    at = dt.datetime.fromisoformat(c["at"])
    m = T.raw_min(c["base"]) + int((real - at).total_seconds() // 60)
    return {"now": T.from_min(m), "custom": True, "base": c["base"]}


def clock_now(st=None) -> str:
    return clock_info(st)["now"]


def _arrival_real_clock():
    """운영 시각을 따로 맞춘 동안(리허설·시연)은 당일 도착 정보를 쓰지 않고 시각표로만 계산."""
    try:
        return not clock_info()["custom"]
    except Exception:
        return True


from . import arrival as _arrival  # noqa: E402
_arrival.real_clock = _arrival_real_clock


def set_clock(body: dict):
    """운영자: {"clock": "01:55"} 로 운영 시각을 맞추고, {"clock": null} 이면 실제 시각으로 돌아감."""
    v = body.get("clock")
    with _lock:
        st = _load()
        st["clock"] = {"base": _check_hhmm(v), "at": now_kst().isoformat()} if v else None
        _save(st)
        return clock_info(st)


def _left_min(run: str, st=None) -> int:
    """회차 출발까지 남은 분(운행일 기준, 지났으면 음수)."""
    return T.diff(run, clock_now(st))


def kakao_js_key() -> str:
    """카카오 JavaScript 키: 환경변수 KAKAO_JS_KEY 또는 config.local.json {"kakao_js_key": "..."}.
    JavaScript 키는 브라우저에 노출되는 키라 화면에 내려보내도 되지만, 카카오 개발자 콘솔의
    [플랫폼 > Web]에 접속 주소(예: http://localhost:8000)를 꼭 등록해야 지도가 뜹니다."""
    if os.environ.get("KAKAO_JS_KEY"):
        return os.environ["KAKAO_JS_KEY"]
    path = os.path.join(ROOT, "config.local.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f).get("kakao_js_key", "")
    return ""


def _local_config() -> dict:
    path = os.path.join(ROOT, "config.local.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {}


def admin_password() -> str:
    """운영자 화면 비밀번호: 환경변수 JIBEURO_ADMIN_PASSWORD 또는 config.local.json {"admin_password": "..."}.
    비워 두면 잠그지 않습니다(로컬 시연). 배포할 때는 꼭 설정하세요."""
    return os.environ.get("JIBEURO_ADMIN_PASSWORD") or _local_config().get("admin_password", "")


def admin_ok(token: str) -> bool:
    import hmac
    pw = admin_password()
    return (not pw) or hmac.compare_digest(str(token or "").encode(), pw.encode())


# 바로 체험(본선 심사용): 로그인 없이 근로자 앱과 운영 콘솔을 써 볼 수 있게 엶. 끄려면 JIBEURO_OPEN_DEMO=0.
# 여러 사람이 같은 서버를 쓰므로 기록을 지우거나 시각·설정을 바꾸는 기능, 개인 기록이 담긴 백업, 외부 호출 확인은 계속 비밀번호가 필요함.
ADMIN_LOCKED = ("/api/admin/reset", "/api/admin/restore", "/api/admin/backup", "/api/admin/settings", "/api/admin/clock",
                "/api/admin/llm-check", "/api/admin/arrival-check")


def open_demo() -> bool:
    return os.environ.get("JIBEURO_OPEN_DEMO", "1") != "0"


def admin_allowed(path: str, token: str) -> bool:
    if admin_ok(token):
        return True
    return open_demo() and path.rstrip("/") not in ADMIN_LOCKED


# 비밀번호 없이 연 콘솔은 접속자마다 따로 쓰는 콘솔(sandbox)로 들어감. 그 안에서는 운행 확정·취소와 '처음으로 되돌리기'까지 쓸 수 있고,
# 실제 기록의 설정·운영 시각·백업·되돌리기·외부 호출 확인은 계속 비밀번호가 필요함. 기사 화면은 실제 기록을 봄.
SANDBOX_OPEN = ("/api/admin/reset",)


def seat_release(body: dict = None, now_free: bool = False):
    """예전 '한 번에 한 명' 방식에서 쓰던 주소. 열려 있는 옛 화면이 불러도 오류가 나지 않게 남겨 둠."""
    return {"ok": True}


def admin_gate(path: str, token: str, sid: str = "", active: bool = True):
    """/api/admin/* 문지기. 막으면 (응답, 상태코드), 통과면 따로 쓰는 콘솔 번호(문자열) 또는 None(실제 기록)."""
    path = path.rstrip("/")
    if not admin_password() or admin_ok(token):
        return None                                   # 운영자(비밀번호) 또는 잠그지 않은 로컬: 실제 기록
    if not open_demo() or (path in ADMIN_LOCKED and path not in SANDBOX_OPEN):
        return {"error": "admin_required", "detail": "운영자 비밀번호가 필요해요"}, 401
    key = "c:" + (re.sub(r"[^\w.~-]", "", str(sid or ""))[:64] or "anon")
    if path.startswith("/api/admin/driver"):          # 기사 화면: 내 콘솔에서 확정한 운행이 있으면 그것을, 아니면 실제 기록을 봄
        with _sandbox_lock:
            box = _sandboxes.get(key)
            mine = bool(box and box["own"] and (box["own"].get("published") or {}).get("sandbox"))
        return key if mine else None
    if path == "/api/admin/seat/release":
        return None
    return key


def login_guest():
    if not open_demo():
        raise ValueError("지금은 휴대폰 번호로 로그인해 주세요")
    with _lock:
        st = _load()
        u, tok = accounts.guest_login(st)
        _save(st)
    return {"token": tok, "user": accounts.public(u)}


def _query(d: dict) -> TripQuery:
    ref = _ref()
    q = TripQuery(workplace_id=d["workplace_id"], ready_time=d["ready_time"], destination_id=d["destination_id"],
                  max_wait_min=int(d.get("max_wait_min") or ref["service"]["default_max_wait_min"]))
    workplace(ref, q.workplace_id), destination(ref, q.destination_id), T.to_min(q.ready_time)  # 검증(없으면 KeyError)
    return q


# ---------------------------------------------------------------------------
# 근로자
# ---------------------------------------------------------------------------
FAR_PLACE_M = 3000      # 목적지가 연계 노선에서 이보다 멀면 안내
PILOT_RADIUS_M = 1500   # 시범 상가에서 이보다 먼 출발지는 '대상 지역 외' (기획안 1km + 여유)


def transit_hint(body: dict):
    """첫 화면용: 출발지(또는 근무지)에서 퇴근 시각에 목적지까지 탈 심야버스 요약."""
    from . import nightbus
    ref = _ref()
    place = lastmile.parse_place(body.get("place"))
    if not place:
        return {"ok": False}
    origin = lastmile.parse_place(body.get("origin"))
    wp = next((w for w in ref["workplaces"] if w["id"] == body.get("workplace_id")), None)
    start = (origin or {}).get("coord") or (wp or {}).get("coord") or ref["hub"]["coord"]
    t = body.get("ready_time") or "01:40"
    p = nightbus.plan(start, t, place["coord"], max_board_m=800, walk_fn=lastmile.walk_minutes, live=True, firefly=True)   # 귀가편 찾기(진단)와 같은 기준 → 같은 노선
    if not p:
        return {"ok": True, "found": False, "time": t}
    s = p["segments"]
    return {"ok": True, "found": True, "time": t, "routes": p["routes"], "label": nightbus.label_many(p["routes"]),
            "live": bool(s[0].get("live")), "depart": s[0]["depart"], "board": s[0]["board"],
            "board_coord": s[0].get("board_coord"), "transfer": s[1]["board"] if len(s) > 1 else None,
            "alight": s[-1]["alight"], "final_m": p["final_m"], "taxi_km": p["taxi_km"],
            "paths": [x.get("road") or lastmile.bus_road(x["path"]) for x in s]}


def diagnose(body: dict):
    ref = _ref()
    q = _query(body)
    origin, place = lastmile.parse_place(body.get("origin")), lastmile.parse_place(body.get("place"))
    outside = None
    if origin:
        wp = workplace(ref, q.workplace_id)
        d = lastmile.dist_m(origin["coord"], wp["coord"])
        if d > PILOT_RADIUS_M:   # 대상 지역 밖: 셔틀 없이 그 자리에서 심야버스와 택시 요금만 비교
            outside = {"origin": origin["name"], "km": round(d / 1000, 1), "base": wp["name"],
                       "message": f"대상 지역 외입니다. 출발지가 동대문 상가에서 약 {d / 1000:.0f}km 떨어져 있어 셔틀은 탈 수 없어요. "
                                  "심야버스와 택시만 비교해 드려요."}
    diag = to_dict(registry.get("diagnoser").diagnose(q, ref))
    diag = lastmile.personalize(diag, origin, place, ref)
    diag = lastmile.transitize(diag, origin, place, ref, live=True)
    diag = lastmile.shareize(diag, origin, place, ref)
    diag = lastmile.add_walk_option(diag, origin, place, ref)
    diag = lastmile.roadify(diag)
    diag = fares.compare(diag, ref, origin, place)
    if routing.available():   # 걷는 시간·차 이동 시간은 카카오 길찾기 기준
        diag["sources"] = [x if not x.startswith("도보 시간") else "도보·차 이동 시간: 카카오 도보·자동차 길찾기" for x in diag.get("sources", [])]
    if not ref["policy"].get("transfer_shuttle", True):   # 환승 셔틀 운행 안 함: 걸어서 같은 버스를 타는 것과 같아 보기에서 뺌
        diag["options"] = [o for o in diag["options"] if o["id"] != "shuttle_transfer"]
        if diag.get("recommended_option_id") == "shuttle_transfer":
            diag["recommended_option_id"] = "bus_only"
    if diag.get("apply_deadline"):
        diag["run"] = T.add(diag["apply_deadline"], ref["service"]["apply_deadline_before_run_min"])
        diag["deadline_passed"] = _left_min(diag["run"]) < ref["service"]["apply_deadline_before_run_min"]
    if outside:
        diag["outside_area"] = outside
    if place:
        rec = next((o for o in diag["options"] if o["id"] == diag.get("recommended_option_id")), None)
        fin = (rec or {}).get("legs", [])[-1:] or [{}]
        gap = (fin[0].get("minutes", 0) - 3) * lastmile.TAXI_M_PER_MIN / 1.4 if fin[0].get("kind") == "taxi" else 0
        if gap > FAR_PLACE_M:   # 연계 심야버스 노선에서 먼 목적지: 택시와 비용 차이가 작다는 걸 미리 알림
            diag["far_place"] = {"km": round(gap / 1000, 1),
                                 "message": f"{place['name']}은(는) 심야버스에서 내린 뒤에도 약 {gap / 1000:.1f}km 남아요. "
                                            "내린 뒤 택시 구간이 길어 택시와 비용 차이가 작을 수 있어요."}
    if outside:
        diag = _outside_simple(diag)
    else:
        _no_shuttle_reason(diag, q, ref)
    if diag.get("far_shuttle") and "셔틀" in (diag.get("message") or "") and diag.get("headline") != "합승 셔틀 운행 범위 밖이에요":
        # 운행 범위 밖인데 앞 단계 문구가 셔틀을 권하지 않게: 셔틀을 말하는 문장만 뺌
        keep = [x for x in re.split(r"(?<=[.요])\s+", diag["message"]) if "셔틀" not in x]
        diag["message"] = " ".join(keep).strip() or "심야버스와 택시로 가는 길을 안내해 드려요."
    return diag


def _no_shuttle_reason(diag, q, ref):
    """이용 시간 안인데 탈 수 있는 합승 셔틀이 없을 때, 왜 없는지와 언제 퇴근하면 탈 수 있는지를 알려 줌."""
    if diag.get("far_shuttle") or not in_service_hours(ref, q.ready_time):
        return
    if any(o["id"].startswith("shuttle") and o.get("available") for o in diag["options"]):
        return
    wp = workplace(ref, q.workplace_id)
    pk = pickup(ref, wp["pickup_id"])
    at_pickup = T.add(q.ready_time, wp["walk_to_pickup_min"])
    nxt = next(((r, T.add(r, pk["loop_offset_min"])) for r in schedule.shuttle_runs(ref)
                if T.diff(T.add(r, pk["loop_offset_min"]), at_pickup) >= 0), None)
    stop = pk["name"].split(" (")[0]
    if not nxt:
        msg = "이 퇴근 시각 뒤에는 오늘 밤 출발하는 합승 셔틀이 없어요."
    else:
        run, board = nxt
        wait = T.diff(board, at_pickup)
        if wait <= q.max_wait_min:
            return
        ok_from = T.add(board, -(q.max_wait_min + wp["walk_to_pickup_min"]))
        msg = (f"가장 가까운 셔틀은 {run} 출발이고 {stop}에서 {board}에 타요. 지금 퇴근 시각이면 {wait}분을 기다려야 해서 "
               f"최대 대기 {q.max_wait_min}분을 넘어요. {ok_from} 이후에 퇴근하면 이 셔틀을 신청할 수 있어요.")
    diag["no_shuttle"] = {"message": msg}


def _outside_simple(diag):
    """대상 지역 밖 출발: 셔틀 안은 빼고 심야버스(또는 걷기)와 택시 요금 비교만 남김."""
    opts = [o for o in diag["options"] if o["id"] in ("bus_only", "walk_only")]
    diag["options"] = opts
    for k in ("apply_deadline", "run", "deadline_passed"):
        diag.pop(k, None)
    taxi = diag.get("taxi")
    tx = f"택시는 약 {taxi['fare']:,}원, {taxi['minutes']}분 정도({taxi['km']}km)" if taxi else ""
    bo = next((o for o in opts if o["id"] == "bus_only" and o.get("available")), None)
    wo = next((o for o in opts if o["id"] == "walk_only" and o.get("available")), None)
    if bo:
        diag["recommended_option_id"] = "bus_only"
        diag["headline"] = f"{lastmile._nb.label_many(bo.get('routes'))} 약 {bo.get('total_fare', bo.get('fare', 0)):,}원"
        late = T.diff(bo["arrive"], T.add(diag["query"]["ready_time"], taxi["minutes"])) if taxi else 0
        diag["message"] = f"{bo['arrive']} 도착, 바깥 대기 {bo['outdoor_wait_min']}분이에요." + (f" {tx}이에요." if tx else "") \
            + (f" 이 길은 심야버스로 가면 택시보다 약 {late}분 늦어요." if late >= 30 else "")
    elif wo:
        diag["recommended_option_id"] = "walk_only"
        diag["headline"] = "걸어서 갈 수 있는 거리예요"
        diag["message"] = f"{tx}이에요." if tx else ""
    else:
        diag["recommended_option_id"] = opts[0]["id"] if opts else None
        diag["headline"] = "이 시각엔 탈 수 있는 심야버스가 없어요"
        diag["message"] = f"{tx}이에요." if tx else "택시를 이용해 주세요."
    if not opts:
        diag["options"] = [{"id": "bus_only", "title": "심야버스만 이용", "available": False, "legs": [], "arrive": "--:--",
                            "note": "이 시각엔 갈 수 있는 심야버스가 없어요"}]
        diag["recommended_option_id"] = "bus_only"
    diag.pop("far_place", None)
    diag.pop("subway", None)   # 지하철 안내는 동대문 상가 기준이라 대상 지역 밖에선 맞지 않음
    return diag


PLACE_MAX_M = 40000   # 이보다 멀면 대화에서 받지 않음(수도권 밖). 그 안쪽은 신청 화면과 같이 진단에서 셔틀 범위(18km)·버스·택시를 안내


GREETING = re.compile(r"^\s*(하이|하이요|헬로|hi|hello|hey|안녕\S*|반가\S*|ㅎㅇ|ㅎㅇㅎㅇ|여보세요|저기요|ㅋ+|ㅎ+|감사\S*|고마\S*|네|넵|응|ㅇㅇ|좋아요|오케이|ok)[\s!.~?]*$", re.I)
GREETING_REPLY = "안녕하세요! 퇴근 시각, 근무지(건물 이름), 가실 곳을 말씀해 주시면 귀가편을 찾아 드릴게요. 요금이나 취소 같은 이용 문의도 물어보셔도 돼요."


_EXIT_RE = re.compile(r"\s*\d+\s*번\s*(출구|출입구).*$")


def _place_core(q):
    """'안암역 6번출구' → '안암역' (역 출구 번호는 검색 결과 이름과 잘 안 맞아 떼고 봄)."""
    q = (q or "").strip()
    m = re.match(r"(.+역)\s*\d+\s*번", q)   # 동대문역사문화공원역 1번출구 → 동대문역사문화공원역
    return m.group(1).strip() if m and _EXIT_RE.search(q) else q


def _confident_place(q, name):
    """검색어가 장소 이름의 앞부분이거나 거의 같을 때만 믿음. 짧은 말이 긴 이름 속에 우연히 들어간 경우(하이 → 하이동대문호스텔)는 거름."""
    a, b = re.sub(r"\s+", "", q or ""), re.sub(r"\s+|\(.*?\)", "", name or "")
    if not a or not b:
        return False
    if len(a) >= 3 and (a in b or b in a):
        return True
    toks = [w for w in re.split(r"\s+", (q or "").strip()) if w]
    if len(toks) >= 2 and len(a) >= 4 and all(w in b for w in toks):   # 고려대학교 정문 → 고려대학교 서울캠퍼스 정문
        return True
    core = re.sub(r"\s+", "", _place_core(q))
    if core != a and len(core) >= 3 and b.startswith(core):   # 안암역6번출구 → 안암역 6호선
        return True
    return len(a) >= 2 and b.startswith(a) and len(b) - len(a) <= 4   # 예: 문래 → 문래역2호선(×), 문래역 → 문래역2호선(○)


_YES_RE = re.compile(r"^\s*(응+|네+|넵|넹|예|ㅇㅇ|어|맞아|맞아요|맞음|맞습니다|그래|그래요|좋아|좋아요)([\s,.!~]|$)|^\s*(거기\s*)?(맞아|맞습니다|맞는데)")
_NO_RE = re.compile(r"아니|아닌|아뇨|틀렸|말고|안 ?맞|잠깐|다른|모르|어디|\?")


def _affirms(text) -> bool:
    t = (text or "").strip()
    return bool(t) and not _NO_RE.search(t) and bool(_YES_RE.search(t))


def _use_place(place, res, ctx, ref):
    """찾은 장소를 목적지로 확정: 가까운 심야버스 방향을 정하고, 아직 모르는 조건만 되묻는다."""
    from .engines.stub_parser import FIELD_NAMES
    d, dist = lastmile.nearest_destination(ref, place["coord"])
    if not d or dist > PLACE_MAX_M:
        res.reply = f"{place['name']}은(는) 동대문 심야버스로 이어 드리기 어려운 곳이에요(약 {dist / 1000:.0f}km). 다른 목적지를 말씀해 주세요."
        res.intent = "unknown" if not res.fields else res.intent
        res.place_rejected = True
        return {}
    res.fields["destination_id"] = d["id"]
    res.intent = "trip"
    merged = {**ctx, **res.fields}
    res.missing = [f for f in ("workplace_id", "ready_time", "destination_id") if not merged.get(f)]
    if not res.missing:
        res.reply = ""     # 조건이 다 모였으면 우리 경로 탐색 결과를 귀가비서가 설명(assistant → parser.explain)
    elif not _own_words_ok(res.reply, res.missing):
        res.reply = f"{place['name']} 쪽으로 가시는군요. " + ", ".join(FIELD_NAMES[m] for m in res.missing) + "도 알려 주세요."
    return {"place": {"name": place["name"], "coord": place["coord"]}}


_ROUTE_TALK = re.compile(r"목록|방면|바꾸|노선|N\d|버스|셔틀|택시|분\s*(걸|소요)|찾지 못|없어")


def _own_words_ok(reply, missing) -> bool:
    """귀가비서(Claude)가 한 말을 그대로 써도 되는지: 경로·노선 이야기를 스스로 하지 않고, 아직 모르는 조건을 묻고 있을 때만.
    경로 내용은 항상 우리 경로 탐색 결과에서만 나오게 함."""
    r = (reply or "").strip()
    if not r or len(r) > 160 or _ROUTE_TALK.search(r):
        return False
    asks = {"workplace_id": ("근무", "어디서", "건물", "일하"), "ready_time": ("시각", "몇 시", "언제", "시간"), "destination_id": ("어디로", "가실 곳")}
    return all(any(w in r for w in asks[m]) for m in missing if m in asks)


def _resolve_place(text, res, ctx, ref):
    """사용자는 '어디로 가는지'만 말함 → 장소를 찾아 이어 탈 심야버스 방향은 앱이 정함."""
    from .engines.stub_parser import APPLY_WORDS, DEST_KEYS, FIELD_NAMES, extract_place, negates_apply
    if res.intent not in ("trip", "unknown"):
        return {}
    if negates_apply(text) or any(w in text for w in APPLY_WORDS) or "신청" in text:
        return {}   # 신청 관련 말(특히 '신청하지 마세요')을 장소 이름으로 검색하지 않음
    t = (text or "").strip()
    bare = t if (2 <= len(t) <= 15 and " " not in t and re.fullmatch(r"[가-힣A-Za-z0-9]+", t)) else None   # '문래역'처럼 장소 이름만
    if GREETING.match(t):   # '하이'·'안녕' 같은 인사를 장소로 검색하지 않음 (하이 → 하이동대문호스텔)
        res.intent, res.fields, res.reply = "unknown", {}, GREETING_REPLY
        res.missing = [f for f in ("workplace_id", "ready_time", "destination_id") if not ctx.get(f)]
        return {}
    placey = bool(bare and re.search(r"(역|동|구|로|길|리|아파트|시장|터미널|센터|병원|대학교?|공원|사거리|오거리|입구)$", bare))
    exit_m = re.search(r"[가-힣A-Za-z0-9]+역\s*\d+\s*번\s*(?:출구|출입구)", t)   # '안암역 6번출구'는 통째로 장소 이름
    llm = bool(getattr(registry.get("parser"), "used_model", False))
    guess = None if (llm or ctx.get("place")) else extract_place(text)   # 귀가비서가 읽어 준 장소가 있으면 글자 추측은 쓰지 않음
    q = getattr(res, "place", "") or (exit_m.group(0) if exit_m else None) or guess or (bare if placey and not res.fields else None)
    if q and (len(q) < 2 or GREETING.match(q)):
        q = None
    if q and q in {k for ks in DEST_KEYS.values() for k in ks}:
        return {}   # '왕십리'처럼 방향 이름 자체면 그 방향 정류장으로
    near = ref.get("hub", {}).get("coord")
    place = routing.search_place(q, near) if q else None
    core = _place_core(q) if q else None
    if q and core != q and not (place and _confident_place(q, place["name"])):
        p2 = routing.search_place(core, near)   # '안암역 6번출구'가 안 잡히면 역 이름으로 다시 찾음
        if p2 and _confident_place(core, p2["name"]):
            place = dict(p2, name=q if q.startswith(core) else p2["name"])
    named = bool(getattr(res, "place", ""))   # 귀가비서(Claude)가 '가려는 곳'으로 읽어 준 이름
    no_dest = not res.fields.get("destination_id")
    if not place:
        if q and res.intent in ("trip", "unknown") and ((not res.fields and placey) or (named and no_dest)):
            if not res.fields:
                res.intent = "unknown"
            res.reply = f"‘{q}’ 위치를 찾지 못했어요. 가실 곳을 역이나 동 이름으로 말씀해 주세요." + \
                        ("" if res.fields else " 퇴근 시각과 근무지(건물 이름)도 함께 알려 주시면 바로 찾아볼게요.")
            res.place_rejected = True
        return {}
    if not _confident_place(q, place["name"]):
        if not res.fields or (named and no_dest):   # 찾은 곳 이름을 보여 주고 되물음. '네'라고 하면 그곳으로 정함(assistant 의 place_ask)
            if not res.fields:
                res.intent = "unknown"
            res.reply = f"‘{q}’(으)로 찾아보니 ‘{place['name']}’이(가) 나왔어요. 여기로 가시는 게 맞으면 ‘네’라고 해 주세요. 아니면 역이나 동 이름으로 다시 말씀해 주세요. 예) 왕십리역으로 가요"
            return {"place_ask": {"name": place["name"], "coord": place["coord"]}}
        return {}
    return _use_place(place, res, ctx, ref)


def arrival_check():
    """운영 콘솔 '버스 도착 정보 확인'."""
    from . import arrival
    r = arrival.check()
    r["status"] = arrival.status()
    return r


def llm_check():
    """운영 콘솔 'AI 연결 확인': 귀가비서에 짧은 문장 하나를 실제로 보내 보고 결과·걸린 시간을 돌려줌."""
    import time
    p = registry.get("parser")
    llm = getattr(p, "llm", None)
    if llm is None:
        return {"available": False, "ok": False, "error": "귀가비서가 규칙 기반 엔진으로 설정돼 있어요"}
    out = llm.status()
    if not out["available"]:
        out.update(ok=False, error="서버 환경변수에 AI 키가 없어 규칙 기반으로 답하고 있어요")
        return out
    t0 = time.time()
    res = p.parse("두타몰에서 새벽 1시 40분에 끝나고 왕십리 가요", {}, _ref())
    out["ms"] = int((time.time() - t0) * 1000)
    out["error"] = p.last_error
    out["ok"] = p.last_error is None
    out["sample"] = {"fields": res.fields, "missing": res.missing, "reply": res.reply}
    return out


HERE_RE = re.compile(r"(현|지금|내|현재)\s*위치|여기서|여기에서|^\s*여기\s*$")


def assistant(body: dict):
    ref = _ref()
    if not isinstance(body, dict):
        raise ValueError("요청 형식이 올바르지 않아요")
    raw_ctx = body.get("context") if isinstance(body.get("context"), dict) else {}
    ctx = {k: v for k, v in raw_ctx.items() if v}
    for k in ("workplace_id", "destination_id", "ready_time"):
        if k in ctx and not isinstance(ctx[k], str):
            ctx.pop(k)
    if "origin" in ctx:   # 앞에서 받은 출발지(현재 위치)는 형식이 맞을 때만 이어 씀
        ctx["origin"] = lastmile.parse_place(ctx["origin"])
        if not ctx["origin"]:
            ctx.pop("origin")
    text = str(body.get("text") or "")[:300]   # 긴 글은 앞부분만 (장소 찾기 정규식이 느려지지 않게)
    text, heard = hangul_keys.fix(text)   # 영문 자판 상태로 친 한글('wlqrkffo' → '집갈래')
    here = lastmile.parse_place(body.get("here")) if HERE_RE.search(text) else None
    if here:   # '현 위치'라고 하면 화면이 보낸 GPS 좌표를 출발지로, 가장 가까운 상가를 승차 기준으로
        here["name"] = "현재 위치"
        near = min(ref["workplaces"], key=lambda w: lastmile.dist_m(here["coord"], w["coord"]))
        body["_here"] = {"origin": here, "workplace_id": near["id"], "wp": near["name"],
                         "m": lastmile.dist_m(here["coord"], near["coord"])}
    out = _assistant(body, ref, ctx, text)
    if heard:
        out["heard"] = text
    return out


def _assistant(body, ref, ctx, text):
    history = body.get("history") if isinstance(body.get("history"), list) else None
    parser = registry.get("parser")
    ask = ctx.pop("place_ask", None)   # 바로 앞에서 "‘○○’ 맞으세요?"라고 되물은 장소
    ask_ok = isinstance(ask, dict) and isinstance(ask.get("coord"), (list, tuple)) and len(ask["coord"]) == 2 \
        and all(isinstance(v, (int, float)) and 30 < abs(v) < 140 for v in ask["coord"])
    if ask_ok and _affirms(text):
        from .contracts import ParseResult
        res = ParseResult(fields={}, missing=[], reply="", intent="trip")
        try:   # '네 맞아요, 두타몰 2시 퇴근이에요'처럼 같이 말한 조건도 받음
            more = parser.parse(text, ctx, ref, history=history) if hasattr(parser, "explain") else parser.parse(text, ctx, ref)
            res.fields = {k: v for k, v in (more.fields or {}).items() if k in ("workplace_id", "ready_time")}
            ctx.update(res.fields)
        except Exception:  # noqa: 확인만 받아도 진행
            pass
        extra = _use_place({"name": str(ask.get("name") or "")[:40], "coord": [float(ask["coord"][0]), float(ask["coord"][1])]}, res, ctx, ref)
    else:
        res = parser.parse(text, ctx, ref, history=history) if hasattr(parser, "explain") else parser.parse(text, ctx, ref)
        extra = _resolve_place(text, res, ctx, ref)
    merged = {**ctx, **res.fields, **extra}
    if res.fields.get("destination_id") and not extra:
        merged.pop("place", None)   # 방향을 새로 말하면 예전 도착지는 버림
    here = body.get("_here")
    if here:
        merged.update(origin=here["origin"], workplace_id=here["workplace_id"])
        res.fields["workplace_id"] = here["workplace_id"]
        if res.intent in ("unknown", "trip", None):
            res.intent = "trip"
            res.missing = [f for f in ("workplace_id", "ready_time", "destination_id") if not merged.get(f) and not (f == "destination_id" and merged.get("place"))]
            far = here["m"] > PILOT_RADIUS_M
            lead = (f"현재 위치를 출발지로 넣었어요. 동대문 운행 구역에서 약 {here['m'] / 1000:.1f}km 떨어져 있어요." if far
                    else f"현재 위치를 출발지로 넣었어요(가장 가까운 상가 {here['wp']}, 약 {round(here['m'] / 10) * 10}m).")
            names = {"ready_time": "퇴근 시각", "destination_id": "가실 곳"}
            res.reply = f"{lead} {', '.join(names[f] for f in res.missing if f in names)}도 알려 주세요." if res.missing else ""
            body["_here_lead"] = lead
    elif res.fields.get("workplace_id") and res.fields["workplace_id"] != ctx.get("workplace_id"):
        merged.pop("origin", None)   # 근무지를 새로 말하면 앞의 현재 위치는 버림
    out = {"parse": to_dict(res), "context": merged, "diagnosis": None}
    hours = ref["service"].get("service_hours") or ["00:00", "04:30"]
    rt = merged.get("ready_time")
    night = bool(rt) and re.fullmatch(r"\d{2}:\d{2}", str(rt)) and T.to_min("23:00") <= T.to_min(rt) <= T.to_min("05:00")   # 심야버스 안내는 밤 11시~새벽 5시
    if res.intent == "trip" and rt and not night and not in_service_hours(ref, rt):
        # 이용 시간 밖 퇴근 시각: 오래 기다리는 버스 경로 대신 이용 시간을 알려 줌
        merged.pop("ready_time", None)
        res.fields.pop("ready_time", None)
        res.missing = [f for f in ("workplace_id", "ready_time", "destination_id") if not merged.get(f) and not (f == "destination_id" and merged.get("place"))]
        res.reply = (f"집으로는 새벽 퇴근길을 돕는 서비스예요(합승 셔틀은 {hours[0]}~{hours[1]} 퇴근). "
                     f"말씀하신 {rt}은 이용 시간이 아니라 귀가편을 찾아 드리기 어려워요. 새벽 퇴근 시각을 알려 주시면 바로 찾아볼게요.")
        return {"parse": to_dict(res), "context": merged, "diagnosis": None}
    place_open = bool(extra.get("place_ask")) or getattr(res, "place_rejected", False)   # 가실 곳을 다시 확인하는 중이면 예전 경로를 붙이지 않음
    if res.intent == "trip" and not res.missing and not place_open:
        diag = diagnose(merged)
        out["diagnosis"] = diag
        wp = workplace(ref, merged["workplace_id"])["name"]
        if not res.reply:
            said = parser.explain(text, diag, wp, history) if hasattr(parser, "explain") else None
            res.reply = said or f"{wp} 기준으로 찾아봤어요. {diag['message']}"
            if body.get("_here_lead"):
                res.reply = body["_here_lead"] + " " + res.reply
            why = (diag.get("far_shuttle") or diag.get("no_shuttle") or {}).get("message")
            if why and not said:
                res.reply += " " + why
            if diag.get("deadline_passed") and diag.get("run") and "마감" not in res.reply:
                res.reply += f" 다만 {diag['run']} 출발 셔틀은 {diag['apply_deadline']}에 신청이 마감됐어요. 퇴근 시각을 늦춰 다음 회차를 찾거나 심야버스를 이용해 주세요."
            out["parse"] = to_dict(res)
    return out


def user_error(e) -> str:
    """화면에 보여 줄 오류 문구: 우리가 쓴 한글 안내만 그대로, 나머지는 일반 문구."""
    m = str(e)
    return m if re.search(r"[가-힣]", m) else "입력한 내용을 다시 확인해 주세요"


class AuthError(Exception):
    pass


def login_required() -> bool:
    """HTTP 신청은 기본으로 로그인 필요(노쇼 방지). 로컬 실험에서만 JIBEURO_REQUIRE_LOGIN=0."""
    return os.environ.get("JIBEURO_REQUIRE_LOGIN", "1") != "0"


def apply(body: dict, token: str = None, require_login: bool = False, user_id: str = None):
    q = _query(body)
    ref = _ref()
    hours = ref["service"].get("service_hours")
    if not in_service_hours(ref, q.ready_time):
        raise ValueError(f"합승 셔틀은 {hours[0]}~{hours[1]}에 퇴근하면 신청할 수 있어요")
    diag = diagnose(body)
    run = diag.get("run")
    if run and diag.get("deadline_passed"):
        raise ValueError(f"{run} 회차 신청은 {diag['apply_deadline']}에 마감됐어요. 퇴근 시각을 바꿔 다음 회차로 신청해 주세요")
    if diag.get("far_shuttle"):   # 합승 셔틀 운행 범위(DDP에서 policy.share_max_km) 밖 목적지는 신청을 받지 않음
        raise ValueError(diag["far_shuttle"]["message"])
    opt_id = body.get("option", "shuttle_direct")
    opt = next((o for o in diag["options"] if o["id"] == opt_id), None)
    if str(body.get("option") or "").startswith("shuttle") and (not opt or not opt.get("available")):   # 화면에서 고른 셔틀이 실제로는 없는 경우
        raise ValueError("이 시각에는 탈 수 있는 합승 셔틀 회차가 없어요. 퇴근 시각을 바꾸거나 심야버스 안내를 이용해 주세요")
    with _lock:
        st = _load()
        user = (st.get("users") or {}).get(user_id) if user_id else accounts.user_of(st, token)
        if require_login and not user:
            raise AuthError("신청하려면 로그인해 주세요")
        sd = service_date()
        if user:
            b = accounts.block_info(user, sd, ref["policy"]["noshow"])
            if b["blocked_until"]:
                raise ValueError(f"최근 {ref['policy']['noshow']['window_days']}일 동안 탑승하지 않은 예약이 {b['noshow_recent']}번 있어 "
                                 f"{b['blocked_until']}까지 신청이 제한돼요")
            mine = [a for a in st["applications"] if a.get("user_id") == user["id"] and a.get("service_date") == sd]
            if mine:
                old, pub = mine[0], st.get("published")
                if old.get("noshow"):
                    raise ValueError("오늘 밤 신청은 탑승하지 않아 노쇼로 기록됐어요. 오늘 밤에는 다시 신청할 수 없어요")
                listed = pub and old["id"] in (set(pub.get("application_ids") or []) | set(pub.get("walk_ids") or []) | set(pub.get("bus_ids") or []))
                riding = pub and any(old["id"] in t.get("riders", []) for t in pub["plan"].get("trips", []))
                if listed and not riding and not st["boardings"].get(old["id"]):
                    # 운행 확정 때 셔틀에 편성되지 않은 신청: 취소 없이 조건을 바꿔 다시 신청할 수 있게 예전 신청을 정리
                    st["applications"] = [a for a in st["applications"] if a["id"] != old["id"]]
                else:
                    raise ValueError(f"오늘 밤 신청({old['id']})이 이미 있어요. 바꾸려면 먼저 취소해 주세요")
        st["seq"] += 1
        app = Application(id=f"W{st['seq']:04d}", workplace_id=q.workplace_id, ready_time=q.ready_time,
                          destination_id=q.destination_id, max_wait_min=q.max_wait_min, source="worker",
                          via=body.get("via", "form"), created_at=now_kst().isoformat(timespec="seconds"),
                          preferred_option=body.get("option", "shuttle_transfer"),
                          home_area=(str(body["home_area"])[:20] if isinstance(body.get("home_area"), str) and body["home_area"].strip() else None),
                          origin=lastmile.parse_place(body.get("origin")), place=lastmile.parse_place(body.get("place")))
        rec = to_dict(app)
        rec.update(user_id=user["id"] if user else None, service_date=sd, run=run,
                   apply_deadline=diag.get("apply_deadline"),
                   fare_est=(opt or {}).get("total_fare", (opt or {}).get("fare")),
                   drop_est=((opt or {}).get("final") or {}).get("drop"), auto=bool(body.get("auto")),
                   ride_path=_ride_path(opt))
        st["applications"].append(rec)
        if user:   # 알림을 켜 둔 사람에게 접수 알림(정기 신청으로 자동 접수된 것도 포함)
            push.send_many(st, [(user["id"], _apply_message(rec))], _push_gone)
        _save(st)
    return {"application": rec, "apply_deadline": diag.get("apply_deadline"), "run": run, "status": "submitted"}


def cancel_rules():
    return _ref()["policy"]["cancel_rules"]


def cancel_quote(app_id: str, st=None):
    """지금 취소하면 내는 수수료. 탑승 확정 전에는 무료, 확정 뒤에는 실제 탑승 시각 기준(cancel_rules)."""
    st = st if st is not None else _load()
    app = next((a for a in st["applications"] if a["id"] == app_id), None)
    if not app:
        return {"error": "not_found"}, 404
    rules = cancel_rules()
    status = application_status(app_id)
    out = {"application_id": app_id, "rules": rules, "now": clock_now(st), "run": app.get("run"),
           "status": status.get("status"), "pct": 0, "fee": 0}
    fare = status.get("fare") if status.get("status") == "assigned" else app.get("fare_est")
    out["fare"] = int(fare or 0)
    if status.get("boarded_at"):
        return {**out, "can_cancel": False, "reason": "이미 탑승했어요"}
    if status.get("status") == "unassigned":
        return {**out, "can_cancel": True, "tier": "미편성", "reason": "운행이 편성되지 않아 수수료가 없어요"}
    base_time = (_board_time(st, app_id) if status.get("status") == "assigned" else None) or app.get("run")   # 실제로 타는 시각 기준
    if status.get("noshow"):
        return {**out, "can_cancel": False, "pct": 100, "fee": out["fare"],
                "reason": "탑승하지 않아 노쇼로 기록됐어요"}
    if status.get("status") != "assigned":   # 탑승 확정 전에는 언제 취소해도 무료(owner 12-17)
        return {**out, "can_cancel": True, "tier": "확정 전", "tier_idx": "pre",
                "reason": "아직 탑승이 확정되지 않아 수수료가 없어요"}
    if not base_time:
        return {**out, "can_cancel": True, "tier": rules[0]["short"], "reason": "회차가 정해지지 않아 수수료가 없어요"}
    left = _left_min(base_time, st)
    rule = next(r for r in rules if r["min_before"] is None or left >= r["min_before"])
    pct = rule["fee_pct"]
    return {**out, "can_cancel": True, "left_min": left, "pct": pct, "fee": int(out["fare"] * pct / 100 / 100) * 100,
            "tier": rule["short"], "tier_label": rule["label"], "tier_idx": rules.index(rule),
            "reason": f"{base_time} 탑승까지 {left}분 남았어요" if left >= 0 else f"{base_time} 탑승 시각이 지났어요"}


def _drop_from_published(st, app_id):
    """취소한 사람을 게시된 운행의 탑승 명단에서 뺌(기사 화면·진행판에 남지 않게)."""
    pub = st.get("published")
    if not pub:
        return
    for t in pub["plan"].get("trips", []):
        if app_id in t.get("riders", []):
            t["riders"] = [r for r in t["riders"] if r != app_id]
        for stp in t.get("stops", []):
            for k in ("board", "alight"):
                if isinstance(stp.get(k), list) and app_id in stp[k]:
                    stp[k] = [r for r in stp[k] if r != app_id]
    for k in ("application_ids", "walk_ids", "bus_ids"):
        if isinstance(pub.get(k), list) and app_id in pub[k]:
            pub[k] = [r for r in pub[k] if r != app_id]


def _board_time(st, app_id):
    """게시된 운행에서 이 사람이 타는 시각(없으면 None)."""
    pub = st.get("published")
    t = _find_in_plan(pub["plan"], app_id) if pub else None
    for stp in (t or {}).get("stops", []):
        if app_id in (stp.get("board") or []):
            return stp["time"]
    return None


def cancel(app_id: str, body: dict = None, token: str = None):
    body = body or {}
    _settle_noshows()
    with _lock:
        st = _load()
        app = next((a for a in st["applications"] if a["id"] == app_id), None)
        if not app:
            return {"error": "not_found"}, 404
        user = accounts.user_of(st, token)
        if app.get("user_id") and (not user or user["id"] != app["user_id"]):
            return {"error": "forbidden", "detail": "본인 신청만 취소할 수 있어요"}, 403
        q = cancel_quote(app_id, st)
        if not q["can_cancel"]:
            return {"error": "cannot_cancel", "detail": q["reason"]}, 400
        if q["pct"] and not body.get("agree_fee"):
            return {"error": "fee_not_agreed", "detail": f"취소 수수료 {q['fee']:,}원에 동의해야 취소돼요", "quote": q}, 400
        seen = body.get("fee_seen")
        if isinstance(seen, (int, float)) and not isinstance(seen, bool) and int(seen) != q["fee"]:   # 창을 띄워 둔 사이 구간이 바뀜
            return {"error": "fee_changed", "detail": f"그 사이 취소 수수료가 {q['fee']:,}원으로 바뀌었어요. 다시 확인해 주세요", "quote": q}, 400
        st["applications"] = [a for a in st["applications"] if a["id"] != app_id]
        _drop_from_published(st, app_id)
        st.setdefault("cancellations", []).append({"application_id": app_id, "user_id": app.get("user_id"),
                                                   "at": clock_now(st), "run": app.get("run"),
                                                   "pct": q["pct"], "fee": q["fee"], "service_date": app.get("service_date")})
        _save(st)
    return {"ok": True, "pct": q["pct"], "fee": q["fee"]}


# ---------------------------------------------------------------------------
# 로그인·내 정보
# ---------------------------------------------------------------------------
def login_phone(body: dict):
    with _lock:
        st = _load()
        u, tok = accounts.phone_login(st, body)
        _save(st)
    return {"token": tok, "user": accounts.public(u)}


def logout(token: str):
    with _lock:
        st = _load()
        accounts.logout(st, token)
        _save(st)
    return {"ok": True}


def me(token: str):
    st = _load()
    u = accounts.user_of(st, token)
    if not u:
        return {"error": "login_required", "detail": "로그인이 필요해요"}, 401
    _settle_noshows()
    st = _load()
    u = accounts.user_of(st, token)
    sd = service_date()
    mine = [a for a in st["applications"] if a.get("user_id") == u["id"] and a.get("service_date") == sd]
    return {"user": accounts.public(u), "service_date": sd,
            "noshow": accounts.block_info(u, sd, _ref()["policy"]["noshow"]),
            "noshow_history": u.get("noshows", [])[-5:],
            "active_application_id": mine[-1]["id"] if mine else None,
            "cancellations": [c for c in st.get("cancellations", []) if c.get("user_id") == u["id"]][-5:]}


def kakao_start(redirect_uri: str, nxt: str = "/worker/"):
    if not accounts.kakao_enabled():
        raise ValueError("카카오 로그인이 아직 켜져 있지 않아요")
    return accounts.kakao_authorize_url(redirect_uri, nxt)


def kakao_finish(code: str, state: str, redirect_uri: str):
    with _lock:
        st = _load()
        u, tok, nxt = accounts.kakao_callback(st, code, state, redirect_uri)
        _save(st)
    return tok, nxt


def _settle_noshows():
    """게시된 운행에서 배정됐는데 승차 시각 + grace_min 이 지나도록 탑승 확인이 없으면 노쇼로 기록."""
    ref = _ref()
    rule = ref["policy"]["noshow"]
    with _lock:
        st = _load()
        pub = st.get("published")
        if not pub:
            return
        now, changed = clock_now(st), False
        for t in pub["plan"]["trips"]:
            for s in t["stops"]:
                for aid in s.get("board", []):
                    app = next((a for a in st["applications"] if a["id"] == aid), None)
                    if not app or app.get("noshow") or aid in st["boardings"]:
                        continue
                    if T.diff(now, s["time"]) <= rule["grace_min"]:
                        continue
                    app["noshow"] = True
                    changed = True
                    u = (st.get("users") or {}).get(app.get("user_id") or "")
                    if u is not None:
                        u.setdefault("noshows", []).append({"date": app.get("service_date") or service_date(), "app_id": aid})
        if changed:
            _save(st)


def _find_in_plan(plan: dict, app_id: str):
    for t in plan["trips"]:
        if app_id in t["riders"]:
            return t
    return None


def _drop_stop(trip, app, ref):
    """합승 회차에서 이 신청자가 내리는 정류 지점: drop-<id>, 없으면 목적지에 가장 가까운 하차 지점."""
    drops = [x for x in trip["stops"] if str(x["point_id"]).startswith("drop-") or x["point_id"] in {d["id"] for d in ref["destinations"]}]
    mine = next((x for x in drops if x["point_id"] == f"drop-{app['id']}"), None)
    if mine or not drops:
        return mine or trip["stops"][-1]
    p = lastmile.parse_place(app.get("place"))
    target = p["coord"] if p else destination(ref, app["destination_id"])["coord"]
    return min(drops, key=lambda x: lastmile.dist_m(x["coord"], target) if x.get("coord") else 1e9)


def _annotate_alight(plan, apps_d, ref):
    """운행 확정 때 정류 지점마다 내리는 사람(alight)을 적어 둠. 기사 화면·진행판이 경유 순서를 보여 줄 때 씀."""
    by_id = {a["id"]: a for a in apps_d}
    for t in plan.get("trips", []):
        for s in t["stops"]:
            s["alight"] = []
        for rid in t.get("riders", []):
            a = by_id.get(rid)
            d = _drop_stop(t, a, ref) if a else (t["stops"][-1] if t["stops"] else None)
            if d is not None and rid not in d.get("board", []):
                d["alight"].append(rid)
    return plan


def _walk_to_board(app, ref, board=None):
    """신청한 출발지(없으면 근무지)에서 셔틀 승차 지점까지 걷는 길: 도로 경로·분·m."""
    wp = workplace(ref, app["workplace_id"])
    o = lastmile.parse_place(app.get("origin")) or {"name": wp["name"], "coord": wp["coord"]}
    if not board:
        pk = next((p for p in ref.get("pickup_points", []) if p["id"] == wp.get("pickup_id")), None)
        if not pk:
            return None
        board = {"name": pk["name"].split(" (")[0], "coord": pk["coord"]}
    m, path, dist, approx = lastmile.walk(o["coord"], board["coord"])
    return {"from": o["name"], "from_coord": o["coord"], "to": board["name"].split(" (")[0], "to_coord": board["coord"],
            "path": path, "minutes": m, "m": dist, "approx": approx}


SHARE_TAXI_TIME_MIN = 20     # 퇴근 시각이 이 안이고
SHARE_TAXI_DEST_M = 3000     # 목적지가 이 안인 미편성자끼리 택시 합승을 이어 줌
SHARE_TAXI_MAX = 4


def _taxi_share(app, plan, st, ref, diag=None):
    """미편성 대안: 같은 시간대·같은 방향 미편성자끼리 택시 합승(요금 나눠 냄). 혼자면 혼자 탈 때 요금만."""
    me_to = (lastmile.parse_place(app.get("place")) or {}).get("coord") or destination(ref, app["destination_id"])["coord"]
    me_from = (lastmile.parse_place(app.get("origin")) or {}).get("coord") or workplace(ref, app["workplace_id"])["coord"]
    un = {u["application_id"] for u in plan["unassigned"]}
    pool = {a.id: a for a in _all_applications(pub_level(st))}
    mates = []
    for aid in un:
        if aid == app["id"] or aid not in pool:
            continue
        o = pool[aid]
        to = (lastmile.parse_place(o.place) or {}).get("coord") or destination(ref, o.destination_id)["coord"]
        if abs(T.diff(o.ready_time, app["ready_time"])) <= SHARE_TAXI_TIME_MIN and lastmile.dist_m(to, me_to) <= SHARE_TAXI_DEST_M:
            mates.append(o)
    mates = mates[:SHARE_TAXI_MAX - 1]
    taxi = (diag or {}).get("taxi")
    if taxi:
        solo = taxi["fare"]
    else:
        m, _, dist, _ = lastmile.drive([me_from, me_to])
        solo = fares.taxi_fare(dist, m, app["ready_time"])
    n = len(mates) + 1
    # 여러 곳에 내리면 돌아가는 만큼 약 15% 더 든다고 봄
    total = int(round(solo * (1 + 0.15 * (n - 1)), -2)) if n > 1 else solo
    group = sorted([(app["id"], app["workplace_id"])] + [(o.id, o.workplace_id) for o in mates])
    meet = workplace(ref, group[0][1])["name"]   # 모두 같은 곳에서 만나도록 묶음 안 첫 신청자의 근무지 앞
    t = max([app["ready_time"]] + [o.ready_time for o in mates])
    return {"people": n, "solo": solo, "total": total, "each": int(round(total / n, -2)),
            "meet": meet, "time": t,
            "message": (f"같은 방향 미편성 {n - 1}명과 택시 합승하면 1인 약 {int(round(total / n, -2)):,}원이에요 "
                        f"(혼자 타면 약 {solo:,}원). {t}에 {meet} 앞에서 만나요.") if n > 1 else
                       f"같은 방향 미편성자가 없어 혼자 택시를 타면 약 {solo:,}원이에요."}


def pub_level(st):
    return ((st.get("published") or {}).get("level")) or "normal"


def assign_chance(body: dict):
    """신청 전에 배정 가능성: 지금까지 들어온 신청(+예측 수요)에 이 신청을 더해 편성해 보고 결과를 알려 줌."""
    ref = _ref()
    q = _query(body)
    me = Application(id="CHANCE", workplace_id=q.workplace_id, ready_time=q.ready_time, destination_id=q.destination_id,
                     max_wait_min=q.max_wait_min, preferred_option=body.get("option", "shuttle_direct"),
                     origin=lastmile.parse_place(body.get("origin")), place=lastmile.parse_place(body.get("place")))
    st = _load()
    lv = pub_level(st)
    _, apps = _dispatch_applications(lv)
    data = DispatchInput(service_date=service_date(), demand_level=lv, applications=apps + [me],
                         vehicles=ref["vehicles"], policy=ref["policy"], reference=ref)
    plans = _optimize(data)
    plan = next((p for p in plans if p.get("recommended")), plans[0] if plans else None)
    if not plan:
        return {"level": "unknown"}
    trip = next((t for t in plan["trips"] if "CHANCE" in t["riders"]), None)
    if trip:
        n = len(trip["riders"])
        return {"level": "high", "label": "배정 가능성 높음",
                "message": f"지금 신청 기준으로 {trip['depart']} 회차에 같은 방향 {n - 1}명과 함께 탈 수 있어요."}
    un = next((u for u in plan["unassigned"] if u["application_id"] == "CHANCE"), {})
    why = {"over_budget": "이 시간대 회차가 오늘 예산을 넘어서", "below_min_riders": "같은 시간대·방향 신청이 아직 적어서"}.get(un.get("reason_code"), "")
    return {"level": "low", "label": "배정 가능성 낮음",
            "message": f"{why} 지금은 배정이 어려워 보여요. 미편성되면 심야버스 경로와 같은 방향 택시 합승을 바로 안내해 드려요." if why else
                       "지금은 배정이 어려워 보여요. 미편성되면 심야버스 경로와 같은 방향 택시 합승을 바로 안내해 드려요."}


def _ride_path(opt, keep=160):
    """신청 때 안내한 셔틀 예상 운행 동선(승차 지점 → 예상 하차 정류소). 확정 대기 화면 지도에 그림."""
    pts = []
    for l in (opt or {}).get("legs") or []:
        if l.get("kind") in ("shuttle", "drive") and len(l.get("path") or []) >= 2:
            pts += [[round(c[0], 6), round(c[1], 6)] for c in l["path"]]
    if len(pts) < 2:
        return None
    if len(pts) > keep:   # 상태 파일이 커지지 않게 점을 솎음(양 끝은 그대로)
        step = (len(pts) - 1) / (keep - 1)
        pts = [pts[round(i * step)] for i in range(keep)]
    return pts


def application_status(app_id: str):
    ref = _ref()
    _settle_noshows()
    st = _load()
    app = next((a for a in st["applications"] if a["id"] == app_id), None)
    if not app:
        return {"error": "not_found"}, 404
    pub = st.get("published")
    base = {"application": app, "boarded_at": st["boardings"].get(app_id), "run": app.get("run"),
            "noshow": bool(app.get("noshow")), "now": clock_now(st)}
    if pub and app_id in (pub.get("walk_ids") or []):
        diag = diagnose(app)
        alt = next((o for o in diag["options"] if o["id"] == "walk_only"), None)
        return {**base, "status": "unassigned", "reason": "걸어가는 게 셔틀보다 빠르거나 비슷해서 셔틀 편성에서 뺐어요",
                "reason_code": "walk_better", "alternative": alt, "published_at": pub["published_at"]}
    if pub and app_id in (pub.get("bus_ids") or []):
        diag = diagnose(app)
        alt = next((o for o in diag["options"] if o["id"] == "bus_only"), None)
        return {**base, "status": "unassigned", "reason": "심야버스로 충분히 갈 수 있어서(대기 10분 미만) 합승 편성에서 뺐어요",
                "reason_code": "bus_better", "alternative": alt, "published_at": pub["published_at"]}
    if not pub or app_id not in pub["application_ids"]:
        return {**base, "status": "waiting", "message": "운행이 확정되면 알려 드릴게요.", "walk": _walk_to_board(app, ref)}
    plan = pub["plan"]
    trip = _find_in_plan(plan, app_id)
    if not trip:
        un = next((u for u in plan["unassigned"] if u["application_id"] == app_id), None)
        diag = diagnose(app)
        alt = next((o for o in diag["options"] if o["id"] == "bus_only"), None)
        return {**base, "status": "unassigned", "reason": un["reason"] if un else "편성되지 않았어요",
                "reason_code": un["reason_code"] if un else "unknown", "alternative": alt,
                "taxi_share": _taxi_share(app, plan, st, ref, diag),
                "priority_next": True, "published_at": pub["published_at"]}
    wp = workplace(ref, app["workplace_id"])
    dest = destination(ref, app["destination_id"])
    stop = next(s for s in trip["stops"] if app_id in s["board"])
    tr = next((x for x in trip.get("transfers", []) if x["application_id"] == app_id), None)
    pol = ref["policy"]
    timeline = [{"kind": "board", "label": "승차", "name": stop["name"].split(" (")[0] + " 정류장", "time": stop["time"]}]
    drop = None
    fare = trip["fare_per_rider"]
    if tr:
        timeline.append({"kind": "transfer", "label": "환승", "name": f"DDP 정류장 → {route_label(ref, tr['route'])}", "time": tr["bus_time"]})
        cd = schedule.connect_detail(ref, app, tr["hub_arrive"]) if tr.get("hub_arrive") else None
        timeline.append({"kind": "arrive", "label": "도착", "name": (cd[3] if cd and cd[3] else dest["stop_name"]), "time": tr["arrive"]})
    else:
        cd = None
        drop = _drop_stop(trip, app, ref)   # 방향별 합승: 내 목적지 근처 하차 지점
        o_ = lastmile.parse_place(app.get("origin"))
        p_ = lastmile.parse_place(app.get("place"))
        fare = lastmile.share_fare(stop["coord"], drop.get("coord") or dest["coord"], app["ready_time"],
                                   (o_ or wp)["coord"], (p_ or {}).get("coord") or dest["coord"])
        timeline.append({"kind": "arrive", "label": "도착", "name": drop["name"], "time": drop["time"]})
    place = lastmile.parse_place(app.get("place"))
    if place and not tr:   # 합승: 목적지 근처 큰길에서 내려 걸어감
        last = timeline[-1]
        last.update(kind="alight", label="하차")
        m, _, dist, _ = lastmile.walk(drop["coord"], place["coord"]) if drop.get("coord") else (lastmile.SHARE_WALK_MIN, None, 0, True)
        timeline.append({"kind": "arrive", "label": "도착", "name": f"{place['name']} (도보 {m}분)", "time": T.add(last["time"], m)})
        place = None
    if place:   # 내린 뒤 실제 가려는 곳까지
        last = timeline[-1]
        last.update(kind="alight", label="하차")
        alight = list(cd[4]) if cd and cd[4] else next((x["coord"] for x in trip["stops"] if x["point_id"] == dest["id"]), dest["coord"])
        fl = lastmile.final_leg(alight, place, last["time"])
        timeline.append({"kind": "arrive", "label": "도착", "name": f"{place['name']} ({fl['label']})", "time": fl["end"]})
    return {**base, "status": "assigned", "plan_id": plan["plan_id"], "plan_title": plan["title"],
            "published_at": pub["published_at"], "qr": board_qr(pub, app_id),
            "trip": {"trip_id": trip["trip_id"], "vehicle_name": trip["vehicle_name"], "kind": trip["kind"],
                     "plate": ref["vehicles"][0].get("plate", ""), "path": trip["path"]},
            "board": {"name": stop["name"], "time": stop["time"], "coord": stop["coord"]},
            "transfer": tr, "timeline": timeline, "walk": _walk_to_board(app, ref, {"name": stop["name"], "coord": stop["coord"]}),
            "drop": {"name": drop["name"], "coord": drop.get("coord")} if drop and drop.get("coord") else None, "fare": fare,
            "subsidy_ratio": pol["subsidy_ratio"], "workplace": wp, "destination": dest,
            "bus_path": dest["bus_path"] if tr else None}


def board(app_id: str, token: str = None):
    with _lock:
        st = _load()
        _, err = _own_app(st, app_id, token)
        if err:
            return err
        pub = st.get("published")
        if not pub or not _find_in_plan(pub["plan"], app_id):
            return {"error": "not_assigned", "detail": "탑승이 확정된 뒤에 확인할 수 있어요"}, 400
        st["boardings"][app_id] = now_kst().isoformat(timespec="seconds")
        _live(st)["boarded_clock"][app_id] = clock_now(st)
        _save(st)
    return {"ok": True, "boarded_at": st["boardings"][app_id]}


# ---------------------------------------------------------------------------
# 운영자
# ---------------------------------------------------------------------------
MISS_WINDOW_DAYS = 14


def _miss_count(misses, user_id, today):
    if not user_id:
        return 0
    t = dt.date.fromisoformat(today)
    return sum(1 for d in misses.get(user_id, []) if d != today and 0 < (t - dt.date.fromisoformat(d)).days <= MISS_WINDOW_DAYS)


def _record_misses(st, plan, service_date_):
    """운행 확정 때: 앱 신청자 중 미편성은 날짜를 남기고, 배정되면 기록을 지움(연속 미편성만 우선)."""
    misses = st.get("misses") or {}
    st["misses"] = misses
    un = {u["application_id"] for u in plan["unassigned"]}
    got = {r for t in plan["trips"] for r in t["riders"]}
    for a in st["applications"]:
        uid = a.get("user_id")
        if not uid or a.get("service_date") not in (None, service_date_):
            continue
        if a["id"] in got:
            misses.pop(uid, None)
        elif a["id"] in un:
            ds = [d for d in misses.get(uid, []) if d != service_date_] + [service_date_]
            misses[uid] = ds[-10:]


def _all_applications(level: str):
    ref = _ref()
    st = _load()
    misses, today = st.get("misses") or {}, service_date()
    worker = [Application(**a) for a in st["applications"] if a.get("service_date") in (None, today)]   # 지난 밤 신청은 내역에만 남김
    for a in worker:   # 연속 미편성 우선: 최근 14일 안에 빠진 횟수(오늘 제외)
        a.priority = _miss_count(misses, a.user_id, today)
    extra = list(registry.get("demand").applications(service_date(), level, ref))
    for a in extra:   # 예측 신청: 귀가 지역(구) 안의 가상 목적지와 그곳에 가장 가까운 심야버스 방향
        if not a.place and a.home_area:
            a.place = destinations.synthetic_place(a.home_area, a.id)
            if a.place:
                a.destination_id = lastmile.nearest_destination(ref, a.place["coord"])[0]["id"]
    return worker + extra


_choice_cache = {}


def route_choice(app, ref=None) -> str:
    """이 신청자가 실제로 쓸 귀가 수단: 'walk'(걸어가는 게 나음) | 'bus'(심야버스로 충분) | 'shuttle'(합승이 필요).
    진단과 같은 기준(버스 먼저: 대기 10분 미만·내린 뒤 2km 이하면 버스). 대량 판정이라 길찾기는 직선 근사로, 조건별 캐시."""
    ref = ref or _ref()
    o, p = lastmile.parse_place(app.origin), lastmile.parse_place(app.place)
    key = (app.workplace_id, app.ready_time, app.destination_id, tuple((o or {}).get("coord") or ()), tuple((p or {}).get("coord") or ()))
    if key not in _choice_cache:
        q = TripQuery(workplace_id=app.workplace_id, ready_time=app.ready_time, destination_id=app.destination_id,
                      max_wait_min=app.max_wait_min)
        with routing.offline():
            d = to_dict(registry.get("diagnoser").diagnose(q, ref))
            d = lastmile.personalize(d, o, p, ref)
            d = lastmile.transitize(d, o, p, ref)
            d = lastmile.shareize(d, o, p, ref)
            d = lastmile.add_walk_option(d, o, p, ref)
        rec = d.get("recommended_option_id")
        _choice_cache[key] = "walk" if d.get("walk_better") else "shuttle" if rec in ("shuttle_direct", "shuttle_transfer") else "bus"
        if len(_choice_cache) > 4000:
            _choice_cache.clear()
    return _choice_cache[key]


def wants_share(app) -> bool:
    """버스로 갈 수 있어도 본인이 '합승으로 목적지 근처까지'를 고른 앱 신청 (owner 12-07: 원하면 끝까지 갈 수 있게)."""
    return app.source == "worker" and app.preferred_option == "shuttle_direct"


def needs_shuttle(app, ref=None) -> bool:
    return wants_share(app) or route_choice(app, ref) == "shuttle"


def walk_better(app, ref=None) -> bool:
    return route_choice(app, ref) == "walk"


BASES = ("mixed", "forecast", "real")
_basis_var = __import__("contextvars").ContextVar("jibeuro_basis", default="mixed")


class _basis:
    """편성 기준을 잠깐 바꿔 계산: mixed(실제 신청 먼저 + 남은 예측) | forecast(예측만) | real(실제 신청만)."""
    def __init__(self, b):
        self.b = b if b in BASES else "mixed"

    def __enter__(self):
        self.tok = _basis_var.set(self.b)
        return self.b

    def __exit__(self, *a):
        _basis_var.reset(self.tok)


def _replace_forecast(apps, ref):
    """실제 신청 1건이 같은 시간대·같은 방향·같은 수단(셔틀/버스·걷기)의 예측 신청 1건을 대신함.
    맞는 예측 신청이 없으면(예측보다 실제가 많은 칸) 아무것도 빼지 않음. 돌려주는 값: (남은 신청, 대신한 건수)."""
    slot_n = ref["service"]["slot_minutes"]
    key = lambda a: (T.slot_of(a.ready_time, slot_n), a.destination_id, needs_shuttle(a, ref))
    pool = {}
    for a in sorted((a for a in apps if a.source != "worker"), key=lambda a: (a.ready_time, a.id)):
        pool.setdefault(key(a), []).append(a.id)
    drop = set()
    for a in apps:
        if a.source == "worker":
            try:
                ids = pool.get(key(a))
            except Exception:   # 시각 형식이 이상한 신청은 대신할 칸을 못 찾음
                ids = None
            if ids:
                drop.add(ids.pop(0))
    return [a for a in apps if a.id not in drop], len(drop)


def _dispatch_applications(level: str):
    """편성 대상: 합승이 필요한 신청만 (걷기·심야버스로 충분한 신청은 빼고, 전체도 돌려줌).
    기준(mixed)에서는 실제 신청이 예측 신청을 대신하고, forecast 는 예측만, real 은 실제 신청만."""
    ref = _ref()
    apps = _all_applications(level)
    basis = _basis_var.get()
    if basis == "forecast":
        apps = [a for a in apps if a.source != "worker"]
    elif basis == "real":
        apps = [a for a in apps if a.source == "worker"]
    elif any(a.source == "worker" for a in apps):
        apps, _ = _replace_forecast(apps, ref)
    keep = [a for a in apps if needs_shuttle(a, ref)]
    return apps, keep


def _mark_trip_real(plan, apps_d, ref):
    """회차마다 실제 신청·예측 인원을 나눠 적고, 실제 인원이 최소 인원에 못 미치는 회차를 표시."""
    real = {a["id"] for a in apps_d if a.get("source") == "worker"}
    need = ref["policy"].get("min_riders_per_run", 1)
    for t in plan.get("trips", []):
        n = sum(1 for r in t.get("riders", []) if r in real)
        t["real_riders"], t["forecast_riders"] = n, len(t.get("riders", [])) - n
        t["real_short"] = n < need
    plan["served_real"] = sum(t["real_riders"] for t in plan.get("trips", []))
    plan["unassigned_real"] = sum(1 for u in plan.get("unassigned", []) if u.get("application_id") in real)
    plan["runs_real_ok"] = sum(1 for t in plan.get("trips", []) if not t["real_short"])


def _summary(apps, level):
    ref = _ref()
    slot_n = ref["service"]["slot_minutes"]
    c_slot = Counter(T.slot_of(a.ready_time, slot_n) for a in apps)
    # 신청이 있는 시간대만, 가까운 시간대 사이(1.5시간 이내)는 0건 칸을 채워 연속으로 보여 줌
    present = sorted(c_slot, key=T.to_min)
    slots = []
    for s in present:
        if slots and 0 < T.to_min(s) - T.to_min(slots[-1]) <= 90:
            slots += [T.from_min(m) for m in range(T.to_min(slots[-1]) + slot_n, T.to_min(s), slot_n)]
        slots.append(s)
    by_slot = [{"slot": s, "label": f"{s}~{T.add(s, slot_n)}", "count": c_slot.get(s, 0)} for s in slots]
    c_dest = Counter(a.destination_id for a in apps)
    c_wp = Counter(a.workplace_id for a in apps)
    return {
        "total": len(apps), "worker": sum(1 for a in apps if a.source == "worker"),
        "synthetic": sum(1 for a in apps if a.source != "worker"),
        "level": level, "level_label": ref["demand_levels"][level]["label"],
        "by_slot": by_slot,
        "by_destination": [{"id": d["id"], "name": d["name"], "route": d["route"], "count": c_dest.get(d["id"], 0)} for d in ref["destinations"]],
        "by_workplace": [{"id": w["id"], "name": w["name"], "pickup_id": w["pickup_id"], "count": c_wp.get(w["id"], 0)} for w in ref["workplaces"]],
        "by_home_area": _home_area_summary(apps),
    }


def _home_area_summary(apps):
    """귀가 지역(구)별 신청 수: 앱 신청자가 직접 고른 값과 예측 신청의 추정값을 나눠서."""
    rows = {}
    for a in apps:
        if not a.home_area:
            continue
        r = rows.setdefault(a.home_area, {"area": a.home_area, "worker": 0, "estimated": 0})
        r["worker" if a.source == "worker" else "estimated"] += 1
    out = sorted(rows.values(), key=lambda r: -(r["worker"] + r["estimated"]))
    for r in out:
        r["count"] = r["worker"] + r["estimated"]
    return out


_LAST_DASH = {}


def copilot(level: str = "normal", basis: str = "mixed"):
    """대시보드에서 계산한 같은 숫자로 AI 코파일럿 요약만 받음(느린 AI 호출을 대시보드와 떼어 냄).
    편성 기준(basis)마다 따로 기억해 '실제 신청만'을 보고 있으면 그 편성으로 요약함."""
    if level not in _ref()["demand_levels"]:
        level = "normal"
    basis = basis if basis in BASES else "mixed"
    key = (level, basis, _sandbox_var.get())
    if key not in _LAST_DASH:
        dashboard(level, basis)
    summary, plans = _LAST_DASH[key]
    brief = to_dict(registry.get("copilot").brief(summary, plans, _ref()))
    brief["updated_at"] = now_kst().strftime("%H:%M")
    return brief


BUDGET_VARIANTS = (250000, 350000)


def budget_variants(level: str = "normal", basis: str = "mixed"):
    with _basis(basis):
        return _budget_variants(level)


def _budget_variants(level: str = "normal"):
    """예산별 운행안 비교: 지금 예산 말고 25만·35만 원일 때 같은 신청으로 편성한 결과(카드로 나란히 비교·확정 가능)."""
    ref = _ref()
    if level not in ref["demand_levels"]:
        level = "normal"
    _, apps = _dispatch_applications(level)
    cur = ref["policy"]["daily_budget"]
    out = []
    for b in BUDGET_VARIANTS:
        if b == cur:
            continue
        out += _plans_with_budget(ref, apps, level, b)
    return {"current_budget": cur, "plans": out}


_opt_cache = {}
_opt_locks = {}
_opt_guard = threading.Lock()


def _optimize(data):
    """편성 계산. 같은 신청·같은 조건이면 앞서 계산한 결과를 다시 씀(콘솔을 다시 열거나 여러 명이 볼 때마다
    몇 초짜리 계산을 되풀이하지 않게). 신청이나 설정이 하나라도 바뀌면 새로 계산."""
    import copy
    import hashlib
    key = hashlib.sha1(json.dumps([data.service_date, data.demand_level, [to_dict(a) for a in data.applications], data.vehicles,
                                   data.policy, data.reference.get("service"), data.reference.get("candidate_runs"),
                                   registry.describe().get("optimizer")], ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()
    hit = _opt_cache.get(key)
    if hit is None:
        with _opt_guard:
            lock = _opt_locks.setdefault(key, threading.Lock())
        with lock:   # 여러 콘솔이 같은 편성을 한꺼번에 물으면 한 번만 계산하고 나머지는 그 결과를 기다림
            hit = _opt_cache.get(key)
            if hit is None:
                hit = to_dict(list(registry.get("optimizer").optimize(data)))
                if len(_opt_cache) >= 40:
                    _opt_cache.pop(next(iter(_opt_cache)))
                _opt_cache[key] = hit
        with _opt_guard:
            _opt_locks.pop(key, None)
    return copy.deepcopy(hit)


def _plans_with_budget(ref, apps, level, budget):
    import copy
    r = copy.deepcopy(ref)
    r["policy"]["daily_budget"] = budget
    data = DispatchInput(service_date=service_date(), demand_level=level, applications=apps,
                         vehicles=r["vehicles"], policy=r["policy"], reference=r)
    plans = _optimize(data)
    apps_d = [to_dict(a) for a in apps]
    for p in plans:
        _mark_trip_fares(p, apps_d, ref)
        _mark_trip_real(p, apps_d, ref)
        p["plan_id"] = f"{p['plan_id']}@{budget}"
        p["title"] = f"{p['title']} · 예산 {budget // 10000}만 원"
        p["recommended"] = False
        p["budget"] = budget
    return plans


DASH_TTL_SEC = 15
_dash_cache = {}     # (수준, 기준, 신청·설정 내용) -> (만든 때, 결과)
_dash_locks = {}


def dashboard(level: str = "normal", basis: str = "mixed"):
    """편성 화면 한 벌. 여러 콘솔이 같은 신청·같은 조건으로 한꺼번에 열면 한 번만 만들고 몇 초 동안 같이 씀
    (무료 서버는 CPU가 작아 사람 수만큼 되풀이하면 전부 밀림). 확정 여부만 콘솔마다 따로 채움."""
    st = _load()
    today = service_date()
    key = hashlib.sha1(json.dumps([level, basis, today, [a for a in st["applications"] if a.get("service_date") in (None, today)],
                                   st.get("misses"), st.get("settings")], ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()
    hit = _dash_cache.get(key)
    if not hit or time.monotonic() - hit[0] > DASH_TTL_SEC:
        with _opt_guard:
            lock = _dash_locks.setdefault(key, threading.Lock())
        with lock:
            hit = _dash_cache.get(key)
            if not hit or time.monotonic() - hit[0] > DASH_TTL_SEC:
                with _basis(basis):
                    hit = (time.monotonic(), _dashboard(level))
                if len(_dash_cache) >= 30:
                    _dash_cache.clear()
                _dash_cache[key] = hit
        with _opt_guard:
            _dash_locks.pop(key, None)
    out = dict(hit[1])
    _LAST_DASH[(level if level in _ref()["demand_levels"] else "normal", out["summary"]["basis"], _sandbox_var.get())] = (out["summary"], out["plans"])
    pub = st.get("published")
    out["published"] = {k: v for k, v in pub.items() if k != "plan"} | {"plan_id": pub["plan"]["plan_id"]} if pub else None
    return out


def _dashboard(level: str = "normal"):
    ref = _ref()
    if level not in ref["demand_levels"]:
        level = "normal"
    all_apps, apps = _dispatch_applications(level)
    summary = _summary(apps, level)
    ref_ = _ref()
    summary["walk_better"] = sum(1 for a in all_apps if not wants_share(a) and route_choice(a, ref_) == "walk")
    summary["bus_better"] = sum(1 for a in all_apps if not wants_share(a) and route_choice(a, ref_) == "bus")
    summary["share_by_choice"] = sum(1 for a in all_apps if wants_share(a) and route_choice(a, ref_) != "shuttle")
    summary["requested"] = len(all_apps)
    summary["worker_all"] = sum(1 for a in all_apps if a.source == "worker")   # 편성 대상이 아닌 앱 신청도 포함
    summary["basis"] = _basis_var.get()
    raw = _all_applications(level)   # 기준과 상관없이 오늘 들어온 실제 신청·예측 신청 수(화면의 기준 버튼 옆 숫자)
    summary["real_shuttle"] = sum(1 for a in raw if a.source == "worker" and needs_shuttle(a, ref_))
    summary["forecast_shuttle"] = sum(1 for a in raw if a.source != "worker" and needs_shuttle(a, ref_))
    summary["replaced"] = (summary["forecast_shuttle"] - summary["synthetic"]) if summary["basis"] == "mixed" else 0
    data = DispatchInput(service_date=service_date(), demand_level=level, applications=apps,
                         vehicles=ref["vehicles"], policy=ref["policy"], reference=ref)
    plans = _optimize(data)
    apps_d = [to_dict(a) for a in apps]
    for p in plans:
        _mark_trip_fares(p, apps_d, ref)
        _mark_trip_real(p, apps_d, ref)
        p["split"] = cost_split(p, apps_d, ref)   # 회당 탑승 인원·같은 사람 택시 합·자치구 1인 몫
    if routing.available():   # 회차 경로를 도로 기준으로 (키 없으면 그대로). 카카오 호출을 한꺼번에 나눠 보내 기다림을 줄임
        from concurrent.futures import ThreadPoolExecutor
        trips = [t for p in plans for t in p["trips"] if len([s_ for s_ in t["stops"] if s_.get("coord")]) >= 2]
        def _road(t):
            _, path, _, approx = lastmile.drive([s_["coord"] for s_ in t["stops"] if s_.get("coord")][:7])
            if not approx:
                t["path"] = path
        with ThreadPoolExecutor(8) as ex:
            list(ex.map(_road, trips))
    cp = registry.get("copilot")
    try:   # AI 요약은 /api/admin/copilot 에서 따로 (화면은 먼저 띄움)
        brief = to_dict(cp.brief(summary, plans, ref, cached_only=True))
    except TypeError:
        brief = to_dict(cp.brief(summary, plans, ref))
    brief["updated_at"] = now_kst().strftime("%H:%M")
    if len(_LAST_DASH) > 200:
        _LAST_DASH.clear()
    _LAST_DASH[(level, summary["basis"], _sandbox_var.get())] = (summary, plans)
    st = _load()
    pub = st.get("published")
    return {"service_date": service_date(), "service_date_label": service_date_label(service_date()),
            "summary": summary, "plans": plans, "copilot": brief,
            "applications": [to_dict(a) for a in apps],
            # 앱으로 들어온 신청 가운데 버스·걷기로 충분해 셔틀 편성에서 빠진 것(신청 현황에는 함께 보여 줌)
            "other_applications": [dict(to_dict(a), route=route_choice(a, ref)) for a in all_apps
                                   if a.source == "worker" and not needs_shuttle(a, ref)],
            "walk_application_ids": [a.id for a in all_apps if not needs_shuttle(a, ref) and route_choice(a, ref) == "walk"],
            "bus_application_ids": [a.id for a in all_apps if not needs_shuttle(a, ref) and route_choice(a, ref) == "bus"],
            "destination_estimate": destinations.estimate(),
            "potential": potential.summary(),
            "published": {k: v for k, v in pub.items() if k != "plan"} | {"plan_id": pub["plan"]["plan_id"]} if pub else None,
            "engines": registry.describe()}


# ---------------------------------------------------------------------------
# 운행 조건 민감도: 예산·하룻밤 회차·소형 차량을 바꾸면 편성률·1인당 비용이 어떻게 달라지나
# 계산이 수십 초 걸려서 백그라운드에서 돌리고, 같은 조건이면 결과를 다시 씀
# ---------------------------------------------------------------------------
SENS_BUDGETS = (250000, 300000, 350000)
SENS_MIN_RIDERS = (2, 3, 4, 5)
_sens = {}          # key -> {"status", "rows", ...}


def _sens_key(level, apps, ref):
    pol = {k: v for k, v in ref["policy"].items() if not k.startswith("_")}
    return json.dumps([level, sorted(a.id for a in apps), pol, ref["vehicles"]], sort_keys=True, ensure_ascii=False)


def _sens_run(key, level, apps, ref):
    rows = []
    apps_d = [to_dict(a) for a in apps]
    try:
        for mr in SENS_MIN_RIDERS:
            for b in SENS_BUDGETS:
                r = copy.deepcopy(ref)
                r["policy"].update(daily_budget=b, min_riders_per_run=mr)
                data = DispatchInput(service_date=service_date(), demand_level=level, applications=apps,
                                     vehicles=r["vehicles"], policy=r["policy"], reference=r)
                plans = _optimize(data)
                plan = next((p for p in plans if p.get("recommended")), plans[0]) if plans else None
                if plan and plan.get("served"):
                    sp = cost_split(plan, apps_d, r)
                    rows.append({"min_riders": mr, "budget": b, "served": plan["served"], "cost": plan["total_cost"],
                                 "trips": len(plan["trips"]), "cost_per_rider": sp["per_rider_cost"], "per_run": sp["per_run"],
                                 "taxi_total": sp["taxi_total"], "district_per_rider": sp["district_per_rider"]})
                else:
                    rows.append({"min_riders": mr, "budget": b, "served": 0, "cost": 0, "trips": 0})
                _sens[key]["done"] = len(rows)
        _sens[key].update(status="done", rows=rows, finished_at=now_kst().strftime("%H:%M"))
    except Exception as e:  # noqa: 화면에는 실패만 알림
        _sens[key].update(status="error", error=f"{type(e).__name__}: {e}")


def sensitivity(level: str = "normal", basis: str = "mixed"):
    """운행 조건 비교(최소 인원 × 예산). 콘솔에서 보고 있는 편성 기준(basis)의 신청 그대로 다시 편성."""
    ref = _ref()
    if level not in ref["demand_levels"]:
        level = "normal"
    with _basis(basis) as basis:
        _, apps = _dispatch_applications(level)
    key = _sens_key(level, apps, ref)
    cur = {"budget": ref["policy"]["daily_budget"], "min_riders": ref["policy"].get("min_riders_per_run", 2)}
    with _lock:
        job = _sens.get(key)
        if job is None:
            if len(_sens) > 12:
                _sens.clear()
            job = _sens[key] = {"status": "running", "done": 0, "total": len(SENS_BUDGETS) * len(SENS_MIN_RIDERS)}
            threading.Thread(target=_sens_run, args=(key, level, apps, ref), daemon=True).start()
    return {"level": level, "basis": basis, "total_applications": len(apps), "current": cur, "budgets": SENS_BUDGETS,
            "min_riders": SENS_MIN_RIDERS, **{k: v for k, v in job.items()}}


def _rider_fare(trip: dict, rid: str, app, ref) -> int:
    """이 탑승자가 실제로 안내받는 요금(합승은 거리 비례). 계산할 수 없으면 회차 기본값."""
    fare = trip["fare_per_rider"]
    if app and rid not in {x["application_id"] for x in trip.get("transfers", [])}:
        try:
            stop = next(x for x in trip["stops"] if rid in x["board"])
            drop = _drop_stop(trip, app, ref)
            wp, dest = workplace(ref, app["workplace_id"]), destination(ref, app["destination_id"])
            o_, p_ = lastmile.parse_place(app.get("origin")), lastmile.parse_place(app.get("place"))
            fare = lastmile.share_fare(stop["coord"], drop.get("coord") or dest["coord"], app["ready_time"],
                                       (o_ or wp)["coord"], (p_ or {}).get("coord") or dest["coord"])
        except Exception:
            pass
    return int(fare or 0)


def _rider_taxi(app, ref) -> int:
    """이 사람이 근무지(출발지)에서 목적지까지 혼자 심야 택시를 탔을 때 요금(도로 ≈ 직선 × 1.4)."""
    try:
        wp, dest = workplace(ref, app["workplace_id"]), destination(ref, app["destination_id"])
        o_, p_ = lastmile.parse_place(app.get("origin")), lastmile.parse_place(app.get("place"))
        d = lastmile.dist_m((o_ or wp)["coord"], (p_ or {}).get("coord") or dest["coord"]) * 1.4
        return int(fares.taxi_fare(d, d / lastmile.TAXI_M_PER_MIN, app["ready_time"]))
    except Exception:
        return 0


def _mark_trip_fares(plan: dict, apps: list, ref=None):
    """회차마다 탑승자 평균 본인 부담(fare_avg)을 적어 둠. 콘솔 회차 줄이 분담 요약의 평균 요금과 같은 식을 쓰게."""
    ref = ref or _ref()
    by_id = {a["id"]: a for a in apps}
    for trip in plan.get("trips", []):
        fs = [_rider_fare(trip, rid, by_id.get(rid), ref) for rid in trip["riders"]]
        trip["fare_avg"] = int(round(sum(fs) / len(fs), -2)) if fs else 0
    return plan


def cost_split(plan: dict, apps: list, ref=None) -> dict:
    """확정한 운행안의 운행비를 누가 얼마 내는지: 근로자 요금, 나머지를 상인회와 자치구가 나눔(policy.subsidy_ratio = 자치구 몫).
    근로자 요금은 탑승 화면에 안내하는 금액과 같은 식(합승은 거리 비례)."""
    ref = ref or _ref()
    by_id = {a["id"]: a for a in apps}
    fares = 0
    riders = 0
    taxi = 0
    for trip in plan["trips"]:
        for rid in trip["riders"]:
            riders += 1
            fares += _rider_fare(trip, rid, by_id.get(rid), ref)
            taxi += _rider_taxi(by_id[rid], ref) if rid in by_id else 0
    cost = int(plan["total_cost"])
    fares = min(fares, cost)
    rest = cost - fares
    district = int(round(rest * float(ref["policy"].get("subsidy_ratio", 0.5)), -2))
    return {"cost": cost, "riders": riders, "worker": fares, "merchant": rest - district, "district": district,
            "per_rider_cost": round(cost / riders) if riders else 0, "per_rider_fare": round(fares / riders) if riders else 0,
            "runs": len(plan["trips"]), "per_run": round(riders / len(plan["trips"]), 1) if plan["trips"] else 0,
            "taxi_total": taxi, "district_per_rider": round(district / riders) if riders else 0}


def publish(body: dict):
    level = body.get("level", "normal")
    if level not in _ref().get("demand_levels", {"low": 1, "normal": 1, "high": 1}):
        level = "normal"
    plan_id = str(body.get("plan_id") or "")
    if "@" in plan_id and plan_id.split("@")[1] not in {str(b) for b in BUDGET_VARIANTS}:
        return {"error": "plan_not_found", "detail": "고를 수 없는 운행안이에요"}, 400
    basis = body.get("basis") if body.get("basis") in BASES else "mixed"
    d = dashboard(level, basis)
    plan = next((p for p in d["plans"] if p["plan_id"] == plan_id), None)
    if not plan and "@" in str(plan_id):   # 예산별 비교 안을 확정
        with _basis(basis):
            _, apps = _dispatch_applications(level)
            plan = next((p for p in _plans_with_budget(_ref(), apps, level, int(plan_id.split("@")[1])) if p["plan_id"] == plan_id), None)
    if not plan:
        return {"error": "plan_not_found"}, 400
    with _lock:
        st = _load()
        ts = clock_now(st)
        plan = _annotate_alight(copy.deepcopy(plan), d["applications"], _ref())
        st["published"] = {"plan": plan, "level": level, "basis": basis, "published_at": ts, "service_date": d["service_date"],
                           "application_ids": [a["id"] for a in d["applications"]],
                           "walk_ids": d.get("walk_application_ids", []),
                           "bus_ids": d.get("bus_application_ids", []),
                           "split": cost_split(plan, d["applications"]),
                           "qr_key": secrets.token_hex(12)}   # QR 승차권 서명 열쇠(운행 확정마다 새로 만듦)
        if in_sandbox():
            st["published"]["sandbox"] = True
        _record_misses(st, plan, d["service_date"])
        worker_ids = {a["id"] for a in st["applications"]}
        assigned = {r for t in plan["trips"] for r in t["riders"]}
        st["notifications"].append({"at": ts, "plan_id": plan_id, "assigned": len(assigned),
                                    "unassigned": len(plan["unassigned"]),
                                    "worker_notified": len(worker_ids & set(st["published"]["application_ids"]))})
        pushed = 0 if in_sandbox() else push.send_many(st, _publish_messages(st), _push_gone)   # 따로 쓰는 콘솔에서는 알림을 보내지 않음
        st["notifications"][-1]["pushed"] = pushed
        _save(st)
    return {"ok": True, "published_at": ts, "plan": plan, "pushed": pushed, "sandbox": in_sandbox()}


def unpublish():
    with _lock:
        st = _load()
        st["published"] = None
        _save(st)
    return {"ok": True}


def _new_since_publish(st, today):
    """운행안을 게시한 뒤에 들어온 앱 신청(게시 때 명단에 없던 신청). 콘솔이 '다시 편성할지' 알 수 있게."""
    pub = st.get("published")
    if not pub:
        return []
    known = set(pub.get("application_ids") or []) | set(pub.get("walk_ids") or []) | set(pub.get("bus_ids") or [])
    known |= {r for t in pub["plan"].get("trips", []) for r in t.get("riders", [])}
    out = []
    for a in today:
        if a["id"] in known:
            continue
        try:
            shuttle = needs_shuttle(Application(**{k: v for k, v in a.items() if k in Application.__dataclass_fields__}))
        except Exception:
            shuttle = True
        out.append({"id": a["id"], "ready_time": a.get("ready_time"), "run": a.get("run"), "shuttle": shuttle})
    return out


def published():
    st = _load()
    _settle_noshows()
    st = _load()
    sd = service_date()
    today = [a for a in st["applications"] if a.get("service_date") in (None, sd)]   # 콘솔이 새 신청을 알아채는 표시
    return {"published": st.get("published"), "notifications": st.get("notifications", []),
            "boardings": st.get("boardings", {}), "cancellations": st.get("cancellations", []),
            "noshow_ids": [a["id"] for a in st["applications"] if a.get("noshow")], "clock": clock_info(st),
            "app_count": len(today), "app_last": today[-1]["id"] if today else None, "mode": console_mode(),
            "new_since_publish": _new_since_publish(st, today)}


# ---------------------------------------------------------------------------
# 내 신청 내역 · 정기 신청 · 기사 탑승 확인 · 셔틀 위치 · 안심 귀가 공유
# ---------------------------------------------------------------------------
WEEK_KO = "월화수목금토일"


def _live(st):
    lv = st.get("live") or {}
    st["live"] = lv
    for k in ("positions", "home", "shares", "auto_done", "boarded_by", "boarded_clock", "runs", "alighted"):
        lv.setdefault(k, {})
    return lv


def _user_or_401(st, token):
    u = accounts.user_of(st, token)
    if not u:
        raise AuthError("로그인이 필요해요")
    return u


def application_status_for(app_id: str, token: str = None):
    """화면용 신청 상태: 로그인한 사람의 신청은 본인만 봄."""
    _, err = _own_app(_load(), app_id, token)
    return err or application_status(app_id)


def cancel_quote_for(app_id: str, token: str = None):
    _, err = _own_app(_load(), app_id, token)
    return err or cancel_quote(app_id)


def _own_app(st, app_id, token):
    app = next((a for a in st["applications"] if a["id"] == app_id), None)
    if not app:
        return None, ({"error": "not_found"}, 404)
    u = accounts.user_of(st, token)
    if app.get("user_id") and (not u or u["id"] != app["user_id"]):
        return None, ({"error": "forbidden", "detail": "본인 신청만 볼 수 있어요"}, 403)
    return app, None


def _place_name(app, ref):
    p = app.get("place") or {}
    if p.get("name"):
        return p["name"]
    d = next((x for x in ref["destinations"] if x["id"] == app.get("destination_id")), None)
    return (d or {}).get("stop_name") or (d or {}).get("name") or ""


def my_applications(token: str):
    """로그인한 사람의 신청 내역(최근순): 오늘 밤 신청은 지금 상태, 지난 신청은 탑승·노쇼, 취소 기록 포함."""
    run_auto_recurring()
    _settle_noshows()
    st = _load()
    u = _user_or_401(st, token)
    ref, sd, lv = _ref(), service_date(), _live(st)
    out = []
    for a in st["applications"]:
        if a.get("user_id") != u["id"]:
            continue
        wp = next((w for w in ref["workplaces"] if w["id"] == a["workplace_id"]), {})
        item = {"id": a["id"], "service_date": a.get("service_date"), "run": a.get("run"), "ready_time": a["ready_time"],
                "from": (a.get("origin") or {}).get("name") or wp.get("name", ""), "to": _place_name(a, ref),
                "fare": a.get("fare_est"), "auto": bool(a.get("auto")), "boarded_at": st["boardings"].get(a["id"]),
                "home_at": lv["home"].get(a["id"]), "noshow": bool(a.get("noshow")), "today": a.get("service_date") == sd,
                "boarded_time": lv["boarded_clock"].get(a["id"]),
                "workplace_id": a["workplace_id"], "destination_id": a["destination_id"],
                "origin": a.get("origin"), "place": a.get("place")}
        if item["today"]:
            s = application_status(a["id"])
            item["status"] = s.get("status")
            if s.get("status") == "assigned":
                item.update(fare=s.get("fare"), board=s.get("board", {}).get("name"), board_time=s.get("board", {}).get("time"))
        else:
            item["status"] = "noshow" if a.get("noshow") else ("done" if item["boarded_at"] else "past")
        out.append(item)
    for c in st.get("cancellations", []):
        if c.get("user_id") == u["id"]:
            out.append({"id": c["application_id"], "service_date": c.get("service_date"), "run": c.get("run"),
                        "status": "cancelled", "fee": c.get("fee"), "pct": c.get("pct"), "at": c.get("at"),
                        "today": c.get("service_date") == sd})
    out.sort(key=lambda x: (x.get("service_date") or "", x["id"]), reverse=True)
    return {"items": out, "recurring": u.get("recurring"), "service_date": sd}


def set_recurring(body: dict, token: str):
    """정기 신청: {"days": [0..6](월=0), "ready_time", "workplace_id", "destination_id", "origin"?, "place"?, "option"?}
    {"off": true} 면 해제. 운행일마다 처음 접속이 있을 때 그날 요일이면 자동으로 신청합니다(마감 전, 하룻밤 1건)."""
    ref = _ref()
    with _lock:
        st = _load()
        u = _user_or_401(st, token)
        if u.get("kind") == "guest" and not body.get("off"):
            raise ValueError("정기 신청은 휴대폰 번호로 로그인한 뒤에 쓸 수 있어요")
        if body.get("off"):
            u.pop("recurring", None)
            _save(st)
            return {"recurring": None}
        days = sorted({int(d) for d in body.get("days") or [] if 0 <= int(d) <= 6})
        if not days:
            raise ValueError("요일을 하나 이상 골라 주세요")
        t = _check_hhmm(body.get("ready_time"))
        if not in_service_hours(ref, t):
            h = ref["service"].get("service_hours")
            raise ValueError(f"정기 신청은 {h[0]}~{h[1]} 퇴근 시각만 정할 수 있어요")
        if not any(w["id"] == body.get("workplace_id") for w in ref["workplaces"]):
            raise ValueError("출발 상가를 골라 주세요")
        if not any(d["id"] == body.get("destination_id") for d in ref["destinations"]):
            raise ValueError("목적지를 골라 주세요")
        rec = {"days": days, "ready_time": t, "workplace_id": body["workplace_id"], "destination_id": body["destination_id"],
               "origin": lastmile.parse_place(body.get("origin")), "place": lastmile.parse_place(body.get("place")),
               "option": body.get("option") or "shuttle_direct", "since": service_date()}
        u["recurring"] = rec
        _live(st)["auto_done"].pop(u["id"], None)
        _save(st)
    run_auto_recurring()
    return {"recurring": rec, "label": " ".join(WEEK_KO[d] for d in days) + f" {t} 퇴근"}


def run_auto_recurring():
    """오늘(운행일) 요일에 정기 신청이 있는 사람 중 아직 신청이 없는 사람을 자동 신청. 하루 한 번만 시도."""
    sd = service_date()
    wd = dt.date.fromisoformat(sd).weekday()
    st = _load()
    lv = _live(st)
    todo = [(uid, u["recurring"]) for uid, u in (st.get("users") or {}).items()
            if u.get("recurring") and wd in u["recurring"]["days"] and lv["auto_done"].get(uid) != sd]
    for uid, r in todo:
        body = {k: r.get(k) for k in ("ready_time", "workplace_id", "destination_id", "origin", "place", "option")}
        body.update(via="recurring", auto=True, max_wait_min=40)
        if not body.get("origin"):
            body.pop("origin")
        if not body.get("place"):
            body.pop("place")
        result = None
        try:
            apply(body, user_id=uid)
            result = "ok"
        except (ValueError, AuthError) as e:
            result = str(e)
        with _lock:
            st2 = _load()
            _live(st2)["auto_done"][uid] = sd
            st2.setdefault("notifications", []).append({"at": now_kst().isoformat(timespec="seconds"), "kind": "recurring",
                                                         "user_id": uid, "result": result})
            _save(st2)


# ----- 기사: 탑승 확인 · 위치 -----
def _share_groups(plan, st, ref):
    """운영자용: 미편성자를 택시 합승 묶음으로 (퇴근 ±20분·목적지 3km·최대 4명)."""
    pool = {a.id: a for a in _all_applications(pub_level(st))}
    un = sorted((pool[u["application_id"]] for u in plan["unassigned"] if u["application_id"] in pool), key=lambda a: T.to_min(a.ready_time))
    to = {a.id: (lastmile.parse_place(a.place) or {}).get("coord") or destination(ref, a.destination_id)["coord"] for a in un}
    used, groups = set(), []
    for a in un:
        if a.id in used:
            continue
        g = [a]
        for b in un:
            if len(g) >= SHARE_TAXI_MAX:
                break
            if b.id != a.id and b.id not in used and abs(T.diff(b.ready_time, a.ready_time)) <= SHARE_TAXI_TIME_MIN \
                    and lastmile.dist_m(to[a.id], to[b.id]) <= SHARE_TAXI_DEST_M:
                g.append(b)
        used |= {x.id for x in g}
        frm = (lastmile.parse_place(a.origin) or {}).get("coord") or workplace(ref, a.workplace_id)["coord"]
        d = lastmile.dist_m(frm, to[a.id]) * 1.4
        solo = fares.taxi_fare(d, d / lastmile.TAXI_M_PER_MIN, a.ready_time)
        n = len(g)
        total = int(round(solo * (1 + 0.15 * (n - 1)), -2)) if n > 1 else solo
        first = sorted(g, key=lambda x: x.id)[0]
        groups.append({"ids": [x.id for x in g], "worker": [x.id for x in g if x.source == "worker"], "people": n,
                       "time": max(x.ready_time for x in g), "meet": workplace(ref, first.workplace_id)["name"],
                       "to": (lastmile.parse_place(a.place) or {}).get("name") or destination(ref, a.destination_id)["name"],
                       "solo": solo, "each": int(round(total / n, -2))})
    return groups


def tonight():
    """운영 콘솔 '오늘 밤 진행판': 게시된 회차별 탑승 확인·셔틀 위치, 미편성 택시 합승 묶음, 연속 미편성자."""
    _settle_noshows()
    st = _load()
    ref = _ref()
    pub = st.get("published")
    apps = {a["id"]: a for a in st["applications"]}
    misses, today = st.get("misses") or {}, service_date()
    repeat = []
    for a in st["applications"]:
        n = _miss_count(misses, a.get("user_id"), today)
        if n and a.get("service_date") == today:
            repeat.append({"id": a["id"], "misses": n, "ready_time": a["ready_time"]})
    if not pub:
        return {"published": False, "now": clock_now(st), "repeat": repeat}
    trips = []
    lv = _live(st)
    for i, t in enumerate(pub["plan"]["trips"]):
        riders = t["riders"]
        trips.append({"i": i, "trip_id": t["trip_id"], "depart": t["depart"], "riders": len(riders),
                      "boarded": sum(1 for r in riders if st["boardings"].get(r)),
                      "noshow": sum(1 for r in riders if (apps.get(r) or {}).get("noshow")),
                      "app_riders": sum(1 for r in riders if r in apps),
                      "last": (t["stops"][-1]["name"] if t["stops"] else ""), "position": _live_position(st, t),
                      "vehicle_name": t.get("vehicle_name"), "run": lv["runs"].get(t["trip_id"]) or {},
                      "alight_done": sum(len(s.get("alight", [])) for k, s in enumerate(t["stops"]) if lv["alighted"].get(f"{t['trip_id']}#{k}")),
                      "alight_total": sum(len(s.get("alight", [])) for s in t["stops"]),
                      "stops": [{"name": s["name"].split(" (")[0], "time": s["time"], "board": len(s.get("board", [])),
                                 "boarded": sum(1 for r in s.get("board", []) if st["boardings"].get(r)),
                                 "noshow": sum(1 for r in s.get("board", []) if (apps.get(r) or {}).get("noshow")),
                                 "alight": len(s.get("alight", []))} for s in t["stops"]]})
    return {"published": True, "published_at": pub["published_at"], "plan_title": pub["plan"]["title"], "now": clock_now(st),
            "trips": trips, "groups": _share_groups(pub["plan"], st, ref), "repeat": repeat,
            "cost": pub["plan"]["total_cost"], "budget": ref["policy"]["daily_budget"],
            "checks": _plan_checks(pub["plan"], ref)}


def _plan_checks(plan, ref):
    """기획안 성과 지표 '제약 위반 0건': 정원·예산·최소 인원을 확정안에서 다시 셈."""
    pol = ref["policy"]
    cap = {v.get("name"): v.get("capacity") for v in ref["vehicles"]}
    over_cap = sum(1 for t in plan["trips"] if cap.get(t.get("vehicle_name")) and len(t["riders"]) > cap[t.get("vehicle_name")])
    under_min = sum(1 for t in plan["trips"] if len(t["riders"]) < pol.get("min_riders_per_run", 2))
    over_budget = 1 if plan["total_cost"] > pol["daily_budget"] else 0
    return {"capacity": over_cap, "min_riders": under_min, "budget": over_budget, "total": over_cap + under_min + over_budget}


def driver_trips():
    _settle_noshows()
    st = _load()
    pub = st.get("published")
    if not pub:
        return {"trips": [], "now": clock_now(st)}
    apps = {a["id"]: a for a in st["applications"]}
    users = st.get("users") or {}
    lv = _live(st)

    def who(aid):
        a = apps.get(aid) or {}
        nm = (users.get(a.get("user_id") or "") or {}).get("name") or ""
        return {"id": aid, "name": (nm[:1] + "*" * max(1, len(nm) - 1)) if nm else aid,
                "boarded_at": st["boardings"].get(aid), "noshow": bool(a.get("noshow"))}

    trips = []
    for t in pub["plan"]["trips"]:
        stops = []
        for k, s in enumerate(t["stops"]):
            off = [who(aid) for aid in s.get("alight", [])]
            stops.append({"i": k, "name": s["name"].split(" (")[0], "time": s["time"], "coord": s["coord"],
                          "riders": [who(aid) for aid in s.get("board", [])], "alight": len(off), "alight_riders": off,
                          "alighted_at": lv["alighted"].get(f"{t['trip_id']}#{k}")})
        trips.append({"trip_id": t["trip_id"], "vehicle_name": t["vehicle_name"], "stops": stops, "path": t["path"],
                      "position": lv["positions"].get(t["trip_id"]), "run": lv["runs"].get(t["trip_id"]) or {}})
    real = set(apps)
    trips.sort(key=lambda t: (not any(r["id"] in real for s in t["stops"] for r in s["riders"]), t["trip_id"]))
    return {"trips": trips, "now": clock_now(st), "published_at": pub["published_at"]}


QR_PREFIX = "JB1"


def _qr_sig(pub, app_id):
    key = (pub.get("qr_key") or f"{pub.get('service_date')}|{pub.get('published_at')}").encode()
    return hmac.new(key, app_id.encode(), hashlib.sha256).hexdigest()[:10]


def board_qr(pub, app_id):
    """QR 승차권 내용. 운행 확정 때 만든 열쇠로 서명해서, 다시 확정하면 예전 QR은 쓸 수 없음."""
    return f"{QR_PREFIX}.{app_id}.{_qr_sig(pub, app_id)}"


def _qr_app(pub, text):
    """QR 내용을 확인해 신청 번호를 돌려줌. 잘못된 QR이면 (None, 이유)."""
    parts = str(text or "").strip().split(".")
    if len(parts) != 3 or parts[0] != QR_PREFIX:
        return None, "집으로 승차권 QR이 아니에요"
    aid, sig = parts[1], parts[2]
    if not hmac.compare_digest(sig, _qr_sig(pub, aid)):
        return None, "오늘 운행의 승차권이 아니에요. 승객 화면을 새로 고쳐 달라고 해 주세요"
    return aid, None


def driver_board(body: dict):
    aid = body.get("application_id")
    with _lock:
        st = _load()
        pub = st.get("published")
        rider = None
        if body.get("qr") is not None:
            if not pub:
                return {"error": "not_found", "detail": "아직 확정된 운행이 없어요"}, 404
            aid, why = _qr_app(pub, body.get("qr"))
            if not aid:
                return {"error": "bad_qr", "detail": why}, 400
            trip = next((t for t in pub["plan"]["trips"] if any(aid in s.get("board", []) for s in t["stops"])), None)
            if not trip:
                return {"error": "not_found", "detail": "오늘 밤 운행 명단에 없는 승차권이에요"}, 404
            stop = next(s for s in trip["stops"] if aid in s.get("board", []))
            app = next((a for a in st["applications"] if a["id"] == aid), {}) or {}
            nm = ((st.get("users") or {}).get(app.get("user_id") or "") or {}).get("name") or ""
            rider = {"id": aid, "name": (nm[:1] + "*" * max(1, len(nm) - 1)) if nm else aid,
                     "trip_id": trip["trip_id"], "stop": stop["name"].split(" (")[0], "time": stop["time"],
                     "already": bool(st["boardings"].get(aid))}
            if body.get("trip_id") and str(body["trip_id"]) != str(trip["trip_id"]):
                return {"error": "other_trip", "detail": f"{trip['trip_id']}호 차량 승객이에요 ({stop['time']} {rider['stop']} 승차)",
                        "rider": rider}, 409
            if app.get("noshow"):
                return {"error": "noshow", "detail": "이미 노쇼로 기록된 승차권이에요", "rider": rider}, 409
        if not aid or not pub or not _find_in_plan(pub["plan"], aid):
            return {"error": "not_found", "detail": "오늘 밤 운행 명단에 없는 사람이에요"}, 404
        if body.get("undo"):
            st["boardings"].pop(aid, None)
        else:
            st["boardings"][aid] = now_kst().isoformat(timespec="seconds")
            _live(st)["boarded_by"][aid] = "driver"
            _live(st)["boarded_clock"][aid] = clock_now(st)
        _save(st)
    out = {"ok": True, "boarded_at": st["boardings"].get(aid)}
    if rider:
        out["rider"] = rider
    return out


def driver_position(body: dict):
    tid, c = body.get("trip_id"), body.get("coord")
    if not tid or not isinstance(c, (list, tuple)) or len(c) != 2:
        raise ValueError("trip_id 와 coord [위도, 경도]가 필요해요")
    lat, lng = float(c[0]), float(c[1])
    if not (33 <= lat <= 39 and 124 <= lng <= 132):
        raise ValueError("위치 값이 올바르지 않아요")
    with _lock:
        st = _load()
        pub = st.get("published")
        if not pub or not any(t["trip_id"] == tid for t in pub["plan"]["trips"]):
            return {"error": "not_found", "detail": "확정된 운행이 아니에요"}, 404
        _live(st)["positions"][tid] = {"coord": [lat, lng], "at": now_kst().isoformat(timespec="seconds")}
        _save(st)
    return {"ok": True}


def driver_run(body: dict):
    """기사 화면 '운행 시작'·'운행 끝' (undo 면 되돌림). 운영 시각으로 기록."""
    tid, action = body.get("trip_id"), body.get("action")
    if action not in ("start", "end", "undo"):
        raise ValueError("action 은 start·end·undo 중 하나예요")
    with _lock:
        st = _load()
        pub = st.get("published")
        if not pub or not any(t["trip_id"] == tid for t in pub["plan"]["trips"]):
            return {"error": "not_found", "detail": "확정된 운행이 아니에요"}, 404
        runs = _live(st)["runs"]
        r = runs.setdefault(tid, {})
        if action == "start":
            r["started"] = clock_now(st)
            r.pop("ended", None)
        elif action == "end":
            r.setdefault("started", clock_now(st))
            r["ended"] = clock_now(st)
        else:
            r.pop("ended", None) if r.get("ended") else r.pop("started", None)
        _save(st)
        return {"ok": True, "run": r}


def driver_alight(body: dict):
    """기사 화면 정류 지점별 '하차 완료' (undo 면 되돌림)."""
    tid, idx = body.get("trip_id"), body.get("stop")
    with _lock:
        st = _load()
        pub = st.get("published")
        trip = next((t for t in (pub or {}).get("plan", {}).get("trips", []) if t["trip_id"] == tid), None) if pub else None
        if not trip or not isinstance(idx, int) or not (0 <= idx < len(trip["stops"])):
            return {"error": "not_found", "detail": "확정된 운행의 정류 지점이 아니에요"}, 404
        al = _live(st)["alighted"]
        k = f"{tid}#{idx}"
        if body.get("undo"):
            al.pop(k, None)
        else:
            al[k] = clock_now(st)
        _save(st)
        return {"ok": True, "at": al.get(k)}


def _trip_estimate(trip, now):
    """기사 위치가 없을 때: 운행 시각표(운영 시각)로 경로 위 예상 위치."""
    stops, path = trip["stops"], trip["path"] or [s["coord"] for s in trip["stops"]]
    if not stops:
        return None
    nm = T.to_min(now)   # 운행일(06:00 시작) 기준: 아침·낮·저녁은 새벽 회차보다 앞

    def tmin(s):
        return T.to_min(s["time"])
    idx = [min(range(len(path)), key=lambda i: lastmile.dist_m(path[i], s["coord"])) for s in stops]
    if nm <= tmin(stops[0]):   # 저녁(전날) 시각이면 새벽 회차는 아직 출발 전
        return {"coord": stops[0]["coord"], "phase": "before", "next": stops[0]["name"].split(" (")[0]}
    for k in range(len(stops) - 1):
        a, b = tmin(stops[k]), tmin(stops[k + 1])
        if a <= nm <= b:
            f = (nm - a) / max(1, b - a)
            i0, i1 = idx[k], max(idx[k], idx[k + 1])
            i = i0 + int(round((i1 - i0) * f))
            return {"coord": path[min(i, len(path) - 1)], "phase": "moving", "next": stops[k + 1]["name"].split(" (")[0]}
    return {"coord": stops[-1]["coord"], "phase": "done", "next": None}


def _live_position(st, trip):
    lv = _live(st)
    run = lv["runs"].get(trip["trip_id"]) or {}
    if run.get("ended"):   # 기사가 '운행 끝'을 누름
        return {"coord": trip["stops"][-1]["coord"] if trip["stops"] else None, "phase": "done", "next": None, "source": "driver"}
    p = lv["positions"].get(trip["trip_id"])
    if p:
        age = (now_kst() - dt.datetime.fromisoformat(p["at"])).total_seconds()
        if age <= 120:
            e = _trip_estimate(trip, clock_now(st)) or {}
            return {"phase": e.get("phase"), "next": e.get("next"), "coord": p["coord"], "source": "gps", "age_sec": int(age)}
    e = _trip_estimate(trip, clock_now(st))
    if e and run.get("started") and e.get("phase") in ("before", "done"):   # 기사가 출발을 알렸으면 시각표와 달라도 '이동 중'
        e = {**e, "phase": "moving", "next": e.get("next") or (trip["stops"][-1]["name"].split(" (")[0] if trip["stops"] else None)}
    return {**e, "source": "plan"} if e else None


def live_status(app_id: str, token: str = None, share: bool = False):
    """신청 한 건의 실시간: 셔틀 위치, 승차·하차 예정, 탑승·집 도착 여부."""
    st = _load()
    app = next((a for a in st["applications"] if a["id"] == app_id), None)
    if not app:
        return {"error": "not_found"}, 404
    if not share:
        _, err = _own_app(st, app_id, token)
        if err:
            return err
    s = application_status(app_id)
    st = _load()
    lv = _live(st)
    out = {"status": s.get("status"), "now": clock_now(st), "boarded_at": st["boardings"].get(app_id),
           "boarded_time": lv["boarded_clock"].get(app_id) or (st["boardings"].get(app_id) or "")[11:16] or None,
           "home_at": lv["home"].get(app_id), "noshow": bool(app.get("noshow")), "run": app.get("run"),
           "to": _place_name(app, _ref())}
    if s.get("status") == "assigned":
        pub = st["published"]
        trip = _find_in_plan(pub["plan"], app_id)
        out.update(board=s["board"], drop=s.get("drop"), timeline=s["timeline"], vehicle=s["trip"]["vehicle_name"],
                   plate=s["trip"]["plate"], shuttle=_live_position(st, trip))
        b = s["board"]
        out["board_left_min"] = T.diff(b["time"], out["now"])
    if share:   # 가족 공유 지도: 출발 위치 → 승차 지점 걷는 길, 승차 뒤 셔틀 동선
        ref = _ref()
        wp = workplace(ref, app["workplace_id"])
        out["origin"] = lastmile.parse_place(app.get("origin")) or {"name": wp["name"], "coord": wp["coord"]}
        w = s.get("walk") or {}
        out["walk_path"] = w.get("path")
        if not out.get("board") and w.get("to_coord"):
            out["board_est"] = {"name": w.get("to"), "coord": w["to_coord"]}
        out["route"] = _share_route(s, app)
    return out


def _share_route(s, app, keep=200):
    """승차 지점에서 하차 지점까지의 셔틀 동선. 확정 뒤엔 실제 운행 경로에서 잘라 내고, 전엔 신청 때 안내한 예상 동선."""
    path = None
    trip_path = (s.get("trip") or {}).get("path") or []
    b, d = s.get("board") or {}, s.get("drop") or {}
    if s.get("status") == "assigned" and len(trip_path) > 1 and b.get("coord"):
        near = lambda c: min(range(len(trip_path)), key=lambda i: lastmile.dist_m(trip_path[i], c))
        i = near(b["coord"])
        j = near(d["coord"]) if d.get("coord") else len(trip_path) - 1
        path = trip_path[i:j + 1] if j > i else trip_path[i:]
    if not path or len(path) < 2:
        path = app.get("ride_path")
    if not path or len(path) < 2:
        return None
    if len(path) > keep:
        step = (len(path) - 1) / (keep - 1)
        path = [path[round(k * step)] for k in range(keep)]
    return path


def mark_home(app_id: str, token: str):
    with _lock:
        st = _load()
        app, err = _own_app(st, app_id, token)
        if err:
            return err
        _live(st)["home"][app_id] = clock_now(st)
        _save(st)
    return {"ok": True, "home_at": clock_now(st)}


def make_share(app_id: str, token: str):
    import secrets as _s
    with _lock:
        st = _load()
        app, err = _own_app(st, app_id, token)
        if err:
            return err
        lv = _live(st)
        tok = next((k for k, v in lv["shares"].items() if v == app_id), None) or _s.token_urlsafe(9)
        lv["shares"][tok] = app_id
        _save(st)
    u = (st.get("users") or {}).get(app.get("user_id") or "") or {}
    return {"token": tok, "path": f"/worker/share.html#{tok}", "name": u.get("name") or ""}


def shared_status(tok: str):
    st = _load()
    aid = _live(st)["shares"].get(tok)
    if not aid:
        return {"error": "not_found", "detail": "공유가 끝났거나 없는 링크예요"}, 404
    app = next((a for a in st["applications"] if a["id"] == aid), None)
    if not app:
        return {"error": "not_found", "detail": "공유가 끝났거나 없는 링크예요"}, 404
    r = live_status(aid, share=True)
    if isinstance(r, tuple):
        return r
    u = (st.get("users") or {}).get(app.get("user_id") or "") or {}
    nm = u.get("name") or ""
    r["name"] = nm
    r.pop("timeline", None)
    return r


# ---------------------------------------------------------------------------
# 웹 푸시 알림: 운행 확정·미편성(게시 때), 출발 10분 전
# ---------------------------------------------------------------------------
PUSH_URL = "/worker/#ride"
REMIND_MIN = 10


def _push_gone(endpoint: str):
    with _lock:
        st = _load()
        push.remove(st, endpoint)
        _save(st)


def push_key():
    if not push.AVAILABLE:
        return {"enabled": False}
    with _lock:
        st = _load()
        had = bool(push.box(st).get("private"))
        key = push.public_key(st)
        if not had:
            _save(st)
    return {"enabled": True, "key": key}


def push_subscribe(body: dict, token: str):
    sub = (body or {}).get("subscription")
    if not push.valid_subscription(sub):
        raise ValueError("알림 구독 정보가 올바르지 않아요")
    with _lock:
        st = _load()
        u = _user_or_401(st, token)
        push.add(st, u["id"], sub)
        _save(st)
    if (body or {}).get("hello"):
        push.send_many(st, [(u["id"], {"title": "집으로 알림이 켜졌어요", "body": "탑승이 확정되면 여기로 알려 드릴게요.",
                                      "url": PUSH_URL, "tag": "hello"})], _push_gone)
    return {"ok": True}


def push_unsubscribe(body: dict, token: str = None):
    with _lock:
        st = _load()
        push.remove(st, str((body or {}).get("endpoint") or ""))
        _save(st)
    return {"ok": True}


def _board_stops(pub):
    """게시된 운행안에서 신청 번호 → (승차 시각, 승차 정류장 이름)."""
    return {aid: (s["time"], s["name"].split(" (")[0]) for t in pub["plan"]["trips"] for s in t["stops"] for aid in s.get("board", [])}


def _publish_messages(st):
    pub = st["published"]
    boards = _board_stops(pub)
    listed = set(pub["application_ids"]) | set(pub.get("walk_ids") or []) | set(pub.get("bus_ids") or [])
    out = []
    for a in st["applications"]:
        uid = a.get("user_id")
        if not uid or a["id"] not in listed:
            continue
        if a["id"] in boards:
            t, name = boards[a["id"]]
            out.append((uid, {"title": f"탑승 확정 · {t} 승차", "url": PUSH_URL, "tag": "ride-" + a["id"],
                              "body": f"{name} 정류장에서 {t}에 타세요. 내리는 정류소와 요금은 앱에서 확인하세요."}))
        elif a["id"] in (pub.get("walk_ids") or []):
            out.append((uid, {"title": "셔틀 신청이 취소됐어요 · 걸어가는 게 빨라요", "url": PUSH_URL, "tag": "ride-" + a["id"],
                              "body": "걸어가는 게 셔틀보다 빠르거나 비슷해서 이번 셔틀에서 뺐어요. 걷는 길을 앱에서 안내해 드려요. 수수료는 없어요."}))
        elif a["id"] in (pub.get("bus_ids") or []):
            out.append((uid, {"title": "셔틀 신청이 취소됐어요 · 심야버스로 가세요", "url": PUSH_URL, "tag": "ride-" + a["id"],
                              "body": "심야버스로 충분히 갈 수 있어서 이번 셔틀에서 뺐어요. 탈 버스를 앱에서 안내해 드려요. 수수료는 없어요."}))
        else:
            un = next((u for u in pub["plan"].get("unassigned", []) if u.get("application_id") == a["id"]), {})
            why = str(un.get("reason") or "").rstrip(".")
            out.append((uid, {"title": "셔틀이 편성되지 않아 신청이 취소됐어요", "url": PUSH_URL, "tag": "ride-" + a["id"],
                              "body": (f"사유: {why}. " if why else "") + "대신 갈 수 있는 심야버스·택시 합승을 앱에서 안내해 드려요. 수수료는 없어요."}))
    return out


def _apply_message(rec):
    run, dl = rec.get("run"), rec.get("apply_deadline")
    return {"title": f"셔틀 신청이 접수됐어요{f' · {run} 출발 회차' if run else ''}", "url": PUSH_URL, "tag": "ride-" + rec["id"],
            "body": (f"{dl} 신청 마감 때 " if dl else "마감 때 ") + "탑승 확정 여부를 알려 드려요. 확정 전에는 언제 취소해도 무료예요."}


def push_tick():
    """출발 10분 전 알림. 서버가 30초마다 부름(start_ticker)."""
    if not push.AVAILABLE:
        return 0
    with _lock:
        st = _load()
        pub = st.get("published")
        if not pub or not push.box(st)["subs"]:
            return 0
        now, sd = clock_now(st), pub.get("service_date") or service_date()
        sent = push.box(st)["sent"]
        apps = {a["id"]: a for a in st["applications"]}
        msgs = []
        for aid, (t, name) in _board_stops(pub).items():
            a = apps.get(aid)
            key = f"{sd}:{aid}:{t}"
            if not a or not a.get("user_id") or aid in st["boardings"] or key in sent:
                continue
            left = T.diff(t, now)
            if 0 <= left <= REMIND_MIN:
                sent[key] = 1
                msgs.append((a["user_id"], {"title": f"{left}분 뒤 셔틀이 출발해요" if left else "셔틀이 지금 출발해요",
                                            "body": f"{t} {name} 정류장. 타실 때 앱에서 탑승 확인을 눌러 주세요.",
                                            "url": PUSH_URL, "tag": "ride-" + aid}))
        if not msgs:
            return 0
        for k in [k for k in sent if not k.startswith(sd + ":")]:
            del sent[k]
        n = push.send_many(st, msgs, _push_gone)
        _save(st)
    return n


_ticker = None


def start_ticker(every_sec: int = 30):
    global _ticker
    if _ticker or not push.AVAILABLE:
        return

    def run():
        import time
        while True:
            time.sleep(every_sec)
            try:
                push_tick()
            except Exception:  # noqa: 알림 실패가 서버를 멈추지 않게
                pass
    _ticker = threading.Thread(target=run, daemon=True)
    _ticker.start()


# ---------------------------------------------------------------------------
# 수요 근거: 서울 전역 심야 승차 모형 결과(tools/forecast/fit_city_model.py → data/forecast/demand_model.json)
# 편성 기준(보통 58건 = 모형 예측 승차 × 4.25%)과 함께, 운영 콘솔 분석 탭에서 검증 결과·오늘 밤 예상·거점 순위를 보여 줌.
# ---------------------------------------------------------------------------
_DM_PATH = os.path.join(ROOT, "data", "forecast", "demand_model.json")
_dm_cache = {}


def demand_model():
    if not os.path.exists(_DM_PATH):
        return {"available": False}
    mt = os.path.getmtime(_DM_PATH)
    if _dm_cache.get("mt") != mt:
        with open(_DM_PATH, encoding="utf-8") as f:
            _dm_cache.update(mt=mt, data=json.load(f))
    m = _dm_cache["data"]
    out = {k: v for k, v in m.items() if k != "daily"}
    out["available"] = True
    sd = service_date()
    night = dt.date.fromisoformat(sd) + dt.timedelta(days=1)   # 01~03시는 운행일 다음 달력 날짜 새벽
    lv = m["levels"]["model_boardings"]
    base = _ref()["synthetic_base"]["total"]

    def one(d):
        mu = m["daily"].get(d.isoformat())
        if mu is None:
            return None
        level = min(lv, key=lambda k: abs(lv[k] - mu))
        return {"date": d.isoformat(), "weekday": WEEK[d.weekday()], "boardings": mu,
                "vs_normal_pct": round((mu / lv["normal"] - 1) * 100), "level": level,
                "requests": round(base * mu / lv["normal"])}
    out["tonight"] = one(night)
    out["week"] = [x for x in (one(night + dt.timedelta(days=i)) for i in range(7)) if x]
    out["plan_base"] = base
    return out
