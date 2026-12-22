from __future__ import annotations

from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import jsonschema

from backend.app.rag.answer_generation import (
    AnswerGenerationError,
    AnswerGenerationService,
    SYSTEM_PROMPT,
    detect_answer_language,
)
from backend.app.rag.llm_client import (
    ChatCompletion,
    LLMClientError,
    LLMClientTimeoutError,
    RemoteLLMClient,
    RemoteLLMConfig,
)
from backend.app.rag.retrieval import Evidence, RetrievalResponse
from scripts.validate_answer_report import validate_answer_report


def _evidence(
    chunk_id="chunk-1",
    source_id="source-1",
    *,
    score=0.9,
    complete=True,
    page_start=12,
    page_end=12,
    volume=1,
):
    return Evidence(
        chunk_id=chunk_id,
        source_id=source_id,
        document_id="document-1",
        title="Synthetic fixture title",
        author="Synthetic fixture author",
        chapter="Synthetic section",
        volume=volume,
        page_start=page_start,
        page_end=page_end,
        text="Fictional test passage, not a Seerah quotation.",
        score=score,
        reliability_status="not_assessed",
        source_type="modern_research_educational_references",
        source_metadata={"source_id": source_id},
        provenance_complete=complete,
        missing_provenance=() if complete else ("page_reference",),
        rank=1,
    )


def _retrieval(evidence=None, warnings=()):
    return RetrievalResponse(
        original_query="test question",
        normalized_query="test question",
        configuration={"top_k": 5},
        evidence=tuple(evidence or ()),
        diagnostics={"returned_results": len(evidence or ())},
        warnings=tuple(warnings),
    )


class FakeRetriever:
    def __init__(self, response=None, error=None):
        self.response = response or _retrieval([_evidence()])
        self.error = error
        self.calls = []

    def retrieve(self, question, top_k=5, filters=None, score_threshold=None):
        self.calls.append(
            {
                "question": question,
                "top_k": top_k,
                "filters": filters,
                "score_threshold": score_threshold,
            }
        )
        if self.error:
            raise self.error
        return self.response


class FakeChatClient:
    def __init__(self, content=None, error=None):
        self.content = content or json.dumps(
            {
                "answer": "A test summary supported by the passage [E1].",
                "citation_ids": ["E1"],
                "uncertainty_notes": [],
                "conflicting_accounts": [],
            }
        )
        self.error = error
        self.messages = None

    def complete(self, messages):
        self.messages = messages
        if self.error:
            raise self.error
        return ChatCompletion(
            content=self.content,
            model="test-credential-placeholder",
            usage={"total_tokens": 20, "api_key": "test-credential-placeholder"},
        )


def _service(*, response=None, content=None, evidence=None, client=None, score=0.9):
    selected_response = response
    if selected_response is None:
        selected_evidence = evidence if evidence is not None else [_evidence(score=score)]
        selected_response = _retrieval(selected_evidence)
    retriever = FakeRetriever(selected_response)
    llm_client = client or FakeChatClient(content)
    return AnswerGenerationService(
        retriever=retriever,
        llm_client=llm_client,
        model_name="configured-fixture-model",
    ), retriever, llm_client


class RemoteClientTests(unittest.TestCase):
    def setUp(self):
        self.config = RemoteLLMConfig(
            api_url="https://colab.example/v1",
            api_key="test-credential-placeholder",
            model="fixture-model",
            timeout=3,
            max_tokens=333,
            temperature=0.4,
            max_retries=1,
            retry_backoff_seconds=0,
        )

    @staticmethod
    def _response(payload):
        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return None

            def read(self):
                return payload

        return FakeResponse()

    def test_posts_openai_compatible_chat_request_with_configured_values(self):
        client = RemoteLLMClient(self.config)
        with patch(
            "backend.app.rag.llm_client.urlopen",
            return_value=self._response(
                json.dumps(
                    {
                        "model": "fixture-model",
                        "choices": [{"message": {"content": "ok"}}],
                        "usage": {"total_tokens": 4},
                    }
                ).encode(),
            ),
        ) as open_url:
            completion = client.complete([{"role": "user", "content": "hi"}])
        request = open_url.call_args.args[0]
        body = json.loads(request.data)
        self.assertEqual(request.full_url, "https://colab.example/v1/chat/completions")
        self.assertEqual(request.get_header("Authorization"), "Bearer test-credential-placeholder")
        self.assertEqual(body["model"], "fixture-model")
        self.assertEqual(body["max_tokens"], 333)
        self.assertEqual(body["temperature"], 0.4)
        self.assertEqual(completion.content, "ok")
        self.assertEqual(completion.usage["total_tokens"], 4)

    def test_environment_configuration_is_validated_and_provider_agnostic(self):
        values = {
            "LLM_PROVIDER": "remote",
            "LLM_API_URL": "https://example.invalid/v1",
            "LLM_API_KEY": "test-credential-placeholder",
            "LLM_MODEL": "custom-compatible-model",
            "LLM_TIMEOUT": "24",
            "LLM_MAX_TOKENS": "456",
            "LLM_TEMPERATURE": "0.7",
            "LLM_MAX_RETRIES": "3",
        }
        with patch.dict(os.environ, values, clear=False):
            config = RemoteLLMConfig.from_env()
        self.assertEqual(config.model, "custom-compatible-model")
        self.assertEqual(config.timeout, 24)
        self.assertEqual(config.max_tokens, 456)
        self.assertEqual(config.temperature, 0.7)
        self.assertEqual(config.max_retries, 3)
        with self.assertRaisesRegex(ValueError, "LLM_API_KEY"):
            RemoteLLMConfig(
                api_url="https://example.invalid",
                api_key="",
                model="fixture",
            ).validate()
        with self.assertRaisesRegex(ValueError, "header characters"):
            RemoteLLMConfig(
                api_url="https://example.invalid",
                api_key="fixture\nsecret",
                model="fixture",
            ).validate()
        with self.assertRaisesRegex(ValueError, "LLM_TEMPERATURE"):
            RemoteLLMConfig(
                api_url="https://example.invalid",
                api_key="test-credential-placeholder",
                model="fixture",
                temperature=float("nan"),
            ).validate()
        with self.assertRaisesRegex(ValueError, "without credentials"):
            RemoteLLMConfig(
                api_url="https://user:pass@example.invalid",
                api_key="test-credential-placeholder",
                model="fixture",
            ).validate()

    def test_transient_http_failure_retries_a_bounded_number_of_times(self):
        client = RemoteLLMClient(self.config)
        transient = HTTPError(
            self.config.endpoint,
            503,
            "temporary failure",
            hdrs=None,
            fp=BytesIO(b"private server detail"),
        )
        response = self._response(
            b'{"choices":[{"message":{"content":"ok"}}]}'
        )
        with (
            patch("backend.app.rag.llm_client.urlopen", side_effect=[transient, response]) as call,
            patch("backend.app.rag.llm_client.time.sleep"),
        ):
            self.assertEqual(client.complete([{"role": "user", "content": "hi"}]).content, "ok")
        self.assertEqual(call.call_count, 2)

    def test_auth_failure_is_not_retried_and_never_exposes_credentials(self):
        client = RemoteLLMClient(self.config)
        failure = HTTPError(
            self.config.endpoint,
            401,
            "unauthorized",
            hdrs=None,
            fp=BytesIO(b"test-credential-placeholder"),
        )
        with (
            patch("backend.app.rag.llm_client.urlopen", side_effect=failure) as call,
            patch("backend.app.rag.llm_client.time.sleep") as sleep,
        ):
            with self.assertRaises(LLMClientError) as caught:
                client.complete([{"role": "user", "content": "hi"}])
        self.assertEqual(call.call_count, 1)
        sleep.assert_not_called()
        self.assertNotIn("test-credential-placeholder", str(caught.exception))

        bad_request = HTTPError(
            self.config.endpoint,
            400,
            "bad request",
            hdrs=None,
            fp=BytesIO(b"private details"),
        )
        with patch(
            "backend.app.rag.llm_client.urlopen",
            side_effect=bad_request,
        ) as call:
            with self.assertRaisesRegex(LLMClientError, "HTTP 400"):
                client.complete([{"role": "user", "content": "hi"}])
        self.assertEqual(call.call_count, 1)

    def test_connection_errors_are_redacted_and_retried_only_to_limit(self):
        client = RemoteLLMClient(self.config)
        with (
            patch(
                "backend.app.rag.llm_client.urlopen",
                side_effect=URLError(ConnectionError("test-credential-placeholder")),
            ) as call,
            patch("backend.app.rag.llm_client.time.sleep"),
        ):
            with self.assertRaises(LLMClientError) as caught:
                client.complete([{"role": "user", "content": "hi"}])
        self.assertEqual(call.call_count, 2)
        self.assertNotIn("test-credential-placeholder", str(caught.exception))

        with patch(
            "backend.app.rag.llm_client.urlopen",
            side_effect=URLError("non-transient-url-configuration"),
        ) as invalid_url:
            with self.assertRaisesRegex(LLMClientError, "connection failure"):
                client.complete([{"role": "user", "content": "hi"}])
        self.assertEqual(invalid_url.call_count, 1)

    def test_timeout_and_exhausted_transient_http_errors_are_bounded(self):
        client = RemoteLLMClient(self.config)
        with (
            patch(
                "backend.app.rag.llm_client.urlopen",
                side_effect=TimeoutError("test-credential-placeholder"),
            ) as call,
            patch("backend.app.rag.llm_client.time.sleep"),
        ):
            with self.assertRaisesRegex(LLMClientError, "timeout after 2 attempts") as caught:
                client.complete([{"role": "user", "content": "hi"}])
        self.assertEqual(call.call_count, 2)
        self.assertNotIn("test-credential-placeholder", str(caught.exception))

        with (
            patch(
                "backend.app.rag.llm_client.urlopen",
                side_effect=HTTPError(
                    self.config.endpoint,
                    429,
                    "rate limited",
                    hdrs=None,
                    fp=BytesIO(b"private"),
                ),
            ) as rate_limited,
            patch("backend.app.rag.llm_client.time.sleep"),
        ):
            with self.assertRaisesRegex(LLMClientError, "status 429"):
                client.complete([{"role": "user", "content": "hi"}])
        self.assertEqual(rate_limited.call_count, 2)

        with (
            patch(
                "backend.app.rag.llm_client.urlopen",
                side_effect=HTTPError(
                    self.config.endpoint,
                    504,
                    "gateway timeout",
                    hdrs=None,
                    fp=BytesIO(b"private"),
                ),
            ),
            patch("backend.app.rag.llm_client.time.sleep"),
        ):
            with self.assertRaisesRegex(LLMClientTimeoutError, "status 504"):
                client.complete([{"role": "user", "content": "hi"}])

    def test_invalid_json_and_malformed_response_are_explicit_errors(self):
        client = RemoteLLMClient(self.config)
        for body, expected in (
            (b"not-json", "invalid JSON"),
            (b'{"choices":[]}', "no valid choices"),
            (b'{"choices":[{"message":{"content":null}}]}', "no text content"),
        ):
            with self.subTest(body=body), patch(
                "backend.app.rag.llm_client.urlopen",
                return_value=self._response(body),
            ):
                with self.assertRaisesRegex(LLMClientError, expected):
                    client.complete([{"role": "user", "content": "hi"}])
        with self.assertRaisesRegex(ValueError, "valid roles"):
            client.complete([{"role": "tool", "content": "not supported"}])

    def test_api_key_echo_in_remote_content_is_rejected_without_leaking_it(self):
        client = RemoteLLMClient(self.config)
        body = json.dumps(
            {
                "choices": [
                    {
                        "message": {
                            "content": f"echoed {self.config.api_key}",
                        }
                    }
                ]
            }
        ).encode()
        with patch(
            "backend.app.rag.llm_client.urlopen",
            return_value=self._response(body),
        ):
            with self.assertRaises(LLMClientError) as caught:
                client.complete([{"role": "user", "content": "hi"}])
        self.assertNotIn(self.config.api_key, str(caught.exception))


class AnswerGenerationTests(unittest.TestCase):
    def test_arabic_french_arabic_darija_and_latin_darija_language_detection(self):
        self.assertEqual(detect_answer_language("كيف حالك؟"), "ar")
        self.assertEqual(detect_answer_language("شنو وقع؟"), "darija")
        self.assertEqual(detect_answer_language("Pourquoi cette question ?"), "fr")
        self.assertEqual(detect_answer_language("Chno wa9e3 f test ?"), "darija")

    def test_arabic_question_returns_only_traceable_structured_citation(self):
        service, retriever, client = _service()
        response = service.answer_question("  سؤال عربي  ", top_k=2)
        user_payload = json.loads(client.messages[1]["content"])
        self.assertEqual(response.original_question, "  سؤال عربي  ")
        self.assertEqual(retriever.calls[0]["question"], "سؤال عربي")
        self.assertEqual(response.answer_language, "ar")
        self.assertEqual(retriever.calls[0]["top_k"], 2)
        self.assertEqual(user_payload["answer_language"], "ar")
        self.assertIn("evidence_id", user_payload["evidence"][0])
        self.assertEqual(response.citations[0].evidence_id, "E1")
        self.assertEqual(response.citations[0].chunk_id, "chunk-1")
        self.assertEqual(response.citations[0].page_start, 12)
        self.assertTrue(response.evidence_sufficient)
        self.assertEqual(response.to_dict()["evidence"][0]["evidence_id"], "E1")
        self.assertEqual(
            response.generation_metadata,
            {
                "provider": "remote",
                "model": "configured-fixture-model",
                "status": "completed",
                "usage": {"total_tokens": 20},
            },
        )
        self.assertNotIn("test-credential-placeholder", json.dumps(response.to_dict()))

    def test_french_and_darija_prompts_and_explicit_language_override(self):
        service_fr, _, client_fr = _service()
        self.assertEqual(
            service_fr.answer_question("Question en français").answer_language,
            "fr",
        )
        self.assertEqual(
            json.loads(client_fr.messages[1]["content"])["answer_language_name"],
            "French",
        )
        service_darija, _, client_darija = _service()
        self.assertEqual(
            service_darija.answer_question("Chno kay3ni test ?").answer_language,
            "darija",
        )
        self.assertIn("Moroccan Darija", client_darija.messages[0]["content"])
        service_override, _, client_override = _service()
        self.assertEqual(
            service_override.answer_question("Question française", language="ar").answer_language,
            "ar",
        )
        self.assertEqual(json.loads(client_override.messages[1]["content"])["answer_language"], "ar")

    def test_latin_transliterated_darija_generation_instruction_is_explicit(self):
        service, _, client = _service()
        service.answer_question("3lach l9oraysh ?", language="darija")
        self.assertIn("Latin-transliterated Moroccan Darija", client.messages[0]["content"])
        self.assertIn("numerals such as 3, 7, and 9", client.messages[0]["content"])

    def test_insufficient_or_weak_evidence_skips_remote_call(self):
        service, _, client = _service(evidence=[])
        response = service.answer_question("ما معنى؟")
        self.assertFalse(response.evidence_sufficient)
        self.assertEqual(response.generation_metadata["status"], "skipped_insufficient_evidence")
        self.assertIsNone(client.messages)
        self.assertIn("لا توفر أدلة كافية", response.answer)

        service_weak, _, weak_client = _service(evidence=[_evidence(score=0.1)])
        self.assertFalse(service_weak.answer_question("question").evidence_sufficient)
        self.assertIsNone(weak_client.messages)

    def test_only_sufficient_evidence_is_sent_and_labels_stay_traceable(self):
        content = json.dumps(
            {
                "answer": "Supported by the supplied evidence [E2].",
                "citation_ids": ["E2"],
                "uncertainty_notes": [],
                "conflicting_accounts": [],
            }
        )
        service, _, client = _service(
            evidence=[
                _evidence("weak", score=0.1),
                _evidence("good", source_id="source-good", score=0.9),
            ],
            content=content,
        )
        response = service.answer_question("question")
        payload = json.loads(client.messages[1]["content"])
        self.assertEqual(len(response.evidence), 2)
        self.assertEqual(len(payload["evidence"]), 1)
        self.assertEqual(payload["evidence"][0]["evidence_id"], "E2")
        self.assertEqual(response.citations[0].chunk_id, "good")
        self.assertEqual(response.to_dict()["evidence"][1]["evidence_id"], "E2")
        self.assertTrue(any("excluded from generation" in item for item in response.retrieval_warnings))

    def test_missing_page_and_volume_are_not_fabricated_in_citation(self):
        incomplete = _evidence(
            complete=False,
            page_start="unknown",
            page_end="unknown",
            volume="unknown",
        )
        service, _, client = _service(evidence=[incomplete])
        response = service.answer_question("question")
        self.assertTrue(response.evidence_sufficient)
        self.assertIsNotNone(client.messages)
        self.assertEqual(response.citations[0].page_start, "unknown")
        self.assertEqual(response.citations[0].volume, "unknown")
        self.assertTrue(any("metadata is unavailable" in item for item in response.retrieval_warnings))

        no_traceability = _evidence(chunk_id="unknown", source_id="unknown")
        no_trace_service, _, no_trace_client = _service(evidence=[no_traceability])
        no_trace_response = no_trace_service.answer_question("question")
        self.assertFalse(no_trace_response.evidence_sufficient)
        self.assertIsNone(no_trace_client.messages)

    def test_conflicting_sources_and_uncertainty_are_returned(self):
        content = json.dumps(
            {
                "answer": "The evidence does not settle the point [E1] [E2].",
                "citation_ids": ["E1", "E2"],
                "uncertainty_notes": ["The accounts differ."],
                "conflicting_accounts": ["The supplied passages report different details."],
            }
        )
        service, _, _ = _service(
            evidence=[
                _evidence("chunk-a", "source-a"),
                _evidence("chunk-b", "source-b"),
            ],
            content=content,
        )
        response = service.answer_question("question")
        self.assertEqual(len(response.citations), 2)
        self.assertEqual(len(response.conflicting_source_warnings), 1)
        self.assertTrue(any("conflicting" in item for item in response.retrieval_warnings))
        self.assertEqual(response.uncertainty_warnings, ("The accounts differ.",))

    def test_invalid_questions_languages_and_unknown_citations_fail(self):
        service, _, _ = _service()
        for question in ("", " \t ", None, "bad\x00input"):
            with self.subTest(question=question), self.assertRaises(ValueError):
                service.answer_question(question)
        with self.assertRaisesRegex(ValueError, "language must"):
            service.answer_question("question", language="de")
        with self.assertRaisesRegex(ValueError, "language must"):
            service.answer_question("question", language=[])

        invalid = json.dumps(
            {
                "answer": "Unsupported citation [E99].",
                "citation_ids": ["E99"],
                "uncertainty_notes": [],
                "conflicting_accounts": [],
            }
        )
        bad_service, _, _ = _service(content=invalid)
        with self.assertRaisesRegex(AnswerGenerationError, "unknown evidence"):
            bad_service.answer_question("question")
        malformed_ref = json.dumps(
            {
                "answer": "Unsupported citation [E0].",
                "citation_ids": ["E1"],
                "uncertainty_notes": [],
                "conflicting_accounts": [],
            }
        )
        malformed_service, _, _ = _service(content=malformed_ref)
        with self.assertRaisesRegex(AnswerGenerationError, "invalid evidence reference"):
            malformed_service.answer_question("question")

    def test_malformed_model_answer_and_retrieval_errors_are_not_hidden(self):
        invalid = json.dumps(
            {
                "answer": "No structured citation.",
                "citation_ids": [],
                "uncertainty_notes": [],
                "conflicting_accounts": [],
            }
        )
        service, _, _ = _service(content=invalid)
        with self.assertRaisesRegex(AnswerGenerationError, "omitted evidence citations"):
            service.answer_question("question")
        broken_retriever = FakeRetriever(error=RuntimeError("retrieval unavailable"))
        failed_service = AnswerGenerationService(
            retriever=broken_retriever,
            llm_client=FakeChatClient(),
            model_name="fixture",
        )
        with self.assertRaisesRegex(RuntimeError, "retrieval unavailable"):
            failed_service.answer_question("question")

    def test_answer_report_validator_checks_citation_traceability(self):
        service, _, _ = _service()
        report = service.answer_question("question").to_dict()
        self.assertEqual(validate_answer_report(report), [])
        report["citations"][0]["page_start"] = 999
        self.assertTrue(any("page_start" in error for error in validate_answer_report(report)))
        report["citations"][0]["page_start"] = 12
        report["answer"] = "Claim with an unknown citation [E9]."
        self.assertTrue(
            any("untraceable evidence reference" in error for error in validate_answer_report(report))
        )

    def test_answer_report_cli_accepts_a_traceable_response(self):
        service, _, _ = _service()
        report = service.answer_question("question").to_dict()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "answer.json"
            path.write_text(json.dumps(report), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(ROOT / "scripts/validate_answer_report.py"), str(path)],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("resolve to the supplied retrieved evidence", result.stdout)

    def test_synthetic_darija_dataset_matches_schema_and_has_no_ground_truth(self):
        dataset_path = ROOT / "data/evaluation/synthetic_answer_generation.json"
        schema_path = ROOT / "data/evaluation/answer-generation.schema.json"
        dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator(schema).validate(dataset)
        self.assertEqual(len(dataset["cases"]), 6)
        self.assertEqual(
            {case["expected_response_language"] for case in dataset["cases"]},
            {"ar", "ary", "fr", "en", "darija"},
        )
        self.assertTrue(all(not case["relevant_evidence_ids"] for case in dataset["cases"]))
        self.assertTrue(all(case["human_review_status"] == "not_reviewed" for case in dataset["cases"]))


if __name__ == "__main__":
    unittest.main()
