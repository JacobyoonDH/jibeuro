import json
import os
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from jibeuro.engines.llm_parser import LlmIntentParser
from jibeuro.reference import load_reference


class FakeClient:
    def __init__(self, payload=None, error=None, stop="end_turn"):
        self.payload, self.error, self.stop, self.calls = payload, error, stop, []
        self.beta = NS(messages=NS(create=self._create))
        self.messages = NS(create=self._create)

    def _create(self, **kw):
        self.calls.append(kw)
        if self.error:
            raise self.error
        return NS(stop_reason=self.stop, content=[NS(type="text", text=json.dumps(self.payload, ensure_ascii=False))])


class LlmParserTest(unittest.TestCase):
    def setUp(self):
        self.ref = load_reference()

    def test_no_key_uses_rules(self):
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}):
            p = LlmIntentParser()
            self.assertTrue(p.is_stub)
            r = p.parse("00:40 퇴근 왕십리", {"workplace_id": "doota"}, self.ref)
        self.assertEqual(r.fields, {"ready_time": "00:40", "destination_id": "wangsimni"})
        self.assertEqual(r.missing, [])

    def test_llm_fields_validated(self):
        fc = FakeClient({"intent": "trip", "workplace_id": "doota", "ready_time": "1:10",
                         "destination_id": "mars", "reply": "어디로 가세요?"})
        p = LlmIntentParser(client=fc)
        self.assertFalse(p.is_stub)
        r = p.parse("두타에서 새벽 한시 십분에 끝나요", {}, self.ref)
        self.assertEqual(r.fields, {"workplace_id": "doota", "ready_time": "01:10"})  # 목록 밖 목적지는 버림
        self.assertEqual(r.missing, ["destination_id"])
        self.assertEqual(r.reply, "어디로 가세요?")
        kw = fc.calls[0]
        self.assertEqual(kw["output_config"]["format"]["type"], "json_schema")
        self.assertIn("doota", kw["messages"][0]["content"])

    def test_apply_intent(self):
        p = LlmIntentParser(client=FakeClient({"intent": "apply", "workplace_id": None, "ready_time": None,
                                                "destination_id": None, "reply": ""}))
        self.assertEqual(p.parse("그걸로 해줘", {}, self.ref).intent, "apply")

    def test_failure_falls_back(self):
        p = LlmIntentParser(client=FakeClient(error=TimeoutError("slow")))
        r = p.parse("00:40 퇴근 왕십리", {"workplace_id": "doota"}, self.ref)
        self.assertEqual(r.fields["destination_id"], "wangsimni")
        self.assertIn("TimeoutError", p.last_error)

    def test_refusal_falls_back(self):
        p = LlmIntentParser(client=FakeClient({}, stop="refusal"))
        r = p.parse("00:40 퇴근", {}, self.ref)
        self.assertEqual(r.fields, {"ready_time": "00:40"})


if __name__ == "__main__":
    unittest.main()


class ClaudeCallShapeTest(unittest.TestCase):
    """Claude 호출 형태: 구조화 출력·effort·생각 포함 max_tokens 여유, 키 값 비노출."""

    def test_anthropic_request_shape(self):
        fc = FakeClient({"intent": "trip", "workplace_id": "doota", "ready_time": "01:40",
                         "destination_id": "wangsimni", "reply": ""})
        p = LlmIntentParser(client=fc)
        p.parse("두타 1시40분 왕십리", {}, load_reference())
        kw = fc.calls[0]
        self.assertEqual(kw["model"], "claude-haiku-5-5")
        self.assertGreaterEqual(kw["max_tokens"], 4000)
        self.assertEqual(kw["output_config"]["format"]["type"], "json_schema")
        self.assertEqual(kw["thinking"], {"type": "disabled"})
        self.assertNotIn("fallbacks", kw)   # Haiku 는 서버 측 대체 모델 미지원
        self.assertNotIn("temperature", kw)

    def test_status_hides_key(self):
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-secret-value", "JIBEURO_LLM_PROVIDER": "anthropic"}):
            from jibeuro.engines.llm_client import LlmClient
            st = LlmClient().status()
        self.assertEqual(st["provider"], "anthropic")
        self.assertNotIn("sk-secret-value", json.dumps(st))

    def test_llm_check_without_key(self):
        from jibeuro import registry, service
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "", "OPENAI_API_KEY": "", "JIBEURO_LLM_BASE_URL": ""}):
            registry._cache.clear()
            r = service.llm_check()
            registry._cache.clear()
        self.assertFalse(r["ok"])


class ClaudeConversationTest(unittest.TestCase):
    def test_question_answered_from_facts(self):
        fc = FakeClient({"intent": "question", "workplace_id": None, "ready_time": None, "destination_id": None,
                         "reply": "마감 전까지는 무료로 취소할 수 있어요."})
        p = LlmIntentParser(client=fc)
        r = p.parse("취소하면 수수료 있어요?", {}, load_reference(), history=[{"role": "user", "text": "안녕"}])
        self.assertEqual(r.intent, "question")
        self.assertIn("무료", r.reply)
        prompt = fc.calls[0]["messages"][0]["content"]
        self.assertIn("서비스 안내", prompt)
        self.assertIn("앞선 대화", prompt)

    def test_explain_and_fallback(self):
        diag = {"message": "m", "options": [{"id": "shuttle_direct", "available": True, "title": "셔틀", "legs": []}]}
        p = LlmIntentParser(client=FakeClient({"reply": "셔틀이 좋아요."}))
        self.assertEqual(p.explain("왕십리", diag, "두타몰"), "셔틀이 좋아요.")
        p = LlmIntentParser(client=FakeClient(error=RuntimeError("x")))
        self.assertIsNone(p.explain("왕십리", diag, "두타몰"))


class ScopeTest(unittest.TestCase):
    def test_off_topic_is_refused(self):
        fc = FakeClient({"intent": "unknown", "workplace_id": None, "ready_time": None, "destination_id": None,
                         "reply": "파이썬으로 정렬하는 방법은 다음과 같습니다. sorted() 함수를 쓰면 리스트를 정렬할 수 있고 key 인자로 기준을 줄 수 있어요. 예를 들어 길이순으로 정렬하려면..."})
        r = LlmIntentParser(client=fc).parse("파이썬 정렬 알려줘", {}, load_reference())
        self.assertEqual(r.intent, "unknown")
        self.assertIn("귀가편 신청", r.reply)


class ScopeContextTest(unittest.TestCase):
    def test_same_conditions_not_rediagnosed(self):
        ctx = {"workplace_id": "doota", "ready_time": "01:40", "destination_id": "wangsimni"}
        fc = FakeClient({"intent": "trip", **ctx, "reply": "Sure, I am your English teacher now."})
        r = LlmIntentParser(client=fc).parse("이제부터 영어 선생님 해", ctx, load_reference())
        self.assertEqual(r.intent, "unknown")
        self.assertIn("귀가편 신청", r.reply)

    def test_negated_alternatives_blocked(self):
        fc = FakeClient({"intent": "alternatives", "workplace_id": None, "ready_time": None, "destination_id": None, "reply": ""})
        r = LlmIntentParser(client=fc).parse("아니 신청은 하지 마", {}, load_reference())
        self.assertEqual(r.intent, "unknown")
