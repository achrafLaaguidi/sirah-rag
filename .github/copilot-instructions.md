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
