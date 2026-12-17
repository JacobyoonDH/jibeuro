"""[스텁] AI 귀가비서 — 규칙(정규식) 기반 자연어 해석.

교체 대상: LLM tool calling. 예) 모델에 set_trip_conditions(workplace_id, ready_time, destination_id)
도구를 주고, 그 인자를 ParseResult.fields 로 옮기면 됩니다. 화면은 그대로 동작합니다.
"""
import re

from ..contracts import ParseResult

WORKPLACE_KEYS = {
    "pyeonghwa": ["평화시장", "평화"],
    "doota": ["두타"],
    "migliore": ["밀리오레"],
    "jonghap": ["종합시장", "동대문종합"],
}
DEST_KEYS = {
    "wangsimni": ["왕십리", "성동", "행당"],
    "euljiro": ["을지로", "충무로", "서울역", "중구"],
    "sinseol": ["신설동", "청량리", "제기동"],
}
APPLY_WORDS = ["신청해", "신청할", "신청 해", "그걸로", "이걸로", "예약해", "예약할", "접수해", "좋아요", "네 신청"]
# 신청을 막는 표현. 신청 말이 들어 있어도 이게 있으면 절대 신청으로 보지 않음 (#20 30번)
NEG_APPLY = re.compile(r"(하지\s*마|하지\s*말|말아|마세요|마요|아니에요|아니야|아닌데|않|아직|취소|보류|잠깐|잠시만)")
NEG_REPLY = "알겠어요, 신청하지 않았어요. 신청하실 때 ‘이 경로로 신청’을 눌러 주세요."


def negates_apply(text: str) -> bool:
    """'신청하지 마세요'처럼 신청을 부정하는 말이면 True."""
    return bool(NEG_APPLY.search(text or ""))
ALT_WORDS = ["다른 방법", "다른 경로", "다른 귀가", "버스만", "버스로 가는", "택시"]
FIELD_NAMES = {"workplace_id": "근무지", "ready_time": "퇴근 시각", "destination_id": "가실 곳"}


def _parse_time(text: str, target_hours=None):
    """'00:40', '12시 40분', '새벽 1시 반', '오후 3시', '밤 11시', '저녁 9시 10분' 등. 시간대 제한 없음.
    오전/오후·새벽/밤 표현이 없으면 서비스 주 타깃 시간(target_hours)에 들어가는 쪽으로 해석합니다."""
    m = re.search(r"(\d{1,2})\s*[:시]\s*(\d{1,2})?\s*분?", text)
    if not m:
        return None
    h = int(m.group(1))
    mm = int(m.group(2) or 0)
    if re.search(rf"{m.group(1)}\s*시\s*반", text):
        mm = 30
    if h == 24:
        h = 0
    if not (0 <= h <= 23 and 0 <= mm <= 59):
        return None
    pm = any(w in text for w in ("오후", "저녁"))
    am = any(w in text for w in ("오전", "아침"))
    dawn = "새벽" in text
    night = "밤" in text
    if h <= 12:
        if pm:
            h = h % 12 + 12
        elif am or dawn:
            h = h % 12
        elif night:
            h = 0 if h == 12 else (h + 12 if h >= 6 else h)
        elif ":" not in m.group(0) or h == 12:
            # 'N시' 처럼 모호하면 주 타깃 시간대에 들어가는 쪽을 고름
            from .. import timeutil as T
            cands = [h % 12, h % 12 + 12]
            if target_hours:
                lo, hi = T.to_min(target_hours[0]), T.to_min(target_hours[1])
                def dist(c):
                    v = T.to_min(f"{c:02d}:{mm:02d}")
                    return 0 if lo <= v <= hi else min(abs(v - lo), abs(v - hi))
                h = min(cands, key=dist)
    return f"{h:02d}:{mm:02d}"


_PLACE_STOP = {"출발", "도착", "출근", "근무", "회사", "가게", "매장", "마세", "마요", "하지", "주세", "해주", "이에", "이예", "에요", "이요", "집", "퇴근", "새벽", "오전", "오후", "밤", "셔틀", "버스", "택시", "거기", "그쪽", "여기", "어디"}
_PLACE_RE = re.compile(r"([가-힣A-Za-z0-9]{2,12}?)\s*(?:쪽|방향|방면|근처)?\s*(?:으로|로|까지|에)?\s*"
                       r"(?:가요|갈래요|갈게요|가려고|가는데|가야|갑니다|가고|가$|이에요|예요|이요|요$)")


def extract_place(text: str):
    """'미아사거리 가요' → '미아사거리'. '…에서'(출발지)·근무지·시각 말은 뺀다. 못 찾으면 None."""
    t = re.sub(r"\d{1,2}\s*[:시]\s*\d{0,2}\s*분?|새벽|오전|오후|퇴근|마감|끝나고|끝나요|마쳐요", " ", text or "")
    t = re.sub(r"[가-힣A-Za-z0-9]+에서", " ", t)
    for keys in WORKPLACE_KEYS.values():
        for k in keys:
            t = t.replace(k + "몰", " ").replace(k, " ")
    for m in _PLACE_RE.finditer(t.replace(",", " ")):
        w = m.group(1)
        if w not in _PLACE_STOP and not w.isdigit() and not w.startswith("쪽"):
            return w
    return None


class RuleIntentParser:
    def parse(self, text: str, context: dict, reference: dict) -> ParseResult:
        t = text.strip()
        if any(w in t for w in APPLY_WORDS) or "신청" in t or "예약" in t or "접수" in t:
            if negates_apply(t):
                return ParseResult(fields={}, missing=[], reply=NEG_REPLY, intent="unknown")
            if any(w in t for w in APPLY_WORDS):
                return ParseResult(fields={}, missing=[], reply="", intent="apply")
        if any(w in t for w in ALT_WORDS):
            return ParseResult(fields={}, missing=[], reply="", intent="alternatives")

        fields = {}
        # 'A 말고 B' 는 B 를 뜻함: '말고' 뒤쪽을 먼저 보고, 없으면 문장 전체
        parts = [t.rsplit("말고", 1)[1], t] if "말고" in t else [t]
        for part in parts:
            tm = _parse_time(part, reference.get("service", {}).get("service_hours"))
            if tm:
                fields["ready_time"] = tm
                break
        for part in parts:
            wid = next((w for w, keys in WORKPLACE_KEYS.items() if any(k in part for k in keys)), None)
            if wid:
                fields["workplace_id"] = wid
                break
        for part in parts:
            did = next((d for d, keys in DEST_KEYS.items() if any(k in part for k in keys)), None)
            if did:
                fields["destination_id"] = did
                break

        merged = {**(context or {}), **fields}
        missing = [f for f in ("workplace_id", "ready_time", "destination_id") if not merged.get(f)]
        if not fields:
            return ParseResult(fields={}, missing=missing,
                               reply="퇴근 시각과 가실 곳을 말씀해 주세요. 예) “01:40 퇴근, 왕십리 가요”",
                               intent="unknown")
        if missing:
            ask = ", ".join(FIELD_NAMES[m] for m in missing)
            return ParseResult(fields=fields, missing=missing, reply=f"{ask}도 알려 주세요.")
        return ParseResult(fields=fields, missing=[], reply="")
