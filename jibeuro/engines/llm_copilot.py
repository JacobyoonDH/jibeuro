"""AI 편성 코파일럿 — GPT 또는 Claude 가 집계·운행안 숫자로 운영자용 요약을 씁니다.

키가 없거나 호출이 실패하면 템플릿 요약(stub_copilot)으로 답합니다. 최종 확정은 항상 운영자가 합니다.
설정은 llm_client.py 참고 (OPENAI_API_KEY 또는 ANTHROPIC_API_KEY).
같은 숫자에 대해서는 결과를 기억해 두어, 화면을 새로 고쳐도 다시 호출하지 않습니다.
"""
import hashlib
import json

from ..contracts import CopilotBrief
from .llm_client import LlmClient
from .stub_copilot import TemplateCopilot

SYSTEM = """너는 '집으로(路)' 운영 콘솔의 AI 편성 코파일럿이다. 동대문 상인회 운영자가 심야 합승 셔틀 운행안을
확정하기 전에 읽는 요약을 쓴다. 주어진 숫자만 쓰고 지어내지 않는다.
- bullets: 한국어 문장 3~4개. 각 60자 안팎. 존댓말(~요).
  1) 신청이 몰리는 시간·방향 2) 추천 안과 그 이유(태우는 인원·비용·예산 대비)
  3) 미편성의 주된 사유와 운영자가 바꿔 볼 수 있는 것(예: 예산, 회차 수, 최소 인원) 4) 필요하면 현장 확인 사항.
- 결정은 운영자가 한다는 전제로, 권하는 말투로 쓴다."""

SCHEMA = {
    "type": "object",
    "properties": {"bullets": {"type": "array", "items": {"type": "string"}}},
    "required": ["bullets"],
    "additionalProperties": False,
}


def _facts(summary, plans, reference):
    pol = reference.get("policy", {})
    return {
        "수요 수준": summary.get("level_label"),
        "총 신청": summary.get("total"),
        "시간대별 신청": [{k: s.get(k) for k in ("label", "count")} for s in summary.get("by_slot", [])],
        "방향별 신청": [{k: d.get(k) for k in ("name", "count")} for d in summary.get("by_destination", [])],
        "정책": {k: pol.get(k) for k in ("daily_budget", "max_runs_per_night", "min_riders_per_run", "max_transfer_wait_min")},
        "운행안": [{
            "안": p["title"], "추천": bool(p.get("recommended")), "태우는 인원": p["served"],
            "비용": p["total_cost"], "회차": len(p["trips"]), "평균 환승 대기(분)": p["avg_transfer_wait_min"],
            "회차 목록": [f"{t['depart']} {t['vehicle_name'].split(' · ')[0]} {len(t['riders'])}명" for t in p["trips"]],
            "미편성 사유": _count([u["reason"] for u in p["unassigned"]]),
        } for p in plans],
        "임시 승차 후보지": [q["name"] for q in reference.get("pickup_points", []) if q.get("temporary")],
    }


def _count(xs):
    out = {}
    for x in xs:
        out[x] = out.get(x, 0) + 1
    return out


class LlmCopilot(TemplateCopilot):
    def __init__(self, client=None):
        kind = None if client is None else ("openai" if hasattr(client, "chat") else "anthropic")
        self.llm = LlmClient(client=client, kind=kind)
        self._memo = {}
        self.last_error = None

    @property
    def is_stub(self):
        return not self.llm.available

    def brief(self, summary: dict, plans: list, reference: dict, cached_only: bool = False) -> CopilotBrief:
        """cached_only=True: AI를 새로 부르지 않음(이미 쓴 요약이 있으면 그것, 없으면 템플릿) → 대시보드를 바로 보여 주고 AI 요약은 따로 받음."""
        base = super().brief(summary, plans, reference)
        if not self.llm.available:
            return base
        if cached_only:
            facts = _facts(summary, plans, reference)
            key = hashlib.sha1(json.dumps(facts, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
            if key not in self._memo:
                return base
            evidence = [e for e in base.evidence if e["label"] != "엔진"] + [{"label": "엔진", "value": f"AI 요약 · {self.llm.label}"}]
            return CopilotBrief(bullets=self._memo[key], evidence=evidence)
        facts = _facts(summary, plans, reference)
        key = hashlib.sha1(json.dumps(facts, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        bullets = self._memo.get(key)
        if bullets is None:
            try:
                out = self.llm.json_call(SYSTEM, json.dumps(facts, ensure_ascii=False), SCHEMA, name="copilot_brief")
                bullets = [str(b).strip() for b in out.get("bullets", []) if str(b).strip()][:4]
                self.last_error = None
            except Exception as e:  # noqa: 어떤 실패든 템플릿 요약으로 답한다
                self.last_error = f"{type(e).__name__}: {e}"
                return base
            if not bullets:
                return base
            if len(self._memo) > 64:
                self._memo.clear()
            self._memo[key] = bullets
        evidence = [e for e in base.evidence if e["label"] != "엔진"] + [{"label": "엔진", "value": f"AI 요약 · {self.llm.label}"}]
        return CopilotBrief(bullets=bullets, evidence=evidence)
