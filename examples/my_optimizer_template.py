"""새 편성 알고리즘 템플릿. 이 파일을 복사해 optimize() 안만 채우세요.

등록 방법 (택1)
  1) engines.json  →  {"optimizer": "examples.my_optimizer_template:MyOptimizer"}
  2) 환경변수      →  set JIBEURO_OPTIMIZER=examples.my_optimizer_template:MyOptimizer   (Windows)
                      export JIBEURO_OPTIMIZER=examples.my_optimizer_template:MyOptimizer (mac/Linux)
검증
  python -m unittest tests.test_contracts -v   (환경변수를 건 상태로 실행)
"""
from jibeuro.contracts import DispatchInput, PlanOption, Stop, Transfer, Trip, Unassigned  # noqa: F401
from jibeuro.engines.stub_optimizer import GreedyOptimizer


class MyOptimizer:
    def optimize(self, data: DispatchInput) -> list:
        # data.applications : list[Application]  (앱 신청 + DemandSource 가 만든 가상/예측 신청)
        # data.vehicles     : [{"id","name","capacity","count","loop_run_cost",...}]
        # data.policy       : {"daily_budget","min_riders_per_run","subsidy_ratio","fare_cap",...}
        # data.reference    : reference.json 전체 (정류장 좌표, 후보 회차, 심야버스 시각 ...)
        #
        # TODO: 여기서 MILP/휴리스틱을 풀고 PlanOption 목록을 만들어 돌려주세요.
        #       지금은 기본 스텁 결과를 그대로 돌려줍니다.
        return GreedyOptimizer().optimize(data)
