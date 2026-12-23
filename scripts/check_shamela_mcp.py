"""Run a bounded, read-only live search and page-open check against Shamela MCP.

Usage: python scripts/check_shamela_mcp.py [Arabic query]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.rag.shamela_mcp import (
    ShamelaMCPClient,
    ShamelaMCPConfig,
    ShamelaMCPRetriever,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", nargs="?", default="غزوة بدر")
    args = parser.parse_args()

    config = ShamelaMCPConfig.from_env()
    client = ShamelaMCPClient(config)
    try:
        tools = client.list_tools()
        print("MCP handshake + tools/list: PASS")
        print("Advertised tools and input schemas:")
        for tool in tools:
            print(f"- {tool['name']}: {tool.get('description', '')[:240]}")
            print(json.dumps(
                tool.get("inputSchema", {}),
                ensure_ascii=False,
                separators=(",", ":"),
            ))

        retriever = ShamelaMCPRetriever(config, client=client)
        response = retriever.retrieve(args.query, top_k=min(3, config.max_results))
        diagnostics = response.diagnostics
        print("\nInitial search:")
        print(json.dumps({
            "status": "PASS" if response.evidence else "NO_RESULTS",
            "query": args.query,
            "tool": diagnostics.get("search_tool"),
            "result_count": len(response.evidence),
            "record_objects_discovered": diagnostics.get("record_objects_discovered", 0),
            "record_key_samples": diagnostics.get("record_key_samples", []),
            "search_argument_names": diagnostics.get("search_argument_names", []),
            "raw_response_shape": diagnostics.get("raw_response_shape", {}),
            "decoded_response_shape": diagnostics.get("decoded_response_shape", {}),
        }, ensure_ascii=False, indent=2))

        print("\nPage opening:")
        print(json.dumps({
            "open_attempts": diagnostics.get("open_attempts", 0),
            "open_succeeded": diagnostics.get("open_succeeded", 0),
            "open_statuses": diagnostics.get("open_statuses", []),
            "status": (
                "PASS" if diagnostics.get("open_succeeded", 0) > 0
                else "NOT_VERIFIED"
            ),
        }, ensure_ascii=False, indent=2))

        print("\nCitation and evidence metadata:")
        print(json.dumps({
            "citation_urls_available": diagnostics.get("citation_urls_available", 0),
            "evidence": [
                {
                    "title": item.title,
                    "author": item.author,
                    "volume": item.volume,
                    "printed_page": item.page_start,
                    "source_url": item.source_metadata.get("source_url"),
                    "citation_markdown": item.source_metadata.get("citation_markdown"),
                    "neighboring_page_ids": item.source_metadata.get("neighboring_page_ids", []),
                    "next_cursor": item.source_metadata.get("next_cursor"),
                    "open_status": item.source_metadata.get("open_status"),
                    "preview": item.text[:240],
                }
                for item in response.evidence
            ],
            "warnings": list(response.warnings),
        }, ensure_ascii=False, indent=2))
        if not response.evidence:
            return 2
        if diagnostics.get("open_succeeded", 0) == 0:
            return 3
        return 0
    except Exception as exc:
        print(f"Shamela MCP check failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
