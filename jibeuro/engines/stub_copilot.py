"""[스텁] AI 편성 코파일럿 — 집계·운행안 숫자를 문장 템플릿으로 요약.

교체 대상: LLM 요약(집계 summary 와 plans JSON 을 프롬프트로 넣고 3문장 요약 + 근거 목록을 받기).
최종 확정은 항상 운영자가 하므로, 이 엔진은 '설명'만 합니다.
"""
from ..contracts import CopilotBrief


class TemplateCopilot:
    def brief(self, summary: dict, plans: list, reference: dict) -> CopilotBrief:
        bullets, evidence = [], []
        slots = summary.get("by_slot", [])
        if slots:
            peak = max(slots, key=lambda s: s["count"])
            dests = summary.get("by_destination", [])
            top = max(dests, key=lambda d: d["count"]) if dests else None
            line = f"{peak['label']}에 신청 {peak['count']}명이 몰리고"
            if top and summary["total"]:
                line += f", {top['name'].replace(' 방면', '')} 방면이 {round(top['count'] / summary['total'] * 100)}%예요."
            bullets.append(line)
        rec = next((p for p in plans if p.get("recommended")), None)
        if rec:
            others = [p for p in plans if p is not rec]
            extra = ""
            if others:
                o = others[0]
                extra = f" ({o['title'].split(' · ')[-1]}은 {o['served']}명·{o['total_cost'] // 1000:,}천원)"
            bullets.append(f"{rec['title'].split(' · ')[0]}({rec['title'].split(' · ')[-1]})는 예산의 "
                           f"{round(rec['budget_ratio'] * 100)}%로 {rec['served']}명을 태울 수 있어 추천해요.{extra}")
            if rec["unassigned"]:
                codes = {}
                for u in rec["unassigned"]:
                    codes[u["reason"]] = codes.get(u["reason"], 0) + 1
                reason, n = max(codes.items(), key=lambda kv: kv[1])
                bullets.append(f"미편성 {len(rec['unassigned'])}명 중 {n}명은 '{reason}' 사유예요.")
        temp = [p["name"] for p in reference["pickup_points"] if p.get("temporary")]
        if temp:
            bullets.append(f"{temp[0].split(' (')[0]} 승차 후보지는 보행 동선 확인이 필요해요.")
        evidence = [
            {"label": "총 신청", "value": f"{summary.get('total', 0)}명 (앱 {summary.get('worker', 0)} · 가상/예측 {summary.get('synthetic', 0)})"},
            {"label": "수요 수준", "value": summary.get("level_label", "")},
        ] + [
            {"label": p["title"], "value": f"비용 {p['total_cost']:,}원 · 지원 {p['served']}명 · 미편성 {len(p['unassigned'])}명 · 평균 환승대기 {p['avg_transfer_wait_min']}분"}
            for p in plans
        ] + [{"label": "엔진", "value": "규칙 기반 설명"}]
        return CopilotBrief(bullets=bullets[:4], evidence=evidence)
