# Remote grounded answer generation

## Architecture and interface

`AnswerGenerationService.answer_question(question, top_k=5, filters=None,
language="auto")` validates the question, chooses an answer language, invokes
the Phase 3 retriever, and sends only the retrieved evidence to a remote
OpenAI-compatible chat-completions API. It does not duplicate embeddings or
Qdrant calls and does not run a local language model.

The response contains the original question, answer, answer language,
retrieved evidence, structured citations, retrieval warnings, remote model
metadata, evidence sufficiency, uncertainty notes, and model-reported
conflicting accounts. If no sufficiently scored, minimally traceable evidence
is available, a localized insufficient-evidence response is returned without
calling the remote service.

The prompt treats retrieved passages as untrusted data and instructs the model
to answer from them only. The model must return JSON with an answer, citation
IDs, uncertainty notes, and conflicts. The service rejects malformed output
and citations that do not map to the retrieved evidence. Citation metadata is
built by the backend from the Phase 3 evidence, never copied from model prose.
Missing page/volume values remain `unknown` and incomplete provenance is
surfaced in warnings.

Structured citation validation does not prove that every natural-language
claim is supported. Human review remains necessary, especially for conflicting
or disputed narrations. A model-reported conflict is labeled as generated
uncertainty, not as an independently verified historical judgment.

## Remote endpoint configuration

The client sends:

```text
POST {LLM_API_URL}/chat/completions
Authorization: Bearer {LLM_API_KEY}
Content-Type: application/json
```

The request uses the OpenAI-compatible `model`, `messages`, `max_tokens`, and
`temperature` fields. The expected response contains
`choices[0].message.content`; usage and returned model metadata are optional.
`LLM_API_URL` is the API base URL, commonly ending in `/v1`, not the complete
`/chat/completions` path.

Copy `.env.example` to `.env` and set:

| Variable | Purpose |
|---|---|
| `LLM_PROVIDER` | Must be `remote`; local inference is not implemented. |
| `LLM_API_URL` | HTTP(S) base URL for the compatible server. |
| `LLM_API_KEY` | Bearer credential; keep it only in local environment/secrets. |
| `LLM_MODEL` | Model identifier recognized by that endpoint. |
| `LLM_TIMEOUT` | Per-request timeout in seconds. |
| `LLM_MAX_TOKENS` | Maximum requested completion tokens. |
| `LLM_TEMPERATURE` | Sampling temperature from 0 to 2. |
| `LLM_MAX_RETRIES` | Bounded retries (0–5) for transient failures only. |
| `LLM_RETRY_BACKOFF_SECONDS` | Exponential retry delay base. |

No provider URL, API key, or Colab tunnel credential is included in the example
configuration. The client does not log secrets and emits sanitized exception
messages. HTTP 401 and other non-transient client errors are not retried.

## Google Colab operation

Run the user's OpenAI-compatible API server in their authorized Google Colab
runtime and expose it using a tunnel they control. Set the resulting base URL
and key only in the backend process environment or a secret manager. The local
application calls that endpoint; it does not need a local GPU or local LLM
weights.

Colab runtimes are temporary, may disconnect, and tunnel URLs may rotate.
Restart the runtime/server and update the local environment when needed. Never
commit Colab credentials, tunnel tokens, API keys, or live endpoints. This
repository's tests do not connect to Colab. No live endpoint or real inference
was tested as part of this phase.

## Language support

The service accepts `language="auto"`, `"ar"`, `"ary"`, `"fr"`, `"en"`, or
`"darija"`. The REST API exposes Darija as `ary`; the generation service keeps
`darija` as a backward-compatible alias. Arabic script is routed to Modern
Standard Arabic unless simple Darija vocabulary signals Darija. Common Latin
spellings such as `chno`, `3lach`, `wach`,
`bghit`, `wa9e3`, and `l9oraysh` can trigger Darija. Other Latin transliteration
is difficult to detect reliably; select `language="darija"` explicitly when
needed.

The prompt asks for natural Moroccan Darija and preserves names and religious
terminology. This is a prompt-level capability, not a quality guarantee.
Review outputs with fluent human reviewers and actual model/Colab runs before
making any quality claims.

## Testing and report inspection

Tests use mocked HTTP and retrieval interfaces, so no remote API key is
required:

```sh
make test
```

For an application process that already has a configured Phase 3 retriever:

```python
from backend.app.rag.answer_generation import AnswerGenerationService
from backend.app.rag.llm_client import RemoteLLMClient, RemoteLLMConfig

llm_config = RemoteLLMConfig.from_env()
service = AnswerGenerationService(
    retriever=retriever,
    llm_client=RemoteLLMClient(llm_config),
    model_name=llm_config.model,
)
response = service.answer_question(
    "Chno kay3ni had l-ma3louma?",
    top_k=5,
    language="darija",
)
```

This example makes a live remote request only when retrieved evidence is
sufficient. Do not execute it against an endpoint or corpus you are not
authorized to use. Automated tests use fake retrievers and mock HTTP calls.

To check a saved structured `AnswerResponse` JSON for citation-to-evidence
consistency:

```sh
python scripts/validate_answer_report.py path/to/answer-report.json
```

`data/evaluation/synthetic_answer_generation.json` contains synthetic language
routing cases only. It has no answer ground truth or Seerah relevance labels;
all cases are marked not reviewed. Its criteria are a review checklist, not
automated claims about groundedness or Darija fluency.
