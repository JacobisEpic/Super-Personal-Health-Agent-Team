# Live voice appointment proof of concept

STAR places one real outbound phone call through ElevenLabs' native Twilio integration, negotiates a **fictional** appointment with a consenting human acting as a receptionist, polls for the result, and validates it into a typed outcome.
It is standalone: nothing in STAR's main app, database or care-task workflow is modified.

## Architecture

| Piece | File | Role |
|---|---|---|
| Adapter | `app/voice.py` | Config, outbound call, polling, outcome validation, duplicate-call ledger. Standard library HTTP only. |
| Smoke test | `scripts/voice_smoke.py` | Operator-attended CLI: dry run, typed `CALL` confirmation, poll, print, save JSON. |
| Browser demo | `scripts/voice_demo.py`, `scripts/voice_demo.html` | Development-only page on its own port. Not mounted in STAR. |
| Tests | `tests/test_voice.py` | Stubbed HTTP only. No test touches the network. |

Flow: `POST /v1/convai/twilio/outbound-call` → `conversation_id` + `callSid` → poll `GET /v1/convai/conversations/{id}` every 3 s (default 600 s budget) until `status=failed`, or `status=done` **and** `analysis.data_collection_results` is populated → `evaluate()`.
No webhook, tunnel, Twilio SDK or Twilio credentials are used.

## Required ElevenLabs configuration

Agent **STAR** (voice Brian), with:

- Dynamic variables, exactly: `patient_name`, `provider_name`, `appointment_reason`, `preferred_window`, `caregiver_name`, `current_date`, `timezone`.
- Data collection items, exactly: `appointment_confirmed` (boolean), `appointment_date` (string, YYYY-MM-DD), `appointment_time` (string, 24-hour HH:MM), `appointment_timezone` (string, IANA such as `America/New_York`), `provider_name` (string), `confirmation_reference` (string), `failure_reason` (string).
- End-call tool enabled.
- A Twilio phone number imported under **Phone Numbers**; its ID is `ELEVENLABS_PHONE_NUMBER_ID`. On a Twilio trial account the destination must be a verified caller ID.

## Environment variables

```dotenv
VOICE_CALL_ENABLED=false          # must be true to dial; dry runs ignore it
ELEVENLABS_API_KEY=               # needs ElevenAgents (convai) access
ELEVENLABS_AGENT_ID=
ELEVENLABS_PHONE_NUMBER_ID=
DEMO_CLINIC_PHONE_NUMBER=         # E.164, the consenting mock receptionist
```

The destination is read only from `DEMO_CLINIC_PHONE_NUMBER`. No function, CLI flag or HTTP route accepts a destination.

## Install and run

```sh
uv sync --locked
cp .env.example .env              # fill in the voice variables; .env is git-ignored
uv run --locked --env-file .env python -m scripts.voice_smoke --dry-run      # no external call
uv run --locked --env-file .env python -m scripts.voice_smoke --transcript --output .runtime/voice_result.json
uv run --locked --env-file .env python -m scripts.voice_smoke --resume <conversation_id>   # re-poll, never redials; works with VOICE_CALL_ENABLED=false
uv run --locked python -m pytest -q -W error tests/test_voice.py               # offline tests
```

Optional browser page (separate from STAR on port 8000):

```sh
uv run --locked --env-file .env python -m uvicorn scripts.voice_demo:app --host 127.0.0.1 --port 8001
```

Exit codes for the smoke test: `0` confirmed or dry run, `1` cancelled or duplicate, `2` configuration/provider error, `3` call completed without a valid confirmation.

## Mock receptionist instructions

You are the front desk for Dr. Morgan's (fictional) office. When STAR calls about Raj Patel:

1. Answer and ask how you can help. Ask for the patient's name.
2. Offer one weekday morning slot inside the next two weeks, for example "Monday the 7th at 9:30 AM".
3. When STAR accepts, confirm explicitly: "You're confirmed for Monday, December 7th at 9:30 AM with Dr. Morgan. Your confirmation number is M-1-2-3."
4. Let STAR end the call.

Negative runs worth trying: offer only a Saturday or afternoon slot; offer a slot but say "I'll call you back to confirm"; decline to book; let it ring to voicemail. Each must produce a non-confirmed result.

## Outcome rules

`confirmed` requires all of: the conversation, agent and call SID match the call we placed; the call was answered; `appointment_confirmed` is true; valid date, HH:MM time and timezone; timezone equals the request's; provider matches; no `failure_reason`; analysis did not mark the call failed; date inside the authorized range, on a weekday, between 08:00 and 12:00; and a receptionist turn contains explicit, non-negated confirmation language. That exchange is kept as `evidence_excerpt`.
Otherwise the status is `not_confirmed` (agent reported no booking), `call_failed` (failed, busy, voicemail, no answer, or the receptionist never spoke), or `review_required` (missing, contradictory or out-of-constraint data).
Values from the call are never filled in or guessed.

## Safety

- Fictional patient data only. One configured, consenting destination. Never a real provider.
- Dialing requires `VOICE_CALL_ENABLED=true` plus typed `CALL` (CLI) or an explicit acknowledgement checkbox (browser).
- `CallLedger` (`.runtime/voice_calls.json`) reserves a key **before** dialing. Ambiguous failures (timeout, connection drop, HTTP 5xx, unreadable HTTP 200, success without an ID) keep the reservation and are never retried; only failures proven to place no call release it. The smoke test and browser page share one key per scenario day, so neither can redial the other's call. Resume validates against the date window recorded with the original call. Delete the ledger entry to deliberately call again.
- The adapter writes no care-task state. An appointment arrangement is not medical care.

## Integration contract (not implemented yet)

STAR's appointment workflow (`app/coordination.py`, merged to `main` in PR #3) already prepares a request, takes patient approval, and records a `provider_confirmation` event through `apply_confirmation`. Voice should be an alternative *transport* for that request, not a second state machine:

1. **Invocation.** In `submit_request`, after approval and only when `VOICE_CALL_ENABLED=true`, build an `AppointmentRequest` from the prepared request (patient, provider, reason, slot window, requester) and call `place_call(client, ledger, key=task_id, request)`. Otherwise keep today's simulated desk.
   **Disclosure.** Build the call's dynamic variables only from the prepared request's consented `shared` dict (`patient`, `provider`, `appointment`, `reason`, `insurance`, `requested_by`). The agent prompt must not disclose anything beyond it.
2. **Association.** Store `conversation_id` and `call_sid` on the existing `requests` row (new nullable columns, or a `voice_calls` table keyed by `task_id`). The task stays `REQUESTED`. Use `task_id` as the ledger/idempotency key so a double approval cannot dial twice.
3. **Restart.** The existing worker `tick()` finds `REQUESTED` tasks with a pending `conversation_id` and calls `get_conversation()` once per tick (non-blocking) instead of `wait_for_result()`; the persisted ID makes this restart-safe.
4. **Confirmation.** For a `confirmed` outcome, ingest a `mock_provider` / `provider_confirmation` event with `external_id=conversation_id`, `task_id`, `plan_item_id`, `appointment_at=outcome.appointment_at`, and text containing `evidence_excerpt`. `apply_confirmation` then runs its existing checks and moves the task to `CONFIRMED`/`RESOLVED`. Replaying the same conversation is idempotent through the immutable-source rule.
5. **Other outcomes.** `not_confirmed`, `review_required`, `call_failed` and timeouts record a tool call / audit entry and leave the task `REQUESTED` for human follow-up. They never resolve the plan.
6. **Companion chat.** Post an agent message to the patient's conversation from the outcome: confirmed date/time and reference, or "the call did not confirm an appointment; a person needs to follow up".
7. **Fallback.** With voice disabled or unconfigured, the simulated desk and `/v1/demo/confirm` behave exactly as today.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| `authentication_failed` | Wrong key, or key lacks ElevenAgents permission. |
| `provider_error` HTTP 422 | Wrong agent/phone-number ID, or number not imported in ElevenLabs. |
| `provider_error: did not start the call` | Twilio rejected the destination (trial accounts: verify the caller ID). |
| `ambiguous_initiation` | Check the ElevenLabs Conversations page; resume with `--resume <id>` if a call exists. |
| `poll_timeout` while "Analyzing" | Data collection is not configured, so `data_collection_results` stays empty. |
| `review_required: dynamic_variables_mismatch` | The conversation was started with different variables; it is not ours. |
| `no_explicit_receptionist_confirmation` | The receptionist offered but did not clearly confirm. Say "confirmed" or "booked". |

## Verification status

- **Automated:** 52 voice tests plus the existing suite pass offline (`uv run --locked python -m pytest -q -W error`, 133 passed after merging `main`).
- **Dry run:** verified locally with placeholder configuration; no request sent.
- **Browser page:** served locally; state, masking and refusal while disabled verified with curl.
- **Live call: NOT yet verified.** No ElevenLabs credentials were available in the build environment, and no ElevenLabs-initiated outbound conversation has been observed. The response-field handling follows the official API reference, not a captured live response.

## Known limitations

- Confirmation-language detection is a keyword heuristic over the receptionist's turns; it is a guard, not proof.
- Field nesting is taken from the API reference; the first live call should be saved with `--output` and compared.
- Constraints are fixed for the demo (weekday mornings 08:00–12:00, next 14 days, America/New_York).
- The browser page holds call state in memory; it resumes a `pending` ledger entry on restart but serves one call per day per scenario.
- `wait_for_result` blocks; STAR integration should poll once per worker tick instead.
