"""엔진 등록소. 알고리즘을 꽂는 곳.

우선순위: 환경변수 > engines.json > 기본 스텁
  환경변수 예) JIBEURO_OPTIMIZER=my_algo.milp:MilpOptimizer
  engines.json 예) {"optimizer": "my_algo.milp:MilpOptimizer"}
값은 "모듈경로:클래스이름". 클래스는 인자 없이 생성 가능해야 합니다.
"""
import importlib
import json
import os

from . import contracts
from .reference import ROOT

DEFAULTS = {
    "parser": "jibeuro.engines.llm_parser:LlmIntentParser",  # OPENAI_API_KEY/ANTHROPIC_API_KEY 없으면 규칙 기반 (스텁: stub_parser:RuleIntentParser)
    "diagnoser": "jibeuro.engines.stub_diagnoser:TimetableDiagnoser",
    "demand": "jibeuro.engines.forecast_demand:ForecastFileDemand",  # 예측 결과 CSV, 없으면 OA-12913 분위수 (스텁: stub_demand:SyntheticDemand)
    "optimizer": "jibeuro.engines.milp_optimizer:MilpOptimizer",  # pulp·highspy 없으면 그리디로 자동 대체 (스텁: stub_optimizer:GreedyOptimizer)
    "copilot": "jibeuro.engines.llm_copilot:LlmCopilot",  # OPENAI_API_KEY/ANTHROPIC_API_KEY 없으면 템플릿 요약 (스텁: stub_copilot:TemplateCopilot)
}
PROTOCOLS = {
    "parser": contracts.IntentParser,
    "diagnoser": contracts.RouteDiagnoser,
    "demand": contracts.DemandSource,
    "optimizer": contracts.DispatchOptimizer,
    "copilot": contracts.Copilot,
}
_cache = {}


def _config() -> dict:
    path = os.path.join(ROOT, "engines.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {}


def spec(name: str) -> str:
    return os.environ.get(f"JIBEURO_{name.upper()}") or _config().get(name) or DEFAULTS[name]


def get(name: str):
    target = spec(name)
    if target not in _cache:
        module, _, cls = target.partition(":")
        obj = getattr(importlib.import_module(module), cls)()
        if not isinstance(obj, PROTOCOLS[name]):
            raise TypeError(f"{target} 는 {PROTOCOLS[name].__name__} 인터페이스를 만족하지 않습니다.")
        _cache[target] = obj
    return _cache[target]


def describe() -> dict:
    out = {}
    for name in DEFAULTS:
        stub = ".stub_" in spec(name)
        try:
            stub = bool(getattr(get(name), "is_stub", stub))  # 엔진이 스스로 대체 중임을 알릴 수 있음
        except Exception:
            pass
        out[name] = {"impl": spec(name), "stub": stub}
        try:
            llm = getattr(get(name), "llm", None)
            if llm is not None and not stub:
                out[name]["label"] = llm.label   # 예: Claude (claude-haiku-5-5). 키 값은 넣지 않음
        except Exception:
            pass
    return out
