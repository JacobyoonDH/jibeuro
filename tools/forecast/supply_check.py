"""버스 운행횟수(OA-21220)로 공급 변화를 반영하면 수요 예측이 나아지는지 검증합니다.

입력  data/raw/night_runs_hub_monthly.csv  (월·묶음별 01~03시 하루 평균 운행횟수, 동대문 20개 정류소 + 서울 19개 거점 역 1km)
출력  data/forecast/supply_check.json      (fit_city_model.py 가 demand_model.json 의 supply 로 붙임)

방법
  예측 = panel12 예측 × (기준 월 운행 ÷ 학습 마지막 12개월 평균 운행)^b
  기준 월(마지막 관측 달)의 운행만 쓰므로 미래 정보를 쓰지 않습니다. b 는 선택 기간(기준 월 2025-04~2026-06, 대상 ~2026-07)
  오차로만 고르고, 시험 기간(대상 2026-08~11)은 고를 때 보지 않습니다. b=0 이면 지금 모형과 같습니다.
  참고로 '목표 달 실제 운행'(운행 계획을 미리 안다고 할 때)도 같은 방식으로 따로 봅니다.
"""
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fit_city_model as F  # noqa: E402

IN = F.ROOT / "data" / "raw" / "night_runs_hub_monthly.csv"
OUT = F.ROOT / "data" / "forecast" / "supply_check.json"
BS = [round(float(x), 2) + 0.0 for x in np.arange(-1.0, 1.51, 0.1)]


def load_runs(path=IN):
    runs = defaultdict(dict)
    for r in csv.DictReader(open(path, encoding="utf-8")):
        runs[r["group"]][int(r["ym"])] = float(r["per_day"])
    return runs


def collect(city, groups, runs, cutoffs, lo, hi):
    rows = []
    for co in cutoffs:
        fc = F.Forecaster(city, co)
        last = fc.train[-12:]
        for h in (1, 2, 3):
            ym = F.add_months(co, h)
            if not lo <= ym <= hi:
                continue
            for g, st in groups.items():
                a = fc.group_total(st, ym)
                r = runs.get(g, {})
                base = [r[m] for m in last if m in r]
                if a <= 0 or len(base) < 6 or co not in r or ym not in r:
                    continue
                b = float(np.mean(base))
                rows.append((g, a, fc.predict("panel12", st, ym), fc.baseline(st, ym), r[co] / b, r[ym] / b))
    return rows


def score(rows, b, oracle=False):
    e = [abs(p * ((ro if oracle else rc) ** b) - a) / a for g, a, p, _, rc, ro in rows]
    d = [x for x, r in zip(e, rows) if r[0] == "동대문20"]
    h = [x for x, r in zip(e, rows) if r[0] != "동대문20"]
    return {"ddm": round(float(np.mean(d)) * 100, 2), "hubs": round(float(np.mean(h)) * 100, 2),
            "all": round(float(np.mean(e)) * 100, 2), "n": len(e)}


def main():
    if not IN.exists():
        sys.exit(f"{IN} 없음")
    runs = load_runs()
    city = F.load_city(str(F.RAW / "city_night_boarding_monthly.csv"))
    ddm = sorted(F.load_ddm())
    hubs = defaultdict(lambda: defaultdict(set))
    for r in F.read(F.ROOT / "data" / "derived" / "hub_stops.csv"):
        hubs[r["hub"]][int(r["radius_m"])].add(r["ars"].zfill(5))
    groups = {"동대문20": set(ddm), **{h: b[1000] for h, b in hubs.items() if not h.startswith("동대문")}}
    sel = collect(city, groups, runs, [F.add_months(202504, k) for k in range(15)], 202505, 202607)
    test = collect(city, groups, runs, [F.add_months(202605, k) for k in range(6)], 202608, 202611)
    out = {"source": "OA-21220 서울시 노선별 정류장별 총 버스 운행횟수(1시간 단위), 01~03시",
           "months": [min(min(v) for v in runs.values()), max(max(v) for v in runs.values())]}
    for name, oracle in (("recent", False), ("planned", True)):
        sc = {b: score(sel, b, oracle)["all"] for b in BS}
        bb = min(sc, key=sc.get)
        out[name] = {"b": bb, "select": score(sel, bb, oracle), "select_b0": score(sel, 0.0, oracle),
                     "test": score(test, bb, oracle), "test_b0": score(test, 0.0, oracle)}
        print(name, json.dumps(out[name], ensure_ascii=False))
    # 동대문 운행 변화
    d = runs.get("동대문20", {})
    out["ddm_runs_per_day"] = {str(k): round(v, 1) for k, v in sorted(d.items())}
    r = out["recent"]
    better = r["b"] != 0 and r["test"]["all"] < r["test_b0"]["all"]
    out["adopted"] = bool(better)
    p = out["planned"]
    out["summary"] = (
        f"버스 운행횟수(OA-21220)로 공급 변화를 넣어 봤어요. 지난달 운행 변화만으로는 시험 오차가 그대로({r['test_b0']['all']}%)라 "
        f"모형에는 넣지 않았어요. 다음 달 운행 계획(시간표 개편)을 미리 알면 탄력성 {p['b']}로 "
        f"{p['test_b0']['all']}% → {p['test']['all']}%까지 줄어, 개편 소식이 있을 때 반영할 수 있어요."
        if not better else
        f"버스 운행횟수(OA-21220)로 최근 공급 변화를 반영해 시험 오차를 {r['test_b0']['all']}% → {r['test']['all']}%로 줄였어요.")
    print(out["summary"])
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("저장:", OUT.relative_to(F.ROOT))


if __name__ == "__main__":
    main()
