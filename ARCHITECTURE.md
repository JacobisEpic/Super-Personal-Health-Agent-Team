# Architecture

One FastAPI process serves the console, accepts events, runs a local review thread and writes to SQLite.
The same service layer handles manual, event-driven and scheduled reviews.

```text
Clinical JSON / environment / chat
                |
                v
      scoped immutable source records
                |
       plans + active memory + care tasks
                |
  worker / manual review / demo-clock tick
                |
                v
  selected context -> model -> typed proposals
                                      |
                        evidence + action validation
                                      |
                        atomic insight + proposed task
                                      |
                   patient approval -> simulated request
                                      |
                matching confirmation -> arrangement resolved
```

| Component | Responsibility |
|---|---|
| `app/main.py`, `app/static/` | HTTP contracts, single-worker lifespan and same-origin browser console. |
| `app/domain.py`, `app/store.py`, `app/fixtures.py` | Validated normalized inputs, SQLite transactions, immutable source records and synthetic adapters. |
| `app/context.py`, `app/model.py` | Retrieve same-profile evidence, extract or supersede patient facts, select answer excerpts and propose bounded actions. |
| `app/access.py` | Synthetic household members, explicit grants and the one `relationship(actor, patient)` policy every route and chat request checks before retrieval. |
| `app/service.py`, `app/workflow.py` | Serialize mutations per profile, coordinate model calls, validate outputs and enforce consent and transitions. |

## Memory and time

Clinical, episodic and semantic facts link to original source records.
Tasks serve as prospective memory and keep their own state and audit trail.
Corrections create a new fact linked to the superseded one.
Patient corrections can only supersede patient-reported facts.
Model context includes up to 24 episodic, 12 semantic and 16 clinical facts, six recent environmental events, care plans and task states.
The source inspector can still show the complete original record.

Each source stores its event time and wall-clock ingestion time.
The dataset starts April 13, 2026 at 5 p.m. Eastern.
The next demo checkpoint is April 14 at 8 a.m. Eastern.
Calendar deadlines stay local dates, event and review times use UTC, and the UI displays Eastern time.
Wall-clock mode coalesces new inputs per profile, performs an initial scheduled review after one minute and continues at 8 a.m. Eastern on subsequent days.

## Model boundary and reliability

The model receives records as untrusted data and returns Pydantic-validated JSON.
The runtime assigns source and patient identities, checks excerpts and citations, and constructs the final patient-facing coordination text.
A follow-up requires an unconfirmed plan, a current symptom report and a matching cue from the plan.
Cue matching deliberately has a limited vocabulary and can miss valid paraphrases.
Environmental and lifestyle sources can provide context only.
An insight cannot prescribe, set its own deadline or submit an external request.

SQLite foreign keys and unique constraints protect immutable import identities, client message replays, and one task and insight per plan.
A per-profile lock spans retrieval, reasoning and persistence, while SQLite write transactions exclude network waits.
All proposals for one review and its final run status commit together.
Approval and request each get a distinct audit event in a single transaction.
Confirmation and arrangement resolution also commit together.
A correction invalidates approval based on superseded evidence.
The console also sends the draft revision the patient saw, so concurrent edits require a fresh approval.
The original recommendation remains inspectable as history.

Demo advance and the worker call the same scheduler.
The initiator identifies a presenter-driven tick, and an independent wall-clock worker records its own runs.
The worker, clock and manual controls share the same evidence policy.
Refresh only reads state.

The urgent route directs someone reporting severe breathing difficulty toward immediate emergency assistance. [MedlinePlus guidance](https://medlineplus.gov/ency/article/000007.htm)

## Deployment boundary

This local system trusts its synthetic ingestion adapters. The acting user is a simulated `X-Acting-User` header checked against a fixed synthetic permission matrix in `app/access.py`; it is not authentication.
Unauthorized requests fail before retrieval, so restricted records never enter model context. Chat messages that name another household member and ask about them, use a possessive, or mention health or scheduling are refused or redirected without a model call. A passing mention ("I went running with Daniel") is answered, but nothing is extracted into memory and no appointment coordination starts for the open profile. The matching is a deliberately simple word heuristic and errs toward redirecting.
A real deployment would require identity, consent and revocation, least-privilege access, protected transport and storage, retention and deletion policies, restricted audit access, model data agreements, clinical oversight and legal review.

## STAR release components

- `app/access.py`: one policy table of `(relationship, {view, act})` grants. Routes resolve the acting user before any
  retrieval; missing or unknown identity fails closed. Chat refuses unauthorized named people before the model runs.
- `app/fixtures.py` `UPSTREAM` + `Service.sync`: a synthetic upstream clinical feed pulled on every worker tick and by the
  presenter control through the same `ingest` path. Stable external IDs make replays no-ops.
- Care responsibilities without symptom triggers (for example "arrange a PCP follow-up within 14 days") are proposed from
  the clinician instruction alone; symptom-triggered plans still need a matching patient report.
- `app/coordination.py`: deterministic, validated tools over SQLite tables `providers`, `slots`, `requests`, `tool_calls`.
  Eligibility and network status are separate simulated results. The model can ask only for read-only tools; preparing,
  approving and confirming reuse the existing revision-aware care-task state machine (`PROPOSED → REQUESTED → CONFIRMED →
  RESOLVED`). Arranging an appointment is not treatment.
- Proactive and status messages are rows in `messages`, keyed to the same insight and task IDs, so the inbox, task list and
  conversation share one source of truth.
