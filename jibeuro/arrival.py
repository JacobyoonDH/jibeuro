"""당일 버스 도착 정보 (서울 버스정보시스템, OA-1091) — 심야버스가 실제로 몇 분 뒤에 오는지로 대기를 고칩니다.

  키: 환경변수 DATA_GO_KR_KEY (Render Environment). 없으면 꺼져 있고 시각표만 씁니다.
  호출: getArrInfoByRouteAll (노선 하나의 모든 정류소 도착 정보를 한 번에). 노선별로 CACHE_SEC 동안 기억.
  쓰는 조건: 운영 시각이 실제 시각일 때만(리허설용으로 시각을 맞춘 동안은 쓰지 않음), 지금부터 LOOKAHEAD_MIN 분 안에 탈 버스만.
  못 쓰는 경우(운행 종료, 출발 대기, 응답 실패, 낮 시간)에는 None 을 돌려주고 부르는 쪽이 시각표로 계산합니다.
응답의 traTime1·traTime2 는 초 단위(2026-12-02 실호출 확인, docs/api_samples/oa-1091.md).
"""
import csv
import datetime as dt
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from urllib.parse import unquote, urlencode
from urllib.request import urlopen
from xml.etree import ElementTree

from . import timeutil as T
from .reference import ROOT

API = "http://ws.bus.go.kr/api/rest/arrive/getArrInfoByRouteAll"
CACHE_SEC = 40
TIMEOUT_SEC = 6   # 해외 서버에서 한 노선 응답이 2~4초 걸림(Actions 확인 12-16)
LOOKAHEAD_MIN = 90
KST = dt.timezone(dt.timedelta(hours=9))

# 실제 시각을 써도 되는지: service 가 운영 시각을 맞춘 동안은 False 를 돌려주는 함수로 바꿔 끼움
real_clock = lambda: True  # noqa: E731
_cache = {}          # 노선 → (받은 때 time.time(), {ars: [도착까지 초, ...]} 또는 None)
_lock = threading.Lock()
_stat = {"calls": 0, "ok": 0, "fail": 0, "last_error": "", "last_ok_at": ""}


def key() -> str:
    return os.environ.get("DATA_GO_KR_KEY", "").strip()


def enabled() -> bool:
    return bool(key()) and os.environ.get("JIBEURO_ARRIVAL", "1") != "0"


@lru_cache(maxsize=1)
def route_ids():
    out = {}
    path = os.path.join(ROOT, "data", "raw", "route_stops.csv")
    if os.path.exists(path):
        with open(path, encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                out.setdefault(r["노선명"], r["ROUTE_ID"])
    from . import nightbus
    for fr in nightbus._firefly():   # 반딧불이버스
        if fr.get("route_id"):
            out.setdefault(fr["name"], fr["route_id"])
    return out


def parse(raw: bytes):
    """응답 XML → {ars: [초, ...]} (곧 올 버스 1~2대). 오류 응답이면 ValueError."""
    root = ElementTree.fromstring(raw)
    code = root.findtext(".//headerCd")
    if code not in ("0", "4"):   # 4 = 결과 없음
        raise ValueError(f"headerCd={code} {root.findtext('.//headerMsg') or ''}".strip())
    out = {}
    for it in root.findall(".//itemList"):
        ars = (it.findtext("arsId") or "").strip().zfill(5)
        secs = []
        for n in ("1", "2"):
            try:
                v = int(float(it.findtext("traTime" + n) or 0))
            except ValueError:
                v = 0
            msg = it.findtext("arrmsg" + n) or ""
            veh = (it.findtext("vehId" + n) or "0").strip()
            # 운행하지 않는 시간에도 남은 값이 올 수 있어, 실제 차량이 잡힌 도착 예정만 씀
            if v > 0 and veh not in ("", "0") and "운행종료" not in msg and "출발대기" not in msg:
                secs.append(v)
        out[ars] = sorted(secs)
    return out


def _fetch(route: str):
    rid = route_ids().get(route)
    if not rid:
        return None
    _stat["calls"] += 1
    try:
        with urlopen(f"{API}?{urlencode({'serviceKey': unquote(key()), 'busRouteId': rid})}", timeout=TIMEOUT_SEC) as r:
            data = parse(r.read())
        _stat["ok"] += 1
        _stat["last_ok_at"] = dt.datetime.now(KST).strftime("%H:%M:%S")
        return data
    except Exception as e:  # noqa: 키 오류·시간 초과·형식 오류 모두 시각표로 넘어감. 주소(키)는 남기지 않음
        _stat["fail"] += 1
        _stat["last_error"] = str(e) if isinstance(e, ValueError) else type(e).__name__
        return None


def route_arrivals(route: str):
    now = time.time()
    with _lock:
        hit = _cache.get(route)
        if hit and now - hit[0] < CACHE_SEC:
            return hit
    data = _fetch(route)
    with _lock:
        _cache[route] = (now, data)
        return _cache[route]


def prefetch(route_names, after: str = None):
    """여러 노선을 한꺼번에 받아 둠(귀가 진단 한 번에 가까운 노선 몇 개). 지금부터 LOOKAHEAD_MIN 분 안에 탈 때만."""
    if not enabled() or not real_clock():
        return
    if after and not 0 <= T.diff(after, dt.datetime.now(KST).strftime("%H:%M")) <= LOOKAHEAD_MIN:
        return   # 낮에 새벽 경로를 찾는 경우처럼 쓰지 않을 조회는 하지 않음(응답 지연 방지)
    todo = [r for r in set(route_names) if r in route_ids()]
    if todo:
        with ThreadPoolExecutor(max_workers=min(12, len(todo))) as ex:
            list(ex.map(route_arrivals, todo))


def next_after(route: str, ars: str, after: str, now: dt.datetime = None):
    """정류소 ars 에 after(HH:MM) 이후 처음 오는 route 버스의 실제 도착 예정 시각. 쓸 수 없으면 None."""
    if not enabled() or not real_clock():
        return None
    now = now or dt.datetime.now(KST)
    now_hm = now.strftime("%H:%M")
    ahead = T.diff(after, now_hm)
    if not 0 <= ahead <= LOOKAHEAD_MIN:
        return None
    got_at, data = route_arrivals(route)
    secs = (data or {}).get(str(ars).zfill(5))
    if not secs:
        return None
    age = time.time() - got_at
    for s in secs:
        left = (s - age) / 60 + now.second / 60      # 지금 시각(분 단위로 자른 값)부터 남은 분
        if left >= ahead:
            return T.add(now_hm, int(left))
    return None


def check():
    """운영 콘솔 '버스 도착 정보 확인': 동대문을 지나는 심야버스 한 노선을 실제로 불러 봄."""
    if not key():
        return {"ok": False, "detail": "DATA_GO_KR_KEY 가 서버에 없어요. 시각표로만 계산해요."}
    route = next((r for r in ("N62", "N26", "N30", "N13") if r in route_ids()), None)
    t0 = time.time()
    with _lock:
        _cache.pop(route, None)
    _, data = route_arrivals(route)
    if data is None:
        return {"ok": False, "detail": f"응답을 받지 못했어요 ({_stat['last_error'] or '원인 미상'}). 시각표로 계산해요."}
    running = sum(1 for v in data.values() if v)
    return {"ok": True, "route": route, "stops": len(data), "running_stops": running, "seconds": round(time.time() - t0, 1),
            "detail": (f"{route} 정류소 {len(data)}곳 가운데 {running}곳에 도착 예정 버스가 있어요." if running
                       else f"{route} 응답은 정상이에요. 지금은 운행 시간이 아니라 도착 예정 버스가 없어요(심야에 자동으로 반영돼요)."),
            "real_clock": bool(real_clock())}


def status():
    return {"enabled": enabled(), **_stat}
