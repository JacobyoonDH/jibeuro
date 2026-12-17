"""OA-22657 일별 OD ZIP과 OA-23016 월별 생활인구 ZIP에서 동대문 심야 통계 산출."""

import argparse
import calendar
import csv
import io
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from decimal import Decimal
from itertools import chain
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
# 행정안전부 10자리 행정동 코드에서 끝의 00을 뺀 코드.
ORIGINS = {
    "11110630": "종로5·6가동",
    "11110670": "창신1동",
    "11110680": "창신2동",
    "11110690": "창신3동",
    "11140590": "광희동",
    "11140605": "을지로동",
}
POPULATION_ORIGINS = ORIGINS.keys() - {"11140605"}
MODES = {
    "1": "항공", "2": "기차", "3": "고속버스", "4": "광역버스", "5": "일반버스",
    "6": "지하철", "7": "도보", "8": "차량", "9": "기타",
}
ORIGIN_PREFIXES = tuple(code.encode("ascii") + b"," for code in ORIGINS)


def write_csv(path, fields, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(fields)
        writer.writerows(rows)


def night_hour(value):
    """00~23 또는 HHMM(20분 간격) 코드에서 시간 부분을 돌려줍니다."""
    return int(value[:2]) if len(value) == 4 else int(value)


def read_od(path):
    totals = Counter()
    suppressed = 0
    days = set()
    with ZipFile(path) as archive:
        for member in archive.namelist():
            if not member.lower().endswith(".csv"):
                continue
            date = Path(member).stem.rsplit("_", 1)[-1]
            if date in days or len(date) != 8 or not date.isdecimal():
                raise ValueError(f"{member}: 기준일이 없거나 중복됩니다.")
            days.add(date)
            with archive.open(member) as raw:
                header = raw.readline().decode("utf-8-sig")
                relevant = (line.decode("utf-8") for line in raw if line.startswith(ORIGIN_PREFIXES))
                for row in csv.DictReader(relevant, fieldnames=next(csv.reader([header]))):
                    if night_hour(row["st_time_cd"]) >= 5:
                        continue
                    if row["etl_ymd"] != date:
                        raise ValueError(f"{member}: 파일명과 기준일 열이 일치하지 않습니다.")
                    volume = row["cnt"].strip()
                    if not volume or volume == "*":
                        suppressed += 1
                        continue
                    trips = Decimal(volume)
                    if trips < 0:
                        raise ValueError(f"{member}: 음수 이동량 {volume}")
                    totals[date[:6], row["d_admdong_cd"][:5], row["move_trans"]] += trips
    if not days or not totals:
        raise ValueError(f"{path.name}: 동대문 심야 이동량을 찾지 못했습니다.")
    return days, totals, suppressed


def check_months(days):
    for ym in sorted({day[:6] for day in days}):
        n_days = calendar.monthrange(int(ym[:4]), int(ym[4:6]))[1]
        expected = {f"{ym}{day:02d}" for day in range(1, n_days + 1)}
        if not expected.issubset(days):
            raise ValueError(f"{ym}: 입력에 없는 날짜 {', '.join(sorted(expected - days))}")


def district_names(path):
    names = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            code = row["ADMI_CD"][:5]
            province = row["SIDO_NM"]
            district = row["SGG_NM"]
            names[code[:2] + "000"] = province
            if code[2:] != "000":
                names[code] = district if code.startswith("11") else f"{province} {district}"
    return names


def aggregate_od(paths, districts, output, workers):
    days = set()
    totals = Counter()
    suppressed = 0
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for dates, counts, missing in pool.map(read_od, paths):
            if days & dates:
                raise ValueError(f"일별 원본이 중복됐습니다: {days & dates}")
            days.update(dates)
            totals.update(counts)
            suppressed += missing
    check_months(days)
    month_mode = Counter()
    by_name = Counter()
    for (ym, code, mode), trips in totals.items():
        by_name[ym, districts.get(code, f"행정구역코드 {code}"), mode] += trips
        month_mode[ym, mode] += trips
    rows = [
        (ym, name, MODES[mode], f"{trips:.2f}", f"{trips / month_mode[ym, mode]:.8f}")
        for (ym, name, mode), trips in sorted(by_name.items())
        if trips > 0
    ]
    write_csv(output, ("ym", "dest_gu", "mode", "trips", "share"), rows)
    print(f"OA-22657: {len(days)}일, {len(rows)}행, 비공개·결측 이동량 {suppressed}행 제외")


def aggregate_population(paths, output):
    totals = Counter()
    n_days = Counter()
    seen = set()
    for path in paths:
        with ZipFile(path) as archive:
            for member in archive.namelist():
                if not member.lower().endswith(".csv"):
                    continue
                with io.TextIOWrapper(archive.open(member), encoding="cp949", newline="") as stream:
                    fields = next(csv.reader([stream.readline()]))
                    # 일부 일별 파일은 헤더와 본문 구분자가 다릅니다.
                    first = stream.readline()
                    delimiter = ";" if ";" in first else ","
                    for row in csv.DictReader(chain([first], stream), fieldnames=fields, delimiter=delimiter):
                        code = row["행정동코드"].strip()
                        hour = int(row["시간"])
                        if code not in POPULATION_ORIGINS or hour > 5:
                            continue
                        day = row["일자"].strip()
                        key = day, code, hour
                        if key in seen:
                            raise ValueError(f"{member}: 행정동·일자·시간 중복 {key}")
                        seen.add(key)
                        group = day[:6], code, hour
                        totals[group] += Decimal(row["생활인구합계"])
                        n_days[group] += 1
    if not totals:
        raise ValueError("대상 행정동 생활인구 자료가 없습니다.")
    rows = [
        (ym, code, ORIGINS[code], f"{hour:02d}", f"{total / n_days[ym, code, hour]:.2f}", n_days[ym, code, hour])
        for (ym, code, hour), total in sorted(totals.items())
    ]
    write_csv(output, ("ym", "admdong_code", "admdong", "hour", "mean_population", "n_days"), rows)
    print(f"OA-23016: {len(rows)}행")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="dataset", required=True)

    od = commands.add_parser("od")
    od.add_argument("zip", type=Path, nargs="+")
    od.add_argument("--districts", required=True, type=Path, help="서울시 전국 행정동 코드정보의 기준월 CSV (ADMI_CD, SIDO_NM, SGG_NM)")
    od.add_argument("--workers", type=int, default=4)
    od.add_argument("--output", type=Path, default=ROOT / "data/derived/ddm_od_by_gu.csv")

    population = commands.add_parser("population")
    population.add_argument("zip", type=Path, nargs="+")
    population.add_argument("--output", type=Path, default=ROOT / "data/derived/ddm_night_population.csv")

    args = parser.parse_args()
    if args.dataset == "od":
        aggregate_od(args.zip, district_names(args.districts), args.output, args.workers)
    else:
        aggregate_population(args.zip, args.output)


if __name__ == "__main__":
    main()
