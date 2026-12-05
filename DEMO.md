# Three-minute demonstration

## Primary story: Maya coordinates care for her father Raj

Open **Presenter tools** (under **Menu** on mobile) and select **Maya Patel** as the demo identity.
Under **Reset fictional data**, choose **Main dataset** and **Reset all fictional profiles**.
Use the patient selector to view **Raj Patel**.

| Time | Action and expected result |
|---|---|
| 0:00-0:25 | Show Raj's records: PCP Dr. Elena Rivera, the March cardiology visit and Apple Watch steps. Show Maya can view Raj and Leo but not the Morgans. |
| 0:25-0:45 | Send "Dad prefers morning appointments." It is saved as a preference memory from Maya's caregiver conversation. |
| 0:45-1:15 | **Advance to next morning**. The worker pulls two upstream cardiology records (sync), reviews Raj and posts a proactive message: a PCP blood pressure follow-up is due within 14 days and unconfirmed. |
| 1:15-1:45 | Send "Can you help me book his follow-up appointment?" The reply lists the PCP, the insurance card (masked), simulated eligibility, simulated network status, and options with morning times first. |
| 1:45-2:15 | In the conversation open **See appointment times**, inspect **Insurance checks**, and choose the 9:00 AM option (four business days after the reset date) to see the exact draft. Choose **Approve simulated request**. Status is "Request sent" until confirmation. |
| 2:15-2:40 | In **Presenter tools**, select **Simulate provider confirmation**. Chat shows the confirmation and the appointment is remembered. Open **Visit summary** to see source-backed items. |
| 2:40-3:00 | Switch **Demo identity** to Leo: Raj is restricted, and "What medicine does Grandpa take?" is refused. Optional: Sarah can view Ruth but not approve for her. |

Failure controls (API): `POST /v1/demo/slots/slot_rv_2/unavailable` before approval gives a 409 and requires a new choice;
`POST /v1/demo/providers/prov_rivera/status {"status":"offline"}` gives a 503 with nothing submitted.

## Fallback story: Sarah's asthma follow-up

Start the service using the [README](README.md), act as Sarah and select Sarah.
Check the displayed model mode and worker status.
In **Presenter tools**, open **Reset fictional data**, select **Main dataset** and choose **Reset all fictional profiles**.
The clock should read the current Eastern date and time, with three clinical records and no insights or tasks. All scenario dates are relative to the reset.

| Time | Action and expected result |
|---|---|
| 0:00-0:25 | Show the Hospital A allergy record and Hospital B discharge plan. Open the discharge source and point out the deadline two days after the reset date. |
| 0:25-0:55 | In **Presenter tools**, choose **Use demo message**, then **Send**. The casual nighttime cough report becomes a patient-reported memory alongside the running routine. Reload to show both persist. |
| 0:55-1:30 | Open **Presenter tools** and choose **Advance to next morning**. The clock moves to 8 a.m. Eastern the next day. A synthetic regional event arrives and the scheduler runs without a health question. |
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
