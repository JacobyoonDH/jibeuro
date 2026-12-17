import json
import os
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from jibeuro import registry, service
from jibeuro.engines.llm_client import provider
from jibeuro.engines.llm_copilot import LlmCopilot
from jibeuro.engines.llm_parser import LlmIntentParser
from jibeuro.reference import load_reference


class FakeOpenAI:
    def __init__(self, payload=None, error=None, finish="stop"):
        self.payload, self.error, self.finish, self.calls = payload, error, finish, []
        self.chat = NS(completions=NS(create=self._create))

    def _create(self, **kw):
        self.calls.append(kw)
        if self.error:
            raise self.error
        msg = NS(content=json.dumps(self.payload, ensure_ascii=False), refusal=None)
        return NS(choices=[NS(message=msg, finish_reason=self.finish)])


class OpenAiTest(unittest.TestCase):
    def setUp(self):
        self.ref = load_reference()

    def test_provider_auto(self):
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "x", "JIBEURO_LLM_PROVIDER": ""}):
            self.assertEqual(provider(), "openai")
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "", "JIBEURO_LLM_PROVIDER": "anthropic"}):
            self.assertEqual(provider(), "anthropic")

    def test_parser_with_gpt(self):
        fc = FakeOpenAI({"intent": "trip", "workplace_id": "doota", "ready_time": "01:40",
                         "destination_id": "wangsimni", "reply": ""})
        r = LlmIntentParser(client=fc).parse("두타 1시40분 왕십리", {}, self.ref)
        self.assertEqual(r.fields, {"workplace_id": "doota", "ready_time": "01:40", "destination_id": "wangsimni"})
        kw = fc.calls[0]
        self.assertEqual(kw["response_format"]["type"], "json_schema")
        self.assertTrue(kw["response_format"]["json_schema"]["strict"])

    def test_copilot_with_gpt_and_fallback(self):
        d = service.dashboard("normal")
        cp = LlmCopilot(client=FakeOpenAI({"bullets": ["요약 1", "요약 2", "요약 3"]}))
        b = cp.brief(d["summary"], d["plans"], self.ref)
        self.assertEqual(b.bullets, ["요약 1", "요약 2", "요약 3"])
        bad = LlmCopilot(client=FakeOpenAI(error=RuntimeError("down")))
        b2 = bad.brief(d["summary"], d["plans"], self.ref)
        self.assertTrue(b2.bullets and b2.bullets != ["요약 1", "요약 2", "요약 3"])

    def test_copilot_without_key_is_template(self):
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "", "ANTHROPIC_API_KEY": "", "JIBEURO_LLM_PROVIDER": ""}):
            self.assertTrue(LlmCopilot().is_stub)
        self.assertIn("copilot", registry.describe())


class LocalLlmTest(unittest.TestCase):
    def test_provider_local_auto(self):
        with mock.patch.dict(os.environ, {"JIBEURO_LLM_BASE_URL": "http://localhost:11434/v1", "JIBEURO_LLM_PROVIDER": ""}):
            self.assertEqual(provider(), "local")

    def test_local_falls_back_to_plain_json(self):
        from jibeuro.engines.llm_client import LlmClient
        calls = []

        def create(**kw):
            calls.append(kw)
            if "response_format" in kw:
                raise ValueError("400 response_format not supported")
            msg = NS(content='<think>음</think>결과: {"bullets": ["a"]}', refusal=None)
            return NS(choices=[NS(message=msg, finish_reason="stop")])

        c = LlmClient(client=NS(chat=NS(completions=NS(create=create))), kind="local")
        c.model = "exaone3.5"
        self.assertEqual(c.json_call("s", "u", {"type": "object"}), {"bullets": ["a"]})
        self.assertEqual(len(calls), 3)
