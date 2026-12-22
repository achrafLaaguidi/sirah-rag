"""Validated environment-backed settings for the HTTP API."""

from __future__ import annotations

from dataclasses import dataclass
import math
import os
from urllib.parse import urlsplit


@dataclass(frozen=True)
class ApiSettings:
    default_language: str = "en"
    max_request_bytes: int = 16_384
    request_timeout_seconds: float = 210.0
    cors_origins: tuple[str, ...] = ("http://localhost:3000",)

    @classmethod
    def from_env(cls) -> "ApiSettings":
        try:
            settings = cls(
                default_language=os.getenv("API_DEFAULT_LANGUAGE", "en").strip(),
                max_request_bytes=int(os.getenv("API_MAX_REQUEST_BYTES", "16384")),
                request_timeout_seconds=float(
                    os.getenv("API_REQUEST_TIMEOUT_SECONDS", "210")
                ),
                cors_origins=tuple(
                    origin.strip()
                    for origin in os.getenv(
                        "API_CORS_ORIGINS", "http://localhost:3000"
                    ).split(",")
                    if origin.strip()
                ),
            )
        except ValueError as exc:
            raise ValueError("invalid numeric API configuration") from exc
        settings.validate()
        return settings

    def validate(self) -> None:
        if self.default_language not in {"ar", "ary", "fr", "en"}:
            raise ValueError("API_DEFAULT_LANGUAGE must be ar, ary, fr, or en")
        if not 1024 <= self.max_request_bytes <= 1_048_576:
            raise ValueError("API_MAX_REQUEST_BYTES must be between 1024 and 1048576")
        if (
            not math.isfinite(self.request_timeout_seconds)
            or not 0.1 <= self.request_timeout_seconds <= 3600
        ):
            raise ValueError(
                "API_REQUEST_TIMEOUT_SECONDS must be between 0.1 and 3600"
            )
        for origin in self.cors_origins:
            parsed = urlsplit(origin)
            if (
                origin == "*"
                or parsed.scheme not in {"http", "https"}
                or not parsed.netloc
                or parsed.username is not None
                or parsed.password is not None
                or parsed.path not in {"", "/"}
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError(
                    "API_CORS_ORIGINS must contain explicit HTTP(S) origins only"
                )


APP_VERSION = "0.1.0"
