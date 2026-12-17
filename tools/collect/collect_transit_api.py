"""Collect OA-15334 first/last buses and OA-12913 monthly boardings."""
import argparse
import csv
import json
import os
import re
import tempfile
from collections import defaultdict
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlencode
from urllib.request import urlopen
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw"
STATION_API = "http://ws.bus.go.kr/api/rest/stationinfo"
BOARDINGS_API = "http://openapi.seoul.go.kr:8088"
HOURS = (22, 23, 0, 1, 2, 3)
# OA-12913 uses NOPE at 01:00 and TNOPE for the other boarding columns.
BOARDING_COLUMNS = (
    "HR_22_GET_ON_TNOPE", "HR_23_GET_ON_TNOPE", "HR_0_GET_ON_TNOPE",
    "HR_1_GET_ON_NOPE", "HR_2_GET_ON_TNOPE", "HR_3_GET_ON_TNOPE",
)


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def write_csv(path, fields, rows):
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", newline="", dir=path.parent, delete=False
    ) as stream:
        temp_path = Path(stream.name)
        try:
            writer = csv.writer(stream)
            writer.writerow(fields)
            writer.writerows(rows)
            stream.close()
            temp_path.replace(path)
        finally:
            temp_path.unlink(missing_ok=True)


def fetch(url, dataset):
    try:
        with urlopen(url, timeout=30) as response:
            return response.read()
    except HTTPError as exc:
        raise RuntimeError(f"{dataset}: HTTP {exc.code}") from None
    except (URLError, OSError):
        raise RuntimeError(f"{dataset}: 요청 연결 실패") from None


def parse_api_json(raw, key, dataset):
    """JSON 이 아니면(XML 오류, HTML 차단 페이지 등) 응답 앞부분을 키를 가린 채 보여 준다."""
    text = raw.decode("utf-8", errors="replace")
    try:
        return json.loads(text)
    except ValueError:
        pass
    for k in {key, quote(key, safe=""), unquote(key)}:
        if k:
            text = text.replace(k, "***")
    code = re.search(r"<CODE>(.*?)</CODE>", text)
    msg = re.search(r"<MESSAGE>(.*?)</MESSAGE>", text, flags=re.S)
    if code:
        detail = f"{code.group(1)} {msg.group(1).strip() if msg else ''}"
    else:
        detail = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)).strip()[:300] or "(빈 응답)"
    hint = ""
    if "INFO-100" in detail or "인증키" in detail:
        hint = "\n  → 서울 열린데이터광장(data.seoul.go.kr) 일반 인증키가 맞는지, 공공데이터포털 키와 바뀌지 않았는지 확인하세요."
    raise RuntimeError(f"{dataset}: JSON 이 아닌 응답 → {detail}{hint}")


def station_items(endpoint, key, **params):
    query = urlencode({"serviceKey": unquote(key), **params})
    root = ElementTree.fromstring(fetch(f"{STATION_API}/{endpoint}?{query}", "OA-15334"))
    code = root.findtext("./msgHeader/headerCd")
    if code != "0":
        raise RuntimeError(f"OA-15334: 응답 코드 {code or '미확인'}")
    return root.findall("./msgBody/itemList")


def format_time(value):
    value = value.strip()
    if len(value) == 14:
        value = value[8:12]
    elif len(value) == 6:
        value = value[:4]
    if not re.fullmatch(r"[0-2][0-9][0-5][0-9]", value) or int(value[:2]) > 29:
        raise ValueError("OA-15334: 첫차/막차 시간 형식이 유효하지 않습니다.")
    return f"{value[:2]}:{value[2:]}"


def collect_firstlast(key):
    mapping = json.loads((ROOT / "data/mapping.json").read_text(encoding="utf-8"))
    destinations = [entry.get("ars") for entry in mapping["destinations"].values()]
    stations = {"02173", "02174", "01023", mapping["hub"].get("ars"), *destinations}
    stop_routes = defaultdict(dict)
    for row in read_csv(RAW / "route_stops.csv"):
        name = row["노선명"]
        if row["ARS_ID"] in stations and re.fullmatch(r"N\d+", name):
            stop_routes[row["ARS_ID"]][row["ROUTE_ID"]] = name

    rows = []
    for ars, routes in sorted(stop_routes.items()):
        metadata = station_items("getRouteByStation", key, arsId=ars)
        headways = {item.findtext("busRouteId"): item.findtext("term", "").strip()
                    for item in metadata}
        for route_id, name in sorted(routes.items()):
            items = station_items("getBustimeByStation", key, arsId=ars, busRouteId=route_id)
            for item in items:
                rows.append((name, format_time(item.findtext("firstBusTm", "")),
                             format_time(item.findtext("lastBusTm", "")),
                             headways.get(route_id, ""), ars))
    if not rows:
        raise RuntimeError("OA-15334: 저장할 심야버스 운행시각이 없습니다.")
    write_csv(RAW / "firstlast.csv", ("노선명", "첫차", "막차", "배차간격", "ARS"), rows)
    print(f"OA-15334: {len(rows)}행 저장")


OWL_EXCLUDE = {"N6000", "N6001", "N6002", "N6701", "N6703"}   # 공항 심야버스


def collect_firstlast_all(key, every=4):
    """서울 올빼미버스 전 노선: 노선마다 정류장 every 개마다 한 곳(+ 종점, 동대문 기준 정류소)의 첫차·막차.
    앱은 가장 가까운 '시각 아는 정류장'에서 거리만큼 밀어 추정하므로 4곳마다(약 1.5km) 있으면 충분하고,
    호출 수를 공공데이터포털 하루 한도(1,000건) 안으로 줄임. 정류장 하나가 실패해도 나머지는 계속."""
    import time
    mapping = json.loads((ROOT / "data/mapping.json").read_text(encoding="utf-8"))
    base = {"02173", "02174", "01023", mapping["hub"].get("ars"),
            *(e.get("ars") for e in mapping["destinations"].values())}
    by_route = defaultdict(list)
    for row in read_csv(RAW / "route_stops.csv"):
        name = row["노선명"]
        if re.fullmatch(r"N\d+", name) and name not in OWL_EXCLUDE:
            by_route[(row["ROUTE_ID"], name)].append(row)
    rows, fails, calls = [], 0, 0
    for (route_id, name), stops in sorted(by_route.items(), key=lambda kv: kv[0][1]):
        stops.sort(key=lambda r: int(r["순번"]))
        picks = {i for i in range(0, len(stops), every)} | {len(stops) - 1}
        picks |= {i for i, r in enumerate(stops) if r["ARS_ID"] in base}
        term, asked = "", False
        seen = set()
        for i in sorted(picks):
            ars = stops[i]["ARS_ID"]
            if not re.fullmatch(r"\d{5}", ars or "") or ars in seen:
                continue
            seen.add(ars)
            try:
                if not asked:   # 배차간격: 노선당 한 번
                    asked = True
                    calls += 1
                    term = next((it.findtext("term", "").strip() for it in station_items("getRouteByStation", key, arsId=ars)
                                 if it.findtext("busRouteId") == route_id), "")
                calls += 1
                for it in station_items("getBustimeByStation", key, arsId=ars, busRouteId=route_id):
                    rows.append((name, format_time(it.findtext("firstBusTm", "")),
                                 format_time(it.findtext("lastBusTm", "")), term, ars))
            except (RuntimeError, ValueError, ElementTree.ParseError):
                fails += 1
            time.sleep(0.05)
        print(f"  {name}: 정류장 {len(seen)}곳")
    if not rows:
        raise RuntimeError("OA-15334: 저장할 심야버스 운행시각이 없습니다.")
    rows = [r[:3] + (r[3] or "30",) + r[4:] for r in rows]
    write_csv(RAW / "firstlast.csv", ("노선명", "첫차", "막차", "배차간격", "ARS"), sorted(set(rows)))
    print(f"OA-15334 전 노선: {len(set(rows))}행 저장, 호출 {calls}번, 실패 {fails}곳")


def collect_firstlast_fill(key, max_calls=900):
    """올빼미버스 14개 노선의 '모든' 정류장 첫차·막차를 하루 한도 안에서 나눠 받아 채움(이어 받기).
    이미 받은 (노선, ARS)는 건너뛰고, 두 번 실패한 정류장은 포기 목록에 남김. 진행 상황은 firstlast_progress.json."""
    import time
    path, fpath = RAW / "firstlast.csv", RAW / "firstlast_failed.csv"
    have = {(r["노선명"], r["ARS"]): r for r in read_csv(path)} if path.exists() else {}
    failed = {(r["노선명"], r["ARS"]): int(r["횟수"]) for r in read_csv(fpath)} if fpath.exists() else {}
    terms = {}
    for (name, _), r in have.items():
        if r.get("배차간격"):
            terms.setdefault(name, r["배차간격"])
    by_route = defaultdict(list)
    for row in read_csv(RAW / "route_stops.csv"):
        name = row["노선명"]
        if re.fullmatch(r"N\d+", name) and name not in OWL_EXCLUDE and re.fullmatch(r"\d{5}", row["ARS_ID"] or ""):
            by_route[(row["ROUTE_ID"], name)].append(row)
    todo, total = [], set()
    for (route_id, name), stops in sorted(by_route.items(), key=lambda kv: kv[0][1]):
        for r in sorted(stops, key=lambda r: int(r["순번"])):
            k = (name, r["ARS_ID"])
            if k in total:
                continue
            total.add(k)
            if k not in have and failed.get(k, 0) < 2:
                todo.append((route_id, name, r["ARS_ID"]))
    todo.sort(key=lambda t: failed.get((t[1], t[2]), 0))   # 처음 받는 정류장 먼저, 한 번 실패한 곳은 뒤에 다시
    calls = got = streak = 0
    for route_id, name, ars in todo:
        if calls >= max_calls:
            break
        try:
            if name not in terms:
                calls += 1
                terms[name] = next((it.findtext("term", "").strip() for it in station_items("getRouteByStation", key, arsId=ars)
                                    if it.findtext("busRouteId") == route_id), "") or "30"
            calls += 1
            items = station_items("getBustimeByStation", key, arsId=ars, busRouteId=route_id)
            row = None
            for it in items:
                row = {"노선명": name, "첫차": format_time(it.findtext("firstBusTm", "")),
                       "막차": format_time(it.findtext("lastBusTm", "")), "배차간격": terms[name], "ARS": ars}
            if not row:
                raise RuntimeError("OA-15334: 빈 응답")
            have[(name, ars)] = row
            failed.pop((name, ars), None)
            got += 1
            streak = 0
        except (RuntimeError, ValueError, ElementTree.ParseError) as exc:
            streak += 1 if not failed.get((name, ars)) else 0   # 다시 시도한 곳의 실패는 한도 판단에 안 셈
            if streak >= 10:
                break   # 연달아 10번 실패 = 하루 한도 초과·장애로 보고 멈춤(이번 실패는 포기 횟수에 안 셈)
            failed[(name, ars)] = failed.get((name, ars), 0) + 1
            continue
        time.sleep(0.05)
    rows = sorted((r["노선명"], r["첫차"], r["막차"], r["배차간격"], r["ARS"]) for r in have.values())
    write_csv(path, ("노선명", "첫차", "막차", "배차간격", "ARS"), rows)
    write_csv(fpath, ("노선명", "ARS", "횟수"), sorted((n, a, c) for (n, a), c in failed.items()))
    done = sum(1 for k in total if k in have)
    gave_up = sum(1 for k in total if k not in have and failed.get(k, 0) >= 2)
    left = len(total) - done - gave_up
    (RAW / "firstlast_progress.json").write_text(json.dumps(
        {"total": len(total), "done": done, "gave_up": gave_up, "left": left, "complete": left == 0},
        ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"OA-15334 채우기: 이번에 {got}곳 받음(호출 {calls}번) · 전체 {len(total)} 중 {done} 완료, 포기 {gave_up}, 남음 {left}")


def collect_boardings(key, month):
    rows = read_csv(RAW / "ddm_night_boarding_monthly.csv")
    stations = {row["ars"].zfill(5) for row in rows}
    if len(stations) != 20:
        raise ValueError(f"기준 정류소 20개 필요 (현재 {len(stations)}개)")
    totals = defaultdict(lambda: [0] * len(HOURS))
    start = 1
    while True:
        url = f"{BOARDINGS_API}/{quote(key, safe='')}/json/CardBusTimeNew/{start}/{start + 999}/{month}/"
        response = parse_api_json(fetch(url, "OA-12913"), key, "OA-12913")
        result = response.get("CardBusTimeNew", response)
        code = result.get("RESULT", {}).get("CODE")
        if code == "INFO-200" and start == 1:
            print(f"OA-12913: {month} 자료 미공개 또는 조회 결과 없음")
            return
        if code != "INFO-000":
            raise RuntimeError(f"OA-12913: 응답 코드 {code or '미확인'}")
        batch = result["row"]
        if not batch:
            raise RuntimeError("OA-12913: 페이지가 비어 있습니다.")
        for row in batch:
            ars = str(row["STOPS_ARS_NO"]).split(".")[0].zfill(5)
            if ars in stations:
                for index, column in enumerate(BOARDING_COLUMNS):
                    totals[ars][index] += int(float(row[column]))
        start += len(batch)
        if start > int(result["list_total_count"]):
            break
    if set(totals) != stations:
        missing = ", ".join(sorted(stations - set(totals)))
        raise RuntimeError(f"OA-12913: 대상 정류소 중 집계 누락: {missing}")
    records = [(month, ars, *totals[ars]) for ars in sorted(totals)]
    write_csv(RAW / "ddm_boarding_hourly_api_check.csv",
              ("ym", "ars", *(f"on{h:02d}" for h in HOURS)), records)
    print(f"OA-12913: 대상 정류소 {len(records)}/{len(stations)}행 저장")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", choices=("firstlast", "firstlast_all", "firstlast_fill", "boardings"))
    parser.add_argument("--max-calls", type=int, default=900, help="firstlast_fill: 이번 실행 최대 호출 수")
    parser.add_argument("--every", type=int, default=4, help="firstlast_all: 정류장 몇 곳마다 한 곳")
    parser.add_argument("--month", default="202611", help="boardings 조회 월, YYYYMM")
    args = parser.parse_args()
    import sys
    sys.path.insert(0, str(ROOT))
    from jibeuro import envfile
    envfile.load()  # 프로젝트 .env 의 키를 읽음 (이미 설정된 환경변수가 우선)
    name = "DATA_GO_KR_KEY" if args.dataset.startswith("firstlast") else "SEOUL_API_KEY"
    key = os.environ.get(name, "").strip()
    if not key:
        parser.exit(2, f"{name} 환경변수를 설정하세요.\n")
    try:
        if args.dataset == "firstlast":
            collect_firstlast(key)
        elif args.dataset == "firstlast_fill":
            collect_firstlast_fill(key, max(1, args.max_calls))
        elif args.dataset == "firstlast_all":
            collect_firstlast_all(key, max(1, args.every))
        elif re.fullmatch(r"[0-9]{4}(0[1-9]|1[0-2])", args.month):
            collect_boardings(key, args.month)
        else:
            parser.error("--month는 YYYYMM 형식이어야 합니다.")
    except (RuntimeError, ValueError, KeyError, OSError, ElementTree.ParseError) as exc:
        # 네트워크 예외의 원문에는 인증키가 포함된 요청 URL이 들어갈 수 있다.
        if isinstance(exc, (RuntimeError, ValueError)) and str(exc).startswith(("OA-", "기준 정류소")):
            parser.exit(1, f"{exc}\n")
        parser.exit(1, f"수집 실패 ({type(exc).__name__}). 입력 파일 및 API 응답을 확인하세요.\n")


if __name__ == "__main__":
    main()
