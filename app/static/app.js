"use strict";

const el = id => document.getElementById(id);
const state = {
  actor: "", me: null, member: null, roster: [], directory: [], health: null,
  generation: 0, request: 0, sourceRequest: 0, busy: false, polling: false,
  view: "conversation", sheet: "", reviewed: null, draft: null, data: {}, signatures: {}
};
const titles = {conversation: "Conversation", records: "Health records", memory: "What STAR remembers", family: "Family & access"};
const relationships = {self: "Your own record", parent_guardian: "Parent or guardian", authorized_caregiver: "Authorized caregiver"};
const types = {ehr: "Clinical record", patient: "Reported in conversation", environment: "Regional observation", wearable: "Device reading", mock_provider: "Local scheduling record"};
const paths = {messages: "messages", insights: "insights", tasks: "tasks", confirmations: "sources?source_type=mock_provider", records: "sources", clinical: "sources?source_type=ehr&limit=100", memory: "memory", runs: "agent/runs", timeline: "timeline"};
const newId = () => globalThis.crypto?.randomUUID?.() || "msg-" + Date.now() + "-" + Math.random().toString(36).slice(2);
const name = () => state.member?.display_name || "";
const self = () => Boolean(state.member && state.member.id === state.actor);
const mayAct = () => state.member?.permissions?.includes("act") === true;
const taskPath = (t, suffix) => profilePath("tasks/" + encodeURIComponent(t.id) + "/" + suffix);
const profilePath = path => "/v1/profiles/" + encodeURIComponent(state.member.id) + "/" + path;
const dateLabel = (value, time = false) => new Intl.DateTimeFormat("en-US", {
  timeZone: state.directory.find(p => p.id === state.member?.id)?.timezone || "America/New_York",
  month: "short", day: "numeric", ...(time ? {hour: "numeric", minute: "2-digit", timeZoneName: "short"} : {year: "numeric"})
}).format(new Date(value));
const dueLabel = date => new Intl.DateTimeFormat("en-US", {month: "short", day: "numeric", timeZone: "UTC"}).format(new Date(date + "T12:00:00Z"));
const initials = value => value.split(/\s+/).map(word => word[0]).slice(0, 2).join("");
function node(tag, text, cls) {
  const n = document.createElement(tag);
  if (text !== undefined) n.textContent = text;
  if (cls) n.className = cls;
  return n;
}
const p = text => node("p", text);
const meta = text => node("p", text, "meta");
const avatar = text => node("span", initials(text), "avatar");
function button(text, click, cls = "text") {
  const b = node("button", text, cls);
  b.type = "button";
  b.onclick = click;
  return b;
}
function details(label, ...children) {
  const d = node("details");
  d.append(node("summary", label), ...children);
  return d;
}
function actions(...children) {
  const row = node("div", undefined, "actions");
  row.append(...children);
  return row;
}
function saved(key, value) {
  try {
    if (value === undefined) return sessionStorage.getItem("star." + key);
    sessionStorage.setItem("star." + key, value);
  } catch { /* Storage is optional for a single visit. */ }
}
async function api(path, body) {
  const headers = state.actor ? {"X-Acting-User": state.actor} : {};
  const res = await fetch(path, body === undefined ? {headers, cache: "no-store"} : {
    method: "POST", headers: {...headers, "Content-Type": "application/json"}, body: JSON.stringify(body)
  });
  if (res.ok) return res.json();
  const result = await res.json().catch(() => ({}));
  const message = typeof result.detail === "string" ? result.detail : result.detail?.summary;
  throw Object.assign(new Error(message || "The service could not complete this request."), {status: res.status});
}
function notice(text = "", error = false) {
  const id = el("sheet").open ? "sheet-notice" : "notice";
  el(id).textContent = text;
  el(id).classList.toggle("error", error);
}
function syncInputs() {
  el("message").disabled = !state.member || state.busy;
  el("send").disabled = !state.member || state.busy || !el("message").value.trim();
  el("family-button").disabled = !state.me || state.busy;
  document.querySelectorAll("[data-mutation]").forEach(b => { b.disabled = state.busy; });
}
function retryLine(text, retry) {
  const row = node("div", undefined, "row");
  row.append(p(text), button("Try again", retry));
  return row;
}
function closeSheets() {
  for (const id of ["source", "sheet"]) if (el(id).open) el(id).close();
  state.sheet = "";
  state.reviewed = null;
  state.sourceRequest++;
  for (const id of ["source-body", "sheet-body", "sheet-notice", "source-person", "sheet-person", "source-title", "sheet-title"]) el(id).replaceChildren();
}
function clearPatient() {
  state.generation++;
  state.member = null;
  state.data = {};
  state.signatures = {};
  state.draft = null;
  state.openingConversation = true;
  closeSheets();
  el("thread").replaceChildren();
  el("secondary").replaceChildren();
  el("notice").replaceChildren();
  el("message").value = "";
  el("message").placeholder = "Message STAR…";
  el("composer-label").textContent = "Message STAR";
  el("initials").textContent = "·";
  el("patient-name").textContent = "Choose a person";
  el("relationship").textContent = "Viewing";
  el("title").textContent = "Conversation";
  el("actor-caption").textContent = "";
  syncInputs();
}
function accessLost() {
  clearPatient();
  state.me = null;
  state.roster = [];
  el("notice").replaceChildren(retryLine("Access changed. Check your family access to continue.", () => loadActor(state.actor)));
  syncInputs();
}
function showSheet(kind, title, ...children) {
  state.sheet = kind;
  state.reviewed = null;
  el("sheet-title").textContent = title;
  el("sheet-person").textContent = name();
  el("sheet-body").replaceChildren(...children);
  el("sheet-notice").replaceChildren();
  if (!el("sheet").open) el("sheet").showModal();
}
el("sheet").addEventListener("close", () => {
  if (!el("sheet").open) { state.sheet = ""; state.reviewed = null; }
});
document.querySelectorAll("dialog .close").forEach(b => { b.onclick = () => b.closest("dialog").close(); });

async function source(id) {
  const g = state.generation, seq = ++state.sourceRequest;
  el("source-person").textContent = name();
  el("source-title").textContent = "Source record";
  el("source-body").textContent = "Loading record…";
  if (!el("source").open) el("source").showModal();
  try {
    const s = await api(profilePath("sources/" + encodeURIComponent(id)));
    if (g !== state.generation || seq !== state.sourceRequest || !el("source").open) return;
    el("source-title").textContent = s.source_name;
    const body = el("source-body");
    body.replaceChildren(meta(dateLabel(s.occurred_at, true) + " · " + (types[s.source_type] || "Source record")), node("blockquote", s.payload.text));
    for (const plan of s.payload.care_plan_items || []) body.append(p("Arrange by " + dueLabel(plan.due_date)));
    if (s.payload.appointment_at) body.append(p("Appointment: " + dateLabel(s.payload.appointment_at, true)));
    body.append(details("Record details", meta("Imported " + dateLabel(s.ingested_at, true)), node("pre", JSON.stringify({id: s.id, payload: s.payload}, null, 2))));
  } catch (e) {
    if (g !== state.generation || seq !== state.sourceRequest) return;
    if ([401,403].includes(e.status)) return accessLost();
    el("source-body").replaceChildren(retryLine("This record could not be loaded.", () => source(id)));
  }
}
const sourceLink = (id, label = "Read source") => button(label, () => source(id));

function familyList() {
  const list = node("div");
  for (const m of state.roster) {
    const row = node("div", undefined, "row member");
    const identity = node("div", undefined, "identity");
    identity.append(node("strong", m.display_name), node("small", m.access === "allowed" ? (relationships[m.relationship] || "Family member") + (m.relationship === "self" ? "" : m.permissions.includes("act") ? " · Can coordinate care" : " · View only") : "Restricted access"));
    row.append(avatar(m.display_name), identity);
    if (m.id === state.member?.id) row.append(meta("Viewing"));
    else if (m.access === "allowed") {
      const b = button("View", () => selectMember(m));
      b.setAttribute("aria-label", "View " + m.display_name);
      b.disabled = state.busy;
      row.append(b);
    }
    list.append(row);
  }
  return list;
}
function showFamily() {
  showSheet("family", "Your family", meta("Using STAR as " + state.me.display_name), familyList());
  el("sheet-person").textContent = "";
}
el("family-button").onclick = showFamily;
function go(view, focus = true) {
  closeSheets();
  state.view = view;
  state.signatures.secondary = null;
  el("conversation").hidden = view !== "conversation";
  el("secondary").hidden = view === "conversation";
  el("chat-form").hidden = view !== "conversation";
  el("title").textContent = view === "conversation" && state.member ? (self() ? "Your conversation" : "About " + name()) : titles[view];
  document.querySelectorAll("#navigation button").forEach(b => {
    if (b.dataset.view === view) b.setAttribute("aria-current", "page");
    else b.removeAttribute("aria-current");
  });
  if (state.member) {
    render();
    if (view === "records") refresh();
  }
  if (view === "conversation") positionConversation();
  else el("scroll").scrollTop = 0;
  if (focus) el("title").focus({preventScroll: true});
}
document.querySelectorAll("[data-view]").forEach(b => { b.onclick = () => go(b.dataset.view); });
el("menu-button").onclick = () => {
  const nav = node("nav");
  for (const [key, title] of Object.entries(titles)) nav.append(button(title, () => go(key), ""));
  nav.append(button("Tools", presenter, ""));
  showSheet("menu", "Menu", nav);
};
function selectMember(member) {
  if (state.busy || !state.me || member.access !== "allowed") return;
  clearPatient();
  state.member = member;
  saved("patient." + state.actor, member.id);
  el("patient-name").textContent = name();
  el("initials").textContent = initials(name());
  el("relationship").textContent = self() ? "Viewing yourself" : state.me.display_name.split(" ")[0] + " · " + relationships[member.relationship];
  el("actor-caption").textContent = "Using STAR as " + state.me.display_name;
  el("message").placeholder = self() ? "Tell STAR what’s on your mind…" : "Message STAR about " + member.display_name.split(" ")[0] + "…";
  el("composer-label").textContent = "Message STAR about " + name();
  go("conversation", false);
  syncInputs();
  refresh();
}
async function loadActor(id, requestedPatient) {
  clearPatient();
  state.me = null;
  state.roster = [];
  state.actor = id;
  syncInputs();
  const g = state.generation;
  try {
    const view = await api("/v1/household");
    if (g !== state.generation) return;
    state.me = view.acting_user;
    state.roster = view.profiles;
    saved("actor", id);
    const allowed = view.profiles.filter(m => m.access === "allowed");
    const previous = saved("patient." + id);
    const next = allowed.find(m => m.id === requestedPatient) || allowed.find(m => m.id === previous)
      || allowed.find(m => m.relationship === "authorized_caregiver" && m.permissions.includes("act"))
      || allowed.find(m => m.id === id);
    if (next) selectMember(next);
    else { syncInputs(); showFamily(); }
  } catch {
    if (g === state.generation) el("notice").replaceChildren(retryLine("Couldn't load family access.", () => start()));
  }
}

function evidence(insight) {
  const list = node("div");
  const extra = [];
  for (const ref of insight.evidence) {
    const row = node("div", undefined, "row");
    const role = {clinician_instruction: "Clinician instruction", patient_report: ref.source_name.startsWith("Caregiver conversation") ? "Caregiver observation" : "Patient report", possible_context: "Possible context"}[ref.role] || "Source";
    row.append(meta(role + " · " + dateLabel(ref.occurred_at)), node("blockquote", ref.excerpt), sourceLink(ref.id, ref.source_name));
    if (ref.role === "possible_context") extra.push(row);
    else list.append(row);
  }
  if (extra.length) list.append(details("Other context (" + extra.length + ")", ...extra));
  list.append(meta(insight.uncertainty));
  return list;
}
function dismissSuggestion(task) {
  showSheet("dismiss", "Dismiss this suggestion?", p(task.title + " · " + name()),
    p("No appointment request will be sent."),
    actions(button("Dismiss suggestion", () => transition(task, "dismiss"), "primary"), button("Cancel", () => el("sheet").close())));
  state.reviewed = task;
}
function authorizedContext(a) {
  // What the backend prepared for this request: nothing is added or reworded here.
  const rows = [["Follow-up requested by the clinician", a.reason], ["Clinician", a.provider], ["Allowed times", a.appointment],
    ["Remembered scheduling preferences", (a.preferences || []).join(" ")],
    ["Days ruled out by what you told me", a.constraints ? (a.constraints.busy.map(b => b.label).join(", ") || "None on file") : ""],
    ["Shared with the office", [a.patient, a.insurance, "requested by " + a.requested_by].filter(Boolean).join(" · ")]];
  return rows.filter(r => r[1]).map(([label, text]) => {
    const row = node("div", undefined, "row");
    row.append(meta(label), p(text));
    return row;
  });
}
function reviewTask(task, insight) {
  const canCall = state.health?.voice_enabled && task.requires_slot;
  const approval = button("Record request locally", () => transition(task, "approve"), canCall ? "text" : "primary");
  approval.dataset.mutation = "approve";
  const cancel = button("Cancel", () => el("sheet").close());
  const choices = [approval, cancel];
  if (canCall) {
    const call = button("Approve and call the office", () => transition(task, "approve", "voice"), "primary");
    call.dataset.mutation = "approve";
    choices.unshift(call);
  }
  const bounded = task.authorized?.constraints;
  showSheet("review", "Review appointment request",
    meta(bounded ? "What STAR may use to arrange this visit" : "Appointment request"),
    ...(task.authorized ? authorizedContext(task.authorized) : [node("blockquote", task.draft)]),
    p(bounded ? "STAR may accept any time inside these limits. A time outside them is not saved until you approve it." : "Only this request will be shared with the scheduling desk.")
      , ...(choices.length > 2 ? [meta("Approving the call dials the configured office number.")] : []),
    details("Why STAR brought this up", evidence(insight)), actions(...choices));
  state.reviewed = task;
}
async function transition(task, operation, transport) {
  if (state.busy || state.reviewed !== task || !mayAct()) return;
  await mutate(async () => {
    const body = {client_action_id: operation + "-" + task.id};
    if (operation === "approve") body.expected_revision = task.revision;
    if (transport) body.transport = transport;
    await api(profilePath("tasks/" + encodeURIComponent(task.id) + "/" + operation), body);
    closeSheets();
  }, "Recording your decision…");
}
function voiceDecision(task, operation) {
  if (state.busy || !mayAct()) return;
  return mutate(async () => {
    const body = {client_action_id: "voice-" + operation + "-" + task.id};
    if (operation === "approve") body.proposed_at = task.voice.proposed_at;
    await api(taskPath(task, "voice/" + operation), body);
  }, "Recording your decision…");
}
function appointmentOptions(task, insight, found) {
  const parts = [];
  if (found.provider.status === "found") parts.push(node("h3", found.provider.name), p(found.provider.practice));
  const insurance = [p(found.coverage.plan_name || "No insurance card on file")];
  if (found.coverage.member_ref_masked) insurance.push(meta("Member " + found.coverage.member_ref_masked));
  insurance.push(p("Eligibility on file: " + found.eligibility.status),
    p("Network listed: " + (found.network?.status || "unknown").replaceAll("_", " ")));
  parts.push(details("Insurance on file", ...insurance));
  if (found.status !== "available") {
    const reasons = {no_provider: "No primary care provider is on record.", provider_unavailable: "The scheduling desk is unavailable.", none_available: "No appointments are open before the arrange-by date."};
    parts.push(p(reasons[found.status] || "Availability is unknown."), button("Check again", () => findTimes(task, insight)));
  }
  const slots = found.options.map(option => {
    const row = node("div", undefined, "row member");
    const info = node("div", undefined, "identity");
    info.append(node("strong", option.label));
    if (option.matches_preference) info.append(meta("Matches your preferred time"));
    row.append(info);
    if (mayAct()) row.append(button("Choose", () => mutate(async () => {
      const prepared = await api(taskPath(task, "request"), {slot_id: option.slot_id});
      reviewTask(prepared.task, insight);
    }, "Preparing the request…")));
    return row;
  });
  if (found.constraints && mayAct()) {
    const ruledOut = found.calendar?.busy || [];
    parts.push(node("h3", "Let STAR arrange it"), p("Any " + found.constraints.label.replace(/^a /, "") + "."),
      ...(ruledOut.length ? [meta("Not " + ruledOut.map(b => b.label).join(", ") + ": “" + ruledOut[0].reason + "”"), sourceLink(ruledOut[0].source_id, "Read what you told me")] : []),
      actions(button("Arrange within these limits", () => mutate(async () => {
        const prepared = await api(taskPath(task, "request"), {mode: "constraints"});
        reviewTask(prepared.task, insight);
      }, "Preparing the request…"), "primary")));
    parts.push(details("Or choose one exact time", ...slots));
  } else {
    parts.push(...slots.slice(0, 3));
    if (slots.length > 3) parts.push(details("More times", ...slots.slice(3)));
  }
  showSheet("options", "Appointment times", ...parts);
}
function findTimes(task, insight) {
  return mutate(async () => {
    const found = await api(taskPath(task, "coordinate"), {});
    appointmentOptions(task, insight, found);
  }, "Checking appointment availability…");
}
function visitSummary(task) {
  return mutate(async () => {
    const summary = await api(taskPath(task, "visit-summary"));
    const rows = summary.items.map(item => {
      const row = node("article", undefined, "row");
      row.append(meta(item.section), p(item.text), sourceLink(item.source_id, item.source_name || "Read source"));
      return row;
    });
    const content = [meta(summary.appointment || summary.patient), ...rows.slice(0, 3)];
    if (rows.length > 3) content.push(details("More from the record", ...rows.slice(3)));
    showSheet("summary", "Summary for the visit", ...content, meta(summary.disclaimer));
  }, "Loading visit summary…");
}
const stages = {ready_for_approval: "Ready for your approval", calling: "Calling the clinic", waiting: "Waiting for confirmation", confirmed: "Appointment confirmed", unable_to_confirm: "Unable to confirm appointment"};
function callDetails(task) {
  return button("Call details", () => mutate(async () => {
    const call = await api(taskPath(task, "voice"));
    const {transcript = [], ...outcome} = call.outcome || {};
    const t = call.timings;
    const spoken = text => text.replace(/\[[a-z ]+\]\s*/g, "");
    const facts = [call.state === "pending" ? "Call in progress" : outcome.status ? "Result: " + outcome.status.replaceAll("_", " ") : "No result was retrieved",
      t.call_duration_secs != null && "Call length " + Math.round(t.call_duration_secs) + " s",
      t.post_call_processing_secs != null && "Result recorded " + t.post_call_processing_secs + " s after the call ended",
      t.total_secs != null && "Approval to result " + t.total_secs + " s"].filter(Boolean);
    showSheet("call", "Call to the scheduling office", meta(facts.join(" · ")),
      ...(call.reasons.length ? [meta("Why: " + call.reasons.map(r => r.replaceAll("_", " ")).join(", "))] : []),
      ...(outcome.evidence_excerpt ? [node("blockquote", spoken(outcome.evidence_excerpt).replaceAll("Receptionist:", "Office:"))] : []),
      details("Transcript (" + transcript.length + ")", ...(transcript.length ? transcript.map(turn => p((turn.role === "agent" ? "STAR: " : "Office: ") + spoken(turn.message))) : [meta("No transcript is available yet.")])),
      details("Execution evidence", node("pre", JSON.stringify({conversation_id: call.conversation_id, call_sid: call.call_sid, phase: call.phase, approved_at: call.approved_at, proposed_at: call.proposed_at, timings: t, request: call.request, outcome}, null, 2))));
  }, "Loading call details…"));
}
function renderUpdate(task, insight, confirmation, message) {
  const row = node("article", undefined, "turn update");
  row.append(node("div", "STAR · Care update", "byline"));
  if (task?.state === "RESOLVED" || confirmation) {
    row.append(node("h3", stages.confirmed));
    row.append(p(confirmation ? name() + " · " + dateLabel(confirmation.payload.appointment_at, true) : "The scheduling desk confirmed the request. Appointment details are unavailable."));
    const provider = task?.actions.find(a => a.event_type === "REQUESTED")?.payload?.shared?.provider;
    if (provider) row.append(p(provider));
    row.append(meta((confirmation?.source_name?.startsWith("Phone call") ? "Confirmed by phone" : "Recorded locally") + ". Attendance is unknown."));
    if (task) row.append(button("Observation summary for the visit", () => visitSummary(task)));
    const sid = confirmation?.id || task.resolution_event_id;
    if (sid) row.append(sourceLink(sid, "Read confirmation"));
    if (task?.voice?.conversation_id) row.append(callDetails(task));
  } else if (task?.state === "REQUESTED") {
    const voice = task.voice;
    row.append(node("h3", stages[task.stage] || stages.waiting), p(voice?.state === "follow_up" ? "The call to the office ended without a confirmed appointment for " + name() + "." : voice?.state === "pending" && task.stage === "waiting" ? "The call has ended. I'm checking what the office confirmed for " + name() + "." : message?.content || "STAR recorded an appointment request for " + name() + "."));
    if (voice?.state === "needs_approval") {
      row.append(p("The office offered " + voice.proposed_label + ". It is not saved until you approve it."));
      if (mayAct()) row.append(actions(
        button("Approve new time", () => voiceDecision(task, "approve"), "primary"),
        button("Decline", () => voiceDecision(task, "decline"))));
      else row.append(meta("Approval requires permission to act."));
    }
    if (voice?.state === "follow_up") row.append(meta("No appointment was saved."));
    if (voice?.conversation_id) row.append(callDetails(task));
  } else if (task?.state === "DISMISSED") {
    row.append(p("Follow-up suggestion dismissed."));
  } else if (!task || !insight?.evidence_current || !task.evidence_current || task.state !== "PROPOSED") {
    row.append(p("This follow-up needs a fresh review before a request can be approved."));
  } else {
    row.dataset.followup = task.id;
    row.append(node("h3", stages[task.stage] || insight.title), p(insight.summary));
    const links = actions();
    const needsChoice = task.requires_slot && task.request_status !== "prepared";
    if (needsChoice) links.append(button("Find appointment times", () => findTimes(task, insight), "primary"));
    else if (mayAct()) links.append(button("Review request", () => reviewTask(task, insight), "primary"));
    if (task.requires_slot && !needsChoice && mayAct()) links.append(button("Change time", () => findTimes(task, insight)));
    if (!mayAct()) row.append(meta("You can view this request. Approval requires permission to act."));
    links.append(button("Why this appeared", () => showSheet("evidence", "Why this appeared", evidence(insight))));
    row.append(links);
  }
  if (task?.state === "PROPOSED" && mayAct()) row.append(button("Dismiss suggestion", () => dismissSuggestion(task)));
  if (insight && task?.state !== "PROPOSED") row.append(details("Original suggestion", p(insight.summary), evidence(insight)));
  return row;
}
function renderMessage(m) {
  const isUser = m.role === "user";
  const author = state.roster.find(person => person.id === m.result?.acting_user)?.display_name;
  const row = node("article", undefined, "turn " + (isUser ? "user" : "assistant"));
  row.append(node("div", isUser ? (author || (m.processing_status === "seeded" ? name() : "Saved message")) : "STAR", "byline"), p(m.content));
  if (m.processing_status === "pending" || m.processing_status === "failed") {
    row.append(meta("Your message was saved. A reply is unavailable."));
    const origin = state.data.records?.find(record => record.id === m.source_id);
    const ownMessage = origin && (self() ? origin.source_name === "Patient conversation" : origin.source_name === "Caregiver conversation (" + state.me.display_name + ")");
    if (ownMessage) row.append(button("Retry reply", () => send(m.content, m.client_id)));
  }
  if (!isUser) for (const [index, id] of (m.result?.evidence_ids || []).entries()) row.append(sourceLink(id, "Read source " + (index + 1)));
  return row;
}
function changed(key, values) {
  const signature = JSON.stringify(values);
  if (state.signatures[key] === signature) return false;
  state.signatures[key] = signature;
  return true;
}
function unavailable(key, title) {
  return state.data[key] === undefined ? meta("Loading " + title + "…") : retryLine("Couldn't load " + title + ".", () => refresh());
}
function renderThread() {
  const {messages, insights, tasks, confirmations, records} = state.data;
  if (!changed("thread", [messages, insights, tasks, confirmations, records?.map(r => r.id)])) return;
  const entries = [], nodes = [];
  const attached = new Set(), represented = new Set();
  if (!messages) nodes.push(unavailable("messages", "the conversation"));
  if (!insights || !tasks) nodes.push(unavailable(!insights ? "insights" : "tasks", "care updates"));
  if (confirmations === null) nodes.push(unavailable("confirmations", "appointment details"));
  for (const m of messages || []) {
    const task = tasks?.find(t => t.id === m.result?.task_id);
    const status = m.processing_status;
    const activeTurn = task && ((status === "proactive" && ["PROPOSED","DISMISSED"].includes(task.state)) ||
      (status === "status" && (m.result.state === task.state || (m.result.state === "CONFIRMED" && task.state === "RESOLVED"))));
    let entry;
    if (activeTurn && insights) {
      const i = insights.find(item => item.task_id === task.id);
      const confirmed = confirmations?.find(s => s.id === task.resolution_event_id);
      if (confirmed) attached.add(confirmed.id);
      represented.add(task.id);
      entry = renderUpdate(task, i, confirmed, m);
    } else if (m.role === "assistant" && m.result?.coordination?.task_id) {
      const found = m.result.coordination;
      const t = tasks?.find(item => item.id === found.task_id);
      const i = insights?.find(item => item.task_id === found.task_id);
      entry = node("article", undefined, "turn assistant");
      entry.append(meta("STAR"), p(found.prepared || !found.provider.name ? m.content : found.provider.name + " · " + found.provider.practice));
      if (t?.state === "PROPOSED" && t.evidence_current && i?.evidence_current) {
        if (found.prepared && t.request_status === "prepared" && mayAct())
          entry.append(button("Review request", () => reviewTask(t, i), "primary"));
        else entry.append(button("See appointment times", () => appointmentOptions(t, i, found), "primary"));
      }
      entry.append(details("Scheduling reply", p(m.content)));
    } else entry = renderMessage(m);
    entries.push({at: m.created_at, entry});
  }
  // Older stores and bounded message windows may omit the original notification.
  if (insights && tasks) for (const task of tasks.filter(t => !represented.has(t.id))) {
    const i = insights.find(item => item.task_id === task.id);
    const confirmed = confirmations?.find(s => s.id === task.resolution_event_id);
    if (confirmed) attached.add(confirmed.id);
    entries.push({at: task.updated_at, entry: renderUpdate(task, i, confirmed)});
  }
  for (const s of confirmations || []) if (!attached.has(s.id)) entries.push({at: s.occurred_at, entry: renderUpdate(null, null, s)});
  entries.sort((a, b) => Date.parse(a.at) - Date.parse(b.at));
  let day;
  for (const {at, entry} of entries) {
    const next = dateLabel(at);
    if (day !== next) nodes.push(node("div", next, "date"));
    nodes.push(entry);
    day = next;
  }
  if (!entries.length && messages && insights && tasks && confirmations) nodes.push(p(self() ? "What would you like to talk about?" : "Ask STAR about " + name() + "’s records."));
  const scroll = el("scroll");
  const atEnd = scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 75;
  el("thread").replaceChildren(...nodes);
  if (state.view === "conversation" && state.openingConversation && messages && tasks && insights) {
    state.openingConversation = false;
    positionConversation();
  } else if (atEnd && state.view === "conversation") {
    scroll.scrollTop = scroll.scrollHeight;
  }
}
function positionConversation() {
  const updates = el("thread").querySelectorAll("[data-followup]");
  if (updates.length) updates[updates.length - 1].scrollIntoView({block: "start"});
  else el("scroll").scrollTop = el("scroll").scrollHeight;
}
function renderSecondary() {
  const view = state.view;
  if (view === "family") {
    if (changed("secondary", [view, state.roster])) el("secondary").replaceChildren(meta("Using STAR as " + state.me.display_name), familyList());
    return;
  }
  if (view === "conversation") return;
  let data = state.data[view];
  const clinical = view === "records" ? state.data.clinical : undefined;
  if (!changed("secondary", [view, data, clinical, view === "memory" && state.data.records?.map(r => r.id)])) return;
  const nodes = [];
  if (!data) nodes.push(unavailable(view, titles[view].toLowerCase()));
  if (view === "records") {
    if (!clinical) nodes.push(unavailable("clinical", "clinical records"));
    const unique = new Map([...(clinical || []), ...(data || [])].map(record => [record.id, record]));
    data = [...unique.values()].sort((a, b) => Date.parse(b.occurred_at) - Date.parse(a.occurred_at));
  }
  for (const item of data || []) {
    const row = node("article", undefined, "row");
    if (view === "records") {
      row.append(meta(dateLabel(item.occurred_at) + " · " + (types[item.source_type] || "Source")), node("h3", item.source_name), p(item.payload.text), sourceLink(item.id));
    } else {
      const origin = state.data.records?.find(source => source.id === item.source_id);
      const attribution = origin?.source_name.startsWith("Caregiver conversation (") ? origin.source_name : types[item.source_type];
      row.append(meta(dateLabel(item.observed_at) + " · " + (attribution || "Record") + (item.supersedes_id ? " · Corrected" : "")), p(item.content), sourceLink(item.source_id));
      if (self() && item.source_type === "patient") row.append(button("Correct in conversation", () => {
        go("conversation"); fill("Actually, I meant ");
      }));
    }
    nodes.push(row);
  }
  el("secondary").replaceChildren(...(nodes.length ? nodes : [p(view === "memory" ? "No information has been remembered for this person yet." : "No records have been received for this person yet.")]));
}
function render() {
  renderThread();
  renderSecondary();
  if (["review", "dismiss"].includes(state.sheet) && state.reviewed) {
    const previous = state.reviewed;
    const t = state.data.tasks?.find(x => x.id === previous.id);
    const i = state.data.insights?.find(x => x.task_id === previous.id);
    const staleApproval = state.sheet === "review" && (!i?.evidence_current || !t?.evidence_current || t.revision !== previous.revision);
    if (!t || t.state !== "PROPOSED" || staleApproval) {
      showSheet("changed", "Request needs review", p("The draft or its evidence changed or could not be verified. Return to the conversation to review the current request."), button("Return to conversation", () => go("conversation")));
    }
  }
}
async function refresh() {
  if (!state.member) return;
  const g = state.generation, seq = ++state.request;
  const keys = Object.keys(paths).filter(k => {
    if (k === "clinical") return state.view === "records";
    return !["runs","timeline"].includes(k) || state.sheet === "presenter";
  });
  const read = async (key, path) => {
    let result;
    try { result = await api(path); }
    catch (e) {
      if (g !== state.generation || seq !== state.request) return;
      if ([401,403].includes(e.status)) { accessLost(); return; }
      result = null;
    }
    if (g !== state.generation || seq !== state.request) return;
    state.data[key] = result;
  };
  // Keep the patient's reads independent from the optional presenter diagnostics.
  const patient = keys.filter(k => !["runs","timeline"].includes(k));
  const diagnostic = keys.filter(k => !patient.includes(k));
  const side = Promise.all(diagnostic.map(k => read(k, profilePath(paths[k]))));
  await Promise.all(patient.map(k => read(k, profilePath(paths[k]))));
  if (g !== state.generation || seq !== state.request) return;
  render();
  await side;
  if (g === state.generation && seq === state.request && state.sheet === "presenter") renderDiagnostics();
}
function fill(text) {
  el("message").value = text;
  el("message").dispatchEvent(new Event("input"));
  el("message").focus();
}
async function mutate(job, progress) {
  if (state.busy || !state.member) return;
  const g = state.generation;
  state.busy = true;
  syncInputs();
  notice(progress);
  try {
    const result = await job();
    if (g === state.generation) notice(result || "");
  } catch (e) {
    if (g !== state.generation) return;
    if ([401,403].includes(e.status)) { accessLost(); return; }
    if (e.status === 409 && state.sheet === "review") {
      showSheet("changed", "Review the updated request", p("The request changed. Return to the conversation and open the latest draft."), button("Return to conversation", () => go("conversation")));
    } else {
      notice(e.status === 503 && progress === "Waiting for STAR…" ? "Your message was saved. Retry the reply when the service is available." : e.message === "Failed to fetch" ? "Connection interrupted. Check the saved result and try again." : e.message, true);
    }
  } finally {
    if (g === state.generation) await refresh();
    state.busy = false;
    syncInputs();
  }
}
async function send(text, id) {
  const generation = state.generation;
  let prepared;
  await mutate(async () => {
    const turn = await api(profilePath("chat"), {message: text, client_message_id: id});
    if (generation !== state.generation) return;
    if (turn.coordination?.prepared) prepared = turn.coordination.task_id;
    if (state.draft?.id === id) { state.draft = null; fill(""); }
    el("scroll").scrollTop = el("scroll").scrollHeight;
  }, "Waiting for STAR…");
  if (!prepared || generation !== state.generation || !mayAct() || state.sheet || state.view !== "conversation") return;
  const task = state.data.tasks?.find(t => t.id === prepared);
  const insight = state.data.insights?.find(i => i.task_id === prepared);
  if (task?.state === "PROPOSED" && task.request_status === "prepared" && task.evidence_current && insight?.evidence_current) {
    reviewTask(task, insight);
  }
}
el("message").oninput = () => {
  const input = el("message");
  input.style.height = "auto";
  input.style.height = Math.min(input.scrollHeight, 110) + "px";
  syncInputs();
};
el("message").onkeydown = e => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing && !matchMedia("(pointer: coarse)").matches) {
    e.preventDefault(); el("chat-form").requestSubmit();
  }
};
el("chat-form").onsubmit = e => {
  e.preventDefault();
  const text = el("message").value.trim();
  if (!text || state.busy || !state.member) return;
  const id = state.draft?.text === text ? state.draft.id : newId();
  state.draft = {text, id};
  send(text, id);
};

function control(label, job) {
  const b = button(label, () => mutate(job, "Updating…"));
  b.dataset.mutation = "demo";
  return b;
}
function renderDiagnostics() {
  const area = el("diagnostics");
  if (!area) return;
  const {runs, tasks, timeline, system} = state.data;
  if (!changed("diagnostics", [runs, tasks, timeline, system])) return;
  const nodes = [];
  if (system) nodes.push(meta((system.clock ? dateLabel(system.clock, true) + " · " : "") + (system.worker_error ? "Worker error: " + system.worker_error : system.worker_running ? "Worker running" : "Worker stopped") + (system.variant ? " · " + system.variant : "")));
  else nodes.push(unavailable("system", "system status"));
  for (const t of tasks || []) {
    if (t.state === "REQUESTED" && state.health.demo_mode && mayAct()) nodes.push(control("Simulate provider confirmation", async () => {
      await api("/v1/demo/confirm", {profile_id: state.member.id, task_id: t.id, client_action_id: "confirm-" + t.id});
      go("conversation"); return "Simulated confirmation received.";
    }));
    nodes.push(button("Scheduling activity", () => mutate(async () => {
      const record = await api(taskPath(t, "request"));
      showSheet("tools", "Scheduling activity", ...(record.tool_calls.length ? record.tool_calls.map(call =>
        details(call.tool.replaceAll("_", " "), node("pre", JSON.stringify(call.result, null, 2)))) : [meta("No scheduling tools have run for this request.")]));
    }, "Loading scheduling activity…")));
    if (t.voice?.conversation_id) nodes.push(callDetails(t));
    if (t.actions.length) nodes.push(details("Request history", ...t.actions.map(a => meta(a.event_type.toLowerCase() + " · " + a.actor))));
  }
  if (!runs) nodes.push(unavailable("runs", "review activity"));
  else nodes.push(details("Review activity (" + runs.length + ")", ...runs.map(r => details(r.trigger_type + " · " + r.status, p(r.summary), node("pre", JSON.stringify(r, null, 2))))));
  if (timeline) nodes.push(details("Event history", ...timeline.filter(i => i.entry_type !== "memory").map(i =>
    i.entry_type === "source" ? sourceLink(i.id, dateLabel(i.at) + " · " + i.source_name) : meta(dateLabel(i.at) + " · " + i.event_type))));
  area.replaceChildren(...nodes);
  syncInputs();
}
async function systemStatus() {
  const g = state.generation;
  let result;
  try { result = await api(state.health.demo_mode ? "/v1/demo/state" : "/health"); } catch { result = null; }
  if (g !== state.generation) return;
  state.data.system = result;
  if (state.sheet === "presenter") renderDiagnostics();
}
function presenter() {
  if (!state.me || !state.member) { notice("Choose an available family member first."); return; }
  const actor = node("select");
  actor.id = "actor";
  for (const m of state.directory) actor.add(new Option(m.display_name, m.id));
  actor.value = state.actor;
  actor.onchange = () => { if (!state.busy) loadActor(actor.value); };
  actor.dataset.mutation = "actor";
  const label = node("label", "Using STAR as"); label.htmlFor = "actor";
  const controls = node("div");
  if (state.health.demo_mode) {
    const variant = node("select");
    variant.id = "variant";
    for (const [id, text] of Object.entries({main:"Main dataset", no_care_plan:"No care plan", no_pollen:"No pollen", followup_confirmed:"Already confirmed"})) variant.add(new Option(text, id));
    const variantLabel = node("label", "Dataset for reset"); variantLabel.htmlFor = "variant";
    controls.append(
      actions(button("Use example message", () => { go("conversation"); fill("Work's been fine, but I woke up coughing twice this week."); }),
        control("Advance to next morning", async () => {
          const r = await api("/v1/demo/advance", {});
          if (r.runs.some(run => run.status === "failed")) throw Error("The clock advanced but a review failed. Retry the advance or run a review.");
          go("conversation"); return "Moved to the next morning.";
        })),
      actions(control("Sync new records", async () => {
        const result = await api("/v1/demo/sync", {});
        return result.created.length ? "New records received." : "No new records available.";
      }), control("Run review", async () => {
        const r = await api(profilePath("agent/review"), {reason: "presenter"});
        return r.summary;
      }), control("Add an environmental observation", async () => {
        const r = await api("/v1/demo/environment/" + encodeURIComponent(state.member.id), {});
        return r.created ? "Observation added." : "This observation is already recorded.";
      })),
      details("Reset sample records", variantLabel, variant, control("Reset all sample profiles", async () => {
        await api("/v1/demo/reset", {variant: variant.value});
        state.draft = null; fill(""); go("conversation"); return "Sample profiles reset.";
      })));
  }
  const area = node("div"); area.id = "diagnostics";
  const docs = node("a", "API documentation"); docs.href = "/docs";
  showSheet("presenter", "Tools", label, actor, controls, area, docs);
  state.signatures.diagnostics = null;
  renderDiagnostics();
  systemStatus();
  refresh();
}
el("presenter-button").onclick = presenter;
async function start() {
  const g = state.generation;
  try {
    const [health, directory] = await Promise.all([api("/health"), api("/v1/identities")]);
    if (g !== state.generation) return;
    state.health = health;
    state.directory = directory;
    const status = el("disclosure");
    status.textContent = health.llm_mode === "mock" ? "Scripted replies" : health.configured ? "" : "Chat is unavailable";
    status.hidden = !status.textContent;
    const previous = saved("actor");
    const params = new URLSearchParams(location.search);
    const actor = directory.find(m => m.id === params.get("actor")) || directory.find(m => m.id === previous) || directory[0];
    if (!actor) throw Error("No household user available");
    await loadActor(actor.id, params.get("patient"));
  } catch {
    if (g === state.generation) el("notice").replaceChildren(retryLine("Couldn't connect to your household.", start));
  }
}
setInterval(async () => {
  if (!state.member || state.busy || state.polling || document.hidden) return;
  state.polling = true;
  try {
    await refresh();
    if (state.sheet === "presenter") await systemStatus();
  } finally { state.polling = false; }
}, 2500);
start();
