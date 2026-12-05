# Live phone appointment demo runbook

Fictional patient data only. The only number dialed is `DEMO_CLINIC_PHONE_NUMBER` (the consenting mock receptionist).

## Before the demo

1. `.env` has `VOICE_CALL_ENABLED=true` and the four ElevenLabs/phone values. Check without dialing:
   `uv run --locked --env-file .env python -m scripts.voice_smoke --dry-run`
2. Start STAR: `uv run --locked --env-file .env python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`
3. Open http://127.0.0.1:8000, choose **Emily**, open **Presenter tools** → **Reset all fictional profiles**. A reset puts the timeline on this week's real calendar and allows one new call.
4. Have the receptionist's phone in hand, ringer on.

## Demo

| Step | Action | What the conversation shows |
|---|---|---|
| 1 | As Emily, select **Grace**. Presenter tools → advance to the morning review. | STAR's proactive follow-up for Grace's blood pressure recheck. |
| 2 | **Find appointment times**. | Provider (Dr. Elena Rivera), insurance checks, upcoming real dates. |
| 3 | Choose a time, e.g. Friday 9:00 AM, then **Review request**. | **Ready for your approval**. |
| 4 | **Approve and call the office**. | **Calling the clinic**. The phone rings within a few seconds. |
| 5 | Receptionist: answer, then say "Yes, Grace Sebasten is confirmed for Friday, \<date\> at 9 AM with Dr. Rivera." Let STAR hang up. | **Waiting for confirmation** for about 20 seconds after the call ends. |
| 6 | Wait. Nothing to click. | **Appointment confirmed** with the date; **Call details** shows the transcript and execution evidence. |

## Variations

- **Different time:** confirm another time on the call. STAR shows **Ready for your approval** with the new time; nothing is saved until Emily approves it.
- **Failed call:** decline or do not answer. STAR shows **Unable to confirm appointment** and saves nothing. It never redials; Presenter tools → **Simulate provider confirmation** still completes the request.
- **No phone available:** use **Approve simulated request** instead of the call button, then **Simulate provider confirmation**.

## If something goes wrong

| Symptom | Fix |
|---|---|
| No call button | `/health` shows `voice_enabled: false`: check the five variables and restart. |
| "The phone call could not be started" | Nothing was submitted. Read the reason, fix it, approve again. |
| Stuck on **Waiting for confirmation** over a minute | Open **Call details**; the worker keeps polling for 15 minutes and survives a restart. |
| Need to call again for the same request | Reset the demo. One request can place one call. |
| Dates are in April 2026 | The database predates the real calendar: reset the demo. |
