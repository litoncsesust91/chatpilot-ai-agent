import json
import random
import time
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.config import settings


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, str]


@dataclass(frozen=True)
class Completion:
    content: str | None
    tool_calls: list[ToolCall]
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


class AIProviderError(Exception):
    def __init__(self, code: str, retryable: bool = False) -> None:
        self.code = code
        self.retryable = retryable
        super().__init__(code)


class LLMProvider(Protocol):
    model: str

    def complete(
        self, messages: list[dict[str, object]], tools: list[dict[str, object]]
    ) -> Completion: ...


class OpenAICompatibleProvider:
    def __init__(self) -> None:
        self.model = settings.ai_model
        self.timeout_seconds = float(settings.ai_timeout_seconds)

    def complete(
        self, messages: list[dict[str, object]], tools: list[dict[str, object]]
    ) -> Completion:
        if settings.openai_api_key is None:
            raise AIProviderError("provider_not_configured")
        headers = {
            "Authorization": f"Bearer {settings.openai_api_key.get_secret_value()}",
            "Content-Type": "application/json",
        }
        body = {
            "model": self.model,
            "messages": messages,
            "tools": tools,
            "tool_choice": "auto",
            "temperature": 0.2,
        }
        try:
            response = httpx.post(
                f"{settings.openai_base_url.rstrip('/')}/chat/completions",
                headers=headers,
                json=body,
                timeout=self.timeout_seconds,
            )
        except httpx.TimeoutException as error:
            raise AIProviderError("provider_timeout", retryable=True) from error
        except httpx.TransportError as error:
            raise AIProviderError("provider_unavailable", retryable=True) from error
        if response.status_code == 429 or response.status_code >= 500:
            raise AIProviderError("provider_temporary_failure", retryable=True)
        if response.is_error:
            raise AIProviderError("provider_rejected_request")
        try:
            payload = response.json()
            choice = payload["choices"][0]["message"]
            usage = payload.get("usage", {})
            raw_tools = choice.get("tool_calls") or []
            calls = [
                ToolCall(
                    id=str(item["id"]),
                    name=str(item["function"]["name"]),
                    arguments=_parse_tool_arguments(item["function"].get("arguments", "{}")),
                )
                for item in raw_tools
            ]
            return Completion(
                content=choice.get("content"),
                tool_calls=calls,
                prompt_tokens=_optional_int(usage.get("prompt_tokens")),
                completion_tokens=_optional_int(usage.get("completion_tokens")),
            )
        except (KeyError, IndexError, TypeError, ValueError) as error:
            raise AIProviderError("provider_malformed_response") from error


class FakeLLM:
    """Scriptable, deterministic provider for demos and tests; it never accesses the network."""

    model = "fake-scripted"

    def __init__(self, completions: list[Completion] | None = None) -> None:
        self.completions = list(completions or [])
        self.calls: list[tuple[list[dict[str, object]], list[dict[str, object]]]] = []

    def complete(
        self, messages: list[dict[str, object]], tools: list[dict[str, object]]
    ) -> Completion:
        self.calls.append((messages, tools))
        if self.completions:
            return self.completions.pop(0)
        if len(self.calls) == 1:
            customer_text = next(
                (
                    str(item.get("content", ""))
                    for item in reversed(messages)
                    if item.get("role") == "user"
                ),
                "",
            )
            return Completion(
                content=None,
                tool_calls=[
                    ToolCall(
                        id="fake-search", name="search_faq", arguments={"query": customer_text}
                    )
                ],
            )
        tool_result = next(
            (
                str(item.get("content", ""))
                for item in reversed(messages)
                if item.get("role") == "tool"
            ),
            "[]",
        )
        try:
            found = json.loads(tool_result)
        except json.JSONDecodeError:
            found = []
        if not found:
            return Completion(
                content=None,
                tool_calls=[
                    ToolCall(
                        id="fake-escalate",
                        name="escalate",
                        arguments={"reason": "No matching support information was found."},
                    )
                ],
            )
        faq = found[0]
        return Completion(
            content=json.dumps({"reply": faq["answer"], "citations": [faq["id"]]}), tool_calls=[]
        )


def retry_transient(
    provider: LLMProvider,
    messages: list[dict[str, object]],
    tools: list[dict[str, object]],
    deadline: float | None = None,
) -> Completion:
    for attempt in range(2):
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AIProviderError("agent_timeout")
            if isinstance(provider, OpenAICompatibleProvider):
                provider.timeout_seconds = min(float(settings.ai_timeout_seconds), remaining)
        try:
            return provider.complete(messages, tools)
        except AIProviderError as error:
            if not error.retryable or attempt == 1:
                raise
            delay = 0.1 + random.uniform(0.0, 0.1)
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise AIProviderError("agent_timeout") from error
                delay = min(delay, remaining)
            time.sleep(delay)
    raise AIProviderError("provider_unavailable")


def _parse_tool_arguments(value: str | dict[str, object]) -> dict[str, str]:
    parsed = json.loads(value) if isinstance(value, str) else value
    if not isinstance(parsed, dict) or any(not isinstance(item, str) for item in parsed.values()):
        raise ValueError("Tool arguments must be an object of strings")
    return {str(key): str(item) for key, item in parsed.items()}


def _optional_int(value: object) -> int | None:
    return value if isinstance(value, int) and value >= 0 else None
