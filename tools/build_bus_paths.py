"""심야버스 실제 노선 정류장 순서(및 노선 모양)로 방향별 버스 경로를 만듭니다.

입력
  data/raw/route_stops.csv              노선별 정류소 순번·좌표 (이미 수집됨)
  data/raw/route_path/<노선ID>.json     서울시 노선정보조회 getRoutePath 결과(있으면 도로 모양으로 그림)
출력
  data/derived/bus_paths.json           {destination_id: {route, route_id, stops:[{seq,name,coord}], dest_index, path:[[lat,lng]...]}}
stops 는 승차 정류장부터 대표 하차 정류장을 지나 회차 전까지(최대 25개). 사용자가 고른 도착지에 가장 가까운 정류장에서 내리게 할 때 씁니다.
  python tools/build_bus_paths.py
"""
import csv
import json
import math
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXTRA_STOPS = 25


def dm(a, b):
    return math.hypot((a[0] - b[0]) * 111_000, (a[1] - b[1]) * 111_000 * math.cos(math.radians(a[0])))


def nearest(path, c, lo=0):
    return min(range(lo, len(path)), key=lambda i: dm(path[i], c))


def build():
    ref = json.load(open(os.path.join(ROOT, "data", "reference.json"), encoding="utf-8"))
    rows = list(csv.DictReader(open(os.path.join(ROOT, "data", "raw", "route_stops.csv"), encoding="utf-8-sig")))
    out = {}
    for d in ref["destinations"]:
        rs = sorted((r for r in rows if r["노선명"] == d["route"]), key=lambda r: int(r["순번"]))
        if not rs:
            continue
        pts = [{"seq": int(r["순번"]), "name": r["정류소명"], "ars": r["ARS_ID"], "coord": [round(float(r["Y좌표"]), 6), round(float(r["X좌표"]), 6)]} for r in rs]
        bs = [i for i, p in enumerate(pts) if p["name"] == d["board_stop_name"]]
        es = [i for i, p in enumerate(pts) if p["name"] == d["stop_name"]]
        pairs = [(b, e) for b in bs for e in es if e > b]
        if not pairs:
            continue
        b, e = min(pairs, key=lambda x: x[1] - x[0])
        seg = pts[b:min(len(pts), e + EXTRA_STOPS + 1)]
        far = max(range(len(seg)), key=lambda i: dm(seg[i]["coord"], seg[0]["coord"]))   # 회차 지점에서 자름
        seg = seg[:max(far, e - b) + 1]
        path = [p["coord"] for p in seg]
        rp = os.path.join(ROOT, "data", "raw", "route_path", f"{rs[0]['ROUTE_ID']}.json")
        if os.path.exists(rp):   # 도로 모양: 승차 정류장 → 마지막 정류장 구간만
            geo = json.load(open(rp, encoding="utf-8"))
            i0 = nearest(geo, path[0])
            i1 = nearest(geo, path[-1], i0)
            if i1 > i0 + 2:
                path = geo[i0:i1 + 1]
        out[d["id"]] = {"route": d["route"], "route_id": rs[0]["ROUTE_ID"], "stops": seg, "dest_index": e - b,
                        "path": path, "path_source": "getRoutePath" if os.path.exists(rp) else "정류장 순서"}
    dst = os.path.join(ROOT, "data", "derived", "bus_paths.json")
    json.dump(out, open(dst, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    for k, v in out.items():
        print(k, v["route"], len(v["stops"]), "stops, dest at", v["dest_index"], v["path_source"], len(v["path"]), "pts")


if __name__ == "__main__":
    build()
