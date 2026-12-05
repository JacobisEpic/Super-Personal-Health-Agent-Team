# One-minute caregiver demonstration

Start STAR from the release checkout with the existing ChatGPT sign-in and voice configuration.

```sh
uv run --locked --env-file .env python -m scripts.caregiver_demo
```

Open [Emily’s conversation about Grace](http://127.0.0.1:18420/?actor=emily&patient=grace).
On a fresh presentation database the launcher runs the live review before opening the server.
The conversation and its recommendation persist across restarts in `.runtime/caregiver/star.sqlite3`.

| Time | What to show |
|---|---|
| 0:00-0:12 | Read STAR’s follow-up offer. Emily’s earlier conversations are above it. |
| 0:12-0:30 | Ask “Why are you suggesting this?” STAR explains which observations fit Dr. Rivera’s instruction and links to the records. |
| 0:30-0:50 | Say “Yes, please arrange that for me.” The approval sheet opens with the provider, deadline, morning preference, and the Thursdays Emily ruled out. |
| 0:50-1:00 | Review the details and choose **Approve and call the office** to start Devin’s voice workflow. |

The phone conversation and confirmation can continue after the one-minute presentation.
For a rehearsal, close the approval sheet before dialing.
The application records a confirmed visit when the backend verifies the office’s response against the approved limits.

## Fallback story: Sarah's asthma follow-up

Start the service using the [README](README.md), act as Sarah and select Sarah.
Check the displayed model mode and worker status.
In **Tools**, open **Reset sample records**, select **Main dataset** and choose **Reset all sample profiles**.
The clock should read April 13 at 5 p.m. Eastern, with three clinical records and no insights or tasks.

| Time | Action and expected result |
|---|---|
| 0:00-0:25 | Show the Hospital A allergy record and Hospital B discharge plan. Open the discharge source and point out the April 15 deadline. |
| 0:25-0:55 | In **Tools**, choose **Use example message**, then **Send**. The casual nighttime cough report becomes a patient-reported memory alongside the running routine. Reload to show both persist. |
| 0:55-1:30 | Open **Tools** and choose **Advance to next morning**. The clock moves to April 14 at 8 a.m. A synthetic regional event arrives and the scheduler runs without a health question. |
| 1:30-1:55 | Open **Why this appeared** in the conversation. Inspect the clinician instruction and patient report. The mock scenario also includes tree pollen, sensitivity and outdoor activity as possible context. |
| 1:55-2:20 | Choose **Review request**, read the draft, approve it, then simulate confirmation in **Tools**. The audit shows approved, requested, confirmed and resolved. Open **Read confirmation** to see the appointment. |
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
