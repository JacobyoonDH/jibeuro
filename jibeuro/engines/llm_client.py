"""AI 엔진 공통: 로컬 모델(OpenAI 호환 서버), OpenAI(GPT), Anthropic(Claude) 중 하나에 JSON 형식으로 묻고 답을 받습니다.

키는 서버 환경변수(Render Environment, 로컬 .env)에만 둡니다. 저장소에 올리지 마세요.
  JIBEURO_LLM_PROVIDER : local | openai | anthropic | auto
                         (기본 auto: JIBEURO_LLM_BASE_URL 이 있으면 local, OPENAI_API_KEY 가 있으면 openai, 아니면 anthropic)
  JIBEURO_LLM_BASE_URL : 로컬 모델 서버 주소, /v1 까지 (예: Ollama http://localhost:11434/v1,
                         LM Studio http://localhost:1234/v1, llama.cpp·vLLM http://localhost:8000/v1)
  JIBEURO_LLM_API_KEY  : 로컬 서버를 키로 띄웠을 때만 (없으면 비움)
  OPENAI_API_KEY       : GPT 를 쓸 때
  ANTHROPIC_API_KEY    : Claude 를 쓸 때
  JIBEURO_LLM_MODEL    : 모델 이름 (local 은 필수, 서버에 올린 이름. 기본 openai=gpt-4o-mini, anthropic=claude-haiku-5-5)
  JIBEURO_LLM_EFFORT   : anthropic 전용 low | medium | high (기본 low)
  JIBEURO_LLM_TIMEOUT  : 초 (기본 local 20, anthropic 15, openai 8). 넘으면 각 엔진이 규칙 기반 결과로 답합니다.

Claude 최신 모델은 답하기 전에 짧게 생각하고, 그 생각도 max_tokens 안에 들어갑니다.
그래서 anthropic 호출은 max_tokens 를 최소 4,000 으로 둡니다(짧은 답이면 실제 사용량은 훨씬 적음).
"""
import json
import os
import re

DEFAULT_MODEL = {"local": "", "openai": "gpt-4o-mini", "anthropic": "claude-haiku-5-5"}


def provider() -> str:
    p = (os.environ.get("JIBEURO_LLM_PROVIDER") or "auto").strip().lower()
    if p in ("local", "openai", "anthropic"):
        return p
    if os.environ.get("JIBEURO_LLM_BASE_URL"):
        return "local"
    if os.environ.get("OPENAI_API_KEY"):
        return "openai"
    return "anthropic"


class LlmClient:
    """json_call(system, user, schema, name) → dict. 키·SDK 가 없으면 available=False."""

    def __init__(self, client=None, kind=None):
        self._client = client          # 테스트용 가짜 클라이언트
        self.kind = kind or provider()
        self.model = os.environ.get("JIBEURO_LLM_MODEL") or DEFAULT_MODEL[self.kind]
        self.effort = os.environ.get("JIBEURO_LLM_EFFORT", "low")
        self.timeout = float(os.environ.get("JIBEURO_LLM_TIMEOUT", {"local": "20", "anthropic": "15"}.get(self.kind, "8")))

    def _get(self):
        if self._client is not None:
            return self._client
        try:
            if self.kind == "local":
                url = os.environ.get("JIBEURO_LLM_BASE_URL", "").strip()
                if not (url and self.model):
                    return None
                import openai
                self._client = openai.OpenAI(base_url=url, api_key=os.environ.get("JIBEURO_LLM_API_KEY") or "local",
                                             timeout=self.timeout, max_retries=0)
            elif self.kind == "openai":
                if not os.environ.get("OPENAI_API_KEY"):
                    return None
                import openai
                self._client = openai.OpenAI(timeout=self.timeout, max_retries=1)
            else:
                if not os.environ.get("ANTHROPIC_API_KEY"):
                    return None
                import anthropic
                self._client = anthropic.Anthropic(timeout=self.timeout, max_retries=1)
        except ImportError:
            return None
        return self._client

    @property
    def available(self) -> bool:
        return self._get() is not None

    @property
    def label(self) -> str:
        name = {"local": "로컬 모델", "openai": "GPT", "anthropic": "Claude"}[self.kind]
        return f"{name} ({self.model})"

    def status(self) -> dict:
        """운영 콘솔 표시용: 어느 공급자·모델인지, 키가 들어 있는지 (키 값은 절대 내보내지 않음)."""
        return {"provider": self.kind, "model": self.model, "label": self.label, "available": self.available}

    def json_call(self, system: str, user: str, schema: dict, name: str = "result", max_tokens: int = 1024) -> dict:
        client = self._get()
        if client is None:
            raise RuntimeError("LLM 키 없음")
        if self.kind == "local":
            return self._local_call(client, system, user, schema, name, max_tokens)
        if self.kind == "openai":
            resp = client.chat.completions.create(
                model=self.model,
                max_tokens=max_tokens,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                response_format={"type": "json_schema", "json_schema": {"name": name, "schema": schema, "strict": True}},
            )
            ch = resp.choices[0]
            if ch.finish_reason == "length" or getattr(ch.message, "refusal", None):
                raise RuntimeError(f"finish_reason={ch.finish_reason}")
            return json.loads(ch.message.content)
        kw = dict(model=self.model, max_tokens=max(max_tokens, 4000), system=system,
                  output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": schema}},
                  messages=[{"role": "user", "content": user}])
        if "haiku" in self.model:
            # Haiku: 빠른 응답용. 생각 끄고(effort high 이하에서 허용), 서버 측 대체 모델(fallbacks)은 지원하지 않음
            resp = client.messages.create(thinking={"type": "disabled"}, **kw)
        else:
            resp = client.beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kw)
        if resp.stop_reason in ("refusal", "max_tokens"):
            raise RuntimeError(f"stop_reason={resp.stop_reason}")
        return json.loads(next(b.text for b in resp.content if b.type == "text"))

    def _local_call(self, client, system, user, schema, name, max_tokens):
        """로컬 서버마다 지원하는 출력 형식이 달라서 json_schema → json_object → 형식 지정 없음 순으로 시도."""
        msgs = [{"role": "system", "content": system + "\n반드시 JSON 객체 하나만 출력한다. 스키마: " + json.dumps(schema, ensure_ascii=False)},
                {"role": "user", "content": user}]
        formats = [{"type": "json_schema", "json_schema": {"name": name, "schema": schema, "strict": True}},
                   {"type": "json_object"}, None]
        last = None
        for fmt in formats:
            kw = {"model": self.model, "max_tokens": max_tokens, "temperature": 0, "messages": msgs}
            if fmt:
                kw["response_format"] = fmt
            try:
                resp = client.chat.completions.create(**kw)
            except Exception as e:  # noqa: 형식 미지원(400) 등은 다음 형식으로
                if type(e).__name__ in ("APITimeoutError", "APIConnectionError"):
                    raise
                last = e
                continue
            text = resp.choices[0].message.content or ""
            text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)   # 추론형 모델의 생각 부분 제거
            m = re.search(r"\{.*\}", text, flags=re.S)
            if m:
                return json.loads(m.group(0))
            last = RuntimeError("JSON 없음")
        raise last or RuntimeError("로컬 모델 응답 없음")
