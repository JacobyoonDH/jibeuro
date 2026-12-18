"""서울 전역 정류소 자료로 심야(01:00~03:59) 승차 수요 모형을 맞추고, 동대문 거점에서 검증합니다.

  python tools/forecast/fit_city_model.py            # 검증 결과 출력 + data/forecast/demand_model.json 저장
  python tools/forecast/fit_city_model.py --no-write # 출력만

입력 (모두 저장소 안)
  data/raw/city_night_boarding_monthly.csv   OA-12913 서울 전체 정류소 월별 00~04시 승차 (collect.yml dataset=city_monthly)
  data/raw/ddm_night_boarding_monthly.csv    동대문 20개 정류소 (검증 대상, 제안서 수치와 같은 정의)
  data/raw/ddm_boarding_daily.csv            OA-12912 동대문 20개 정류소 일별 승차 (요일 차이용)
  data/raw/ddm_boarding_hourly_24h.csv       OA-12913 동대문 24시간 (일별 승차 중 심야 비중)
  data/derived/hub_stops.csv                 서울 20개 거점의 역 반경 500m·1km 정류소

모형 (코드 주석용 이름: 정류소 고정효과 포아송 패널)
  정류소 s, 월 m 의 01~03시 승차  =  정류소 규모 A_s × 그 달 일수 × exp(계절(1~12월) + 추세 + 금·토 밤 비중 + 공휴일 비중)
  계절·추세·요일 구성 효과는 서울 전역 정류소가 함께 정하고, 규모는 정류소마다 따로 둡니다.
  정류소 고정효과를 조건부로 없애면 다항 가능도가 되어 서울 전역 월별 비중으로 계수를 구할 수 있습니다.
동대문 예측 후보
  panel : 동대문 20개 정류소의 A_s × 서울 전역 월 효과
  growth: 동대문 전년 동월 × 모형이 본 서울 전역의 전년 대비 변화율
  recent: 동대문 전년 동월 × 최근 3개월 서울 전역 전년 대비 변화율(관측값)
후보 선택은 검증 기간(2026-08~10)을 보지 않고 그 앞 3개월(2026-05~07)로만 합니다.
기준선: 동대문 전년 동월 그대로 (오차 5.11%).
"""
import argparse
import calendar
import csv
import json
import math
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw"
OUT = ROOT / "data" / "forecast" / "demand_model.json"

VALID = (202608, 202609, 202610)     # 최종 검증 (모형 선택에 쓰지 않음)
INNER = (202605, 202606, 202607)     # 후보 선택용
# 추세 꺾임 월. 2023년 심야 승차는 전년 대비 +15~25%로 회복 중이었고 2024년부터는 +2~7%로 안정됐습니다.
# 이 꺾임을 두지 않으면 회복기 증가세가 앞으로도 이어진다고 보게 됩니다. None 이면 직선 추세.
KNOT = 202401
PLAN_FROM = 202405                   # 기획안 수요 3수준을 정한 기간의 시작
HORIZON_MONTHS = 12                  # 마지막 관측 월 다음부터 예측할 개월 수
CONVERSION = 0.85 * 0.50 * 0.10      # 승차 → 셔틀 신청 (실제 인원 보정 85% × 근로자 50% × 전환 10%, 운영 가정)
# 한국천문연구원 월력요항(공휴일·대체공휴일). 2024~2025년은 학습 구간.
HOLIDAYS_TXT = {
    2024: "05-05 05-06 05-15 06-06 08-15 09-16 09-17 09-18 10-01 10-03 10-09 12-25",
    2025: "01-01 01-27 01-28 01-29 01-30 03-01 03-03 05-05 05-06 06-03 06-06 08-15 10-03 10-05 10-06 10-07 10-08 10-09 12-25",
    2026: "01-01 02-16 02-17 02-18 03-01 03-02 05-01 05-05 05-24 05-25 06-03 06-06 07-17 08-15 08-17 "
          "09-24 09-25 09-26 10-03 10-05 10-09 12-25",
    2027: "01-01 02-06 02-07 02-08 02-09 03-01 05-01 05-03 05-05 05-13 06-06 07-17 07-19 08-15 08-16 "
          "09-14 09-15 09-16 10-03 10-04 10-09 10-11 12-25 12-27",
}
HOLIDAYS = {date.fromisoformat(f"{y}-{d}") for y, s in HOLIDAYS_TXT.items() for d in s.split()}


def read(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        yield from csv.DictReader(f)


def days_in(ym):
    return calendar.monthrange(ym // 100, ym % 100)[1]


def add_months(ym, k):
    y, m = divmod(ym, 100)
    n = y * 12 + (m - 1) + k
    return (n // 12) * 100 + n % 12 + 1


def month_days(ym):
    d = date(ym // 100, ym % 100, 1)
    while d.month == ym % 100:
        yield d
        d += timedelta(days=1)


def month_features(ym, t0):
    """월 단위 설명 변수. 01시 승차는 전날 밤 외출의 귀가이므로 금·토 '밤' = 토·일 새벽으로 셉니다."""
    ds = list(month_days(ym))
    weekend_night = sum(1 for d in ds if d.weekday() in (5, 6)) / len(ds)
    holiday = sum(1 for d in ds if d in HOLIDAYS and d.weekday() < 5) / len(ds)
    season = [1.0 if ym % 100 == k else 0.0 for k in range(2, 13)]
    t = ((ym // 100) * 12 + ym % 100 - t0) / 12.0
    if KNOT is None:
        return season + [t, weekend_night, holiday]
    # 꺾인 추세: KNOT 이전(코로나 뒤 회복기)과 이후의 기울기를 따로 둡니다. 예측에는 이후 기울기만 이어집니다.
    k = ((KNOT // 100) * 12 + KNOT % 100 - t0) / 12.0
    return season + [max(t, k), min(t - k, 0.0), weekend_night, holiday]


def fit_multinomial(totals, yms, t0, ridge=1e-3):
    """월별 합계 T_m 이 M_m = 일수 × exp(xβ) 에 비례한다는 다항 가능도를 뉴턴법으로 최대화. β 를 돌려줌."""
    X = np.array([month_features(m, t0) for m in yms])
    off = np.log([days_in(m) for m in yms])
    T = np.asarray(totals, dtype=float)
    N = T.sum()
    b = np.zeros(X.shape[1])
    for _ in range(100):
        eta = off + X @ b
        p = np.exp(eta - eta.max())
        p /= p.sum()
        grad = X.T @ (T - N * p) - ridge * N * b
        mean = X.T @ p
        H = N * ((X * p[:, None]).T @ X - np.outer(mean, mean)) + ridge * N * np.eye(len(b))
        step = np.linalg.solve(H, grad)
        b = b + step
        if np.abs(step).max() < 1e-10:
            break
    return b


def month_effect(b, ym, t0):
    return days_in(ym) * math.exp(float(np.dot(month_features(ym, t0), b)))


def load_city(path):
    """{ars: {ym: 01~03시 승차 합}} (모든 노선)"""
    city = defaultdict(dict)
    for r in read(path):
        city[r["ars"].zfill(5)][int(r["ym"])] = sum(int(float(r[f"all{h:02d}"] or 0)) for h in (1, 2, 3))
    return city


def load_ddm():
    ddm = defaultdict(dict)
    for r in read(RAW / "ddm_night_boarding_monthly.csv"):
        ddm[r["ars"].zfill(5)][int(r["ym"])] = sum(int(r[f"on{h:02d}"]) for h in (1, 2, 3))
    return ddm


def mape(actual, pred):
    return float(np.mean([abs(a - p) / a for a, p in zip(actual, pred)]))


class Forecaster:
    """cutoff 월까지의 자료로만 학습해, 그 뒤 달의 거점(정류소 묶음) 승차를 예측."""

    def __init__(self, city, cutoff):
        self.city, self.cutoff = city, cutoff
        self.train = sorted({m for v in city.values() for m in v if m <= cutoff})
        self.t0 = (self.train[0] // 100) * 12 + self.train[0] % 100
        # 학습 기간 내내 운영된 정류소만 (새로 생기거나 없어진 정류소가 추세를 흔들지 않게)
        first, last = self.train[:3], self.train[-3:]
        self.panel = [s for s, v in city.items()
                      if any(v.get(m, 0) for m in first) and any(v.get(m, 0) for m in last)]
        self.totals = [sum(city[s].get(m, 0) for s in self.panel) for m in self.train]
        self.beta = fit_multinomial(self.totals, self.train, self.t0)
        self.M = {m: month_effect(self.beta, m, self.t0) for m in self.train}

    def effect(self, ym):
        return self.M.get(ym) or month_effect(self.beta, ym, self.t0)

    def group_total(self, stops, ym):
        return sum(self.city.get(s, {}).get(ym, 0) for s in stops)

    def panel_pred(self, stops, ym):
        """A_s × 월 효과. A_s = 학습 기간 승차 합 ÷ 학습 기간 월 효과 합 (포아송 고정효과의 닫힌 해)."""
        msum = sum(self.M.values())
        a = sum(self.group_total(stops, m) for m in self.train) / msum
        return a * self.effect(ym)

    def growth_pred(self, stops, ym):
        prev = add_months(ym, -12)
        while prev > self.cutoff:
            prev = add_months(prev, -12)
        return self.group_total(stops, prev) / days_in(prev) * days_in(ym) * (
            (self.effect(ym) / days_in(ym)) / (self.effect(prev) / days_in(prev)))

    def recent_pred(self, stops, ym):
        prev = add_months(ym, -12)
        while prev > self.cutoff:
            prev = add_months(prev, -12)
        last = self.train[-3:]
        g = sum(self.totals[self.train.index(m)] for m in last) / max(1, sum(
            self.totals[self.train.index(add_months(m, -12))] for m in last if add_months(m, -12) in self.train))
        return self.group_total(stops, prev) / days_in(prev) * days_in(ym) * g

    def baseline(self, stops, ym):
        prev = add_months(ym, -12)
        while prev > self.cutoff:
            prev = add_months(prev, -12)
        return self.group_total(stops, prev) / days_in(prev) * days_in(ym)

    def panel12_pred(self, stops, ym):
        """A_s × 월 효과, 단 정류소 규모 A_s 는 최근 12개월로만 구함 (계절·추세는 전 기간, 규모는 요즘 기준)."""
        last = self.train[-12:]
        a = sum(self.group_total(stops, m) for m in last) / sum(self.M[m] for m in last)
        return a * self.effect(ym)

    METHODS = {"panel": panel_pred, "panel12": panel12_pred, "growth": growth_pred, "recent": recent_pred}

    def predict(self, method, stops, ym):
        return self.METHODS[method](self, stops, ym)


def rolling(city, groups, cutoffs, first_target, last_target, horizons=(1, 2, 3)):
    """기준 월(cutoff)을 한 달씩 옮겨 가며 그때까지 자료로만 맞추고 1~3개월 뒤를 예측. 방법별 평균 오차와 건수."""
    err = defaultdict(list)
    for co in cutoffs:
        fc = Forecaster(city, co)
        for h in horizons:
            ym = add_months(co, h)
            if not first_target <= ym <= last_target:
                continue
            for name, stops in groups.items():
                a = fc.group_total(stops, ym)
                if a <= 0:
                    continue
                err[(name, "baseline")].append(abs(fc.baseline(stops, ym) - a) / a)
                for k in Forecaster.METHODS:
                    err[(name, k)].append(abs(fc.predict(k, stops, ym) - a) / a)
    return err


def summarize(err, ddm_name):
    """동대문 / 20개 거점 / 합친 평균 오차(%)"""
    out = {}
    for k in list(Forecaster.METHODS) + ["baseline"]:
        d = err.get((ddm_name, k), [])
        h = [x for (g, kk), v in err.items() if kk == k and g != ddm_name for x in v]
        out[k] = {"ddm": round(float(np.mean(d)) * 100, 2) if d else None,
                  "hubs": round(float(np.mean(h)) * 100, 2) if h else None,
                  "all": round(float(np.mean(d + h)) * 100, 2) if d + h else None,
                  "n_ddm": len(d), "n_hubs": len(h)}
    return out


def weekday_profile(ddm_stops):
    """동대문 일별 승차(OA-12912) × 그 달 심야 비중(OA-12913)으로 요일·공휴일 배수와 일별 흩어짐을 구함.
    일별 심야 승차는 관측되지 않으므로 '하루 승차가 많은 날은 심야도 그만큼 많다'는 대리 지표입니다."""
    share = {}
    for r in read(RAW / "ddm_boarding_hourly_24h.csv"):
        tot = sum(int(r[f"on{h:02d}"]) for h in range(24))
        share[(int(r["ym"]), r["ars"].zfill(5))] = sum(int(r[f"on{h:02d}"]) for h in (1, 2, 3)) / tot if tot else 0
    daily = defaultdict(dict)
    for r in read(RAW / "ddm_boarding_daily.csv"):
        d = date(int(r["date"][:4]), int(r["date"][4:6]), int(r["date"][6:]))
        daily[d][r["ars"].zfill(5)] = int(r["on"])
    proxy = {}
    for d, v in daily.items():
        if set(v) >= set(ddm_stops):
            proxy[d] = sum(n * share.get((d.year * 100 + d.month, s), 0) for s, n in v.items() if s in ddm_stops)
    by_month = defaultdict(list)
    for d, x in proxy.items():
        by_month[(d.year, d.month)].append(x)
    rel = defaultdict(list)   # 요일(0=월) 또는 'hol' → 그 달 평균 대비 배수
    for d, x in proxy.items():
        mean = float(np.mean(by_month[(d.year, d.month)]))
        if mean > 0:
            rel["hol" if (d in HOLIDAYS and d.weekday() < 5) else d.weekday()].append(x / mean)
    mult = {k: float(np.mean(v)) for k, v in rel.items()}
    resid = [math.log(x / (float(np.mean(by_month[(d.year, d.month)])) * mult["hol" if (d in HOLIDAYS and d.weekday() < 5) else d.weekday()]))
             for d, x in proxy.items() if x > 0]
    return mult, float(np.std(resid)), len(proxy)


def day_key(d):
    return "hol" if (d in HOLIDAYS and d.weekday() < 5) else d.weekday()


def main():
    global KNOT
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--city", default=str(RAW / "city_night_boarding_monthly.csv"))
    ap.add_argument("--no-write", action="store_true")
    ap.add_argument("--knot", default=str(KNOT), help="추세 꺾임 월 YYYYMM, none 이면 직선")
    args = ap.parse_args()
    KNOT = None if args.knot.lower() == "none" else int(args.knot)

    city = load_city(args.city)
    ddm = load_ddm()
    ddm_stops = sorted(ddm)
    months = sorted({m for v in city.values() for m in v})
    last_obs = months[-1]
    # 두 파일이 같은 값을 말하는지 (서울 전역 파일의 동대문 20개 정류소 = 기존 동대문 파일)
    mismatch = [(s, m) for s in ddm_stops for m in ddm[s] if city.get(s, {}).get(m, 0) != ddm[s][m]]
    print(f"서울 전역 자료: 정류소 {len(city):,}곳, {months[0]}~{last_obs} ({len(months)}개월)")
    print(f"동대문 20개 정류소 대조: 불일치 {len(mismatch)}건 / {sum(len(v) for v in ddm.values())}건")

    hubs = defaultdict(lambda: defaultdict(set))
    for r in read(ROOT / "data" / "derived" / "hub_stops.csv"):
        hubs[r["hub"]][int(r["radius_m"])].add(r["ars"].zfill(5))
    groups = {"동대문20": set(ddm_stops), **{h: by_r[1000] for h, by_r in hubs.items() if not h.startswith("동대문")}}

    # 1) 후보 선택: 기준 월을 2025-04~2026-06 으로 옮겨 가며 1~3개월 뒤(2026-07 까지)를 예측. 검증 기간은 보지 않음.
    #    동대문 20개 정류소 + 다른 19개 거점(역 1km)을 함께 봐서, 동대문 한 곳에만 맞춘 방법을 고르지 않게 함.
    sel_err = rolling(city, groups, [add_months(202504, k) for k in range(15)], 202505, INNER[-1])
    sel = summarize(sel_err, "동대문20")
    inner_scores = {k: v["all"] / 100 for k, v in sel.items() if k != "baseline"}
    inner_base = sel["baseline"]["all"] / 100
    chosen = min(inner_scores, key=inner_scores.get)
    print(f"후보 선택(이동 기준 {sel['panel']['n_ddm'] + sel['panel']['n_hubs']}회 예측, ~2026-07): "
          + ", ".join(f"{k} {v:.2%}" for k, v in inner_scores.items()) + f", 전년 동월 {inner_base:.2%} → {chosen}")

    # 1-1) 시험: 기준 월 2026-05~10, 예측 대상 2026-08 이후(선택에 쓰지 않은 달)
    test = summarize(rolling(city, groups, [add_months(202605, k) for k in range(6)], VALID[0], last_obs), "동대문20")
    print("시험(2026-08~{}): ".format(last_obs) + ", ".join(
        f"{k} 동대문 {v['ddm']}% / 거점 {v['hubs']}%" for k, v in test.items()))

    # 2) 최종 검증: 2026-07 까지 학습 → 08~10 예측
    fc = Forecaster(city, add_months(VALID[0], -1))
    rows = []
    for m in VALID:
        a = fc.group_total(ddm_stops, m)
        rows.append({"ym": m, "observed": a, "baseline": round(fc.baseline(ddm_stops, m)),
                     "model": round(fc.predict(chosen, ddm_stops, m)),
                     **{f"alt_{k}": round(fc.predict(k, ddm_stops, m)) for k in Forecaster.METHODS}})
    act = [r["observed"] for r in rows]
    base_mape = mape(act, [r["baseline"] for r in rows])
    model_mape = mape(act, [r["model"] for r in rows])
    alt = {k: mape(act, [r[f"alt_{k}"] for r in rows]) for k in Forecaster.METHODS}
    print("검증  월      관측    전년동월   모형")
    for r in rows:
        print(f"     {r['ym']}  {r['observed']:>6,}  {r['baseline']:>6,}  {r['model']:>6,}")
    print(f"월 합계 오차율: 전년 동월 {base_mape:.2%}, 모형({chosen}) {model_mape:.2%}  (참고 " +
          ", ".join(f"{k} {v:.2%}" for k, v in alt.items()) + ")")
    accepted = model_mape < base_mape
    print("채택:", "예" if accepted else "아니오 (앱 기본값 유지)")

    # 사후 확인: 마지막 관측 월은 선택·검증 어디에도 쓰지 않았으므로, 그 앞 달까지로 맞춰 맞혀 봄
    post = None
    if last_obs > VALID[-1]:
        pf = Forecaster(city, add_months(last_obs, -1))
        a = pf.group_total(ddm_stops, last_obs)
        post = {"ym": last_obs, "observed": a, "baseline": round(pf.baseline(ddm_stops, last_obs)),
                "model": round(pf.predict(chosen, ddm_stops, last_obs))}
        post["model_err_pct"] = round(abs(post["model"] - a) / a * 100, 2)
        post["baseline_err_pct"] = round(abs(post["baseline"] - a) / a * 100, 2)
        print(f"사후 확인 {last_obs}: 실제 {a:,} · 모형 {post['model']:,} ({post['model_err_pct']}%) · 전년 동월 {post['baseline']:,} ({post['baseline_err_pct']}%)")

    # 서울 20개 거점에서도 같은 방식이 통하는지 (거점별 3개월 오차)
    hub_val = []
    for h, by_r in hubs.items():
        stops = by_r[1000]
        a = [fc.group_total(stops, m) for m in VALID]
        if min(a) <= 0:
            continue
        hub_val.append((h, mape(a, [fc.baseline(stops, m) for m in VALID]), mape(a, [fc.predict(chosen, stops, m) for m in VALID])))
    wins = sum(1 for _, b, m_ in hub_val if m_ < b)
    print(f"서울 {len(hub_val)}개 거점(역 1km) 검증: 모형이 전년 동월보다 나은 거점 {wins}곳, "
          f"평균 오차 전년 동월 {np.mean([b for _, b, _ in hub_val]):.2%} → 모형 {np.mean([m_ for _, _, m_ in hub_val]):.2%}")

    # 3) 전 기간으로 다시 맞춰 앞으로 12개월 예측
    full = Forecaster(city, last_obs)
    future = [add_months(last_obs, k) for k in range(1, HORIZON_MONTHS + 1)]
    mult, sd, n_days = weekday_profile(set(ddm_stops))
    day_rows, pool = [], []
    for m in future:
        month_total = full.predict(chosen, ddm_stops, m)
        ds = list(month_days(m))
        raw = [mult[day_key(d)] for d in ds]
        k = len(ds) / sum(raw)                      # 그 달 합계가 유지되도록 맞춤
        for d, w in zip(ds, raw):
            mu = month_total / len(ds) * w * k
            day_rows.append((d, mu))
            pool.append(mu)
    # 하루 예측분포(로그정규 흩어짐)를 12개월 날짜에 걸쳐 합친 뒤 분위수
    z = np.random.default_rng(20261215).standard_normal(4000)
    sims = np.concatenate([mu * np.exp(sd * z - sd * sd / 2) for mu in pool])
    levels = {k: float(np.quantile(sims, q)) for k, q in (("low", .1), ("normal", .5), ("high", .9))}
    # '기존' 수준은 기획안과 같은 정의(2024년 5월 이후 월평균의 분위수)로 둡니다. 2023년 회복기는 넣지 않습니다.
    hist = {m: full.group_total(ddm_stops, m) / days_in(m) for m in months if m >= PLAN_FROM}
    hv = sorted(hist.values())
    old = {k: float(np.quantile(hv, q)) for k, q in (("low", .1), ("normal", .5), ("high", .9))}
    print("동대문 01~03시 승차(건/일)  적음·보통·많음")
    print(f"  기존(30개월 월평균 분위수): {old['low']:.0f} · {old['normal']:.0f} · {old['high']:.0f}")
    print(f"  모형(앞으로 12개월 일별):   {levels['low']:.0f} · {levels['normal']:.0f} · {levels['high']:.0f}"
          f"  → 신청 환산 {levels['low'] * CONVERSION:.1f} · {levels['normal'] * CONVERSION:.1f} · {levels['high'] * CONVERSION:.1f}")

    # 4) 거점별 예상 심야 수요 순위 (역 반경 1km, 앞으로 12개월 하루 평균)
    rank = []
    tot_days = sum(days_in(m) for m in future)
    past12 = months[-12:]
    for h, by_r in hubs.items():
        stops = by_r[1000]
        pred = sum(full.predict(chosen, stops, m) for m in future) / tot_days
        prev = sum(full.group_total(stops, m) for m in past12) / sum(days_in(m) for m in past12)
        if prev > 0:
            rank.append({"hub": h, "stops": len(stops), "forecast_per_day": round(pred), "last12_per_day": round(prev),
                         "change_pct": round((pred / prev - 1) * 100, 1)})
    rank.sort(key=lambda r: -r["forecast_per_day"])
    for i, r in enumerate(rank, 1):
        r["rank"] = i
    print("거점 순위(역 1km, 01~03시 승차 건/일): " + ", ".join(f"{r['rank']}.{r['hub']} {r['forecast_per_day']:,}" for r in rank[:6]))

    season = {str(k): round(math.exp(float(full.beta[k - 2])) if k >= 2 else 1.0, 4) for k in range(1, 13)}
    mean_season = float(np.mean(list(season.values())))
    out = {
        "generated": date.today().isoformat(),
        "data": {"stops": len(city), "panel_stops": len(full.panel), "months": [months[0], last_obs], "n_months": len(months),
                 "ddm_stops": len(ddm_stops), "plan_months": [PLAN_FROM, last_obs], "plan_n_months": len(hist), "daily_days": n_days},
        "method": chosen, "accepted": accepted,
        "selection": {"months": [202505, INNER[-1]], "scores_pct": {k: round(v * 100, 2) for k, v in inner_scores.items()},
                      "baseline_pct": round(inner_base * 100, 2), "detail": sel,
                      "how": "기준 월을 한 달씩 옮기며 1~3개월 뒤 예측, 동대문 20개 정류소 + 서울 19개 거점"},
        "test": {"months": [VALID[0], last_obs], "detail": test, "chosen": test[chosen], "baseline": test["baseline"]},
        "validation": {"rows": rows, "baseline_mape_pct": round(base_mape * 100, 2), "model_mape_pct": round(model_mape * 100, 2), "posthoc": post,
                       "hubs": {"n": len(hub_val), "model_better": wins,
                                "baseline_mape_pct": round(float(np.mean([b for _, b, _ in hub_val])) * 100, 2),
                                "model_mape_pct": round(float(np.mean([m_ for _, _, m_ in hub_val])) * 100, 2)}},
        "effects": {"season_index": {k: round(v / mean_season, 3) for k, v in season.items()},
                    "trend_pct_per_year": round((math.exp(float(full.beta[11])) - 1) * 100, 2),
                    "trend_knot": KNOT,
                    "trend_pre_pct_per_year": round((math.exp(float(full.beta[12])) - 1) * 100, 2) if KNOT else None,
                    "weekday_index": {"월화수목금토일"[k]: round(v, 3) for k, v in sorted((k, v) for k, v in mult.items() if k != "hol")},
                    "holiday_index": round(mult.get("hol", 1.0), 3), "daily_sd_pct": round(sd * 100, 1)},
        "levels": {"old_boardings": {k: round(v) for k, v in old.items()}, "model_boardings": {k: round(v) for k, v in levels.items()},
                   "model_requests": {k: round(v * CONVERSION, 1) for k, v in levels.items()}, "conversion": CONVERSION},
        "monthly_forecast": [{"ym": m, "per_day": round(full.predict(chosen, ddm_stops, m) / days_in(m))} for m in future],
        "daily": {d.isoformat(): round(mu) for d, mu in day_rows},
        "hubs": rank,
    }
    # 화면·발표용: 쓴 공공데이터와 월별 흐름(서울 전역·동대문, 01~03시 하루 평균)
    n_rows = sum(len(v) for v in city.values())
    daily_rows = list(read(RAW / "ddm_boarding_daily.csv"))
    ddays = sorted({r["date"] for r in daily_rows})
    out["sources"] = [
        {"id": "OA-12913", "name": "버스 노선별·정류장별·시간대별 승하차", "use": "학습: 서울 전역 정류소 월별 01~03시 승차",
         "period": [months[0], last_obs], "n_months": len(months), "stops": len(city), "rows": n_rows},
        {"id": "OA-12913", "name": "같은 자료, 동대문 20개 정류소 24시간", "use": "하루 중 새벽 비중(요일 환산용)",
         "period": [202405, last_obs], "stops": len(ddm_stops)},
        {"id": "OA-12912", "name": "버스 정류장별 일별 승하차", "use": "요일·공휴일 효과",
         "period": [int(ddays[0]), int(ddays[-1])], "days": len(ddays), "stops": len(ddm_stops), "rows": len(daily_rows)},
        {"id": "OA-15067", "name": "버스정류소 위치정보", "use": "서울 20개 거점 역 반경 1km 정류소 묶기", "period": [20261102, 20261102]},
        {"id": "월력요항", "name": "한국천문연구원 공휴일", "use": "공휴일 효과", "period": [2023, 2027]},
    ]
    out["series"] = [{"ym": m, "city": round(full.totals[full.train.index(m)] / days_in(m)),
                      "ddm": round(full.group_total(ddm_stops, m) / days_in(m))} for m in months]
    # 셔틀 승차 지점(근무지)별 신청 비중: 동대문 20개 정류소 각각의 앞으로 12개월 예측 승차를
    # 4개 승차 지점에 거리 제곱 반비례로 나눠 더함 (가까운 지점일수록 많이 가져감, 50m 미만은 50m로 봄)
    ref = json.loads((ROOT / "data" / "reference.json").read_text(encoding="utf-8"))
    wps = {w["id"]: w["coord"] for w in ref.get("workplaces", [])}
    coords = {}
    for r in read(RAW / "stops.csv"):
        a = r["ARS_ID"].zfill(5)
        if a in ddm_stops:
            coords[a] = (float(r["Y좌표"]), float(r["X좌표"]), r["정류소명"])
    dist = lambda p, q: max(50.0, math.hypot((p[0] - q[0]) * 111000, (p[1] - q[1]) * 88000))  # noqa: E731
    share, per_stop = {k: 0.0 for k in wps}, []
    for a in ddm_stops:
        if a not in coords:
            continue
        pday = sum(full.predict(chosen, {a}, m) for m in future) / tot_days
        inv = {k: 1 / dist(coords[a], c) ** 2 for k, c in wps.items()}
        t_inv = sum(inv.values())
        for k in inv:
            share[k] += pday * inv[k] / t_inv
        per_stop.append({"ars": a, "name": coords[a][2], "forecast_per_day": round(pday, 1),
                         "nearest": max(inv, key=inv.get)})
    tot_share = sum(share.values()) or 1
    out["workplace_share"] = {k: round(v / tot_share, 4) for k, v in share.items()}
    out["stop_forecast"] = sorted(per_stop, key=lambda r: -r["forecast_per_day"])
    print("승차 지점별 비중: " + ", ".join(f"{k} {v:.0%}" for k, v in out["workplace_share"].items()))
    out["assumptions"] = assumptions()
    sup = supply_check()
    if sup:
        out["supply"] = sup
    if not args.no_write:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print("저장:", OUT.relative_to(ROOT))
    return out


def assumptions():
    """승차 → 신청 환산의 근거와, 버스 승차가 수요의 '하한'인 이유(생활이동 수단 비중), 귀가 방향 검증."""
    out = {"conversion": [
        {"key": "people", "value": 0.85, "label": "실제 인원",
         "basis": "교통카드 승차 건에는 같은 사람의 환승·재승차가 섞여 있어 15%를 덜어냄(운영 가정)"},
        {"key": "worker", "value": 0.50, "label": "야간 근로자 비중",
         "basis": "서울시 2013 올빼미버스 이용자 조사에서 일반인·직장인 64.6% → 보수적으로 50%"},
        {"key": "shuttle", "value": 0.10, "label": "셔틀로 옮겨 올 비율",
         "basis": "가정. 시범 1주차 진술선호(SP) 조사와 실제 신청으로 바로잡음(김지윤 외 2024, 수요응답형 SP 조사 방식)"}],
        "conversion_total": CONVERSION}
    od = ROOT / "data" / "derived" / "ddm_od_by_gu.csv"
    if od.exists():
        mode, days = defaultdict(float), set()
        for r in read(od):
            mode[r["mode"]] += float(r["trips"])
            days.add(r["ym"])
        bus = mode.get("일반버스", 0) + mode.get("광역버스", 0)
        nd = sum(days_in(int(m)) for m in days)
        out["latent"] = {
            "source": "OA-22657 수도권 생활이동, 동대문 6개 행정동 출발 00~04시",
            "months": sorted(int(m) for m in days),
            "per_day": {k: round(v / nd) for k, v in sorted(mode.items(), key=lambda x: -x[1])},
            "vehicle_vs_bus": round(mode.get("차량", 0) / bus, 2) if bus else None,
            "note": "버스 승차는 '버스가 있을 때 탄 사람'만 세므로 수요의 하한(Ma 외 2022, 피츠버그 초과 수요 연구). "
                    "같은 시간 택시·승용차 이동이 버스의 몇 배인지로 잠재 수요의 폭을 보여 줌(편성에는 넣지 않음)."}
    smp = ROOT / "data" / "derived" / "ddm_od_mode_sample_days.csv"
    if "latent" in out and smp.exists():
        by = defaultdict(lambda: defaultdict(float))
        for r in read(smp):
            by[r["date"]][r["mode"]] += float(r["trips"])
        out["latent"]["sample_days"] = [
            {"date": d, "vehicle_vs_bus": round(v["차량"] / (v["일반버스"] + v["광역버스"]), 2), "bus": round(v["일반버스"] + v["광역버스"]),
             "vehicle": round(v["차량"])} for d, v in sorted(by.items())]
    chk = ROOT / "data" / "derived" / "ddm_destination_check.json"
    if chk.exists():
        c = json.loads(chk.read_text(encoding="utf-8"))
        out["destination_check"] = {k: c[k] for k in ("reference", "months", "proportional", "ipf")}
    return out


def supply_check():
    """data/derived/night_runs_hub_monthly.csv(OA-21220 운행횟수)가 있으면 그 결과(tools/forecast/supply_check.py)를 붙임."""
    p = ROOT / "data" / "forecast" / "supply_check.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
