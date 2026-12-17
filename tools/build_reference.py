"""실데이터 투입: data/raw/ 의 열린데이터 파일 → data/reference.json 의 좌표·노선 경로·첫막차 갱신.

  python tools/build_reference.py            # 바뀔 내용만 보여 줌 (파일은 그대로)
  python tools/build_reference.py --write    # reference.json 갱신 (이전 파일은 reference.json.bak)

넣을 파일 (data/raw/, CSV·XLSX 모두 가능, 열 이름은 아래 후보 중 하나면 됨 — data/raw/README.md 참고)
  stops.*       OA-15067 버스정류소 위치정보      ARS 번호, X(경도), Y(위도)
  route_stops.* OA-1095  노선별 정류소 정보       노선명, 순번, ARS 번호, X, Y
  firstlast.*   OA-15334 첫차/막차 (API 결과 저장)  노선명, 첫차, 막차, [배차간격]
연결표: data/mapping.json (장소 id ↔ ARS 번호, 목적지별 노선). null 인 항목은 예시값 유지.
"""
import csv
import glob
import json
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")
REF = os.path.join(ROOT, "data", "reference.json")
MAP = os.path.join(ROOT, "data", "mapping.json")

ALIAS = {
    "ars": ["ARS-ID", "ARS_ID", "ARS번호", "정류소번호", "ARS", "arsId", "버스정류장ARS번호", "stId_ars"],
    "x": ["X좌표", "X", "GPS_X", "gpsX", "경도", "crdntX", "posX", "x"],
    "y": ["Y좌표", "Y", "GPS_Y", "gpsY", "위도", "crdntY", "posY", "y"],
    "route": ["노선명", "ROUTE", "busRouteNm", "rtNm", "노선번호", "노선"],
    "seq": ["순번", "SEQ", "seq", "정류소순번", "순서"],
    "first": ["첫차", "첫차시간", "firstBusTm", "firstTm", "FIRST_TM", "첫차예정시간"],
    "last": ["막차", "막차시간", "lastBusTm", "lastTm", "LAST_TM", "막차예정시간"],
    "name": ["정류소명", "정류장명", "STOPS_NM", "stNm", "stationNm"],
    "headway": ["배차간격", "term", "TERM", "배차간격(분)"],
}


def read_table(stem):
    files = sorted(glob.glob(os.path.join(RAW, stem + ".*")))
    if not files:
        return None, None
    path = files[0]
    if path.lower().endswith((".xlsx", ".xls")):
        try:
            import openpyxl
        except ImportError:
            sys.exit(f"{path}: XLSX 를 읽으려면 pip install openpyxl (또는 CSV 로 저장해 넣기)")
        ws = openpyxl.load_workbook(path, read_only=True, data_only=True).active
        rows = list(ws.iter_rows(values_only=True))
        head = [str(h).strip() for h in rows[0]]
        return [dict(zip(head, ["" if v is None else str(v) for v in r])) for r in rows[1:]], path
    for enc in ("utf-8-sig", "cp949"):
        try:
            with open(path, encoding=enc) as f:
                return [{k.strip(): (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(f)], path
        except UnicodeDecodeError:
            continue
    sys.exit(f"{path}: 인코딩을 알 수 없어요 (UTF-8 또는 CP949)")


def col(rows, key):
    if not rows:
        return None
    for name in ALIAS[key]:
        if name in rows[0]:
            return name
    return None


def ars5(v):
    v = str(v).strip().split(".")[0]
    return v.zfill(5) if v.isdigit() else v


def hhmm(v):
    v = str(v).strip().replace(":", "")
    if len(v) >= 12:      # 20231127233000 형식
        v = v[8:12]
    v = v.zfill(4)[:4]
    return f"{v[:2]}:{v[2:]}" if v.isdigit() else None


def main(write=False):
    ref = json.load(open(REF, encoding="utf-8"))
    mp = json.load(open(MAP, encoding="utf-8"))
    changes, missing = [], []

    stops, sp = read_table("stops")
    coord, names = {}, {}
    if stops:
        a, x, y = col(stops, "ars"), col(stops, "x"), col(stops, "y")
        if not (a and x and y):
            sys.exit(f"{sp}: ARS·X·Y 열을 못 찾았어요. 열 이름: {list(stops[0])[:12]}")
        coord = {ars5(r[a]): [round(float(r[y]), 6), round(float(r[x]), 6)] for r in stops if r[a] and r[x] and r[y]}
        nc = col(stops, "name")
        names = {ars5(r[a]): r[nc] for r in stops if nc and r[a] and r.get(nc)}
        print(f"정류소 위치 {len(coord)}개 ← {os.path.basename(sp)}")
    else:
        missing.append("stops.* (OA-15067)")

    def set_coord(obj, label, ars):
        if not ars:
            return
        c = coord.get(ars5(ars))
        if not c:
            missing.append(f"{label}: ARS {ars} 가 정류소 위치 파일에 없음")
        elif c != obj.get("coord"):
            changes.append(f"{label} 좌표 {obj.get('coord')} → {c}")
            obj["coord"] = c

    hub_ars = (mp.get("hub") or {}).get("ars")
    set_coord(ref["hub"], "DDP 환승 정류장", hub_ars)
    for p in ref["pickup_points"]:
        v = mp.get("pickup_points", {}).get(p["id"])
        set_coord(p, f"승차 지점 {p['id']}", v.get("ars") if isinstance(v, dict) else v)
    dmap = mp.get("destinations", {})
    for d in ref["destinations"]:
        set_coord(d, f"목적지 {d['id']}", (dmap.get(d["id"]) or {}).get("ars"))

    rs, rp = read_table("route_stops")
    if rs:
        rc, sc, ac, xc, yc = col(rs, "route"), col(rs, "seq"), col(rs, "ars"), col(rs, "x"), col(rs, "y")
        seqs = {}
        for r in rs:
            seqs.setdefault(r[rc], []).append((float(r[sc] or 0), ars5(r[ac]), r.get(xc), r.get(yc)))
        for d in ref["destinations"]:
            dm = dmap.get(d["id"]) or {}
            route = (dm.get("routes") or [d["route"]])[0]
            seq = sorted(seqs.get(route, []))
            ids = [s[1] for s in seq]
            board = dm.get("board_ars") or hub_ars  # 타는 정류소 (없으면 환승 거점)
            if not (board and dm.get("ars") and ars5(board) in ids and ars5(dm["ars"]) in ids):
                missing.append(f"{d['id']}: 노선 {route} 정차 순서에서 타는(board_ars)·내리는(ars) 정류소를 못 찾음 (mapping.json 확인)")
                continue
            i, j = ids.index(ars5(board)), ids.index(ars5(dm["ars"]))
            if i > j:
                missing.append(f"{d['id']}: 노선 {route} 에서 내리는 정류소가 타는 곳보다 앞 순번 (반대 방향일 수 있음)")
                continue
            if dm.get("board_ars") and coord.get(ars5(board)) and d.get("board_coord") != coord[ars5(board)]:
                d["board_coord"] = coord[ars5(board)]
                if names.get(ars5(board)):
                    d["board_stop_name"] = names[ars5(board)]
                changes.append(f"{d['id']} 버스 타는 정류소 {board} 좌표 반영")
            part = seq[i:j + 1]
            path = [[round(float(s[3]), 6), round(float(s[2]), 6)] for s in part if s[2] and s[3]]
            if path:
                changes.append(f"{d['id']} 버스 경로: 정류소 {len(path)}개 ({route})")
                d["bus_path"] = path
                old_route = d.get("route")
                d["route"] = route
                # 목적지 노선 목록: 심야(N…) 노선은 연결표 것으로 바꾸고 주간 예시(D-…)는 유지
                mroutes = dm.get("routes") or [route]
                new_routes = mroutes + [r for r in d.get("routes", []) if not r.startswith("N") and r not in mroutes]
                if new_routes != d.get("routes"):
                    changes.append(f"{d['id']} 노선 {d.get('routes')} → {new_routes}")
                    d["routes"] = new_routes
                tts = ref.setdefault("bus_timetables", {})
                for r in mroutes:
                    if r not in tts:  # 첫막차(OA-15334)가 오기 전까지 예전 노선 시각표를 임시로 씀
                        base = dict(tts.get(old_route) or {"first": "23:30", "last": "03:50", "headway_min": 30})
                        base.update({"label": f"심야버스 {r}", "source": "예시 (OA-15334 첫막차 반영 전)"})
                        tts[r] = base
                        changes.append(f"{r} 시각표 임시값 추가 (예시)")
                if names.get(ars5(dm["ars"])) and d.get("stop_name") != names[ars5(dm["ars"])]:
                    changes.append(f"{d['id']} 하차 정류소 {d.get('stop_name')} → {names[ars5(dm['ars'])]}")
                    d["stop_name"] = names[ars5(dm["ars"])]
    else:
        missing.append("route_stops.* (OA-1095 노선별 정류소)")

    fl, fp = read_table("firstlast")
    if fl:
        rc, fc, lc, hc = col(fl, "route"), col(fl, "first"), col(fl, "last"), col(fl, "headway")
        tts = ref.setdefault("bus_timetables", {})
        # 같은 노선이라도 정류소마다 시각이 다르므로, ARS 열이 있으면 그 노선을 타는 정류소 행만 씀
        # (목적지의 board_ars, 없으면 환승 거점 hub.ars)
        ac = col(fl, "ars")
        if ac and hub_ars:
            board_of = {}
            for d in ref["destinations"]:
                dm = dmap.get(d["id"]) or {}
                for rt in dm.get("routes") or d.get("routes") or [d.get("route")]:
                    board_of.setdefault(rt, ars5(dm.get("board_ars") or hub_ars))
            fl = [r for r in fl if ars5(r[ac]) == board_of.get(r[rc], ars5(hub_ars))]
            if not fl:
                missing.append("firstlast.*: 타는 정류소(board_ars/hub.ars) 행이 없음")
        for r in fl:
            name = r[rc]
            if name not in tts:
                continue
            f, l = hhmm(r[fc]), hhmm(r[lc])
            if not (f and l):
                continue
            tt = tts[name]
            new = {**tt, "first": f, "last": l}
            new.pop("times", None)
            if hc and r.get(hc):
                new["headway_min"] = int(float(r[hc]))
            new.setdefault("headway_min", 30)
            new["source"] = "OA-15334"
            if new != tt:
                changes.append(f"{name} 첫차 {f} · 막차 {l} · 배차 {new['headway_min']}분")
                tts[name] = new
    else:
        missing.append("firstlast.* (OA-15334 첫차/막차)")

    print("\n바뀌는 항목:" if changes else "\n바뀌는 항목 없음")
    for c in changes:
        print("  -", c)
    if missing:
        print("\n아직 예시값인 항목 / 확인 필요:")
        for m in missing:
            print("  -", m)
    if write and changes:
        shutil.copy(REF, REF + ".bak")
        json.dump(ref, open(REF, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print(f"\n저장: {REF} (이전: reference.json.bak)")
    elif changes:
        print("\n반영하려면: python tools/build_reference.py --write")
    return changes, missing


if __name__ == "__main__":
    main(write="--write" in sys.argv)
