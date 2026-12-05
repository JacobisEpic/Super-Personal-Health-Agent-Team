# Implementation plan

1. Establish the canonical event contract, transactional SQLite store and reproducible synthetic fixtures.
2. Add scoped memory, model adapters, evidence validation and approval-gated simulated actions.
3. Run the same review pipeline from the background worker, demo clock and manual route.
4. Connect a no-build responsive console and verify the reference workflow, negative controls, failure recovery and setup.
5. Publish tested checkpoints to the configured GitHub repository.

See [PROGRESS.md](PROGRESS.md) for verification status.

## Evidence

- Completed the scoped event store, model integration, scheduled review loop, care action state machine, console and integration documents.
- `uv run --locked python -m pytest -q -W error` covers synthetic ingress/replay, reopen, source-backed recall, correction, negative controls, isolation, arbitrary action rejection, worker execution, stale consent, time boundaries and transport failure recovery.
- Desktop and mobile Chrome exercised chat, reload, a scheduled demo-clock review, original source inspection, approval, simulated confirmation, repeat review and profile switching.
- The worker tests run an actual background thread against wall time with no review or clock request from the client.
- The HTTP adapter was exercised with stubbed transport. A separate end-to-end live smoke command is included for a configured account.

## Verification limits and design decisions

- Genuine model execution is unverified because no provider key or model ID was configured.
- The model assembles contextual answers from source excerpts and proposes structured actions. Deterministic code renders coordination language and controls the transitions.
- The live adapter uses standard-library HTTP with JSON mode and Pydantic validation. Failed or invalid output is surfaced immediately. Retrying a saved message is explicit.
- One process serves the site and runs the worker. All input feeds, permissions and provider communication are synthetic.
- The repository was empty apart from the PRD, so the service and handoff documents live at the root. The two docs-directory links point to the same canonical API and demo documents.
