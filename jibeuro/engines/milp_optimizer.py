"""운행안 계산 — MILP(혼합정수계획) 엔진. 6-2 '본선에서 반드시 구현 2. 운행안 계산'.

  pip install pulp highspy   (requirements.txt 에 포함)
설치돼 있지 않으면 자동으로 그리디(stub_optimizer)로 계산하고 metrics.engine 에 그렇게 표시합니다.

모형 (안 A 환승형 / 안 B 직행형 각각 풀기)
  후보 c : (출발시각 6 × 승차 지점 2, [직행형이면 목적지 방향])  ← 제안서 '수준별 후보 24개'(유형 2는 안 A·B)
  변수   y_c ∈ {0,1} 회차 운행,  x_ac ∈ {0,1} 신청 a 를 회차 c 에 배정 (탈 수 있는 조합만 만듦)
  목적   max  Σ W·x_ac  −  Σ 비용_c·y_c / 1000  −  Σ 대기(분)_ac·x_ac
          (W=1000: 한 명 더 태우는 것이 비용·대기보다 항상 우선)
  제약   Σ_c x_ac ≤ 1                        신청마다 최대 1회차
         Σ_a x_ac ≤ 정원·y_c                 정원
         Σ_a x_ac ≥ 최소인원·y_c             최소 탑승 인원 미달 회차는 운행 안 함
         Σ_c 비용_c·y_c ≤ 일일 예산          예산
         각 회차 출발 시각 t 에서, 그 시각에 차량을 쓰는 회차 수 ≤ 차량 대수
  대기   = (셔틀 통과 − 승차 지점 도착) + (환승형이면 버스 도착 − DDP 도착)
"""
from .. import timeutil as T
from ..contracts import DispatchInput, PlanOption, Unassigned
from ..reference import destination
from ..schedule import connect_bus
from .stub_optimizer import GreedyOptimizer, reason

W_RIDER = 1000
W_REAL = 2000      # 실제 앱 신청은 예측 승객보다 먼저 태움(실제 신청이 없으면 결과는 그대로)
W_PRIORITY = 300   # 최근 미편성 1회당 가중(같은 예산이면 지난번에 빠진 사람부터 태움)


def _solver():
    try:
        import pulp
    except Exception:
        return None, None
    for name in ("HiGHS", "HiGHS_CMD", "PULP_CBC_CMD", "COIN_CMD"):
        cls = getattr(pulp, name, None)
        if cls is None:
            continue
        try:
            s = cls(msg=0, timeLimit=10)
            if s.available():
                return pulp, s
        except Exception:
            continue
    return pulp, None


class MilpOptimizer(GreedyOptimizer):
    @property
    def is_stub(self) -> bool:
        """MILP 풀이기가 없어 그리디로 대체 중이면 True (콘솔 '연결된 엔진'에 스텁으로 표시)."""
        return _solver()[1] is None

    def _plan(self, data: DispatchInput, kind: str) -> PlanOption:
        pulp, solver = _solver()
        if solver is None:
            plan = super()._plan(data, kind)
            plan.metrics["engine"] = "GreedyOptimizer (pulp·highspy 미설치로 대체)"
            return plan

        ref, pol = data.reference, data.policy
        veh = data.vehicles[0]
        cap = veh["capacity"]
        n_of = {v["id"]: v.get("count", 1) for v in data.vehicles}
        by_id = {a.id: a for a in data.applications}
        cands, runs = self._candidates(data, kind)
        cands = [c for c in cands if c[5]]  # 태울 사람이 있는 후보만
        hub = ref["hub"]

        def wait(a, c):
            b = self._board(ref, (c.start, c.point), a)
            w = b[3] if b else 0
            if c.did is None:
                _, bus, _ = connect_bus(ref, a, c.hub_arr)
                w += T.diff(bus, c.hub_arr) if bus else 0
            return w

        prob = pulp.LpProblem(f"jibeuro_{kind}", pulp.LpMaximize)
        def binvar(name):  # PuLP 2.x / 3.x+ 모두 지원
            if hasattr(prob, "add_variable"):
                return prob.add_variable(name, cat="Binary")
            return pulp.LpVariable(name, cat="Binary")

        y = {i: binvar(f"y_{i}") for i in range(len(cands))}
        x = {}
        for i, c in enumerate(cands):
            ids = c.ids
            for a in ids:
                x[a, i] = binvar(f"x_{a}_{i}")
        prob += (pulp.lpSum((W_RIDER + (W_REAL if by_id[a].source == "worker" else 0) + W_PRIORITY * min(3, getattr(by_id[a], "priority", 0) or 0)) * v for (a, i), v in x.items())
                 - pulp.lpSum(cands[i][3] / 1000 * y[i] for i in y)
                 - pulp.lpSum(wait(by_id[a], cands[i]) * v for (a, i), v in x.items()))
        for a in by_id:
            vs = [v for (aa, i), v in x.items() if aa == a]
            if vs:
                prob += pulp.lpSum(vs) <= 1
        for i in y:
            vs = [v for (a, ii), v in x.items() if ii == i]
            prob += pulp.lpSum(vs) <= cands[i].cap * y[i]
            prob += pulp.lpSum(vs) >= pol["min_riders_per_run"] * y[i]
        prob += pulp.lpSum(cands[i][3] * y[i] for i in y) <= pol["daily_budget"]
        if pol.get("max_runs_per_night"):
            prob += pulp.lpSum(y.values()) <= pol["max_runs_per_night"]  # 하룻밤 운행 횟수 상한
        span = {i: (T.to_min(c[1]), T.to_min(c[1]) + c[4]) for i, c in enumerate(cands)}
        for vid, n_veh in n_of.items():   # 차량 종류마다, 같은 시각에 쓰는 회차 수 ≤ 대수
            for t in sorted({s for i, (s, _) in span.items() if cands[i].vid == vid}):
                using = [y[i] for i, (s, e) in span.items() if cands[i].vid == vid and s <= t < e]
                if len(using) > n_veh:
                    prob += pulp.lpSum(using) <= n_veh
        try:
            prob.solve(solver)
        except Exception:  # 풀이 실패 시 그리디로
            plan = super()._plan(data, kind)
            plan.metrics["engine"] = "GreedyOptimizer (MILP 풀이 실패로 대체)"
            return plan

        chosen, left = {}, set(by_id)
        if True:  # 값이 없으면(None) 운행 안 함으로 처리
            for i, c in enumerate(cands):
                if (y[i].value() or 0) > 0.5:
                    ids = sorted((a for a in c[5] if (x[a, i].value() or 0) > 0.5), key=lambda a: (by_id[a].ready_time, a))
                    if ids:
                        chosen[c[0]] = ids
                        left -= set(ids)

        spent = sum(c[3] for c in cands if c[0] in chosen)
        busy = [span[i] + (c.vid,) for i, c in enumerate(cands) if c[0] in chosen]
        unassigned = []
        for a_id in sorted(left):
            a = by_id[a_id]
            rideable = [(i, c) for i, c in enumerate(cands) if a_id in c[5]]
            if not rideable:
                any_run = any(self._can_ride(ref, r, a) for r in runs)
                code = "no_route" if (kind == "transfer" and any_run) else "wait_too_long"
            elif any(c[0] in chosen for _, c in rideable):
                code = "over_capacity"
            elif all(len([b for b in c[5] if b in left]) < pol["min_riders_per_run"] for _, c in rideable):
                code = "below_min_riders"
            elif all(spent + c[3] > pol["daily_budget"] for _, c in rideable) or len(chosen) >= pol.get("max_runs_per_night", 99):
                code = "over_budget"
            elif all(sum(1 for s, e, v in busy if v == c.vid and s < span[i][1] and span[i][0] < e) >= n_of[c.vid] for i, c in rideable):
                code = "no_vehicle"
            else:
                code = "below_min_riders"
            n = {"below_min_riders": pol["min_riders_per_run"], "over_capacity": cap, "wait_too_long": a.max_wait_min}.get(code)
            unassigned.append(Unassigned(a_id, code, reason(code, n)))

        plan = self._build(data, kind, chosen, unassigned)
        plan.metrics["engine"] = f"MilpOptimizer (PuLP · {solver.name})"
        return plan
