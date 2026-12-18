"""서울 심야(N)버스 전체로 '대중교통 먼저' 귀가 경로를 찾습니다 (N→N 환승 1회까지).

데이터 (저장소에 있음, 키 필요 없음)
  - data/raw/route_stops.csv : 노선별 정류소 순서·좌표 (OA-1095, 2026-11-02). N 노선 18개 중 공항 심야버스 4개(N6000·N6002·N6701·N6703)를 뺀 서울 올빼미버스 14개만 씀
  - data/raw/firstlast.csv   : 동대문 근처 정류소(ARS)별 노선 첫차·막차·배차간격 (OA-15334)
시각이 없는 정류소는 같은 노선의 가장 가까운 '시각 아는 정류소'에서 거리만큼 시각을 밀어 추정합니다(est=True).
환승 노선 시각도 같은 방식이고, 모르면 배차간격 절반을 기다린다고 봅니다.

집으로의 원칙: 기본은 이 대중교통 경로이고, 셔틀은 대기가 길거나 끊긴 '약한 고리'에만 끼워 넣습니다(lastmile.transitize).
"""
import csv
import json
import math
import os
from collections import defaultdict
from functools import lru_cache

from . import timeutil as T
from .reference import ROOT

RAW = os.path.join(ROOT, "data", "raw")
BUS_M_PER_MIN = 300        # 정류장 좌표를 이은 거리 기준 심야 평균(N62 DDP→왕십리 12분에 맞춤)
WALK_M_PER_MIN = 70
TAXI_M_PER_MIN = 400
WALK_FINAL_M = 1500        # 내린 뒤 이보다 가까우면 걷기, 멀면 택시
XFER_M = 250               # 환승 정류장끼리 이 거리 안
TAXI_KM_PENALTY_MIN = 4    # 택시 1km 를 몇 분만큼 나쁘게 볼지(요금 반영)
DEFAULT_HEADWAY = 30


def _d(a, b):
    dy = (a[0] - b[0]) * 111_000
    dx = (a[1] - b[1]) * 111_000 * math.cos(math.radians((a[0] + b[0]) / 2))
    return math.hypot(dx, dy)


_ROUTE_ID = {}   # 노선 이름 → 서울시 노선 ID (routes() 가 채움)
AIRPORT = {"N6000", "N6001", "N6002", "N6701", "N6703"}   # 공항 심야버스(귀가 경로 아님, owner 12-07)


def is_owl(name: str) -> bool:
    """서울 올빼미(심야)버스: N + 숫자, 공항 심야버스 제외."""
    return name.startswith("N") and name[1:].isdigit() and name not in AIRPORT


FIREFLY_FARE = 3000   # 반딧불이버스 요금(서울시 2026-11-26 발표)


def is_firefly(name: str) -> bool:
    return (name or "").startswith("반딧불")


def label(route: str) -> str:
    """화면용 이름: '심야버스 N13', '반딧불이버스'."""
    return "반딧불이버스" if is_firefly(route) else f"심야버스 {route}"


def label_many(rs) -> str:
    rs = list(rs or [])
    if not any(is_firefly(r) for r in rs):
        return "심야버스 " + " → ".join(rs)
    return " → ".join(label(r) for r in rs)


def fare(rs) -> int:
    """탄 노선들의 요금. 반딧불이버스가 끼면 그 요금 하나로 봄(환승 할인 가정)."""
    return FIREFLY_FARE if any(is_firefly(r) for r in rs or []) else 2500


@lru_cache(maxsize=1)
def _firefly():
    """data/raw/firefly_routes.json (tools/collect/collect_firefly.py): 노선별 정류소 순서·좌표·정류소별 첫차·막차."""
    path = os.path.join(RAW, "firefly_routes.json")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return json.load(f)


@lru_cache(maxsize=1)
def routes():
    """{노선: {'stops': [{name, ars, coord}], 'cum': [누적 m]}}"""
    r = defaultdict(list)
    path = os.path.join(RAW, "route_stops.csv")
    if not os.path.exists(path):
        return {}
    for x in csv.DictReader(open(path, encoding="utf-8")):
        if is_owl(x["노선명"]):
            _ROUTE_ID[x["노선명"]] = (x.get("ROUTE_ID") or x.get("\ufeffROUTE_ID") or "").strip()
            r[x["노선명"]].append((int(x["순번"]), {"name": x["정류소명"], "ars": x["ARS_ID"],
                                                  "coord": [float(x["Y좌표"]), float(x["X좌표"])]}))
    out = {}
    for name, st in r.items():
        st = [s for _, s in sorted(st, key=lambda z: z[0])]
        cum = [0.0]
        for a, b in zip(st, st[1:]):
            cum.append(cum[-1] + _d(a["coord"], b["coord"]))
        out[name] = {"stops": st, "cum": cum}
    for fr in _firefly():   # 반딧불이버스: 서지 않는 가상 정류소는 뺌
        st = [{"name": x["name"], "ars": x["ars"], "coord": x["coord"]} for x in sorted(fr["stops"], key=lambda z: z["seq"])
              if x["ars"].isdigit() and "(가상)" not in x["name"]]
        if len(st) < 2:
            continue
        cum = [0.0]
        for a, b in zip(st, st[1:]):
            cum.append(cum[-1] + _d(a["coord"], b["coord"]))
        out[fr["name"]] = {"stops": st, "cum": cum}
        _ROUTE_ID[fr["name"]] = str(fr.get("route_id") or "")
    return out


# ---- 노선 모양(서울시 노선정보조회 getRoutePath): 지도에 그리는 버스 선 ---------------------------
SHAPE_NEAR_M = 80      # 정류소가 노선 모양에서 이보다 멀면 그 정류소는 맞추지 못한 것으로 봄


def _seg_d(c, p, q):
    """점 c 에서 선분 p-q 까지 거리(m)."""
    k = math.cos(math.radians(c[0]))
    ax, ay = (p[1] - c[1]) * 111_000 * k, (p[0] - c[0]) * 111_000
    bx, by = (q[1] - c[1]) * 111_000 * k, (q[0] - c[0]) * 111_000
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0 if L == 0 else max(0, min(1, -(ax * dx + ay * dy) / L))
    return math.hypot(ax + t * dx, ay + t * dy)


@lru_cache(maxsize=64)
def _shape(route):
    """노선 모양 좌표와, 정류소 순서대로 모양의 몇 번째 선분 옆에 있는지(맞추지 못하면 None)."""
    rt = routes().get(route)
    rid = _ROUTE_ID.get(route)
    path = os.path.join(RAW, "route_path", f"{rid}.json")
    if not rt or not rid or not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            pts = json.load(f)
    except (OSError, ValueError):
        return None
    if len(pts) < 2:
        return None
    idx, lo = [], 0
    for k, st in enumerate(rt["stops"]):
        gap = rt["cum"][k] - rt["cum"][k - 1] if k else 0
        limit, run, best, bi, i = gap * 3 + 1500, 0.0, None, None, lo
        while i + 1 < len(pts) and run <= limit:   # 앞 정류소 뒤쪽으로만 찾음(왕복 노선의 반대편 차로에 붙지 않게)
            d = _seg_d(st["coord"], pts[i], pts[i + 1])
            if best is None or d < best:
                best, bi = d, i
            run += _d(pts[i], pts[i + 1])
            i += 1
        if best is not None and best <= SHAPE_NEAR_M:
            idx.append(bi)
            lo = bi
        else:
            idx.append(None)
    return pts, idx


def _smooth(line):
    """노선 모양 자료에 섞인 작은 되돌이(모퉁이에서 몇 m 나갔다 돌아오는 점)와 겹친 점을 걷어 냄.
    60m 안쪽으로 나갔다가 8m 안으로 되돌아오는 구간만 지우므로 실제 회차 구간은 그대로 남음."""
    out, i, n = [], 0, len(line)
    while i < n:
        p = line[i]
        if out and _d(out[-1], p) < 1:
            i += 1
            continue
        out.append(p)
        run, cut, j = 0.0, None, i + 1
        while j < n and run <= 60:
            run += _d(line[j - 1], line[j])
            gap = _d(p, line[j])
            if j > i + 1 and run <= 60 and gap <= 8 and run > 2 * gap + 10:
                cut = j
            j += 1
        i = cut if cut else i + 1
    return out


def road(route, a, b):
    """정류소 a → b 구간의 실제 노선 모양(없거나 맞지 않으면 None). 양 끝은 정류소 좌표."""
    sh = _shape(route)
    if not sh:
        return None
    pts, idx = sh
    rt = routes()[route]
    if not (0 <= a < b < len(idx)) or idx[a] is None or idx[b] is None or idx[b] < idx[a]:
        return None
    seg = pts[idx[a] + 1:idx[b] + 1]
    line = [rt["stops"][a]["coord"]] + seg + [rt["stops"][b]["coord"]]
    length = sum(_d(p, q) for p, q in zip(line, line[1:]))
    straight = rt["cum"][b] - rt["cum"][a]
    if length > straight * 1.8 + 400 or length < straight * 0.6:
        return None
    return [list(p) for p in _smooth(line)]


@lru_cache(maxsize=1)
def _timetables():
    """{(노선, ARS): (첫차, 막차, 배차간격)}. 막차는 실시간 도착으로 확인된 만큼 늦춤(lastbus)."""
    from .lastbus import extend_last
    tt = {}
    path = os.path.join(RAW, "firstlast.csv")
    if os.path.exists(path):
        for x in csv.DictReader(open(path, encoding="utf-8")):
            try:
                tt[(x["노선명"], x["ARS"])] = (x["첫차"], extend_last(x["노선명"], x["막차"]), int(x["배차간격"]))
            except (KeyError, ValueError):
                pass
    for fr in _firefly():   # 반딧불이버스는 정류소마다 첫차·막차가 같이 옴
        try:
            term = int(fr.get("term") or DEFAULT_HEADWAY)
        except ValueError:
            term = DEFAULT_HEADWAY
        for x in fr["stops"]:
            if x.get("begin") and x.get("last") and x["ars"].isdigit():
                tt.setdefault((fr["name"], x["ars"]), (x["begin"], x["last"], term))
    return tt


def _times(first, last, h):
    a, b = T.raw_min(first), T.raw_min(last)
    if b < a:
        b += 1440
    ms = list(range(a, b + 1, h))
    if ms and ms[-1] != b:
        ms.append(b)
    return [T.from_min(m) for m in ms]


def headway(route):
    hs = [v[2] for (r, _), v in _timetables().items() if r == route]
    return min(hs) if hs else DEFAULT_HEADWAY


@lru_cache(maxsize=4096)
def times_at(route, idx):
    """노선 route 의 idx 번째 정류장 통과 시각 목록과 추정 여부. 모르면 (None, True)."""
    R = routes()[route]
    tt = _timetables()
    known = [(j, tt[(route, s["ars"])]) for j, s in enumerate(R["stops"]) if (route, s["ars"]) in tt]
    if not known:
        return None, True
    j, (f, l, h) = min(known, key=lambda k: abs(R["cum"][k[0]] - R["cum"][idx]))
    off = round((R["cum"][idx] - R["cum"][j]) / BUS_M_PER_MIN)
    if abs(off) > 60:
        return None, True
    return tuple(T.add(t, off) for t in _times(f, l, h)), j != idx


OWL_HOURS = ("23:30", "04:30")   # 시각표가 없는 구간: 서울 올빼미버스 대략 운행 시간대 안에서 배차간격 절반 대기로 봄


def next_time(route, idx, after):
    ts, est = times_at(route, idx)
    if not ts:   # 동대문 밖 정류장(시각표 없음): 노선을 빼지 않고 배차간격 절반을 기다린다고 추정
        a = T.raw_min(after) % 1440
        s, e = T.raw_min(OWL_HOURS[0]), T.raw_min(OWL_HOURS[1])
        if not (a >= s or a <= e):
            return None, True
        return T.add(after, headway(route) // 2), True
    a = T.to_min(after)
    t = next((x for x in ts if T.to_min(x) >= a), None)
    return t, est


@lru_cache(maxsize=1)
def _near_index():
    """정류장 격자 색인: (lat, lng 칸) -> [(노선, idx)]"""
    g = defaultdict(list)
    for r, R in routes().items():
        for i, s in enumerate(R["stops"]):
            g[(round(s["coord"][0], 2), round(s["coord"][1], 2))].append((r, i))
    return g


def stops_near(coord, radius):
    g = _near_index()
    ky, kx = round(coord[0], 2), round(coord[1], 2)
    out = []
    for dy in (-0.01, 0, 0.01):
        for dx in (-0.01, 0, 0.01):
            for r, i in g.get((round(ky + dy, 2), round(kx + dx, 2)), []):
                d = _d(coord, routes()[r]["stops"][i]["coord"])
                if d <= radius:
                    out.append((r, i, d))
    return out


def _final(dist):
    """내린 뒤 (분, 택시 km)"""
    if dist * 1.3 <= WALK_FINAL_M * 1.3:
        return math.ceil(dist * 1.3 / WALK_M_PER_MIN), 0.0
    km = dist * 1.4 / 1000
    return math.ceil(dist * 1.4 / TAXI_M_PER_MIN) + 3, km


def _ride(route, i, j):
    R = routes()[route]
    return max(1, round((R["cum"][j] - R["cum"][i]) / BUS_M_PER_MIN))


def _alight_cost(route, i, k, target):
    """i 에서 타서 k 에서 내릴 때: 버스 시간 + 내린 뒤 시간 + 택시 벌점(분)."""
    fm, km = _final(_d(routes()[route]["stops"][k]["coord"], target))
    return _ride(route, i, k) + fm + TAXI_KM_PENALTY_MIN * km


def _suffix_best(route, target):
    """노선의 각 승차 위치 i 에 대해 i 뒤 가장 나은 하차 정류장 j (버스 시간+내린 뒤 이동+택시 벌점 최소).
    목적지마다 한 번만 계산(정류장 수만큼)해서 환승 탐색이 느려지지 않게 함."""
    R = routes()[route]
    st, cum = R["stops"], R["cum"]
    n = len(st)
    best = [None] * n
    cur = None
    for k in range(n - 1, 0, -1):
        fm, km = _final(_d(st[k]["coord"], target))
        c = cum[k] / BUS_M_PER_MIN + fm + TAXI_KM_PENALTY_MIN * km
        if cur is None or c < cur[1]:
            cur = (k, c)
        best[k - 1] = cur
    return best


def _best_alight(route, i, target, memo=None):
    """가장 가까운 정류장이 아니라 '버스 시간+내린 뒤 이동'이 가장 짧은 정류장 (한 바퀴 돌아 내리는 일 방지)."""
    key = route
    if memo is None:
        memo = {}
    if key not in memo:
        memo[key] = _suffix_best(route, target)
    b = memo[key][i] if i < len(memo[key]) else None
    if not b:
        return None, float("inf")
    j = b[0]
    return j, _d(routes()[route]["stops"][j]["coord"], target)


@lru_cache(maxsize=8192)
def _xfers(route, k):
    return tuple(stops_near(routes()[route]["stops"][k]["coord"], XFER_M))


KAKAO_WALK_STOPS = 4   # 가까운 정류장 몇 곳까지 카카오 도보 길찾기 시간으로 판정할지 (나머지는 직선×1.3 근사)


def plan(start, t0, target, max_board_m=800, transfers=True, walk_fn=None, live=False, firefly=False):
    """start 좌표에서 t0 에 출발해 target 까지 심야버스(환승 1회까지)로 가는 가장 나은 경로. 없으면 None.

    live=True 면 처음 타는 버스의 대기를 당일 도착 정보(OA-1091, arrival.py)로 고칩니다(근로자 귀가 진단에서만 씀.
    편성 계산은 날마다 같은 결과가 나오도록 시각표만 씀). firefly=True 면 반딧불이버스도 후보에 넣습니다(귀가 진단에서만).

    반환: {"segments": [{"route", "board", "alight", "board_idx", "alight_idx", "depart", "arrive",
                         "walk_min", "wait_min", "est", "path"}], "final_m", "final_min", "taxi_km",
           "arrive_stop", "score", "routes": [..]}
    """
    best = None
    memo = {}
    per_route = defaultdict(int)
    kakao = {}
    near = sorted((x for x in stops_near(start, max_board_m) if firefly or not is_firefly(x[0])), key=lambda x: x[2])
    if live:
        from . import arrival
        arrival.prefetch((r for r, _, _ in near), after=t0)
    for r, i, d in near:
        if per_route[r] >= 2:      # 노선마다 가까운 정류장 2곳(양방향)만
            continue
        per_route[r] += 1
        walk = max(1, math.ceil(d * 1.3 / WALK_M_PER_MIN)) if d > 30 else 0
        if walk_fn and d > 30:
            c = tuple(routes()[r]["stops"][i]["coord"])
            if c not in kakao and len(kakao) < KAKAO_WALK_STOPS:
                kakao[c] = walk_fn(start, list(c))   # 카카오 도보 길찾기 분 (실패하면 None)
            if kakao.get(c):
                walk = kakao[c]
        at = T.add(t0, walk)
        dep, est = next_time(r, i, at)
        is_live = False
        if live:
            real = arrival.next_after(r, routes()[r]["stops"][i]["ars"], at)
            if real:
                dep, est, is_live = real, False, True
        if not dep:
            continue
        cands = []
        j, dj = _best_alight(r, i, target, memo)
        if j is not None:
            cands.append([(r, i, j, walk, dep, est, is_live)])
        if transfers:
            st = routes()[r]["stops"]
            for k in range(i + 1, len(st)):
                for r2, i2, dx in _xfers(r, k):
                    if r2 == r or (is_firefly(r2) and not firefly):
                        continue
                    j2, dj2 = _best_alight(r2, i2, target, memo)
                    if j2 is None or dj2 > dj - 1000:   # 환승해서 1km 이상 가까워질 때만
                        continue
                    arr1 = T.add(dep, _ride(r, i, k))
                    w2 = max(1, math.ceil(dx * 1.3 / WALK_M_PER_MIN)) if dx > 30 else 0
                    dep2, est2 = next_time(r2, i2, T.add(arr1, w2))
                    if not dep2:
                        continue
                    if not 0 <= T.diff(dep2, arr1) <= 40:   # 음수 = 운행일 경계(06:00)를 넘겨 다음 날 버스를 잡은 경우
                        continue
                    cands.append([(r, i, k, walk, dep, est, is_live), (r2, i2, j2, w2, dep2, est2, False)])
        for c in cands:
            segs, prev = [], t0
            for (rr, a, b, w, dp, e, lv) in c:
                st = routes()[rr]["stops"]
                arr = T.add(dp, _ride(rr, a, b))
                segs.append({"route": rr, "board": st[a]["name"], "alight": st[b]["name"], "board_idx": a, "alight_idx": b,
                             "board_coord": st[a]["coord"], "alight_coord": st[b]["coord"],
                             "walk_min": w, "wait_min": max(0, T.diff(dp, T.add(prev, w))), "depart": dp, "arrive": arr,
                             "est": e, "live": lv, "path": [s["coord"] for s in st[a:b + 1]]})
                prev = arr
            fd = _d(segs[-1]["alight_coord"], target)
            if fd > 0.5 * _d(start, target) and fd > WALK_FINAL_M:
                continue   # 버스를 타도 목적지에 별로 가까워지지 않으면 경로로 치지 않음
            fm, km = _final(fd)
            total = T.diff(T.add(segs[-1]["arrive"], fm), t0)
            if total < 0 or total > 300 or any(T.diff(g["depart"], t0) < 0 for g in segs):
                continue   # 06:00 을 넘겨 시각이 한 바퀴 돈 경로는 버림
            score = total + TAXI_KM_PENALTY_MIN * km + 3 * (len(segs) - 1)
            if best is None or score < best["score"]:
                best = {"segments": segs, "final_m": round(fd), "final_min": fm, "taxi_km": round(km, 1),
                        "score": score, "routes": [s["route"] for s in segs]}
    if best:   # 지도에 그릴 노선 모양은 고른 경로에만 붙임(후보마다 만들면 계산이 몇 배로 늘어남)
        for g in best["segments"]:
            g["road"] = road(g["route"], g["board_idx"], g["alight_idx"])
    return best


def covered_routes():
    """서울 올빼미버스 노선(반딧불이버스 제외)."""
    return sorted((r for r in routes() if is_owl(r)), key=lambda r: (len(r), r))
