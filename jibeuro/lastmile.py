"""출발지·도착지 맞춤: 진단 결과(시범 거점 → 심야버스 방향 대표 정류장)를 사용자가 고른 실제 장소에 맞춥니다.

- origin {name, coord}: 근무지 검색·지도 선택·현재 위치. 첫 도보 구간을 그 위치에서 시작하게 고침.
- place  {name, coord}: 실제로 가려는 곳(집 등). 버스·직행 구간은 경로에서 그곳과 가장 가까운 지점에서 내리고,
  그다음 '도보'(1.5km 이하) 또는 '택시'(그 이상) 마지막 구간을 붙여 도착 시각을 다시 계산.
도보·택시·셔틀 구간은 카카오 길찾기(routing.py, KAKAO_REST_KEY)로 도로를 따라 그리고 시간을 잽니다.
키가 없거나 실패하면 직선거리 × 1.3(도보) / 1.4(차) 근사로 대체하고 leg["approx"]=True 로 표시합니다.
"""
import math

from . import routing
from . import timeutil as T

WALK_M_PER_MIN = 70
TAXI_M_PER_MIN = 400      # 심야 평균 약 24km/h
WALK_MAX_M = 1500


def dist_m(a, b):
    dy = (a[0] - b[0]) * 111_000
    dx = (a[1] - b[1]) * 111_000 * math.cos(math.radians(a[0]))
    return math.hypot(dx, dy)


def _pt(v):
    try:
        lat, lng = float(v[0]), float(v[1])
    except (TypeError, ValueError, IndexError):
        return None
    return [lat, lng] if 33 <= lat <= 39 and 124 <= lng <= 132 else None


def parse_place(v):
    """{'name':..., 'coord':[lat,lng]} 만 받아들임(그 외는 None)."""
    if not isinstance(v, dict):
        return None
    c = _pt(v.get("coord"))
    if not c:
        return None
    return {"name": str(v.get("name") or "고른 위치")[:40], "coord": c}


def nearest_destination(ref, coord):
    """목적지 좌표에서 가장 가까운 심야버스 하차 방향과 거리(m). 노선 경로 위 점까지 잰다(화면과 같은 기준)."""
    best, bd = None, float("inf")
    for d in ref.get("destinations", []):
        pts = [d["coord"]] + list(d.get("bus_path") or [])
        m = min(dist_m(c, coord) for c in pts)
        if m < bd:
            best, bd = d, m
    return best, bd


def _path_len(p):
    return sum(dist_m(a, b) for a, b in zip(p, p[1:]))


def walk(a, b):
    """도보 (분, 경로, m, 근사여부)."""
    r = routing.route("walk", [a, b])
    d0 = dist_m(a, b)
    if r and r["path"] and d0 <= 300 and r["m"] > max(2 * d0, d0 + 150):
        r = None   # 가까운 거리인데 길찾기가 블록을 한 바퀴 도는 경우(역 출구·지하 통로 앞): 곧은 길로 어림
    if r and r["path"]:
        return max(1, math.ceil(r["sec"] / 60)), r["path"], r["m"], False
    d = dist_m(a, b)
    return max(1, math.ceil(d * 1.3 / WALK_M_PER_MIN)), [a, b], round(d * 1.3), True


def walk_minutes(a, b):
    """카카오 도보 길찾기 분. 키가 없거나 실패하면 None (부르는 쪽이 근사값을 씀)."""
    if not routing.available():
        return None
    m, _, _, approx = walk(a, b)
    return None if approx else m


END_WINDOW_M = 150   # 출발·도착 지점에서 이 거리 안의 꺾임만 정리


def _unit(a, b):
    """a → b 방향(동서, 남북) 단위 벡터. 같은 점이면 None."""
    dx = (b[1] - a[1]) * math.cos(math.radians(a[0])) * 111320
    dy = (b[0] - a[0]) * 110540
    n = math.hypot(dx, dy)
    return (dx / n, dy / n) if n > 1 else None


def _straighten_head(path):
    """길찾기가 출발 지점을 옆 골목에 붙여 엉뚱한 쪽으로 나갔다가 큰길로 돌아오는 머리 부분을 곧게 폄.
    처음 가는 방향이 길 따라 150m 앞 지점 방향과 크게 어긋나고, 그 지점이 출발점에서 직선으로 100m도 안 될 때만 손댐."""
    if not path or len(path) < 4:
        return path
    run, j, ahead = 0.0, 0, None
    while j + 1 < len(path):
        step = dist_m(path[j], path[j + 1])
        if run + step >= END_WINDOW_M:   # 길을 따라 정확히 150m 앞 지점
            f = (END_WINDOW_M - run) / step if step else 0
            ahead = [path[j][0] + (path[j + 1][0] - path[j][0]) * f, path[j][1] + (path[j + 1][1] - path[j][1]) * f]
            break
        run += step
        j += 1
    if ahead is None or j < 1:
        return path
    j += 1
    goal = _unit(path[0], ahead)
    first = next((u for u in (_unit(path[0], path[k]) for k in range(1, j)) if u), None)
    if not goal or not first or first[0] * goal[0] + first[1] * goal[1] >= 0.4 or dist_m(path[0], ahead) >= END_WINDOW_M * 0.65:
        return path   # 평범한 모퉁이(직선거리가 충분히 남)는 그대로
    for k in range(1, j + 1):   # 150m 앞 지점과 같은 쪽에 놓인 첫 점부터 이어 붙임
        u = _unit(path[0], path[k])
        if u and u[0] * goal[0] + u[1] * goal[1] >= 0.9 and dist_m(path[0], path[k]) >= 20:
            return [path[0]] + path[k:]
    return path


def straighten_ends(path):
    """출발 쪽과 도착 쪽 양 끝의 꺾임을 정리(지도에 그리는 선만, 시간·거리는 그대로)."""
    head = _straighten_head(path)
    return _straighten_head(head[::-1])[::-1] if head else head


LEAD_START_M = 40     # 경로 첫 점이 승차 지점에서 이 안이면 그 지점의 출발 동선을 씀
LEAD_JOIN_M = 45      # 출발 동선 끝점에서 이 안으로 지나는 점에 이어 붙임
LEAD_WINDOW_M = 1500  # 길찾기 선의 앞부분 이 길이 안에서만 찾음


def _lead_ins():
    try:
        from .reference import load_reference
        return [p["depart_path"] for p in load_reference().get("pickup_points", []) if len(p.get("depart_path") or []) >= 2]
    except Exception:
        return []


def apply_lead_in(path, leads=None):
    """승차 지점 출발 동선 맞춤. 길찾기가 출발점을 큰길 옆 골목에 붙이면 골목을 지그재그로 빠져나가는 선이 그려지는데,
    셔틀은 큰길로 나가므로 reference.json pickup_points[].depart_path(큰길 따라 첫 교차로까지)가 있으면
    길찾기 선이 그 끝점을 지나는 곳까지를 그 동선으로 바꿈. 지도에 그리는 선만 바꾸고 시간·거리는 그대로."""
    if not path or len(path) < 3:
        return path
    for lp in (_lead_ins() if leads is None else leads):
        if dist_m(path[0], lp[0]) > LEAD_START_M:
            continue
        lead_len = sum(dist_m(a, b) for a, b in zip(lp, lp[1:]))
        run, best, best_d = 0.0, None, LEAD_JOIN_M
        for k in range(1, len(path)):
            run += dist_m(path[k - 1], path[k])
            if run > LEAD_WINDOW_M:
                break
            d = dist_m(path[k], lp[-1])
            if d <= best_d and run >= lead_len * 0.8:
                best, best_d = k, d
        if best is not None:
            return [list(c) for c in lp] + path[best + 1:]
        return path
    return path


def drive(pts):
    """차 (분, 경로, m, 근사여부). pts 의 가운데 점은 경유지."""
    r = routing.route("car", pts)
    if r and r["path"]:
        return max(1, math.ceil(r["sec"] / 60)), apply_lead_in(straighten_ends(r["path"])), r["m"], False
    d = sum(dist_m(a, b) for a, b in zip(pts, pts[1:]))
    return max(1, math.ceil(d * 1.4 / TAXI_M_PER_MIN)), list(pts), round(d * 1.4), True


SPUR_GAP_M = 30      # 이 거리 안으로 되돌아오면 같은 자리로 봄
SPUR_MAX_M = 700     # 이보다 짧게 나갔다 돌아온 구간만 잘라 냄


def trim_spurs(path, _depth=0):
    """길찾기 선에서 옆길로 잠깐 들어갔다가 같은 자리로 되돌아오는 가지를 잘라 냄.
    자동차 길찾기는 경유지(정류장 좌표)가 옆 골목이나 반대편 차로에 붙으면 거기까지 들어갔다 나오는데,
    버스는 큰길로 곧장 가므로 지도에 선이 옆으로 튀어 보임."""
    if not path or len(path) < 4:
        return path
    out, i, n = [], 0, len(path)
    while i < n:
        out.append(path[i])
        run, cut, j = 0.0, None, i + 1
        while j < n and run <= SPUR_MAX_M:
            run += dist_m(path[j - 1], path[j])
            if j > i + 1 and run <= SPUR_MAX_M and dist_m(path[i], path[j]) <= SPUR_GAP_M and run > 3 * dist_m(path[i], path[j]) + 40:
                cut = j
            j += 1
        i = cut if cut else i + 1
    if len(out) < n and _depth < 4:   # 가지 안에 또 가지가 있거나 잘라 낸 자리에서 새로 드러난 가지까지
        return trim_spurs(out, _depth + 1)
    return out


def bus_road(stops):
    """정류장 좌표를 이은 버스 노선을 도로 모양으로 (7점씩 끊어 카카오 자동차 길찾기, 실패하면 원래 선)."""
    if not stops or len(stops) < 2 or not routing.available():
        return stops
    out = []
    for i in range(0, len(stops) - 1, 6):
        chunk = stops[i:i + 7]
        if len(chunk) < 2:
            break
        r = routing.route("car", chunk)
        if not r or not r["path"]:
            return stops
        straight = sum(dist_m(a, b) for a, b in zip(chunk, chunk[1:]))
        if r["m"] > straight * 2.2 + 300:   # 정류장 반대편 등으로 크게 돌아가면 이 구간은 정류장 선 유지
            out += chunk if not out else chunk[1:]
        else:
            out += r["path"] if not out else r["path"][1:]
    return trim_spurs(out) or stops


def final_leg(alight, place, start):
    m, path, dist, approx = walk(alight, place["coord"])
    if dist <= WALK_MAX_M * 1.3:
        return {"kind": "walk", "label": f"도보 {m}분", "detail": f"내린 곳 → {place['name']} (약 {dist / 1000:.1f}km)",
                "start": start, "end": T.add(start, m), "minutes": m, "route": None, "path": path, "approx": approx}
    m, path, dist, approx = drive([alight, place["coord"]])
    m += 3   # 택시 잡는 시간
    return {"kind": "taxi", "label": f"택시 약 {m}분", "detail": f"내린 곳 → {place['name']} (약 {dist / 1000:.1f}km, 걷기엔 멀어요)",
            "start": start, "end": T.add(start, m), "minutes": m, "route": None, "path": path, "approx": approx}


def _bus_alight(d, place, last):
    """심야버스: 노선 정류장 중 도착지에 가장 가까운 곳(승차 다음 정류장부터)에서 내림. (경로, 분, 정류장 이름)"""
    stops = d.get("bus_stops") or []
    full = d.get("bus_path_full") or last.get("path") or []
    if len(stops) < 2 or len(full) < 2:
        return None
    k = min(range(1, len(stops)), key=lambda i: dist_m(stops[i]["coord"], place["coord"]))
    j = min(range(len(full)), key=lambda i: dist_m(full[i], stops[k]["coord"]))
    jd = min(range(len(full)), key=lambda i: dist_m(full[i], stops[d.get("bus_dest_index", len(stops) - 1)]["coord"]))
    frac = _path_len(full[:j + 1]) / (_path_len(full[:jd + 1]) or 1)
    return full[:max(j, 1) + 1], max(1, round(last["minutes"] * frac)), stops[k]["name"]


WALK_ALT_MAX_M = 2500     # 도보 경로가 이보다 길면 걷기 안을 내지 않음
WALK_REC_MAX_MIN = 15     # 이 시간 안에 걸어서 닿고 (owner 12-07: 15분)
WALK_TOLERANCE_MIN = 5    # 셔틀·버스보다 늦어도 이만큼까지는 걷기가 낫다고 봄(대기·요금 없음)


def _arr_min(o, start):
    """출발 시각 기준 도착까지 걸린 분(자정 넘김 처리)."""
    return T.diff(o["arrive"], start) if o.get("arrive") and o["arrive"] != "--:--" else None


def walk_beats(walk_min, others):
    """걷기(분)가 다른 안들(도착까지 분)보다 같거나 나으면 True."""
    others = [m for m in others if m is not None]
    if walk_min > WALK_REC_MAX_MIN:
        return False
    return not others or walk_min <= min(others) + WALK_TOLERANCE_MIN


def add_walk_option(diag, origin=None, place=None, ref=None):
    """출발지 → 실제 목적지(없으면 방향 대표 정류장)를 걸어가는 안을 붙이고, 같거나 나으면 걷기를 추천."""
    if not ref:
        return diag
    q = diag["query"]
    wp = next(w for w in ref["workplaces"] if w["id"] == q["workplace_id"])
    dest = next(d for d in ref["destinations"] if d["id"] == q["destination_id"])
    a = (origin or {}).get("coord") or wp["coord"]
    b = (place or {}).get("coord") or dest["coord"]
    to = (place or {}).get("name") or dest.get("stop_name") or dest["name"]
    if dist_m(a, b) * 1.3 > WALK_ALT_MAX_M * 1.5:   # 확실히 먼 곳은 길찾기 호출도 안 함
        return diag
    m, path, dist, approx = walk(a, b)
    if dist > WALK_ALT_MAX_M:
        return diag
    start = q["ready_time"]
    others = [_arr_min(o, start) for o in diag["options"] if o.get("available")]
    opt = {"id": "walk_only", "title": "걸어서 가기", "depart": start, "arrive": T.add(start, m),
           "outdoor_wait_min": 0, "fare": 0, "available": True, "note": f"약 {dist / 1000:.1f}km · 기다릴 필요 없음",
           "legs": [{"kind": "walk", "label": f"도보 {m}분", "detail": f"{(origin or {}).get('name') or wp['name']} → {to}",
                     "start": start, "end": T.add(start, m), "minutes": m, "route": None, "path": path,
                     "approx": approx, "_road": not approx}]}
    diag["options"].insert(0, opt)
    if walk_beats(m, others):
        best = min([x for x in others if x is not None], default=None)
        diag["recommended_option_id"] = "walk_only"
        diag["walk_better"] = True
        diag["headline"] = f"걸어서 {m}분이면 도착해요"
        diag["message"] = (f"{to}까지 걸어가는 게 셔틀·버스({best}분)보다 " + ("빨라요." if m < best else "크게 늦지 않아요.")
                           if best is not None else f"{to}까지 걸어서 {m}분이에요.") + " 합승 셔틀 신청은 필요하지 않아요."
    return diag


def roadify(diag):
    """도보·셔틀 구간을 도로 경로로 (출발지·도착지를 따로 고르지 않아도)."""
    for o in diag.get("options", []):
        for l in o.get("legs") or []:
            p = l.get("path") or []
            if len(p) < 2:
                continue
            if l["kind"] == "walk" and len(p) == 2 and not l.get("_road"):
                m, path, _, approx = walk(p[0], p[-1])
                if not approx:
                    l["path"], l["_road"] = path, True
            elif l["kind"] == "bus" and not l.get("_road"):
                l["path"], l["_road"] = bus_road(p), True
            elif l["kind"] in ("shuttle", "drive") and not l.get("_road"):
                m, path, _, approx = drive([p[0]] + p[1:-1][:5] + [p[-1]] if len(p) <= 7 else [p[0], p[len(p) // 2], p[-1]])
                if not approx:
                    l["path"], l["_road"] = path, True
    return diag


def personalize(diag: dict, origin=None, place=None, ref=None) -> dict:
    dest = None
    if ref:
        dest = next((d for d in ref["destinations"] if d["id"] == diag.get("query", {}).get("destination_id")), None)
    for o in diag.get("options", []):
        legs = o.get("legs") or []
        if not o.get("available") or not legs:
            continue
        if origin and legs[0]["kind"] == "walk" and legs[0].get("path"):
            l = legs[0]
            to = l["path"][-1]
            m, wpath, _, approx = walk(origin["coord"], to)
            l.update(minutes=m, end=T.add(l["start"], m), label=f"도보 {m}분", path=wpath, approx=approx, _road=not approx,
                     detail=f"{origin['name']} → " + l["detail"].split(" → ", 1)[-1])
            if len(legs) > 1 and legs[1]["kind"] == "wait":   # 정류장 대기는 도착 뒤부터
                legs[1].update(start=l["end"], minutes=max(0, T.diff(legs[1]["end"], l["end"])))
                legs[1]["label"] = f"대기 {legs[1]['minutes']}분"
                o["outdoor_wait_min"] = legs[1]["minutes"]
            elif len(legs) > 1 and T.to_min(l["end"]) > T.to_min(legs[1]["start"]):
                o["note"] = ((o.get("note") or "") + " · 걸어가는 시간이 길어 이 시각엔 빠듯해요").strip(" ·")
        if place:
            last = legs[-1]
            path = last.get("path") or []
            ba = _bus_alight(dest, place, last) if (dest and last["kind"] == "bus") else None
            if ba:
                bpath, m, sname = ba
                last.update(path=bpath, minutes=m, end=T.add(last["start"], m),
                            detail=last["detail"].split(" → ")[0] + f" → {sname}")
                fl = final_leg(last["path"][-1], place, last["end"])
                legs.append(fl)
                o["arrive"] = fl["end"]
                o["final"] = {"name": place["name"], "kind": fl["kind"], "minutes": fl["minutes"], "alight": sname}
            elif last["kind"] in ("bus", "drive") and len(path) >= 2:
                i = min(range(len(path)), key=lambda k: dist_m(path[k], place["coord"]))
                i = max(i, 1)
                if i < len(path) - 1:   # 노선 중간에서 내리는 게 더 가까우면 거기서 내림
                    frac = _path_len(path[:i + 1]) / (_path_len(path) or 1)
                    m = max(1, round(last["minutes"] * frac))
                    last.update(path=path[:i + 1], minutes=m, end=T.add(last["start"], m),
                                detail=last["detail"].split(" → ")[0] + f" → {place['name']} 근처 정류장")
                fl = final_leg(last["path"][-1], place, last["end"])
                legs.append(fl)
                o["arrive"] = fl["end"]
                o["final"] = {"name": place["name"], "kind": fl["kind"], "minutes": fl["minutes"]}
    if place:
        diag["place"] = place
    if origin:
        diag["origin"] = origin
    return diag


# ---------------------------------------------------------------------------
# 대중교통 먼저: 서울 올빼미버스 14개 노선(환승 1회)로 기본 경로를 잡고, 셔틀은 약한 고리에만
# ---------------------------------------------------------------------------
NIGHT_FARE = 2500   # 심야버스 기본요금(환승 할인으로 한 번만 계산)


from . import nightbus as _nb


def _plan_legs(p, start_name, t0, target, target_name, real_place):
    """nightbus.plan 결과 → 화면용 구간 목록, 바깥 대기 합계, 도착 시각."""
    legs, waits, cur, here = [], 0, t0, start_name
    for n, s in enumerate(p["segments"]):
        if s["walk_min"]:
            legs.append({"kind": "walk", "label": f"도보 {s['walk_min']}분", "detail": f"{here} → {s['board']}" + (" (건너편 정류장)" if here == s["board"] else ""),
                         "start": cur, "end": T.add(cur, s["walk_min"]), "minutes": s["walk_min"], "route": None,
                         "path": [legs[-1]["path"][-1] if legs else None, s["board_coord"]] if legs else [None, s["board_coord"]]})
            cur = T.add(cur, s["walk_min"])
        w = T.diff(s["depart"], cur)
        if w > 0:
            legs.append({"kind": "wait", "label": f"대기 {w}분", "detail": f"{s['board']}에서 {s['route']} 기다림"
                         + (" (실시간 도착 정보)" if s.get("live") else " (시각 추정)" if s["est"] else ""), "start": cur, "end": s["depart"], "minutes": w, "route": None, "path": []})
            waits += w
        legs.append({"kind": "bus", "label": _nb.label(s["route"]) + (" (환승)" if n else ""),
                     "detail": f"{s['board']} → {s['alight']}", "start": s["depart"], "end": s["arrive"],
                     "minutes": T.diff(s["arrive"], s["depart"]), "route": s["route"], "path": s.get("road") or s["path"],
                     "board": s["board"], "board_coord": s.get("board_coord"), **({"_road": True} if s.get("road") else {})})   # 노선 모양이 있으면 그 선 그대로
        cur, here = s["arrive"], s["alight"]
    alight = p["segments"][-1]["alight_coord"]
    if p["final_m"] > 40:
        fl = final_leg(alight, {"name": target_name, "coord": target}, cur)
        legs.append(fl)
        cur = fl["end"]
    return legs, waits, cur


def _final_info(p, tname):
    return {"name": tname, "kind": "taxi" if p["taxi_km"] else "walk", "minutes": p["final_min"],
            "alight": p["segments"][-1]["alight"], "km": p["taxi_km"] or round(p["final_m"] / 1000, 1)}


def transitize(diag, origin=None, place=None, ref=None, live=False):
    """'버스만'과 '셔틀+버스' 안을 심야버스 전체 경로로 다시 짭니다.
    버스만 = 출발지에서 걸어서 탈 수 있는 N버스(환승 1회)로 끝까지. 셔틀+버스 = 셔틀로 DDP까지 간 뒤 같은 방식.
    live=True(근로자 귀가 진단)일 때만 당일 도착 정보와 반딧불이버스를 씀. 편성 판정(service.route_choice)은 날마다 같은 결과가 나오게 시각표·올빼미버스만."""
    from . import nightbus
    if not ref or not nightbus.routes():
        return diag
    q = diag["query"]
    wp = next(w for w in ref["workplaces"] if w["id"] == q["workplace_id"])
    dest = next(d for d in ref["destinations"] if d["id"] == q["destination_id"])
    hub = ref["hub"]
    target = (place or {}).get("coord") or dest["coord"]
    tname = (place or {}).get("name") or dest.get("stop_name") or dest["name"]
    start = (origin or {}).get("coord") or wp["coord"]
    sname = (origin or {}).get("name") or wp["name"]
    opts = {o["id"]: o for o in diag["options"]}

    bo = opts.get("bus_only")
    p = nightbus.plan(start, q["ready_time"], target, max_board_m=800, walk_fn=walk_minutes, live=live, firefly=live)   # 정류장까지 걷는 시간은 카카오 도보 기준
    if bo is not None:
        if p:
            legs, waits, arr = _plan_legs(p, sname, q["ready_time"], target, tname, place)
            if legs and legs[0]["kind"] == "walk":
                legs[0]["path"][0] = start
            bo.update(title=nightbus.label_many(p["routes"]) + "만 이용", legs=legs, arrive=arr, outdoor_wait_min=waits,
                      fare=nightbus.fare(p["routes"]), available=True, note="", routes=p["routes"],
                      final=_final_info(p, tname))
        else:
            bo.update(title="심야버스만 이용", available=False, legs=[], arrive="--:--", note="이 시각엔 갈 수 있는 심야버스가 없어요")

    st = opts.get("shuttle_transfer")
    sh = next((l for l in (st or {}).get("legs", []) if l["kind"] == "shuttle"), None)
    if st is not None and sh:
        head = st["legs"][:st["legs"].index(sh) + 1]
        p2 = nightbus.plan(hub["coord"], sh["end"], target, max_board_m=500, walk_fn=walk_minutes)
        if p2:
            legs, waits, arr = _plan_legs(p2, hub["name"], sh["end"], target, tname, place)
            if legs and legs[0]["kind"] == "walk":
                legs[0]["path"][0] = hub["coord"]
            st.update(title="합승 셔틀 + 심야버스 " + " → ".join(p2["routes"]), legs=head + legs, arrive=arr,
                      outdoor_wait_min=waits, available=True, routes=p2["routes"], final=_final_info(p2, tname))
        else:
            st.update(title="합승 셔틀 + 심야버스", available=False, legs=[], arrive="--:--", note="셔틀에서 내린 뒤 이어 탈 심야버스가 끊긴 시간이에요")

    # 약한 고리 판단: 버스만으로 바깥 대기가 10분 이상이거나 버스가 없으면 셔틀을 끼움
    bo_ok = bo is not None and bo.get("available")
    st_ok = st is not None and st.get("available")
    gap = bo["outdoor_wait_min"] if bo_ok else 999
    diag["gap_min"] = gap
    first_board = next((l["detail"].split("에서")[0] for l in (bo or {}).get("legs", []) if l["kind"] == "wait"), None)
    if st_ok and gap >= 10 and st["outdoor_wait_min"] <= gap - 5 and (not bo_ok or T.diff(st["arrive"], q["ready_time"]) <= T.diff(bo["arrive"], q["ready_time"]) + 10):
        diag["recommended_option_id"] = "shuttle_transfer"
        diag["headline"] = f"심야버스까지 {gap}분 공백" if gap < 999 else "타고 갈 심야버스가 없어요"
        diag["message"] = (f"버스만 이용하면 {first_board or '정류장'}에서 {gap}분을 기다려야 해요. " if gap < 999 else "") + \
                          f"합승 셔틀로 DDP까지 가면 대기 {st['outdoor_wait_min']}분이에요."
    elif bo_ok:
        diag["recommended_option_id"] = "bus_only"
        diag["headline"] = f"{_nb.label_many(bo.get('routes'))} 타고 갈 수 있어요"
        diag["message"] = f"바깥 대기 {gap}분, {bo['arrive']} 도착이에요." + (" 원하시면 합승 셔틀도 신청할 수 있어요." if st_ok else "")
    else:
        sd = opts.get("shuttle_direct")
        if sd and sd.get("available"):
            diag["recommended_option_id"] = "shuttle_direct"
            diag["headline"] = "심야버스가 끊긴 시간이에요"
            diag["message"] = "이어 탈 심야버스가 없어 직행 합승 셔틀이 필요한 시간이에요."
        else:
            diag["recommended_option_id"] = "bus_only"
            diag["headline"] = "이용 가능한 교통편이 적어요"
            diag["message"] = "이 시각엔 심야버스와 셔틀 모두 어려워요. 택시를 이용해 주세요."
    return diag


# ---------------------------------------------------------------------------
# 방향별 합승 (서비스 B안): 버스가 안 되는 사람만 같은 방향끼리 한 차에 타고 각자 목적지 근처 큰길에서 차례로 내림
# ---------------------------------------------------------------------------
SHARE_M_PER_MIN = 500        # 심야 합승 차량 평균 (약 30km/h)
SHARE_DETOUR = 1.15          # 같은 방향 다른 사람을 내려 주느라 돌아가는 몫
SHARE_DROP_MIN = 2           # 앞사람 하차 정차
SHARE_WALK_MIN = 3           # 큰길에서 내려 목적지까지 (집 앞까지 들어가지 않음)
BUS_WAIT_OK_MIN = 10         # 버스 대기가 이보다 짧고
BUS_FINAL_OK_KM = 2.0        # 내린 뒤 남는 거리가 이 이하면 버스로 충분


DROP_STOP_MAX_M = 500        # 목적지에서 이 안의 버스정류소에 내림(없으면 목적지 앞 큰길)
_STOP_KINDS = ("일반차로", "가로변시간", "가로변전일", "마을버스")   # 중앙차로·선착장은 셔틀이 못 섬


def _stop_index():
    global _STOPS
    if _STOPS is None:
        import csv
        import os
        from collections import defaultdict
        g = defaultdict(list)
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "raw", "stops.csv")
        try:
            f = open(path, encoding="utf-8")
        except OSError:
            f = None
        try:
            for r in (csv.DictReader(f) if f else []):
                if r.get("정류소타입") not in _STOP_KINDS:
                    continue
                try:
                    c = [float(r["Y좌표"]), float(r["X좌표"])]
                except (TypeError, ValueError):
                    continue
                g[(round(c[0], 2), round(c[1], 2))].append((r["정류소명"], c))
        finally:
            if f:
                f.close()
        _STOPS = g
    return _STOPS


_STOPS = None


def drop_stop(coord):
    """합승 하차 지점: 목적지에서 가장 가까운 버스정류소(500m 안, 중앙차로 제외) → (이름, 좌표, 거리 m) 또는 None."""
    g = _stop_index()
    la, ln = round(coord[0], 2), round(coord[1], 2)
    best = None
    for dy in (-0.01, 0, 0.01):
        for dx in (-0.01, 0, 0.01):
            for name, c in g.get((round(la + dy, 2), round(ln + dx, 2)), []):
                d = dist_m(c, coord)
                if d <= DROP_STOP_MAX_M and (best is None or d < best[2]):
                    best = (name, c, d)
    return best


def share_minutes(d_hub_m, to_hub_min=0):
    return to_hub_min + math.ceil(d_hub_m * 1.3 / SHARE_M_PER_MIN * SHARE_DETOUR) + SHARE_DROP_MIN


SHARE_BASE_FARE = 2000        # 합승 기본요금(3km까지) — 기획안 7-1 요금 산정
SHARE_MAX_KM = 18             # 합승 셔틀 하차 지점 상한: DDP에서 직선 거리(km). policy.share_max_km 로 바꿀 수 있음
SHARE_BASE_KM = 3
SHARE_PER_KM = 400            # 이후 1km당
SHARE_DROP_WALK_MAX_MIN = 10  # 공동 하차: 각자 목적지까지 걸어서 이 시간 안


def share_fare(board_coord, drop_coord, start_time, trip_from=None, trip_to=None):
    """합승 요금 = 기본 2,000원(3km까지) + 이후 1km당 400원(100원 단위 절사).
    거리는 승차 지점→본인 하차 정류소(돌아간 거리 제외, 도로 ≈ 직선 × 1.4).
    trip_from·trip_to 를 주면 같은 경로 심야 택시요금의 절반을 넘지 않게 낮춤."""
    from .fares import taxi_fare
    km = dist_m(board_coord, drop_coord) * 1.4 / 1000
    fare = SHARE_BASE_FARE + int(SHARE_PER_KM * max(0.0, km - SHARE_BASE_KM)) // 100 * 100
    if trip_from and trip_to:
        d = dist_m(trip_from, trip_to) * 1.4
        fare = min(fare, taxi_fare(d, d / TAXI_M_PER_MIN, start_time) // 2 // 100 * 100)
    return fare


def bus_good(bo):
    """버스로 충분한가: 버스가 있고, 바깥 대기 10분 미만, 내린 뒤 남는 거리 2km 이하."""
    if not bo or not bo.get("available"):
        return False
    fin = bo.get("final") or {}
    far = fin.get("kind") == "taxi" and (fin.get("km") or 0) > BUS_FINAL_OK_KM
    return bo.get("outdoor_wait_min", 999) < BUS_WAIT_OK_MIN and not far


SHARE_GAIN_MIN = 5            # 합승이 버스(내린 뒤 도보)보다 이만큼 먼저 도착해야 합승 추천


def _arr(hhmm, ready):
    a, r = T.to_min(hhmm), T.to_min(ready)
    return a + 1440 if a < r - 600 else a


def _bus_not_worse(bo, sd, ready):
    """버스로 목적지까지 걸어서 닿고(내린 뒤 도보 15분 이내), 합승보다 SHARE_GAIN_MIN분 이상 늦지 않으면 True."""
    if not bo or not bo.get("available") or not bo.get("arrive") or not sd.get("arrive"):
        return False
    fin = bo.get("final") or {}
    if fin.get("kind") not in (None, "walk") or (fin.get("minutes") or 0) > WALK_REC_MAX_MIN:
        return False
    return _arr(bo["arrive"], ready) - _arr(sd["arrive"], ready) < SHARE_GAIN_MIN


def _walk_same_bus(bo, st, ready):
    """환승 셔틀이 걸어서 탈 수 있는 심야버스보다 SHARE_GAIN_MIN분 이상 빨리 데려다주지 못하면 True (셔틀을 끼울 이유 없음)."""
    if not bo or not bo.get("available") or not bo.get("arrive") or not st.get("arrive"):
        return False
    return _arr(bo["arrive"], ready) - _arr(st["arrive"], ready) < SHARE_GAIN_MIN


def _leave_hint(gap, ready):
    if gap >= 999 or gap < BUS_WAIT_OK_MIN:
        return ""
    return f"버스가 {gap}분 뒤에 와요. 점포에서 기다리다 {T.add(ready, max(0, gap - 3))}쯤 나서면 바깥에서 오래 기다리지 않아요. "


def shareize(diag, origin=None, place=None, ref=None):
    """'합승 셔틀 직행'을 방향별 합승(목적지 근처 하차)으로 다시 짜고, 버스 먼저 원칙으로 추천을 정합니다.
    추천: 버스로 충분(대기 10분 미만·내린 뒤 2km 이하) → 심야버스. 셔틀로 DDP까지 가면 같은 기준으로 버스가 이어짐 → 환승.
    둘 다 아니면 방향별 합승. 합승 회차가 없으면 버스/환승형."""
    if not ref:
        return diag
    q = diag["query"]
    dest = next(d for d in ref["destinations"] if d["id"] == q["destination_id"])
    hub = ref["hub"]
    target = (place or {}).get("coord") or dest["coord"]
    tname = (place or {}).get("name") or dest.get("stop_name") or dest["name"]
    opts = {o["id"]: o for o in diag["options"]}
    sd = opts.get("shuttle_direct")
    drv = next((l for l in (sd or {}).get("legs") or [] if l["kind"] == "drive"), None)
    if sd is not None and drv:
        head = sd["legs"][:sd["legs"].index(drv)]
        pk = drv["path"][0]
        to_hub = max(2, math.ceil(dist_m(pk, hub["coord"]) * 1.3 / SHARE_M_PER_MIN))
        ds = drop_stop(target)
        drop = ds[1] if ds else target
        dname = f"{ds[0]} 정류소" if ds else f"{tname} 앞 큰길"
        wmin = max(1, math.ceil(ds[2] * 1.3 / WALK_M_PER_MIN)) if ds else SHARE_WALK_MIN
        m = share_minutes(dist_m(hub["coord"], drop), to_hub)
        end = T.add(drv["start"], m)
        km = dist_m(hub["coord"], drop) / 1000
        legs = head + [
            {"kind": "drive", "label": f"합승 셔틀 {drv['start']}", "detail": f"{drv['detail'].split(' → ')[0]} → {dname} (같은 방향 합승)",
             "start": drv["start"], "end": end, "minutes": m, "route": None, "path": [pk, hub["coord"], drop]},
            {"kind": "walk", "label": f"도보 {wmin}분", "detail": f"{dname} → {tname}",
             "start": end, "end": T.add(end, wmin), "minutes": wmin, "route": None, "path": [drop, target] if ds else []},
        ]
        wp = next((w for w in ref["workplaces"] if w["id"] == q["workplace_id"]), None)
        start = (origin or {}).get("coord") or (wp or {}).get("coord") or pk
        sd.update(title="합승 셔틀 (목적지 근처 하차)", legs=legs, arrive=T.add(end, wmin),
                  outdoor_wait_min=0, fare=share_fare(pk, drop, q["ready_time"], start, target),
                  note=f"같은 방향 사람들과 함께 타고, 목적지에서 가장 가까운 {dname}에서 내려요 (DDP에서 약 {km:.1f}km)",
                  final={"name": tname, "kind": "walk", "minutes": wmin, "km": round((ds[2] if ds else 200) / 1000, 1), "drop": dname})
        max_km = ref.get("policy", {}).get("share_max_km", SHARE_MAX_KM)
        if km > max_km:   # 너무 먼 목적지(수원 등): 한 번 다녀오면 다음 회차를 못 돌아 합승 셔틀을 내지 않음 (owner 12-17)
            sd.update(available=False, note=f"DDP에서 약 {km:.0f}km 떨어져 있어 합승 셔틀 운행 범위({max_km:g}km)를 넘어요")
            diag["far_shuttle"] = {"km": round(km, 1), "max_km": max_km,
                                   "message": f"{tname}은(는) 동대문에서 약 {km:.0f}km 떨어져 있어요. 합승 셔틀은 동대문에서 "
                                              f"{max_km:g}km 안쪽까지만 운행해서, 심야버스와 택시로 가는 길을 안내해 드려요."}

    if "far_shuttle" not in diag:   # 탈 회차가 없어 위 계산을 건너뛴 경우에도 먼 목적지는 같은 안내
        ds0 = drop_stop(target)
        km0 = dist_m(hub["coord"], ds0[1] if ds0 else target) / 1000
        max_km = ref.get("policy", {}).get("share_max_km", SHARE_MAX_KM)
        if km0 > max_km:
            if sd is not None:
                sd.update(available=False, note=f"DDP에서 약 {km0:.0f}km 떨어져 있어 합승 셔틀 운행 범위({max_km:g}km)를 넘어요")
            diag["far_shuttle"] = {"km": round(km0, 1), "max_km": max_km,
                                   "message": f"{tname}은(는) 동대문에서 약 {km0:.0f}km 떨어져 있어요. 합승 셔틀은 동대문에서 "
                                              f"{max_km:g}km 안쪽까지만 운행해서, 심야버스와 택시로 가는 길을 안내해 드려요."}
    bo, st = opts.get("bus_only"), opts.get("shuttle_transfer")
    if diag.get("far_shuttle") and st is not None:
        st["available"] = False   # 범위 밖 목적지에는 환승 셔틀도 권하지 않음
    sd_ok = sd is not None and sd.get("available") and drv is not None
    gap = bo["outdoor_wait_min"] if bo and bo.get("available") else 999
    diag["bus_good"] = bus_good(bo)
    if diag["bus_good"]:
        diag["recommended_option_id"] = "bus_only"
        diag["headline"] = f"{_nb.label_many(bo.get('routes'))} 타고 갈 수 있어요".replace("  ", " ")
        diag["message"] = f"바깥 대기 {gap}분, {bo['arrive']} 도착이에요." + \
            (f" 원하시면 합승 셔틀로 {tname} 근처까지 갈 수도 있어요(본인 부담 약 {sd['fare']:,}원)." if sd_ok else "")
    elif bus_good(st) and not _walk_same_bus(bo, st, q["ready_time"]):   # 셔틀로 DDP까지 가면 심야버스가 바로 이어짐
        diag["recommended_option_id"] = "shuttle_transfer"
        diag["headline"] = f"심야버스까지 {gap}분 공백" if gap < 999 else "걸어서 탈 심야버스가 없어요"
        diag["message"] = (f"버스만 이용하면 바깥에서 {gap}분을 기다려야 해요. " if gap < 999 else "") + \
            f"합승 셔틀로 DDP까지 가면 {_nb.label_many(st.get('routes'))}를 {st['outdoor_wait_min']}분 안에 탈 수 있어요." + \
            (f" 원하시면 합승으로 {tname} 근처까지 갈 수도 있어요." if sd_ok else "")
    elif bus_good(st) and not (sd_ok and not _bus_not_worse(bo, sd, q["ready_time"])):
        # 환승 셔틀이 걸어서 타는 같은 심야버스보다 빠르지 않음 → 길 건너 정류소까지 셔틀을 끼우지 않음 (owner 12-07)
        diag["recommended_option_id"] = "bus_only"
        diag["headline"] = f"걸어서 {_nb.label_many(bo.get('routes'))}를 타면 돼요".replace("  ", " ")
        diag["message"] = _leave_hint(gap, q["ready_time"]) + f"{bo['arrive']} 도착이에요." + \
            (f" 원하시면 합승 셔틀로 {tname} 근처까지 갈 수도 있어요(본인 부담 약 {sd['fare']:,}원)." if sd_ok else "")
    elif sd_ok and _bus_not_worse(bo, sd, q["ready_time"]):
        # 합승 하차 지점이 멀거나 회차를 기다려 버스(내린 뒤 도보)보다 늦으면 버스를 추천 (owner 12-07)
        diag["recommended_option_id"] = "bus_only"
        diag["headline"] = f"{_nb.label_many(bo.get('routes'))}가 더 빨라요".replace("  ", " ")
        diag["message"] = _leave_hint(gap, q["ready_time"]) + f"버스로 가면 {bo['arrive']}, 합승 셔틀은 {sd['arrive']} 도착이에요. 원하시면 합승을 선택할 수도 있어요(본인 부담 약 {sd['fare']:,}원)."
    elif sd_ok:
        fin = (bo or {}).get("final") or {}
        if gap >= 999:
            why, head = "이 시각엔 타고 갈 심야버스가 없어요.", "타고 갈 심야버스가 없어요"
        elif gap >= BUS_WAIT_OK_MIN:
            why, head = f"버스만 이용하면 바깥에서 {gap}분을 기다려야 해요.", f"심야버스까지 {gap}분 공백"
        else:
            why, head = f"버스에서 내린 뒤에도 {fin.get('km', 0):.1f}km를 더 가야 해요.", "버스 노선에서 먼 목적지예요"
        diag["recommended_option_id"] = "shuttle_direct"
        diag["headline"] = head
        diag["message"] = why + f" 같은 방향 합승 셔틀로 {tname} 근처까지 {sd['arrive']}에 도착해요."
    elif bo and bo.get("available"):
        diag["recommended_option_id"] = "bus_only"
    elif st and st.get("available"):
        diag["recommended_option_id"] = "shuttle_transfer"
    else:
        diag["recommended_option_id"] = "bus_only"
        diag["headline"] = "이용 가능한 교통편이 적어요"
        diag["message"] = "이 시각엔 심야버스와 셔틀 모두 어려워요. 택시를 이용해 주세요."
        if diag.get("far_shuttle"):
            diag["headline"] = "합승 셔틀 운행 범위 밖이에요"
            diag["message"] = f"합승 셔틀은 동대문에서 {diag['far_shuttle']['max_km']:g}km 안쪽까지만 운행하고, 이 시각엔 이어지는 심야버스도 없어요. 택시를 이용해 주세요."
    return diag
