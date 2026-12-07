"""Gateway to the language model: one typed call, whichever provider serves it."""

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, Literal, Self, TypedDict

import httpx
from pydantic import BaseModel, ValidationError

from ews.core.settings import Settings

logger = logging.getLogger(__name__)

Provider = Literal["lm_studio", "groq"]


@dataclass(frozen=True)
class ProviderDefaults:
    """What a provider uses when the matching setting is unset."""

    base_url: str
    model: str | None
    # A local server runs one generation at a time; a cloud API takes several
    max_concurrency: int
    # response_format used once JSON-schema output has been rejected
    json_mode: dict[str, str] | None


PROVIDER_DEFAULTS: dict[Provider, ProviderDefaults] = {
    "lm_studio": ProviderDefaults(
        base_url="http://localhost:1234/v1",
        model=None,
        max_concurrency=1,
        json_mode=None,
    ),
    "groq": ProviderDefaults(
        base_url="https://api.groq.com/openai/v1",
        model="openai/gpt-oss-120b",
        max_concurrency=2,
        json_mode={"type": "json_object"},
    ),
}

# Groq's code for output that did not match a best-effort JSON schema
SCHEMA_MISMATCH_CODE = "json_validate_failed"
# Floor on the wait after a 429, so a zero or missing Retry-After cannot spin
MIN_RETRY_WAIT_SECONDS = 1.0


class LLMError(Exception):
    """The model could not be reached or answered with something unusable."""

    def __init__(self, provider: str, message: str) -> None:
        super().__init__(f"{provider}: {message}")
        self.provider = provider


class LLMRateLimitError(LLMError):
    """The provider's rate limit could not be waited out within the timeout."""


class LLMOutputError(LLMError):
    """The model's output did not match the requested type, even after a repair."""


class LLMResponseError(LLMError):
    """The provider answered with something that is not a chat completion."""


CallOutcome = Literal["ok", "invalid_output", "timeout", "unavailable"]


class Message(TypedDict):
    """One chat message."""

    role: Literal["system", "user", "assistant"]
    content: str


class LLMCall(BaseModel):
    """What served one call, so a result can be reproduced and compared."""

    provider: Provider
    model: str
    prompt_version: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int
    # Requests the provider answered, counting rate-limit retries and the repair
    requests: int


# Told of every call, however it ended
OnCall = Callable[[LLMCall, CallOutcome], Awaitable[None]]


@dataclass(frozen=True)
class Completion[T: BaseModel]:
    """A validated result and the record of the call that produced it."""

    output: T
    call: LLMCall


@dataclass(frozen=True)
class ToolCall:
    """One tool the model asked to run."""

    id: str
    name: str
    # None when the model's arguments were not a JSON object
    arguments: dict[str, Any] | None


@dataclass(frozen=True)
class ToolTurn:
    """The model's reply in a tool-calling conversation."""

    # The assistant message, to append to the conversation as it stands
    message: dict[str, Any]
    tool_calls: list[ToolCall]
    call: LLMCall


class ModelAvailability(BaseModel):
    """Whether the configured model can serve a call right now."""

    available: bool
    message: str


@dataclass
class _Usage:
    """Running totals across the requests of one call."""

    model: str | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    requests: int = 0
    started: float = field(default_factory=time.monotonic)


class LLMGateway:
    """Calls an OpenAI-compatible chat-completions endpoint for typed results."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        *,
        provider: Provider,
        base_url: str,
        model: str | None,
        api_key: str | None,
        temperature: float,
        timeout_seconds: float,
        max_concurrency: int,
        json_mode: dict[str, str] | None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        fallback: "LLMGateway | None" = None,
    ) -> None:
        self._http = http
        self._provider: Provider = provider
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._api_key = api_key
        self._temperature = temperature
        self._timeout_seconds = timeout_seconds
        self._slots = asyncio.Semaphore(max_concurrency)
        self._json_mode = json_mode
        self._sleep = sleep
        # Cleared for good the first time the provider rejects a JSON schema
        self._schema_supported = True
        self._fallback = fallback
        # Chosen by each availability check: this gateway, or its fallback
        self._serving: LLMGateway = self

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        http: httpx.AsyncClient,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> Self:
        """Build the gateway for the configured provider."""
        defaults = PROVIDER_DEFAULTS[settings.llm_provider]
        key = settings.llm_api_key.get_secret_value() if settings.llm_api_key else ""
        backup_key = (
            settings.llm_fallback_api_key.get_secret_value()
            if settings.llm_fallback_api_key
            else ""
        )
        fallback = None
        if backup_key and settings.llm_provider != "groq":
            groq = PROVIDER_DEFAULTS["groq"]
            fallback = cls(
                http,
                provider="groq",
                base_url=groq.base_url,
                model=groq.model,
                api_key=backup_key,
                temperature=settings.llm_temperature,
                timeout_seconds=settings.llm_timeout_seconds,
                max_concurrency=groq.max_concurrency,
                json_mode=groq.json_mode,
                sleep=sleep,
            )
        return cls(
            http,
            provider=settings.llm_provider,
            base_url=settings.llm_base_url or defaults.base_url,
            model=settings.llm_model or defaults.model,
            api_key=key or None,
            temperature=settings.llm_temperature,
            timeout_seconds=settings.llm_timeout_seconds,
            max_concurrency=settings.llm_max_concurrency or defaults.max_concurrency,
            json_mode=defaults.json_mode,
            sleep=sleep,
            fallback=fallback,
        )

    async def complete[T: BaseModel](
        self,
        messages: Sequence[Message],
        output_type: type[T],
        *,
        prompt_version: str,
        on_call: OnCall | None = None,
    ) -> Completion[T]:
        """Ask the model for an object of the given type.

        Args:
            messages: The conversation to send
            output_type: Model the reply must validate against
            prompt_version: Version of the prompt in use, kept on the call record
            on_call: Told of the call and how it ended, failures included

        Returns:
            The validated object and the record of what served it

        Raises:
            LLMOutputError: If the reply is still invalid after one repair
            LLMRateLimitError: If a rate limit outlasts the timeout
            LLMError: On a network failure, an error status or a bad response
        """
        if self._serving is not self:
            return await self._serving.complete(
                messages, output_type, prompt_version=prompt_version, on_call=on_call
            )
        async with self._recorded(prompt_version, on_call) as usage:
            conversation = list(messages)
            problems = ""

            # The request itself, then one repair
            for _ in range(2):
                reply = await self._generate(conversation, output_type, usage)
                try:
                    output = output_type.model_validate_json(_json_object(reply))
                except ValidationError as error:
                    problems = json.dumps(
                        error.errors(include_url=False, include_input=False),
                        default=str,
                    )
                    conversation += [
                        {"role": "assistant", "content": reply},
                        {
                            "role": "user",
                            "content": "That reply was not valid: "
                            f"{problems}. Reply again with only the corrected "
                            "JSON object.",
                        },
                    ]
                    continue

                call = self._call(usage, prompt_version)
                return Completion(output=output, call=call)

            raise LLMOutputError(
                self._provider,
                f"output did not match {output_type.__name__} "
                f"after one repair: {problems}",
            )

    async def call_tools(
        self,
        messages: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]],
        *,
        prompt_version: str,
        on_call: OnCall | None = None,
    ) -> ToolTurn:
        """Send a tool-calling conversation and return the model's next turn.

        Structured output is not requested here: providers do not combine it
        with tools, so a caller that wants a typed result offers a tool whose
        arguments are that result.

        Args:
            messages: The conversation so far, in chat-completions form
            tools: Tool definitions, in chat-completions form
            prompt_version: Version of the prompt in use, kept on the call record
            on_call: Told of the call and how it ended, failures included

        Returns:
            The assistant message and the tool calls it contains, if any

        Raises:
            LLMRateLimitError: If a rate limit outlasts the timeout
            LLMError: On a network failure, an error status or a bad response
        """
        if self._serving is not self:
            return await self._serving.call_tools(
                messages, tools, prompt_version=prompt_version, on_call=on_call
            )
        async with self._recorded(prompt_version, on_call) as usage:
            response = await self._post(messages, None, usage, tools)
            message = self._message(response, usage)
            try:
                tool_calls = [
                    _tool_call(call) for call in message.get("tool_calls") or []
                ]
            except (KeyError, TypeError, AttributeError) as error:
                raise LLMResponseError(self._provider, "unusable tool call") from error
            # Only what the conversation needs: providers add fields of their own,
            # such as reasoning, that they do not all accept back
            assistant: dict[str, Any] = {
                "role": "assistant",
                "content": message.get("content") or "",
            }
            if message.get("tool_calls"):
                assistant["tool_calls"] = message["tool_calls"]
            return ToolTurn(
                message=assistant,
                tool_calls=tool_calls,
                call=self._call(usage, prompt_version),
            )

    async def availability(self, timeout_seconds: float) -> ModelAvailability:
        """Report whether a model can serve calls, and pick which; never raises.

        When the configured model is unavailable and a fallback is, later calls
        go to the fallback until the next check.
        """
        own = await self._own_availability(timeout_seconds)
        self._serving = self
        if own.available or self._fallback is None:
            return own
        backup = await self._fallback.availability(timeout_seconds)
        if not backup.available:
            return ModelAvailability(
                available=False, message=f"{own.message}; {backup.message}"
            )
        logger.warning("%s; falling back to %s", own.message, backup.message)
        self._serving = self._fallback
        return ModelAvailability(
            available=True, message=f"{backup.message} (fallback; {own.message})"
        )

    async def _own_availability(self, timeout_seconds: float) -> ModelAvailability:
        try:
            async with asyncio.timeout(timeout_seconds):
                return await self._availability()
        except TimeoutError:
            return self._unavailable("timed out")
        except httpx.HTTPError:
            return self._unavailable("unreachable")
        except (ValueError, KeyError, TypeError, AttributeError):
            return self._unavailable("unusable response")

    async def _availability(self) -> ModelAvailability:
        if self._provider == "lm_studio":
            # The OpenAI-compatible listing includes models that are only
            # downloaded; LM Studio's own API says which are loaded
            url = str(httpx.URL(self._base_url).copy_with(path="/api/v0/models"))
        else:
            url = f"{self._base_url}/models"
        response = await self._http.get(url, headers=self._headers())
        if response.status_code != httpx.codes.OK:
            return self._unavailable(f"HTTP {response.status_code}")

        models = response.json()["data"]
        if self._provider == "lm_studio":
            ready = "loaded"
            ids = [
                model["id"]
                for model in models
                if model.get("state") == "loaded" and model.get("type") != "embeddings"
            ]
        else:
            ready = "available"
            ids = [model["id"] for model in models]

        wanted = self._model or (ids[0] if ids else None)
        if wanted is None:
            return self._unavailable(f"no model is {ready}")
        if wanted not in ids:
            return self._unavailable(f"{wanted} is not {ready}")
        return ModelAvailability(
            available=True, message=f"{self._provider}: {wanted} is {ready}"
        )

    def _unavailable(self, reason: str) -> ModelAvailability:
        return ModelAvailability(available=False, message=f"{self._provider}: {reason}")

    async def _generate(
        self, conversation: list[Message], output_type: type[BaseModel], usage: _Usage
    ) -> str:
        """Return the model's reply text for the conversation."""
        schema = output_type.model_json_schema()
        if self._schema_supported:
            response = await self._post(
                conversation,
                {
                    "type": "json_schema",
                    "json_schema": {"name": output_type.__name__, "schema": schema},
                },
                usage,
            )
            if response.status_code != httpx.codes.BAD_REQUEST:
                return self._reply(response, usage)
            error = _error_body(response)
            if error.get("code") == SCHEMA_MISMATCH_CODE:
                # The model failed, not the format: hand it back for the repair
                return str(error.get("failed_generation") or "")
            logger.warning(
                "%s rejected a JSON-schema response format (%s); using JSON mode",
                self._provider,
                self._redact(str(error.get("message") or response.text[:200])),
            )
            self._schema_supported = False

        instruction: Message = {
            "role": "system",
            "content": "Reply with a single JSON object and nothing else. "
            f"It must match this JSON Schema: {json.dumps(schema)}",
        }
        response = await self._post(
            [instruction, *conversation], self._json_mode, usage
        )
        return self._reply(response, usage)

    async def _post(
        self,
        conversation: Sequence[Mapping[str, Any]],
        response_format: dict[str, Any] | None,
        usage: _Usage,
        tools: Sequence[Mapping[str, Any]] | None = None,
    ) -> httpx.Response:
        """Send one request, waiting out rate limits within the timeout."""
        body: dict[str, Any] = {
            "messages": conversation,
            "temperature": self._temperature,
        }
        if self._model:
            body["model"] = self._model
        if response_format:
            body["response_format"] = response_format
        if tools:
            body["tools"] = tools

        waited = 0.0
        async with self._slots:
            while True:
                try:
                    response = await self._http.post(
                        f"{self._base_url}/chat/completions",
                        json=body,
                        headers=self._headers(),
                        timeout=self._timeout_seconds,
                    )
                except httpx.HTTPError as error:
                    raise LLMError(
                        self._provider, f"request failed: {self._redact(str(error))}"
                    ) from error
                usage.requests += 1
                if response.status_code != httpx.codes.TOO_MANY_REQUESTS:
                    return response

                wait = max(_retry_after(response), MIN_RETRY_WAIT_SECONDS)
                if waited + wait > self._timeout_seconds:
                    raise LLMRateLimitError(
                        self._provider,
                        f"rate limited; retrying after {wait:g}s would exceed the "
                        f"{self._timeout_seconds:g}s timeout",
                    )
                logger.warning(
                    "%s rate limit reached; retrying in %gs", self._provider, wait
                )
                await self._sleep(wait)
                waited += wait

    def _reply(self, response: httpx.Response, usage: _Usage) -> str:
        """Read the reply text and add the request's token counts to the totals."""
        return str(self._message(response, usage).get("content") or "")

    def _message(self, response: httpx.Response, usage: _Usage) -> dict[str, Any]:
        """Read the assistant message and add the request's tokens to the totals."""
        if response.status_code != httpx.codes.OK:
            reason = _error_body(response).get("message") or response.text[:200]
            raise LLMError(
                self._provider,
                f"HTTP {response.status_code}: {self._redact(str(reason))}",
            )
        try:
            body = response.json()
            message = body["choices"][0]["message"]
            if not isinstance(message, dict):
                raise TypeError("message is not an object")
            tokens = body.get("usage") or {}
            usage.prompt_tokens += int(tokens.get("prompt_tokens") or 0)
            usage.completion_tokens += int(tokens.get("completion_tokens") or 0)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
            raise LLMResponseError(self._provider, "unusable response") from error
        usage.model = body.get("model") or usage.model
        return message

    @asynccontextmanager
    async def _recorded(
        self, prompt_version: str, on_call: OnCall | None
    ) -> AsyncIterator[_Usage]:
        """Log one call and report it, however it ends."""
        usage = _Usage()
        outcome: CallOutcome = "unavailable"
        try:
            yield usage
            outcome = "ok"
        except (LLMOutputError, LLMResponseError):
            outcome = "invalid_output"
            raise
        except LLMError as error:
            if isinstance(error.__cause__, httpx.TimeoutException):
                outcome = "timeout"
            raise
        except asyncio.CancelledError:
            # A caller's time budget ran out while the model was working
            outcome = "timeout"
            raise
        finally:
            call = self._call(usage, prompt_version)
            logger.info("LLM call %s: %s", outcome, call.model_dump_json())
            if on_call:
                await on_call(call, outcome)

    def _call(self, usage: _Usage, prompt_version: str) -> LLMCall:
        """The record of a call as it stands."""
        return LLMCall(
            provider=self._provider,
            model=usage.model or self._model or "unknown",
            prompt_version=prompt_version,
            prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens,
            latency_ms=round((time.monotonic() - usage.started) * 1000),
            requests=usage.requests,
        )

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}

    def _redact(self, text: str) -> str:
        """Remove the API key from text bound for a log or an error."""
        return text.replace(self._api_key, "[redacted]") if self._api_key else text


def _tool_call(raw: Mapping[str, Any]) -> ToolCall:
    """Read one tool call from an assistant message."""
    function = raw["function"]
    try:
        arguments = json.loads(function.get("arguments") or "{}")
    except ValueError:
        arguments = None
    return ToolCall(
        id=str(raw["id"]),
        name=str(function["name"]),
        arguments=arguments if isinstance(arguments, dict) else None,
    )


def _error_body(response: httpx.Response) -> dict[str, Any]:
    """The provider's error object, or an empty one when it sent none."""
    try:
        error = response.json()["error"]
    except (ValueError, KeyError, TypeError):
        return {}
    return error if isinstance(error, dict) else {}


def _retry_after(response: httpx.Response) -> float:
    """Seconds the provider asked for; zero when it did not say."""
    try:
        return float(response.headers.get("retry-after", 0))
    except ValueError:
        return 0.0


def _json_object(reply: str) -> str:
    """Cut a reply down to its JSON object, dropping fences or prose around it."""
    start, end = reply.find("{"), reply.rfind("}")
    return reply[start : end + 1] if 0 <= start < end else reply
