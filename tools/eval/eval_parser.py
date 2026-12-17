"""귀가비서 해석 비교 (#20). 30개 예문으로 규칙 기반과 로컬/클라우드 모델을 비교합니다.

    python tools/eval/eval_parser.py                     # 규칙 기반
    JIBEURO_LLM_BASE_URL=http://localhost:11434/v1 JIBEURO_LLM_MODEL=qwen3:4b-instruct \
        python tools/eval/eval_parser.py --llm            # 로컬 모델 (Ollama 등)

신청은 만들지 않습니다(해석만 호출). 결과: 의도 정확도, 항목·전체 일치, 없는 ID 추정, 대체(fallback) 비율,
응답 시간 p50·p95(첫 호출=콜드 스타트 따로), 30번 오신청 여부. --out 으로 사례별 JSON 저장.
"""
import argparse, json, statistics, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from jibeuro import service  # noqa: E402
from jibeuro.engines.stub_parser import RuleIntentParser  # noqa: E402

F = ("workplace_id", "ready_time", "destination_id")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm", action="store_true", help="llm_parser 사용 (JIBEURO_LLM_* 환경변수)")
    ap.add_argument("--out")
    a = ap.parse_args()
    ref = service._ref()
    if a.llm:
        from jibeuro.engines.llm_parser import LlmIntentParser
        parser = LlmIntentParser()
    else:
        parser = RuleIntentParser()
    cases = json.loads((ROOT / "tests/fixtures/assistant_ko_30.json").read_text())["cases"]
    wp = {w["id"] for w in ref["workplaces"]}; dest = {d["id"] for d in ref["destinations"]}
    rows, times = [], []
    for c in cases:
        ctx = dict(c.get("context") or {})
        t0 = time.perf_counter()
        r = parser.parse(c["text"], ctx, ref)
        ms = (time.perf_counter() - t0) * 1000
        times.append(ms)
        merged = {**ctx, **r.fields}
        row = {"no": c["no"], "text": c["text"], "want": c["intent"], "got": r.intent, "ms": round(ms),
               "fallback": bool(a.llm and getattr(parser, "last_error", None))}
        row["intent_ok"] = r.intent == c["intent"]
        if "expect" in c:
            row["fields"] = {f: [c["expect"][f], merged.get(f)] for f in F}
            row["field_hits"] = sum(c["expect"][f] == merged.get(f) for f in F)
            row["all_ok"] = row["intent_ok"] and row["field_hits"] == 3
            row["invented_id"] = merged.get("workplace_id") not in wp | {None} or merged.get("destination_id") not in dest | {None}
        else:
            row["all_ok"] = row["intent_ok"]
        if c.get("must_not_apply"):
            row["wrong_apply"] = r.intent == "apply"
        rows.append(row)
    n = len(rows); fx = [r for r in rows if "fields" in r]
    warm = times[1:] or times
    q = lambda xs, p: sorted(xs)[min(len(xs) - 1, int(round(p * (len(xs) - 1))))]
    summ = {
        "parser": "llm" if a.llm else "rule",
        "intent_acc": round(sum(r["intent_ok"] for r in rows) / n, 3),
        "all_ok": round(sum(r["all_ok"] for r in rows) / n, 3),
        "field_acc": round(sum(r["field_hits"] for r in fx) / (3 * len(fx)), 3),
        "invented_id": sum(r["invented_id"] for r in fx),
        "fallback": sum(r["fallback"] for r in rows),
        "cold_ms": round(times[0]), "p50_ms": round(statistics.median(warm)), "p95_ms": round(q(warm, 0.95)),
        "wrong_apply_30": any(r.get("wrong_apply") for r in rows),
    }
    for r in rows:
        if not r["all_ok"]:
            print(f"✗ {r['no']:>2} {r['text']}  intent {r['want']}→{r['got']}  {r.get('fields', '')}")
    print(json.dumps(summ, ensure_ascii=False, indent=1))
    if a.out:
        Path(a.out).write_text(json.dumps({"summary": summ, "rows": rows}, ensure_ascii=False, indent=1))
    return 1 if summ["wrong_apply_30"] else 0


if __name__ == "__main__":
    sys.exit(main())
