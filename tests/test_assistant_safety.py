"""귀가비서 오신청 방지 회귀 테스트 (#20 30개 예문 중 신청·대안·부정 사례)."""
import json
import unittest
from pathlib import Path

from jibeuro import service
from jibeuro.engines.stub_parser import RuleIntentParser

CASES = json.loads((Path(__file__).parent / "fixtures/assistant_ko_30.json").read_text())["cases"]


class AssistantSafetyTest(unittest.TestCase):
    def setUp(self):
        self.p, self.ref = RuleIntentParser(), service._ref()

    def test_never_applies_on_negation(self):
        for t in ["그걸로 신청해 달라는 건 아니에요. 아직 신청하지 마세요", "신청하지 마세요", "그걸로 신청은 취소할게요",
                  "아직 예약하지 말아 주세요", "접수 안 해도 돼요, 잠깐만요"]:
            with self.subTest(t=t):
                self.assertNotEqual(self.p.parse(t, {}, self.ref).intent, "apply")

    def test_apply_and_alternatives(self):
        for c in CASES:
            if c["intent"] in ("apply", "alternatives") or c.get("must_not_apply"):
                with self.subTest(no=c["no"]):
                    self.assertEqual(self.p.parse(c["text"], c.get("context") or {}, self.ref).intent, c["intent"])


if __name__ == "__main__":
    unittest.main()
