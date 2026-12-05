"use strict";

const el = id => document.getElementById(id);
const state = {actor: "", names: {}, profile: "", name: "", generation: 0, request: 0, busy: false, demo: true, previous: {}, sourceRequest: 0, draft: null, polling: false};
const sections = ["records", "timeline", "messages", "memory", "insights", "tasks", "runs"];
const counts = ["record-count", "memory-count", "inbox-count", "task-count"];
const stamp = (value, full = false) => new Intl.DateTimeFormat("en-US", {
  timeZone: "America/New_York", month: "short", day: "numeric",
  ...(full ? {hour: "numeric", minute: "2-digit", timeZoneName: "short"} : {})
}).format(new Date(value));
const pretty = value => value.replaceAll("_", " ");
const node = (tag, text, cls) => {
  const n = document.createElement(tag);
  if (text !== undefined) n.textContent = text;
  if (cls) n.className = cls;
  return n;
};
const empty = text => node("p", text, "empty");
const button = (label, handler, cls) => {
  const b = node("button", label, cls);
  b.type = "button";
  b.onclick = handler;
  return b;
};
const label = (text, warm = false) => node("span", text, "label" + (warm ? " warm" : ""));
const para = text => node("p", text);
const small = text => node("div", text, "small");
const details = (title, ...content) => {
  const d = node("details");
  d.append(node("summary", title), ...content);
  return d;
};
const humanState = s => ({PROPOSED: "Proposed", REQUESTED: "Request sent", RESOLVED: "Arrangement resolved", DISMISSED: "Dismissed"}[s] || s);

async function api(path, body) {
  const headers = state.actor ? {"X-Acting-User": state.actor} : {};
  const res = await fetch(path, body === undefined ? {cache: "no-store", headers} : {
    method: "POST", headers: {...headers, "Content-Type": "application/json"}, body: JSON.stringify(body)
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(typeof data.detail === "string" ? data.detail : data.detail?.summary || "Request failed (" + res.status + ")");
  }
  return res.json();
}

function notify(text, error = false) {
  const n = el("notice");
  n.textContent = text;
  n.hidden = !text;
  n.classList.toggle("error", error);
  clearTimeout(state.noticeTimer);
  if (text && !error && text !== "Working…") state.noticeTimer = setTimeout(() => { n.hidden = true; }, 5000);
}

function lockInputs() {
  document.querySelectorAll("main button, main select, main textarea").forEach(control => {
    control.disabled = state.busy;
  });
}

async function action(job) {
  if (state.busy) return;
  const generation = state.generation;
  state.busy = true;
  lockInputs();
  // Keep the profile fixed while a mutation is in flight.
  el("profile").disabled = el("actor").disabled = true;
  notify("Working…");
  try {
    const result = await job();
    if (generation === state.generation) notify(result);
  } catch (e) {
    if (generation === state.generation) notify(e.message, true);
  } finally {
    if (generation === state.generation) {
      await refresh().catch(e => notify(e.message, true));
      state.busy = false;
      lockInputs();
      el("profile").disabled = el("actor").disabled = false;
    }
  }
}

function sourceChip(id, title = "View source") {
  return button(title, () => showSource(id), "chip");
}

async function showSource(id) {
  const g = state.generation;
  const seq = ++state.sourceRequest;
  try {
    const s = await api("/v1/profiles/" + state.profile + "/sources/" + encodeURIComponent(id));
    if (g !== state.generation || seq !== state.sourceRequest) return;
    const heading = node("h2", s.source_name);
    heading.id = "dialog-title";
    const d = details("Original event payload", node("pre", JSON.stringify(s.payload, null, 2)));
    el("source-detail").replaceChildren(heading, small(stamp(s.occurred_at, true) + " · " + pretty(s.event_type)),
      para(s.payload.text), small("Source ID · " + s.id), small("Imported · " + stamp(s.ingested_at, true)), d);
    if (!el("source-dialog").open) el("source-dialog").showModal();
  } catch (e) { if (g === state.generation) notify(e.message, true); }
}

function renderRecords(sources) {
  el("record-count").textContent = sources.length;
  return sources.length ? sources.map(s => {
    const c = node("article", undefined, "item");
    c.append(small(stamp(s.occurred_at) + " · " + pretty(s.event_type)), node("h3", s.source_name),
      para(s.payload.text));
    for (const p of s.payload.care_plan_items || []) c.append(label("Follow-up due " + p.due_date, true));
    const link = node("div");
    link.append(sourceChip(s.id));
    c.append(link);
    return c;
  }) : [empty("No clinical records in this profile.")];
}

function renderTimeline(data) {
  const items = data.filter(i => i.entry_type !== "memory");
  if (!items.length) return [empty("No recorded events.")];
  return items.slice(0, 8).map(i => {
    const c = node("article", undefined, "item timeline-item");
    c.append(small(stamp(i.at, true)), node("h3", i.entry_type === "action" ? pretty(i.event_type.toLowerCase()) : i.source_name));
    if (i.entry_type === "source") c.append(sourceChip(i.id, pretty(i.event_type)));
    else c.append(small(i.actor));
    return c;
  });
}

function renderMessages(data) {
  if (!data.length) return [empty("Start a conversation for this profile.")];
  return data.map(m => {
    const c = node("article", undefined, "message " + m.role);
    const author = m.role === "user" ? (state.names[m.result?.acting_user] || state.name) : "Care companion";
    c.append(small(author + " · " + stamp(m.created_at)),
      node("p", m.content, "bubble"));
    if (m.processing_status === "failed" || m.processing_status === "pending") {
      c.append(small("Message saved · processing " + m.processing_status), button("Retry processing",
        () => action(async () => { await postChat(m.content, m.client_id); return "Message processed."; }), "chip"));
    }
    if (m.role === "assistant") {
      for (const id of m.result?.evidence_ids || []) c.append(sourceChip(id));
    }
    return c;
  });
}

function renderMemory(data) {
  el("memory-count").textContent = data.length;
  return data.length ? data.map(f => {
    const c = node("article", undefined, "item");
    c.append(label(f.source_type === "patient" ? "Patient reported" : "Clinical record"),
      small(stamp(f.observed_at) + " · " + pretty(f.category) + (f.supersedes_id ? " · Corrected" : "")),
      para(f.content), sourceChip(f.source_id));
    return c;
  }) : [empty("No active memories.")];
}

function renderInsights(data) {
  el("inbox-count").textContent = data.length;
  return data.length ? data.map(i => {
    const c = node("article", undefined, "item");
    c.append(label("Agent inference"), small("Reviewed " + stamp(i.created_at, true)));
    if (i.task_state === "PROPOSED" && i.evidence_current) {
      c.append(node("h3", i.title), para(i.summary), small(i.uncertainty), para("Proposed action · " + i.proposed_action));
    } else {
      const title = i.task_state === "PROPOSED" ? "Patient report corrected" : humanState(i.task_state);
      c.append(node("h3", title), details("Original review", para(i.summary), small(i.uncertainty)));
    }
    const refs = details("Supporting evidence (" + i.evidence.length + ")");
    for (const e of i.evidence) {
      const row = node("div");
      row.append(sourceChip(e.id, e.source_name), small(pretty(e.role)));
      refs.append(row);
    }
    c.append(refs);
    return c;
  }) : [empty("No insights yet. The next review checks this profile’s records and reports.")];
}

function renderTasks(data) {
  el("task-count").textContent = data.length;
  return data.length ? data.map(t => {
    const c = node("article", undefined, "item task");
    c.append(label(humanState(t.state), t.state === "PROPOSED"), node("h3", t.title),
      small("Due " + t.due_date), details("Simulated request draft", para(t.draft)));
    const row = node("div", undefined, "stack-actions");
    if (t.state === "PROPOSED" && !t.evidence_current) c.append(para("A supporting report was corrected. Review the new evidence before approval."));
    for (const [route, title] of [["approve", "Approve simulated request"], ["dismiss", "Dismiss"]]) {
      const choosing = t.requires_slot && !t.request_status;
      if (t.state === "PROPOSED" && (route === "dismiss" || (t.evidence_current && !choosing))) row.append(button(title, () => action(async () => {
        const consent = {client_action_id: route + "-" + t.id};
        if (route === "approve") consent.expected_revision = t.revision;
        await api("/v1/profiles/" + state.profile + "/tasks/" + t.id + "/" + route, consent);
        return route === "approve" ? "Approved. A simulated request was recorded." : "Task dismissed.";
      }), route === "approve" ? "primary" : ""));
    }
    const found = (state.options || {})[t.id];
    if (t.state === "PROPOSED" && t.requires_slot && !t.request_status) c.append(para("Choose an appointment option to prepare the request before approval."));
    if (t.state === "PROPOSED" && t.requires_slot) {
      row.append(button("Find appointment options", () => action(async () => {
        const r = await api("/v1/profiles/" + state.profile + "/tasks/" + t.id + "/coordinate", {});
        state.options = {...state.options, [t.id]: r};
        return r.options.length ? "Found " + r.options.length + " simulated options." : "No appointment options are available.";
      })));
      if (found) {
        const p = found.provider, cov = found.coverage;
        c.append(para(p.status === "found" ? p.name + ", " + p.practice : "No primary care provider on record"),
          small(cov.status === "on_file" ? cov.plan_name + " · member " + cov.member_ref_masked + " · simulated eligibility " +
            found.eligibility.status + " · " + pretty((found.network || {}).status || "unknown") : "No insurance information on file"));
        for (const o of found.options) row.append(button((o.matches_preference ? "★ " : "") + o.label, () => action(async () => {
          await api("/v1/profiles/" + state.profile + "/tasks/" + t.id + "/request", {slot_id: o.slot_id});
          return "Request prepared. Review the draft before approving.";
        })));
      }
    }
    if (t.action_type === "arrange_followup" && t.resolution_event_id) row.append(button("Visit summary", () => action(async () => {
      const v = await api("/v1/profiles/" + state.profile + "/tasks/" + t.id + "/visit-summary");
      const heading = node("h2", "Visit summary · " + (v.appointment || v.patient));
      heading.id = "dialog-title";
      el("source-detail").replaceChildren(heading, ...v.items.map(i => para(i.section + ": " + i.text)), small(v.disclaimer));
      if (!el("source-dialog").open) el("source-dialog").showModal();
      return "Visit summary prepared from available records.";
    })));
    if (t.state === "REQUESTED" && state.demo) row.append(button("Simulate provider confirmation", () => action(async () => {
      await api("/v1/demo/confirm", {profile_id: state.profile, task_id: t.id, client_action_id: "confirm-" + t.id});
      return "Appointment arrangement resolved.";
    }), "primary"));
    if (t.resolution_event_id) c.append(para("Appointment confirmed by the simulated provider. Attendance is unknown."),
      sourceChip(t.resolution_event_id, "Confirmation record"));
    if (t.actions.length) c.append(details("Action history", ...t.actions.map(a => para(pretty(a.event_type.toLowerCase()) + " · " + a.actor))));
    c.append(row);
    return c;
  }) : [empty("No care actions have been proposed.")];
}

function renderRuns(data) {
  return data.length ? data.slice(0, 8).map(r => {
    const d = details(pretty(r.trigger_type) + " · " + pretty(r.status),
      para(r.summary), small("Initiator · " + r.initiator + " | " + r.model_mode.toUpperCase() + " | " + r.latency_ms + " ms"),
      small("Review time · " + stamp(r.context_time, true)),
      small("Wall time · " + stamp(r.started_at, true)), small("Sources reviewed · " + r.retrieved_source_ids.join(", ")),
      small("Tasks written · " + (r.task_ids.join(", ") || "none")));
    d.className = "row-detail";
    return d;
  }) : [empty("No reviews recorded for this profile.")];
}

async function refresh() {
  const g = state.generation;
  const seq = ++state.request;
  const base = "/v1/profiles/" + state.profile + "/";
  const [records, timeline, messages, memory, insights, tasks, runs, system] = await Promise.all([
    ...["sources?source_type=ehr", "timeline", "messages", "memory", "insights", "tasks", "agent/runs"].map(p => api(base+p)),
    api(state.demo ? "/v1/demo/state" : "/health")
  ]);
  if (g !== state.generation || seq !== state.request) return;
  for (const [id, items, render] of [
    ["records",records,renderRecords], ["timeline",timeline,renderTimeline], ["messages",messages,renderMessages],
    ["memory",memory,renderMemory], ["insights",insights,renderInsights], ["tasks",tasks,renderTasks], ["runs",runs,renderRuns]
  ]) {
    const signature = JSON.stringify(id === "tasks" ? [items, state.options] : items);
    if (state.previous[id] === signature) continue;
    el(id).replaceChildren(...render(items));
    state.previous[id] = signature;
    if (id === "messages") el(id).scrollTop = el(id).scrollHeight;
  }
  el("clock").textContent = stamp(system.clock || new Date(), true);
  el("clock-label").textContent = state.demo ? "Demo clock" : "Local review clock";
  el("controls").hidden = !state.demo;
  el("controls-link").hidden = !state.demo;
  el("model").textContent = system.llm_mode === "mock" ? "MOCK · scripted model adapter" : "LIVE · " + (system.configured ? "configured model" : "configuration missing");
  el("worker").textContent = system.worker_error ? "Worker error · " + system.worker_error : system.worker_running ? "Worker running" : "Worker stopped";
  if (state.demo) el("variant-name").textContent = "Dataset · " + pretty(system.variant);
  lockInputs();
}

async function changeProfile() {
  state.generation++;
  state.previous = {};
  state.draft = null;
  state.profile = el("profile").value;
  state.name = el("profile").selectedOptions[0].textContent;
  el("heading").textContent = state.name.split(" ")[0] + "’s care workspace";
  el("message").value = "";
  sections.forEach(id => el(id).replaceChildren());
  counts.forEach(id => el(id).textContent = "");
  if (el("source-dialog").open) el("source-dialog").close();
  el("source-detail").replaceChildren();
  notify("");
  try { await refresh(); } catch (e) { notify(e.message, true); }
}

async function changeActor() {
  state.actor = el("actor").value;
  const view = await api("/v1/household");
  const me = view.acting_user;
  state.names = Object.fromEntries(view.profiles.map(p => [p.id, p.display_name]));
  const allowed = view.profiles.filter(p => p.access === "allowed");
  const restricted = view.profiles.filter(p => p.access === "restricted");
  el("profile").replaceChildren(...view.profiles.map(p => {
    const o = new Option(p.display_name + (p.access === "restricted" ? " · restricted" : p.relationship === "self" ? " · you" : ""), p.id);
    o.disabled = p.access === "restricted";
    return o;
  }));
  el("profile").value = me.id;
  const chip = (p, cls) => node("span", p.display_name.split(" ")[0] + (p.relationship && p.relationship !== "self" ? " (" + pretty(p.relationship) + ")" : ""), "access-chip " + cls);
  el("access").replaceChildren(
    node("span", "Acting as " + me.display_name + " · " + pretty(me.role).replace(/\b\w/g, c => c.toUpperCase()), "access-role"),
    node("span", "AI may access:", "access-title"), ...allowed.map(p => chip(p, "allowed")),
    ...(restricted.length ? [node("span", "Restricted:", "access-title"), ...restricted.map(p => chip(p, "restricted"))] : []));
  el("access").title = me.role_description;
  await changeProfile();
}

const newId = () => crypto.randomUUID ? crypto.randomUUID() : "msg-" + Date.now() + "-" + Math.random().toString(36).slice(2, 10);
const postChat = (message, id) => api("/v1/profiles/" + state.profile + "/chat", {message, client_message_id: id});
el("profile").onchange = changeProfile;
el("actor").onchange = () => changeActor().catch(e => notify(e.message, true));
el("close-source").onclick = () => el("source-dialog").close();
el("example").onclick = () => {
  el("message").value = "Work's been fine, but I woke up coughing twice this week.";
  el("message").focus();
};
el("chat-form").onsubmit = e => {
  e.preventDefault();
  const text = el("message").value.trim();
  if (!text) return;
  const id = state.draft?.text === text ? state.draft.id : newId();
  state.draft = {text, id};
  action(async () => {
    const reply = await postChat(text, id);
    state.draft = null;
    el("message").value = "";
    return ["safety_routed", "access_refused", "profile_redirect"].includes(reply.extraction_status) ? reply.reply : "Message saved.";
  });
};
el("advance").onclick = () => action(async () => {
  const r = await api("/v1/demo/advance", {});
  if (r.runs.some(run => run.status === "failed")) throw new Error("Demo clock advanced, but a scheduled review failed. Retry Advance or Run review.");
  if (r.runs.some(run => run.status === "accepted")) return "Demo clock advanced to next morning. New care insight proposed.";
  return r.runs.length ? "Demo clock advanced to next morning. No new care action needed." : "Demo clock is already at next morning. No reviews due.";
});
el("review").onclick = () => action(async () => {
  const r = await api("/v1/profiles/" + state.profile + "/agent/review", {reason: "console"});
  return "Manual review · " + pretty(r.status) + ". " + r.summary;
});
el("inject").onclick = () => action(async () => {
  const r = await api("/v1/demo/environment/" + state.profile, {});
  return r.created ? "Simulated environment event imported." : "This environment event is already recorded.";
});
el("reset-form").onsubmit = e => {
  e.preventDefault();
  action(async () => {
    await api("/v1/demo/reset", {variant: el("variant").value});
    state.draft = null;
    el("message").value = "";
    return "Synthetic dataset reset.";
  });
};

async function start() {
  const [health, profiles] = await Promise.all([api("/health"), api("/v1/identities")]);
  state.demo = health.demo_mode;
  for (const p of profiles) el("actor").add(new Option(p.display_name, p.id));
  el("profile").disabled = el("actor").disabled = false;
  await changeActor();
  setInterval(() => {
    if (state.busy || state.polling || document.hidden) return;
    const generation = state.generation;
    state.polling = true;
    refresh().catch(e => {
      if (generation === state.generation) notify(e.message, true);
    }).finally(() => { state.polling = false; });
  }, 2500);
}
start().catch(e => notify(e.message, true));
