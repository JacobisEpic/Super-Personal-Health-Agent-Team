# Live voice appointment proof of concept

STAR places one real outbound phone call through ElevenLabs' native Twilio integration, negotiates a **fictional** appointment with a consenting human acting as a receptionist, polls for the result, and validates it into a typed outcome.
The adapter is standalone; `app/voice_transport.py` connects it to STAR's appointment workflow as an optional transport.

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

You are the front desk for Dr. Morgan's (fictional) office. When STAR calls about Grace Sebasten:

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
- The adapter writes no care-task state; only `app/voice_transport.py` does, through the existing confirmation path. An appointment arrangement is not medical care.

## STAR integration

Voice is an optional transport for one explicitly approved appointment request (`app/voice_transport.py`). The simulated desk stays the default and is unchanged.

1. **Approval.** `POST /v1/profiles/{pid}/tasks/{tid}/approve` accepts `"transport": "voice"` (default `"simulated"`). Voice is refused with 409 unless `VOICE_CALL_ENABLED=true` and the configuration is complete, and requires a prepared appointment.
2. **One call.** After every existing approval check, STAR dials once with the task ID as the `CallLedger` key. Only the consented `shared` request is spoken (patient, provider, approved time, reason, requester). A failure proven to place no call returns 502 and leaves the task `PROPOSED`. An ambiguous failure keeps the approval, is never redialed, and is marked for follow-up. If an earlier approval dialed but did not commit, the next approval adopts that conversation instead of dialing.
3. **Association.** `voice_calls` (keyed by `task_id`) stores `conversation_id`, `call_sid`, the request sent and the approved time. The `REQUESTED` audit entry carries the `conversation_id`.
4. **Outcome.** The existing worker `tick()` does one `GET` per pending call, so polling survives restarts. A call unfinished after 15 minutes is marked for follow-up.
5. **Confirmation.** If `evaluate()` returns `confirmed` for exactly the approved time, STAR ingests a `provider_confirmation` event (`external_id=voice-<conversation_id>`) through `apply_confirmation`: the task resolves, the appointment is saved and the companion conversation is updated.
6. **Different time.** A confirmed but different time is not saved. The call moves to `needs_approval`; `POST .../tasks/{tid}/voice/approve` with `{client_action_id, proposed_at}` records `REAPPROVED` and then the confirmation, and `POST .../voice/decline` hands off to a person.
7. **Anything else** (`not_confirmed`, `review_required`, `call_failed`, timeout) leaves the task `REQUESTED` with a conversation message. `/v1/demo/confirm` still works for it.

### Frontend contract (for Codex)

| Field | Meaning |
|---|---|
| `GET /health` → `voice_enabled` | Show the "Approve and call the office" action only when true. |
| approve body `transport: "voice"` | Places the call. Omit for the simulated desk. |
| `task.voice` | `null`, or `{state, conversation_id, approved_at, proposed_at, proposed_label, reasons}`. |
| `task.voice.state` | `pending` (call in progress), `confirmed`, `needs_approval`, `follow_up`, `superseded`. |
| `needs_approval` | Offer `voice/approve` (send back `task.voice.proposed_at`) and `voice/decline`. Both need permission to act. |
| Messages | Voice updates are ordinary `status` messages; `result.state` is `REQUESTED`, `VOICE_CHANGED`, `VOICE_FOLLOW_UP`, `VOICE_DECLINED` or `CONFIRMED`. |
| Confirmation source | `source_name` is `Phone call to scheduling desk`. |

`app/static/app.js` has a minimal implementation of this contract; the existing 2.5 s refresh picks up every change.

### Live agent compatibility (verified against the configured STAR agent)

- The agent's prompt reads `{{scheduling_preferences}}`; the adapter sends it alongside `preferred_window` (the approved time, with its year).
- The agent collects `scheduling_status` (`scheduled`, `no_availability`, `need_to_call_back`, `referred_to_portal`, `failed`), `confirmed_date`, `confirmed_time`, `confirmed_provider` and `clinic_notes`. `collected()` maps these onto the adapter's fields; only `scheduled` counts as confirmed.
- The agent published on 2026-12-05 collects both sets (12 fields). When the adapter's own names are present they are used and the `confirmed_*` set is ignored.
- `confirmed_time` may be 12-hour ("9:00 AM"). A timezone is rarely spoken, so `appointment_timezone` comes back null (or is not collected): the request's zone then applies. A stated zone must be valid and match.
- `analysis.call_successful` follows the agent's evaluation criteria in ElevenLabs. `failure` blocks a confirmation (`analysis_marked_call_failed`), so a criterion the agent's prompt cannot satisfy makes every call unconfirmed. If no year was spoken on the call and the collected date is outside the authorized range, it is read as the next occurrence of that month and day.

### Real calendar

`DEMO_CALENDAR=real` (the default when live calls are enabled) moves the whole fictional timeline by whole weeks, keeping weekdays and New York wall-clock times, so the review morning is the next Tuesday on or after today and every offered appointment is a real upcoming date. The offset is stored in the `calendar` table when the demo data is seeded or reset; an existing database keeps its timeline until it is reset. `fixed` keeps April 2026.

### States and evidence

| `task.stage` | Shown as |
|---|---|
| `ready_for_approval` | Ready for your approval (a prepared request, or a different time the office offered) |
| `calling` | Calling the clinic (`task.voice.phase` is `initiated` or `in-progress`) |
| `waiting` | Waiting for confirmation (call ended, result pending; also the simulated desk) |
| `confirmed` | Appointment confirmed |
| `unable_to_confirm` | Unable to confirm appointment (nothing saved) |

`GET /v1/profiles/{pid}/tasks/{tid}/voice` returns the stored call: request sent, outcome with transcript and collected data, reasons, and timings (`call_duration_secs`, `post_call_processing_secs`, `total_secs`). The conversation shows it under **Call details**; Presenter tools has the same button.

### Browser demonstration

```sh
# .env: VOICE_CALL_ENABLED=true plus the four ElevenLabs/phone values
uv run --locked --env-file .env python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

As Emily on Grace's profile: advance to the morning review, find appointment times, choose one, review the request, then **Approve and call the office**. Answer the phone as the receptionist and confirm the approved time. STAR records the appointment a few seconds after the call's analysis is ready. Each task can be called once; reset the demo to call again.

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

- **Automated:** 175 tests pass offline (`uv run --locked python -m pytest -q -W error`), including 11 for the STAR workflow in `tests/test_voice_workflow.py`. All HTTP is stubbed.
- **Dry run:** verified locally with placeholder configuration; no request sent.
- **Browser page:** served locally; state, masking and refusal while disabled verified with curl.
- **Live call: NOT yet verified.** No ElevenLabs credentials were available in the build environment, and no ElevenLabs-initiated outbound conversation has been observed. The response-field handling follows the official API reference, not a captured live response.

## Known limitations

- Confirmation-language detection is a keyword heuristic over the receptionist's turns; it is a guard, not proof.
- Field nesting is taken from the API reference; the first live call should be saved with `--output` and compared.
- Constraints are fixed for the demo (weekday mornings 08:00–12:00, next 14 days, America/New_York).
- The browser page holds call state in memory; it resumes a `pending` ledger entry on restart but serves one call per day per scenario.
