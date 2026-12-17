"""서울 중형택시 요금 추정과 '택시보다 싸게' 비교.

서울시 중형택시 요금('23.2.1 04시~, 서울시 교통분야 누리집 https://news.seoul.go.kr/traffic/archives/1659)
  주간          1.6km까지 4,800원, 131m당 100원, 30초당 100원
  22~23·02~04시 1.6km까지 5,800원, 131m당 120원, 30초당 120원 (심야 20%)
  23~02시       1.6km까지 6,700원, 131m당 140원, 30초당 140원 (심야 40%)
  시간·거리 동시병산: 15.72km/h 미만으로 달릴 때. 최종 요금은 10원 단위 반올림.
길찾기 거리·시간(분)으로 계산하며, 시간요금은 평균속도가 15.72km/h 미만일 때 그 차이만큼만 더합니다(근사).
"""
import math

from . import nightbus
from . import timeutil as T

BANDS = {  # (기본, 131m당, 30초당)
    "day": (4800, 100, 100),
    "night20": (5800, 120, 120),
    "night40": (6700, 140, 140),
}


def band(hhmm: str) -> str:
    h = T.to_min(hhmm) // 60 % 24 if hhmm else 12
    if h == 23 or h in (0, 1):
        return "night40"
    if h == 22 or h in (2, 3):
        return "night20"
    return "day"


def taxi_fare(dist_m: float, minutes: float, start: str) -> int:
    base, per_d, per_t = BANDS[band(start)]
    extra_m = max(0.0, dist_m - 1600)
    fare = base + math.ceil(extra_m / 131) * per_d
    # 저속 구간 시간요금(근사): 평균속도가 15.72km/h 미만이면 기준속도로 달렸을 때보다 더 걸린 시간만큼
    slow_s = max(0.0, minutes * 60 - dist_m / (15720 / 3600))
    fare += int(slow_s // 30) * per_t
    return int(round(fare, -1))


def compare(diag: dict, ref: dict, origin=None, place=None) -> dict:
    """diag 에 택시 비교를 붙임: diag["taxi"] = {fare, minutes, km}, 각 option 에 total_fare·vs_taxi.
    택시로 처음부터 끝까지 가는 요금보다 본인 부담 합계가 정책 비율(policy.max_fare_vs_taxi, 기본 0.5)을 넘으면
    셔틀 부담분을 낮춰(상인회 지원으로 메움) 그 비율 안에 들게 맞춥니다."""
    from . import lastmile
    q = diag.get("query", {})
    wp = next((w for w in ref["workplaces"] if w["id"] == q.get("workplace_id")), None)
    dest = next((d for d in ref["destinations"] if d["id"] == q.get("destination_id")), None)
    if not (wp and dest):
        return diag
    a = origin["coord"] if origin else wp["coord"]
    b = place["coord"] if place else dest["coord"]
    minutes, _, dist, approx = lastmile.drive([a, b])
    start = q.get("ready_time", "")
    taxi = taxi_fare(dist, minutes, start)
    diag["taxi"] = {"fare": taxi, "minutes": minutes, "km": round(dist / 1000, 1), "approx": approx,
                    "band": {"night40": "심야 40%", "night20": "심야 20%", "day": "주간"}[band(start)]}
    ratio = ref["policy"].get("max_fare_vs_taxi", 0.5)
    tt = ref.get("bus_timetables", {})
    for o in diag.get("options", []):
        if not o.get("available"):
            continue
        legs = o.get("legs") or []
        bl = [l for l in legs if l["kind"] == "bus"]
        if any(nightbus.is_firefly(l.get("route")) for l in bl):
            bus = nightbus.FIREFLY_FARE
        elif any((l.get("route") or "").startswith("N") for l in bl):
            bus = 2500   # 심야버스: 환승 할인으로 기본요금 한 번
        else:
            bus = sum(int(tt.get(l.get("route") or "", {}).get("fare", 0)) for l in bl)
        last_taxi = sum(taxi_fare(_path_m(l["path"]), l["minutes"] - 3, l["start"]) for l in legs if l["kind"] == "taxi")
        shuttle = o.get("fare", 0) if o["id"] != "bus_only" else 0
        if o["id"] != "bus_only":
            cap = int(taxi * ratio) - bus - last_taxi
            if shuttle > cap:   # 택시 대비 비율을 넘으면 셔틀 부담을 낮춤(필요하면 0원까지, 차액은 상인회 지원)
                o["fare_before_cap"] = shuttle
                shuttle = max(0, cap // 100 * 100)
                o["fare"] = shuttle
                if cap < 0:      # 버스·마지막 택시만으로 이미 비율을 넘는 경우(드묾): 표시만
                    o["over_taxi_ratio"] = True
        total = shuttle + bus + last_taxi
        o["fare_parts"] = {"shuttle": shuttle, "bus": bus, "taxi": last_taxi}
        o["total_fare"] = total
        o["vs_taxi"] = taxi - total
    return diag


def _path_m(p):
    from .lastmile import dist_m
    return sum(dist_m(x, y) for x, y in zip(p, p[1:])) if p else 0
