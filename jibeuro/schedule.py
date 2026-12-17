"""운행 시각 계산: 버스 시각표(첫차·막차·배차간격 또는 시각 목록)와 셔틀 후보 회차.

버스 시각표 형식 (reference.json `bus_timetables`):
  "N30": {"kind": "night", "label": "심야버스 N30", "first": "23:52", "last": "03:02", "headway_min": 38}
  "N16": {"kind": "night", "times": ["23:40", "00:15", ...]}      # 시각 목록이 있으면 그것을 씀
실연계: OA-15334(정류소별 첫·막차) + OA-21217(구간 운행시간)로 first/last/headway 를,
운행 당일은 OA-1091(실시간 도착)로 times 를 채우면 됩니다.
"""
from . import timeutil as T
from functools import lru_cache

from .reference import destination


def bus_times(ref: dict, route: str):
    tt = ref.get("bus_timetables", {}).get(route)
    if not tt:
        return []
    if tt.get("times"):
        return sorted(tt["times"], key=T.to_min)
    # 달력 시각으로 first~last 를 만들고(자정 넘김 허용), 운행일 순서로 정렬
    first, last, h = T.raw_min(tt["first"]), T.raw_min(tt["last"]), int(tt["headway_min"])
    if last < first:
        last += 24 * 60
    ms = list(range(first, last + 1, h))
    if ms and ms[-1] != last:
        ms.append(last)   # 배차간격으로 나누어떨어지지 않아도 막차 시각은 꼭 넣음 (예: N26 막차 02:32)
    return sorted((T.from_min(m) for m in ms), key=T.to_min)


def route_label(ref: dict, route: str) -> str:
    tt = ref.get("bus_timetables", {}).get(route, {})
    return tt.get("label") or (f"심야버스 {route}" if route and route.startswith("N") else route)


def next_bus(ref: dict, route: str, after: str):
    """after 이후 가장 빠른 버스 시각 (같은 운행일 안). 없으면 None (막차 이후)."""
    a = T.to_min(after)
    return next((t for t in bus_times(ref, route) if T.to_min(t) >= a), None)


def dest_routes(dest: dict):
    return dest.get("routes") or [dest["route"]]


def ride_min(dest: dict, route: str, board_time: str) -> int:
    """버스 탑승 시간(분). 실측(ride_min_by_hour)이 있으면 그 노선·탑승 시각대 값, 없으면 bus_ride_min."""
    by = (dest.get("ride_min_by_hour") or {}).get(route) or {}
    h = int(board_time[:2]) % 24
    if h in by:
        return by[h]
    if by:  # 그 시각대 값이 없으면 가장 가까운 시각대
        return by[min(by, key=lambda x: min(abs(x - h), 24 - abs(x - h)))]
    return dest["bus_ride_min"]


def board_walk_min(ref: dict, dest: dict) -> int:
    """환승 정류장에서 이 목적지 버스를 타는 정류소까지 도보(분). 같은 정류소면 0.
    (예: N26 은 동대문역사문화공원 02173 이 아니라 동대문역.흥인지문 01023 에서 탐 → mapping.json board_ars)"""
    bc = dest.get("board_coord")
    if not bc or bc == ref["hub"]["coord"]:
        return 0
    return _walk_min(ref["hub"]["coord"], bc)


def next_bus_any(ref: dict, dest: dict, after: str):
    """환승 정류장 도착 시각(after) 기준, 목적지로 가는 노선 중 가장 빨리 탈 수 있는 (노선, 시각). 없으면 (None, None).
    타는 정류소가 따로 있으면 그곳까지 걷는 시간을 더해 찾습니다."""
    best = None
    after = T.add(after, board_walk_min(ref, dest))
    for r in dest_routes(dest):
        t = next_bus(ref, r, after)
        if t and (best is None or T.to_min(t) < T.to_min(best[1])):
            best = (r, t)
    return best or (None, None)


def first_bus_info(ref: dict, dest: dict):
    """다음 운행일 첫차 (노선, 시각) — 막차가 끊긴 뒤 안내용."""
    cands = [(r, bus_times(ref, r)[0]) for r in dest_routes(dest) if bus_times(ref, r)]
    return min(cands, key=lambda x: T.to_min(x[1])) if cands else (None, None)


def shuttle_runs(ref: dict):
    """셔틀 후보 출발 시각. service.shuttle.hours(운행 가능 시간, null=하루 종일) 안에서 run_step_min 간격."""
    sv = ref["service"]
    sh = sv.get("shuttle", {})
    if ref.get("candidate_runs"):
        return sorted(ref["candidate_runs"], key=T.to_min)
    hours = sh.get("hours")
    if not hours and sv.get("service_hours"):
        # 신청 가능 퇴근 시각 범위 + (최대 대기·순환 여유) 까지 회차를 둠
        a, b = sv["service_hours"]
        hours = [T.add(a, -10), T.add(b, int(sh.get("extra_after_min", 40)))]
    return T.grid(hours, int(sh.get("run_step_min", 10)))


def in_service_hours(ref: dict, hhmm: str) -> bool:
    return T.in_window(hhmm, ref["service"].get("service_hours"))


# ---------------------------------------------------------------------------
# 지하철 막차 (OA-15492) — "가까운 역 막차가 지났는지" 진단 표시용
# ---------------------------------------------------------------------------
import csv as _csv
import math as _math
import os as _os

_SUBWAY_CSV = _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "data", "raw", "subway_firstlast.csv")
_ALIAS = {"station": ["역명", "전철역명", "STATION_NM", "역사명"], "line": ["호선", "LINE_NUM", "호선명"],
          "direction": ["방향", "상하행", "INOUT_TAG", "행선지", "상하행구분"], "first": ["첫차", "첫차시간", "FIRST_TIME"],
          "last": ["막차", "막차시간", "LAST_TIME"], "last_to": ["막차도착역명"], "day": ["요일", "요일구분", "WEEK_TAG"]}


def _pick(row, key):
    return next((row[n] for n in _ALIAS[key] if n in row and row[n] not in (None, "")), "")


def _hhmm(v):
    v = str(v).strip().replace(":", "")[:4].zfill(4)
    return f"{int(v[:2]) % 24:02d}:{v[2:]}" if v.isdigit() else None  # 원본의 24:51 → 00:51


def _from_file(name):
    if not _os.path.exists(_SUBWAY_CSV):
        return None
    out = []
    with open(_SUBWAY_CSV, encoding="utf-8-sig") as f:
        for r in _csv.DictReader(f):
            st = _pick(r, "station").replace("역", "")
            if st != name.replace("역", ""):
                continue
            day = _pick(r, "day")
            if day and not any(k in day for k in ("평일", "1", "WEEKDAY")):
                continue
            first, last = _hhmm(_pick(r, "first")), _hhmm(_pick(r, "last"))
            if last:
                to = _pick(r, "last_to")  # OA-15492 는 방향을 1/2 로만 주므로 막차 종착역으로 'OO행' 표시
                direction = f"{to}행" if to else _pick(r, "direction")
                out.append({"line": _pick(r, "line").lstrip("0"), "direction": direction, "first": first, "last": last})
    return out or None


def _walk_min(a, b):
    dy = (a[0] - b[0]) * 111000
    dx = (a[1] - b[1]) * 88000
    return max(1, _math.ceil(_math.hypot(dx, dy) * 1.3 / 75))  # 직선거리 × 1.3, 분당 75m


def subway_status(ref: dict, origin_coord, ready_time: str) -> dict:
    """가장 가까운 역의 방향별 막차를 퇴근 시각 + 도보로 탈 수 있는지. 데이터 없으면 {}."""
    ss = (ref.get("subway_stations") or {}).get("stations") or []
    if not ss:
        return {}
    st = min(ss, key=lambda s: _walk_min(origin_coord, s["coord"]))
    walk = _walk_min(origin_coord, st["coord"])
    trains = _from_file(st["name"])
    source = "OA-15492 (data/raw/subway_firstlast.csv)" if trains else "예시값 (확인 필요)"
    trains = trains or st.get("trains", [])
    at = T.to_min(T.add(ready_time, walk))
    rows = [{**t, "catchable": T.to_min(t["last"]) >= at} for t in trains]
    can = [t for t in rows if t["catchable"]]
    firsts = [t["first"] for t in rows if t.get("first")]
    msg = (f"{st['name']}(도보 {walk}분) 막차가 모두 끊긴 시각이에요" + (f" · 첫차 {min(firsts, key=T.to_min)}" if firsts else "")
           if not can else f"{st['name']}(도보 {walk}분)에서 아직 탈 수 있는 지하철이 있어요: " +
           ", ".join(f"{t['line']} {t['direction']} {t['last']}" for t in can))
    return {"station": st["name"], "walk_min": walk, "all_gone": not can, "trains": rows, "message": msg, "source": source}


def connect_bus(ref: dict, app, hub_arr: str):
    """셔틀로 DDP에 내린 뒤 이 신청자가 이어 탈 심야버스. 서울 N버스 전체(환승 1회)로 실제 가려는 곳까지 찾고,
    노선 데이터가 없으면 방향별 시간표로 대신합니다. (노선 표시, 첫 버스 시각, 도착 시각) 또는 (None, None, None)."""
    r = connect_detail(ref, app, hub_arr)
    if r is not None:
        return r[:3]
    d = destination(ref, app.destination_id)
    route, bus = next_bus_any(ref, d, hub_arr)
    if not bus:
        return None, None, None
    return route, bus, T.add(bus, ride_min(d, route, bus))


def connect_detail(ref: dict, app, hub_arr: str):
    """connect_bus 와 같고 하차 정류장 (이름, 좌표)까지 돌려줌. N버스 데이터가 없으면 None."""
    place = (app.get("place") if isinstance(app, dict) else getattr(app, "place", None)) or {}
    did = app["destination_id"] if isinstance(app, dict) else app.destination_id
    target = place.get("coord") or destination(ref, did)["coord"]
    return _connect(tuple(ref["hub"]["coord"]), hub_arr, tuple(target))


@lru_cache(maxsize=4096)
def _connect(hub, hub_arr, target):
    from . import nightbus
    if not nightbus.routes():
        return None
    p = nightbus.plan(list(hub), hub_arr, list(target), max_board_m=500)
    if not p:
        return (None, None, None, None, None)
    s = p["segments"]
    return " → ".join(p["routes"]), s[0]["depart"], s[-1]["arrive"], s[-1]["alight"], tuple(s[-1]["alight_coord"])
