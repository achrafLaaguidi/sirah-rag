# Seerah RAG Copilot Instructions

## Project objective

Build an open-source RAG assistant specialized in the Prophetic Biography
(السيرة النبوية). The planned system will organize trusted Seerah materials,
answer with traceable citations, support Arabic and French, and help generate
educational summaries and social-media scripts. These are goals, not a claim
that these features have already been implemented.

## Architecture principles

- Keep ingestion, processing, retrieval, generation, API, and frontend concerns
  separated as described in `docs/architecture.md`.
- Preserve source provenance and page/section references throughout processing.
- Prefer small, replaceable components and lightweight local development.
- Do not commit source books, generated corpora, embeddings, model weights, or
  vector indexes.
- Keep notebooks for experiments and Colab workflows; reusable application
  logic belongs in Python modules.

## Development workflow

- Read the README, roadmap, architecture, and relevant configuration before
  making changes.
- Inspect the real repository and Git status; preserve existing user work.
- Implement only the explicitly authorized phase and its acceptance criteria.
- Use targeted tests and checks; never claim checks passed unless executed.
- Update directly related documentation and the roadmap as phases are completed.
- Do not start a later phase automatically.

## Security and data handling

- Never put credentials, tokens, private keys, or personal data in source,
  notebooks, documentation, or Git history.
- Use `.env.example` for names and safe placeholders only; keep `.env` local.
- Validate inputs and surface errors explicitly in implemented code.
- Review dependencies and use only those needed for the authorized phase.
- Keep restricted source material and derivatives out of public repositories.

## Source and citation requirements

- Follow `docs/sources-policy.md` for source selection, rights, provenance, and
  disputed narrations.
- Every future answer grounded in the corpus must cite retrieved evidence with
  a traceable source and useful page, chapter, or section location.
- Distinguish quotations, translations, paraphrases, and model explanations.
- Surface uncertainty and conflicting accounts; do not invent citations or
  present disputed claims as settled.

## Compute constraints

- The developer's local computer has limited resources. Keep repository setup,
  tests, and local development lightweight.
- Use Google Colab for heavy model inference, embedding generation, and
  large-scale corpus processing.
- Use Google Drive for persistent documents, datasets, and generated artifacts.
- Do not download books/datasets, install or run LLMs, or generate embeddings
  unless a later authorized phase explicitly requires it.

## Mandatory Phase-Based Development Workflow

The project must be developed strictly phase by phase.

Before starting ANY phase:
1. Read `README.md`, `docs/roadmap.md`, and the relevant architecture and configuration files.
2. Identify the previous phase and its acceptance criteria.
3. Verify that the previous phase is fully implemented, tested, and documented.
4. Run the required tests and inspect the actual project state.
5. If the previous phase is incomplete or failing:
   - Do not start the new phase.
   - Report the missing items and failures.
   - Fix them only if explicitly authorized.
6. Never assume a phase is complete based only on documentation or Git commits.

At the end of each phase:
1. Implement only the current phase scope.
2. Run all relevant tests and validation commands.
3. Verify every acceptance criterion individually.
4. Update documentation and `docs/roadmap.md`.
5. Report:
   - Files created or modified
   - Features implemented
   - Tests executed and their results
   - Acceptance criteria status
   - Remaining issues
   - Whether the phase is officially COMPLETE or BLOCKED
   - Exact instructions for the next phase

Do not start the next phase automatically.
Wait for explicit user authorization.

Never claim a test passed unless it was actually executed.
Never claim a feature works unless it was verified.
Keep the codebase lightweight because the developer's local computer has limited resources. Heavy model inference, embedding generation, and large-scale corpus processing should be performed using Google Colab and Google Drive where appropriate.
