# STAR frontend implementation plan

## Release target

In three minutes, a judge should see Sarah share a change, STAR remember it, a scheduled review connect it to her discharge instruction, and Sarah decide whether to request a fictional appointment.
On phone and desktop, the first screen should tell the user whose information they are seeing and what they can do next.
This is a proposed coding session.
The [audit and baseline screenshots](UX_AUDIT.md) document the current product.

Use the existing same-origin HTML, CSS and JavaScript.
The service retains authority over patient access, retrieval, evidence validation and every state transition.
Use data-driven text and dates so alternate fixtures, corrected evidence, different patients and live model responses work through the same UI.

## Low-fidelity screens

These are content and interaction sketches.
Visible names, dates, evidence and appointment times come from the selected person's records.
Brackets denote actions.
Use the phone reading order for the DOM at every width.
Desktop can put the companion beside upcoming items below the main decision.

**Home with a morning decision.** A patient can identify the person, reason and next action in one glance.

```text
STAR                      [Family: Sarah Morgan]
Fictional demo · Scripted AI          [Presenter]
[Home]   [Records]                    [Ask STAR]

Sarah Morgan                         Tue, Apr 14
Needs your review
Sarah's follow-up needs review
Sarah reported coughing at night. Hospital B asked
her to arrange a follow-up by Wed, Apr 15.
STAR hasn't found a confirmation in these records.
[Review request]              [Why this appeared]

Coming up
Confirmed appointments will appear here.

Ask STAR about Sarah
[Tell STAR what changed]    [What did I report?]

Family                                 [See family]
Sarah Morgan · Viewing      Daniel Morgan · [View]
```

The last row illustrates the two-profile main fixture.
Render the server-allowed roster after household integration.
On a quiet day, replace the decision block with “No requests waiting for your review” and promote the companion.
Show a documented arrange-by instruction as an attributed record or a known upcoming responsibility, separately from any personalized suggestion.
Once an appointment exists, use its date and time in Coming up and retire the active decision.

**Review and evidence.** The user can decide whether to approve the exact message STAR prepared.

```text
[Back to Sarah]                Sarah Morgan
Review follow-up request       Arrange by Apr 15

[Why this appeared ▾]
Hospital B · Apr 8 · Discharge instructions
  “Arrange follow-up within 7 calendar days.”
Sarah · Apr 13 · Reported symptom
  “Work's been fine, but I woke up coughing twice this week.”
[Read discharge record]     [Read Sarah's report]
[Other context (3)]         Appointment may exist elsewhere.

Message to the simulated scheduling desk
  {full, unchanged task.draft}
Demo only. Approving records a simulated request.
[Approve simulated request]                 [Dismiss]
```

The excerpt labels describe two sources with different authority.
Optional regional observations belong in the expandable context.
After approval the same surface reads “Simulated request sent · Waiting for confirmation” and has no second approval.
After a matching confirmation, it reads “Appointment arranged · Apr 15, 10:30 a.m. EDT” and “Attendance is unknown,” with a link to the confirmation.

**Companion and Records**

The conversation lets Sarah recall what she told STAR.
Records lets her check the source behind a decision.

```text
Ask STAR about Sarah             Sarah's records
[Back to Home]                   [Back to Home]
Conversation                     Recent changes
Sarah · Apr 13                   Apr 14 · Simulated confirmation
  I woke up coughing twice.        [Appointment details]
STAR · Saved report              Apr 13 · Sarah's report
  [What STAR remembers]            [Read original report]
[What did I say about coughing?] Apr 8 · Hospital B
[Message about Sarah ...] [Send]   [Discharge instructions]
```

**Family and access, after integration.** A caregiver can switch subjects deliberately and see the relationship supporting access.

```text
Family access                          [Close]
Using STAR as Sarah Morgan · Demo identity
Viewing Sarah Morgan
Sarah Morgan       You                 [Viewing]
Emma Morgan        Your child          [View Emma]
Ruth Alvarez       You help with care  [View Ruth]

Viewing Ruth Alvarez                   [Family]
Using STAR as Sarah Morgan
[Ask STAR about Ruth]                  [Ruth's records]
```

Show server-provided relationships and only permitted profile links.
An explicitly returned restricted roster entry may be shown as “Access unavailable” in access details, without health status, counts or a link.
Keep the presenter identity simulator separate from choosing the patient.
Use a plain two-person demo picker on main until Devin's capability is available.

## Implementation sequence

Estimated time for one focused session is **about three hours**, including rehearsal, on an agreed integration head.
Cut P1 before compressing the final rehearsal.
If integration is still moving, ship the per-patient P0 demonstration on the agreed baseline and describe household grants as upcoming.

### Baseline, 15 min

Confirm the presentation surface and integration head.
Run the existing demo from [README](README.md) and [DEMO](DEMO.md).
Inspect current diffs for the three static files.

**Depends on** Team choice of final surface · Devin's branch tips below.

**Done when**

- Record the selected head and model mode.
- Observe one scheduled suggestion, one confirmation and distinct permitted profiles before editing.

### 1. P0 shell and context, 30 min

In `app/static/index.html` and `styles.css`, establish Home then Records, patient-named companion, compact Family picker and presenter disclosure.
Adapt startup/switch handlers in `app/static/app.js`.

**Depends on** baseline · reuse existing DOM targets and scoped request helper on the selected head.

**Done when**

- At 390 × 844 and 1440 × 900 the active person and primary action are in the first viewport.
- Reloading Daniel retains a revalidated selection or clearly prompts for a choice.
- Switching clears old content and dialogs before the new read.

### 2. P0 single next step, 35 min

In `app/static/app.js`, compose existing insights and tasks into one attention list.
Use HTML/CSS for a single review surface, Upcoming and a compact chat entry.

**Depends on** 1 · `insights.task_id`, `tasks.id`, task state, freshness and cited roles.

**Done when**

- One current task creates one named card.
- The primary button opens the draft.
- No-candidate, dismissed and stale states expose no approval.
- Scoped dates survive reload.
- A new scheduled item appears while chat is closed.

### 3. P0 evidence, consent and outcome, 35 min

Extend the existing source dialog and task handlers in `app/static/app.js`, `index.html` and `styles.css`.
Display two essential excerpts, optional sources, full draft, pending state and dated confirmation.

**Depends on** 2 · source, approval and confirmation contracts below.

**Done when**

- Clinician/report sources open in two activations or fewer from Home.
- Review then approval takes two deliberate activations.
- Replay cannot duplicate the request.
- A changed revision requires a new review.
- Confirmed time and synthetic origin are visible without opening JSON.

### 4. P0 companion and presenter, 25 min

Keep sending, recall, message retry and source links in `app/static/app.js`.
Move example fill, clock advance, manual review, environment injection, simulated confirmation, variant/reset controls and diagnostics behind presenter tools in `index.html`.
Use `styles.css` for focus and compact context.

**Depends on** 1-3 · existing demo-mode and model-mode flags · preserve readiness branch feedback.

**Done when**

- One Home action opens a composer for the named patient.
- Reload shows the saved report.
- Presenter can advance, return to the new item and simulate confirmation.
- `DEMO_MODE=false` exposes no simulation mutations.
- Model mode stays visible.

### 5. P0 rehearsal and release check, 35 min

Run the gates below, make focused frontend fixes, update the timed instructions in `DEMO.md` with its owner, and rehearse twice.

**Depends on** 1-4 on the actual presentation head.

**Done when**

- The three-minute script completes at both viewport sizes.
- Repeated actions leave one request and every view shows the selected person.
- Keyboard access, mobile reading order and model/simulation disclosures pass.
- Applicable offline suite passes.

### 6. P1 deeper Records and memory, 25-40 min

In the same static files, add dated history, original-source labels, “What STAR remembers,” correction guidance and one context-sensitive suggested question.

**Depends on** P0 green · existing scoped memory, messages, sources and timeline.

**Done when**

- An active report opens its correct original.
- A correction is distinct from a clinical record.
- Suggested recall returns a supported excerpt or the actual unknown response.
- History stays reachable after closure.

### 7. P1 loading, recovery and accessibility polish, 20-35 min

In `app/static/app.js` separate diagnostic and patient reads, show section-level recovery and startup Retry.
In `styles.css` and HTML refine targets, names and focus restoration.

**Depends on** 1-5 · preserve generation checks and the stale-approval rules even in partial renders.

**Done when**

- Blocking the review log leaves loaded patient content usable.
- Failed patient reads never become empty/no-alert claims.
- Restoring connectivity and pressing Retry recovers without reload.
- Polls preserve typing, focus and open details.

### 8. P1 family access presentation, 20-35 min after merge

Integrate the branch's existing actor/subject controls with the Family sketch in the three static files.
Expose appropriately attributed caregiver and wearable records where available.

**Depends on** Devin's merged, verified household API and tests · no parallel permissions implementation.

**Done when**

- Sarah can open Emma or Ruth, Daniel is restricted for Sarah, and inaccessible data never appears during a switch, in chat, an aggregate, a source or a status message.
- Unknown actor and denied access recover safely.

### 9. P2 shared responsibilities and access management

Specify assigned caregiver ownership, inbound sharing/revocation and longer-term trends before building UI.
Future contract discussions belong with the owners of `API.md` and `ARCHITECTURE.md`.

**Depends on** Explicit authorization, assignment and time-series contracts plus user validation.

**Done when**

- A future design can answer who granted what to whom and who owns an action from authoritative fields.
- Defer controls and aggregate claims until then.

## Data and interaction rules for the implementer

- **Build from scoped responses.** Use `GET /v1/profiles`, `/health` and the existing `/v1/profiles/{id}/` reads.
  Retain the active refresh cadence and stale-response guards.
  Pair insight and task by `task_id` within the same patient, never by title or position.
  If either required read fails or an item has no matching current evidence, show a bounded status and withhold approval.
- **Handle early and historical records.** For an initial plan, read `payload.care_plan_items[].instruction` and calendar `due_date` from the clinical source.
  A date alone cannot establish an outstanding obligation.
  When the task/confirmation link is ambiguous, label it as a dated instruction in Records.
  Read provider confirmations via scoped sources filtered to `mock_provider`.
  The already-confirmed variant can have a confirmation without a task.
  For a resolved task use its `resolution_event_id`.
  Deduplicate the same confirmation by source ID.
  Format `payload.appointment_at` in the patient's timezone and keep a date-only deadline as a local calendar date.
  A failed confirmation read gets “Appointment details unavailable” and a retry.
- **Keep the exact consent boundary.** Render the loaded draft and its displayed revision together.
  Send `client_action_id` and that `expected_revision` on the existing approve route.
  Reuse the action ID for retries of the same intent.
  On 409, refresh the draft, explain what changed, and require a new decision.
  Never silently apply a poll-updated revision behind an open approval or derive approval from a click on “Why.”
  Preserve the existing dismiss route, request/confirmation transitions, action history and deduplication.
- **Keep the companion grounded.** Use the stored transcript and active facts with their original sources.
  For prompts, prefill and let the user send.
  For example, “What did I say about coughing?” worked on the main scripted fixture.
  Preserve message IDs on retry, failed/pending status, actual model responses, and the existing urgent-symptom response.
  If live mode is configured, identify that the message and selected synthetic context go to the configured provider in the demo/model explanation.
- **Protect identity on every change.** Prefer a session-scoped selection keyed to the actor.
  Revalidate it against the fresh allowed roster before any patient fetch.
  On an actor/subject transition, clear drafts, counts, dialogs, approval state and cached detail.
  Reject late reads for either old identity.
  Lock context for an in-flight mutation, then refresh the matching subject.
  A 401/403 clears any exposed clinical data and offers an allowed selection.
  A 404 source can say “Record unavailable.”
- **Keep failure and success truthful.** On initial load keep named writes disabled until context resolves.
  After a send or approval, distinguish a confirmed mutation from a failed follow-up read.
  Reload the stored result before inviting a repeat.
  Announce a new actionable item once and retain the reader's position.
  Do not let a late diagnostic read clear another section's error or overwrite the foreground action.
- **Make presenter controls reversible and visible to their audience.** The drawer shows the actual live/scripted badge, worker state, synthetic clock and scoped review history.
  It can reveal the original event payload, import time, IDs and source-level details.
  Label the reset's scope (“Reset all fictional profiles”) and keep controls reachable for the existing reproducible demo.

## Integration boundaries

| Head inspected | Existing work to retain | Merge procedure |
| --- | --- | --- |
| `main@0a1d8a8` | Two demo adults, seeded memories, no-build page, profile-generation guards, evidence revisions, safe replay and distinct scheduling/attendance semantics | Select as the fallback surface if team integration is unavailable<br>Use demo wording for the profile selector |
| `devin/1796442321-household-permissions@3918bf3` | All three static files and the API/docs change<br>`GET /v1/household`, `X-Acting-User`, disabled restricted entries, author attribution, mobile header and synthetic wearable input already exist | Build on the agreed integrated version<br>Retain the branch's request helper on every scoped read, chat, source, action and demo call<br>Preserve filtered advance results<br>Adapt existing controls incrementally |
| `devin/1796442075-demo-readiness-fixes@133832c` | `app/static/app.js`, `DEMO.md`, model/service and tests change<br>Advance reports review failure and chat IDs have a browser fallback | Reconcile startup, submit, advance and presenter handlers by behavior<br>Re-run readiness and household tests together instead of replacing either file wholesale |

Leave access decisions, background context filtering, wearable ingestion, fixtures, storage and workflow policy with their existing owners.
A missing actor header falls back to the URL patient on the inspected household branch.
This makes dropping the header on a new UI path particularly consequential.
Treat `profile_redirect` as an invitation to select an authorized subject and `access_refused` as a refusal.
Preserve returned text and prevent automatic cross-profile questions.
Keep caregiver authorship separate from patient-reported memory, and label wearable evidence “Synthetic device observation”.
The inspected branch's current memory renderer classifies every non-patient source as a clinical record.
Verify the final head's capability contract before presenting a caregiver approval or claiming who else can see a record.

## Rehearsal gates and cut line

1. Use a disposable local demo database and the repository's documented single-worker launch.
   Run `uv run --locked python -m pytest -q -W error`.
   Start with the main fixture and identify the model actually in use.
2. At 1440 × 900 and 390 × 844, reproduce report → reload → morning review → original records → review draft → approve → waiting → simulate confirmation → time visible.
   Verify another review leaves one arrangement and the other allowed profile has its own history.
3. Verify a correction between review and approval hides or invalidates the old draft, a repeated click/retry is safe, and approval cannot target a patient selected after the draft opened.
   Confirm the original suggestion remains readable as history.
4. Verify that the no-plan fixture yields no invented deadline or action, the no-pollen fixture still supports a request, and prior confirmation displays the appointment with no second task.
   On the household head also check an allowed caregiver, a refused question, a restricted source and a rapid actor switch.
5. Check 320 px, tablet width, keyboard-only traversal, visible focus and dialog return.
   Ensure the named primary control fits on the 390 px first screen and the virtual keyboard can reach Send.
   Read the Home and confirmation text aloud and check that the arrange-by date, appointment time, simulated desk and unknown attendance are unambiguous.
6. Rehearse the [timed demo](UX_AUDIT.md#revised-three-minute-demonstration) on the final head.
   If time is short, keep the existing Records list, native disclosure controls and two-profile demo.
   Cut rich memory browsing, polished avatars and a family overview with aggregate counts first.
   Ship only after the patient and presenter can complete the supported path end to end.
