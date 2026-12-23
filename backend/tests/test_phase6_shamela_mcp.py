from __future__ import annotations

import json
import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import httpx

from backend.app.rag.shamela_mcp import (
    ShamelaMCPClient,
    ShamelaMCPConfig,
    ShamelaMCPError,
    ShamelaMCPRetriever,
    _query_argument,
)


class ShamelaMCPClientTests(unittest.TestCase):
    def test_initialize_discover_and_call_tool_over_streamable_http(self):
        requests = []
        request_headers = []

        def handler(request):
            payload = json.loads(request.content)
            requests.append(payload)
            request_headers.append(dict(request.headers))
            method = payload["method"]
            if method == "initialize":
                body = {
                    "jsonrpc": "2.0",
                    "id": payload["id"],
                    "result": {"protocolVersion": "2025-06-18", "capabilities": {}, "serverInfo": {"name": "test", "version": "1"}},
                }
            elif method == "tools/list":
                body = {
                    "jsonrpc": "2.0",
                    "id": payload["id"],
                    "result": {"tools": [{"name": "shamela_search", "description": "Search passages", "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}]},
                }
            elif method == "tools/call":
                body = {
                    "jsonrpc": "2.0",
                    "id": payload["id"],
                    "result": {"content": [{"type": "text", "text": json.dumps({"results": [{"book": "كتاب تجريبي", "author": "مؤلف تجريبي", "arabic": "نص تجريبي", "bookId": 12, "pageId": 34, "printedPage": "1/20", "sourceUrl": "https://shamela.ws/book/12/34"}]}, ensure_ascii=False)}]},
                }
            else:
                return httpx.Response(202)
            return httpx.Response(200, json=body, headers={"Mcp-Session-Id": "test-session"})

        transport = httpx.MockTransport(handler)
        http = httpx.Client(transport=transport)
        client = ShamelaMCPClient(ShamelaMCPConfig(), http_client=http)
        try:
            tools = client.list_tools()
            self.assertEqual(tools[0]["name"], "shamela_search")
            result = client.call_tool("shamela_search", {"query": "غزوة بدر"})
            self.assertIn("content", result)
            self.assertEqual(requests[0]["method"], "initialize")
            self.assertNotIn("mcp-protocol-version", request_headers[0])
            self.assertEqual(requests[1]["method"], "notifications/initialized")
            self.assertEqual(request_headers[1]["mcp-protocol-version"], "2025-06-18")
            self.assertEqual(requests[2]["method"], "tools/list")
            self.assertEqual(requests[3]["params"]["arguments"]["query"], "غزوة بدر")
        finally:
            client.close()
            http.close()

    def test_rejects_unadvertised_tool(self):
        def handler(request):
            payload = json.loads(request.content)
            if payload["method"] == "notifications/initialized":
                return httpx.Response(202)
            if payload["method"] == "initialize":
                result = {"protocolVersion": "2025-06-18", "capabilities": {}, "serverInfo": {"name": "test", "version": "1"}}
            else:
                result = {"tools": []}
            return httpx.Response(200, json={
                "jsonrpc": "2.0",
                "id": payload["id"],
                "result": result,
            })

        client = ShamelaMCPClient(
            ShamelaMCPConfig(),
            http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        )
        try:
            with self.assertRaises(ShamelaMCPError):
                client.call_tool("not_advertised", {})
        finally:
            client.close()

    def test_rejects_invalid_configuration(self):
        with self.assertRaises(ValueError):
            ShamelaMCPConfig(endpoint="http://example.com").validate()
        with self.assertRaises(ValueError):
            ShamelaMCPConfig(max_results=0).validate()

    def test_rejects_malformed_json_response(self):
        http = httpx.Client(transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                content=b"{not-json",
                headers={"content-type": "application/json"},
            )
        ))
        client = ShamelaMCPClient(ShamelaMCPConfig(), http_client=http)
        try:
            with self.assertRaises(ShamelaMCPError):
                client.list_tools()
        finally:
            client.close()
            http.close()


class FakeMCPClient:
    def __init__(self):
        self.called = []

    def list_tools(self):
        return [{
            "name": "shamela_search",
            "description": "Search full text passages",
            "inputSchema": {
                "type": "object",
                "properties": {"query": {"type": "string"}, "limit": {"type": "integer"}},
                "required": ["query"],
            },
        }, {
            "name": "shamela_open",
            "description": "Open a book page",
            "inputSchema": {
                "type": "object",
                "properties": {"book_id": {"type": "integer"}, "page_id": {"type": "integer"}},
                "required": ["book_id", "page_id"],
            },
        }]

    def call_tool(self, name, arguments):
        self.called.append((name, arguments))
        if name == "shamela_open":
            return {
                "structuredContent": {
                    "book": "السيرة النبوية",
                    "author": "ابن هشام",
                    "arabic": "النص الكامل من الصفحة المفتوحة",
                    "bookId": 23833,
                    "pageId": 3,
                    "printedPage": "1/3",
                    "edition": "طبعة اختبار",
                    "sourceUrl": "https://shamela.ws/book/23833/3",
                }
            }
        return {
            "structuredContent": {
                "results": [{
                    "book": "السيرة النبوية",
                    "author": "ابن هشام",
                    "arabic": "مقتطف البحث",
                    "bookId": 23833,
                    "pageId": 3,
                }]
            }
        }

    def close(self):
        pass


class ShamelaRetrieverTests(unittest.TestCase):
    def test_maps_search_results_to_traceable_evidence(self):
        client = FakeMCPClient()
        retriever = ShamelaMCPRetriever(
            ShamelaMCPConfig(max_results=5),
            client=client,
        )
        result = retriever.retrieve("غزوة بدر", top_k=3)
        self.assertEqual(client.called[0][0], "shamela_search")
        self.assertEqual(client.called[0][1]["query"], "غزوة بدر")
        self.assertEqual(client.called[1], ("shamela_open", {"book_id": 23833, "page_id": 3}))
        self.assertEqual(len(result.evidence), 1)
        evidence = result.evidence[0]
        self.assertEqual(evidence.source_id, "shamela:23833")
        self.assertEqual(evidence.title, "السيرة النبوية")
        self.assertEqual(evidence.author, "ابن هشام")
        self.assertEqual(evidence.page_start, "1/3")
        self.assertEqual(evidence.text, "النص الكامل من الصفحة المفتوحة")
        self.assertTrue(evidence.provenance_complete)
        self.assertEqual(evidence.source_metadata["source_url"], "https://shamela.ws/book/23833/3")

    def test_rejects_unsupported_filters_and_invalid_top_k(self):
        retriever = ShamelaMCPRetriever(client=FakeMCPClient())
        with self.assertRaises(ShamelaMCPError):
            retriever.retrieve("query", filters={"volume": 1})
        with self.assertRaises(ShamelaMCPError):
            retriever.retrieve("query", top_k=0)

    def test_keywords_array_schema_receives_list_of_search_phrases(self):
        tool = {
            "name": "shamela_find",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "keywords": {
                        "type": "array",
                        "items": {"type": "string"},
                        "minItems": 1,
                    },
                },
                "required": ["keywords"],
            },
        }

        self.assertEqual(
            _query_argument(tool, "غزوة بدر", 5),
            {"keywords": ["غزوة بدر"]},
        )

    def test_unsupported_search_query_array_item_type_fails_safely(self):
        tool = {
            "name": "shamela_find",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "keywords": {"type": "array", "items": {"type": "integer"}},
                },
                "required": ["keywords"],
            },
        }

        with self.assertRaises(ShamelaMCPError):
            _query_argument(tool, "غزوة بدر", 5)


class ShamelaFindAndOpenFlowTests(unittest.TestCase):
    class FindFirstClient:
        def __init__(self):
            self.called = []

        def list_tools(self):
            return [
                {
                    "name": "shamela_find_scoped",
                    "description": "Follow-up search only, never the first call",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"query": {"type": "string"}, "book_id": {"type": "integer"}},
                        "required": ["query", "book_id"],
                    },
                },
                {
                    "name": "shamela_find",
                    "description": "Initial search across Shamela books",
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            "search_text": {"type": "string"},
                            "max_results": {"type": "integer"},
                        },
                        "required": ["search_text"],
                    },
                },
                {
                    "name": "shamela_open",
                    "description": "Open one source page",
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            "book_id": {"type": "integer"},
                            "page_id": {"type": "integer"},
                        },
                        "required": ["book_id", "page_id"],
                    },
                },
            ]

        def call_tool(self, name, arguments):
            self.called.append((name, dict(arguments)))
            if name == "shamela_find":
                return {
                    "structuredContent": {
                        "results": [{
                            "title": "السيرة النبوية",
                            "author": "محمد أبو شهبة",
                            "bookId": 23833,
                            "pageId": 42,
                            "snippet": "مقتطف قصير من نتيجة البحث",
                        }]
                    }
                }
            if name == "shamela_open":
                return {
                    "structuredContent": {
                        "title": "السيرة النبوية",
                        "author": "محمد أبو شهبة",
                        "bookId": 23833,
                        "pageId": 42,
                        "printedPage": "123",
                        "text": "النص الكامل للصفحة المفتوحة",
                        "citation": {
                            "markdown": "[السيرة النبوية](https://shamela.ws/book/23833/42)"
                        },
                        "neighboring_page_ids": [41, 43],
                        "next_cursor": "cursor-page-42",
                    }
                }
            raise AssertionError(f"Unexpected tool call: {name}")

        def close(self):
            pass

    def test_first_search_uses_find_then_opens_page_and_keeps_citation(self):
        client = self.FindFirstClient()
        retriever = ShamelaMCPRetriever(ShamelaMCPConfig(max_results=3), client=client)

        response = retriever.retrieve("غزوة بدر", top_k=3)

        self.assertEqual(client.called[0][0], "shamela_find")
        self.assertEqual(client.called[0][1]["search_text"], "غزوة بدر")
        self.assertEqual(client.called[0][1]["max_results"], 3)
        self.assertEqual(client.called[1], (
            "shamela_open", {"book_id": 23833, "page_id": 42}
        ))
        self.assertEqual(len(response.evidence), 1)
        evidence = response.evidence[0]
        self.assertEqual(evidence.text, "النص الكامل للصفحة المفتوحة")
        self.assertEqual(
            evidence.source_metadata["source_url"],
            "https://shamela.ws/book/23833/42",
        )
        self.assertEqual(
            evidence.source_metadata["citation_markdown"],
            "[السيرة النبوية](https://shamela.ws/book/23833/42)",
        )
        self.assertEqual(evidence.source_metadata["neighboring_page_ids"], [41, 43])
        self.assertEqual(evidence.source_metadata["next_cursor"], "cursor-page-42")
        self.assertEqual(response.diagnostics["search_tool"], "shamela_find")
        self.assertEqual(response.diagnostics["open_succeeded"], 1)

    def test_scoped_find_is_not_used_for_initial_search(self):
        client = self.FindFirstClient()
        retriever = ShamelaMCPRetriever(client=client)
        retriever.retrieve("الهجرة", top_k=1)
        self.assertNotIn("shamela_find_scoped", [name for name, _ in client.called])

    def test_missing_page_identifiers_are_reported_without_guessing(self):
        class MissingPageClient(self.FindFirstClient):
            def call_tool(self, name, arguments):
                self.called.append((name, dict(arguments)))
                if name == "shamela_find":
                    return {
                        "structuredContent": {
                            "results": [{
                                "title": "كتاب بلا معرف صفحة",
                                "text": "مقتطف بحث",
                            }]
                        }
                    }
                raise AssertionError("shamela_open must not be called without page identifiers")

        client = MissingPageClient()
        response = ShamelaMCPRetriever(client=client).retrieve("موضوع", top_k=1)
        self.assertEqual([name for name, _ in client.called], ["shamela_find"])
        self.assertEqual(
            response.diagnostics["open_statuses"],
            ["missing_page_identifiers"],
        )

    def test_only_explicit_shamela_citation_urls_are_accepted(self):
        from backend.app.rag.shamela_mcp import _safe_source_url

        self.assertEqual(
            _safe_source_url("[source](https://shamela.ws/book/1/2)"),
            "https://shamela.ws/book/1/2",
        )
        self.assertIsNone(_safe_source_url("https://example.org/book/1"))
        self.assertIsNone(_safe_source_url("javascript:alert(1)"))

    def test_missing_or_external_citation_url_is_not_fabricated(self):
        class NoCanonicalUrlClient(self.FindFirstClient):
            def call_tool(self, name, arguments):
                self.called.append((name, dict(arguments)))
                if name == "shamela_find":
                    return {
                        "structuredContent": {
                            "results": [{
                                "title": "كتاب تجريبي",
                                "bookId": 17,
                                "pageId": 8,
                                "snippet": "مقتطف",
                            }]
                        }
                    }
                if name == "shamela_open":
                    return {
                        "structuredContent": {
                            "title": "كتاب تجريبي",
                            "bookId": 17,
                            "pageId": 8,
                            "text": "نص الصفحة",
                            "citation": {
                                "markdown": "[external](https://example.org/book/17/8)"
                            },
                        }
                    }
                raise AssertionError(f"Unexpected tool call: {name}")

        response = ShamelaMCPRetriever(client=NoCanonicalUrlClient()).retrieve(
            "بحث", top_k=1
        )
        self.assertEqual(len(response.evidence), 1)
        self.assertIsNone(response.evidence[0].source_metadata["source_url"])
        self.assertEqual(response.evidence[0].page_start, "unknown")

    def test_parses_nested_book_page_and_unexpected_result_envelopes(self):
        class NestedResultClient(self.FindFirstClient):
            def call_tool(self, name, arguments):
                self.called.append((name, dict(arguments)))
                if name == "shamela_find":
                    return {
                        "structuredContent": {
                            "payload": {
                                "items": [{
                                    "book": {
                                        "id": 912,
                                        "title": "السيرة النبوية في ضوء القرآن والسنة",
                                        "author": "محمد أبو شهبة",
                                    },
                                    "page": {
                                        "id": 77,
                                        "text": "مقتطف من صفحة البحث",
                                        "printed_page": "145",
                                    },
                                }]
                            }
                        }
                    }
                if name == "shamela_open":
                    return {
                        "structuredContent": {
                            "page": {
                                "id": 77,
                                "text": "النص الكامل للصفحة",
                                "printed_page": "145",
                                "citation": {
                                    "markdown": "[المصدر](https://shamela.ws/book/912/77)"
                                },
                                "neighboring_page_ids": [76, 78],
                            }
                        }
                    }
                raise AssertionError(f"Unexpected tool call: {name}")

        client = NestedResultClient()
        response = ShamelaMCPRetriever(client=client).retrieve("غزوة بدر", top_k=1)
        self.assertEqual(len(response.evidence), 1)
        item = response.evidence[0]
        self.assertEqual(item.title, "السيرة النبوية في ضوء القرآن والسنة")
        self.assertEqual(item.author, "محمد أبو شهبة")
        self.assertEqual(item.text, "النص الكامل للصفحة")
        self.assertEqual(item.source_metadata["book_id"], 912)
        self.assertEqual(item.source_metadata["page_id"], 77)
        self.assertEqual(item.source_metadata["source_url"], "https://shamela.ws/book/912/77")

    def test_reports_raw_and_decoded_response_shapes_when_no_evidence(self):
        class EmptyClient(self.FindFirstClient):
            def call_tool(self, name, arguments):
                self.called.append((name, dict(arguments)))
                return {"structuredContent": {"payload": {"notices": ["no matching records"]}}}

        response = ShamelaMCPRetriever(client=EmptyClient()).retrieve("لا يوجد", top_k=1)
        self.assertEqual(len(response.evidence), 0)
        self.assertEqual(response.diagnostics["decoded_response_shape"]["top_level_keys"], ["payload"])
        self.assertGreater(response.diagnostics["record_objects_discovered"], 0)


if __name__ == "__main__":
    unittest.main()
