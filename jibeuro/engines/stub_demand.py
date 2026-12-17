"""[스텁] 가상 신청 생성 — 고정 시드 + 가중치 표본추출.

교체 대상: 수요예측(OA-12913 정류장×시간대 승차 → 포아송/음이항/LightGBM) 결과를
시나리오 표본으로 뽑아 Application(source="forecast") 목록으로 돌려주는 구현.
HANDOFF 문서 §5-2 의 '전환율 p' 를 여기서 적용하면 됩니다.
"""
import random

from ..contracts import Application


def _pick(rng: random.Random, weights: dict) -> str:
    keys = list(weights)
    return rng.choices(keys, weights=[weights[k] for k in keys])[0]


class SyntheticDemand:
    def applications(self, service_date: str, level: str, reference: dict) -> list:
        base = reference["synthetic_base"]
        scale = reference["demand_levels"][level]["scale"]
        rng = random.Random(f"{base['seed']}-{service_date}-{level}")
        n = max(0, round(base["total"] * scale))
        out = []
        for i in range(n):
            out.append(Application(
                id=f"S{level[0].upper()}{i + 1:03d}",
                workplace_id=_pick(rng, base["workplace_weights"]),
                ready_time=_pick(rng, base["ready_time_weights"]),
                destination_id=_pick(rng, base["destination_weights"]),
                max_wait_min=reference["service"]["default_max_wait_min"],
                source="synthetic",
                via="form",
            ))
        return out
