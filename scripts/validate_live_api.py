#!/usr/bin/env python3
"""Opt-in real HTTP-to-RAG evaluation against a locally running FastAPI server."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import ipaddress
import json
import logging
import math
from pathlib import Path
import re
import tempfile
import sys
import time
from urllib.parse import quote, urlsplit

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.rag.evaluation import load_evaluation_dataset


LOGGER = logging.getLogger(__name__)
_SUPPORTED_LANGUAGES = {"ar", "ary", "fr", "en"}
_EVIDENCE_ID = re.compile(r"^E[1-9][0-9]*$")


def validate_local_base_url(value: str) -> str:
    parsed = urlsplit(value)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("base URL must be a valid HTTP(S) URL without credentials or query")
    try:
        address = ipaddress.ip_address(parsed.hostname)
        is_loopback = address.is_loopback
    except ValueError:
        is_loopback = parsed.hostname.lower() == "localhost"
    if not is_loopback:
        raise ValueError(
            "live API validation is restricted to localhost; do not expose the unauthenticated API publicly"
        )
    return value.rstrip("/")


def _validate_citations(citations: object) -> tuple[bool, list[dict[str, object]]]:
    if not isinstance(citations, list):
        return False, []
    valid = True
    valid_items: list[dict[str, object]] = []
    for citation in citations:
        if not isinstance(citation, dict):
            valid = False
            continue
        valid_items.append(citation)
        if not all(
            isinstance(citation.get(field), str) and citation[field].strip()
            for field in ("evidence_id", "chunk_id", "source_id", "document_id")
        ):
            valid = False
            continue
        if (
            not _EVIDENCE_ID.fullmatch(citation["evidence_id"])
            or not isinstance(citation.get("quote"), str)
            or not citation["quote"].strip()
        ):
            valid = False
    return valid, valid_items


def _conversation_sequence_error(cases: list[dict]) -> str | None:
    turns: dict[str, int] = {}
    for case in cases:
        group = case.get("conversation_group")
        if group is None:
            continue
        expected_turn = turns.get(group, 0) + 1
        actual_turn = case["turn_index"]
        if actual_turn != expected_turn:
            return (
                f"conversation group {group!r} must have consecutive turn_index "
                f"values starting at 1; expected {expected_turn}, got {actual_turn}"
            )
        turns[group] = actual_turn
    return None


def _atomic_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temporary_path = Path(handle.name)
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
        temporary_path.replace(path)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset",
        type=Path,
        required=True,
        help="Human-reviewed evaluation dataset matching retrieval-evaluation.schema.json",
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--timeout", type=float, default=210)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/evaluation/reports/live-api-report.json"),
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    try:
        base_url = validate_local_base_url(args.base_url)
        dataset = load_evaluation_dataset(args.dataset)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    if dataset.dataset_type != "human_verified":
        parser.error("live API evaluation requires dataset_type 'human_verified'")
    if (
        not isinstance(args.timeout, (int, float))
        or not math.isfinite(args.timeout)
        or args.timeout <= 0
    ):
        parser.error("--timeout must be positive")

    cases = [
        case
        for case in dataset.cases
        if case["relevance_status"] == "human_verified"
    ]
    unsupported = [
        case["question_id"]
        for case in cases
        if case["language"] not in _SUPPORTED_LANGUAGES
    ]
    if unsupported:
        parser.error(
            "human-verified live cases must use ar, ary, fr, or en: "
            + ", ".join(unsupported)
        )
    if not cases:
        parser.error("dataset has no human-verified cases to execute")
    sequence_error = _conversation_sequence_error(cases)
    if sequence_error:
        parser.error(sequence_error)
    last_turn_by_group: dict[str, int] = {}
    for case in cases:
        group = case.get("conversation_group")
        if group is not None:
            last_turn_by_group[group] = case["turn_index"]

    results: list[dict] = []
    failures = 0
    conversation_ids: dict[str, str] = {}
    with httpx.Client(timeout=args.timeout) as client:
        for case in cases:
            started = time.monotonic()
            conversation_group = case.get("conversation_group")
            turn_index = case.get("turn_index")
            previous_conversation_id = (
                conversation_ids.get(conversation_group)
                if isinstance(conversation_group, str)
                else None
            )
            result = {
                "question_id": case["question_id"],
                "question": case["query"],
                "language": case["language"],
                "relevance_status": case["relevance_status"],
                "expected_source_ids": case["relevant_source_ids"],
                "expected_chunk_ids": case["relevant_chunk_ids"],
                "conversation_group": conversation_group,
                "turn_index": turn_index,
            }
            response_data: dict | None = None
            if conversation_group and turn_index > 1 and not previous_conversation_id:
                result["error"] = "previous_conversation_turn_failed"
                failures += 1
            else:
                request_payload = {
                    "question": case["query"],
                    "language": case["language"],
                    "top_k": 5,
                }
                if previous_conversation_id:
                    request_payload["conversation_id"] = previous_conversation_id
                try:
                    response = client.post(
                        f"{base_url}/api/v1/chat",
                        json=request_payload,
                    )
                    result["http_status"] = response.status_code
                    response.raise_for_status()
                    response_data = response.json()
                    if not isinstance(response_data, dict):
                        raise ValueError("API returned a non-object response")
                    valid_citations, citations = _validate_citations(
                        response_data.get("citations")
                    )
                    result.update(
                        {
                            "conversation_id": response_data.get("conversation_id"),
                            "answer": response_data.get("answer"),
                            "answer_status": response_data.get("status"),
                            "retrieval_summary": response_data.get("retrieval"),
                            "retrieved_chunks": citations,
                            "retrieved_source_ids": [
                                citation.get("source_id") for citation in citations
                            ],
                            "citation_valid": valid_citations,
                            "evidence_support": "human_review_required",
                        }
                    )
                    returned_conversation_id = response_data.get("conversation_id")
                    if conversation_group and isinstance(
                        returned_conversation_id, str
                    ):
                        context_preserved = (
                            previous_conversation_id is None
                            or returned_conversation_id == previous_conversation_id
                        )
                        result["conversation_context_preserved"] = context_preserved
                        if context_preserved:
                            conversation_ids[conversation_group] = (
                                returned_conversation_id
                            )
                        else:
                            failures += 1
                    if not valid_citations:
                        failures += 1
                except (httpx.HTTPError, ValueError) as exc:
                    result["error"] = type(exc).__name__
                    failures += 1
            result["latency_ms"] = round((time.monotonic() - started) * 1000, 2)

            conversation_id = (
                response_data.get("conversation_id")
                if isinstance(response_data, dict)
                else None
            )
            cleanup_group = (
                conversation_group is None
                or turn_index == last_turn_by_group.get(conversation_group)
            )
            conversation_ids_to_delete: list[str] = []
            if isinstance(conversation_id, str) and conversation_id:
                conversation_ids_to_delete.append(conversation_id)
            if cleanup_group and isinstance(conversation_group, str):
                previous_id = conversation_ids.pop(conversation_group, None)
                if previous_id:
                    conversation_ids_to_delete.append(previous_id)
            if cleanup_group and conversation_ids_to_delete:
                deleted_all = True
                for conversation_id_to_delete in dict.fromkeys(
                    conversation_ids_to_delete
                ):
                    try:
                        deleted = client.delete(
                            f"{base_url}/api/v1/conversations/"
                            f"{quote(conversation_id_to_delete, safe='')}"
                        )
                        deleted_all = deleted_all and deleted.status_code == 204
                    except httpx.HTTPError:
                        deleted_all = False
                result["conversation_deleted"] = deleted_all
                if not deleted_all:
                    failures += 1
            results.append(result)
            LOGGER.info(
                "%s: %s",
                case["question_id"],
                result.get("http_status", result.get("error", "failed")),
            )

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dataset_id": dataset.dataset_id,
        "dataset_type": dataset.dataset_type,
        "base_url": base_url,
        "case_count": len(cases),
        "failed_case_count": failures,
        "evidence_support_note": (
            "Citation structure is checked mechanically; support for answer claims "
            "requires human review. Retrieved passages are the citations exposed "
            "by the API, not the complete pre-generation candidate set."
        ),
        "results": results,
    }
    _atomic_json(args.output, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
