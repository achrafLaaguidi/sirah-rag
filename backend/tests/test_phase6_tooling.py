from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend.app.rag.evaluation import load_evaluation_dataset
from scripts.inspect_corpus import collect_artifact_stats
from scripts.validate_live_api import (
    _conversation_sequence_error,
    _validate_citations,
    main as validate_live_api,
    validate_local_base_url,
)
from scripts.validate_source_catalog import validate_catalog


ROOT = Path(__file__).resolve().parents[2]


class Phase6CatalogAndToolingTests(unittest.TestCase):
    def test_catalog_records_eight_unverified_manual_access_candidates(self) -> None:
        import yaml

        catalog_path = ROOT / "data/sources/source_catalog.yaml"
        self.assertEqual(validate_catalog(catalog_path), [])
        catalog = yaml.safe_load(catalog_path.read_text(encoding="utf-8"))
        self.assertEqual(len(catalog["sources"]), 8)
        for source in catalog["sources"]:
            with self.subTest(source_id=source["source_id"]):
                acquisition = source["acquisition"]
                self.assertEqual(
                    acquisition["download_status"],
                    "requires_manual_access",
                )
                self.assertIsNone(acquisition["local_file"])
                self.assertEqual(acquisition["edition_match"], "unknown")
                self.assertEqual(source["copyright_status"], "not_verified")
                self.assertNotEqual(source["verification_status"], "rights_verified")

    def test_live_api_url_validator_restricts_to_loopback(self) -> None:
        self.assertEqual(
            validate_local_base_url("http://127.0.0.1:8000/"),
            "http://127.0.0.1:8000",
        )
        self.assertEqual(
            validate_local_base_url("https://localhost:8000"),
            "https://localhost:8000",
        )
        for url in (
            "https://api.example.test",
            "http://user:password@localhost:8000",
            "http://localhost:8000?token=secret",
            "ftp://localhost:8000",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                validate_local_base_url(url)

    def test_citation_validator_requires_traceable_structured_quotes(self) -> None:
        valid = [
            {
                "evidence_id": "E1",
                "chunk_id": "chunk-1",
                "source_id": "source-1",
                "document_id": "document-1",
                "quote": "Retrieved passage",
            }
        ]
        self.assertEqual(_validate_citations(valid), (True, valid))
        invalid = [dict(valid[0], evidence_id="E0")]
        self.assertFalse(_validate_citations(invalid)[0])
        self.assertFalse(_validate_citations([None])[0])

    def test_live_evaluation_requires_ordered_followup_turns(self) -> None:
        cases = [
            {"question_id": "q1", "conversation_group": "darija", "turn_index": 1},
            {"question_id": "q2", "conversation_group": "darija", "turn_index": 2},
        ]
        self.assertIsNone(_conversation_sequence_error(cases))
        cases[1]["turn_index"] = 3
        self.assertIn("expected 2, got 3", _conversation_sequence_error(cases))

    def test_evaluation_schema_accepts_followup_turn_metadata(self) -> None:
        dataset = {
            "dataset_id": "live_followup",
            "dataset_type": "unverified",
            "description": "Synthetic schema fixture; not a historical evaluation.",
            "cases": [
                {
                    "question_id": "turn_1",
                    "query": "first question",
                    "language": "ary",
                    "conversation_group": "darija_session",
                    "turn_index": 1,
                    "relevance_status": "unverified",
                    "relevant_chunk_ids": [],
                    "relevant_source_ids": [],
                    "evaluation_notes": "Schema fixture only; not a Seerah judgment.",
                },
                {
                    "question_id": "turn_2",
                    "query": "follow-up question",
                    "language": "ary",
                    "conversation_group": "darija_session",
                    "turn_index": 2,
                    "relevance_status": "unverified",
                    "relevant_chunk_ids": [],
                    "relevant_source_ids": [],
                    "evaluation_notes": "Schema fixture only; not a Seerah judgment.",
                },
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "dataset.json"
            path.write_text(json.dumps(dataset), encoding="utf-8")
            loaded = load_evaluation_dataset(path)
            self.assertEqual(loaded.cases[1]["turn_index"], 2)

            del dataset["cases"][1]["turn_index"]
            path.write_text(json.dumps(dataset), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "turn_index"):
                load_evaluation_dataset(path)

    def test_live_api_runner_reuses_conversation_for_followup_and_cleans_up(self) -> None:
        dataset = {
            "dataset_id": "live_followup",
            "dataset_type": "human_verified",
            "description": "Mocked HTTP contract test; not historical evaluation.",
            "cases": [
                {
                    "question_id": "turn_1",
                    "query": "first question",
                    "language": "ary",
                    "conversation_group": "darija_session",
                    "turn_index": 1,
                    "relevance_status": "human_verified",
                    "relevant_chunk_ids": ["chunk-1"],
                    "relevant_source_ids": ["source-1"],
                    "evaluation_notes": "Mocked tooling test only.",
                },
                {
                    "question_id": "turn_2",
                    "query": "follow-up question",
                    "language": "ary",
                    "conversation_group": "darija_session",
                    "turn_index": 2,
                    "relevance_status": "human_verified",
                    "relevant_chunk_ids": ["chunk-2"],
                    "relevant_source_ids": ["source-1"],
                    "evaluation_notes": "Mocked tooling test only.",
                },
            ],
        }
        citation = {
            "evidence_id": "E1",
            "chunk_id": "chunk-1",
            "source_id": "source-1",
            "document_id": "document-1",
            "quote": "Retrieved passage",
        }

        class FakeResponse:
            status_code = 200

            def raise_for_status(self) -> None:
                return None

            def json(self) -> dict:
                return {
                    "conversation_id": "conversation-1",
                    "answer": "Grounded test response",
                    "status": "answered",
                    "retrieval": {"results_count": 1, "warnings": []},
                    "citations": [citation],
                }

        class FakeClient:
            def __init__(self, timeout: float) -> None:
                self.requests: list[dict] = []
                self.deleted: list[str] = []

            def __enter__(self):
                return self

            def __exit__(self, *args) -> None:
                return None

            def post(self, url: str, *, json: dict) -> FakeResponse:
                self.requests.append(json)
                return FakeResponse()

            def delete(self, url: str) -> FakeResponse:
                self.deleted.append(url)
                response = FakeResponse()
                response.status_code = 204
                return response

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dataset_path = root / "evaluation.json"
            dataset_path.write_text(json.dumps(dataset), encoding="utf-8")
            output_path = root / "report.json"
            fake_client = FakeClient(timeout=210)
            with patch(
                "scripts.validate_live_api.httpx.Client",
                return_value=fake_client,
            ):
                result = validate_live_api(
                    [
                        "--dataset",
                        str(dataset_path),
                        "--base-url",
                        "http://127.0.0.1:8000",
                        "--output",
                        str(output_path),
                    ]
                )
            report = json.loads(output_path.read_text(encoding="utf-8"))
        self.assertEqual(result, 0)
        self.assertNotIn("conversation_id", fake_client.requests[0])
        self.assertEqual(
            fake_client.requests[1]["conversation_id"],
            "conversation-1",
        )
        self.assertEqual(len(fake_client.deleted), 1)
        self.assertTrue(report["results"][0]["citation_valid"])
        self.assertTrue(report["results"][1]["conversation_deleted"])

    def test_corpus_stats_count_chunks_and_document_reports(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            chunks_dir = root / "chunks"
            reports_dir = root / "reports"
            chunks_dir.mkdir()
            reports_dir.mkdir()
            (chunks_dir / "doc.jsonl").write_text(
                "\n".join(
                    json.dumps(
                        {
                            "source_id": "source-1",
                            "document_id": "document-1",
                        }
                    )
                    for _ in range(2)
                )
                + "\n",
                encoding="utf-8",
            )
            (reports_dir / "doc.json").write_text(
                json.dumps(
                    {
                        "status": "complete",
                        "source_id": "source-1",
                        "document_id": "document-1",
                        "format": "pdf",
                        "page_count": 12,
                        "chunk_count": 2,
                        "embedding_dimensions": 1024,
                        "embedding_model": "BAAI/bge-m3",
                    }
                ),
                encoding="utf-8",
            )
            stats = collect_artifact_stats(chunks_dir, reports_dir)

        self.assertEqual(stats["document_count"], 1)
        self.assertEqual(stats["page_count_from_reports"], 12)
        self.assertEqual(stats["chunk_count"], 2)
        self.assertEqual(stats["chunks_by_source_id"], {"source-1": 2})

    def test_corpus_stats_reject_malformed_chunk_records(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            chunks_dir = Path(directory) / "chunks"
            chunks_dir.mkdir()
            (chunks_dir / "bad.jsonl").write_text("{}\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "lacks source/document ID"):
                collect_artifact_stats(chunks_dir, Path(directory) / "reports")


if __name__ == "__main__":
    unittest.main()
