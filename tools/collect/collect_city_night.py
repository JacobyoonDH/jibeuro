"""OA-12913 서울 전체 정류소의 00~04시 승차를 월별로 받아 정류소별 하루 평균으로 저장합니다 (대상지 비교용).

  python tools/collect/collect_city_night.py --from 202511 --to 202610
  → data/raw/city_night_boarding.csv  (ars, months, days, all00..all04, n00..n04, n_routes)
     allHH = 모든 노선 HH시 승차 하루 평균, nHH = 심야버스(N+숫자 노선)만, n_routes = 지나는 N노선 수

  python tools/collect/collect_city_night.py --from 202405 --to 202610 --monthly
  → data/raw/city_night_boarding_monthly.csv  (ym, ars, all00..all04, n00..n04)  월 합계, 수요 모형 학습용
     00~04시 승차가 한 건도 없는 정류소·월은 뺍니다. 하루 평균 파일은 건드리지 않습니다.
키: SEOUL_API_KEY. 키는 출력하지 않습니다.
"""
import argparse
import calendar
import csv
import os
import re
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from collect_night_full import months, num, pages  # noqa: E402
from collect_transit_api import RAW  # noqa: E402

HOURS = range(5)


def one_month(key, ym):
    tot = defaultdict(lambda: [0] * 10)
    nroutes = defaultdict(set)
    for row in pages(key, "CardBusTimeNew", ym, "OA-12913"):
        ars = str(row.get("STOPS_ARS_NO", "")).split(".")[0].zfill(5)
        if not re.fullmatch(r"\d{5}", ars) or ars in ("00000", "99999"):
            continue
        rte = str(row.get("RTE_NO", "")).strip()
        is_n = bool(re.fullmatch(r"N\d+", rte))
        t = tot[ars]
        for h in HOURS:
            v = num(row.get(f"HR_{h}_GET_ON_TNOPE", row.get(f"HR_{h}_GET_ON_NOPE")))
            t[h] += v
            if is_n:
                t[5 + h] += v
        if is_n:
            nroutes[ars].add(rte)
    print(f"OA-12913 {ym}: 정류소 {len(tot)}개", flush=True)
    return ym, tot, nroutes


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from", dest="a", required=True)
    ap.add_argument("--to", dest="b", required=True)
    ap.add_argument("--monthly", action="store_true", help="월별 합계를 city_night_boarding_monthly.csv 로 저장")
    args = ap.parse_args()
    from jibeuro import envfile
    envfile.load()
    key = os.environ.get("SEOUL_API_KEY", "").strip()
    if not key:
        ap.exit(2, "SEOUL_API_KEY 환경변수를 설정하세요.\n")
    yms = list(months(args.a, args.b))
    if args.monthly:
        out = RAW / "city_night_boarding_monthly.csv"
        n = 0
        try:
            with out.open("w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow(["ym", "ars"] + [f"all{h:02d}" for h in HOURS] + [f"n{h:02d}" for h in HOURS])
                with ThreadPoolExecutor(max_workers=4) as ex:
                    for ym, tot, _ in ex.map(lambda m: one_month(key, m), yms):
                        for ars in sorted(tot):
                            if sum(tot[ars][:5]):
                                w.writerow([ym, ars] + tot[ars])
                                n += 1
        except RuntimeError as e:
            ap.exit(1, f"{e}\n")
        print(f"저장: {out.relative_to(ROOT)} {n}행")
        return
    sums = defaultdict(lambda: [0] * 10)
    nr = defaultdict(set)
    seen = defaultdict(int)
    try:
        with ThreadPoolExecutor(max_workers=4) as ex:
            for ym, tot, nroutes in ex.map(lambda m: one_month(key, m), yms):
                d = calendar.monthrange(int(ym[:4]), int(ym[4:]))[1]
                for ars, t in tot.items():
                    s = sums[ars]
                    for i, v in enumerate(t):
                        s[i] += v
                    seen[ars] += d
                for ars, r in nroutes.items():
                    nr[ars] |= r
    except RuntimeError as e:
        ap.exit(1, f"{e}\n")
    days = sum(calendar.monthrange(int(m[:4]), int(m[4:]))[1] for m in yms)
    out = RAW / "city_night_boarding.csv"
    with out.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ars", "months", "days"] + [f"all{h:02d}" for h in HOURS] + [f"n{h:02d}" for h in HOURS] + ["n_routes"])
        for ars in sorted(sums):
            w.writerow([ars, f"{yms[0]}~{yms[-1]}", days] + [round(v / days, 1) for v in sums[ars]] + [len(nr[ars])])
    print(f"저장: {out.relative_to(ROOT)} {len(sums)}행")


if __name__ == "__main__":
    main()
