"""잠재 수요 점검 (기획안 6-2 '시간이 남으면': 생활인구 잠재 수요 점검).

  data/derived/ddm_night_population.csv  OA-23016 행정동별 생활인구, 동대문 5개 동 00~05시 평균
  data/derived/ddm_od_by_gu.csv          OA-22657 생활이동, 동대문 6개 동에서 00~04시 출발한 통행의 도착 구·수단(월 합계)
  data/derived/bus_paths.json            지금 잇는 심야버스 3방향이 지나는 정류장(ARS 앞 두 자리 = 구)
버스를 타지 않고 차량(택시 등)으로 귀가하는 사람이 얼마나 되는지, 우리 3방향이 실제 귀가 지역을 얼마나 덮는지 봅니다.
"""
import calendar
import csv
import json
import os
from collections import defaultdict
from functools import lru_cache

from .destinations import ARS_GU
from .reference import ROOT

D = os.path.join(ROOT, "data", "derived")


def _read(name):
    p = os.path.join(D, name)
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


@lru_cache(maxsize=1)
def summary(bus_boardings_per_day: float = 0) -> dict:
    out = {"ok": False}
    od = _read("ddm_od_by_gu.csv")
    if od:
        ym = max(r["ym"] for r in od)
        days = calendar.monthrange(int(ym[:4]), int(ym[4:]))[1]
        modes = defaultdict(float)
        gu = defaultdict(float)
        for r in od:
            if r["ym"] != ym:
                continue
            t = float(r["trips"]) / days
            modes[r["mode"]] += t
            if r["mode"] != "도보":
                gu[r["dest_gu"]] += t
        covered = set()
        bp = os.path.join(D, "bus_paths.json")
        lines = {}
        if os.path.exists(bp):
            with open(bp, encoding="utf-8") as f:
                for did, v in json.load(f).items():
                    gs = sorted({ARS_GU.get(s.get("ars", "")[:2], "") for s in v["stops"]} - {""})
                    lines[v["route"]] = gs
                    covered |= set(gs)
        name = lambda g: g.replace("구", "") if g.endswith("구") and g != "중구" else g  # noqa: E731
        tot = sum(gu.values()) or 1
        top = sorted(gu.items(), key=lambda kv: -kv[1])[:10]
        cov = sum(v for g, v in gu.items() if name(g) in covered)
        out.update(ok=True, ym=ym, modes=[{"mode": m, "per_day": round(v)} for m, v in sorted(modes.items(), key=lambda kv: -kv[1])],
                   top_gu=[{"gu": g, "per_day": round(v), "share": round(v / tot, 3), "covered": name(g) in covered} for g, v in top],
                   covered_share=round(cov / tot, 3), lines=lines, non_walk_per_day=round(tot))
    pop = _read("ddm_night_population.csv")
    if pop:
        ym = max(r["ym"] for r in pop)
        by = defaultdict(dict)
        for r in pop:
            if r["ym"] == ym:
                by[r["admdong"]][int(r["hour"])] = float(r["mean_population"])
        out["population"] = {"ym": ym, "dongs": [{"dong": k, "h00": round(v.get(0, 0)), "h04": round(v.get(4, 0)),
                                                  "change": round(v.get(4, 0) - v.get(0, 0))} for k, v in by.items()]}
    return out
