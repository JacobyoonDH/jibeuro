"""OA-12913(정류소별 시간대 승차)만으로 시간대별 신청 수 초안을 생성합니다.

제안서 5장 기준: 수요 계산에는 OA-12913만 씁니다. 지하철 막차(OA-15492) 등은 화면 참고용이라 여기서 쓰지 않습니다.
"""

import csv
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from jibeuro.engines.boarding_demand import BoardingQuantileDemand
from jibeuro.reference import load_reference

LATE_HOUR_RATIO = 0.50  # 04시 버스 승차 관측이 없을 때 03시의 절반을 적용
FIELDS = ("level", "ready_time", "expected", "workplace_id", "destination_id")


def slot_weights(hour_share):
    bus = {hour: hour_share.get(f"on{hour:02d}", 0) for hour in range(5)}
    if "on04" not in hour_share:
        bus[4] = bus[3] * LATE_HOUR_RATIO
    bus_total = sum(bus.values())
    weights = {}
    for minute in range(0, 4 * 60 + 31, 10):
        hour, minute_of_hour = divmod(minute, 60)
        share = bus[hour] / bus_total
        # 시간 안에서 균등 분배하고, 04:30까지의 칸만 정규화합니다.
        weights[f"{hour:02d}:{minute_of_hour:02d}"] = share / 6
    return weights


def forecast_rows(weights, totals):
    weight_sum = sum(weights.values())
    for level, total in totals.items():
        previous = 0
        cumulative = 0
        for time, weight in weights.items():
            cumulative += weight
            rounded = round(total * 100 * cumulative / weight_sum)
            yield level, time, f"{(rounded - previous) / 100:.2f}", "", ""
            previous = rounded


def main():
    raw = ROOT / "data" / "raw"
    boarding = BoardingQuantileDemand(str(raw / "ddm_night_boarding_monthly.csv"))
    months = set(sorted(boarding.daily)[-12:])
    weights = slot_weights(boarding.hour_share)
    conversion = load_reference()["synthetic_base"]["total"] / boarding.levels["normal"]
    totals = {level: conversion * riders for level, riders in boarding.levels.items()}

    output = ROOT / "data" / "forecast" / "demand_forecast.csv"
    with output.open("w", encoding="utf-8", newline="") as target:
        writer = csv.writer(target, lineterminator="\n")
        writer.writerow(FIELDS)
        writer.writerows(forecast_rows(weights, totals))
    print(f"분포 기준 {min(months)}~{max(months)} | 가정 전환율 {conversion:.3%}")
    for level, total in totals.items():
        print(f"{level}: 기대 {total:.2f}건/일 (버스 승차 기준 {boarding.levels[level]:.1f}건/일)")


if __name__ == "__main__":
    main()
