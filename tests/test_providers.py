"""Provider 测试：离线 Mock 与 OpenAI 兼容客户端（网络调用全部用替身拦截）。"""

from __future__ import annotations

import json
from typing import Any
from urllib.error import HTTPError, URLError

import pytest

import reflexion_loop.providers as providers
from reflexion_loop.errors import ProviderError
from reflexion_loop.providers import (
    ChatMessage,
    LLMResponse,
    MockLLMProvider,
    OpenAICompatProvider,
    estimate_tokens,
)


class _FakeHTTPResponse:
    def __init__(self, body: str) -> None:
        self._body = body.encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False


def _messages() -> list[ChatMessage]:
    return [ChatMessage(role="system", content="你是助手"), ChatMessage(role="user", content="你好")]


def test_mock_provider_returns_scripted_responses_with_token_estimates() -> None:
    provider = MockLLMProvider(["第一版", LLMResponse(text="第二版", prompt_tokens=3, completion_tokens=4, model="x")])
    first = provider.complete(_messages())
    second = provider.complete(_messages())
    assert first.text == "第一版"
    assert first.prompt_tokens > 0 and first.completion_tokens > 0
    assert first.total_tokens == first.prompt_tokens + first.completion_tokens
    assert second.total_tokens == 7
    assert len(provider.calls) == 2


def test_mock_provider_responder_and_default_response() -> None:
    echo = MockLLMProvider(responder=lambda msgs: f"echo:{msgs[-1].content}")
    assert echo.complete(_messages()).text == "echo:你好"
    fixed = MockLLMProvider(default_response="固定回复")
    assert fixed.complete(_messages()).text == "固定回复"
    assert fixed.complete(_messages()).text == "固定回复"


def test_mock_provider_raises_when_script_exhausted() -> None:
    provider = MockLLMProvider(["只有一条"])
    provider.complete(_messages())
    with pytest.raises(ProviderError) as excinfo:
        provider.complete(_messages())
    assert excinfo.value.code == "provider_error"


def test_openai_compat_builds_request_and_parses_response(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    def fake_urlopen(request: Any, timeout: float = 0) -> _FakeHTTPResponse:
        captured["url"] = request.full_url
        captured["auth"] = request.get_header("Authorization")
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        captured["timeout"] = timeout
        return _FakeHTTPResponse(
            json.dumps(
                {
                    "model": "demo-model-2026",
                    "choices": [{"message": {"role": "assistant", "content": "改写结果"}}],
                    "usage": {"prompt_tokens": 11, "completion_tokens": 7},
                },
                ensure_ascii=False,
            )
        )

    monkeypatch.setattr(providers, "urlopen", fake_urlopen)
    provider = OpenAICompatProvider(
        base_url="https://gateway.example.com/v1/", api_key="sk-placeholder", model="demo-model", timeout_s=12.5
    )
    response = provider.complete(_messages(), max_tokens=321, temperature=0.1)

    assert captured["url"] == "https://gateway.example.com/v1/chat/completions"
    assert captured["auth"] == "Bearer sk-placeholder"
    assert captured["payload"]["model"] == "demo-model"
    assert captured["payload"]["max_tokens"] == 321
    assert captured["payload"]["temperature"] == pytest.approx(0.1)
    assert captured["payload"]["messages"] == [
        {"role": "system", "content": "你是助手"},
        {"role": "user", "content": "你好"},
    ]
    assert captured["timeout"] == pytest.approx(12.5)
    assert response.text == "改写结果"
    assert response.total_tokens == 18
    assert response.model == "demo-model-2026"


def test_openai_compat_estimates_tokens_when_usage_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    body = json.dumps({"choices": [{"message": {"content": "没有 usage 字段"}}]}, ensure_ascii=False)
    monkeypatch.setattr(providers, "urlopen", lambda request, timeout=0: _FakeHTTPResponse(body))
    provider = OpenAICompatProvider(base_url="https://gateway.example.com/v1", api_key="sk-test", model="m")
    response = provider.complete(_messages())
    assert response.text == "没有 usage 字段"
    assert response.prompt_tokens == sum(estimate_tokens(message.content) for message in _messages())
    assert response.completion_tokens == estimate_tokens("没有 usage 字段")
    assert response.model == "m"


def test_openai_compat_maps_http_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_urlopen(request: Any, timeout: float = 0) -> _FakeHTTPResponse:
        raise HTTPError(request.full_url, 429, "Too Many Requests", None, None)

    monkeypatch.setattr(providers, "urlopen", fake_urlopen)
    provider = OpenAICompatProvider(base_url="https://gateway.example.com/v1", api_key="sk-test", model="m")
    with pytest.raises(ProviderError) as excinfo:
        provider.complete(_messages())
    assert excinfo.value.details == {"status": 429}


def test_openai_compat_maps_network_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_urlopen(request: Any, timeout: float = 0) -> _FakeHTTPResponse:
        raise URLError("connection refused")

    monkeypatch.setattr(providers, "urlopen", fake_urlopen)
    provider = OpenAICompatProvider(base_url="https://gateway.example.com/v1", api_key="sk-test", model="m")
    with pytest.raises(ProviderError):
        provider.complete(_messages())


@pytest.mark.parametrize(
    "body",
    ["not-json", json.dumps({"choices": []}), json.dumps({"choices": [{"message": {"content": 123}}]})],
)
def test_openai_compat_rejects_malformed_body(monkeypatch: pytest.MonkeyPatch, body: str) -> None:
    monkeypatch.setattr(providers, "urlopen", lambda request, timeout=0: _FakeHTTPResponse(body))
    provider = OpenAICompatProvider(base_url="https://gateway.example.com/v1", api_key="sk-test", model="m")
    with pytest.raises(ProviderError):
        provider.complete(_messages())


def test_openai_compat_requires_api_key_and_model() -> None:
    with pytest.raises(ProviderError):
        OpenAICompatProvider(base_url="https://gateway.example.com/v1", api_key="", model="m")
    with pytest.raises(ProviderError):
        OpenAICompatProvider(base_url="https://gateway.example.com/v1", api_key="sk-test", model=" ")


def test_estimate_tokens_handles_cjk_and_ascii() -> None:
    assert estimate_tokens("") == 0
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("你好世界") == 4
    assert estimate_tokens("你a") == 2
