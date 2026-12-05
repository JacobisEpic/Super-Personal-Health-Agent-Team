"use strict";

const el = id => document.getElementById(id);
const state = {
  actor: "", me: null, member: null, roster: [], directory: [], health: null,
  generation: 0, request: 0, sourceRequest: 0, busy: false, polling: false,
  view: "dashboard", sheet: "", reviewed: null, draft: null, data: {}, signatures: {},
  household: undefined, admin: undefined, reveal: {}, facility: ""
};
const titles = {dashboard: "Dashboard", conversation: "Health chat", records: "Health records", admin: "Admin & sources"};
const relationships = {self: "Your own record", parent_guardian: "Parent or guardian", authorized_caregiver: "Authorized caregiver"};
const types = {ehr: "Clinical record", patient: "Reported in conversation", environment: "Regional observation", wearable: "Device reading", mock_provider: "Local scheduling record", care_team: "Caregiver visit report"};
const paths = {messages: "messages", insights: "insights", tasks: "tasks", confirmations: "sources?source_type=mock_provider", records: "sources", clinical: "sources?source_type=ehr&limit=100", fhir: "records", memory: "memory", runs: "agent/runs", timeline: "timeline"};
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
const dayLabel = value => !value ? "Undated" : value.length === 10 ? new Intl.DateTimeFormat("en-US", {month: "short", day: "numeric", year: "numeric", timeZone: "UTC"}).format(new Date(value + "T12:00:00Z")) : dateLabel(value);
const memberPath = (member, path) => "/v1/profiles/" + encodeURIComponent(member.id) + "/" + path;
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
  el("known").replaceChildren();
  el("starters").replaceChildren();
  el("secondary").replaceChildren();
  el("notice").replaceChildren();
  el("message").value = "";
  el("message").placeholder = "Message STAR…";
  el("composer-label").textContent = "Message STAR";
  el("initials").textContent = "·";
  el("patient-name").textContent = "Choose a person";
  el("relationship").textContent = "Viewing";
  el("title").textContent = titles[state.view];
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

async function source(id, member = state.member) {
  const g = state.generation, seq = ++state.sourceRequest;
  el("source-person").textContent = member.display_name;
  el("source-title").textContent = "Source record";
  el("source-body").textContent = "Loading record…";
  if (!el("source").open) el("source").showModal();
  try {
    const s = await api(memberPath(member, "sources/" + encodeURIComponent(id)));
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
    el("source-body").replaceChildren(retryLine("This record could not be loaded.", () => source(id, member)));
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
function heading(view) {
  if (view === "conversation" && state.member) return self() ? "Your health chat" : "About " + name();
  if (view === "records" && state.member) return self() ? "Your health records" : name() + "’s health records";
  if (view === "dashboard" && state.me) return "Hello, " + state.me.display_name.split(" ")[0];
  return titles[view];
}
function go(view, focus = true) {
  closeSheets();
  state.view = view;
  state.signatures.secondary = null;
  const chat = view === "conversation";
  el("conversation").hidden = !chat;
  el("secondary").hidden = chat;
  el("chat-form").hidden = !chat;
  el("starters").hidden = !chat;
  el("title").textContent = heading(view);
  document.querySelectorAll("#navigation button").forEach(b => {
    if (b.dataset.view === view) b.setAttribute("aria-current", "page");
    else b.removeAttribute("aria-current");
  });
  if (view === "dashboard") loadHousehold();
  if (view === "admin") loadAdmin();
  if (state.member) {
    render();
    if (view === "records" || chat) refresh();
  } else if (!chat) renderSecondary();
  if (chat) positionConversation();
  else el("scroll").scrollTop = 0;
  if (focus) el("title").focus({preventScroll: true});
}
function openFor(member, view) {
  if (member.id === state.member?.id) return go(view);
  state.view = view;
  selectMember(member);
}
function ask(member, prompt) {
  openFor(member, "conversation");
  fill(prompt);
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
  go(state.view, false);
  syncInputs();
  refresh();
}
async function loadActor(id, requestedPatient) {
  clearPatient();
  state.me = null;
  state.roster = [];
  state.household = state.admin = undefined;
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
  if (state.view === "dashboard") return renderDashboard();
  if (state.view === "admin") return renderAdmin();
  if (state.view === "records") return renderRecords();
}
function chip(text, cls = "chip") {
  return node("span", text, cls);
}
function svg(tag, attrs = {}) {
  const n = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  return n;
}
function sparkline(signal) {
  const values = signal.series.map(x => x.value);
  const lo = Math.min(...values, signal.baseline) - 4, hi = Math.max(...values) + 4;
  const y = v => (36 - (v - lo) / (hi - lo) * 36).toFixed(1);
  const x = i => (i / Math.max(values.length - 1, 1) * 100).toFixed(1);
  const chart = svg("svg", {viewBox: "0 0 100 36", preserveAspectRatio: "none", class: "spark", role: "img",
    "aria-label": "Resting heart rate over " + values.length + " days. Baseline " + signal.baseline + " bpm, latest " + signal.value + " bpm."});
  chart.append(svg("line", {x1: 0, x2: 100, y1: y(signal.baseline), y2: y(signal.baseline), class: "base"}),
    svg("polyline", {points: values.map((v, i) => x(i) + "," + y(v)).join(" ")}));
  signal.series.forEach((point, i) => { if (point.recent) chart.append(svg("circle", {cx: x(i), cy: y(point.value), r: 2.4})); });
  return chart;
}
function signalCard(signal, index, member) {
  const card = node("li", undefined, "signal " + signal.role);
  card.append(node("span", String(index + 1), "step"), node("small", signal.label, "eyebrow"), node("h3", signal.finding),
    meta(dateLabel(signal.occurred_at, true)));
  if (signal.series) card.append(sparkline(signal), meta("Dashed line: " + signal.baseline + " bpm personal baseline"));
  else card.append(node("blockquote", signal.excerpt.length > 150 ? signal.excerpt.slice(0, 147) + "…" : signal.excerpt));
  card.append(button(signal.source_name, () => source(signal.source_id, member)));
  return card;
}
function wires(count) {
  const box = svg("svg", {viewBox: "0 0 100 40", preserveAspectRatio: "none", class: "wires", "aria-hidden": "true"});
  for (let i = 0; i < count; i++) {
    const from = ((i + .5) / count * 100).toFixed(1);
    box.append(svg("path", {d: `M${from} 0 C${from} 22, 50 18, 50 40`, class: "wire w" + i, "vector-effect": "non-scaling-stroke"}));
  }
  return box;
}
function alertCard(alert) {
  const member = alert.member, first = member.display_name.split(" ")[0], key = alert.id;
  const total = alert.signals.length;
  const card = node("section", undefined, "alert");
  card.setAttribute("aria-label", "Needs attention: " + member.display_name);
  const head = node("div", undefined, "alert-head");
  head.append(chip("Needs attention · " + member.display_name, "badge"), meta("Checked " + dateLabel(alert.detected_at, true)));
  const flow = node("ol", undefined, "flow");
  alert.signals.forEach((s, i) => flow.append(signalCard(s, i, member)));
  const lines = wires(total);
  const insight = node("div", undefined, "insight");
  const evidence = node("ol", undefined, "evidence");
  for (const s of alert.signals) {
    const li = node("li");
    li.append(node("strong", s.label), node("span", " · " + dateLabel(s.occurred_at, true), "meta"), p(s.finding),
      button("Read " + s.source_name, () => source(s.source_id, member)));
    evidence.append(li);
  }
  const missed = node("div", undefined, "missed");
  missed.append(node("h4", "Why either caregiver alone could miss this"));
  for (const s of alert.signals) {
    const line = node("p");
    line.append(node("strong", s.label + ". "), s.alone);
    missed.append(line);
  }
  insight.append(node("small", "Flagged by a fixed cross-source rule · potential health concern", "eyebrow"), node("h3", alert.title + " for " + first),
    node("p", alert.summary, "insight-text"), meta(alert.framing), node("h4", "Supporting evidence"), evidence, missed,
    actions(button(alert.action.label, () => ask(member, alert.action.prompt), "primary"),
      button("Open " + first + "’s records", () => openFor(member, "records"))),
    node("p", alert.safety, "safety"), details("How STAR checks this", p(alert.rule)));
  const stepper = actions();
  const intro = node("p", "STAR found " + total + " separate signals for " + first + ". Each one came from a different source.", "lede");
  card.append(head, node("h2", "Four signals, one pattern"), intro, flow, lines, insight, stepper);
  const show = step => {
    state.reveal[key] = step;
    saved("reveal." + key, String(step));
    [...flow.children].forEach((li, i) => { li.hidden = i >= step; });
    lines.classList.toggle("shown", step > total);
    insight.hidden = step <= total;
    const next = step < total ? button("Show next signal (" + (step + 1) + " of " + total + ")", () => show(step + 1), "primary")
      : step === total ? button("Reveal STAR’s insight", () => show(step + 1), "primary") : null;
    stepper.replaceChildren(...[next, step <= total && button("Show everything", () => show(total + 1)),
      step > 1 && button("Replay", () => show(1))].filter(Boolean));
  };
  show(state.reveal[key] ?? Number(saved("reveal." + key) || 1));
  return card;
}
function personCard(m, info) {
  const card = node("article", undefined, "person-card");
  const top = node("div", undefined, "member");
  const identity = node("div", undefined, "identity");
  identity.append(node("strong", m.display_name), node("small", m.access === "allowed" ? relationships[m.relationship] || "Family member" : "Not shared with you"));
  top.append(avatar(m.display_name), identity);
  card.append(top);
  if (m.access !== "allowed") {
    card.append(meta("Records stay private unless " + m.display_name.split(" ")[0] + " or a verified guardian shares them."));
    card.classList.add("restricted");
    return card;
  }
  if (!info) { card.append(meta("Loading…")); return card; }
  const open = (info.tasks || []).filter(t => ["PROPOSED", "REQUESTED"].includes(t.state)).length;
  const facts = [info.signals?.length ? chip(info.signals.length + " needs attention", "chip warn") : chip("No alerts", "chip calm"),
    open && chip(open + " care update" + (open > 1 ? "s" : "")), info.fhir && chip(info.fhir.total + " records")].filter(Boolean);
  const tags = node("div", undefined, "chips");
  tags.append(...facts);
  card.append(tags);
  const visit = info.fhir?.encounters?.[0];
  if (visit) card.append(meta("Last visit " + dayLabel(visit.date) + (visit.facility ? " · " + visit.facility : "")));
  card.append(actions(button("Health chat", () => openFor(m, "conversation")), button("Records", () => openFor(m, "records"))));
  return card;
}
async function loadHousehold() {
  const actor = state.actor, seq = state.householdRequest = (state.householdRequest || 0) + 1;
  const allowed = state.roster.filter(m => m.access === "allowed");
  try {
    const previous = state.household?.people || {};
    const results = await Promise.all(allowed.map(async m => {
      const [signals, tasks, fhir] = await Promise.all([api(memberPath(m, "signals")), api(memberPath(m, "tasks")),
        previous[m.id]?.fhir || api(memberPath(m, "records"))]);
      return {member: m, signals, tasks, fhir};
    }));
    if (actor !== state.actor || seq !== state.householdRequest) return;
    state.household = {alerts: results.flatMap(r => r.signals.map(s => ({...s, member: r.member}))),
      people: Object.fromEntries(results.map(r => [r.member.id, r]))};
  } catch (e) {
    if (actor !== state.actor || seq !== state.householdRequest) return;
    if ([401, 403].includes(e.status)) return accessLost();
    state.household = null;
  }
  if (state.view === "dashboard") renderDashboard();
}
function renderDashboard() {
  const h = state.household;
  if (!changed("secondary", ["dashboard", h && {a: h.alerts, p: Object.values(h.people).map(r => [r.signals, r.tasks, r.fhir?.total])}, state.roster])) return;
  const nodes = [meta("A quick look at your family. Everything here is synthetic demo data.")];
  if (h === undefined) nodes.push(meta("Loading your family…"));
  else if (h === null) nodes.push(retryLine("Couldn't load your family overview.", loadHousehold));
  else {
    for (const alert of h.alerts) nodes.push(alertCard(alert));
    if (!h.alerts.length) nodes.push(node("p", "Nothing needs your attention right now.", "quiet"));
  }
  const grid = node("div", undefined, "people");
  grid.append(...state.roster.map(m => personCard(m, h?.people?.[m.id])));
  nodes.push(node("h2", "Your family", "section-title"), grid);
  const updates = h ? Object.values(h.people).flatMap(r => (r.tasks || []).filter(t => ["PROPOSED", "REQUESTED", "RESOLVED"].includes(t.state)).map(t => ({t, m: r.member}))) : [];
  if (updates.length) {
    nodes.push(node("h2", "Care updates", "section-title"));
    for (const {t, m} of updates) {
      const row = node("div", undefined, "row member");
      const identity = node("div", undefined, "identity");
      identity.append(node("strong", t.title || "Follow-up"), node("small", m.display_name + " · " + ({PROPOSED: "Waiting for your review", REQUESTED: "Request sent", RESOLVED: "Confirmed"}[t.state])));
      row.append(identity, button("Open", () => openFor(m, "conversation")));
      nodes.push(row);
    }
  }
  el("secondary").replaceChildren(...nodes);
}
async function fhirRecord(id) {
  const member = state.member, g = state.generation, seq = ++state.sourceRequest;
  el("source-person").textContent = member.display_name;
  el("source-title").textContent = "Health record";
  el("source-body").textContent = "Loading record…";
  if (!el("source").open) el("source").showModal();
  try {
    const r = await api(memberPath(member, "records/" + id.split("/").map(encodeURIComponent).join("/")));
    if (g !== state.generation || seq !== state.sourceRequest || !el("source").open) return;
    el("source-title").textContent = r.title;
    const body = el("source-body");
    body.replaceChildren(meta([dayLabel(r.date), r.facility, r.type].filter(Boolean).join(" · ")));
    if (r.text) body.append(node("div", r.text, "record-text document"));
    const raw = details("Raw FHIR JSON", node("pre", JSON.stringify(r.resource, null, 2)));
    if (!r.text) raw.open = true;
    body.append(raw);
  } catch (e) {
    if (g !== state.generation || seq !== state.sourceRequest) return;
    if ([401, 403].includes(e.status)) return accessLost();
    el("source-body").replaceChildren(retryLine("This record could not be loaded.", () => fhirRecord(id)));
  }
}
function recordRow(item, detail) {
  const row = node("article", undefined, "row record");
  row.append(meta([dayLabel(item.date), item.facility].filter(Boolean).join(" · ")), node("h3", item.title));
  if (detail) row.append(p(detail));
  row.append(button("View source record", () => fhirRecord(item.id)));
  return row;
}
function renderRecords() {
  const {fhir, records, clinical} = state.data;
  if (!changed("secondary", ["records", fhir, records?.map(r => r.id), clinical?.map(r => r.id), state.recordMode])) return;
  const nodes = [];
  if (fhir === undefined) nodes.push(meta("Loading health records…"));
  else if (fhir === null) nodes.push(retryLine("Couldn't load health records.", () => refresh()));
  else if (!fhir.total) nodes.push(p("No records have been imported for this person yet."));
  else {
    nodes.push(meta(fhir.total + " records from " + fhir.facilities.length + " sources, as of " + dayLabel(fhir.as_of) + ". This is the original data from each source. Open any item to read the document or FHIR record."));
    const mode = state.recordMode || "source";
    const tabs = node("div", undefined, "chips filters");
    for (const [key, text] of [["source", "By source"], ["type", "By record type"]]) {
      const b = button(text, () => { state.recordMode = key; renderRecords(); }, "chip");
      b.setAttribute("aria-pressed", String(mode === key));
      tabs.append(b);
    }
    nodes.push(tabs);
    const kinds = [["Document", fhir.documents], ["Condition", fhir.conditions], ["Medication", fhir.medications],
      ["Visit", fhir.encounters], ["Immunization", fhir.immunizations], ["Measurement", fhir.observations]];
    if (mode === "source") {
      const grid = node("div", undefined, "sources");
      const names = [...fhir.facilities.map(f => f.name), "Other sources"];
      names.forEach((facility, index) => {
        const items = kinds.flatMap(([kind, list]) => list.filter(i => (i.facility || "Other sources") === facility).map(i => ({...i, kind})));
        if (!items.length) return;
        const card = node("article", undefined, "source-card");
        card.append(node("span", initials(facility), "avatar"), node("h3", facility),
          meta(items.length + " records"), chip("Original · synthetic FHIR R4"));
        const lines = items.map((item, n) => {
          const line = button("", () => fhirRecord(item.id), "record-line");
          line.append(node("span", item.title + " · " + dayLabel(item.date)), node("small", item.kind + " · #" + (index + 1) + "-" + (n + 1)));
          return line;
        });
        card.append(...lines.slice(0, 8));
        if (lines.length > 8) card.append(details("Show " + (lines.length - 8) + " more", ...lines.slice(8)));
        grid.append(card);
      });
      nodes.push(grid);
    } else {
      const section = (title, items, draw, limit = 5) => {
        const rows = items.map(draw);
        if (!rows.length) return;
        nodes.push(node("h2", title, "section-title"), ...rows.slice(0, limit));
        if (rows.length > limit) nodes.push(details("Show " + (rows.length - limit) + " more", ...rows.slice(limit)));
      };
      section("Documents", fhir.documents, d => {
        const row = recordRow(d, d.excerpt ? d.excerpt + "…" : "");
        row.querySelector("button").textContent = "Open document";
        return row;
      });
      section("Conditions", fhir.conditions, c => recordRow(c, c.status && c.status[0].toUpperCase() + c.status.slice(1)));
      section("Medications", fhir.medications, m => recordRow(m, m.status && m.status[0].toUpperCase() + m.status.slice(1)));
      section("Visits", fhir.encounters, e => recordRow(e));
      section("Immunizations", fhir.immunizations, i => recordRow(i));
      section("Measurements", fhir.observations, o => recordRow(o, [o.value && "Latest " + o.value, o.count > 1 && o.count + " readings"].filter(Boolean).join(" · ")));
    }
  }
  const unique = new Map([...(clinical || []), ...(records || [])].map(r => [r.id, r]));
  const received = [...unique.values()].sort((a, b) => Date.parse(b.occurred_at) - Date.parse(a.occurred_at));
  if (received.length) {
    const rows = received.map(item => {
      const row = node("article", undefined, "row");
      row.append(meta(dateLabel(item.occurred_at) + " · " + (types[item.source_type] || "Source")), node("h3", item.source_name), p(item.payload.text), sourceLink(item.id));
      return row;
    });
    nodes.push(node("h2", "Received by STAR", "section-title"), meta("Caregiver reports, device readings and clinic updates that reached STAR directly."), ...rows.slice(0, 5));
    if (rows.length > 5) nodes.push(details("Show " + (rows.length - 5) + " more", ...rows.slice(5)));
  }
  el("secondary").replaceChildren(...nodes);
}
function renderKnown() {
  const memory = state.data.memory;
  if (state.view !== "conversation" || !changed("known", [memory, state.data.records?.map(r => r.id)])) return;
  if (!memory?.length) { el("known").replaceChildren(); return; }
  const rows = memory.map(item => {
    const origin = state.data.records?.find(source => source.id === item.source_id);
    const attribution = origin?.source_name.startsWith("Caregiver conversation (") || item.source_type === "care_team" ? origin?.source_name : types[item.source_type];
    const row = node("div", undefined, "row");
    row.append(meta(dateLabel(item.observed_at) + " · " + (attribution || "Record") + (item.supersedes_id ? " · Corrected" : "")), p(item.content), sourceLink(item.source_id));
    if (self() && item.source_type === "patient") row.append(button("Correct in conversation", () => fill("Actually, I meant ")));
    return row;
  });
  const panel = details("What STAR knows about " + (self() ? "you" : name().split(" ")[0]) + " (" + rows.length + ")", ...rows);
  panel.className = "known";
  el("known").replaceChildren(panel);
}
function starters() {
  const first = name().split(" ")[0];
  if (self()) return ["What do my records say about me?", "Who is my primary care provider?", "What have I told you recently?"];
  return ["What did the caregivers report about " + first + " this week?", "Is anything different from " + first + "’s usual?",
    "Why did STAR flag a possible change for " + first + "?", "Help me arrange a follow-up visit for " + first + "."];
}
function renderStarters() {
  if (state.view !== "conversation" || !state.member || !changed("starters", [state.member.id, state.actor])) return;
  el("starters").replaceChildren(...starters().map(text => {
    const b = button(text, () => { if (!state.busy) { fill(text); el("chat-form").requestSubmit(); } }, "chip");
    b.dataset.mutation = "starter";
    return b;
  }));
}
async function loadAdmin() {
  const actor = state.actor;
  try {
    const result = await api("/v1/household/admin");
    if (actor !== state.actor) return;
    state.admin = result;
  } catch (e) {
    if (actor !== state.actor) return;
    if ([401, 403].includes(e.status)) return accessLost();
    state.admin = null;
  }
  if (state.view === "admin") renderAdmin();
}
const bases = {individual_access_self: "Own record", verified_legal_guardian: "Verified legal guardian", patient_consent_delegation: "Delegated by the patient", patient_directed_sharing: "Shared by the patient"};
const words = text => (text || "").replaceAll("_", " ");
function renderAdmin() {
  const a = state.admin;
  if (!changed("secondary", ["admin", a, state.roster, state.member?.id])) return;
  const nodes = [meta(state.me ? "Using STAR as " + state.me.display_name + ". You see only grants and sources that involve people you may view." : "")];
  if (a === undefined) { el("secondary").replaceChildren(...nodes, meta("Loading…")); return; }
  if (a === null) { el("secondary").replaceChildren(...nodes, retryLine("Couldn't load administration.", loadAdmin)); return; }
  nodes.push(node("h2", "People", "section-title"), familyList());
  nodes.push(node("h2", "Sharing and permissions", "section-title"));
  if (!a.grants.length) nodes.push(p("No sharing records for this account."));
  for (const g of a.grants) {
    const row = node("article", undefined, "row grant");
    const own = g.grantee === g.subject;
    row.append(node("h3", own ? g.subject + " · own record" : g.grantee + " can access " + g.subject),
      meta([bases[g.basis] || words(g.basis), g.start && "From " + dayLabel(g.start) + (g.end ? " to " + dayLabel(g.end) : ""), g.since && "Since " + dayLabel(g.since), g.revocable && "Revocable"].filter(Boolean).join(" · ")));
    const scopes = node("div", undefined, "chips");
    scopes.append(...g.scopes.map(scope => chip(words(scope))));
    row.append(scopes);
    if (g.restrictions?.length) row.append(details("Restrictions (" + g.restrictions.length + ")", ...g.restrictions.map(r => p(r))));
    if (g.revocation_method) row.append(meta(g.revocation_method));
    nodes.push(row);
  }
  for (const d of a.denied) {
    const row = node("div", undefined, "row");
    row.append(node("h3", d.grantee + " → " + d.subject), meta(d.status === "explicitly_denied" ? "Explicitly denied by the patient" : "Not shared"));
    if (d.note) row.append(p(d.note));
    nodes.push(row);
  }
  for (const l of a.legal_authority) {
    const row = node("div", undefined, "row");
    row.append(node("h3", "Legal authority · " + l.subject), meta(l.status === "verified" ? words(l.authority_type) + " · verified" : "None on file"));
    if (l.note) row.append(p(l.note));
    nodes.push(row);
  }
  if (a.principles.length) nodes.push(details("How access works", ...a.principles.map(x => p(x)), ...(a.revocation ? [meta("Revocation: " + a.revocation)] : [])));
  nodes.push(node("h2", "Connected sources", "section-title"), node("h3", "Practices and care facilities", "subhead"));
  for (const f of a.facilities) {
    const row = node("div", undefined, "row member");
    const identity = node("div", undefined, "identity");
    identity.append(node("strong", f.name), node("small", f.type));
    const links = node("div", undefined, "chips");
    links.append(...f.members.map(m => chip(m.person.split(" ")[0] + " · " + words(m.association_type) + (m.status === "ended" ? " (past)" : ""), m.status === "ended" ? "chip" : "chip calm")));
    identity.append(links);
    row.append(identity);
    nodes.push(row);
  }
  if (a.networks.length) {
    nodes.push(node("h3", "Health information networks", "subhead"));
    for (const n of a.networks) {
      const row = node("div", undefined, "row");
      row.append(node("strong", n.name), meta("Modeled for this demo"), p(n.description));
      if (n.note) row.append(details("Boundary", p(n.note)));
      nodes.push(row);
    }
  }
  nodes.push(node("h3", "Continuous monitoring", "subhead"));
  for (const d of a.monitoring) {
    const row = node("div", undefined, "row member");
    const identity = node("div", undefined, "identity");
    identity.append(node("strong", d.name), node("small", [d.person, d.metrics.map(words).join(", "), d.sync, d.last_reading && "Last reading " + dateLabel(d.last_reading, true)].filter(Boolean).join(" · ")));
    row.append(identity, chip("Connected", "chip calm"));
    nodes.push(row);
  }
  for (const d of a.available) {
    const row = node("div", undefined, "row member");
    const identity = node("div", undefined, "identity");
    identity.append(node("strong", d.name), node("small", d.examples));
    const connect = button("Connect", null);
    connect.disabled = true;
    connect.title = "Not available in this demo";
    row.append(identity, connect);
    nodes.push(row);
  }
  el("secondary").replaceChildren(...nodes);
}
function render() {
  renderThread();
  renderKnown();
  renderStarters();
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
    if (k === "clinical" || k === "fhir") return state.view === "records";
    if (k === "memory") return state.view === "conversation";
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
    if (state.view === "dashboard" && !state.sheet) await loadHousehold();
    if (state.sheet === "presenter") await systemStatus();
  } finally { state.polling = false; }
}, 2500);
start();
