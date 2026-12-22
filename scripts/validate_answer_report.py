#!/usr/bin/env python3
"""Check that structured answer citations resolve to retrieved evidence."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
from typing import Any


def validate_answer_report(report: Any) -> list[str]:
    errors: list[str] = []
    if not isinstance(report, dict):
        return ["answer report must be a JSON object"]
    evidence = report.get("evidence")
    citations = report.get("citations")
    answer = report.get("answer")
    if (
        not isinstance(evidence, list)
        or not isinstance(citations, list)
        or not isinstance(answer, str)
    ):
        return ["answer report must contain answer, evidence, and citations"]
    if report.get("evidence_sufficient") is True and not citations:
        errors.append("answer marked evidence_sufficient must include citations")
    evidence_by_label: dict[str, dict[str, Any]] = {}
    seen_evidence_labels: set[str] = set()
    for index, item in enumerate(evidence, start=1):
        if not isinstance(item, dict):
            errors.append(f"evidence[{index - 1}] must be an object")
            continue
        label = item.get("evidence_id", f"E{index}")
        if not isinstance(label, str) or not re.fullmatch(r"E[1-9][0-9]*", label):
            errors.append(f"evidence[{index - 1}] has an invalid evidence_id")
            continue
        if label in seen_evidence_labels:
            errors.append(f"evidence[{index - 1}] duplicates evidence_id {label}")
            continue
        seen_evidence_labels.add(label)
        evidence_by_label[label] = item
    seen: set[str] = set()
    for index, citation in enumerate(citations):
        if not isinstance(citation, dict):
            errors.append(f"citations[{index}] must be an object")
            continue
        label = citation.get("evidence_id")
        if not isinstance(label, str) or label not in evidence_by_label:
            errors.append(f"citations[{index}] references unknown evidence")
            continue
        if label in seen:
            errors.append(f"citations[{index}] duplicates evidence label {label}")
        seen.add(label)
        source = evidence_by_label[label]
        if citation.get("chunk_id") != source.get("chunk_id"):
            errors.append(f"citations[{index}] chunk_id does not match {label}")
        if citation.get("source_id") != source.get("source_id"):
            errors.append(f"citations[{index}] source_id does not match {label}")
        required_fields = {
            "document_id",
            "title",
            "author",
            "chapter",
            "volume",
            "page_start",
            "page_end",
            "source_type",
            "reliability_status",
            "retrieval_score",
            "provenance_complete",
            "missing_provenance",
        }
        missing_fields = required_fields - citation.keys()
        if missing_fields:
            errors.append(
                f"citations[{index}] is missing fields: {', '.join(sorted(missing_fields))}"
            )
        source_fields = {
            "retrieval_score": "score",
        }
        for field in required_fields:
            if field in citation and citation[field] != source.get(source_fields.get(field, field)):
                errors.append(f"citations[{index}] {field} does not match {label}")
    citation_labels = {
        citation.get("evidence_id")
        for citation in citations
        if isinstance(citation, dict) and isinstance(citation.get("evidence_id"), str)
    }
    inline_labels = re.findall(r"\[([^\]]+)\]", answer)
    for label in inline_labels:
        if label.startswith("E") and (
            not re.fullmatch(r"E[1-9][0-9]*", label)
            or label not in evidence_by_label
            or label not in citation_labels
        ):
            errors.append(f"answer contains an untraceable evidence reference: [{label}]")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, help="Structured AnswerResponse JSON")
    args = parser.parse_args(argv)
    try:
        report = json.loads(args.report.read_text(encoding="utf-8"))
    except OSError as exc:
        print(f"Cannot read answer report: {exc}", file=sys.stderr)
        return 1
    except json.JSONDecodeError as exc:
        print(f"Invalid answer report JSON: {exc}", file=sys.stderr)
        return 1
    errors = validate_answer_report(report)
    if errors:
        for error in errors:
            print(f"Invalid answer report: {error}", file=sys.stderr)
        return 1
    print("Answer citations resolve to the supplied retrieved evidence.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
