# Backend REST API

## Overview

The API is a thin HTTP layer over the existing Phase 3 retrieval and Phase 4
grounded answer-generation services:

```text
HTTP request -> request validation -> existing retrieval and answer service
             -> evidence-backed citations -> typed HTTP response
```

It does not implement a second retriever or generator. Similarity scores and
traceable citations do not establish that a historical narration is authentic
or correct; human review remains necessary.

## Local startup

Install the lightweight project dependencies and configure remote LLM settings
in the process environment or a local, untracked `.env` file:

```sh
python3 -m pip install -r requirements.txt
uvicorn backend.app.api.main:app --host 127.0.0.1 --port 8000
```

The API does not download BGE-M3 weights at startup. Remote Shamela MCP retrieval is the default provider; set `RETRIEVAL_PROVIDER=qdrant` to opt into local/remote Qdrant retrieval. Shamela mode does not load BGE-M3 or require a Qdrant index. Qdrant mode loads query embeddings only when a chat request needs retrieval. Both modes require a valid OpenAI-compatible remote LLM endpoint for answer generation. Health
status never includes endpoint credentials or keys.

Interactive OpenAPI documentation is available at `/docs`, ReDoc at `/redoc`,
and the schema at `/openapi.json`. The browser client is served separately at `http://localhost:3000`, included in the default CORS origin. Set `API_CORS_ORIGINS` to the exact frontend origin if it differs.

## Endpoints

### `GET /health`

Returns API status/version and booleans indicating whether the configured
retrieval index is available and remote LLM configuration is present. The route
can report the API as responsive while either dependency is unavailable. It
never returns keys, tokens, or provider URLs.

### `POST /api/v1/chat`

Example request:

```json
{
  "question": "What were the main events of the Hijrah?",
  "language": "en",
  "conversation_id": null,
  "top_k": 5
}
```

Supported `language` codes are:

| Code | Requested answer language |
|---|---|
| `ar` | Modern Standard Arabic |
| `ary` | Moroccan Darija |
| `fr` | French |
| `en` | English |

If omitted, the language defaults to `API_DEFAULT_LANGUAGE` (`en` by default).
The selected code is passed directly to the existing generation service.
Questions must contain non-whitespace text and be no longer than 4096
characters. `top_k` defaults to 5 and is bounded to 1–20. A new random
conversation ID is returned when one is omitted;
provided IDs must already exist in this process's memory.

Response status is `answered` or `insufficient_evidence`. Citations include
source/document/chunk identifiers, available page and volume information,
retrieved quote text, score, and provenance completeness. Missing location
metadata stays unknown in the existing evidence representation; the API does
not invent references. The retrieval count includes returned evidence even if
the generator does not cite every result.

The following illustrative response uses synthetic IDs and text only; it is
not a real source citation:

```json
{
  "conversation_id": "generated-opaque-id",
  "answer": "A test answer supported by the supplied passage [E1].",
  "language": "en",
  "status": "answered",
  "citations": [
    {
      "evidence_id": "E1",
      "chunk_id": "synthetic-chunk-id",
      "source_id": "synthetic-source-id",
      "document_id": "synthetic-document-id",
      "source_title": "Synthetic test source",
      "author": "Synthetic test author",
      "chapter": "Synthetic section",
      "volume": 1,
      "page_start": 3,
      "page_end": 3,
      "quote": "Synthetic test passage; not a historical quotation.",
      "source_type": "modern_research_educational_references",
      "reliability_status": "not_assessed",
      "retrieval_score": 0.9,
      "provenance_complete": true,
      "missing_provenance": []
    }
  ],
  "retrieval": {
    "results_count": 1,
    "warnings": []
  }
}
```

HTTP errors:

- `404`: an unknown conversation ID was provided or requested.
- `413`: request body exceeds `API_MAX_REQUEST_BYTES`.
- `422`: invalid/empty question, unsupported language, or invalid `top_k`.
- `502`: remote model returned a response that failed grounding validation.
- `503`: Shamela MCP, Qdrant/embedding (when Qdrant is selected), or remote answer service is unavailable.
- `504`: remote or overall API request timeout.
- `500`: unexpected internal error, with no exception details returned.

### Conversation history

- `GET /api/v1/conversations/{conversation_id}` returns user/assistant messages
  and their structured citations.
- `DELETE /api/v1/conversations/{conversation_id}` removes stored history and
  returns `204`.
- At most `API_MAX_CONVERSATIONS` conversations are retained (default `1000`).
  When a successful exchange creates a conversation beyond the limit, the
  least-recently-used conversation is evicted. Reads and successful appends
  refresh recency. An evicted or deleted ID returns `404`; an in-flight chat
  for an ID that was deleted or evicted does not recreate it.
- Each conversation retains at most `API_MAX_MESSAGES_PER_CONVERSATION`
  messages (default `100`). Retention keeps the newest complete user/assistant
  exchanges; for an odd configured limit, the effective retained count is the
  next lower even number so an exchange is never split.
- Conversation operations are protected by a process-local reentrant lock.
  Appending a user/assistant exchange is atomic, reads return independent
  snapshots, and concurrent creation cannot exceed the configured cap. Chat
  answer generation remains serialized by the API's answer-request lock.
- Conversations have no TTL or automatic expiration. They remain until deleted
  or evicted, and all history is lost on process restart. Storage is not shared
  across multiple application workers or instances.

Conversation storage is bounded and process-local. Data disappears on process
restart and is not shared across multiple workers or instances. There is no
authentication or per-user isolation in this phase. Conversation IDs are
identifiers, not authorization credentials: a client that learns another
client's ID can read, continue, or delete that history. Do not expose the API
publicly without adding an appropriate access-control layer.

## Configuration

| Variable | Default | Description |
|---|---:|---|
| `API_DEFAULT_LANGUAGE` | `en` | Default response code (`ar`, `ary`, `fr`, or `en`). |
| `API_MAX_REQUEST_BYTES` | `16384` | Maximum HTTP request body (1 KiB–1 MiB). |
| `API_REQUEST_TIMEOUT_SECONDS` | `210` | Overall chat request timeout (0.1–3600 seconds). |
| `API_CORS_ORIGINS` | `http://localhost:3000` | Comma-separated explicit HTTP(S) origins; wildcard is rejected. |
| `API_MAX_CONVERSATIONS` | `1000` | Maximum process-local histories before LRU eviction; must be positive. |
| `API_MAX_MESSAGES_PER_CONVERSATION` | `100` | Per-history message cap; must be at least 2. |
| `LLM_API_URL` | empty | OpenAI-compatible base URL; keep it private as appropriate. |
| `LLM_API_KEY` | empty | Remote provider credential; never commit it. |
| `LLM_MODEL` | configured model | Remote model identifier. |
| `LLM_TIMEOUT` | `180` | Per-attempt remote request timeout, capped by API timeout. |
| `QDRANT_URL` | empty | Optional remote Qdrant URL; otherwise use configured local path. |
| `QDRANT_API_KEY` | empty | Optional remote Qdrant credential; never commit it. |
| `RETRIEVAL_PROVIDER` | `shamela` | Retrieval backend: remote read-only `shamela` (default) or local/remote `qdrant`. |
| `SHAMELA_MCP_URL` | `https://mcp.shamela.ws` | Shamela MCP endpoint; HTTPS only. |
| `SHAMELA_TIMEOUT` | `30` | MCP HTTP timeout in seconds (1–120). |
| `SHAMELA_MAX_RESULTS` | `8` | Maximum bounded passages returned per query (1–20). |

CORS is a browser policy, not authentication. Keep the allowed origin list
minimal. API logs avoid question text, prompts, and exception messages; public
errors are intentionally generic.

## Validation and tests

Run the API and existing service tests with:

```sh
make test
```

Tests use a synthetic in-memory retrieval result and fake remote client. They
do not download embedding weights, access Qdrant servers, or call a real LLM.
No live inference or language-quality evaluation is implied by passing tests.
