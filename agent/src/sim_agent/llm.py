"""Client for an OpenAI-compatible `/v1/chat/completions` API with native tool calling."""

from typing import Any

import openai
from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionMessage

from .config import CHECK_TIMEOUT_S, LLM_TIMEOUT_S, Settings, display_url


class LLMError(Exception):
    """The LLM could not be reached or refused the request. A run stops on it; nothing retries."""


class LLMClient:
    def __init__(self, settings: Settings) -> None:
        self.model = settings.llm_model
        self.base_url = display_url(settings.llm_base_url)
        headers = {}
        if settings.llm_api_key_header and settings.llm_api_key:
            headers[settings.llm_api_key_header] = settings.llm_api_key
        self._client = AsyncOpenAI(
            base_url=settings.llm_base_url,
            # The SDK insists on a key and sends it as a bearer token. The real key, if any,
            # travels in the configured header instead, so this placeholder is all it sends.
            api_key="unused",
            default_headers=headers,
            max_retries=0,
            timeout=LLM_TIMEOUT_S,
        )

    async def chat(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None
    ) -> ChatCompletionMessage:
        """One completion. The reply may hold `tool_calls` instead of, or next to, content."""
        try:
            completion = await self._client.chat.completions.create(
                model=self.model,
                messages=messages,
                **({"tools": tools} if tools else {}),
            )
        except openai.APIError as err:
            raise self._error(err) from err
        if not completion.choices:
            raise LLMError(f"LLM at {self.base_url} returned no choices for model {self.model}")
        return completion.choices[0].message

    async def check(self) -> None:
        """Raise LLMError unless the server answers and offers the configured model."""
        try:
            page = await self._client.with_options(timeout=CHECK_TIMEOUT_S).models.list()
        except openai.APIError as err:
            raise self._error(err) from err
        offered = [model.id for model in page.data]
        if self.model not in offered:
            raise LLMError(
                f"LLM at {self.base_url} does not offer model {self.model!r}; "
                f"it offers {', '.join(offered) or 'none'}. Set AGENT_LLM_MODEL to one of them."
            )

    async def close(self) -> None:
        await self._client.close()

    def _error(self, err: openai.APIError) -> LLMError:
        where = f"LLM at {self.base_url}"
        if isinstance(err, openai.APITimeoutError):
            return LLMError(f"{where} did not answer in time")
        if isinstance(err, openai.APIConnectionError):
            cause = err.__cause__ or err
            return LLMError(f"{where} is unreachable: {cause}")
        if isinstance(err, openai.AuthenticationError | openai.PermissionDeniedError):
            return LLMError(
                f"{where} refused the request ({err.status_code}). "
                "Check AGENT_LLM_API_KEY_HEADER and AGENT_LLM_API_KEY."
            )
        if isinstance(err, openai.NotFoundError):
            return LLMError(
                f"{where} answered 404 for model {self.model!r}: {_detail(err)}. "
                "Check AGENT_LLM_MODEL, and that AGENT_LLM_BASE_URL ends in /v1."
            )
        if isinstance(err, openai.APIStatusError):
            return LLMError(f"{where} answered {err.status_code}: {_detail(err)}")
        return LLMError(f"{where} failed: {err.message}")


def _detail(err: openai.APIError) -> str:
    """The server's own message, without the SDK's "Error code: n -" prefix."""
    body = err.body
    if isinstance(body, dict):
        inner = body.get("error", body)
        message = inner.get("message") if isinstance(inner, dict) else inner
        if message:
            return str(message)
    return err.message
