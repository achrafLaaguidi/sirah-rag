from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
import unicodedata

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.app.rag.evaluation import (
    calculate_metrics,
    evaluate_dataset,
    load_evaluation_dataset,
)
from backend.app.rag.retrieval import (
    RetrievalError,
    RetrievalFilters,
    RetrievalService,
    normalize_query,
)
from backend.app.rag.vector_store import QdrantVectorStore, SearchResult
from backend.app.services.semantic_chunking import ChunkRecord
from scripts.evaluate_retrieval import SyntheticHashEmbeddingService


def _chunk(
    chunk_id: str,
    *,
    source_id: str = "source-a",
    document_id: str = "document-a",
    text: str = "alpha passage",
    page: int | str = 1,
    chapter: str = "Synthetic chapter",
) -> ChunkRecord:
    return ChunkRecord(
        chunk_id=chunk_id,
        source_id=source_id,
        document_id=document_id,
        title="Synthetic fixture title",
        author="Synthetic fixture author",
        edition="synthetic fixture",
        volume=1,
        page_start=page,
        page_end=page,
        chapter_or_section=chapter,
        text=text,
        chunk_index=0,
        reliability_status="not_assessed",
        source_type="modern_research_educational_references",
        language="mixed",
        text_provenance={
            "origin": "synthetic fixture",
            "document_location": f"page {page}",
            "method": "test",
        },
        verification_notes="Synthetic fixture only; no historical quotation.",
        book_title="Synthetic fixture title",
        original_arabic_text=text,
    )


class RecordingEmbedding:
    model_name = "test-hash-v1"

    def __init__(self):
        self.calls: list[list[str]] = []
        self.delegate = SyntheticHashEmbeddingService()

    def embed(self, texts):
        self.calls.append(list(texts))
        return self.delegate.embed(texts)


class StaticStore:
    def __init__(self, results=None):
        self.results = list(results or [])
        self.initialized_dimensions = None
        self.search_arguments = []
        self.fail_search: Exception | None = None

    def initialize(self, dimensions):
        self.initialized_dimensions = dimensions

    def search(
        self,
        vector,
        *,
        limit=10,
        source_ids=None,
        filters=None,
        score_threshold=None,
    ):
        self.search_arguments.append(
            {
                "limit": limit,
                "source_ids": source_ids,
                "filters": filters,
                "score_threshold": score_threshold,
            }
        )
        if self.fail_search:
            raise self.fail_search
        result = self.results
        if source_ids:
            result = [item for item in result if item.payload.get("source_id") in source_ids]
        for key, value in (filters or {}).items():
            allowed = value if isinstance(value, list) else [value]
            result = [item for item in result if item.payload.get(key) in allowed]
        if score_threshold is not None:
            result = [item for item in result if item.score >= score_threshold]
        return result[:limit]


def _source(source_id: str) -> dict[str, object]:
    return {
        "source_id": source_id,
        "title_ar": "مصدر تجريبي",
        "title_original": "Synthetic source",
        "author": "Synthetic author",
        "source_type": "modern_research_educational_references",
        "edition": "synthetic",
        "source_url": "unknown",
        "copyright_status": "synthetic_test_fixture",
        "verification_status": "rights_verified",
    }


def _service(results=None, *, source_catalog=None, embedding=None, store=None, **options):
    return RetrievalService(
        embedding_service=embedding or RecordingEmbedding(),
        vector_store=store or StaticStore(results),
        source_catalog_path=None,
        source_catalog=source_catalog
        if source_catalog is not None
        else {"source-a": _source("source-a"), "source-b": _source("source-b")},
        **options,
    )


class QueryProcessingTests(unittest.TestCase):
    def test_arabic_french_and_mixed_unicode_queries_are_preserved(self):
        queries = [
            " إِنَّ النَّصَّ؟ ",
            "question française",
            "سؤال mixte français",
        ]
        normalized = [normalize_query(query) for query in queries]
        self.assertEqual(normalized[0], unicodedata.normalize("NFC", queries[0]).strip())
        self.assertIn("question française", normalized[1])
        self.assertIn("سؤال", normalized[2])
        self.assertIn("français", normalized[2])

    def test_empty_invalid_oversized_and_control_queries_fail_before_embedding(self):
        embedding = RecordingEmbedding()
        service = _service(embedding=embedding, max_query_chars=12)
        for query in ("", " \t\n ", "valid\x00query", "x" * 13, None):
            with self.subTest(query=query):
                with self.assertRaises(RetrievalError):
                    service.retrieve(query)
        self.assertEqual(embedding.calls, [])

    def test_query_normalization_preserves_arabic_diacritics_and_rtl_marks(self):
        query = "إِنَّ\u200f   سؤال"
        normalized = normalize_query(query)
        self.assertIn("\u200f", normalized)
        self.assertEqual(
            [char for char in normalized if unicodedata.category(char) == "Mn"],
            [char for char in unicodedata.normalize("NFC", query) if unicodedata.category(char) == "Mn"],
        )


class RetrievalServiceTests(unittest.TestCase):
    def test_batch_embedding_filters_threshold_and_top_k_are_forwarded(self):
        chunks = [
            _chunk("one", text="سؤال alpha", page=1),
            _chunk("two", source_id="source-b", text="سؤال beta", page=2),
        ]
        embedder = RecordingEmbedding()
        store = StaticStore(
            [
                SearchResult(chunks[0].chunk_id, 0.9, chunks[0].to_dict()),
                SearchResult(chunks[1].chunk_id, 0.75, chunks[1].to_dict()),
            ]
        )
        service = _service(
            embedding=embedder,
            store=store,
            diversity_score_tolerance=0.0,
        )
        responses = service.retrieve_many(
            ["سؤال alpha", "question beta"],
            top_k=2,
            filters=RetrievalFilters(
                source_ids=("source-a",),
                document_ids=("document-a",),
                source_types=("modern_research_educational_references",),
                chapter="Synthetic chapter",
                volume=1,
                language="mixed",
            ),
            score_threshold=0.7,
        )
        self.assertEqual(embedder.calls, [["سؤال alpha", "question beta"]])
        self.assertEqual(len(responses), 2)
        self.assertEqual(responses[0].evidence[0].score, 0.9)
        self.assertEqual(store.search_arguments[0]["limit"], 8)
        self.assertEqual(store.search_arguments[0]["source_ids"], ["source-a"])
        self.assertEqual(
            store.search_arguments[0]["filters"],
            {
                "document_id": ["document-a"],
                "source_type": ["modern_research_educational_references"],
                "chapter_or_section": "Synthetic chapter",
                "volume": 1,
                "language": "mixed",
            },
        )
        self.assertEqual(store.search_arguments[0]["score_threshold"], 0.7)

    def test_invalid_filters_and_limits_are_rejected_without_search(self):
        store = StaticStore()
        service = _service(store=store)
        with self.assertRaisesRegex(RetrievalError, "unsupported filter"):
            service.retrieve("query", filters={"unknown_payload_field": "x"})
        with self.assertRaisesRegex(RetrievalError, "top_k"):
            service.retrieve("query", top_k=101)
        with self.assertRaisesRegex(RetrievalError, "score_threshold"):
            service.retrieve("query", score_threshold=1.1)
        with self.assertRaisesRegex(RetrievalError, "source_ids"):
            service.retrieve("query", filters={"source_ids": "source-a"})
        self.assertEqual(store.search_arguments, [])

    def test_score_threshold_is_enforced_and_diagnostics_are_reported(self):
        first = _chunk("first", text="alpha", page=1)
        second = _chunk("second", text="beta", page=2)
        service = _service(
            [
                SearchResult("first", 0.9, first.to_dict()),
                SearchResult("second", 0.2, second.to_dict()),
            ]
        )
        response = service.retrieve("alpha", top_k=2, score_threshold=0.5)
        self.assertEqual([item.chunk_id for item in response.evidence], ["first"])
        self.assertEqual(response.evidence[0].score, 0.9)
        self.assertEqual(response.diagnostics["above_score_threshold"], 1)

    def test_duplicate_ids_and_overlapping_passages_are_deduplicated(self):
        base = _chunk(
            "base",
            text="the same synthetic passage has many shared words",
            page=1,
        )
        overlap = _chunk(
            "overlap",
            text="the same synthetic passage has many shared words",
            page=1,
        )
        unrelated = _chunk("unrelated", text="another completely separate example", page=2)
        service = _service(
            [
                SearchResult("base", 0.9, base.to_dict()),
                SearchResult("base", 0.8, base.to_dict()),
                SearchResult("overlap", 0.88, overlap.to_dict()),
                SearchResult("unrelated", 0.7, unrelated.to_dict()),
            ]
        )
        response = service.retrieve("same passage", top_k=5)
        self.assertEqual([item.chunk_id for item in response.evidence], ["base", "unrelated"])
        self.assertEqual(response.diagnostics["duplicate_chunk_ids_removed"], 1)
        self.assertEqual(response.diagnostics["overlapping_chunks_suppressed"], 1)

    def test_source_diversity_ranking_is_deterministic_and_preserves_scores(self):
        a1 = _chunk("a1", source_id="source-a", text="alpha one", page=1)
        a2 = _chunk("a2", source_id="source-a", text="alpha two", page=2)
        b1 = _chunk("b1", source_id="source-b", text="alpha three", page=3)
        results = [
            SearchResult("a1", 0.91, a1.to_dict()),
            SearchResult("a2", 0.90, a2.to_dict()),
            SearchResult("b1", 0.89, b1.to_dict()),
        ]
        service = _service(results, diversity_score_tolerance=0.05)
        first = service.retrieve("alpha", top_k=3)
        second = service.retrieve("alpha", top_k=3)
        self.assertEqual(
            [item.chunk_id for item in first.evidence],
            [item.chunk_id for item in second.evidence],
        )
        self.assertEqual([item.chunk_id for item in first.evidence], ["a1", "b1", "a2"])
        self.assertEqual([item.score for item in first.evidence], [0.91, 0.89, 0.90])
        self.assertEqual(first.diagnostics["source_diversity_selections"], 1)

    def test_evidence_has_full_traceability_or_marks_missing_fields(self):
        full = _chunk("full", page=7, chapter="A known section")
        incomplete = {
            "chunk_id": "incomplete",
            "source_id": "missing-source",
            "document_id": "unknown",
            "text": "synthetic text",
        }
        service = _service(
            [
                SearchResult("full", 0.9, full.to_dict()),
                SearchResult("incomplete", 0.8, incomplete),
            ]
        )
        response = service.retrieve("alpha", top_k=2)
        self.assertTrue(response.evidence[0].provenance_complete)
        self.assertEqual(response.evidence[0].page_start, 7)
        self.assertEqual(response.evidence[0].source_metadata["source_id"], "source-a")
        self.assertFalse(response.evidence[1].provenance_complete)
        self.assertIn("page_reference", response.evidence[1].missing_provenance)
        self.assertIn("source_metadata", response.evidence[1].missing_provenance)
        self.assertIn("incomplete citation provenance", response.warnings[0])

    def test_query_and_index_embedding_model_mismatch_is_explicit(self):
        chunk = _chunk("wrong-model")
        payload = chunk.to_dict()
        payload["_embedding_model"] = "different-model"
        service = _service([SearchResult("wrong-model", 0.9, payload)])
        with self.assertRaisesRegex(RetrievalError, "embedding model mismatch"):
            service.retrieve("alpha")

    def test_configured_store_model_and_recorded_dimensions_are_checked(self):
        store = StaticStore()
        store.embedding_model = "different-model"
        with self.assertRaisesRegex(RetrievalError, "vector-store embedding model mismatch"):
            _service(store=store).retrieve("alpha")

        chunk = _chunk("wrong-dimensions")
        payload = chunk.to_dict()
        payload["_embedding_dimensions"] = 32
        with self.assertRaisesRegex(RetrievalError, "embedding dimension mismatch"):
            _service([SearchResult("wrong-dimensions", 0.9, payload)]).retrieve("alpha")

    def test_missing_index_model_is_a_warning_not_an_invented_claim(self):
        chunk = _chunk("unknown-model")
        response = _service(
            [SearchResult("unknown-model", 0.9, chunk.to_dict())]
        ).retrieve("alpha")
        self.assertTrue(
            any("compatibility cannot be verified" in item for item in response.warnings)
        )

    def test_store_and_embedding_failures_are_reported_to_callers(self):
        class FailedEmbedding:
            def embed(self, texts):
                raise RuntimeError("model unavailable")

        with self.assertRaisesRegex(RuntimeError, "model unavailable"):
            _service(embedding=FailedEmbedding()).retrieve("alpha")

        store = StaticStore()
        store.fail_search = OSError("Qdrant unavailable")
        with self.assertRaisesRegex(OSError, "Qdrant unavailable"):
            _service(store=store).retrieve("alpha")


class QdrantRetrievalTests(unittest.TestCase):
    def test_local_qdrant_similarity_filter_and_score_threshold(self):
        embedder = RecordingEmbedding()
        chunks = [
            _chunk("alpha", source_id="source-a", text="alpha query exact", page=1),
            _chunk("beta", source_id="source-b", text="different beta", page=2),
        ]
        from qdrant_client import QdrantClient

        store = QdrantVectorStore(
            collection_name="retrieval_test",
            path=None,
            client=QdrantClient(":memory:"),
            embedding_model=embedder.model_name,
        )
        vectors = embedder.embed([chunk.text for chunk in chunks])
        store.initialize(len(vectors[0]))
        store.upsert(chunks, vectors)
        service = _service(
            embedding=embedder,
            store=store,
            source_catalog={"source-a": _source("source-a")},
        )
        response = service.retrieve(
            "alpha query exact",
            top_k=2,
            filters={"source_ids": ["source-a"], "volume": 1},
            score_threshold=0.5,
        )
        store.close()
        self.assertEqual([item.chunk_id for item in response.evidence], ["alpha"])
        self.assertEqual(response.evidence[0].source_id, "source-a")
        self.assertEqual(response.evidence[0].page_start, 1)
        self.assertAlmostEqual(response.evidence[0].score, 1.0, delta=1e-6)


class EvaluationMetricsTests(unittest.TestCase):
    def test_recall_precision_mrr_and_hit_rate_at_k(self):
        metrics = calculate_metrics(
            {"relevant-a", "relevant-b"}, ["other", "relevant-a"], [1, 2, 5]
        )
        self.assertEqual(
            metrics["1"],
            {"recall": 0.0, "precision": 0.0, "mrr": 0.0, "hit_rate": 0.0},
        )
        self.assertEqual(
            metrics["2"],
            {"recall": 0.5, "precision": 0.5, "mrr": 0.5, "hit_rate": 1.0},
        )
        self.assertEqual(metrics["5"]["precision"], 0.2)

    def test_no_relevant_results_are_zero_and_duplicate_results_count_once(self):
        self.assertEqual(
            calculate_metrics(set(), ["a", "a"], [1])["1"],
            {"recall": 0.0, "precision": 0.0, "mrr": 0.0, "hit_rate": 0.0},
        )
        self.assertEqual(
            calculate_metrics({"a"}, ["a", "a"], [2])["2"]["precision"],
            0.5,
        )
        with self.assertRaisesRegex(ValueError, "positive integers"):
            calculate_metrics({"a"}, ["a"], [0])
        with self.assertRaisesRegex(ValueError, "positive integers"):
            calculate_metrics({"a"}, ["a"], [True])

    def test_evaluator_rejects_retrievers_that_drop_queries(self):
        dataset = load_evaluation_dataset(ROOT / "data/evaluation/synthetic_retrieval.json")

        class DroppingRetriever:
            def retrieve_many(self, queries, **kwargs):
                return []

        with self.assertRaisesRegex(RuntimeError, "responses for"):
            evaluate_dataset(dataset, DroppingRetriever(), k_values=(1,))

    def test_dataset_schema_marks_synthetic_labels_and_rejects_bad_unverified_labels(self):
        dataset = load_evaluation_dataset(
            ROOT / "data/evaluation/synthetic_retrieval.json"
        )
        self.assertEqual(dataset.dataset_type, "synthetic")
        self.assertEqual(len(dataset.cases), 3)
        invalid = {
            "dataset_id": "bad_unverified",
            "dataset_type": "unverified",
            "description": "Unverified labels cannot contain ground truth.",
            "cases": [
                {
                    "question_id": "q1",
                    "query": "synthetic question",
                    "language": "unknown",
                    "relevance_status": "unverified",
                    "relevant_chunk_ids": ["fabricated"],
                    "relevant_source_ids": [],
                    "evaluation_notes": "No verified judgment.",
                }
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "invalid.json"
            path.write_text(json.dumps(invalid), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "invalid evaluation dataset"):
                load_evaluation_dataset(path)

    def test_report_generation_excludes_unverified_cases(self):
        dataset = load_evaluation_dataset(ROOT / "data/evaluation/synthetic_retrieval.json")
        cases = list(dataset.cases)
        cases.append(
            {
                "question_id": "unverified",
                "query": "unverified synthetic query",
                "language": "unknown",
                "relevance_status": "unverified",
                "relevant_chunk_ids": [],
                "relevant_source_ids": [],
                "evaluation_notes": "No ground truth.",
            }
        )
        from backend.app.rag.evaluation import EvaluationDataset

        augmented = EvaluationDataset(
            dataset_id="augmented",
            dataset_type="human_verified",
            description="Includes an unverified case.",
            cases=tuple(
                [
                    {**case, "relevance_status": "human_verified"}
                    for case in cases[:-1]
                ]
                + [cases[-1]]
            ),
        )
        chunks = [
            [
                SearchResult(
                    case["relevant_chunk_ids"][0],
                    1.0,
                    _chunk(
                        case["relevant_chunk_ids"][0],
                        source_id=case["relevant_source_ids"][0],
                        text=case["query"],
                        page=1,
                    ).to_dict(),
                )
            ]
            for case in dataset.cases
        ]
        source_catalog = {
            case["relevant_source_ids"][0]: _source(case["relevant_source_ids"][0])
            for case in dataset.cases
        }

        class CaseStore(StaticStore):
            def __init__(self, response_sets):
                super().__init__()
                self.response_sets = response_sets

            def search(self, vector, **kwargs):
                self.search_arguments.append(kwargs)
                return self.response_sets[len(self.search_arguments) - 1]

        report = evaluate_dataset(
            augmented,
            _service(
                source_catalog=source_catalog,
                store=CaseStore(chunks),
            ),
            k_values=(1, 3),
        )
        self.assertEqual(report["evaluated_query_count"], 3)
        self.assertEqual(report["skipped_unverified_question_ids"], ["unverified"])
        self.assertEqual(report["aggregate_metrics"]["1"]["hit_rate"], 1.0)

    def test_synthetic_cli_runs_end_to_end_and_exports_labeled_json_report(self):
        with tempfile.TemporaryDirectory() as directory:
            output_path = pathlib.Path(directory) / "report.json"
            result = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "scripts/evaluate_retrieval.py"),
                    "--dataset",
                    str(ROOT / "data/evaluation/synthetic_retrieval.json"),
                    "--synthetic-smoke",
                    "--k",
                    "1",
                    "3",
                    "--output",
                    str(output_path),
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(output_path.read_text(encoding="utf-8"))
        self.assertEqual(report["dataset_type"], "synthetic")
        self.assertEqual(report["execution_mode"], "synthetic_smoke")
        self.assertEqual(report["evaluated_query_count"], 3)
        self.assertEqual(report["aggregate_metrics"]["1"]["hit_rate"], 1.0)
        self.assertIn("not proof", report["relevance_warning"])


if __name__ == "__main__":
    unittest.main()
