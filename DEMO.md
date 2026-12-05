# Three-minute demonstration

## Primary story: Emily coordinates care for her mother Grace

Open **Presenter tools** (under **Menu** on mobile) and select **Emily Sebasten** as the demo identity.
Under **Reset fictional data**, choose **Main dataset** and **Reset all fictional profiles**.
Use the patient selector to view **Grace Sebasten**.

| Time | Action and expected result |
|---|---|
| 0:00-0:25 | Show Grace's records (Alzheimer's disease, Dr. Elena Rivera, the recent visit and its plan) and the conversation: two weeks of Emily's earlier messages about repeated questions, afternoon confusion, memory trouble and more medication reminders. Open **Memory** to see each one with its source. |
| 0:25-1:00 | **Advance to next morning**. The background review links Emily's observations to Dr. Rivera's plan and posts one proactive message that quotes both with dates. It draws no clinical conclusion. Open **Why this appeared** for the sources. |
| 1:00-1:30 | **Find appointment times**. STAR shows the provider, insurance checks and **Let STAR arrange it**: any weekday morning before the deadline, not Thursday, with a link to the message where Emily said she cannot do Thursdays. |
| 1:30-2:00 | **Arrange within these limits**. The review sheet lists exactly what STAR may use and share. Choose **Approve simulated request** (or **Approve and call the office** for the live call). |
| 2:00-2:30 | Simulated path: **Presenter tools** → **Simulate provider confirmation**. The desk confirms the first open time inside the limits; the conversation shows **Appointment confirmed**. |
| 2:30-2:45 | Open **Observation summary for the visit**: Emily's stored observations and the plan, each with its source. |
| 2:45-3:00 | Switch **Demo identity** to Leo: Grace is restricted, and "What medicine does Grandma take?" is refused. Optional: Sarah can view Ruth but not approve for her. |

Evidence checks: withdrawing the matching observations in **Memory** makes the suggestion stale until the next review; running the review again never creates a second task.
One exact time can still be approved under **Or choose one exact time**.

Failure controls (API): `POST /v1/demo/slots/slot_rv_2/unavailable` before approval gives a 409 and requires a new choice;
`POST /v1/demo/providers/prov_rivera/status {"status":"offline"}` gives a 503 with nothing submitted.

## Fallback story: Sarah's asthma follow-up

Start the service using the [README](README.md), act as Sarah and select Sarah.
Check the displayed model mode and worker status.
In **Presenter tools**, open **Reset fictional data**, select **Main dataset** and choose **Reset all fictional profiles**.
The clock should read April 13 at 5 p.m. Eastern, with three clinical records and no insights or tasks.

| Time | Action and expected result |
|---|---|
| 0:00-0:25 | Show the Hospital A allergy record and Hospital B discharge plan. Open the discharge source and point out the April 15 deadline. |
| 0:25-0:55 | In **Presenter tools**, choose **Use demo message**, then **Send**. The casual nighttime cough report becomes a patient-reported memory alongside the running routine. Reload to show both persist. |
| 0:55-1:30 | Open **Presenter tools** and choose **Advance to next morning**. The clock moves to April 14 at 8 a.m. A synthetic regional event arrives and the scheduler runs without a health question. |
| 1:30-1:55 | Open **Why this appeared** in the conversation. Inspect the clinician instruction and patient report. The mock scenario also includes tree pollen, sensitivity and outdoor activity as possible context. |
| 1:55-2:20 | Choose **Review request**, read the draft, approve it, then simulate confirmation in **Presenter tools**. The audit shows approved, requested, confirmed and resolved. Open **Read confirmation** to see the appointment. |
| 2:20-2:40 | Choose **Run review** and verify one arrangement remains resolved. Switch **Demo identity** to Daniel to see his wellness visit and evening reading routine, with no Sarah chat or task. |
| 2:40-3:00 | Switch back to Sarah and open **Review activity**. Show the scheduled trigger, demo-clock initiator, model mode and evidence IDs. |

The confirmation satisfies the obligation to arrange a visit.
Attendance and symptom resolution are unknown.
Live mode can select different supporting context or decline a proposal.
The scripted model gives the reproducible offline presentation.

## Controls and recovery

- **Inject environment event** imports a synthetic observation for the selected profile. It uses the same ingestion contract as partner feeds.
- **Run review** uses the same processing and validation path with a manual trigger.
- **Already confirmed** suppresses the arrangement task even after a symptom report.
- **No care plan** prevents the system from inventing a clinician instruction or deadline.
- **No pollen** still allows an evidence-backed follow-up.
- For a correction, send “Actually, I meant I woke up coughing once, not twice.” Inspect the active fact and its new source. The prior version remains available through the memory API.
- If the live model times out, retry the saved message. For a reliable fallback, stop the server, run the command below, reset the main dataset and replay the script.

```sh
LLM_MODE=mock DEMO_MODE=true uv run --locked python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

For a recording, check the model badge, reset first, record the evidence and confirmation, then reset again.
For a restart proof, stop and restart the service from the same working directory before resetting.
