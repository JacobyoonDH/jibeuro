"""OA-12913 월별 CSV 12개에서 심야노선 정류소별 월평균 승·하차 산출."""

import argparse
import csv
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIELDS = ["route", "ars"] + [f"{kind}{hour:02d}" for kind in ("on", "off") for hour in range(5)]


def read_month(path):
    with path.open(encoding="cp949", newline="") as stream:
        rows = csv.DictReader(stream)
        fieldnames = rows.fieldnames or []
        columns = [
            next(name for name in fieldnames if re.fullmatch(rf"0?{hour}시{kind}총승객수", name))
            for kind in ("승차", "하차")
            for hour in range(5)
        ]
        month = None
        counts = defaultdict(lambda: [0] * len(columns))
        for row in rows:
            if month is None:
                month = row["사용년월"]
            if row["사용년월"] != month:
                raise ValueError(f"{path.name}: 서로 다른 사용년월이 섞여 있습니다.")
            route = row["노선번호"].strip()
            ars = row["버스정류장ARS번호"].strip().zfill(5)
            if not re.fullmatch(r"N\d+", route) or not re.fullmatch(r"\d{5}", ars) or ars in {"00000", "99999"}:
                continue
            totals = counts[route, ars]
            for index, column in enumerate(columns):
                totals[index] += int(row[column])
    if not month or not counts:
        raise ValueError(f"{path.name}: 심야노선 데이터가 없습니다.")
    return month, counts


def monthly_average(paths):
    combined = defaultdict(lambda: [0] * (len(FIELDS) - 2))
    months = set()
    for path in paths:
        month, counts = read_month(path)
        if month in months:
            raise ValueError(f"{month}: 월별 원본이 중복됐습니다.")
        months.add(month)
        for key, values in counts.items():
            for index, value in enumerate(values):
                combined[key][index] += value
    ordered = sorted(months)
    month_indices = [int(ym[:4]) * 12 + int(ym[4:]) for ym in ordered]
    if len(ordered) != 12 or month_indices[-1] - month_indices[0] != 11:
        raise ValueError("서로 다른 연속 12개월 원본이 필요합니다.")
    rows = [
        (*key, *(f"{value / len(months):.2f}" for value in totals))
        for key, totals in sorted(combined.items())
    ]
    return ordered, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("monthly_csv", type=Path, nargs="+")
    parser.add_argument("--output", type=Path, default=ROOT / "data/raw/night_stop_onoff.csv")
    args = parser.parse_args()
    months, rows = monthly_average(args.monthly_csv)
    with args.output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(FIELDS)
        writer.writerows(rows)
    print(f"{months[0]}~{months[-1]} {len(months)}개월, {len(rows):,}개 노선·정류소 조합")


if __name__ == "__main__":
    main()
