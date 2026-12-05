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
| 1 | As Emily, select **Grace**. Presenter tools → advance to the morning review. | STAR's proactive message quoting Emily's observations and Dr. Rivera's plan. |
| 2 | **Find appointment times**. | Provider, insurance checks, and **Let STAR arrange it** with the allowed dates and the Thursday Emily cannot do. |
| 3 | **Arrange within these limits**. | **Ready for your approval**, listing what STAR may use and share. |
| 4 | **Approve and call the office**. | **Calling the clinic**. The phone rings within a few seconds. |
| 5 | Receptionist script below. Let STAR hang up. | **Waiting for confirmation** for about 10 to 20 seconds after the call ends. |
| 6 | Wait. Nothing to click. | **Appointment confirmed** with the date; **Call details** shows the transcript and execution evidence. |

### Receptionist script (use a handset or earbuds, not speakerphone)

1. STAR asks whether a morning appointment in the coming week is available. Say: "I have Thursday at 9 AM."
2. STAR says the family can't do Thursdays and proposes another morning with a time. Say: "Okay, that works."
3. STAR asks: "To confirm, Grace Sebasten is booked for \<weekday\>, \<date\> at 9 AM with Dr. Elena Rivera?" Say: "Yes."
4. STAR says "Thank you. Have a great day." and ends the call. Stay quiet.

STAR does not listen while it is speaking: wait for it to finish, then answer in one sentence.

A plain "Yes" counts only as the answer to STAR's question naming the day and time. No confirmation number is needed.
ElevenLabs' own success flag is shown under **Call details** and does not decide the result.

## Variations

- **Time outside the limits:** confirm a Thursday or an afternoon. STAR shows **Ready for your approval** with that time; nothing is saved until Emily approves it.
- **Failed call:** decline or do not answer. STAR shows **Unable to confirm appointment** and saves nothing. It never redials; Presenter tools → **Simulate provider confirmation** still completes the request.
- **No phone available:** use **Approve simulated request** instead of the call button, then **Simulate provider confirmation**.
- **One exact time:** **Or choose one exact time** keeps the earlier flow; any other time then needs Emily's approval.

## If something goes wrong

| Symptom | Fix |
|---|---|
| No call button | `/health` shows `voice_enabled: false`: check the five variables and restart. |
| "The phone call could not be started" | Nothing was submitted. Read the reason, fix it, approve again. |
| Stuck on **Waiting for confirmation** over a minute | Open **Call details**; the worker keeps polling for 15 minutes and survives a restart. |
| Need to call again for the same request | Reset the demo. One request can place one call. |
| Dates are in April 2026 | The database predates the real calendar: reset the demo. |
