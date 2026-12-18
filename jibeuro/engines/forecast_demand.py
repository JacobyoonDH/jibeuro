"""수요예측 모델 결과 파일을 읽는 DemandSource — 6-2 '본선에서 반드시 구현 1. 수요예측' 연결 자리.

본선에서 할 일: Jupyter 등에서 포아송·음이항 회귀 모델을 만든 뒤, 결과를 아래 형식 CSV 로 저장만 하면
화면(집계·운행안·수요 수준 전환)이 그 숫자로 바로 움직입니다. 코드 수정 없음.

  파일: data/forecast/demand_forecast.csv   (환경변수 JIBEURO_FORECAST 로 경로 변경)
  열:   level, ready_time, expected[, workplace_id, destination_id]
        level       = low | normal | high          (수요 3수준 시나리오)
        ready_time  = "HH:MM" 퇴근 시각 칸(예: 10분·30분 단위)
        expected    = 그 칸의 예상 신청 수 (소수 가능, 반올림해서 신청 생성)
        workplace_id / destination_id = 비우면 근무지는 수요 모형의 승차 지점 비중(demand_model.json workplace_share), 목적지는 reference.synthetic_base 비율로 나눔
  예시: data/forecast/demand_forecast.example.csv

파일이 없으면 BoardingQuantileDemand(OA-12913 분위수)로 계산합니다(지금 기본 동작).
"""
import csv
import os
import random
from collections import defaultdict

from ..contracts import Application
from ..destinations import weights as _hw
from ..reference import ROOT
from ..schedule import in_service_hours
from .boarding_demand import BoardingQuantileDemand, workplace_weights

PATH = os.environ.get("JIBEURO_FORECAST", os.path.join(ROOT, "data", "forecast", "demand_forecast.csv"))


class ForecastFileDemand:
    def __init__(self, path: str = ""):
        self.path = path or PATH
        self.rows = None
        if os.path.exists(self.path):
            with open(self.path, encoding="utf-8-sig") as f:
                self.rows = [r for r in csv.DictReader(f) if (r.get("level") or "").strip()]
        self.fallback = BoardingQuantileDemand()

    @property
    def is_stub(self) -> bool:
        return False

    @property
    def source_label(self) -> str:
        return "예측 모델 결과 파일" if self.rows is not None else "OA-12913 분위수 (예측 파일 없음)"

    def applications(self, service_date: str, level: str, reference: dict) -> list:
        if self.rows is None:
            return self.fallback.applications(service_date, level, reference)
        base = reference["synthetic_base"]
        rng = random.Random(f"{base['seed']}-{service_date}-{level}-forecast")
        pick = lambda w: rng.choices(list(w), weights=list(w.values()))[0]  # noqa: E731
        # 소수 기대값을 칸별로 반올림하되 합계가 맞도록 누적 반올림
        cells = defaultdict(float)
        rows = [r for r in self.rows if r["level"].strip() == level]
        # 하루 신청 규모(수준별 합계)는 그대로 두고, 운영자가 정한 신청 가능 시각(service_hours) 안의 칸에만 다시 나눔
        inside = [r for r in rows if in_service_hours(reference, r["ready_time"].strip())]
        total_all = sum(float(r.get("expected") or 0) for r in rows)
        total_in = sum(float(r.get("expected") or 0) for r in inside)
        scale = total_all / total_in if total_in else 0
        for r in inside:
            key = (r["ready_time"].strip(), (r.get("workplace_id") or "").strip(), (r.get("destination_id") or "").strip())
            cells[key] += float(r.get("expected") or 0) * scale
        out, acc, made = [], 0.0, 0
        for (t, wp, dest), e in sorted(cells.items()):
            acc += e
            k = round(acc) - made
            made += k
            for _ in range(max(0, k)):
                out.append(Application(
                    id=f"P{level[0].upper()}{len(out) + 1:03d}", ready_time=t,
                    workplace_id=wp or pick(workplace_weights(base)),
                    destination_id=dest or pick(base["destination_weights"]),
                    max_wait_min=reference["service"]["default_max_wait_min"], source="forecast", via="form",
                            home_area=(pick(_hw()) if _hw() else None)))
        return out
