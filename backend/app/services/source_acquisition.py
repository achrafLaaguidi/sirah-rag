"""Rights-gated downloads of cataloged source files."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import math
import os
from pathlib import Path
import re
import time
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlsplit
from urllib.request import Request, urlopen


_CLEARED_RIGHTS = {"public_domain_verified", "license_verified", "permission_granted"}
_TRANSIENT_HTTP_STATUS = {408, 425, 429, 500, 502, 503, 504}
_SAFE_FILENAME = re.compile(r"[^A-Za-z0-9._-]+")
_CONTENT_RANGE = re.compile(r"^bytes (\d+)-(\d+)/(\d+|\*)$")
_MAX_DOWNLOAD_BYTES = 1_000_000_000


class SourceAcquisitionError(ValueError):
    """Raised when a source cannot be downloaded safely."""


@dataclass(frozen=True)
class DownloadResult:
    source_id: str
    status: str
    local_file: str | None = None
    sha256: str | None = None
    bytes_written: int = 0
    message: str | None = None


def _validate_url(url: str) -> None:
    parsed = urlsplit(url)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise SourceAcquisitionError(
            "direct download URL must be HTTP(S), without credentials, query, or fragment"
        )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _safe_filename(source_id: str, url: str) -> str:
    name = Path(unquote(urlsplit(url).path)).name
    safe_name = _SAFE_FILENAME.sub("_", name).strip("._")
    if not safe_name:
        raise SourceAcquisitionError("direct download URL has no safe filename")
    return f"{source_id}-{safe_name}"


def _content_type(response: Any) -> str:
    headers = response.headers
    value = headers.get("Content-Type", "")
    return value.split(";", 1)[0].strip().lower()


def _validate_content_type(content_type: str, file_format: str) -> None:
    allowed = {
        "pdf": {"application/pdf", "application/octet-stream"},
        "txt": {"text/plain", "application/octet-stream"},
    }
    if file_format not in allowed:
        raise SourceAcquisitionError(
            "only rights-cleared PDF and TXT acquisition is supported"
        )
    if content_type not in allowed[file_format]:
        raise SourceAcquisitionError(
            f"unexpected content type for {file_format.upper()} download"
        )


def _validate_file(path: Path, file_format: str) -> None:
    if path.stat().st_size == 0:
        raise SourceAcquisitionError("downloaded file is empty")
    with path.open("rb") as source:
        prefix = source.read(1024)
    if prefix.lstrip().lower().startswith((b"<!doctype html", b"<html")):
        raise SourceAcquisitionError("download response is an HTML page, not a document")
    if file_format == "pdf":
        if b"%PDF-" not in prefix:
            raise SourceAcquisitionError("download does not contain a PDF signature")
    elif file_format == "txt":
        import codecs

        decoder = codecs.getincrementaldecoder("utf-8-sig")()
        has_text = False
        try:
            with path.open("rb") as source:
                for block in iter(lambda: source.read(1024 * 1024), b""):
                    text = decoder.decode(block)
                    has_text = has_text or bool(text.strip())
                text = decoder.decode(b"", final=True)
                has_text = has_text or bool(text.strip())
        except UnicodeDecodeError as exc:
            raise SourceAcquisitionError("TXT download is not valid UTF-8") from exc
        if not has_text:
            raise SourceAcquisitionError("TXT download contains no text")


def download_source(
    source: dict[str, Any],
    destination_dir: Path,
    *,
    timeout: float = 30,
    retries: int = 3,
    retry_backoff_seconds: float = 0.5,
    max_bytes: int = _MAX_DOWNLOAD_BYTES,
    opener: Callable[..., Any] = urlopen,
) -> DownloadResult:
    """Download one catalog entry only after its rights and availability are verified."""
    source_id = source.get("source_id", "<unknown>")
    acquisition = source.get("acquisition")
    if not isinstance(acquisition, dict):
        raise SourceAcquisitionError(f"{source_id}: acquisition metadata is missing")
    if (
        source.get("copyright_status") not in _CLEARED_RIGHTS
        or source.get("verification_status") != "rights_verified"
    ):
        return DownloadResult(
            source_id,
            "blocked_rights",
            message="rights must be explicitly verified for the exact source before download",
        )
    if acquisition.get("download_status") != "available":
        return DownloadResult(
            source_id,
            "blocked_access",
            message=(
                "mark the direct link available only after confirming the host permits "
                "ordinary access; do not bypass access restrictions"
            ),
        )
    url = acquisition.get("direct_download_url")
    file_format = acquisition.get("file_format")
    if not isinstance(url, str):
        raise SourceAcquisitionError(f"{source_id}: direct download URL is missing")
    _validate_url(url)
    if (
        not isinstance(timeout, (int, float))
        or isinstance(timeout, bool)
        or not math.isfinite(timeout)
        or timeout <= 0
    ):
        raise ValueError("timeout must be positive")
    if (
        not isinstance(retries, int)
        or isinstance(retries, bool)
        or retries < 0
        or not isinstance(max_bytes, int)
        or isinstance(max_bytes, bool)
        or max_bytes < 1
    ):
        raise ValueError("retries must be non-negative and max_bytes must be positive")

    destination_dir = Path(destination_dir)
    destination_dir.mkdir(parents=True, exist_ok=True)
    filename = _safe_filename(source_id, url)
    if Path(filename).suffix.lower() != f".{file_format}":
        raise SourceAcquisitionError(
            f"{source_id}: file extension does not match the catalog format"
        )
    target = destination_dir / filename
    partial = destination_dir / f".{filename}.part"
    expected_hash = acquisition.get("sha256")

    if target.exists():
        try:
            _validate_file(target, file_format)
        except SourceAcquisitionError as exc:
            raise SourceAcquisitionError(
                f"{source_id}: existing file is invalid; refusing to overwrite "
                f"{target.name}"
            ) from exc
        if target.stat().st_size > max_bytes:
            raise SourceAcquisitionError(
                f"{source_id}: existing file exceeds the {max_bytes}-byte limit"
            )
        existing_hash = _sha256(target)
        if expected_hash and existing_hash != expected_hash:
            raise SourceAcquisitionError(
                f"{source_id}: existing file SHA-256 does not match the catalog value"
            )
        return DownloadResult(
            source_id,
            "downloaded",
            str(target),
            existing_hash,
            target.stat().st_size,
            "reused existing validated file; no network request made",
        )

    last_error: SourceAcquisitionError | None = None
    for attempt in range(retries + 1):
        offset = partial.stat().st_size if partial.exists() else 0
        if offset > max_bytes:
            last_error = SourceAcquisitionError(
                f"{source_id}: partial download exceeds the {max_bytes}-byte limit"
            )
            break
        headers = {"User-Agent": "SeerahRAG/0.1 source acquisition"}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        request = Request(url, headers=headers)
        try:
            with opener(request, timeout=timeout) as response:
                final_url = response.geturl()
                _validate_url(final_url)
                status_code = response.getcode()
                if status_code not in ({200, 206} if offset else {200}):
                    raise SourceAcquisitionError(
                        f"{source_id}: unexpected HTTP status {status_code}"
                    )
                mode = "wb"
                expected_response_bytes: int | None = None
                if offset and status_code == 206:
                    content_range = response.headers.get("Content-Range", "")
                    range_match = _CONTENT_RANGE.fullmatch(content_range)
                    if (
                        range_match is None
                        or int(range_match.group(1)) != offset
                        or int(range_match.group(2)) < offset
                        or (
                            range_match.group(3) != "*"
                            and int(range_match.group(2))
                            >= int(range_match.group(3))
                        )
                    ):
                        raise SourceAcquisitionError(
                            f"{source_id}: server returned an invalid resume range"
                        )
                    expected_response_bytes = (
                        int(range_match.group(2)) - offset + 1
                    )
                    mode = "ab"
                _validate_content_type(_content_type(response), file_format)
                written = offset if mode == "ab" else 0
                response_bytes = 0
                with partial.open(mode) as destination:
                    while True:
                        block = response.read(1024 * 1024)
                        if not block:
                            break
                        response_bytes += len(block)
                        written += len(block)
                        if written > max_bytes:
                            partial.unlink(missing_ok=True)
                            raise SourceAcquisitionError(
                                f"{source_id}: download exceeds the {max_bytes}-byte limit"
                            )
                        destination.write(block)
                    destination.flush()
                    os.fsync(destination.fileno())
                if (
                    expected_response_bytes is not None
                    and response_bytes > expected_response_bytes
                ):
                    partial.unlink(missing_ok=True)
                    raise SourceAcquisitionError(
                        f"{source_id}: server returned more bytes than its resume range"
                    )
                if (
                    expected_response_bytes is not None
                    and response_bytes != expected_response_bytes
                ):
                    raise SourceAcquisitionError(
                        f"{source_id}: server returned an incomplete resume range"
                    )
            try:
                _validate_file(partial, file_format)
            except SourceAcquisitionError:
                partial.unlink(missing_ok=True)
                raise
            actual_hash = _sha256(partial)
            if expected_hash and actual_hash != expected_hash:
                partial.unlink()
                raise SourceAcquisitionError(
                    f"{source_id}: SHA-256 does not match the catalog value"
                )
            duplicate = next(
                (
                    candidate
                    for candidate in destination_dir.iterdir()
                    if candidate.is_file()
                    and not candidate.name.endswith(".part")
                    and candidate not in {target, partial}
                    and _sha256(candidate) == actual_hash
                ),
                None,
            )
            if duplicate is not None:
                partial.unlink()
                return DownloadResult(
                    source_id,
                    "downloaded",
                    str(duplicate),
                    actual_hash,
                    duplicate.stat().st_size,
                    "identical content already exists; reused existing file",
                )
            try:
                os.link(partial, target)
            except FileExistsError as exc:
                raise SourceAcquisitionError(
                    f"{source_id}: destination appeared during download; "
                    f"refusing to overwrite {target.name}"
                ) from exc
            partial.unlink()
            return DownloadResult(
                source_id,
                "downloaded",
                str(target),
                actual_hash,
                target.stat().st_size,
            )
        except HTTPError as exc:
            exc.close()
            last_error = SourceAcquisitionError(
                f"{source_id}: download returned HTTP {exc.code}"
            )
            if exc.code not in _TRANSIENT_HTTP_STATUS or attempt >= retries:
                break
        except (URLError, TimeoutError, OSError) as exc:
            last_error = SourceAcquisitionError(
                f"{source_id}: temporary download failure ({type(exc).__name__})"
            )
            if attempt >= retries:
                break
        except SourceAcquisitionError as exc:
            last_error = exc
            break
        if attempt < retries:
            time.sleep(retry_backoff_seconds * (2**attempt))

    return DownloadResult(
        source_id,
        "failed",
        str(partial) if partial.exists() else None,
        _sha256(partial) if partial.exists() else None,
        partial.stat().st_size if partial.exists() else 0,
        str(last_error or "download failed"),
    )
