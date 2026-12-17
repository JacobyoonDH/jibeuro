"""OA-21217의 날짜·시간대별 구간 평균으로 목적지별 버스 탑승 시간 산출."""

import csv
import json
import math
from collections import defaultdict
from pathlib import Path
from statistics import mean, quantiles

ROOT = Path(__file__).resolve().parents[2]
HOURS = range(5)
TIME_COLUMNS = [f"운행시간_{hour:02d}시" for hour in HOURS]
FIELDS = ("destination_id", "route", "hour", "mean_min", "p90_min", "n_days")


def master_index(path, id_column, value_column):
    with path.open(encoding="utf-8-sig", newline="") as source:
        return {row[id_column]: row[value_column] for row in csv.DictReader(source)}


def route_segments(path, mapping):
    names = master_index(path.with_name("route_master.csv"), "노선_ID", "노선_명칭")
    ars_numbers = master_index(path.with_name("stop_master.csv"), "정류장_ID", "정류장_번호")
    target_names = {route for info in mapping["destinations"].values() for route in info["routes"]}
    routes = defaultdict(list)
    with path.open(encoding="utf-8-sig", newline="") as source:
        for row in csv.DictReader(source):
            route_id = row["ROUTE_ID"]
            node = row["NODE_ID"]
            name = names.get(route_id)
            if row["노선명"] in target_names and name != row["노선명"]:
                raise ValueError(f"{route_id}: OA-1095와 노선마스터의 노선명이 일치하지 않습니다.")
            if name in target_names:
                routes[name].append((int(row["순번"]), ars_numbers.get(node), node, route_id))

    for destination, info in mapping["destinations"].items():
        board = info.get("board_ars") or mapping["hub"]["ars"]
        alight = info["ars"]
        for route in info["routes"]:
            stops = sorted(routes[route])
            starts = [i for i, stop in enumerate(stops) if stop[1] == board]
            ends = [i for i, stop in enumerate(stops) if stop[1] == alight]
            if len(starts) != 1 or len(ends) != 1 or starts[0] >= ends[0]:
                raise ValueError(f"{destination}/{route}: 승·하차 정류소 순서를 확정할 수 없습니다.")
            trip = stops[starts[0]:ends[0] + 1]
            if any(ars is None for _, ars, _, _ in trip):
                raise ValueError(f"{destination}/{route}: 정류장마스터에 없는 구간 정류소가 있습니다.")
            segments = set()
            for (a_seq, _, a_node, route_id), (b_seq, _, b_node, b_route_id) in zip(trip, trip[1:]):
                if b_seq != a_seq + 1 or route_id != b_route_id:
                    raise ValueError(f"{destination}/{route}: {a_seq}→{b_seq} 구간이 연속되지 않습니다.")
                segments.add((route_id, a_node, b_node, a_seq, b_seq))
            yield destination, route, segments


def read_section_times(path, wanted):
    observations = defaultdict(dict)
    days = set()
    with path.open(encoding="utf-8-sig", newline="") as source:
        for row in csv.DictReader(source):
            date = row["기준_날짜"]
            days.add(date)
            segment = (
                row["노선_ID"],
                row["출발_정류장_ID"],
                row["도착_정류장_ID"],
                int(row["출발_정류장_순서"]),
                int(row["도착_정류장_순서"]),
            )
            if segment not in wanted:
                continue
            values = tuple(float(row[column] or 0) for column in TIME_COLUMNS)
            previous = observations[date].setdefault(segment, values)
            if previous != values:
                raise ValueError(f"{date} {segment}: 구간 중복 행의 운행시간이 서로 다릅니다.")
    return sorted(days), observations


def summarize(trips, days, observations):
    for destination, route, segments in trips:
        for hour in HOURS:
            daily_minutes = []
            for date in days:
                observed = observations.get(date, {})
                if not segments.issubset(observed):
                    continue
                seconds = [observed[segment][hour] for segment in sorted(segments)]
                # 0은 미관측으로 처리해 전 구간이 관측된 날짜만 비교합니다.
                if all(math.isfinite(value) and value > 0 for value in seconds):
                    daily_minutes.append(math.fsum(seconds) / 60)

            count = len(daily_minutes)
            if not count:
                continue
            p90 = quantiles(daily_minutes, n=10, method="inclusive")[-1] if count > 1 else daily_minutes[0]
            yield destination, route, f"{hour:02d}", f"{mean(daily_minutes):.2f}", f"{p90:.2f}", count


def main():
    raw = ROOT / "data" / "raw"
    mapping_path = ROOT / "data" / "mapping.json"
    mapping = json.loads(mapping_path.read_text(encoding="utf-8"))
    trips = list(route_segments(raw / "route_stops.csv", mapping))
    wanted = set().union(*(segments for _, _, segments in trips))
    days, observations = read_section_times(raw / "route_section_time_ddm.csv", wanted)
    rows = list(summarize(trips, days, observations))
    covered = {(destination, route) for destination, route, *_ in rows}
    for destination, route, _ in trips:
        if (destination, route) not in covered:
            raise SystemExit(f"{destination}/{route}: 완전한 관측이 있는 시간대가 없습니다.")

    output = ROOT / "data" / "derived" / "bus_ride_time.csv"
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8", newline="") as target:
        writer = csv.writer(target, lineterminator="\n")
        writer.writerow(FIELDS)
        writer.writerows(rows)
    print(f"{output.relative_to(ROOT)}: {days[0]}~{days[-1]} ({len(days)}일), {len(rows)}행")


if __name__ == "__main__":
    main()
