"""[스텁] 편성 — 단순 그리디(가장 많이 태우는 회차부터 고르기).

교체 대상: HANDOFF §5-3 의 MILP(OR-Tools/PuLP) + SAA, 심야버스 환승 동기화.
반드시 지킬 것: optimize(DispatchInput) -> list[PlanOption]
  - 모든 신청 id 는 정확히 한 번, trips[].riders 또는 unassigned 중 한 곳에 있어야 합니다.
  - recommended=True 는 최대 1개.
  - 금액 원(int), 시각 "HH:MM".
tests/test_contracts.py 가 이 규칙을 검사합니다.

스텁 규칙
  수준별 후보(출발시각 6 × 승차 지점 2, 안 A 환승형·안 B 직행형 각각) 중에서 '아직 못 탄 신청을 가장 많이 태우는 후보'를 하나씩 고릅니다.
  고를 때 차량 사용 시간 겹침, 예산, 최소 인원을 확인합니다. 더 고를 회차가 없으면 멈추고,
  남은 신청에는 가장 직접적인 미편성 사유를 붙입니다.
"""
import math
from collections import defaultdict, namedtuple

from .. import timeutil as T
from ..contracts import DispatchInput, PlanOption, Stop, Transfer, Trip, Unassigned
from ..reference import destination, workplace
from ..schedule import connect_bus, shuttle_runs
from .stub_diagnoser import rider_fare

N_TIMES, N_POINTS = 6, 2   # 제안서 4장: 출발시각 6 × 승차 지점 2 (× 유형 2 = 수준별 24개)
MAX_WALK = 10              # 원래 지점이 아닌 승차 지점까지 걸어갈 수 있는 최대 분 (policy.max_walk_to_pickup_min)
Cand = namedtuple("Cand", "key start did cost occupy ids point hub_arr vid cap", defaults=(None, None))


def _dist_m(a, b):
    dy = (a[0] - b[0]) * 111_000
    dx = (a[1] - b[1]) * 111_000 * math.cos(math.radians(a[0]))
    return math.hypot(dx, dy)

REASONS = {
    "below_min_riders": "같은 시간대 신청이 최소 인원({n}명)에 못 미쳐 운행하지 않아요",
    "over_capacity": "탈 수 있는 회차의 정원({n}명)이 다 찼어요",
    "over_budget": "오늘 예산이나 하룻밤 운행 횟수 한도를 넘어 이 시간대 회차를 편성하지 못했어요",
    "no_vehicle": "그 시각에 배차할 차량이 없어요(다른 회차 운행 중)",
    "wait_too_long": "최대 대기 {n}분 안에 지나는 셔틀 회차가 없어요",
    "no_route": "셔틀에서 내린 뒤 갈아탈 버스가 끊긴 시간이에요",
}


def reason(code, n=None):
    return REASONS[code].format(n=n) if "{n}" in REASONS[code] else REASONS[code]


class GreedyOptimizer:
    def optimize(self, data: DispatchInput) -> list:
        if data.policy.get("transfer_shuttle", True):
            plans = [self._plan(data, "transfer"), self._plan(data, "direct"), self._plan(data, "mixed")]
        else:   # 환승 셔틀 없음: 방향별 합승안 하나
            plans = [self._plan(data, "direct")]
        best = max(plans, key=lambda p: (p.served, -p.total_cost, p.kind == "mixed"))
        if best.served > 0:
            best.recommended = True
        return plans

    # ---- 후보 만들기 (제안서: 수준별 24개 = 출발시각 6 × 승차 지점 2 × 유형 2) ----------------
    # 유형 2(환승형·직행형)는 안 A·안 B 로 나뉘므로, 한 안에는 출발시각 6 × 승차 지점 2 = 12개 후보가 있습니다.
    # 직행형 후보는 목적지 방향마다 차를 따로 보내므로 내부에서는 방향별로 나눠 계산합니다.
    def _walk(self, ref, app, pk):
        """근무지 → 승차 지점 도보(분). 원래 배정 지점이면 reference 값, 아니면 직선거리×1.3 / 분당 70m."""
        wp = workplace(ref, app.workplace_id)
        if wp["pickup_id"] == pk["id"]:
            return wp["walk_to_pickup_min"]
        return max(1, math.ceil(_dist_m(wp["coord"], pk["coord"]) * 1.3 / 70))

    def _board(self, ref, run, app):
        """run = (출발 지점 출발시각, 출발 지점). 셔틀은 출발 지점에서 DDP 로 가는 길에 순환 경로상 뒤쪽 승차 지점도
        들르며 태웁니다(반경 1km 안 수요응답형 집결). 이 신청자가 탈 수 있는 지점 중 기다림이 가장 짧은 곳을
        (지점, 통과 시각, 도보 분, 기다림 분) 으로 돌려주고, 없으면 None."""
        t, pk = run
        best = None
        for q in ref["pickup_points"]:
            if q["loop_offset_min"] < pk["loop_offset_min"]:
                continue
            walk = self._walk(ref, app, q)
            if walk > ref["policy"].get("max_walk_to_pickup_min", MAX_WALK):
                continue
            passing = T.add(t, q["loop_offset_min"] - pk["loop_offset_min"])
            wait = T.diff(passing, T.add(app.ready_time, walk))
            if 0 <= wait <= app.max_wait_min and (best is None or wait < best[3]):
                best = (q, passing, walk, wait)
        return best

    def _can_ride(self, ref, run, app):
        return self._board(ref, run, app) is not None

    def _points(self, data):
        """승차 지점 후보 2곳: 신청자의 근무지 배정 지점으로 많이 몰린 순(같으면 임시 아닌 곳, 순환 앞쪽)."""
        ref = data.reference
        n = defaultdict(int)
        for a in data.applications:
            n[workplace(ref, a.workplace_id)["pickup_id"]] += 1
        pts = sorted(ref["pickup_points"], key=lambda p: (-n[p["id"]], bool(p.get("temporary")), p["loop_offset_min"]))
        return pts[:N_POINTS]

    def _transfer_ok(self, ref, app, hub_arr):
        """환승형: DDP 도착 뒤 정해진 시간(policy.max_transfer_wait_min) 안에 갈아탈 심야버스가 있어야 태움."""
        if not ref["policy"].get("transfer_shuttle", True):
            return False
        _, bus, _ = connect_bus(ref, app, hub_arr)
        if not bus:
            return False
        return T.diff(bus, hub_arr) <= ref["policy"].get("max_transfer_wait_min", 999)

    def _times(self, data, points, kind="direct"):
        """출발시각 후보 6개: 10분 격자 중 새로 태울 수 있는 신청이 가장 많은 시각부터 고름.
        환승형은 DDP 에 내려 바로 심야버스를 탈 수 있는 사람만 세므로, 버스 시각에 맞춘 출발 시각이 뽑힙니다."""
        ref = data.reference
        grid = shuttle_runs(ref)
        if data.applications:
            lo = min(T.to_min(a.ready_time) for a in data.applications)
            hi = max(T.to_min(a.ready_time) + a.max_wait_min for a in data.applications) + MAX_WALK
            grid = [t for t in grid if lo <= T.to_min(t) <= hi] or grid
        hub = ref["hub"]

        def ok(t, pk, a):
            if not self._can_ride(ref, (t, pk), a):
                return False
            if kind == "transfer":
                return self._transfer_ok(ref, a, T.add(t, max(1, hub["loop_offset_min"] - pk["loop_offset_min"])))
            return True
        cover = {t: {a.id for a in data.applications if any(ok(t, pk, a) for pk in points)} for t in grid}
        picked, got = [], set()
        while len(picked) < min(N_TIMES, len(grid)):
            t = max((t for t in grid if t not in picked),
                    key=lambda t: (len(cover[t] - got), len(cover[t]), -T.to_min(t)))
            picked.append(t)
            got |= cover[t]
        return sorted(picked, key=T.to_min)

    @staticmethod
    def _with_small(data, c):
        """직행형 후보에 소형 차량(15인승 등, 비용 × cost_ratio) 버전을 덧붙임. 심야버스가 끊긴 늦은 시간 적은 인원용."""
        out = [c]
        for v in data.vehicles[1:]:
            if v.get("cost_ratio"):
                out.append(c._replace(key=c.key + (v["id"],), cost=int(round(c.cost * v["cost_ratio"], -3)),
                                      vid=v["id"], cap=v["capacity"]))
        return out

    # ---- 방향별 합승 (B안): DDP 에서 본 목적지 방위로 묶고, 가까운 순서로 각자 목적지 근처에 내려 줌 ----
    SECTORS = 8                 # 45° 씩
    NEAR_M = 6000               # '가까운 사람만' 변형 후보의 반경

    @staticmethod
    def _target(ref, a):
        p = a.place if isinstance(a.place, dict) else None
        c = (p or {}).get("coord")
        return list(c) if c else destination(ref, a.destination_id)["coord"]

    def _sector(self, ref, a):
        h, t = ref["hub"]["coord"], self._target(ref, a)
        ang = math.degrees(math.atan2((t[1] - h[1]) * math.cos(math.radians(h[0])), t[0] - h[0])) % 360
        return int(ang // (360 / self.SECTORS))

    @staticmethod
    def _rate(ref, pol):
        """분당 운행 단가: 방향별 직행 비용 ÷ (왕복 운행 분 + 여유) 의 평균."""
        ds = ref["destinations"]
        return sum(d["direct_trip_cost"] / (2 * d["direct_drive_min"] + pol["direct_return_extra_min"]) for d in ds) / len(ds)

    def _corridor(self, ref, pol, riders):
        """→ (하차 목록 [(좌표, 이름, DDP 출발 뒤 분, [id])], DDP 이후 차량 점유 분, 비용 원)."""
        from ..lastmile import SHARE_M_PER_MIN, SHARE_DROP_MIN
        hub = ref["hub"]["coord"]
        from ..lastmile import drop_stop, WALK_M_PER_MIN, SHARE_DROP_WALK_MAX_MIN
        pts = []
        for a in riders:   # 내리는 곳 = 목적지에서 가장 가까운 버스정류소(500m 안), 없으면 목적지 앞 큰길
            t = self._target(ref, a)
            ds = drop_stop(t)
            nm = (a.place or {}).get("name") if isinstance(a.place, dict) else None
            nm = nm or destination(ref, a.destination_id)["stop_name"]
            pts.append((ds[1] if ds else t, f"{ds[0]} 정류소" if ds else f"{nm} 앞", a, t))
        pts.sort(key=lambda x: _dist_m(hub, x[0]))
        drops, tgts = [], []
        for c, nm, a, t in pts:
            # 목적지가 가까운 사람끼리: 모두가 걸어서 10분 안에 닿는 사이 정류소 한 곳에서 함께 내림
            if drops:
                ts = tgts[-1] + [t]
                mid = [sum(x[0] for x in ts) / len(ts), sum(x[1] for x in ts) / len(ts)]
                ms = drop_stop(mid)
                if ms and all(math.ceil(_dist_m(ms[1], x) * 1.3 / WALK_M_PER_MIN) <= SHARE_DROP_WALK_MAX_MIN for x in ts):
                    drops[-1][0], drops[-1][1] = ms[1], f"{ms[0]} 정류소"
                    drops[-1][3].append(a.id)
                    tgts[-1] = ts
                    continue
            drops.append([c, nm, 0, [a.id]])
            tgts.append([t])
        t, here = 0, hub
        for d in drops:
            t += max(2, math.ceil(_dist_m(here, d[0]) * 1.3 / SHARE_M_PER_MIN))
            d[2] = t
            t += SHARE_DROP_MIN
            here = d[0]
        occupy = t + math.ceil(_dist_m(here, hub) * 1.3 / SHARE_M_PER_MIN) + pol["direct_return_extra_min"]
        return [tuple(d) for d in drops], occupy, occupy

    def _cap_detour(self, ref, pol, riders):
        """합승 우회 상한: 다른 승객을 먼저 내려 주느라 본인 하차가 DDP에서 곧장 갈 때보다
        policy.max_detour_min(분) 넘게 늦어지는 승객은 이 회차에서 뺌(가장 많이 돌아가는 사람부터)."""
        lim = pol.get("max_detour_min")
        if not lim:
            return riders
        from ..lastmile import SHARE_M_PER_MIN
        hub = ref["hub"]["coord"]
        riders = list(riders)
        while riders:
            drops, _, _ = self._corridor(ref, pol, riders)
            worst, wid = 0, None
            for coord, _, m, who in drops:
                over = m - max(2, math.ceil(_dist_m(hub, coord) * 1.3 / SHARE_M_PER_MIN))
                if over > worst:
                    worst, wid = over, who[-1]
            if worst <= lim:
                return riders
            riders = [a for a in riders if a.id != wid]
        return riders

    def _corridor_sets(self):
        n = self.SECTORS
        return [(i,) for i in range(n)] + [(i, (i + 1) % n) for i in range(n)]

    def _candidates(self, data, kind):
        """[Cand(key=(출발시각, 지점 id, 목적지 id 또는 None), start, did, cost, occupy, ids, point, hub_arr)], runs
        mixed: 환승형 후보 + 직행형 후보를 한 안에서 함께 고름(심야버스가 끊긴 늦은 시간은 직행)."""
        if kind == "mixed":
            a, ra = self._candidates(data, "transfer")
            b, rb = self._candidates(data, "direct")
            return a + b, ra + [r for r in rb if r not in ra]
        ref, pol = data.reference, data.policy
        hub = ref["hub"]
        veh = data.vehicles[0]
        points = self._points(data)
        times = self._times(data, points, kind)
        out, runs = [], []
        for t in times:
            for pk in points:
                runs.append((t, pk))
                to_hub = max(1, hub["loop_offset_min"] - pk["loop_offset_min"])
                hub_arr = T.add(t, to_hub)
                if kind == "transfer":   # 합승을 직접 고른 사람은 환승형에 넣지 않음
                    ids = [a.id for a in data.applications if not (a.source == "worker" and a.preferred_option == "shuttle_direct")
                           and self._can_ride(ref, (t, pk), a)
                           and self._transfer_ok(ref, a, hub_arr)]
                    out.append(Cand((t, pk["id"], None), t, None, veh["loop_run_cost"], to_hub + pol["loop_return_min"],
                                    ids, pk, hub_arr, veh["id"], veh["capacity"]))
                else:
                    ok = [a for a in data.applications if self._can_ride(ref, (t, pk), a)]
                    sec = {a.id: self._sector(ref, a) for a in ok}
                    far = {a.id: _dist_m(hub["coord"], self._target(ref, a)) for a in ok}
                    rate = self._rate(ref, pol)
                    seen = set()
                    for zs in self._corridor_sets():
                        for lim in (None, self.NEAR_M):
                            riders = [a for a in ok if sec[a.id] in zs and (lim is None or far[a.id] <= lim)]
                            # 정원보다 많으면 먼저 퇴근하는 순으로 정원만큼 (그 사람들 기준으로 경로·비용 계산)
                            riders = sorted(riders, key=lambda a: (a.ready_time, a.id))[:veh["capacity"]]
                            riders = self._cap_detour(ref, pol, riders)
                            sig = tuple(a.id for a in riders)
                            if not riders or sig in seen:
                                continue
                            seen.add(sig)
                            _, occ, _ = self._corridor(ref, pol, riders)
                            cost = int(round(rate * occ, -3))
                            did = "z:" + "-".join(str(z) for z in zs) + ("" if lim is None else ":near")
                            out += self._with_small(data, Cand((t, pk["id"], did), t, did, cost, to_hub + occ, list(sig), pk, hub_arr,
                                                               veh["id"], veh["capacity"]))
        return out, runs

    # ---- 그리디 선택 --------------------------------------------------------
    def _plan(self, data: DispatchInput, kind: str) -> PlanOption:
        ref, pol = data.reference, data.policy
        veh = data.vehicles[0]
        cap = veh["capacity"]
        n_of = {v["id"]: v.get("count", 1) for v in data.vehicles}
        by_id = {a.id: a for a in data.applications}
        cands, runs = self._candidates(data, kind)
        chosen = {}            # key -> [ids]
        busy = []              # (start, end, 차량 id)
        spent = 0
        left = set(by_id)
        blocked = defaultdict(set)   # app id -> 막힌 사유 코드들

        while True:
            best = None
            for key, run, did, cost, occ, ids, _, _, vid, ccap in cands:
                if key in chosen or key[:3] in {k[:3] for k in chosen}:
                    continue
                take = sorted((i for i in ids if i in left), key=lambda i: (by_id[i].source != "worker", by_id[i].ready_time, i))   # 실제 신청 먼저
                if not take:
                    continue
                take = take[:ccap]
                s, e = T.to_min(run), T.to_min(run) + occ
                if sum(1 for bs, be, bv in busy if bv == vid and bs < e and s < be) >= n_of[vid]:
                    for i in take:
                        blocked[i].add("no_vehicle")
                    continue
                if spent + cost > pol["daily_budget"] or len(chosen) >= pol.get("max_runs_per_night", 99):
                    for i in take:
                        blocked[i].add("over_budget")
                    continue
                if len(take) < pol["min_riders_per_run"]:
                    for i in take:
                        blocked[i].add("below_min_riders")
                    continue
                score = (sum(1 for i in take if by_id[i].source == "worker"), len(take), -cost, -T.to_min(run))
                if best is None or score > best[0]:
                    best = (score, key, run, cost, occ, take, vid)
            if not best:
                break
            _, key, run, cost, occ, take, vid = best
            chosen[key] = take
            busy.append((T.to_min(run), T.to_min(run) + occ, vid))
            spent += cost
            left -= set(take)

        # 고른 회차에 남은 자리가 있으면 더 태우기
        for key, run, did, cost, occ, ids, _, _, vid, ccap in cands:
            if key in chosen:
                for i in ids:
                    if i in left and len(chosen[key]) < ccap:
                        chosen[key].append(i)
                        left.discard(i)

        unassigned = []
        for i in sorted(left):
            a = by_id[i]
            rideable = [c for c in cands if i in c[5]]
            if not rideable:
                hub_arr_any = any(self._can_ride(ref, r, a) for r in runs)
                code = "no_route" if (kind == "transfer" and hub_arr_any) else "wait_too_long"
            elif any(c[0] in chosen for c in rideable):
                code = "over_capacity"
            else:
                order = ["below_min_riders", "over_budget", "no_vehicle"]
                code = next((c for c in order if c in blocked[i]), "below_min_riders")
            n = {"below_min_riders": pol["min_riders_per_run"], "over_capacity": cap, "wait_too_long": a.max_wait_min}.get(code)
            unassigned.append(Unassigned(i, code, reason(code, n)))

        return self._build(data, kind, chosen, unassigned)

    # ---- 결과 조립 ----------------------------------------------------------
    @staticmethod
    def _loop_from(ref, pk):
        """순환 경로에서 승차 지점과 가장 가까운 점부터 DDP 까지."""
        path = ref["shuttle_loop_path"]
        i = min(range(len(path)), key=lambda k: _dist_m(path[k], pk["coord"]))
        return [pk["coord"]] + path[i + 1:]

    def _table(self, data, kind, cands, chosen):
        """후보 비교표: (출발시각, 승차 지점) 한 줄씩. 직행형은 방향별 차를 묶어 한 줄로."""
        pol = data.policy
        rows = {}
        for c in cands:
            ck = "transfer" if c.did is None else "direct"
            k = (c.start, c.point["id"], ck)
            r = rows.setdefault(k, {"time": c.start, "point_id": c.point["id"], "point": c.point["name"].split(" (")[0],
                                    "type": "환승형" if ck == "transfer" else "합승형", "_ck": ck, "_ids": set(),
                                    "assigned": 0, "cost": 0, "trips": 0, "_max": 0})
            r["_ids"] |= set(c.ids)
            r["_max"] = max(r["_max"], len(c.ids))  # 직행형: 한 방향에 가장 많이 몰린 인원
            if c.key in chosen:
                r["assigned"] += len(chosen[c.key])
                r["cost"] += c.cost
                r["trips"] += 1
        out = []
        for (t, _, _), r in sorted(rows.items(), key=lambda kv: (T.to_min(kv[0][0]), kv[0][1], kv[0][2])):
            ck = r.pop("_ck")
            r["riders"] = len(r.pop("_ids"))
            most = r.pop("_max")
            if r["trips"]:
                r["status"] = "편성"
            elif r["riders"] == 0:
                r["status"] = "탈 수 있는 신청 없음"
            elif most < pol["min_riders_per_run"]:
                r["status"] = f"최소 {pol['min_riders_per_run']}명 미달" + ("(방향별)" if ck == "direct" and r["riders"] >= pol["min_riders_per_run"] else "")
            else:
                r["status"] = "다른 후보가 먼저 태움(정원·예산·차량)"
            out.append(r)
        return out

    def _build(self, data, kind, chosen, unassigned):
        ref, pol = data.reference, data.policy
        veh = data.vehicles[0]
        hub = ref["hub"]
        by_id = {a.id: a for a in data.applications}
        cands, _ = self._candidates(data, kind)
        info = {c.key: c for c in cands}
        trips, waits, routes = [], [], set()
        order = sorted(chosen.items(), key=lambda kv: (T.to_min(kv[0][0]), kv[0][1], kv[0][2] or ""))
        for n, (key, ids) in enumerate(order):
            c = info[key]
            t, pk, did = c.start, c.point, c.did
            v = next(x for x in data.vehicles if x["id"] == c.vid)
            vtag = "" if v is veh else f" · {v['name']}"
            riders = [by_id[i] for i in ids]
            at = defaultdict(list)
            for a in riders:
                b = self._board(ref, (t, pk), a)
                at[b[0]["id"] if b else pk["id"]].append(a.id)
            stops = [Stop(q["id"], q["name"], T.add(t, q["loop_offset_min"] - pk["loop_offset_min"]), at[q["id"]], q["coord"])
                     for q in sorted(ref["pickup_points"], key=lambda q: q["loop_offset_min"]) if at.get(q["id"])]
            pk_short = pk["name"].split(" (")[0]
            if did is None:
                hub_arr = c.hub_arr
                stops.append(Stop(hub["id"], hub["name"], hub_arr, [], hub["coord"]))
                transfers = []
                for a in riders:
                    route, bus, arr = connect_bus(ref, a, hub_arr)
                    w = T.diff(bus, hub_arr)
                    waits.append(w)
                    routes.add(a.destination_id)
                    transfers.append(Transfer(a.id, route, hub_arr, bus, w, arr, a.destination_id))
                trips.append(Trip(f"{'C' if kind == 'mixed' else 'A'}{n + 1}", veh["id"], f"합승 셔틀 {n + 1}회차 · {pk_short} {t} 출발", "loop_to_hub", t,
                                  stops, ids, veh["loop_run_cost"], pol.get("transfer_fare", 1000),
                                  transfers=transfers, path=self._loop_from(ref, pk)))
            else:
                drops, occ, _ = self._corridor(ref, pol, riders)
                path = self._loop_from(ref, pk)
                for i, (coord, name, m, who) in enumerate(drops):
                    stops.append(Stop(f"drop-{who[0]}" if len(who) == 1 else f"drop-{i + 1}", name, T.add(c.hub_arr, m), [], coord))
                    path.append(coord)
                far_name = drops[-1][1].replace(" 정류소", "")
                label = f"방향별 합승({len(drops)}곳 하차, ~{far_name})"
                trips.append(Trip(f"{'C' if kind == 'mixed' else 'B'}{n + 1}", v["id"], f"{label if "합승" in label else "합승 셔틀 " + label} {n + 1}회차 · {pk_short} {t} 출발{vtag}", "direct", t,
                                  stops, ids, c.cost, rider_fare(c.cost, len(ids), pol),
                                  destination_id=did, path=path))
                waits += [0] * len(ids)

        budget = pol["daily_budget"]
        cost = sum(t.cost for t in trips)
        served = sum(len(t.riders) for t in trips)
        if kind == "transfer":
            pid, title, desc = "A", "안 A · 환승형", "승차 지점에서 DDP까지 셔틀, DDP에서 심야버스 환승"
            bus_paths = [{"route": destination(ref, d)["route"], "path": destination(ref, d)["bus_path"]} for d in sorted(routes)]
        elif kind == "mixed":
            pid, title, desc = "C", "안 C · 혼합형", "DDP에서 바로 심야버스를 탈 수 있는 사람은 환승, 나머지는 방향별 합승"
            bus_paths = [{"route": destination(ref, d)["route"], "path": destination(ref, d)["bus_path"]} for d in sorted(routes)]
        else:
            pid, title, desc = "B", "안 B · 방향별 합승형", "같은 방향끼리 한 차에 타고, 가까운 순서로 각자 목적지 근처에서 하차"
            bus_paths = []
        table = self._table(data, kind, cands, chosen)
        return PlanOption(
            plan_id=pid, kind=kind, title=title, description=desc, trips=trips, unassigned=unassigned,
            total_cost=cost, served=served,
            avg_transfer_wait_min=round(sum(waits) / len(waits), 1) if waits else 0.0,
            budget_ratio=round(cost / budget, 3) if budget else 0.0,
            metrics={"trips": len(trips), "cost_per_rider": round(cost / served) if served else 0,
                     "fill_rate": round(served / len(data.applications), 3) if data.applications else 0.0,
                     "candidates": len(table),
                     "candidate_table": table,
                     "engine": "stub.GreedyOptimizer"},
            bus_paths=bus_paths)
