"""실제 막차 보정: 서울시 첫·막차(OA-15334)보다 늦게까지 오는 것이 실시간 도착(OA-1091)으로 확인된 노선은 막차를 늦춤.
값은 data/raw/lastbus_observed.json (노선별 extend_min)."""
import json
import os
from functools import lru_cache

from . import timeutil as T

PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "raw", "lastbus_observed.json")


@lru_cache(maxsize=1)
def observed():
    path = os.environ.get("JIBEURO_LASTBUS", PATH)
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return {k: v for k, v in data.items() if not k.startswith("_") and isinstance(v, dict)}


def extend_min(route: str) -> int:
    return int((observed().get(route) or {}).get("extend_min", 0))


def extend_last(route: str, last: str) -> str:
    """시각표 막차 last 를 확인된 만큼 늦춘 시각."""
    m = extend_min(route)
    return T.add(last, m) if m else last


def apply_to_reference(ref: dict):
    """reference.json bus_timetables 의 막차를 보정(시각 목록 times 가 있는 노선은 건드리지 않음)."""
    for route, tt in (ref.get("bus_timetables") or {}).items():
        m = extend_min(route)
        if m and tt.get("last") and not tt.get("times"):
            tt["listed_last"] = tt["last"]
            tt["last"] = T.add(tt["last"], m)
            tt["last_source"] = "OA-1091 실시간 도착 확인"
