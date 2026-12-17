"""서울시 노선정보조회 getRoutePath: 심야버스 노선의 실제 도로 모양(좌표 목록)을 받습니다.

키: DATA_GO_KR_KEY (공공데이터포털 '서울특별시_노선정보조회 서비스' 활용신청 필요). 키는 출력하지 않습니다.
저장: data/raw/route_path/<노선ID>.json  ([[위도, 경도], ...])
노선: route_stops.csv 의 올빼미버스 전 노선(공항 노선 제외) + firefly_routes.json 의 반딧불이버스
  python tools/collect/collect_route_path.py
"""
import csv
import json
import os
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlencode
from urllib.request import urlopen
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[2]
API = "http://ws.bus.go.kr/api/rest/busRouteInfo/getRoutePath"


def main():
    key = os.environ.get("DATA_GO_KR_KEY", "").strip()
    if not key:
        sys.exit("DATA_GO_KR_KEY 환경변수를 설정하세요.")
    # 귀가 안내에 쓰는 모든 심야 노선: 올빼미버스(N+숫자, 공항 노선 제외)와 반딧불이버스
    airport = {"N6000", "N6001", "N6002", "N6701", "N6703"}
    ids = {}
    with (ROOT / "data" / "raw" / "route_stops.csv").open(encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            n = r["노선명"]
            if n.startswith("N") and n[1:].isdigit() and n not in airport:
                ids[n] = r["ROUTE_ID"]
    ff = ROOT / "data" / "raw" / "firefly_routes.json"
    if ff.exists():
        for r in json.loads(ff.read_text(encoding="utf-8")):
            if r.get("route_id"):
                ids[r["name"]] = str(r["route_id"])
    out_dir = ROOT / "data" / "raw" / "route_path"
    out_dir.mkdir(parents=True, exist_ok=True)
    ok = 0
    for name, rid in sorted(ids.items()):
        url = f"{API}?{urlencode({'serviceKey': unquote(key), 'busRouteId': rid})}"
        try:
            with urlopen(url, timeout=30) as r:
                root = ElementTree.fromstring(r.read())
        except (HTTPError, URLError, OSError, ElementTree.ParseError) as e:
            print(f"{name}: 요청 실패 ({type(e).__name__})")
            continue
        code, msg = root.findtext("./msgHeader/headerCd"), root.findtext("./msgHeader/headerMsg")
        pts = [[round(float(it.findtext("gpsY")), 6), round(float(it.findtext("gpsX")), 6)]
               for it in root.findall("./msgBody/itemList") if it.findtext("gpsX") and it.findtext("gpsY")]
        if not pts:
            print(f"{name}: 결과 없음 (headerCd={code}, {msg})")
            continue
        (out_dir / f"{rid}.json").write_text(json.dumps(pts, separators=(",", ":")), encoding="utf-8")
        print(f"{name} ({rid}): {len(pts)}개 좌표 저장")
        ok += 1
    if not ok:
        sys.exit("저장한 노선이 없습니다. 활용신청 승인(보통 1시간 안팎)을 확인하세요.")


if __name__ == "__main__":
    main()
