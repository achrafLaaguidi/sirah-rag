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


if __name__ == "__main__":
    unittest.main()
