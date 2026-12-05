# STAR

STAR is a care companion for family caregivers. It remembers what a caregiver tells it over time, connects those
observations to the clinician's documented plan, and proposes a follow-up with its evidence.
With the caregiver's approval it arranges the appointment inside limits they set, by a simulated scheduling desk or
by a real phone call to a consenting demo office, and records the appointment only after checking the outcome itself.

The canonical demo is fictional: Emily Sebasten cares for her mother Grace Sebasten (78, Alzheimer's disease, living
at home), whose clinician is Dr. Elena Rivera. All data is synthetic.

## Run locally

Use Python 3.11 through 3.14 and uv.
Run these commands from the repository root.

```sh
uv sync --locked
uv run --locked python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open the [care workspace](http://127.0.0.1:8000) or the [interactive API](http://127.0.0.1:8000/docs).
The first launch seeds two fictional households in an ignored SQLite file.
The default mode runs offline with a prominently labeled scripted model.
Use one server process and the same working directory across restarts.

## Three-minute demo

Primary demo: act as Emily, select Grace and follow [DEMO.md](DEMO.md). Live phone call: [VOICE_DEMO_RUNBOOK.md](VOICE_DEMO_RUNBOOK.md).
A reset replays two weeks of Emily's earlier conversations about Grace into memory, each with its own source, next to
Grace's records and Dr. Rivera's plan. The morning review links them and posts a proactive message to Emily.
Emily can approve one exact time, or let STAR arrange any weekday morning before the plan's deadline, avoiding the
Thursdays she said she cannot do. A time outside those limits is never saved without her approval.

Asthma fallback: act as and select Sarah, choose **Use demo message**, then **Send**.
Reload to see the stored report, follow **Presenter tools**, and select **Advance to next morning**.
Inspect the insight's source records, approve the simulated request, and simulate provider confirmation.
Switch **Demo identity** to Daniel to inspect a separate profile; Sarah's account cannot open Daniel's record.
Select **Main dataset** and **Reset all fictional profiles** to repeat.

### Household permissions

The console acts as simulated household members (`app/access.py`). Sarah (Account Owner) may open Emma's and Ruth's profiles but not Daniel's.
- Caregiving: act as Sarah, select Ruth, ask "How did Mom sleep last night?" for an Oura Ring–attributed answer.
- Restricted access: act as Emma, ask "How is Mom's asthma doing?". The request is refused before any retrieval or model call.
- Wearables: synthetic Oura Ring and Apple Watch observations arrive through `POST /v1/events` as `source_type: wearable`.

See the [presenter runbook](DEMO.md).

## Configure the model and clock

For local configuration, copy the example once and edit the ignored file.

```sh
cp .env.example .env
uv run --locked --env-file .env python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

| Setting | Behavior |
|---|---|
| `LLM_MODE` | `mock` by default. Set `live` to call the configured service. |
| `LLM_MODEL` | In live mode, use an exact model ID available to your account that supports Chat Completions JSON mode. |
| `LLM_API_KEY` | Provider credential. The adapter also accepts an exported `OPENAI_API_KEY`. |
| `LLM_BASE_URL` | Defaults to `https://api.openai.com/v1`. The adapter appends `/chat/completions`. |
| `LLM_TIMEOUT` | Per-request socket timeout in seconds, clamped to 1 through 90. Default 25. |
| `DEMO_MODE` | `true` uses the persisted demonstration clock. `false` runs synthetic profiles against wall time in a separate database and disables the demo endpoints. |
| `WORKER_INTERVAL` | Worker polling interval in seconds, default 2. |
| `CORS_ORIGINS` | Optional comma-separated list of exact development frontend origins. Same-origin requests need no setting. |

Live mode sends the current message and selected synthetic patient context to the configured provider.
The model extracts structured memories, composes answers by choosing attributable excerpts, and proposes evidence-linked actions.
The service validates the JSON and applies permissions locally.
A provider failure leaves the original message available for retry and creates no substitute insight.
See the provider's [JSON mode contract](https://developers.openai.com/api/docs/guides/structured-outputs#json-mode).

## Test

```sh
uv run --locked python -m pytest -q -W error
```

The offline suite uses temporary databases, scripted models and stubbed transport.
To verify a real model after configuring credentials, run this separate smoke test.

```sh
uv run --locked --env-file .env python -m scripts.live_smoke
```

It runs alternate symptom wording, memory recall and a scheduled review in its own temporary database.
An exit status of 2 means live configuration is missing.

## Troubleshooting

- Check [health](http://127.0.0.1:8000/health) for model mode, configuration presence and worker liveness.
- A failed chat line has a retry button. The API accepts the original client message ID for a safe retry.
- A review can return an empty result. Check the selected profile, active patient report, clinician trigger, dataset variant and review log.
- A stalled presentation can use **Run review**. For an offline fallback, restart explicitly in mock mode and reset the synthetic demo.
- SQLite files live under `.runtime/`. A restart reopens them. Reset affects all fictional profiles in the owned demonstration database.

## Integration and limits

Start with a synthetic clinical `POST /v1/events`, replay it with the same ID, then read the selected profile's timeline.
See the [API handoff](API.md), [architecture](ARCHITECTURE.md) and [verification record](IMPLEMENTATION.md).

The only executable care action arranges a follow-up from an explicit clinician plan.
Provider communication (except the optional demo phone call), confirmation, household permissions, location and medical records are simulated.
Urgent-symptom routing is illustrative and has limited phrase coverage.
Use fictional data on loopback only.
Live reasoning quality and clinical suitability require independent evaluation.

## STAR household release

- Households: Sebasten (Emily account owner; Grace care recipient; Leo child) and Morgan (Sarah, Daniel, Emma, Ruth).
- Every request needs a synthetic `X-Acting-User`; missing or unknown identity is rejected (`HOUSEHOLD_AUTH=required`).
- Proactive conversation messages grounded in caregiver observations and clinician plans, scheduling preferences and
  approval-gated appointment coordination with simulated PCP, insurance, eligibility, network, slots and confirmation.
  See [API.md](API.md).
- Optional live phone call through ElevenLabs and Twilio (`VOICE_CALL_ENABLED=true`, see [VOICE_POC.md](VOICE_POC.md)):
  one operator-attended call per approved request, to `DEMO_CLINIC_PHONE_NUMBER` only. The backend checks the date,
  time, provider, approved limits, unavailable days and transcript before saving. No calendar is connected:
  unavailable days come only from what the caregiver said in conversation.
- Not real integrations, not HIPAA compliant, not clinically validated, no production authentication.
