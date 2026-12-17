"""OA-12913 24시간 월별 + OA-12912 일별 승하차를 동대문 20개 정류소만 골라 저장합니다.

  hourly : OA-12913 (CardBusTimeNew) 월별 0~23시 승차·하차  → data/raw/ddm_boarding_hourly_24h.csv
           python tools/collect/collect_night_full.py hourly --from 202405 --to 202610
  daily  : OA-12912 (CardBusStatisticsServiceNew) 일별 승차·하차(하루 합계, 시간 구분 없음)
           → data/raw/ddm_boarding_daily.csv
           python tools/collect/collect_night_full.py daily --from 20260701 --to 20260930

키: SEOUL_API_KEY (.env 또는 GitHub Secrets). 키는 출력하지 않습니다.
대상 정류소: data/raw/ddm_night_boarding_monthly.csv 의 20개 ARS.
"""
import argparse
import csv
import datetime as dt
import os
import sys
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from collect_transit_api import BOARDINGS_API, RAW, parse_api_json, read_csv  # noqa: E402
import time  # noqa: E402
from urllib.error import HTTPError, URLError  # noqa: E402
from urllib.request import urlopen  # noqa: E402


def fetch(url, label, tries=4):
    """응답이 큰 일별 자료용: 넉넉한 시간 초과 + 재시도. 오류 메시지에 URL(키)을 넣지 않음."""
    for i in range(tries):
        try:
            with urlopen(url, timeout=120) as r:
                return r.read()
        except HTTPError as e:
            err = f"HTTP {e.code}"
        except (URLError, OSError) as e:
            err = type(getattr(e, "reason", e)).__name__
        print(f"{label}: 재시도 {i + 1}/{tries} ({err})")
        time.sleep(5 * (i + 1))
    raise RuntimeError(f"{label}: 요청 연결 실패 ({err})")


def stations():
    return {r["ars"].zfill(5) for r in read_csv(RAW / "ddm_night_boarding_monthly.csv")}


def pages(key, service, arg, label):
    start = 1
    while True:
        url = f"{BOARDINGS_API}/{quote(key, safe='')}/json/{service}/{start}/{start + 999}/{arg}/"
        res = parse_api_json(fetch(url, label), key, label)
        res = res.get(service, res)
        code = res.get("RESULT", {}).get("CODE")
        if code == "INFO-200" and start == 1:
            print(f"{label} {arg}: 자료 없음")
            return
        if code != "INFO-000":
            raise RuntimeError(f"{label} {arg}: 응답 코드 {code or '미확인'} {res.get('RESULT', {}).get('MESSAGE', '')}")
        batch = res["row"]
        if start == 1 and label != "OA-12912":
            print(f"{label} {arg}: 전체 {res['list_total_count']}행, 필드 {sorted(batch[0])}")
        yield from batch
        start += len(batch)
        if not batch or start > int(res["list_total_count"]):
            return


def ars_of(row):
    k = next(k for k in row if "ARS" in k.upper())
    return str(row[k]).split(".")[0].zfill(5)


def num(v):
    try:
        return int(float(v or 0))
    except ValueError:
        return 0


def months(a, b):
    y, m = int(a[:4]), int(a[4:])
    while f"{y}{m:02d}" <= b:
        yield f"{y}{m:02d}"
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def hourly(key, a, b):
    st = stations()
    out = RAW / "ddm_boarding_hourly_24h.csv"
    head = ["ym", "ars"] + [f"on{h:02d}" for h in range(24)] + [f"off{h:02d}" for h in range(24)]
    keep = {(r["ym"], r["ars"]): r for r in read_csv(out)} if out.exists() else {}
    for ym in months(a, b):
        tot = {}
        for row in pages(key, "CardBusTimeNew", ym, "OA-12913"):
            ars = ars_of(row)
            if ars not in st:
                continue
            t = tot.setdefault(ars, [0] * 48)
            for k, v in row.items():
                p = k.split("_")  # HR_0_GET_ON_TNOPE / HR_1_GET_ON_NOPE / HR_0_GET_OFF_TNOPE
                if len(p) >= 4 and p[0] == "HR" and p[1].isdigit() and p[2] == "GET":
                    t[int(p[1]) + (24 if p[3] == "OFF" else 0)] += num(v)
        for ars, t in tot.items():
            keep[(ym, ars)] = dict(zip(head, [ym, ars] + t))
        print(f"OA-12913 {ym}: {len(tot)}/{len(st)}개 정류소")
    rows = sorted(keep.values(), key=lambda r: (r["ym"], r["ars"]))
    with out.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, head)
        w.writeheader()
        w.writerows(rows)
    print(f"저장: {out.relative_to(ROOT)} {len(rows)}행")


def daily(key, a, b):
    st = stations()
    out = RAW / "ddm_boarding_daily.csv"
    head = ["date", "ars", "on", "off", "routes"]
    keep = {(r["date"], r["ars"]): r for r in read_csv(out)} if out.exists() else {}
    d, end = dt.date(int(a[:4]), int(a[4:6]), int(a[6:])), dt.date(int(b[:4]), int(b[4:6]), int(b[6:]))
    days = []
    while d <= end:
        days.append(d.strftime("%Y%m%d"))
        d += dt.timedelta(days=1)

    def one(day):
        tot = {}
        for row in pages(key, "CardBusStatisticsServiceNew", day, "OA-12912"):
            ars = ars_of(row)
            if ars not in st:
                continue
            t = tot.setdefault(ars, [0, 0, 0])
            t[0] += num(row.get("GTON_TNOPE"))
            t[1] += num(row.get("GTOFF_TNOPE"))
            t[2] += 1
        print(f"OA-12912 {day}: {len(tot)}/{len(st)}개 정류소", flush=True)
        return day, tot

    from concurrent.futures import ThreadPoolExecutor
    failed = []
    with ThreadPoolExecutor(max_workers=int(os.environ.get("COLLECT_WORKERS", "6"))) as ex:
        futs = {ex.submit(one, day): day for day in days}
        for f, day in futs.items():
            try:
                _, tot = f.result()
            except RuntimeError as e:
                failed.append(day)
                print(e)
                continue
            for ars, t in tot.items():
                keep[(day, ars)] = {"date": day, "ars": ars, "on": t[0], "off": t[1], "routes": t[2]}
    if failed:
        print(f"실패한 날짜 {len(failed)}개: {' '.join(failed)}")
    rows = sorted(keep.values(), key=lambda r: (r["date"], r["ars"]))
    with out.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, head)
        w.writeheader()
        w.writerows(rows)
    print(f"저장: {out.relative_to(ROOT)} {len(rows)}행")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dataset", choices=("hourly", "daily"))
    ap.add_argument("--from", dest="a", required=True)
    ap.add_argument("--to", dest="b", required=True)
    args = ap.parse_args()
    from jibeuro import envfile
    envfile.load()
    key = os.environ.get("SEOUL_API_KEY", "").strip()
    if not key:
        ap.exit(2, "SEOUL_API_KEY 환경변수를 설정하세요.\n")
    try:
        (hourly if args.dataset == "hourly" else daily)(key, args.a, args.b)
    except RuntimeError as e:  # 메시지에 키는 없음 (parse_api_json 이 가림)
        ap.exit(1, f"{e}\n")
    except Exception as e:  # 원문에 요청 URL(키 포함)이 섞일 수 있어 종류만 출력
        ap.exit(1, f"수집 실패 ({type(e).__name__})\n")


if __name__ == "__main__":
    main()
