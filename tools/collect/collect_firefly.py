"""반딧불이버스(2026-11-26 운행 시작) 노선의 정류소 순서·좌표·첫차·막차·배차간격을 받습니다.

키: DATA_GO_KR_KEY (공공데이터포털 '서울특별시_노선정보조회 서비스'). 키는 출력하지 않습니다.
저장: data/raw/firefly_routes.json  [{name, route_id, first, last, term, stops: [{seq, ars, name, coord, begin, last, direction}]}]
  python tools/collect/collect_firefly.py [--search 반딧불]
"""
import argparse
import json
import os
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlencode
from urllib.request import urlopen
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[2]
BASE = "http://ws.bus.go.kr/api/rest/busRouteInfo/"


def call(key, op, **params):
    url = f"{BASE}{op}?{urlencode({'serviceKey': unquote(key), **params})}"
    try:
        with urlopen(url, timeout=30) as r:
            root = ElementTree.fromstring(r.read())
    except (HTTPError, URLError, OSError, ElementTree.ParseError) as e:
        raise RuntimeError(f"{op}: 요청 실패 ({type(e).__name__})") from None
    code, msg = root.findtext("./msgHeader/headerCd"), root.findtext("./msgHeader/headerMsg")
    items = [{c.tag: (c.text or "").strip() for c in it} for it in root.findall("./msgBody/itemList")]
    print(f"{op}: headerCd={code} {msg} · {len(items)}건")
    return items


def hhmm(v):
    """'20261126232000' 또는 '2320' 또는 '23:20' → '23:20'"""
    d = "".join(ch for ch in (v or "") if ch.isdigit())
    if len(d) >= 12:
        d = d[8:12]
    return f"{d[:2]}:{d[2:4]}" if len(d) >= 4 else ""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--search", default="반딧불")
    args = ap.parse_args()
    key = os.environ.get("DATA_GO_KR_KEY", "").strip()
    if not key:
        sys.exit("DATA_GO_KR_KEY 환경변수를 설정하세요.")
    try:
        found = call(key, "getBusRouteList", strSrch=args.search)
    except RuntimeError as e:
        sys.exit(str(e))
    out = []
    for r in found:
        name, rid = r.get("busRouteNm", ""), r.get("busRouteId", "")
        print(f"  노선 {name} ({rid}) 필드: {sorted(r)}")
        print("   ", {k: r[k] for k in ("stStationNm", "edStationNm", "firstBusTm", "lastBusTm", "term", "routeType") if k in r})
        try:
            stops = call(key, "getStaionByRoute", busRouteId=rid)
        except RuntimeError as e:
            print(f"  {name}: {e}")
            continue
        if stops:
            print("   정류소 필드:", sorted(stops[0]))
        rows = []
        for s in stops:
            try:
                coord = [round(float(s["gpsY"]), 6), round(float(s["gpsX"]), 6)]
            except (KeyError, ValueError):
                continue
            rows.append({"seq": int(s.get("seq") or len(rows) + 1), "ars": (s.get("arsId") or s.get("stationNo") or "").zfill(5),
                         "name": s.get("stationNm", ""), "coord": coord, "begin": hhmm(s.get("beginTm")), "last": hhmm(s.get("lastTm")),
                         "direction": s.get("direction", ""), "turn": s.get("transYn", "")})
        rows.sort(key=lambda x: x["seq"])
        out.append({"name": name, "route_id": rid, "first": hhmm(r.get("firstBusTm")), "last": hhmm(r.get("lastBusTm")),
                    "term": r.get("term", ""), "start": r.get("stStationNm", ""), "end": r.get("edStationNm", ""), "stops": rows})
        print(f"  {name}: 정류소 {len(rows)}곳, 첫차 {out[-1]['first']} 막차 {out[-1]['last']} 배차 {out[-1]['term']}분")
        for s in rows[:3] + rows[-2:]:
            print("     ", s["seq"], s["ars"], s["name"], s["begin"], s["last"], s["direction"])
    if not out:
        sys.exit(f"'{args.search}' 노선을 찾지 못했습니다.")
    path = ROOT / "data" / "raw" / "firefly_routes.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"저장: {path.relative_to(ROOT)} 노선 {len(out)}개")


if __name__ == "__main__":
    main()
