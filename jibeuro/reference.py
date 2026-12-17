"""기준 정보 로더. 실데이터 연계 시 이 함수가 DB/API 에서 같은 모양의 dict 를 만들면 됩니다."""
import json
import os
from functools import lru_cache

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_PATH = os.path.join(ROOT, "data", "reference.json")


@lru_cache(maxsize=1)
def load_reference(path: str = "") -> dict:
    path = path or os.environ.get("JIBEURO_REFERENCE", DEFAULT_PATH)
    with open(path, encoding="utf-8") as f:
        ref = json.load(f)
    from . import timeutil
    timeutil.set_day_start(ref.get("service", {}).get("service_day_start", "06:00"))
    _attach_ride_times(ref)
    _attach_bus_paths(ref)
    from .lastbus import apply_to_reference
    apply_to_reference(ref)
    return ref


BUS_PATHS = os.path.join(ROOT, "data", "derived", "bus_paths.json")


def _attach_bus_paths(ref: dict, path: str = ""):
    """data/derived/bus_paths.json(tools/build_bus_paths.py)이 있으면 방향별 심야버스 경로를 실제 노선 정류장 순서(또는
    노선정보조회 도로 모양)로 바꾸고, 대표 하차 정류장 너머 정류장 목록(bus_stops)을 붙인다."""
    import math
    path = path or os.environ.get("JIBEURO_BUS_PATHS", BUS_PATHS)
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        data = json.load(f)

    def dm(a, b):
        return math.hypot((a[0] - b[0]) * 111_000, (a[1] - b[1]) * 88_000)
    for d in ref["destinations"]:
        bp = data.get(d["id"])
        if not bp or bp.get("route") != d.get("route") or len(bp.get("path", [])) < 2:
            continue
        full = bp["path"]
        stop = bp["stops"][bp["dest_index"]]["coord"]
        j = min(range(len(full)), key=lambda i: dm(full[i], stop))
        d["bus_path"] = full[:max(j, 1) + 1]
        d["bus_path_full"] = full
        d["bus_stops"] = bp["stops"]
        d["bus_dest_index"] = bp["dest_index"]
        d["bus_path_source"] = bp.get("path_source", "")


RIDE_CSV = os.path.join(ROOT, "data", "derived", "bus_ride_time.csv")


def _attach_ride_times(ref: dict, path: str = ""):
    """data/derived/bus_ride_time.csv (OA-21217 구간 운행시간으로 산출, #9) 가 있으면
    목적지별·노선별·시간대별 탑승 시간(분)을 dest["ride_min_by_hour"][route][hour] 로 붙인다. 없으면 bus_ride_min 예시값."""
    import csv
    path = path or os.environ.get("JIBEURO_RIDE_TIME", RIDE_CSV)
    if not os.path.exists(path):
        return
    dests = index(ref["destinations"])
    with open(path, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            d = dests.get(r.get("destination_id", ""))
            try:
                hour, val = int(float(r["hour"])) % 24, float(r.get("mean_min") or r.get("p90_min"))
            except (KeyError, TypeError, ValueError):
                continue
            if d is not None:
                d.setdefault("ride_min_by_hour", {}).setdefault(r.get("route", ""), {})[hour] = max(1, round(val))
                d["ride_source"] = "OA-21217"


def index(items: list) -> dict:
    return {it["id"]: it for it in items}


def workplace(ref: dict, wid: str) -> dict:
    return index(ref["workplaces"])[wid]


def destination(ref: dict, did: str) -> dict:
    return index(ref["destinations"])[did]


def pickup(ref: dict, pid: str) -> dict:
    return index(ref["pickup_points"])[pid]
