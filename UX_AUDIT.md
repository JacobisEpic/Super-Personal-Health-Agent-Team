# STAR product experience audit

## Decision for tomorrow

Put **Review follow-up request** first when Sarah has a decision to make.
Her discharge plan gives her a date, her conversation explains why the plan matters today, and a scheduled review brings the two together.
All three pieces already work.
On a 390 × 844 phone, the morning review began at pixel 821 and the approval panel began at pixel 1,170.
The most valuable change is to bring the explanation and next step together above the conversation.

On a quiet day, Home should make it easy to tell STAR what changed.
When a decision is due, lead with the person, the evidence and the next step.
Keep the existing browser client, service, worker, source inspector and approval contract.
Limit tomorrow's work to one person at a time, one coordination story, and a presenter drawer.
The subsequent coding session has a [file-level plan and wireframes](UX_PLAN.md).

## Walkthrough evidence

I exercised the checked-out `main` at `0a1d8a8` in headless Chrome at 1440 × 900 and 390 × 844, using a fresh SQLite database, the scripted model, the running worker and the main synthetic fixture.
I used the rendered controls for the journey and reloaded the page to check what persisted.
The audit covers keyboard and accessibility risks found in the markup and rendered layouts.
Patient interviews, physical-device trials, screen-reader testing and live-model evaluation remain unverified.

| Step | What appeared in both walkthroughs |
| --- | --- |
| Open Sarah's record | Three clinical records, including Hospital A's pollen sensitivity and Hospital B's April 8 discharge plan with an April 15 arrangement deadline |
| Share a change | “Use demo message” then “Send” saved the nighttime cough report<br>After reload both it and Sarah's older outdoor-running report remained in Patient memory |
| Move to morning | Demo controls → Advance to next morning produced a scheduled April 14, 8 a.m. EDT review without a new health question<br>The notice read “accepted · no op” across the two profiles |
| Inspect the suggestion | Supporting evidence opened five source choices<br>I opened the discharge record and Sarah's report separately<br>The three remaining items were possible context |
| Decide and follow through | I opened the request draft, approved, saw “Request sent,” then simulated confirmation<br>The confirmation record contained April 15, 10:30 a.m. EDT |
| Check what changed | Action history showed approved, requested, confirmed and resolved<br>Another review created no new task<br>Daniel showed his reading routine and no task<br>Returning to Sarah restored her confirmation |
| Check the presenter proof | Review activity showed a scheduled, accepted run, its demo-clock initiator, model mode, retrieved sources and task ID |

These captures show the same morning from the top of the page, after the scheduled review and before approval.
The desktop makes the split between explanation and consent visible.
The phone spends nearly the entire first screen on the console header and transcript.

[Desktop capture, 1440 × 900](docs/ux-audit/desktop-morning.png) · [Phone capture, 390 × 844](docs/ux-audit/phone-morning.png)

I also exercised recall, a corrected report, all three alternate datasets and two browser-induced read failures.
A recall question returned a quoted report and a source button.
Without a care plan, no request appeared.
Without pollen, the request still appeared with exactly the two essential sources.
With a prior confirmation, the appointment was in the timeline even though Care actions was empty.
All 36 offline tests passed on this checkout.

## Where people get stuck

| Priority | Observed behavior | Consequence for a patient or caregiver | Practical change |
| --- | --- | --- | --- |
| P0 | Seven patient/workflow panels plus Demo controls share one document<br>The morning state rendered 27 buttons across the page, including source buttons and presenter controls | Finding the next decision requires scanning system terminology, even for one task | Put one attention card first, then upcoming responsibilities and a compact companion entry<br>Keep a person's details one level deeper |
| P0 | “Follow-up needs confirmation” and “Arrange follow-up” occupy separate cards with separate counts of 1<br>Approve works while the draft is collapsed | One responsibility looks like two, and a person can consent without seeing the message | Join the insight and task by task ID<br>Open the actual draft from **Review request** and deliberately approve there |
| P0 | At phone width, Chat, Records, Memory, Insights and Actions are anchor links<br>Jumping to Insights placed the sticky success notice over the section title | The shortcut can hide the very context it leads to<br>The patient name also scrolls away before consent | Put the next step first in document order, repeat the patient's name inside the review, and announce success beside the changed item |
| P0 | On a 768 × 1024 tablet with the no-pollen fixture, the inbox started at 1,583 px in a roughly 230 px column<br>The 320 px and 390 px layouts fit horizontally | A layout can fit the screen and still bury the decision below records and memories | Use the same reading order at all widths<br>Place optional details in a second column only if space allows |
| P0 | On both sizes, reloading Daniel's workspace reopened Sarah<br>The main-branch chooser says “Household profile” and has no separate acting person | An interrupted caregiver could resume in the wrong chart or mistake a profile choice for permission | Show “Viewing Daniel Morgan” near every write action<br>After reload revalidate the selection or ask the user to choose<br>Distinguish actor and patient when the household contract is present |
| P0 | Two evidence buttons both read “Patient conversation”<br>Role labels sit below them<br>Source detail leads with event type and exposes source ID and wall-clock import date | It takes repeated opening and closing to distinguish the cough from the running routine<br>An April event appears alongside a December import | Show dated, attributed excerpts directly under “Why this appeared”<br>Group optional context separately and tuck technical identifiers under record details |
| P0 | After approval, the patient can press “Simulate provider confirmation” as the next primary action<br>After confirmation the card still says “Arrange follow-up,” “Due 2026-04-15” and “Arrangement resolved” | Simulation is disclosed, but the person appears responsible for playing the provider<br>The visit time requires opening another record | Move the simulation trigger to presenter controls<br>Show pending status in place, then show the appointment time from its confirmation source and say attendance is unknown |
| P0 | “MOCK · scripted model adapter,” “Worker running” and a demo clock precede the care story<br>The advance notice combines “accepted” and “no op” | Operational status sounds like a decision about Sarah's health or consent | Keep a small “Fictional demo · scripted AI” disclosure, use the simulated date, and put technical status, run history and controls together for the presenter |
| P1 | Connected records, Patient memory and Health timeline repeat the discharge instruction<br>Several buttons simply say “View source”<br>Many supporting labels are about 11 px | A reader must decide whether repeated text is new information and which link to open | Give each item one home in Records<br>Link to the same source from chat, memory and the next step<br>Name links by source or event |
| P1 | A corrected cough report removed Approve but left the old draft and supporting evidence accessible<br>The explanation says to review new evidence | Someone can mistake the old text for a refreshed recommendation | Mark the old suggestion as history, show the correction, and offer approval only if a fresh, current proposal is returned |
| P1 | Blocking only the review-log read while switching to Daniel left even his conversation blank with “Failed to fetch”<br>Blocking the initial profile list left “Connecting” and a disabled picker after connectivity returned | A diagnostic outage can look like an empty chart<br>A failed start needs a page reload | Give each patient section loading, unavailable and loaded-empty states<br>Provide Retry at startup and isolate diagnostic reads from the patient view |

**Interaction cost.**
From a visible proposal today, reading the clinician record takes two activations (expand evidence, then open the source).
Reading the outbound draft and approving takes two more, in a different panel, plus closing the evidence dialog if it is open.
From the requested state, showing the visit time takes a presenter confirmation and a separate “Confirmation record” click.
Preserve the two deliberate steps for consent.
Eliminate the panel hunt and the extra click to see the scheduled time.

## What each person needs to know

| User question | Product answer | Limit to express |
| --- | --- | --- |
| Is everyone doing okay? Who needs attention? | A compact list of people the viewer can access<br>Lead with the selected person's current request | “No items waiting for your review” describes available records, never the household's medical condition |
| What is coming up? What changed? | Show the date to arrange care, a confirmed appointment when available, and a dated change with its source | Distinguish a deadline from an appointment<br>Label missing or unavailable data explicitly |
| What does STAR remember? Can I ask something? | A patient-named conversation, “What STAR remembers,” a linked original report and an ordinary-language correction path | Separate first-person reports, caregiver statements, clinical records and synthetic device observations |
| Why this recommendation? What can I do? | First show the clinician's instruction, the patient's matching report, the missing confirmation and one review action | Optional pollen, sensitivity and outdoor activity do not establish a cause |
| Can I help a child or parent? Who can see this? | Identify the acting person and selected patient<br>Explain the relationship granted by the household service | Main has two fictional selectable adults<br>Devin's branch describes specific grants<br>Neither supports a production sharing promise |

## A smaller information architecture

Use two primary destinations, **Home** and **Records**, with a persistent **Family** picker and **Ask STAR** entry.
Home answers “What needs my attention?” and Records answers “What happened, and where did it come from?”
The picker also opens access details.
A separate Settings destination has no primary workflow in this prototype.

| Current location | Proposed home for the information |
| --- | --- |
| Agent inbox + Care actions | Home shows one actionable item per current task<br>Its review contains evidence, draft and subsequent status |
| Care companion + Patient memory | Ask STAR opens the scoped conversation<br>“What STAR remembers” shows active reports and their sources |
| Connected records + Health timeline | Records shows a dated patient timeline, with original documents and historical suggestions on demand |
| Household profile selector | Family picker shows the current patient and, when available, the acting user and granted relationship |
| Review activity + demo clock, resets, injection, model/worker strings, API docs | Presenter tools hold the reproducible controls and technical proof<br>The visible demo disclosure stays on patient screens |

**Home, in reading order**

1. Show the active patient, date, demo disclosure and Family control.
   Show the actor when the service provides one.
2. If a current decision exists, lead with “Sarah's follow-up needs review,” why it surfaced, the arrange-by date and **Review request**.
3. Show the next known responsibility or appointment.
   Give a single task one place on Home as its state changes.
4. Offer “Tell STAR what changed” and one relevant question.
   On a quiet day, promote the companion after the brief attention status.
5. Offer a short family overview from the authorized roster and a link to recent changes in Records.
   Keep other family members' clinical details out of the selected patient's view.

The presenter drawer can advance the clock and return focus to the new item.
In ordinary use the same item appears when polling returns a supported review, even when the patient has not opened chat.

## Patient, caregiver and companion journeys

- **Patient sharing a change.** Sarah selects her own space, writes the cough report, sees what was saved, and can open the original message from “What STAR remembers.”
  A question such as “What did I say about coughing?” retrieves her words and source.
  The next morning Home surfaces the follow-up independently of the chat.
- **Patient preparing for a visit.** From the follow-up, “What did I report?” opens Sarah's conversation with the question prefilled for her to send.
  Show the grounded response, the dated discharge note and the scheduled time if available.
  Keep “STAR suggests” separate from the clinician's quoted instruction.
- **Parent switching to a child, after household integration.** Sarah opens Family, chooses Emma, and sees “Viewing Emma Morgan · You are her parent” from the server relationship.
  Clear the previous patient's draft, transcript, recommendation, source dialog and counts immediately.
  Attribute a new caregiver message to Sarah and retain the service's extraction decision.
- **Adult child coordinating care.** Sarah can select Ruth under the documented caregiver grant and inspect Ruth's timeline or ask about her available records.
  Name Ruth again before an action, preserve the service's approval policy, and explain unavailable access without revealing health data.
  On main, demonstrate profile isolation with Daniel.
  On Devin's branch Sarah may view Ruth or Emma and Daniel is restricted.
- **Checking access.** “Family access” can explain the acting user's outgoing grants using Devin's roster.
  The documented response does not provide a complete list of who can read a selected patient's chart.
  Label that limitation and defer the inbound-sharing view until a service supports it.

## Care coordination and disclosure

| Moment | Patient-facing experience | Source of truth |
| --- | --- | --- |
| Before a suggestion | Upcoming may show “Hospital B asked Sarah to arrange follow-up by April 15”<br>Chat accepts a report | Explicit clinical plan item<br>The deadline alone creates no personalized alert |
| Current suggestion | “Sarah reported coughing at night. Her discharge plan asks her to contact the care team if nighttime symptoms return. STAR hasn't found a follow-up confirmation in these records.” | Linked current insight/task, validated clinician and patient excerpts<br>Format dates from returned data |
| Review | Name Sarah, show the draft verbatim, explain “Approval records a simulated request in this demo,” then offer **Approve simulated request** and secondary Dismiss | Displayed draft revision and current evidence<br>Reading, expanding or closing sends nothing |
| Waiting | “Simulated request sent. Waiting for confirmation.” | Persisted request state<br>No appointment time until a matching confirmation exists |
| Arranged | “Sarah's appointment is arranged · April 15, 10:30 a.m. EDT”<br>“Simulated confirmation. Attendance is unknown.” | Confirmation payload's appointment time, distinct from confirmation event time and arrangement deadline |
| Corrected, dismissed or already arranged | Show a dated historical suggestion or recorded appointment<br>Remove the old approval affordance | Evidence freshness, task state and scoped confirmation records, including confirmations without a task |

Start with the decision on Home.
Let the person open **Why this appeared** for the two attributed excerpts and uncertainty, then the original scoped source.
Put additional regional observations under “Other context”.
Show their synthetic origin and preserve the uncertainty text.
Keep raw JSON, record IDs, import times, model results and validation traces available to a presenter through details.
A patient can inspect the underlying record without opening developer tools.

## Visual and accessibility direction

Keep the current restrained serif headings, system sans-serif body, native select, native dialog and visible keyboard focus.
Use the STAR wordmark with a small household mark if an approved asset exists.
Names, deadlines and buttons carry the hierarchy.

| Element | Direction |
| --- | --- |
| Type and spacing | 28-32 px page title, 20-24 px section title, 16 px body/input, 14 px supporting text<br>Use a 4/8/12/16/24/32 px spacing scale, 16 px phone gutters and roughly 60-70 characters per line |
| Surfaces and controls | Pale page, white content<br>One strongest button per decision, underlined secondary links, clearly separate Dismiss<br>A card groups one job<br>Align dates and actions with their heading |
| Identity and status | Initials alongside full names<br>Icons always have text or an accessible name<br>Use ordinary text states such as “Needs review” and “Waiting for confirmation”<br>Reserve urgency styling for the existing safety route |
| Feedback and navigation | Inline, polite status for saves and progress<br>An explicit error and retry beside a failed control<br>No repeated live announcements on unchanged polls<br>Keep Home, Records and Family reachable on phone |
| Loading and empty | “Loading Sarah's next steps” during retrieval, “Couldn't load Sarah's next steps” on failure, “No requests waiting for your review” only after a successful empty read |

**Measured palette.**
White on primary `#2D5A45` is 7.89:1.
White on secondary `#3D7A5D` is 5.07:1.
On pale `#E8F0E9`, primary text is 6.79:1 but secondary text is 4.36:1, below the 4.5:1 normal-text threshold.
Use primary or darker `#367052` (5.03:1) for small labels there.
White cards against pale are only 1.16:1.
Give interactive boundaries an independently visible edge or text affordance. [W3C contrast guidance](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html)

**Interaction checks.**
Current source chips have a 28 px minimum height and ordinary buttons 38 px.
Aim for 44 × 44 px on frequently touched controls.
CSS currently reorders panels on mobile while the DOM starts with record buttons.
Align keyboard, screen-reader and visual order.
Test keyboard-only approval, Escape and focus restoration, 200% text enlargement, and 320 CSS px reflow including long names, the open draft and date/time.
The 44 px target is a product goal.
WCAG 2.2 AA uses 24 px or qualifying spacing/exceptions. [W3C target sizing](https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html) · [W3C reflow guidance](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html)

## Engineering handoff and priorities

The original PRD specified a fallback console and a separate team-owned presentation frontend.
Confirm the final demo surface before applying a visual pass.
These recommendations fit the existing three static files.
FastAPI already serves the client, SQLite owns the history, the worker retrieves per-patient context, and validated proposals and approval/confirmation transactions control the lifecycle. [PRD](health-agent-codex-prd.md) · [README](README.md) · [Architecture](ARCHITECTURE.md) · [API](API.md) · [Verification record](IMPLEMENTATION.md) · [Current demo](DEMO.md)

| Order | Deliverable and files | Dependency or cut line |
| --- | --- | --- |
| P0 | Scope the demo, move controls, lead with one named decision, expose evidence and the real draft, bring the appointment onto Home<br>`app/static/index.html`, `app/static/app.js`, `app/static/styles.css` | Land on the agreed integration head<br>Existing reads and mutations suffice |
| P0 | Rehearse both sizes, preserve scoped retry/freshness, confirm scripted/live disclosure and update `DEMO.md` on the agreed branch | Protect the final rehearsal window<br>Stop adding features when the three-minute story works |
| P1 | Add richer Records and memory navigation, contextual questions, graceful partial reads and detailed family access presentation | Use the existing scoped resources and only the household fields actually available |
| P2 | Inbound sharing controls, cross-person assignment, richer appointment preparation and longitudinal wearable trends | Requires new verified contracts and evaluation<br>Outside tomorrow's demo |

Local history traces scoped storage (`eaecac4`), grounded actions (`5ee8660`), the responsive console (`6544fa1`), evidence hardening (`92f6f88`) and demo verification (`8d2723f`, `0a1d8a8`).
The remote had two additional heads at the time of inspection.

- Devin's household branch already changes **all three static files**, the API, fixtures, store, service, tests and demo docs.
  It introduces actor-scoped requests, restricted profiles, caregiver attribution and synthetic wearable observations. [Household diff at 3918bf3](https://github.com/JacobisEpic/Super-Personal-Health-Agent-Team/compare/0a1d8a8...3918bf3)
- The demo-readiness branch also changes **app.js** and **DEMO.md**, including message-ID fallback and advance/retry feedback, plus backend reliability fixes. [Readiness diff at 133832c](https://github.com/JacobisEpic/Super-Personal-Health-Agent-Team/compare/0a1d8a8...133832c)

Sequence frontend edits with Devin, then rerun the integrated demo.
The [implementation plan](UX_PLAN.md) specifies the merge boundaries, task dependencies and acceptance checks.

## Revised three-minute demonstration

| Time | Presenter and visible outcome | Judging purpose |
| --- | --- | --- |
| 0:00-0:20 | Open Sarah's Home, identify the fictional data and actual model mode, show Hospital B's arrange-by date | Impact (30%) - a discharge instruction someone could lose track of |
| 0:20-0:45 | Sarah tells STAR she woke up coughing twice<br>Open the saved report and reload | AI innovation (30%) - a casual update becomes persistent, attributable context |
| 0:45-1:10 | Advance the synthetic clock in presenter tools<br>Return to Home and let the morning review surface Sarah's request without another question | AI innovation - visible proactive work and a human decision |
| 1:10-1:40 | Open “Why this appeared”<br>Read the discharge instruction and Sarah's dated report<br>Briefly distinguish optional regional context | Feasibility (25%) - evidence the audience can inspect and a bounded claim |
| 1:40-2:15 | Review the exact draft, approve the simulated request, pause on “Waiting for confirmation,” then simulate the provider response in presenter tools | Feasibility - consent, tracked state and honest simulation |
| 2:15-2:40 | Show the appointment time and unknown attendance<br>Switch to Daniel on main or an allowed family member on the integrated household branch | Impact - a concrete result for Sarah and a distinct family member's view |
| 2:40-3:00 | Return to Sarah's saved appointment<br>Optionally show the scheduled run if time remains<br>Finish on the patient outcome | Presentation (15%) - one coherent story, with proof available |

Preflight on the final branch and chosen model.
Reset only the owned synthetic demo and rehearse the timed path.
If live reasoning is unavailable or slow, use the explicitly scripted path and describe it as such.

## Final recommendation

Remove repeated counts, duplicate summaries and the full transcript from Home's first screen.
Keep the named patient, the dated change, the arrange-by or appointment date, a visible simulation disclosure, and the companion entry.
Move records and history to Records, personal reports to “What STAR remembers,” and diagnostics and synthetic controls to presenter tools.
Make **Review request** the strongest interaction when Sarah has a decision.
On quiet days make it easy to tell STAR what changed.
Let the reader move from a plain sentence to two attributed excerpts to the original source.
The smallest worthwhile release is one joined follow-up card, a reviewed draft, and a correctly dated confirmation on the existing client.
Defer a new framework, risk scores, blanket family health summaries, real booking, a second permissions system and a wearable dashboard.
