from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol
import json
import logging
import time

import httpx

from app.api.errors import AppError
from app.config import Settings

logger = logging.getLogger(__name__)

# 免费/冷启动网关常见瞬时失败：524 Origin Timeout、502/503/429 等
_RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504, 520, 522, 524}


@dataclass
class LLMToolCall:
    id: str
    name: str
    arguments: str


@dataclass
class LLMCompletion:
    content: str | None = None
    tool_calls: list[LLMToolCall] = field(default_factory=list)


class LLMClient(Protocol):
    def complete(self, system: str, user: str | list[dict[str, Any]]) -> str: ...

    def complete_messages(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.7,
    ) -> str: ...

    def complete_with_tools(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]],
        temperature: float = 0.0,
    ) -> LLMCompletion: ...


class _ProviderResponseError(Exception):
    """OpenAI 兼容接口 HTTP 200，但 body 是 error、没有 choices。"""

    def __init__(self, message: str, code: int | None = None):
        self.provider_code = code
        super().__init__(message)


def _as_int_code(value: object) -> int | None:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _walk_text(obj: object, acc: list[str], depth: int = 0) -> None:
    if depth > 8 or obj is None:
        return
    if isinstance(obj, str):
        if obj.strip():
            acc.append(obj)
        return
    if isinstance(obj, (int, float, bool)):
        return
    if isinstance(obj, dict):
        # 网关有时直接把 JSON 对象放进 content，而不是字符串
        keys = set(obj.keys())
        if keys & {"todos", "attendees", "risk_level", "people", "remark"} or (
            "type" in obj and "content" in obj and "text" not in obj
        ):
            acc.append(json.dumps(obj, ensure_ascii=False))
            return
        for key in (
            "text",
            "content",
            "output_text",
            "reasoning",
            "reasoning_content",
            "reasoning_details",
            "arguments",
            "thought",
        ):
            if key in obj:
                _walk_text(obj[key], acc, depth + 1)
        if "tool_calls" in obj:
            _walk_text(obj["tool_calls"], acc, depth + 1)
        if "function" in obj:
            _walk_text(obj["function"], acc, depth + 1)
        return
    if isinstance(obj, list):
        for item in obj:
            _walk_text(item, acc, depth + 1)


def _stringify_chat_content(content: object) -> str:
    """兼容 OpenAI 字符串，以及 OpenRouter/Claude 的 content 数组/对象。"""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    acc: list[str] = []
    _walk_text(content, acc)
    return "\n".join(acc)


def _extract_chat_content(payload: object) -> str:
    if not isinstance(payload, dict):
        raise ValueError("模型返回不是 JSON 对象")
    err = payload.get("error")
    if err:
        if isinstance(err, dict):
            msg = str(err.get("message") or err.get("msg") or err).strip()
            code = _as_int_code(err.get("code") or err.get("status"))
        else:
            msg = str(err).strip()
            code = None
        raise _ProviderResponseError(msg or "模型服务返回错误", code)
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ValueError("模型返回缺少 choices（免费模型常无可用渠道，请换模型后重试）")
    first = choices[0] if isinstance(choices[0], dict) else None
    if not isinstance(first, dict):
        raise ValueError("模型返回缺少 message")
    message = first.get("message") if isinstance(first.get("message"), dict) else {}
    if not isinstance(message, dict):
        message = {}
    # 优先取正式 content；只有 content 为空时才回退到 reasoning，
    # 避免推理模型的英文思考过程污染最终正文。
    content_acc: list[str] = []
    _walk_text(message.get("content"), content_acc)
    _walk_text(first.get("text"), content_acc)
    joined = "\n".join(part for part in content_acc if part).strip()
    if not joined:
        reason_acc: list[str] = []
        _walk_text(message.get("reasoning"), reason_acc)
        _walk_text(message.get("reasoning_content"), reason_acc)
        _walk_text(message.get("reasoning_details"), reason_acc)
        _walk_text(message.get("tool_calls"), reason_acc)
        joined = "\n".join(part for part in reason_acc if part).strip()
    if not joined:
        logger.error(
            "LLM empty content: model_payload_keys=%s message_keys=%s content_type=%s",
            list(payload.keys()),
            list(message.keys()),
            type(message.get("content")).__name__,
        )
        raise ValueError("模型没有返回可解析正文（常见于推理模型把 token 用尽）")
    return joined


def _parse_tools_completion(payload: object) -> LLMCompletion:
    if not isinstance(payload, dict):
        raise ValueError("模型返回不是 JSON 对象")
    err = payload.get("error")
    if err:
        if isinstance(err, dict):
            msg = str(err.get("message") or err.get("msg") or err).strip()
            code = _as_int_code(err.get("code") or err.get("status"))
        else:
            msg = str(err).strip()
            code = None
        raise _ProviderResponseError(msg or "模型服务返回错误", code)

    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        logger.error(
            "LLM tools empty choices: payload_keys=%s",
            list(payload.keys()),
        )
        raise ValueError(
            "模型未返回 choices（当前模型可能不支持 function calling，请更换 GPT-4o / Claude 3.5 等支持工具的模型）"
        )

    first = choices[0] if isinstance(choices[0], dict) else {}
    message = first.get("message") if isinstance(first.get("message"), dict) else {}
    content = _stringify_chat_content(message.get("content"))
    tool_calls_raw = message.get("tool_calls") or first.get("tool_calls") or []
    tool_calls: list[LLMToolCall] = []
    for item in tool_calls_raw:
        if not isinstance(item, dict):
            continue
        fn = item.get("function") if isinstance(item.get("function"), dict) else {}
        tool_calls.append(
            LLMToolCall(
                id=str(item.get("id") or ""),
                name=str(fn.get("name") or ""),
                arguments=str(fn.get("arguments") or "{}"),
            )
        )
    return LLMCompletion(content=content or None, tool_calls=tool_calls)


def _is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, (httpx.TimeoutException, httpx.ConnectError, httpx.RemoteProtocolError)):
        return True
    if isinstance(exc, httpx.HTTPStatusError) and exc.response is not None:
        return exc.response.status_code in _RETRYABLE_STATUS
    if isinstance(exc, _ProviderResponseError) and exc.provider_code in _RETRYABLE_STATUS:
        return True
    return False


def _friendly_llm_message(exc: BaseException) -> str:
    if isinstance(exc, _ProviderResponseError):
        text = str(exc).strip()
        if exc.provider_code == 429:
            return f"模型服务请求过于频繁（429）：{text}"
        if exc.provider_code:
            return f"模型服务返回错误（{exc.provider_code}）：{text}"
        return f"模型服务返回错误：{text}"
    if isinstance(exc, httpx.TimeoutException):
        return "调用模型超时，请稍后重试"
    if isinstance(exc, (httpx.ConnectError, httpx.RemoteProtocolError)):
        return "无法连接模型服务，请检查 Base URL 或网络"
    if isinstance(exc, httpx.HTTPStatusError) and exc.response is not None:
        code = exc.response.status_code
        if code == 401:
            return "模型没通过验证（401）。请到 51PM「我的工作台」→「51PM Agent配置」检查 API Key 和默认模型；还没添加就点「+ 新增 API Key」。"
        if code == 403:
            return "模型服务禁止访问（403），请检查 Key 权限或余额"
        if code == 404:
            return "模型不存在（404），请检查默认模型名称"
        if code == 429:
            return "模型服务请求过于频繁（429），请稍后再试或更换模型"
        if code in (408, 500, 502, 503, 504, 520, 522, 524):
            return f"模型服务暂时不可用（{code}），请稍后重试"
        return f"模型服务返回错误（HTTP {code}）"
    if isinstance(exc, (KeyError, IndexError, ValueError, TypeError)):
        return "模型返回格式异常（免费模型常无可用渠道），请更换模型后重试"
    return "模型调用失败，请稍后重试"


def _build_user_content(user: str | list[dict[str, Any]]) -> str | list[dict[str, Any]]:
    if isinstance(user, str):
        return user
    if not isinstance(user, list) or not user:
        raise TypeError("LLM user content must be a string or a non-empty content array")
    return user


class HttpLLMClient:
    def __init__(
        self,
        settings: Settings,
        *,
        base_url: str,
        api_key: str,
        model: str,
        timeout: float | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout if timeout is not None else settings.llm_timeout_seconds
        self.retry_times = max(0, int(settings.llm_retry_times))
        self.retry_backoff_seconds = float(settings.llm_retry_backoff_seconds)

    def complete(self, system: str, user: str | list[dict[str, Any]]) -> str:
        attempts = self.retry_times + 1
        last_exc: BaseException | None = None
        for attempt in range(1, attempts + 1):
            try:
                user_content = _build_user_content(user)
                body: dict[str, Any] = {
                    "model": self.model,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": user_content},
                    ],
                    "temperature": 0,
                    "max_tokens": 8192,
                }
                response = httpx.post(
                    f"{self.base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json=body,
                    timeout=self.timeout,
                )
                response.raise_for_status()
                return _extract_chat_content(response.json())
            except (httpx.HTTPError, _ProviderResponseError, KeyError, IndexError, TypeError, ValueError) as exc:
                last_exc = exc
                if attempt < attempts and _is_retryable(exc):
                    logger.warning(
                        "LLM request retryable failure (attempt %s/%s): base_url=%s model=%s cause=%s: %s",
                        attempt,
                        attempts,
                        self.base_url,
                        self.model,
                        type(exc).__name__,
                        exc,
                    )
                    time.sleep(self.retry_backoff_seconds)
                    continue
                logger.error(
                    "LLM request failed: base_url=%s model=%s cause=%s: %s",
                    self.base_url,
                    self.model,
                    type(exc).__name__,
                    exc,
                )
                raise AppError(
                    code="llm_error",
                    message=_friendly_llm_message(exc),
                    status_code=502,
                ) from exc
        raise AppError(
            code="llm_error",
            message=_friendly_llm_message(last_exc) if last_exc else "模型调用失败，请稍后重试",
            status_code=502,
        ) from last_exc

    def complete_messages(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.7,
    ) -> str:
        attempts = self.retry_times + 1
        last_exc: BaseException | None = None
        for attempt in range(1, attempts + 1):
            try:
                body: dict[str, Any] = {
                    "model": self.model,
                    "messages": messages,
                    "temperature": temperature,
                    "max_tokens": 8192,
                }
                response = httpx.post(
                    f"{self.base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json=body,
                    timeout=self.timeout,
                )
                response.raise_for_status()
                return _extract_chat_content(response.json())
            except (httpx.HTTPError, _ProviderResponseError, KeyError, IndexError, TypeError, ValueError) as exc:
                last_exc = exc
                if attempt < attempts and _is_retryable(exc):
                    logger.warning(
                        "LLM request retryable failure (attempt %s/%s): base_url=%s model=%s cause=%s: %s",
                        attempt,
                        attempts,
                        self.base_url,
                        self.model,
                        type(exc).__name__,
                        exc,
                    )
                    time.sleep(self.retry_backoff_seconds)
                    continue
                logger.error(
                    "LLM request failed: base_url=%s model=%s cause=%s: %s",
                    self.base_url,
                    self.model,
                    type(exc).__name__,
                    exc,
                )
                raise AppError(
                    code="llm_error",
                    message=_friendly_llm_message(exc),
                    status_code=502,
                ) from exc
        raise AppError(
            code="llm_error",
            message=_friendly_llm_message(last_exc) if last_exc else "模型调用失败，请稍后重试",
            status_code=502,
        ) from last_exc

    def complete_with_tools(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]],
        temperature: float = 0.0,
    ) -> LLMCompletion:
        attempts = self.retry_times + 1
        last_exc: BaseException | None = None
        for attempt in range(1, attempts + 1):
            try:
                body: dict[str, Any] = {
                    "model": self.model,
                    "messages": messages,
                    "tools": tools,
                    "tool_choice": "auto",
                    "temperature": temperature,
                    "max_tokens": 8192,
                }
                response = httpx.post(
                    f"{self.base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json=body,
                    timeout=self.timeout,
                )
                if response.status_code >= 400:
                    detail = response.text[:500]
                    logger.error(
                        "LLM tools request failed: status=%s model=%s body=%s",
                        response.status_code,
                        self.model,
                        detail,
                    )
                    raise httpx.HTTPStatusError(
                        f"{response.status_code} {detail}",
                        request=response.request,
                        response=response,
                    )
                response.raise_for_status()
                payload = response.json()
                return _parse_tools_completion(payload)
            except AppError:
                raise
            except (httpx.HTTPError, _ProviderResponseError, KeyError, IndexError, TypeError, ValueError) as exc:
                last_exc = exc
                if attempt < attempts and _is_retryable(exc):
                    logger.warning(
                        "LLM tools request retryable failure (attempt %s/%s): model=%s cause=%s: %s",
                        attempt,
                        attempts,
                        self.model,
                        type(exc).__name__,
                        exc,
                    )
                    time.sleep(self.retry_backoff_seconds)
                    continue
                logger.error(
                    "LLM tools request failed: model=%s cause=%s: %s",
                    self.model,
                    type(exc).__name__,
                    exc,
                )
                raise AppError(
                    code="llm_error",
                    message=_friendly_llm_message(exc),
                    status_code=502,
                ) from exc
        raise AppError(
            code="llm_error",
            message=_friendly_llm_message(last_exc) if last_exc else "模型调用失败，请稍后重试",
            status_code=502,
        ) from last_exc


class FakeLLMClient:
    def __init__(
        self,
        scripted: str
        | Callable[[str, str | list[dict[str, Any]]], str]
        | Callable[..., str],
    ):
        self.scripted = scripted

    def complete(self, system: str, user: str | list[dict[str, Any]]) -> str:
        if callable(self.scripted):
            return self.scripted(system, user)
        return self.scripted

    def complete_messages(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.7,
    ) -> str:
        if callable(self.scripted):
            return self.scripted(messages, temperature=temperature)
        return self.scripted

    def complete_with_tools(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]],
        temperature: float = 0.0,
    ) -> LLMCompletion:
        if callable(self.scripted):
            out = self.scripted(messages, tools=tools, temperature=temperature)
            if isinstance(out, LLMCompletion):
                return out
            return LLMCompletion(content=str(out))
        return LLMCompletion(content=self.scripted)
