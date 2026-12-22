"""Reproducible retrieval dataset validation and ranking metrics."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any, Protocol

import jsonschema

from backend.app.rag.retrieval import RetrievalResponse
from backend.app.rag.retrieval import RetrievalFilters


_RELEVANCE_STATUSES = {"synthetic", "human_verified", "unverified"}


class EvaluatorRetriever(Protocol):
    def retrieve_many(
        self,
        queries: list[str],
        *,
        top_k: int,
        filters: RetrievalFilters | None = None,
        score_threshold: float | None = None,
    ) -> list[RetrievalResponse]: ...


@dataclass(frozen=True)
class EvaluationDataset:
    dataset_id: str
    dataset_type: str
    description: str
    cases: tuple[dict[str, Any], ...]


def load_evaluation_dataset(path: Path) -> EvaluationDataset:
    path = Path(path)
    schema_path = Path(__file__).resolve().parents[3] / (
        "data/evaluation/retrieval-evaluation.schema.json"
    )
    try:
        dataset = json.loads(path.read_text(encoding="utf-8"))
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"cannot read evaluation data/schema: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid evaluation JSON in {path}: {exc}") from exc

    try:
        jsonschema.Draft202012Validator.check_schema(schema)
        jsonschema.Draft202012Validator(schema).validate(dataset)
    except jsonschema.SchemaError as exc:
        raise ValueError(f"invalid evaluation JSON Schema: {exc.message}") from exc
    except jsonschema.ValidationError as exc:
        location = ".".join(str(item) for item in exc.absolute_path) or "<root>"
        raise ValueError(f"invalid evaluation dataset at {location}: {exc.message}") from exc

    question_ids = [case["question_id"] for case in dataset["cases"]]
    if len(question_ids) != len(set(question_ids)):
        raise ValueError("evaluation dataset contains duplicate question_id values")
    statuses = {case["relevance_status"] for case in dataset["cases"]}
    if dataset["dataset_type"] == "synthetic" and statuses - {"synthetic"}:
        raise ValueError("synthetic datasets may contain only synthetic relevance labels")
    if dataset["dataset_type"] == "human_verified" and statuses - {
        "human_verified",
        "unverified",
    }:
        raise ValueError(
            "human_verified datasets may contain only human_verified or unverified labels"
        )
    if dataset["dataset_type"] == "unverified" and statuses - {"unverified"}:
        raise ValueError("unverified datasets may contain only unverified relevance labels")
    return EvaluationDataset(
        dataset_id=dataset["dataset_id"],
        dataset_type=dataset["dataset_type"],
        description=dataset["description"],
        cases=tuple(dataset["cases"]),
    )


def calculate_metrics(
    relevant_ids: set[str],
    retrieved_ids: list[str],
    k_values: tuple[int, ...] | list[int],
) -> dict[str, dict[str, float]]:
    """Calculate standard per-query Recall@K, Precision@K, MRR, and Hit Rate@K."""
    if not k_values:
        raise ValueError("at least one K value is required")
    if any(not isinstance(k, int) or isinstance(k, bool) or k < 1 for k in k_values):
        raise ValueError("all K values must be positive integers")
    unique_retrieved = list(dict.fromkeys(retrieved_ids))
    metrics: dict[str, dict[str, float]] = {}
    first_relevant_rank = next(
        (
            index
            for index, chunk_id in enumerate(unique_retrieved, start=1)
            if chunk_id in relevant_ids
        ),
        None,
    )
    for k in sorted(set(k_values)):
        selected = unique_retrieved[:k]
        hits = len(set(selected) & relevant_ids)
        metrics[str(k)] = {
            "recall": hits / len(relevant_ids) if relevant_ids else 0.0,
            "precision": hits / k,
            "mrr": (
                1.0 / first_relevant_rank
                if first_relevant_rank is not None and first_relevant_rank <= k
                else 0.0
            ),
            "hit_rate": 1.0 if hits else 0.0,
        }
    return metrics


def evaluate_dataset(
    dataset: EvaluationDataset,
    retriever: EvaluatorRetriever,
    *,
    k_values: tuple[int, ...] | list[int] = (1, 3, 5),
    score_threshold: float | None = None,
    filters: RetrievalFilters | None = None,
) -> dict[str, Any]:
    if not k_values or any(
        not isinstance(k, int) or isinstance(k, bool) or k < 1 for k in k_values
    ):
        raise ValueError("K values must be positive integers")
    evaluated_cases = [
        case for case in dataset.cases if case["relevance_status"] != "unverified"
    ]
    skipped_cases = [
        case["question_id"]
        for case in dataset.cases
        if case["relevance_status"] == "unverified"
    ]
    responses = retriever.retrieve_many(
        [case["query"] for case in evaluated_cases],
        top_k=max(k_values),
        filters=filters,
        score_threshold=score_threshold,
    ) if evaluated_cases else []
    if len(responses) != len(evaluated_cases):
        raise RuntimeError(
            "retriever returned "
            f"{len(responses)} responses for {len(evaluated_cases)} evaluation queries"
        )

    per_query: list[dict[str, Any]] = []
    metric_samples: dict[str, list[dict[str, float]]] = {
        str(k): [] for k in sorted(set(k_values))
    }
    for case, response in zip(evaluated_cases, responses):
        relevant_chunks = set(case["relevant_chunk_ids"])
        relevant_sources = set(case["relevant_source_ids"])
        use_sources = not relevant_chunks and bool(relevant_sources)
        retrieved = [
            item.source_id if use_sources else item.chunk_id for item in response.evidence
        ]
        relevance = relevant_sources if use_sources else relevant_chunks
        metrics = calculate_metrics(relevance, retrieved, k_values)
        for k, values in metrics.items():
            metric_samples[k].append(values)
        per_query.append(
            {
                "question_id": case["question_id"],
                "query": case["query"],
                "language": case["language"],
                "relevance_status": case["relevance_status"],
                "relevance_unit": "source_id" if use_sources else "chunk_id",
                "retrieved_chunk_ids": [item.chunk_id for item in response.evidence],
                "retrieved_source_ids": [item.source_id for item in response.evidence],
                "metrics": metrics,
                "diagnostics": response.diagnostics,
                "warnings": list(response.warnings),
            }
        )

    aggregate: dict[str, dict[str, float] | None] = {}
    for k, samples in metric_samples.items():
        aggregate[k] = (
            {
                name: sum(sample[name] for sample in samples) / len(samples)
                for name in ("recall", "precision", "mrr", "hit_rate")
            }
            if samples
            else None
        )
    return {
        "dataset_id": dataset.dataset_id,
        "dataset_type": dataset.dataset_type,
        "description": dataset.description,
        "relevance_warning": (
            "Synthetic or human labels are evaluation annotations, not proof of "
            "historical authenticity or correctness."
        ),
        "metrics_averaging": "macro average over evaluated queries; unverified cases are excluded",
        "k_values": sorted(set(k_values)),
        "score_threshold": score_threshold,
        "evaluated_query_count": len(evaluated_cases),
        "skipped_unverified_question_ids": skipped_cases,
        "aggregate_metrics": aggregate,
        "per_query": per_query,
    }
