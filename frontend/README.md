# Seerah RAG Web Interface

Dependency-free browser client for the existing FastAPI backend. Supports Arabic, Moroccan Darija, French, and English; RTL/LTR; grounded chat; API health; expandable citations; source links; retrieval warnings; and insufficient-evidence state. Model output is rendered as text.

## Run locally

1. Configure the remote OpenAI-compatible LLM as documented in `docs/api.md`, then start the backend:

   ```sh
   RETRIEVAL_PROVIDER=shamela uvicorn backend.app.api.main:app --host 127.0.0.1 --port 8000
   ```

   Shamela retrieval still requires a remote LLM for answer generation.
2. Serve the frontend: `python3 -m http.server 3000 --directory frontend`.
3. Open `http://localhost:3000`.

Change the public API origin in `config.js` if needed. Never put keys or private tokens in browser configuration. Add the exact frontend origin to `API_CORS_ORIGINS` if it differs from the default.

## Tests

Requires Node.js 20 or newer; no npm packages: `node --test frontend/tests/*.test.mjs`, `node --check frontend/src/api.mjs`, and `node --check frontend/src/app.mjs`.

## Security and limitations

The backend has no authentication or per-user conversation isolation. Keep it bound to localhost; do not expose it publicly or through a public tunnel without access control. Conversation IDs stay in page memory and are not restored after refresh. Starting a new chat attempts server-side deletion. Similarity and citations do not establish historical authenticity.
