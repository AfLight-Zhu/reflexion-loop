"""LLM Provider 抽象：可插拔接口 + 离线 Mock + 仅依赖标准库的 OpenAI 兼容客户端。"""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from collections import deque
from collections.abc import Callable, Iterable, Sequence
from typing import Any, Literal
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from pydantic import BaseModel, Field

from .errors import ProviderError

Role = Literal["system", "user", "assistant"]


class ChatMessage(BaseModel):
    """一条对话消息。"""

    role: Role
    content: str

    def to_dict(self) -> dict[str, str]:
        return {"role": self.role, "content": self.content}


def estimate_tokens(text: str) -> int:
    """粗略估算 token：中日韩字符按 1 token/字，其余按 4 字符/token。仅用于预算控制。"""
    if not text:
        return 0
    wide = sum(1 for ch in text if ord(ch) > 0x2E80)
    narrow = len(text) - wide
    return max(1, wide + (narrow + 3) // 4)


class LLMResponse(BaseModel):
    """Provider 返回：文本 + token 用量。"""

    text: str
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    model: str = "unknown"

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


class LLMProvider(ABC):
    """生成类模型的统一接口；Actor / Evaluator / Reflector 只依赖它。"""

    name: str = "provider"

    @abstractmethod
    def complete(
        self, messages: Sequence[ChatMessage], *, max_tokens: int = 800, temperature: float = 0.2
    ) -> LLMResponse:
        """同步补全。失败时抛出 :class:`ProviderError`。"""


class MockLLMProvider(LLMProvider):
    """离线占位 Provider：按脚本队列返回预设响应，队列耗尽后回落到 responder / 默认回复。"""

    name = "mock"

    def __init__(
        self,
        responses: Iterable[str | LLMResponse] | None = None,
        *,
        responder: Callable[[list[ChatMessage]], str] | None = None,
        default_response: str | None = None,
        model: str = "mock-llm",
    ) -> None:
        self._queue: deque[str | LLMResponse] = deque(responses or [])
        self._responder = responder
        self._default_response = default_response
        self._model = model
        self.calls: list[list[ChatMessage]] = []

    def complete(
        self, messages: Sequence[ChatMessage], *, max_tokens: int = 800, temperature: float = 0.2
    ) -> LLMResponse:
        history = list(messages)
        self.calls.append(history)
        if self._queue:
            item = self._queue.popleft()
            if isinstance(item, LLMResponse):
                return item
            return self._build(item, history)
        if self._responder is not None:
            return self._build(self._responder(history), history)
        if self._default_response is not None:
            return self._build(self._default_response, history)
        raise ProviderError("MockLLMProvider 响应脚本已耗尽，且未配置 responder / default_response")

    def _build(self, text: str, messages: list[ChatMessage]) -> LLMResponse:
        prompt_tokens = sum(estimate_tokens(message.content) for message in messages)
        return LLMResponse(
            text=text,
            prompt_tokens=prompt_tokens,
            completion_tokens=estimate_tokens(text),
            model=self._model,
        )


class OpenAICompatProvider(LLMProvider):
    """OpenAI 兼容 ``/chat/completions`` 客户端（仅用标准库 ``urllib``，可接任意兼容网关）。"""

    name = "openai_compat"

    def __init__(self, *, base_url: str, api_key: str, model: str, timeout_s: float = 30.0) -> None:
        if not api_key or not api_key.strip():
            raise ProviderError("OpenAICompatProvider 需要非空 api_key")
        if not model or not model.strip():
            raise ProviderError("OpenAICompatProvider 需要非空 model")
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key.strip()
        self._model = model.strip()
        self._timeout_s = timeout_s

    @property
    def model(self) -> str:
        return self._model

    def _build_request(
        self, messages: Sequence[ChatMessage], max_tokens: int, temperature: float
    ) -> Request:
        payload = {
            "model": self._model,
            "messages": [message.to_dict() for message in messages],
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        return Request(
            url=f"{self._base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self._api_key}",
            },
            method="POST",
        )

    def complete(
        self, messages: Sequence[ChatMessage], *, max_tokens: int = 800, temperature: float = 0.2
    ) -> LLMResponse:
        request = self._build_request(messages, max_tokens, temperature)
        try:
            with urlopen(request, timeout=self._timeout_s) as response:  # noqa: S310 - URL 来自受信配置
                body = response.read().decode("utf-8")
        except HTTPError as exc:
            raise ProviderError(f"LLM 网关返回 HTTP {exc.code}", details={"status": exc.code}) from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise ProviderError(f"LLM 网关请求失败: {exc}") from exc
        return self._parse_response(body, messages)

    def _parse_response(self, body: str, messages: Sequence[ChatMessage]) -> LLMResponse:
        try:
            data: Any = json.loads(body)
            text = data["choices"][0]["message"]["content"]
            if not isinstance(text, str):
                raise TypeError("message.content 不是字符串")
        except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError("LLM 网关响应格式非法：缺少 choices[0].message.content") from exc
        usage = data.get("usage") if isinstance(data, dict) else None
        usage = usage if isinstance(usage, dict) else {}
        prompt_tokens = usage.get("prompt_tokens")
        completion_tokens = usage.get("completion_tokens")
        return LLMResponse(
            text=text,
            prompt_tokens=int(prompt_tokens)
            if isinstance(prompt_tokens, int)
            else sum(estimate_tokens(m.content) for m in messages),
            completion_tokens=int(completion_tokens)
            if isinstance(completion_tokens, int)
            else estimate_tokens(text),
            model=str(data.get("model") or self._model),
        )
