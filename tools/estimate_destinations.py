"""동대문에서 탄 심야버스 승객이 어느 구에서 내리는지 추정 → data/derived/ddm_destination_share.csv

방법 (노선별 반복 비례 맞춤, IPF)
  노선마다 정차 순서(OA-1095)대로 '어느 정류소에서 타서 어느 정류소에서 내렸나' 표(OD 행렬)를 만들되,
  탄 정류소보다 뒤에서만 내린다는 조건 아래 행 합 = 정류소별 승차, 열 합 = 정류소별 하차(OA-12913)가
  동시에 맞도록 행·열 비율을 번갈아 맞춥니다(Iterative Proportional Fitting, 대중교통 OD 추정의 표준 기법).
  그 표에서 동대문 핵심 정류소 행만 모아 하차 정류소의 구(ARS 앞 두 자리)별로 더합니다.
  예전 방식(하류 하차 비율대로 바로 나눔)은 다른 정류소에서 탄 사람의 하차까지 동대문 몫으로 셌는데,
  IPF 는 앞 정류소 승객이 먼저 내릴 몫을 빼 줍니다. 생활이동(OA-22657) 일반버스 도착 구와 비교하면
  상관 0.61 → 0.69, 분포 차이 0.35 → 0.29 로 더 가깝습니다(실행하면 data/derived/ddm_destination_check.json 에 기록).
  한계: 정류소 간 실제 카드 OD 는 공개되지 않아, 같은 정류소를 지나는 사람끼리는 구분하지 못합니다.

입력
  data/raw/route_stops.csv          OA-1095 (노선명, 순번, ARS_ID ...)
  data/raw/night_stop_onoff.csv     OA-12913 에서 심야노선만: route, ars, on00..on04, off00..off04 (월평균 또는 합계)
  data/raw/ddm_night_boarding_monthly.csv  동대문 핵심 정류소 목록(ars)
출력
  data/derived/ddm_destination_share.csv   gu, riders, share

  python tools/estimate_destinations.py
"""
import csv
import json
import math
import os
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from jibeuro.destinations import ARS_GU  # noqa: E402

RAW = os.path.join(ROOT, "data", "raw")
OUT = os.path.join(ROOT, "data", "derived", "ddm_destination_share.csv")
CHECK = os.path.join(ROOT, "data", "derived", "ddm_destination_check.json")
HOURS = ["00", "01", "02", "03", "04"]


def read(name):
    with open(os.path.join(RAW, name), encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def col(row, *names):
    for n in names:
        if n in row:
            return n
    raise KeyError(f"열을 찾을 수 없어요: {names} / 실제 열: {list(row)[:10]}")


def ipf(on, off, iters=200):
    """행 합 on, 열 합 off 를 맞추는 위삼각(탄 곳보다 뒤에서 내림) OD 행렬. 합이 0이면 None."""
    n = len(on)
    ton, toff = sum(on), sum(off)
    if ton <= 0 or toff <= 0:
        return None
    off = [o * ton / toff for o in off]               # 하차 합을 승차 합에 맞춤
    m = [[1.0 if j > i else 0.0 for j in range(n)] for i in range(n)]
    for _ in range(iters):
        for i in range(n):
            s = sum(m[i])
            if s > 0:
                f = on[i] / s
                m[i] = [x * f for x in m[i]]
        for j in range(n):
            s = sum(m[i][j] for i in range(n))
            if s > 0:
                f = off[j] / s
                for i in range(n):
                    m[i][j] *= f
    return m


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
    by_gu, prop = defaultdict(float), defaultdict(float)
    for route, seq in order.items():
        seq = [a for _, a in sorted(seq)]
        if not any(a in core for a in seq):
            continue
        on = [onoff.get((route, a), [0, 0])[0] for a in seq]
        off = [onoff.get((route, a), [0, 0])[1] for a in seq]
        for i, a in enumerate(seq):                   # 예전 방식(비교용): 하류 하차 비율대로
            down = {k: off[k] for k in range(i + 1, len(seq)) if seq[k] not in core}
            t = sum(down.values())
            if a in core and on[i] > 0 and t > 0:
                for k, v in down.items():
                    prop[ARS_GU.get(seq[k][:2], "서울 외")] += on[i] * v / t
        m = ipf(on, off)
        if m is None:
            continue
        for i, a in enumerate(seq):
            if a not in core:
                continue
            for j in range(i + 1, len(seq)):
                if seq[j] not in core and m[i][j] > 0:
                    by_gu[ARS_GU.get(seq[j][:2], "서울 외")] += m[i][j]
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
    chk = validate(prop, by_gu)
    check = CHECK if os.path.abspath(out) == os.path.abspath(OUT) else os.path.join(os.path.dirname(out), "ddm_destination_check.json")
    if chk:
        with open(check, "w", encoding="utf-8") as f:
            json.dump(chk, f, ensure_ascii=False, indent=1)
        print(f"검증(생활이동 일반버스 도착 구, 중구·종로 제외): 상관 {chk['proportional']['corr']} → {chk['ipf']['corr']}, "
              f"분포 차이 {chk['proportional']['tvd']} → {chk['ipf']['tvd']}  ({check})")
    return by_gu


def validate(prop, ipf_gu, od_csv=os.path.join(ROOT, "data", "derived", "ddm_od_by_gu.csv")):
    """두 방식의 구별 비중을 생활이동(OA-22657) 일반버스 도착 구 비중과 비교. 자료 없으면 None."""
    if not os.path.exists(od_csv):
        return None
    od, months = defaultdict(float), set()
    with open(od_csv, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            g = r["dest_gu"]
            if r["mode"] == "일반버스" and g.endswith("구") and not g.startswith(("인천", "경기")):
                od[g[:-1]] += float(r["trips"]); months.add(r["ym"])
    skip = ("중", "종로")                               # 동네 안 짧은 이동은 비교에서 뺌

    def norm(d):
        d = {k: v for k, v in d.items() if k not in skip and k != "서울 외"}
        t = sum(d.values()) or 1
        return {k: v / t for k, v in d.items()}
    O, P, I = norm(od), norm(prop), norm(ipf_gu)
    gs = sorted(set(O) | set(P) | set(I))

    def score(A):
        x = [A.get(g, 0) for g in gs]; y = [O.get(g, 0) for g in gs]
        mx, my = sum(x) / len(x), sum(y) / len(y)
        c = sum((a - mx) * (b - my) for a, b in zip(x, y)) / math.sqrt(
            sum((a - mx) ** 2 for a in x) * sum((b - my) ** 2 for b in y))
        return {"corr": round(c, 3), "tvd": round(sum(abs(a - b) for a, b in zip(x, y)) / 2, 3)}
    return {"reference": "OA-22657 생활이동 일반버스, 동대문 6개 행정동 출발 00~04시",
            "months": sorted(months), "proportional": score(P), "ipf": score(I),
            "by_gu": {g: {"od": round(O.get(g, 0), 4), "proportional": round(P.get(g, 0), 4),
                          "ipf": round(I.get(g, 0), 4)} for g in sorted(gs, key=lambda g: -O.get(g, 0))}}


if __name__ == "__main__":
    main()
