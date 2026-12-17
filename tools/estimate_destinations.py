"""동대문에서 탄 심야버스 승객이 어느 구에서 내리는지 추정 → data/derived/ddm_destination_share.csv

방법 (하류 하차 비례 배분)
  노선마다 정차 순서(OA-1095)를 따라, 동대문 핵심 정류소에서 탄 인원을
  그 정류소 '뒤쪽' 정류소들의 하차 인원(OA-12913) 비율대로 나눠 줍니다. 정류소 ARS 앞 두 자리로 구를 정합니다.
  한계: 교통카드 실제 OD 가 아니라 비례 가정입니다(같은 노선에서 다른 곳에서 탄 사람의 하차도 섞임).
       실제 OD 자료가 확보되면 그것으로 바꿉니다(이슈 참고).

입력
  data/raw/route_stops.csv          OA-1095 (노선명, 순번, ARS_ID ...)
  data/raw/night_stop_onoff.csv     OA-12913 에서 심야노선만: route, ars, on00..on04, off00..off04 (월평균 또는 합계)
  data/raw/ddm_night_boarding_monthly.csv  동대문 핵심 정류소 목록(ars)
출력
  data/derived/ddm_destination_share.csv   gu, riders, share

  python tools/estimate_destinations.py
"""
import csv
import os
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from jibeuro.destinations import ARS_GU  # noqa: E402

RAW = os.path.join(ROOT, "data", "raw")
OUT = os.path.join(ROOT, "data", "derived", "ddm_destination_share.csv")
HOURS = ["00", "01", "02", "03", "04"]


def read(name):
    with open(os.path.join(RAW, name), encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def col(row, *names):
    for n in names:
        if n in row:
            return n
    raise KeyError(f"열을 찾을 수 없어요: {names} / 실제 열: {list(row)[:10]}")


def main(raw=RAW, out=OUT):
    global RAW
    RAW = raw
    core = {r["ars"].zfill(5) for r in read("ddm_night_boarding_monthly.csv")}
    rs = read("route_stops.csv")
    rc, sc, ac = col(rs[0], "노선명", "route"), col(rs[0], "순번", "seq"), col(rs[0], "ARS_ID", "ARS-ID", "ars")
    order = defaultdict(list)
    for r in rs:
        order[r[rc]].append((float(r[sc]), r[ac].split(".")[0].zfill(5)))
    onoff = defaultdict(lambda: [0.0, 0.0])
    for r in read("night_stop_onoff.csv"):
        key = (r["route"], r["ars"].zfill(5))
        onoff[key][0] += sum(float(r.get(f"on{h}") or 0) for h in HOURS)
        onoff[key][1] += sum(float(r.get(f"off{h}") or 0) for h in HOURS)
    by_gu = defaultdict(float)
    for route, seq in order.items():
        seq = [a for _, a in sorted(seq)]
        for i, a in enumerate(seq):
            if a not in core:
                continue
            boarded = onoff.get((route, a), [0, 0])[0]
            down = [b for b in seq[i + 1:] if b not in core]
            offs = [(b, onoff.get((route, b), [0, 0])[1]) for b in down]
            tot = sum(o for _, o in offs)
            if boarded <= 0 or tot <= 0:
                continue
            for b, o in offs:
                by_gu[ARS_GU.get(b[:2], "서울 외")] += boarded * o / tot
    total = sum(by_gu.values())
    if not total:
        sys.exit("동대문 핵심 정류소 승차가 있는 심야노선을 찾지 못했어요. 입력 파일을 확인하세요.")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["gu", "riders", "share"])
        for g, v in sorted(by_gu.items(), key=lambda x: -x[1]):
            w.writerow([g, round(v, 1), round(v / total, 4)])
    print(f"저장: {out}")
    for g, v in sorted(by_gu.items(), key=lambda x: -x[1])[:10]:
        print(f"  {g:5s} {v / total:6.1%}")
    return by_gu


if __name__ == "__main__":
    main()
