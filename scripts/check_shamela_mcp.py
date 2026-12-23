"""Run a small, read-only live connectivity check against Shamela MCP.

Usage: python scripts/check_shamela_mcp.py [Arabic query]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.rag.shamela_mcp import ShamelaMCPConfig, ShamelaMCPClient, ShamelaMCPRetriever


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", nargs="?", default="غزوة بدر")
    args = parser.parse_args()

    config = ShamelaMCPConfig.from_env()
    client = ShamelaMCPClient(config)
    try:
        tools = client.list_tools()
        print("MCP handshake: PASS")
        print("Advertised tools:")
        for tool in tools:
            print(f"- {tool['name']}: {tool.get('description', '')[:160]}")
        retriever = ShamelaMCPRetriever(config, client=client)
        response = retriever.retrieve(args.query, top_k=min(3, config.max_results))
        print("\nSearch result:")
        print(json.dumps({
            "query": args.query,
            "provider": response.configuration.get("provider"),
            "tool": response.configuration.get("tool"),
            "result_count": len(response.evidence),
            "warnings": list(response.warnings),
            "evidence": [
                {
                    "title": item.title,
                    "author": item.author,
                    "volume": item.volume,
                    "printed_page": item.page_start,
                    "source_url": item.source_metadata.get("source_url"),
                    "preview": item.text[:180],
                }
                for item in response.evidence
            ],
        }, ensure_ascii=False, indent=2))
        return 0 if response.evidence else 2
    except Exception as exc:
        print(f"Shamela MCP check failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
