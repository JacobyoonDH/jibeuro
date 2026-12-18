"""[실데이터 1단계] OA-12913 승하차 실측으로 수요 규모·시간대를 정하는 DemandSource.

쓰는 데이터: data/raw/ddm_night_boarding_monthly.csv
  (OA-12913 에서 동대문 20개 정류소 × 30개월 × 22~03시 승차를 집계한 파일, HANDOFF §2·§3)

하는 일
  1) 월별 01~03시 승차 합 ÷ 그 달 일수 = 일평균 → 30개월 분포의 하위 10%·중앙값·상위 10%를
     수요 수준 적음·보통·많음으로 씀 (제안서 5장 '수요 3수준'과 같은 정의)
  2) 보통(중앙값)일 때 신청 건수 = reference.synthetic_base.total, 다른 수준은 일평균 비율만큼 늘이고 줄임
  3) 퇴근 시각 분포 = 최근 12개월 00~03시(파일에 있는 열) 승차 비중, 서비스 대상 시간(service_hours, 기본 01:00~03:30) 안에서만
  한계: 근무지·하차 방향은 실측 OD 가 없어 reference.synthetic_base 가중치를 그대로 씀.
       버스 승차 규모를 셔틀 신청 규모로 '비례' 환산할 뿐, 전환율 자체는 가정값.

등록: engines.json → {"demand": "jibeuro.engines.boarding_demand:BoardingQuantileDemand"}
"""
import calendar
import csv
import json
import os
import random

from ..contracts import Application
from ..destinations import weights as _hw
from ..reference import ROOT

CSV = os.path.join(ROOT, "data", "raw", "ddm_night_boarding_monthly.csv")
HOURS = ("on01", "on02", "on03")          # 수요 3수준(일평균 분위수, 01~03시 = 01:00~03:59) — 제안서 수치(약 1,110·1,290·1,380건)와 같은 정의
SHARE_HOURS = ("on00", "on01", "on02", "on03", "on04")  # 퇴근 시각 분포 (파일에 있는 열만)


def _quantile(xs, q):
    xs = sorted(xs)
    k = (len(xs) - 1) * q
    f = int(k)
    c = min(f + 1, len(xs) - 1)
    return xs[f] + (xs[c] - xs[f]) * (k - f)


_DM = os.path.join(ROOT, "data", "forecast", "demand_model.json")


def workplace_weights(base: dict) -> dict:
    """셔틀 승차 지점별 신청 비중. 수요 모형(tools/forecast/fit_city_model.py)이 동대문 20개 정류소 예측 승차를
    지점별로 나눈 값이 있으면 그것을, 없으면 reference.synthetic_base 의 가정 가중치를 씀."""
    try:
        with open(_DM, encoding="utf-8") as f:
            share = json.load(f).get("workplace_share") or {}
    except (OSError, ValueError):
        share = {}
    share = {k: v for k, v in share.items() if k in base["workplace_weights"] and v > 0}
    return share or base["workplace_weights"]


class BoardingQuantileDemand:
    def __init__(self, path: str = CSV):
        monthly = {}
        with open(path, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                m = monthly.setdefault(r["ym"], {h: 0 for h in SHARE_HOURS if h in r})
                for h in m:
                    m[h] += int(r[h] or 0)
        self.daily = {}
        for ym, m in monthly.items():
            days = calendar.monthrange(int(ym[:4]), int(ym[4:]))[1]
            self.daily[ym] = sum(m[h] for h in HOURS) / days
        vals = list(self.daily.values())
        self.levels = {"low": _quantile(vals, 0.1), "normal": _quantile(vals, 0.5), "high": _quantile(vals, 0.9)}
        recent = sorted(monthly)[-12:]
        tot = {h: sum(monthly[ym][h] for ym in recent) for h in monthly[recent[-1]]}
        s = sum(tot.values()) or 1
        self.hour_share = {h: tot[h] / s for h in tot}

    def ready_time_weights(self) -> dict:
        w = {}
        for h, share in self.hour_share.items():
            hh = int(h[2:])
            for mm in range(0, 60, 10):
                w[f"{hh:02d}:{mm:02d}"] = share / 6
        return w

    def ready_time_weights_in(self, reference: dict) -> dict:
        """서비스 대상 퇴근 시각(service_hours) 안의 칸만 남김."""
        from ..schedule import in_service_hours
        w = {t: v for t, v in self.ready_time_weights().items() if in_service_hours(reference, t)}
        return w or self.ready_time_weights()

    def applications(self, service_date: str, level: str, reference: dict) -> list:
        base = reference["synthetic_base"]
        ratio = self.levels[level] / self.levels["normal"]
        n = max(0, round(base["total"] * ratio))
        rng = random.Random(f"{base['seed']}-{service_date}-{level}-boarding")
        tw = self.ready_time_weights_in(reference)
        pick = lambda w: rng.choices(list(w), weights=list(w.values()))[0]  # noqa: E731
        return [Application(id=f"F{level[0].upper()}{i + 1:03d}", workplace_id=pick(workplace_weights(base)),
                            ready_time=pick(tw), destination_id=pick(base["destination_weights"]),
                            max_wait_min=reference["service"]["default_max_wait_min"], source="forecast", via="form",
                            home_area=(pick(_hw()) if _hw() else None))
                for i in range(n)]
