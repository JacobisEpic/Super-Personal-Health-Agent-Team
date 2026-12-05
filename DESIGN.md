# STAR companion

STAR is a conversation about one named person.
Use a quiet, direct voice and show a single decision at the moment someone needs to make it.

## Identity and layout

Use warm ivory (`#F9F8F2`) for the conversation, pale sage (`#EDF0E6`) for navigation and forest green (`#2D5A45`) for the primary action.
Set text in dark green (`#203C31`) and supporting text in `#526457`.
Use the local editorial serif stack for titles and the system sans-serif for messages and controls.
Keep ordinary text at 16 px, with a readable line length and 12-24 px between related elements.
Use the star mark for the product and initials plus full names for people.

The conversation scrolls between the patient selector and the composer.
Desktop uses a navigation rail and mobile uses Menu.
Records, memory and family access are lists with original sources one level deeper.
Presenter tools hold the simulation controls, model details and technical logs.
Keep the fictional-data and model-mode disclosure visible in the patient view.

## Conversation and consent

Identify the acting caregiver, the patient and their relationship before offering patient-specific actions.
Display the server's view and act grants in Family & access.
A restricted entry has no clinical details or action.
Store only identity identifiers for session restoration and revalidate them against the household roster.

Render each proactive update with its stored text, source evidence and associated task.
Offer real appointment times returned by the backend and identify simulated insurance checks.
Selecting a time prepares a draft.
Show the exact message in a focused dialog and submit only on explicit approval of the displayed revision.
A pending request and a confirmed appointment have separate messages.
Offer the source-backed visit summary after confirmation.

## Interaction and accessibility

Use native buttons, dialogs, summaries and form labels.
Give controls a 44 px touch target, visible keyboard focus and a meaningful accessible name.
Preserve the conversation while diagnostics are unavailable and show an explicit retry when a patient read fails.
Avoid status claims about a person's health based on missing information.
Keep metric panels, decorative chart grids, fabricated messages, raw tool IDs and simulated progress sequences out of the conversation.
