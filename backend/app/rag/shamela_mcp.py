"""Read-only remote retrieval through the Shamela MCP endpoint.

The client discovers tools at runtime and uses only their advertised schemas.
It never exports or mirrors books; each query retrieves a bounded set of passages.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import logging
import os
import re
from typing import Any, Mapping
from urllib.parse import urlsplit

import httpx

from backend.app.rag.retrieval import (
    Evidence,
    RetrievalError,
    RetrievalResponse,
    normalize_query,
)

logger = logging.getLogger(__name__)

DEFAULT_ENDPOINT = "https://mcp.shamela.ws"
MCP_PROTOCOL_VERSION = "2025-06-18"
MAX_RESPONSE_BYTES = 2_000_000
MAX_TOOLS = 100
MAX_PAGES = 20


class ShamelaMCPError(RetrievalError):
    """Safe, credential-free MCP connection or retrieval failure."""


@dataclass(frozen=True)
class ShamelaMCPConfig:
    endpoint: str = DEFAULT_ENDPOINT
    timeout_seconds: float = 30.0
    max_results: int = 8

    @classmethod
    def from_env(cls) -> "ShamelaMCPConfig":
        try:
            config = cls(
                endpoint=os.getenv("SHAMELA_MCP_URL", DEFAULT_ENDPOINT).strip(),
                timeout_seconds=float(os.getenv("SHAMELA_TIMEOUT", "30")),
                max_results=int(os.getenv("SHAMELA_MAX_RESULTS", "8")),
            )
        except ValueError as exc:
            raise ValueError("invalid Shamela MCP numeric configuration") from exc
        config.validate()
        return config

    def validate(self) -> None:
        parsed = urlsplit(self.endpoint)
        if (
            parsed.scheme != "https"
            or not parsed.netloc
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("SHAMELA_MCP_URL must be an HTTPS URL without credentials or query")
        if not 1 <= self.timeout_seconds <= 120:
            raise ValueError("SHAMELA_TIMEOUT must be between 1 and 120 seconds")
        if not 1 <= self.max_results <= MAX_PAGES:
            raise ValueError(f"SHAMELA_MAX_RESULTS must be between 1 and {MAX_PAGES}")


class ShamelaMCPClient:
    """Small Streamable-HTTP MCP client using the project's existing httpx dependency."""

    def __init__(
        self,
        config: ShamelaMCPConfig,
        *,
        http_client: httpx.Client | None = None,
    ) -> None:
        config.validate()
        self.config = config
        self._owns_client = http_client is None
        self._http = http_client or httpx.Client(
            timeout=config.timeout_seconds,
            follow_redirects=False,
            headers={
                "Accept": "application/json, text/event-stream",
                "Content-Type": "application/json",
            },
        )
        self._session_id: str | None = None
        self._protocol_version = MCP_PROTOCOL_VERSION
        self._request_id = 0
        self._initialized = False
        self._tools: list[dict[str, Any]] | None = None

    def close(self) -> None:
        if self._owns_client:
            self._http.close()

    def __enter__(self) -> "ShamelaMCPClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _next_id(self) -> int:
        self._request_id += 1
        return self._request_id

    def _post(self, payload: dict[str, Any], *, notification: bool = False) -> Any:
        headers: dict[str, str] = {}
        if payload.get("method") != "initialize":
            headers["MCP-Protocol-Version"] = self._protocol_version
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        try:
            response = self._http.post(self.config.endpoint, json=payload, headers=headers)
        except httpx.TimeoutException:
            raise ShamelaMCPError("Shamela MCP request timed out") from None
        except httpx.HTTPError:
            raise ShamelaMCPError("Shamela MCP connection failed") from None
        if len(response.content) > MAX_RESPONSE_BYTES:
            raise ShamelaMCPError("Shamela MCP response exceeded the configured size limit")
        if response.status_code == 202 and notification:
            return None
        if response.status_code < 200 or response.status_code >= 300:
            raise ShamelaMCPError(f"Shamela MCP returned HTTP {response.status_code}")
        session_id = response.headers.get("Mcp-Session-Id")
        if session_id:
            self._session_id = session_id
        if not response.content:
            return None
        content_type = response.headers.get("content-type", "").lower()
        try:
            if "text/event-stream" in content_type:
                data_lines = [
                    line[5:].strip()
                    for line in response.text.splitlines()
                    if line.startswith("data:")
                ]
                if not data_lines:
                    raise ValueError("missing SSE data")
                return json.loads(data_lines[-1])
            return response.json()
        except (ValueError, json.JSONDecodeError):
            raise ShamelaMCPError("Shamela MCP returned an invalid JSON-RPC response") from None

    def _rpc(self, method: str, params: Mapping[str, Any] | None = None) -> Any:
        request_id = self._next_id()
        payload: dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": method,
        }
        if params is not None:
            payload["params"] = dict(params)
        response = self._post(payload)
        if not isinstance(response, dict) or response.get("id") != request_id:
            raise ShamelaMCPError("Shamela MCP returned a mismatched JSON-RPC response")
        if response.get("error"):
            error = response["error"]
            code = error.get("code") if isinstance(error, dict) else "unknown"
            raise ShamelaMCPError(f"Shamela MCP rejected {method} (code {code})")
        if "result" not in response:
            raise ShamelaMCPError("Shamela MCP response omitted its result")
        return response["result"]

    def initialize(self) -> None:
        if self._initialized:
            return
        initialized = self._rpc(
            "initialize",
            {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "sirah-rag", "version": "0.1.0"},
            },
        )
        negotiated = initialized.get("protocolVersion") if isinstance(initialized, dict) else None
        if isinstance(negotiated, str) and negotiated:
            self._protocol_version = negotiated
        self._post(
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            notification=True,
        )
        self._initialized = True

    def list_tools(self) -> list[dict[str, Any]]:
        self.initialize()
        if self._tools is not None:
            return list(self._tools)
        result = self._rpc("tools/list", {})
        tools = result.get("tools") if isinstance(result, dict) else None
        if not isinstance(tools, list) or len(tools) > MAX_TOOLS:
            raise ShamelaMCPError("Shamela MCP returned an invalid tool catalogue")
        self._tools = [
            item for item in tools
            if isinstance(item, dict)
            and isinstance(item.get("name"), str)
            and isinstance(item.get("inputSchema"), dict)
        ]
        return list(self._tools)

    def call_tool(self, name: str, arguments: Mapping[str, Any]) -> Any:
        advertised = {item["name"]: item for item in self.list_tools()}
        tool = advertised.get(name)
        if tool is None:
            raise ShamelaMCPError("requested Shamela MCP tool was not advertised")
        schema = tool.get("inputSchema", {})
        properties = schema.get("properties", {}) if isinstance(schema, dict) else {}
        if not isinstance(properties, dict) or any(key not in properties for key in arguments):
            raise ShamelaMCPError("tool arguments do not match the advertised schema")
        result = self._rpc(
            "tools/call",
            {"name": name, "arguments": dict(arguments)},
        )
        if isinstance(result, dict) and result.get("isError"):
            raise ShamelaMCPError("Shamela MCP tool reported an error")
        return result


def _tool_text(tool: Mapping[str, Any]) -> str:
    return " ".join(
        str(tool.get(key, "")) for key in ("name", "description")
    ).lower()


def _query_argument(tool: Mapping[str, Any], query: str) -> dict[str, Any]:
    schema = tool.get("inputSchema", {})
    properties = schema.get("properties", {}) if isinstance(schema, dict) else {}
    required = schema.get("required", []) if isinstance(schema, dict) else []
    if not isinstance(properties, dict) or not isinstance(required, list):
        raise ShamelaMCPError("Shamela MCP advertised an invalid tool schema")
    candidates = ("query", "q", "search", "text", "phrase", "term")
    key = next((name for name in candidates if name in properties), None)
    if key is None:
        raise ShamelaMCPError("no supported query argument was advertised by Shamela MCP")
    arguments: dict[str, Any] = {key: query}
    for name in required:
        if name in arguments:
            continue
        prop = properties.get(name, {})
        kind = prop.get("type") if isinstance(prop, dict) else None
        if name in {"limit", "top_k", "count", "page_size"} and kind == "integer":
            arguments[name] = 8
        elif name in {"kind", "type"} and kind == "string":
            arguments[name] = "book"
        else:
            raise ShamelaMCPError(
                f"Shamela MCP requires unsupported argument {name!r}; refusing to guess"
            )
    return arguments


def _page_arguments(tool: Mapping[str, Any], record: Mapping[str, Any]) -> dict[str, Any] | None:
    schema = tool.get("inputSchema", {})
    properties = schema.get("properties", {}) if isinstance(schema, dict) else {}
    required = schema.get("required", []) if isinstance(schema, dict) else []
    if not isinstance(properties, dict) or not isinstance(required, list):
        return None
    book_id = _first(record, "bookId", "book_id", "bookID")
    page_id = _first(record, "pageId", "page_id", "pageID", "id")
    if page_id is None:
        return None
    arguments: dict[str, Any] = {}
    for name in properties:
        normalized = name.lower()
        if normalized in {"book_id", "bookid"} and book_id is not None:
            arguments[name] = book_id
        elif normalized in {"page_id", "pageid", "page", "id"}:
            arguments[name] = page_id
    if any(name not in arguments for name in required):
        return None
    return arguments


def _opened_page_record(client: ShamelaMCPClient, tools: list[dict[str, Any]], record: Mapping[str, Any]) -> dict[str, Any]:
    open_tools = [tool for tool in tools if tool.get("name") == "shamela_open"]
    if not open_tools:
        return dict(record)
    arguments = _page_arguments(open_tools[0], record)
    if not arguments:
        return dict(record)
    try:
        opened = _decode_content(client.call_tool(open_tools[0]["name"], arguments))
    except ShamelaMCPError:
        return dict(record)
    if isinstance(opened, str):
        return {**record, "text": opened}
    for candidate in _walk_records(opened):
        if _as_text(_first(candidate, "arabic", "text", "passage", "content", "body")):
            merged = dict(record)
            merged.update(candidate)
            return merged
    return dict(record)


def _decode_content(value: Any) -> Any:
    if isinstance(value, dict):
        structured = value.get("structuredContent")
        if isinstance(structured, (dict, list)):
            return structured
        blocks = value.get("content")
        if isinstance(blocks, list):
            decoded: list[Any] = []
            for block in blocks:
                if isinstance(block, dict) and isinstance(block.get("text"), str):
                    raw = block["text"]
                    try:
                        decoded.append(json.loads(raw))
                    except json.JSONDecodeError:
                        decoded.append(raw)
                elif isinstance(block, dict):
                    decoded.append(block)
            if decoded:
                return decoded
        return value
    return value


def _walk_records(value: Any):
    if isinstance(value, list):
        for item in value:
            yield from _walk_records(item)
    elif isinstance(value, dict):
        yield value
        for key in ("results", "passages", "items", "pages", "matches", "hits", "records", "data"):
            if key in value:
                yield from _walk_records(value[key])


def _first(record: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        value = record.get(key)
        if value not in (None, ""):
            return value
    return None


def _as_text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _safe_source_url(value: Any) -> str | None:
    candidate = _as_text(value)
    if candidate is None:
        return None
    parsed = urlsplit(candidate)
    host = (parsed.hostname or "").lower()
    if (
        parsed.scheme != "https"
        or not host
        or not (host == "shamela.ws" or host.endswith(".shamela.ws"))
        or parsed.username is not None
        or parsed.password is not None
    ):
        return None
    return candidate


class ShamelaMCPRetriever:
    """Adapter implementing the RetrievalService.retrieve contract."""

    def __init__(
        self,
        config: ShamelaMCPConfig | None = None,
        *,
        client: ShamelaMCPClient | None = None,
    ) -> None:
        self.config = config or ShamelaMCPConfig.from_env()
        self.client = client or ShamelaMCPClient(self.config)

    def close(self) -> None:
        self.client.close()

    def retrieve(
        self,
        query: str,
        top_k: int = 5,
        filters: Any = None,
        score_threshold: float | None = None,
    ) -> RetrievalResponse:
        if filters not in (None, {}, ()):
            raise ShamelaMCPError(
                "Shamela MCP does not support the requested local metadata filters"
            )
        normalized = normalize_query(query)
        if not isinstance(top_k, int) or isinstance(top_k, bool) or not 1 <= top_k <= 20:
            raise ShamelaMCPError("top_k must be between 1 and 20")
        tools = self.client.list_tools()
        search_tools = [
            tool for tool in tools
            if any(token in _tool_text(tool) for token in ("search", "find"))
            and any(
                name in tool.get("inputSchema", {}).get("properties", {})
                for name in ("query", "q", "search", "text", "phrase", "term")
            )
        ]
        if not search_tools:
            raise ShamelaMCPError("Shamela MCP did not advertise a compatible search tool")
        search_tools.sort(
            key=lambda tool: (
                0 if tool["name"] == "shamela_find" else 1,
                0 if "search" in tool["name"].lower() else 1,
                tool["name"],
            )
        )
        search_tool = search_tools[0]
        arguments = _query_argument(search_tool, normalized)
        for name, prop in search_tool["inputSchema"].get("properties", {}).items():
            if name in {"limit", "top_k", "count", "page_size"} and name not in arguments:
                if prop.get("type") == "integer":
                    arguments[name] = min(top_k, self.config.max_results)
        result = _decode_content(self.client.call_tool(search_tool["name"], arguments))
        records = list(_walk_records(result))
        evidence: list[Evidence] = []
        seen: set[str] = set()
        warnings: list[str] = [
            "Shamela MCP is a remote lexical retrieval source; similarity is not an authenticity judgment."
        ]
        for original_record in records:
            if not isinstance(original_record, dict):
                continue
            record = _opened_page_record(self.client, tools, original_record)
            text = _as_text(_first(
                record, "arabic", "text", "page_text", "passage", "snippet", "excerpt", "content", "preview", "body"
            ))
            title = _as_text(_first(record, "book", "book_title", "bookTitle", "book_name", "title", "name"))
            author = _as_text(_first(record, "author", "author_name", "authorName"))
            if not text or not title:
                continue
            book_id = _first(record, "bookId", "book_id", "bookID", "id")
            page_id = _first(record, "pageId", "page_id", "pageID", "page")
            source_url = _safe_source_url(_first(record, "sourceUrl", "source_url", "pageUrl", "page_url", "url", "link"))
            printed_page = _first(record, "printedPage", "printed_page", "page_number")
            stable_book = str(book_id) if book_id is not None else hashlib.sha256(title.encode()).hexdigest()[:12]
            stable_page = str(page_id) if page_id is not None else hashlib.sha256(
                (source_url or text[:160]).encode("utf-8")
            ).hexdigest()[:16]
            chunk_id = f"shamela:{stable_book}:{stable_page}"
            if chunk_id in seen:
                continue
            seen.add(chunk_id)
            edition = _as_text(_first(record, "edition", "printing"))
            publisher = _as_text(_first(record, "publisher", "publishing_house"))
            editor = _as_text(_first(record, "editor", "verified_by"))
            score_value = _first(record, "score", "relevance", "similarity")
            score = (
                float(score_value)
                if isinstance(score_value, (int, float))
                and not isinstance(score_value, bool)
                and 0 <= float(score_value) <= 1
                else 0.5
            )
            metadata = {
                "provider": "shamela_mcp",
                "book_id": book_id,
                "page_id": page_id,
                "printed_page": printed_page,
                "source_url": source_url,
                "edition": edition,
                "publisher": publisher,
                "editor": editor,
                "matched_in": _first(record, "matchedIn", "matched_in"),
                "score_available": isinstance(score_value, (int, float)),
            }
            page_text = str(printed_page) if printed_page is not None else "unknown"
            evidence.append(Evidence(
                chunk_id=chunk_id,
                source_id=f"shamela:{stable_book}",
                document_id=f"shamela:{stable_book}:{stable_page}",
                title=title,
                author=author or "unknown",
                chapter=_as_text(_first(record, "chapter", "section", "heading")) or "unknown",
                volume=_first(record, "volume", "volume_number") or "unknown",
                page_start=page_text,
                page_end=page_text,
                text=text,
                score=score,
                reliability_status="not_assessed",
                source_type="historical_primary_sources",
                source_metadata=metadata,
                provenance_complete=bool(author and printed_page is not None and source_url),
                missing_provenance=tuple(
                    key for key, present in (
                        ("author", bool(author)),
                        ("printed_page", printed_page is not None),
                        ("source_url", bool(source_url)),
                        ("edition", bool(edition)),
                    ) if not present
                ),
                rank=len(evidence) + 1,
            ))
            if len(evidence) >= min(top_k, self.config.max_results):
                break
        if not evidence:
            warnings.append("Shamela MCP returned no passages with recognizable text and book metadata.")
        elif any(not item.source_metadata.get("score_available") for item in evidence):
            warnings.append("Shamela did not provide a numeric relevance score; a neutral placeholder is used.")
        return RetrievalResponse(
            original_query=query,
            normalized_query=normalized,
            configuration={
                "provider": "shamela_mcp",
                "endpoint": self.config.endpoint,
                "top_k": top_k,
                "tool": search_tool["name"],
            },
            evidence=tuple(evidence),
            diagnostics={
                "tools_discovered": len(tools),
                "search_tool": search_tool["name"],
                "returned_results": len(evidence),
            },
            warnings=tuple(warnings),
        )
