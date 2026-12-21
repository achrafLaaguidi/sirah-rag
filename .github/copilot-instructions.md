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

## Mandatory GitHub Branch, Pull Request and Merge Workflow

All development phases MUST follow this workflow.

### A. Before Starting Every New Phase

1. Fetch the latest GitHub state:
   `git fetch --all --prune`
2. Verify that the previous phase has an associated Pull Request.
3. Verify that the previous phase Pull Request is MERGED into `master`.
4. Verify that the merge commit exists in the current `master` history.
5. Switch to `master` and pull the latest changes.
6. Verify that the working tree is clean.
7. Run the complete existing test suite.
8. Verify that all previous phase acceptance criteria remain satisfied.

If the previous phase PR is not merged:
- STOP.
- Do not start the new phase.
- Report the PR status and missing requirements.

If tests fail or the repository is inconsistent:
- STOP.
- Report the exact errors.
- Do not continue until the issue is resolved.

Never assume a PR was merged just because its branch was pushed.

### B. Create a Dedicated Branch for Each Phase

Every phase must have its own branch.

Naming convention:

- `phase0/repository-initialization`
- `phase1/sources-data-preparation`
- `phase2/ingestion-chunking-vector-index`
- `phase3/retrieval-evaluation`
- `phase4/grounded-generation`
- `phase5/backend-api`
- `phase6/frontend`
- `phase7/content-generation`
- `phase8/hardening-release`

Create each new phase branch from the latest `master`.

Never implement a new phase directly on `master`.

### C. End of Each Phase — Verification

Before creating a Pull Request:

1. Run all existing and newly added tests.
2. Run linting, formatting and static checks when configured.
3. Verify all acceptance criteria.
4. Run `git diff --check`.
5. Inspect `git status` and the complete diff.
6. Check for secrets, copyrighted files, large datasets and generated artifacts.
7. Update README, roadmap and relevant documentation.
8. Confirm that no future phase was implemented.

If any required check fails, do not create or merge the PR.

### D. Pull Request Creation

When all checks pass:

1. Commit the phase changes using Conventional Commits.
2. Push the phase branch to GitHub.
3. Create a Pull Request targeting `master`.
4. Use a descriptive PR title:
   `Phase N: <phase description>`
5. Include in the PR description:
   - Phase objectives
   - Implemented changes
   - Files modified
   - Tests executed and results
   - Acceptance criteria checklist
   - Known limitations
   - Confirmation that future phases were not started

Do not create duplicate Pull Requests if one already exists.

### E. Pull Request Verification and Merge

After creating the PR:

1. Verify the PR targets the correct base branch (`master`).
2. Verify all GitHub Actions / CI checks have completed successfully.
3. Verify that the PR has no merge conflicts.
4. Inspect the complete PR diff.
5. Verify that no secrets, copyrighted books, or unintended files are included.
6. Verify that all acceptance criteria are satisfied.

If any check fails, or the PR has unresolved conflicts:
- Do not merge.
- Report the exact problem and wait for authorization or corrections.

If ALL checks pass:
- Merge the PR into `master` using Squash and Merge when available.
- Verify that the PR status is MERGED.
- Fetch the latest remote changes.
- Verify that local `master` points to the merged commit.
- Run the test suite again on the updated `master`.
- Delete the remote phase branch only after successful merge and post-merge verification.
- Report the PR URL, merge commit hash, and final test results.

The user explicitly authorizes this automatic merge workflow, but only when every required verification succeeds.

Never force-push.
Never bypass failing CI checks.
Never merge an unverified PR.
Never delete a phase branch before successful merge verification.

### F. Final Phase Report

Always report:

- Previous phase PR verification.
- Current phase branch.
- Commit hash.
- Pull Request URL.
- CI status.
- Test results.
- Merge status.
- Merge commit hash.
- Post-merge test results.
- Final Git status.
- Phase status: COMPLETE or BLOCKED.

Do not start the next phase automatically.