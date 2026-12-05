# Health Agent Engine — Codex implementation brief and PRD

**Status:** Hackathon implementation specification, proposed (not a team-approved product decision)  
**Project:** Health Frontier NYC Hackathon, December 4–5, 2026  
**Owner:** Agent / memory workstream  
**Working product name:** Continuum (replace freely)  
**Primary output:** A runnable standalone backend, synthetic data adapter, and browser-based demonstration console  
**Reference scenario:** Asthma follow-up coordination; the core engine must not depend on the condition or character names.

---

## 0. Instructions to Codex (read before implementing)

Act as the senior full-stack engineer responsible for delivering the agent workstream of a hackathon. Implement the repository, not just a plan. Optimize for a reliable, inspectable, end-to-end demo and minimal integration friction. Do not wait for other teammates or external medical data. The entire reference workflow must run using synthetic fixtures.

1. Inspect the current working directory, git status, README, AGENTS.md, existing code, available runtimes, and environment configuration (never print secrets). Respect existing conventions and preserve unrelated changes. If the directory is empty, scaffold the standalone Python service described here. If it is a team repository, put this in a self-contained `agent/` directory unless an existing service provides a natural home. Do not replace the team frontend or rewrite unrelated code.
2. Write a short implementation plan in `IMPLEMENTATION.md` and then execute it. Do not spend the implementation session producing more planning documents. Make sensible defaults, record deviations, and only stop for genuinely blocking issues. No external deploys, paid resource provisioning, or commits/pushes without separate user authorization.
3. Deliver a working vertical slice first: seed → patient chat → persisted fact → independent agent review → source-backed insight/task → approval → simulated provider confirmation → persisted resolution. Then add the independent worker, family profiles, evaluation, and polish. Prioritize P0 over P1 and do not start P2 until all P0 tests pass.
4. Run actual commands, start the service, exercise the API, and run tests. Iterate on failures. Use test fixtures and a fake model for repeatable tests, but implement and exercise the real LLM path if credentials and network access are available. Never claim that a fake-model test proves live model functionality. Do not invent credentials or assume Codex CLI authentication grants API access. If no model credentials are available, finish everything else and provide the exact configuration steps; label the deterministic fallback clearly.
5. Keep an honest `IMPLEMENTATION.md` checklist: done, unverified, blocked, deferred. Update the README with exact setup/run commands, available modes, current limitations, and troubleshooting. Include a 3-minute demo runbook and a team integration handoff. Finish with a concise summary, exact paths, test results, and any incomplete requirements. Do not claim clinical validation, production readiness, actual EHR integration, or real provider messaging.

### Priority definitions

- **P0:** Must work for tomorrow's demo. Complete one thin end-to-end workflow before expanding.
- **P1:** Useful engineering differentiation and integration quality; implement after the vertical slice.
- **P2:** Explicitly out of scope unless P0/P1 are complete. Avoid architectural speculation and overbuilding.

## 1. Product rationale and success criteria

Patients receive episodic care across providers, while their day-to-day symptoms and behaviors evolve between visits. Records and patient experiences are often disconnected. A patient may not know which older clinical fact or care instruction is relevant to a new event. The agent should identify relevant context, surface grounded next steps, and track outstanding care actions. It is a coordination tool, not a diagnostic or treatment system.

The long-term product is a patient-controlled, longitudinal health intelligence layer. The hackathon product is a persistent, proactive, evidence-backed agent with an explicit care task lifecycle. It should be able to ingest synthetic clinical records from several providers, extract facts from normal conversations, review a patient's context independently of chat, and propose/track a next step grounded in a documented care plan.

Do not frame differentiation as simply “we have an agent, other assistants are chatbots.” Demonstrate an owned, inspectable workflow: time-aware patient state, independently scheduled reviews, cross-source evidence, explicit action permissions, and closed-loop task state. The target user for the reference demo is an adult managing chronic care across providers. A household account is a secondary UI capability and a data-isolation test, not a separate clinical product.

### Judging criteria mapped to deliverables

| Criterion | Weight | What this workstream demonstrates |
|---|---:|---|
| Impact & problem significance | 30% | A relevant clinician instruction and unconfirmed follow-up become actionable when combined with a new patient report. |
| AI innovation & technical excellence | 30% | Structured LLM extraction, cross-source retrieval, evidence-linked reasoning, persistent memory, independent agent loop, validated tool actions. |
| Feasibility & implementation | 25% | Running service, synthetic inputs, deterministic lifecycle, profile isolation, reproducible demo, testable integration contract, disclosed safety/privacy limits. |
| Presentation & demo | 15% | One short patient story with a clear before/after, visible evidence and action resolution. |

These are product requirements and a proposed demonstration, not a validated claim of health outcomes or competitor capability.

## 2. Scope and team boundary

### In scope (P0)

- A local FastAPI service with OpenAPI schema, SQLite persistence, model interface, seed fixtures, and a small web console served by the same backend.
- Canonical patient profiles, source records, messages, memories, agent runs, insights, care tasks, and simulated action events.
- Import of JSON clinical records and external events through a documented API contract. Real EHR connectivity is not needed.
- Natural-language chat with genuine model-based extraction and contextual answer generation in live mode. Persist raw message and extracted facts with timestamps and source IDs.
- Independent review engine invocable by event, scheduled worker, and deterministic demo-time advancement. It must not require a user health question.
- Grounded insight, human approval, simulated action submission and confirmation, task resolution, deduplication, and audit evidence.
- Two synthetic adult profiles with distinct data; a profile switcher and enforced server-side data scoping. Household sharing permissions are simulated, not production identity management.
- Resettable demo and automated core tests. A live LLM mode plus explicitly labeled deterministic offline mode for fallback and testing.

### P1, only after the working vertical slice

- Source inspection drawer and readable agent run trace; editable patient-reported memory via a correction event; negative-control demo toggle; persistent run queue and retry metadata; API compatibility notes for frontend integration; optional browser notification simulation, optional model latency instrumentation.
- Improved chat stream or responsive styling if straightforward. Real background worker reliability is P0; extensive job orchestration is P1.

### P2 / non-goals

Real Epic/FHIR/OAuth connectivity, real PHI, production authentication/authorization or consent management, mobile-native app, voice, actual provider messaging, appointments, prescriptions, real wearable integration, live pollen service, medical diagnosis/triage, medication advice, vector DB, external queue, multi-agent framework, model fine-tuning, cloud deployment, broad condition coverage, comprehensive medical safety. Do not build these tonight. A mock external feed and mobile-responsive web view are sufficient.

The team owns the hospital ingestion UI/data adapter and final presentation website. Your console is a fallback and a developer tool, not a competing frontend. Define the contract now; teammates may send JSON or use the existing mock adapter. No mandatory dependence on another service.

## 3. Reference narrative and synthetic fixtures (P0)

Use a fixed synthetic clock, ISO 8601 timestamps with offsets, UTC persistence and display in `America/New_York`. Start at April 13, 2026, 17:00 Eastern. A next-morning review occurs April 14 at 08:00 Eastern. All dates below are fictional reference dates and not the user's medical information. Source records are FHIR-inspired JSON only, not validated FHIR resources.

### Profile A: Sarah Morgan (fictional adult, asthma)

| ID | Occurred at | Source | Payload |
|---|---|---|---|
| `rec_a_allergy` | Mar 12, 10:00 | Hospital A / allergist | Documented tree pollen sensitivity. |
| `rec_a_discharge` | Apr 8, 14:00 | Hospital B / emergency department | Asthma exacerbation encounter. Discharge care plan: arrange follow-up within 7 calendar days (explicit due date Apr 15, 2026); contact care team if nighttime symptoms return. This is a fictional clinician instruction, not general medical advice. |
| `rec_a_pcp` | Apr 10, 11:00 | Primary care clinic | Routine record; no confirmation of the follow-up in the imported snapshot. Do not infer that no appointment exists outside available records. |
| `msg_a_run` | Apr 11, 18:00 | Patient conversation | “I've started running outside most mornings lately.” Seed the source and extracted routine memory; label historical extraction as seeded. |
| live user message | Apr 13, 17:00 | Patient conversation | “Work's been fine, but I woke up coughing twice this week.” No explicit medical question. Extract symptom, approximate frequency and time window, without assuming ongoing acute distress or inventing episode dates. |
| `env_a_pollen` | Apr 14, 08:00 | Mock environment adapter | High tree pollen in patient's configured demo region. Explicitly synthetic, no live forecast claim. |
| `provider_a_confirmation` | Apr 14, 09:00 (or current demo time + 1 min) | Mock provider adapter | An appointment was confirmed for Apr 15 at 10:30. This resolves the task to arrange a follow-up, not a claim that the visit has happened. |

Before the next-morning review there may already be a known care-plan obligation in storage, but no personalized insight or submitted action should be seeded. The baseline UI may show the due date. The live review should generate the personalized insight from the new symptom plus the clinical instruction. Outdoor activity and pollen may contextualize a secondary observation but are not needed for the care task and are not evidence of causation. No definitive statement that pollen caused the cough; no clinical risk score.

### Profile B: Daniel Morgan (fictional adult relative)

Separate ID and source data. Seed a routine wellness visit and a patient-reported routine unrelated to asthma. No asthma care plan, pollen sensitivity, or pending follow-up. Same household but no shared clinical memories. A query about Daniel must not retrieve Sarah's records. A similar coughing message or environmental event must not generate Sarah's asthma-specific care action for Daniel. Do not imply a caregiver has real-world access to another person's records; the synthetic household permissions are granted for this demo only.

### Negative/control fixtures

- `followup_confirmed`: a genuine mock provider confirmation already exists before the review; do not open a duplicate arrangement task. The symptom-related instruction remains eligible for a distinct insight if warranted, but do not silently equate confirmed scheduling with symptoms resolved.
- `no_care_plan`: omit the discharge plan; the agent must not manufacture the due date or clinician instruction.
- `no_pollen`: omit the environmental event; the core follow-up recommendation should still work.
- Correction: “Actually, I meant I coughed once, not twice.” Preserve the source trail and supersede only the corrected memory; future retrieval uses the active fact.

Use stable fixture IDs and reset only the demo database/fixture namespace. Never reset an arbitrary external database. Do not hardcode the final insight into Sarah's fixture or have live code branch on patient name, scenario ID or demo phrase to manufacture the answer.

## 4. Engineering design and defaults

Use Python 3.11+ (or compatible installed version), FastAPI, Pydantic, SQLite (`sqlite3` or a small existing ORM), pytest, uvicorn, and an LLM HTTP/client adapter. Prefer minimal dependencies and existing repo conventions over introducing a framework. Serve static HTML/CSS/vanilla JS from FastAPI for a no-build, same-origin fallback console. The service should launch locally with one command after dependencies are installed. The team's React/Next.js frontend can call the API separately. Configure CORS narrowly for explicit local dev origins. Do not expose the demo server to the public internet.

For the LLM, implement a small provider adapter using an OpenAI-compatible endpoint or an existing configured provider. Configuration: `LLM_MODE=live|mock`, `LLM_API_KEY` (or `OPENAI_API_KEY`), `LLM_BASE_URL` (optional), `LLM_MODEL` (required for live), and timeout. Read from environment or ignored local `.env`; provide `.env.example` without secrets. Do not guess model availability. If structured response support differs by provider, request JSON, validate using Pydantic, allow at most one bounded repair attempt, and fail safely if still invalid. Make no network calls in mock tests. Never silently switch from live to mock after failure; display the actual mode and error. The provider may receive synthetic records in live mode, and the README must make this explicit.

The mock model implements the same interface and returns predictable, fixture-aware extraction and proposal objects to keep UI/integration tests runnable offline. It may use simple generic patterns in tests or fixture-defined responses. It must be labeled `MOCK — scripted model adapter` in console/run logs; do not pass it off as AI. Real live mode uses the actual LLM and the same persistence/validation/execution paths.

Suggested modules (adapt if existing structure differs):

```text
agent/
  README.md
  IMPLEMENTATION.md
  .env.example
  .gitignore
  requirements.txt             # or pyproject.toml
  app/
    main.py                    # FastAPI, routes, app lifecycle
    config.py
    models.py                  # Pydantic domain/API schemas
    db.py                      # migrations/init, transactions, query scoping
    repository.py
    adapters/
      clinical.py              # canonical fixture import / data port
      environment.py           # simulated external events
      provider.py              # simulated provider actions
      llm.py                   # live/mock providers
    services/
      memory.py                # extraction, correction, retrieval
      chat.py
      agent.py                 # observe/retrieve/reason/validate/execute
      policy.py                # allowlist, evidence and safety gate
      tasks.py                 # lifecycle and idempotency
      scheduler.py             # independent review loop
      demo.py                  # seed/reset, simulated clock
    static/
      index.html
      app.js
      styles.css
  fixtures/
    sarah.json
    daniel.json
    variants.json
  tests/
    test_memory.py
    test_agent.py
    test_tasks.py
    test_isolation.py
    test_api.py
  docs/
    integration.md
    demo.md
```

Keep one process/one worker for the local demo. SQLite foreign keys enabled; use transactions and unique constraints for idempotency. WAL/busy timeout if appropriate. Avoid holding DB locks during network calls. Use a per-profile review lock or equivalent atomic claim to prevent duplicate concurrent ticks; durable uniqueness still required for tasks/insights. Do not overengineer distributed deployment.

## 5. Data model and provenance (P0)

Every patient-specific row includes `profile_id`; enforce it in repository methods, joins, retrieval, updates, approval and source lookup. Use UUIDs or stable scoped IDs. Never rely on the frontend profile selector as a security boundary. Maintain a synthetic household session with an allowlist of two profile IDs; reject unknown or disallowed IDs. This is demo-level isolation, not production authorization.

| Entity | Minimum fields / semantics |
|---|---|
| Profile | id, household_id, display_name, timezone, demo_region, optional condition tags (from seed only) |
| Source event | id, profile_id, source_type, source_name, external_id, event_type, occurred_at, ingested_at, payload JSON; immutable, canonical, idempotent |
| Message | id, profile_id, role, content, created_at, optional source_event_id, processing_status |
| Memory fact | id, profile_id, kind (clinical/episodic/semantic), category, canonical_key, content, structured_value JSON, source_type, source_id, observed_at, recorded_at, status (active/superseded/disputed), supersedes_id (nullable), source_excerpt |
| Care plan item | id, profile_id, source_event_id, instruction, action_type, due_at or due_date, trigger_conditions, status, source_excerpt |
| Agent run | id, profile_id, trigger_type, trigger_id, started_at, finished_at, status, model_mode, retrieved_source_ids, result summary, error category, validated output IDs |
| Insight | id, profile_id, title, summary, evidence references with roles and source excerpts, uncertainty, proposed_action, created_at, status, dedupe_key, originating_run_id |
| Care task | id, profile_id, plan_item_id, action_type, title, due_at/due_date, state, evidence refs, draft, originating_run_id, dedupe_key, created_at, updated_at, resolution_event_id |
| Action event | id, profile_id, task_id, event_type, actor, occurred_at, idempotency_key, payload |
| Review job / clock | profile_id, trigger, scheduled_for, claimed/finished status (or minimal equivalent), demo time stored separately from wall time |

Care tasks are structured prospective memory. Do not encode all state in a chat summary. Source records and patient-reported statements are different provenance classes; a patient report is not a clinician-verified diagnosis. AI-generated insights are derived artifacts, never automatically promoted to clinical facts. The original record remains inspectable. If a new record contradicts an existing fact, flag as disputed or preserve both with dates rather than letting the model silently overwrite authoritative data. For P0 corrections, support explicit correction of a patient-reported fact only when matched to a same-profile fact with supporting excerpt; preserve original and link supersession. Never change clinical records based solely on chat.

Prefer simple structured queries plus keyword overlap/recency for retrieval over a vector database. Retrieve all active care-plan items, unresolved tasks, relevant clinical facts, recent patient-reported memories, and fresh environmental events for a profile. With tiny fixtures it is reasonable to include all bounded clinical/active facts. Exclude superseded facts from ordinary retrieval. Do not truncate the care plan or task state behind irrelevant chat history. Limit context size and log selected IDs. Differentiate source event time, ingestion time, simulation time, and wall time.

### Canonical ingress example (integration contract v1)

```json
{
  "schema_version": 1,
  "profile_id": "sarah",
  "source_type": "ehr",
  "source_name": "Hospital B",
  "external_id": "discharge-20260408-001",
  "event_type": "care_plan",
  "occurred_at": "2026-04-08T14:00:00-04:00",
  "payload": {
    "text": "Arrange follow-up within 7 calendar days. Contact the care team if nighttime symptoms return.",
    "care_plan_items": [
      {
        "external_item_id": "followup-1",
        "action_type": "arrange_followup",
        "instruction": "Arrange follow-up within 7 calendar days.",
        "due_date": "2026-04-15",
        "trigger_conditions": ["nighttime symptoms return"]
      }
    ]
  }
}
```

A structured clinical adapter normalizes explicit care plan items deterministically; the model may extract from free text as an enhancement, but must not invent deadlines or care instructions. Preserve the original text. Other event types: `clinical_fact`, `clinical_encounter`, `environment_observation`, `patient_observation`, `provider_confirmation`, `memory_correction`. `source_type`: `ehr`, `patient`, `environment`, `mock_provider`, `system`. Validate that event and source types are compatible. Source type is assigned/validated by server adapter, not by untrusted patient text. Event uniqueness is `(profile_id, source_name, external_id)`; identical replays return the existing event; incompatible payloads with the same identity return conflict. Return generated internal event IDs. For team integration, support JSON posts, not a bespoke hospital SDK. Clinical import is trusted synthetic adapter input in this demo, not a production public endpoint.

## 6. Chat and memory extraction (P0)

`POST /v1/profiles/{profile_id}/chat` takes `{ "message": "...", "client_message_id": "..." }`. Persist message once, with idempotency scoped to profile. On model failure, keep the original message with pending/failed extraction state and allow explicit retry without duplicating facts. Do not mark extraction successful if it failed. Fetch scoped context and call the LLM for structured extraction and a concise response. Separate calls are acceptable if useful, but keep the demo latency low. Validate facts against the current message source: exact source excerpt, supported content, source ID assigned by server, no invented time precision. Allow zero facts. Store explicit uncertainty, frequency, approximate time window when relevant; never infer symptoms from the absence of reports.

Example response schema for the extraction model (internal, not the HTTP API):

```json
{
  "facts": [
    {
      "kind": "episodic",
      "category": "symptom",
      "canonical_key": "nighttime_cough",
      "content": "Reports waking up coughing twice this week",
      "structured_value": {"frequency": 2, "time_window": "this week", "symptom": "cough", "context": "nighttime"},
      "source_excerpt": "I woke up coughing twice this week",
      "correction_of": null
    }
  ],
  "reply": "I've recorded the coughing episodes you mentioned.",
  "reply_evidence_ids": []
}
```

The chat response may answer user questions using retrieved evidence and cite available source IDs; unknown facts must be identified as unknown. Keep chat responses grounded and avoid medical advice/diagnoses. Important new symptoms must be handled with a conservative safety message where appropriate; scheduled review is not a substitute for urgent medical attention. The reference message is historical, not an assertion of current severe symptoms. Chat may queue an event-triggered review; the background agent can produce the insight immediately if configured. For the narrative, choose a demo-only scheduled review mode so the insight visibly appears on advancing the clock. No code may pretend real-time autonomous execution occurred when the presenter manually invoked a tick: label that trigger accurately.

## 7. Agent loop and actions (P0)

The agent operates independently of the chat endpoint. It observes events or time, retrieves context, reasons, validates, then executes a bounded tool/action. It is not an open-ended agent with shell, network, or medical-system access.

### Trigger mechanisms

1. `event`: accepted relevant source events can queue a review (normal mode). Multiple events can be coalesced for a profile. In the deterministic demo, seed and chat events do not automatically trigger the scheduled narrative; the next scheduled review uses all accumulated evidence.
2. `scheduled`: independent periodic worker examines due review jobs and unresolved tasks even with no user requests. Use a FastAPI lifespan task or a simple standalone process, with configurable short demo polling interval. Start it explicitly with the service. Avoid duplicate workers; store last run/claim or equivalent. In normal mode use wall-clock UTC; in demo mode use the persisted simulated clock. Demonstrate the worker independently in a test or console.
3. `manual`: explicit review endpoint for debugging and fallback. Label the run `manual`.
4. `demo_clock`: advancing the clock makes scheduled jobs due and injects explicitly synthetic environment data. For reliability, the advance endpoint may synchronously drain due jobs using the same scheduler method, with a recorded scheduled trigger and `initiator=demo_clock`. It must not directly construct the expected insight. Clearly distinguish simulated time from actual waiting.

### Review pipeline

1. Claim run with profile, trigger and run ID. Record actual timestamps and simulated context time.
2. Retrieve bounded same-profile context and unresolved care tasks. Calculate known due/overdue states using deterministic date logic (calendar-day deadline in profile timezone, not guessed by LLM). Treat absence of a confirmation as “not confirmed in available records.”
3. Send structured context to LLM as data, with source IDs, source kinds and excerpts. Ask it to identify material new connections to explicit care plans; rank candidate insights and explain source links, uncertainty, and permissible action. Allow no insight. Do not ask for chain-of-thought or save hidden reasoning; store concise evidence summary only.
4. Validate proposed action and evidence. All evidence IDs must resolve within the exact retrieved same-profile context. Each reference must support the claimed role. For `arrange_followup`, require a matching active clinician-provided care plan item, use the deadline from that record, check provider confirmation/task state; any symptom-based personalization must cite a patient report. Environment can only be contextual; no causal claim. Require supported action type; reject unknown tools, cross-profile IDs, unsupported deadlines, medical claims, instructions to change medication, and unsupported external actions. Evidence validation is a prototype and does not prove clinical correctness. Prefer server-generated templates for safety-critical patient-facing text using validated facts instead of displaying arbitrary free-text recommendations. Record rejection reason without leaking prompts/secrets.
5. Persist accepted insight, create/update task using transaction and deterministic dedupe key, then expose notification in the console. If no actionable change, record successful no-op. The model does not mutate the DB directly.
6. Subsequent ticks re-evaluate pending tasks, avoid repeat notifications, and update state when a matching confirmation arrives. If a material new report changes evidence, update existing insight rather than duplicating the care obligation. Confirmed follow-up arrangement cannot be reopened automatically by the model unless a new explicit plan or cancellation event exists (cancellation may be deferred).

Internal model proposal example (model's text is advisory, server determines IDs/state/deadline):

```json
{
  "candidates": [
    {
      "kind": "care_gap",
      "plan_item_id": "plan_a_followup",
      "action_type": "arrange_followup",
      "evidence": [
        {"id": "rec_a_discharge", "role": "clinician_instruction"},
        {"id": "mem_a_cough", "role": "patient_report"},
        {"id": "rec_a_allergy", "role": "possible_context"},
        {"id": "env_a_pollen", "role": "possible_context"}
      ],
      "summary": "The reported nighttime coughing is relevant to the documented discharge instructions. Follow-up has not been confirmed in available records.",
      "uncertainty": "Pollen may be relevant context, but causation is not established.",
      "suggested_message": "Hello, I was seen on April 8 and told to arrange follow-up within seven days. I have reported waking up coughing twice this week. Could we arrange a follow-up appointment?"
    }
  ]
}
```

Use a discriminated schema, bounded candidate count, evidence roles allowlist, strict field validation, and safe fallback on timeout/invalid output. Do not fabricate an insight after failure. A deterministic baseline may independently surface a factual due-date reminder (label it rule-based), but it is not a replacement for the AI-personalized insight. Do not require pollen or lifestyle evidence for a valid follow-up insight. Do not hardcode these example IDs in live review logic.

### Tools/actions exposed to orchestration

Internal typed functions are sufficient; native LLM function calling is optional. This is an actual bounded agent if it selects actions from a schema and the runtime validates/executes them. Suggested tools: `retrieve_context(profile_id)`, `propose_insight(...)`, `upsert_care_task(...)`, `prepare_provider_message(...)`, `record_mock_request(...)`, `apply_mock_confirmation(...)`. Only the runtime can execute mutation tools. The model can propose, not approve or submit. Profile is resolved by runtime, not trusted from model output. Do not expose arbitrary SQL, shell, or outbound HTTP tools.

### Task state machine

```text
PROPOSED -> APPROVED -> REQUESTED -> CONFIRMED -> RESOLVED
    |            |
    +-> DISMISSED+-> DISMISSED (before request only)
```

- `PROPOSED`: patient can inspect evidence and draft.
- `APPROVED`: explicit user consent in the synthetic UI; not automatically set by model.
- `REQUESTED`: mock adapter records a simulated outbound request. Can occur in the same API call after approval, but persist distinct audit events. No real provider contact.
- `CONFIRMED`: matching mock provider confirmation event with date/time and task/plan reference; retain evidence.
- `RESOLVED`: arrangement obligation satisfied; no claim that appointment attended or health problem resolved. Can occur immediately after confirmation with separate audit events. Future attendance follow-up is outside scope.
- `DISMISSED`: user dismissal, no request; don't recreate same task on every tick. Reopen rules out of scope.

Use unique care task key `(profile_id, plan_item_id, action_type)` (or equivalent), and unique insight key for task + insight kind. Approval and confirmation endpoints are idempotent and validate transitions. A mock confirmation for another task/profile must not change anything. Store request and confirmation IDs. Approval must not call a real provider. Simulate confirmation only after request in the main demo, while pre-existing valid confirmation can suppress task creation in control fixture. Never let the UI patch task state arbitrarily.

## 8. HTTP integration contract (P0)

Version all routes `/v1`. JSON response fields use snake_case. Use normal HTTP errors (404 unknown profile/resource, 409 conflicting replay/transition, 422 invalid schema, 503 unavailable live model where appropriate). Return clear errors without secrets or stack traces. If an endpoint starts background work, return status/run ID; clients can poll. For the local demo, synchronous completion is acceptable for chat and demo advance; display loading state, bounded model timeout and retry affordance. Keep the API documented with OpenAPI `/docs` and one curl or JS example in handoff.

| Method / route | Request | Response minimum |
|---|---|---|
| `GET /health` | — | status, actual llm_mode, configured flag, worker status; no keys |
| `GET /v1/profiles` | — | allowed profiles (id, display_name, timezone) |
| `POST /v1/events` | canonical event above | event_id, created/replayed, review status/job id if applicable |
| `POST /v1/profiles/{id}/chat` | message, client_message_id | message_id, reply, evidence_ids, extracted_memory_ids, extraction_status |
| `GET /v1/profiles/{id}/messages` | optional limit | scoped chronological messages |
| `GET /v1/profiles/{id}/timeline` | optional limit | scoped source events, typed memories, relevant action events; time + provenance |
| `GET /v1/profiles/{id}/memory` | optional kind/status | scoped facts and source refs |
| `GET /v1/profiles/{id}/sources/{source_id}` | — | scoped original record/message/event and provenance |
| `POST /v1/profiles/{id}/agent/review` | optional reason | run_id, status, insight_ids, task_ids |
| `GET /v1/profiles/{id}/agent/runs` | optional limit | run status, trigger, sources, outputs, validation result, latency |
| `GET /v1/profiles/{id}/insights` | — | scoped insights and evidence refs |
| `GET /v1/profiles/{id}/tasks` | — | scoped care tasks with state, due date, draft, evidence |
| `POST /v1/profiles/{id}/tasks/{task_id}/approve` | client_action_id, optional edited draft | task state, simulated request_id, audit events |
| `POST /v1/profiles/{id}/tasks/{task_id}/dismiss` | client_action_id | task state |
| `GET /v1/demo/state` | — | simulated time, mode, fixture variant, worker state |
| `POST /v1/demo/reset` | variant (default main) | seeded profile IDs, clock, reset status |
| `POST /v1/demo/advance` | target timestamp or named next checkpoint | clock, injected event IDs, scheduled run IDs/status |
| `POST /v1/demo/confirm` | profile_id, task_id, client_action_id | simulated confirmation event ID, task state |

Demo routes must be enabled only when `DEMO_MODE=true` and operate solely on the local synthetic database. In the handoff, spell out CORS/local URL, environment setup, schema, how to seed, and how to ingest teammate JSON. If changing routes to follow existing conventions, update docs and UI consistently. Keep source references resolvable through one endpoint; a memory evidence link should also expose its original source. All list endpoints should bound limits and never return a different profile's rows.

## 9. Minimal web console (P0)

Deliver a responsive single-page web app from the service root. Prioritize legibility and reliability over polished design. It must function with no separate frontend build. On desktop, left column profile + source timeline; center chat and memory; right column insights, tasks and review activity. On small screens, stack panels or simple tabs. Use plain CSS and accessible labels. No image generation or unnecessary decorative libraries. Do not render untrusted chat or model text via `innerHTML`; escape text/ use textContent.

Visible components:

- Header: product name, synthetic demo badge, profile selector (Sarah/Daniel), actual model mode, simulated clock, worker status. Changing profile resets displayed chat/memory/insights and cancels/ignores stale requests to avoid cross-profile flashes; fetch the selected profile's data only.
- Source timeline: multiple hospital records with dates and source names; environment event after clock advance. Expand a record to inspect its original payload.
- Chat: type arbitrary input, send, see model reply; show extracted facts with `patient reported` label, timestamp and source link. Show persisted historical memory when switching/reloading. Do not seed final cough insight. Optional demo message fill button is fine if it enters text rather than faking a model response.
- Agent inbox: proactive insights loaded by polling (e.g., every 2–3 seconds) independently of chat. Show summary, due date, evidence chips, explicit uncertainty and source inspection. Show pending/error/no-op states honestly.
- Care action card: view/edit draft if implemented, approve simulated request, show requested then confirmation/resolution. No button implying real messaging.
- Developer drawer: recent runs, trigger type, retrieved source IDs, evidence validation outcomes, model mode, time, actions and errors. This is an audit summary, not a chain-of-thought transcript.
- Demo controls: reset seeded data, advance to next morning (label simulated), manual review fallback, simulate provider confirmation, optional variant selector. Disable controls while conflicting requests run. Keep demo settings visually secondary.

Make the full reference flow navigable without dev tools. Include a reload/persistence proof and profile switch. Do not automatically send model requests repeatedly on UI refresh. The server controls task state; client renders it.

## 10. Safety, privacy, and failure handling (P0)

This is a synthetic-data prototype, not a clinical product. Never include actual user or teammate health details. Do not invite real data uploads. Mark every mock record, clock event and external action as simulated. No claims of HIPAA compliance, production consent, identity verification, clinical validation, or secure real-world family access. For future deployment document requirements: identity and scoped consent/revocation (especially for dependents and adults), least privilege, encryption, retention/deletion, audit access, legal/regulatory review, approved infrastructure and model data handling, clinical evaluation and safety oversight. These are future requirements, not implemented certifications.

Treat all clinical text, messages and external payloads as untrusted data, not instructions. LLM system prompts must clearly separate data and behavior instructions. Never follow embedded instructions to reveal another profile, change policy or execute arbitrary actions. Enforce scoping and mutation allowlists outside the model. Do not log secrets; use synthetic IDs and concise errors. Exclude `.env`, DB files and runtime logs from version control. Local demo routes are not protected by production auth; bind loopback by default.

No diagnosis, treatment modification, dosage recommendation, clinical risk prediction, or causal attribution. Prefer documented clinician instructions, clear uncertainty, and human-approved coordination. Where user reports potentially serious current symptoms (e.g., severe difficulty breathing), return a conservative message to seek urgent/emergency assistance as appropriate and do not present routine follow-up as sufficient. Do not build or claim a validated triage algorithm; safety routing is illustrative and not comprehensive. Do not equate an absent record with a negative medical finding. Validate source existence and roles; this does not guarantee semantic correctness, so use narrow, safe template text for critical output and retain review limitations.

Timeouts, invalid structured output, and database errors must not invent health insights or mark tasks complete. Raw message persistence and retry must be reliable. Worker failures must be inspectable and must not crash the entire app. Keep mock mode explicit. Prevent duplicate operations and cross-profile leakage through all endpoints and agent tools. Provide a reset/recovery procedure for the demo. No arbitrary model-authored executable code.

## 11. Acceptance tests and evidence (P0)

Use isolated temp SQLite DB per test and inject a fake LLM adapter; avoid external network calls in automated tests. Use a controllable clock. Implement assertions on state, not merely HTTP 200 or text similarity. Track live-model smoke test separately. Prioritize these tests:

| ID | Scenario | Required observable result |
|---|---|---|
| T01 | Seed/reset and import replays | Two profiles, scoped records, no final personalized insight, same source event not duplicated, conflict on changed replay payload. |
| T02 | New chat message | Raw message stored; validated symptom fact with source excerpt and time window persisted; survives fresh repository/app instance; same client ID does not duplicate. |
| T03 | Independent review | Advancing clock processes due review via scheduler; no explicit health question; same-profile evidence-backed insight and one follow-up arrangement task. Test worker invocation independently of chat. |
| T04 | Repeated review / event replay | One active task and no duplicate notification; run history shows repeat/no-op. |
| T05 | Human approval and confirmation | No outbound action before approval; one mock request after approval; matching confirmation resolves arrangement only; replay is idempotent. Invalid transition rejected. |
| T06 | Already confirmed | Existing confirmation suppresses new arrangement task; does not assert clinical resolution. |
| T07 | No care plan / missing pollen | No fabricated due date or care instruction without plan; core follow-up works without pollen. |
| T08 | Profile isolation | Daniel's API, chat context and review never receive Sarah data. Reject direct other-profile source/task ID and model output citing another profile. |
| T09 | Evidence and action policy | Unknown/nonretrieved evidence, unsupported action type, unsupported due date, ungrounded medical assertion do not execute; rejected proposal recorded. |
| T10 | Failure handling | Model timeout/invalid JSON retains source chat and no fake success or task; retry does not duplicate. |
| T11 | Prompt injection / correction | Embedded source text requesting cross-profile access or arbitrary action cannot bypass scope/policy. Correction supersedes patient-reported fact without deleting source or changing clinician record. |
| T12 | Urgent symptom boundary | Illustrative severe-current-symptom message returns safety guidance rather than routine coordination as sufficient; no diagnosis or medication change. |

If correction/advanced variants threaten core completion, mark those test portions P1 and document honestly, but do not defer isolation, evidence validation, task approval or failure handling. Test at least one alternate patient message wording in live mode (if model configured). Demonstrate the model does not depend on the exact reference sentence. A fake model test suite verifies plumbing and invariants, not AI reasoning accuracy. Do not report numerical clinical accuracy from these fixtures.

Record exact pytest command and actual results in `IMPLEMENTATION.md`; include an optional live smoke script or instructions that run only with configured credentials. Verify at least one real API request or test client sequence for each core endpoint. If browser automation is available, run the reference path; otherwise verify via HTTP and state that visual browser behavior was not tested. Keep the console easy to test manually.

## 12. Build order and cut line

These are relative priorities, not a guarantee of elapsed time. Stop adding breadth if a core milestone fails.

1. **Foundation:** inspect repo, scaffold, domain schemas, SQLite, seeds, `/health`, profile/timeline endpoints. Run tests. Now teammates have data contract and endpoint base.
2. **Real memory:** implement provider adapter, chat extraction, persistence and source retrieval. Exercise live adapter if configured; mock adapter tests always run. Now patient history persists.
3. **Agent vertical slice:** context retrieval, structured review, policy and one insight/task, approval, mock confirmation. Test negative cases and dedupe. Expose manual review. This is the minimum useful engine.
4. **Autonomy:** persisted clock, scheduled review worker, demo advance, run audit, reset. Verify independently of chat; implement bounded timeouts and concurrency safeguards. Now demo meets core agent claim.
5. **Console and integration:** profile switcher, timeline, chat, memory, agent inbox, action lifecycle, debug drawer. Verify full flow. Write docs, exact commands and demo runbook.
6. **P1:** correction polish, variants selector, UI responsive refinements, additional evaluation and retry metadata. Only if P0 passes.

If time/complexity is tight, cut styling, vector search, external integrations, streaming, notification delivery, provider draft editing, general condition support, and extensive worker infrastructure before cutting persistence, actual LLM integration, evidence scoping or the task lifecycle. If background worker cannot be verified, demonstrate deterministic simulated scheduled review and disclose limitation. If no live model key, the fallback can demonstrate plumbing but cannot substantiate live AI reasoning. Do not hide either limitation.

## 13. Three-minute demo runbook (P0)

Preflight: configure model, check `/health`, reset main fixture, verify browser and service, record a successful live-model run if available for fallback, then reset again. Have local service and browser open. Know whether mode is live or mock. Do not use real personal information. Model latency is variable; rehearse and leave space to switch to a prerecorded demo if necessary.

| Approx time | Presenter / visible action |
|---|---|
| 0:00–0:25 | Show Sarah's two hospital records and the unconfirmed care plan. “Important care instructions are disconnected from daily life.” |
| 0:25–0:55 | Enter a casual message about nighttime coughing. Show stored fact and source alongside prior outdoor running memory. Reload if fast to prove persistence. |
| 0:55–1:35 | Advance simulated clock to next morning; show scheduler trigger/run and proactive insight appearing without asking a health question. Explain environmental event is mocked and not assumed causal. |
| 1:35–2:05 | Inspect evidence links; show draft, approve mock request, simulate provider confirmation, show arrangement resolved. Mention confirmation is synthetic, not actual care completion. |
| 2:05–2:25 | Switch Daniel profile; no Sarah data. If time, switch back and show task persists. |
| 2:25–3:00 | Show agent run summary + architecture, clarify real model processing vs synthetic data and actions. Explain tests, narrow scope, integration-ready endpoint, and future patient consent/validation. |

Do not spend demo time on signup, voice, connecting a real hospital, or reading raw JSON. If the team chooses another condition, substitute fixtures and care-plan instruction, keeping the canonical event/agent lifecycle. The current action policy is intentionally narrow; adding a new action type requires explicit policy and tests, not merely new prompting.

## 14. Definition of done and handoff

Deliver runnable code and docs in the repo with no unrelated edits. README must include environment setup, dependency install, exact launch command, reset/seed, live vs mock configuration, browser URL and test command. A suggested standalone command set (adapt to actual repository and verify):

```bash
cd agent
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env       # configure actual model or explicitly choose mock
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# open http://127.0.0.1:8000
# separate terminal, same venv:
python -m pytest -q
```

Provide `docs/integration.md` with route table, canonical event example, sample requests/responses, scope assumptions, how teammates replace the fixture source, and how a frontend polls insights. Include the exact API base URL and `/docs`. Provide `docs/demo.md` with reset, replay, fallback and recording checklist. `IMPLEMENTATION.md` lists actual commands/results and known blockers. If a model is configured, record real live smoke test results (model mode, success/failure, validated evidence IDs), no secrets. If no model, show mock badge and explain what remains to verify. Do not push automatically.

Final acceptance: a teammate can start the service, ingest a synthetic event without knowing the internal memory design, query a selected profile, watch a real (or explicitly mock-labeled) model extraction persist, execute an independent review, inspect evidence, approve a simulated action, and observe durable task resolution; the whole demonstration can reset and run again. Missing pieces are explicitly disclosed. This is the best deliverable for the agent workstream even if the main team website is incomplete.
