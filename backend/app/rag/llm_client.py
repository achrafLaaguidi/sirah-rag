"""Small OpenAI-compatible remote chat-completions client."""

from __future__ import annotations

from dataclasses import dataclass
import errno
import logging
from http.client import HTTPException
import json
import math
import os
import socket
import time
from typing import Any, Mapping, Sequence
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


logger = logging.getLogger(__name__)


class LLMClientError(RuntimeError):
    """A safe, credential-free error from the remote LLM client."""


class LLMClientTimeoutError(LLMClientError):
    """The remote LLM did not respond within its configured timeout."""


@dataclass(frozen=True)
class RemoteLLMConfig:
    api_url: str
    api_key: str
    model: str
    timeout: float = 180.0
    max_tokens: int = 1024
    temperature: float = 0.2
    max_retries: int = 2
    retry_backoff_seconds: float = 0.5

    @classmethod
    def from_env(cls) -> "RemoteLLMConfig":
        provider = os.getenv("LLM_PROVIDER", "remote").strip().lower()
        if provider != "remote":
            raise ValueError("LLM_PROVIDER must be 'remote'; local inference is unsupported")
        try:
            config = cls(
                api_url=os.getenv("LLM_API_URL", "").strip(),
                api_key=os.getenv("LLM_API_KEY", ""),
                model=os.getenv("LLM_MODEL", "qwen2.5-7b-instruct").strip(),
                timeout=float(os.getenv("LLM_TIMEOUT", "180")),
                max_tokens=int(os.getenv("LLM_MAX_TOKENS", "1024")),
                temperature=float(os.getenv("LLM_TEMPERATURE", "0.2")),
                max_retries=int(os.getenv("LLM_MAX_RETRIES", "2")),
                retry_backoff_seconds=float(os.getenv("LLM_RETRY_BACKOFF_SECONDS", "0.5")),
            )
        except ValueError as exc:
            raise ValueError("invalid remote LLM numeric configuration") from exc
        config.validate()
        return config

    def validate(self) -> None:
        if not isinstance(self.api_url, str):
            raise ValueError("LLM_API_URL must be a string")
        if not isinstance(self.api_key, str):
            raise ValueError("LLM_API_KEY must be a string")
        if not isinstance(self.model, str):
            raise ValueError("LLM_MODEL must be a string")
        parsed = urlsplit(self.api_url)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("LLM_API_URL must be an HTTP(S) base URL without credentials or query")
        if not self.api_key.strip():
            raise ValueError("LLM_API_KEY is required for the remote provider")
        if any(char in self.api_key for char in "\r\n"):
            raise ValueError("LLM_API_KEY contains invalid header characters")
        if not self.model:
            raise ValueError("LLM_MODEL must not be empty")
        if any(ord(char) < 32 for char in self.model):
            raise ValueError("LLM_MODEL contains unsupported control characters")
        if (
            not isinstance(self.timeout, (int, float))
            or isinstance(self.timeout, bool)
            or not math.isfinite(self.timeout)
            or self.timeout <= 0
        ):
            raise ValueError("LLM_TIMEOUT must be positive")
        if (
            not isinstance(self.max_tokens, int)
            or isinstance(self.max_tokens, bool)
            or self.max_tokens < 1
        ):
            raise ValueError("LLM_MAX_TOKENS must be positive")
        if (
            not isinstance(self.temperature, (int, float))
            or isinstance(self.temperature, bool)
            or not math.isfinite(self.temperature)
            or not 0 <= self.temperature <= 2
        ):
            raise ValueError("LLM_TEMPERATURE must be between 0 and 2")
        if (
            not isinstance(self.max_retries, int)
            or isinstance(self.max_retries, bool)
            or not 0 <= self.max_retries <= 5
        ):
            raise ValueError("LLM_MAX_RETRIES must be between 0 and 5")
        if (
            not isinstance(self.retry_backoff_seconds, (int, float))
            or isinstance(self.retry_backoff_seconds, bool)
            or not math.isfinite(self.retry_backoff_seconds)
            or self.retry_backoff_seconds < 0
        ):
            raise ValueError("LLM_RETRY_BACKOFF_SECONDS must not be negative")

    @property
    def endpoint(self) -> str:
        return self.api_url.rstrip("/") + "/chat/completions"


@dataclass(frozen=True)
class ChatCompletion:
    content: str
    model: str
    usage: Mapping[str, Any]


class RemoteLLMClient:
    """Call a remote OpenAI-compatible endpoint; never loads local model weights."""

    _TRANSIENT_HTTP_STATUSES = {408, 425, 429, 500, 502, 503, 504}

    def __init__(self, config: RemoteLLMConfig) -> None:
        config.validate()
        self.config = config

    def complete(self, messages: Sequence[Mapping[str, str]]) -> ChatCompletion:
        if not messages:
            raise ValueError("messages must not be empty")
        if any(
            not isinstance(message, Mapping)
            or message.get("role") not in {"system", "user", "assistant"}
            or not isinstance(message.get("content"), str)
            for message in messages
        ):
            raise ValueError("messages must contain valid roles and string content")
        payload = {
            "model": self.config.model,
            "messages": [
                {"role": message["role"], "content": message["content"]}
                for message in messages
            ],
            "max_tokens": self.config.max_tokens,
            "temperature": self.config.temperature,
        }
        request = Request(
            self.config.endpoint,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.config.api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )
        host = urlsplit(self.config.api_url).hostname or "unknown"
        for attempt in range(self.config.max_retries + 1):
            logger.info(
                "checkpoint=remote_llm_http stage=request status=started host=%s model=%s attempt=%s",
                host,
                self.config.model,
                attempt + 1,
            )
            try:
                with urlopen(request, timeout=self.config.timeout) as response:
                    response_body = response.read()
                    http_status = getattr(response, "status", None)
                logger.info(
                    "checkpoint=remote_llm_http stage=response status=received http_status=%s bytes=%s",
                    http_status,
                    len(response_body),
                )
                try:
                    completion = self._parse_response(response_body)
                except LLMClientError as exc:
                    logger.error(
                        "checkpoint=remote_llm_http stage=parse_response status=failed exception_type=%s",
                        type(exc).__name__,
                    )
                    raise
                logger.info("checkpoint=remote_llm_http stage=parse_response status=completed")
                return completion
            except HTTPError as exc:
                logger.warning(
                    "checkpoint=remote_llm_http stage=request status=http_error http_status=%s attempt=%s",
                    exc.code,
                    attempt + 1,
                )
                exc.close()
                if exc.code not in self._TRANSIENT_HTTP_STATUSES:
                    raise LLMClientError(f"remote LLM returned HTTP {exc.code}") from None
                if attempt >= self.config.max_retries:
                    error_type = (
                        LLMClientTimeoutError
                        if exc.code in {408, 504}
                        else LLMClientError
                    )
                    raise error_type(
                        f"remote LLM transient HTTP failure after {attempt + 1} attempts "
                        f"(status {exc.code})"
                    ) from None
            except (OSError, URLError, HTTPException) as exc:
                reason = exc.reason if isinstance(exc, URLError) else exc
                logger.warning(
                    "checkpoint=remote_llm_http stage=request status=transport_error exception_type=%s attempt=%s",
                    type(reason).__name__,
                    attempt + 1,
                )
                if not _is_transient_transport_failure(reason):
                    raise LLMClientError("remote LLM connection failure") from None
                if attempt >= self.config.max_retries:
                    kind = (
                        "timeout"
                        if isinstance(reason, TimeoutError)
                        else "connection failure"
                    )
                    error_type = (
                        LLMClientTimeoutError
                        if kind == "timeout"
                        else LLMClientError
                    )
                    raise error_type(
                        f"remote LLM {kind} after {attempt + 1} attempts"
                    ) from None
            time.sleep(self.config.retry_backoff_seconds * (2**attempt))
        raise LLMClientError("remote LLM request failed")

    def _parse_response(self, response_body: bytes) -> ChatCompletion:
        try:
            response = json.loads(response_body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise LLMClientError("remote LLM returned invalid JSON") from None
        if not isinstance(response, dict):
            raise LLMClientError("remote LLM returned an invalid response object")
        choices = response.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise LLMClientError("remote LLM response has no valid choices")
        message = choices[0].get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str) or not content.strip():
            raise LLMClientError("remote LLM response has no text content")
        if self.config.api_key in content:
            raise LLMClientError("remote LLM response contained configured credentials")
        returned_model = response.get("model")
        usage = response.get("usage")
        return ChatCompletion(
            content=content.strip(),
            model=returned_model if isinstance(returned_model, str) else self.config.model,
            usage=usage if isinstance(usage, dict) else {},
        )


def _is_transient_transport_failure(reason: Any) -> bool:
    if isinstance(reason, (TimeoutError, ConnectionError, socket.gaierror, HTTPException)):
        return True
    return isinstance(reason, OSError) and reason.errno in {
        errno.ECONNRESET,
        errno.ECONNREFUSED,
        errno.EHOSTUNREACH,
        errno.ENETUNREACH,
        errno.ETIMEDOUT,
        errno.EPIPE,
    }
