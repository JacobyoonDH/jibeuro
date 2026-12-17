"""도로를 따라가는 경로·시간 (카카오). 키가 없거나 호출이 실패하면 None → 호출한 쪽이 직선 근사로 대체.

  KAKAO_REST_KEY : 카카오 디벨로퍼스 앱의 REST API 키 (Render Environment). 저장소에 올리지 마세요.
  자동차: 카카오모빌리티 길찾기  GET https://apis-navi.kakaomobility.com/v1/directions  (경유지 최대 5곳)
  도보  : 카카오맵 도보 경로 조회 GET https://dapi.kakao.com/v2/routing/walk
          (앱 > 제품 설정 > 카카오맵 '사용 설정'이 켜져 있어야 함)
결과는 좌표를 반올림한 키로 메모리와 data/cache/routes.json 에 저장해 다시 부르지 않습니다(무료 사용량 절약).
"""
import json
import os
import threading
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_PATH = os.environ.get("JIBEURO_ROUTE_CACHE", os.path.join(ROOT, "data", "cache", "routes.json"))
CAR_API = "https://apis-navi.kakaomobility.com/v1/directions"
WALK_API = "https://dapi.kakao.com/v2/routing/walk"
TIMEOUT = float(os.environ.get("JIBEURO_ROUTE_TIMEOUT", "4"))

_lock = threading.Lock()
_cache = None
_local = threading.local()      # offline(): 이 스레드에서는 길찾기를 부르지 않음(대량 판정용)
_fail = {"car": 0, "walk": 0}   # 연속 실패가 많으면 이번 실행에선 그만 부름
last_error = {}


def key():
    return os.environ.get("KAKAO_REST_KEY", "").strip()


def available():
    return bool(key()) and not getattr(_local, "off", False)


class offline:
    """with routing.offline(): 안에서는 카카오 길찾기 대신 직선 근사만 씀 (가상 신청 수십 건 판정 등)."""
    def __enter__(self):
        self.prev = getattr(_local, "off", False)
        _local.off = True

    def __exit__(self, *a):
        _local.off = self.prev


def _load():
    global _cache
    if _cache is None:
        try:
            with open(CACHE_PATH, encoding="utf-8") as f:
                _cache = json.load(f)
        except (OSError, ValueError):
            _cache = {}
    return _cache


def _save():
    try:
        os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
        tmp = CACHE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_cache, f, separators=(",", ":"))
        os.replace(tmp, CACHE_PATH)
    except OSError:
        pass


def _ck(kind, pts):
    return kind + ":" + "|".join(f"{p[0]:.5f},{p[1]:.5f}" for p in pts)


def _get(url, params):
    req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params), headers={"Authorization": "KakaoAK " + key()})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.load(r)


def _xy(p):
    return f"{p[1]:.6f},{p[0]:.6f}"   # 카카오는 경도,위도


def _parse_car(data):
    r = (data.get("routes") or [{}])[0]
    if r.get("result_code", 0) != 0:
        raise RuntimeError(f"car result_code={r.get('result_code')} {r.get('result_msg', '')}")
    path = []
    for s in r.get("sections", []):
        for road in s.get("roads", []):
            v = road.get("vertexes", [])
            path += [[round(v[i + 1], 6), round(v[i], 6)] for i in range(0, len(v) - 1, 2)]
    sm = r.get("summary", {})
    return {"path": path, "sec": int(sm.get("duration", 0)), "m": int(sm.get("distance", 0))}


def _points(o, out):
    if isinstance(o, dict):
        for k, v in o.items():
            if k == "points" and isinstance(v, list):
                out += [[round(p[1], 6), round(p[0], 6)] for p in v if isinstance(p, (list, tuple)) and len(p) >= 2]
            else:
                _points(v, out)
    elif isinstance(o, list):
        for v in o:
            _points(v, out)


def _parse_walk(data):
    st = data.get("status")
    if st and st not in ("OK", "SAME_POINT"):
        raise RuntimeError(f"walk status={st}")
    if st == "SAME_POINT":
        return {"path": [], "sec": 0, "m": 0}
    route = data.get("route") or (data.get("routes") or [{}])[0]
    props = route.get("properties") or route.get("summary") or {}
    path = []
    _points(route, path)
    return {"path": path, "sec": int(props.get("totalTime") or props.get("duration") or 0),
            "m": int(props.get("totalDistance") or props.get("distance") or 0)}


def route(kind, pts):
    """kind 'car' | 'walk', pts [[lat,lng], ...] (car 는 중간 지점을 경유지로). → {path, sec, m} 또는 None."""
    pts = [p for i, p in enumerate(pts) if i == 0 or p != pts[i - 1]]
    if len(pts) < 2 or not available() or _fail[kind] >= 5:
        return None
    ck = _ck(kind, pts)
    with _lock:
        hit = _load().get(ck)
    if hit:
        return hit
    try:
        if kind == "car":
            params = {"origin": _xy(pts[0]), "destination": _xy(pts[-1]), "priority": "RECOMMEND"}
            if len(pts) > 2:
                params["waypoints"] = "|".join(_xy(p) for p in pts[1:-1][:5])
            res = _parse_car(_get(CAR_API, params))
        else:
            a, b = pts[0], pts[-1]
            res = _parse_walk(_get(WALK_API, {"start_x": f"{a[1]:.6f}", "start_y": f"{a[0]:.6f}",
                                             "end_x": f"{b[1]:.6f}", "end_y": f"{b[0]:.6f}"}))
        if len(res["path"]) < 2 and res["m"] > 0:
            raise RuntimeError("경로 좌표 없음")
        _fail[kind] = 0
    except (urllib.error.URLError, OSError, ValueError, KeyError, RuntimeError, IndexError, TypeError) as e:
        _fail[kind] += 1
        code = getattr(e, "code", "")
        last_error[kind] = f"{type(e).__name__} {code}".strip()
        return None
    with _lock:
        _load()[ck] = res
        if len(_cache) > 5000:
            _cache.clear()
        _save()
    return res


def search_place(q, near=None):
    """카카오 키워드 장소 검색 → {'name','coord','addr'} 또는 None (키 없거나 실패하면 None)."""
    if not available() or not (q or "").strip():
        return None
    params = {"query": q.strip()[:40], "size": 1}
    if near:
        params.update({"x": f"{near[1]:.6f}", "y": f"{near[0]:.6f}", "sort": "accuracy"})
    try:
        docs = _get("https://dapi.kakao.com/v2/local/search/keyword.json", params).get("documents") or []
    except Exception:  # noqa: 검색 실패는 '모름'으로
        return None
    if not docs:
        return None
    d = docs[0]
    return {"name": d.get("place_name") or q, "coord": [float(d["y"]), float(d["x"])],
            "addr": d.get("road_address_name") or d.get("address_name") or ""}


def status():
    return {"key": available(), "cached": len(_load()), "errors": dict(last_error)}
