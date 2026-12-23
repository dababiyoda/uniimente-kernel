// GREG phone client UI. Holds one non-extractable device key in IndexedDB and talks to
// `greg serve` over the same origin. Every read and every command is signed on the phone;
// the body re-verifies everything and remains the only writer of its history.
import { askAnswers, askTerms, newDeviceKey, signCommand, signRead } from "./core.js";

const $ = (id) => document.getElementById(id);
let device = null;
let bodyId = null;

function db() {
  return new Promise((resolve, reject) => {
    const open = indexedDB.open("greg-phone", 1);
    open.onupgradeneeded = () => open.result.createObjectStore("keys");
    open.onsuccess = () => resolve(open.result);
    open.onerror = () => reject(open.error);
  });
}

async function loadKey() {
  const store = (await db()).transaction("keys").objectStore("keys");
  return new Promise((resolve) => { const get = store.get("device"); get.onsuccess = () => resolve(get.result || null); });
}

async function saveKey(key) {
  const tx = (await db()).transaction("keys", "readwrite");
  tx.objectStore("keys").put(key, "device");
  return new Promise((resolve, reject) => { tx.oncomplete = resolve; tx.onerror = () => reject(tx.error); });
}

async function api(path) {
  const headers = await signRead(device, { bodyId, method: "GET", path });
  const response = await fetch(path, { headers });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || response.status);
  return data;
}

async function send(kind, body) {
  const envelope = await signCommand(device, { kind, body, bodyId });
  const response = await fetch("/api/command", { method: "POST", body: JSON.stringify(envelope),
                                                 headers: { "Content-Type": "application/json" } });
  const data = await response.json();
  note(response.ok ? `${kind} signed on this phone and delivered; the body verifies it next.` : `Refused: ${data.error}`);
  setTimeout(refresh, 1500);
  return data;
}

// STOP is done when /api/stop says CONFIRMED, not when it was delivered. Timed on this phone, from the tap.
async function stopGreg() {
  const tapped = performance.now();
  const elapsed = () => ((performance.now() - tapped) / 1000).toFixed(1);
  let sent;
  try { sent = await send("BODY_STOP", {}); } catch (e) { note(`STOP was NOT delivered: ${e.message}`); return; }
  if (sent.error) return;
  if (!sent.delivered_to_guard) {
    note("STOP received by the body's inbox. This body has no stop guard, so nothing confirms that it stopped.");
    return;
  }
  while (performance.now() - tapped < 60000) {
    try {
      const now = await api("/api/stop");
      if (now.state === "CONFIRMED") {
        const unknown = now.stop.effects?.outcome_unknown?.length ?? 0;
        $("note").dataset.stopSeconds = elapsed();
        note(`STOPPED. Confirmed ${elapsed()} s after your tap: none of GREG's processes is left.` +
          (unknown ? ` ${unknown} action(s) had started and may have taken effect; GREG checks them after you resume it.` : ""));
        return;
      }
      note(`STOP received ${elapsed()} s ago, not confirmed yet: ${now.why || now.state}`);
    } catch (e) { note(`STOP received, not confirmed: ${e.message}`); }
    await new Promise((done) => setTimeout(done, 500));
  }
  note("STOP is NOT confirmed after 60 s. Go to the computer and turn GREG off there.");
}

function note(text) { $("note").textContent = text; }

function el(tag, text, cls) { const n = document.createElement(tag); if (text) n.textContent = text; if (cls) n.className = cls; return n; }

function renderDecisions(list) {
  const box = $("decisions");
  box.replaceChildren();
  if (!list.length) { box.append(el("p", "Nothing needs your decision.", "muted")); return; }
  for (const r of list) {
    const card = el("article", null, "card");
    card.dataset.requestId = r.request_id;
    card.append(el("h3", r.mission_id ? `${r.kind} · ${r.mission_id}` : r.kind), el("p", r.why_now), el("p", "Recommendation: " + r.recommendation, "muted"));
    if (r.wording_withheld) card.append(el("p", "GREG's wording was withheld (" + r.wording_withheld.rules.join(", ") + "); the facts and options are unchanged."));
    if (r.answer_effect) card.append(el("p", "What your answer does: " + r.answer_effect));
    if (r.expected_effect) card.append(el("p", "Expected effect: " + r.expected_effect));
    for (const o of r.options || []) card.append(el("p", `• ${o.option} — ${o.cost} — ${o.expected_effect}`, "muted"));
    if (r.uncertainty) card.append(el("p", "Uncertainty: " + r.uncertainty, "muted"));
    for (const line of askTerms(r)) card.append(el("p", line));   // the authority asked for, what approving covers, what silence does
    if (r.answerable === false) { box.append(card); continue; }   // e.g. SCOPE_RENEWAL: a new signed MISSION renews it
    const reason = el("input"); reason.placeholder = "reason (optional)"; reason.setAttribute("aria-label", "reason");
    // Only answers the body accepts: a RECONCILIATION takes reconcile_* answers, never approve/reject.
    const buttons = askAnswers(r).map(([label, answer], i) => {
      const b = el("button", label); b.className = i === 0 ? "approve" : "reject";
      b.onclick = () => send("DECISION", { request_id: r.request_id, answer, reason: reason.value });
      return b;
    });
    card.append(reason, el("div", null, "row")); card.lastChild.append(...buttons);
    box.append(card);
  }
}

// Everything tapped here is a signed command: the body checks the signature and this phone's permissions again.
function button(label, act, cls) { const b = el("button", label, cls); b.onclick = act; return b; }

function challengeForm(eventId) {
  const why = el("input"), row = el("div", null, "row"), box = el("div");
  why.placeholder = "what is wrong with this?";
  why.setAttribute("aria-label", "challenge");
  row.append(button("Challenge", () => why.value.trim() ? send("CRITIQUE", { target_event_id: eventId, verdict: "reject",
    evidence_type: "founder_judgment", text: why.value.trim() }) : note("Say what is wrong first."), "reject"));
  box.append(why, row);
  return box;
}

async function showEvidence(missionId, box) {
  try {
    const found = (await api("/api/evidence/" + encodeURIComponent(missionId))).data;
    box.replaceChildren(el("p", `${found.rows.length} of ${found.rows_total} records, newest first`, "muted"),
      ...found.rows.map((r) => {
        const card = el("article", null, "card");
        card.dataset.eventId = r.event_id;
        const result = r.status || (r.passed === true ? "passed" : r.passed === false ? "did not pass" : "");
        card.append(el("p", [r.what, r.action_id || r.check_id, result, r.at].filter(Boolean).join(" · ")));
        if (r.receipt) card.append(el("p", "Receipt " + r.receipt, "muted"));
        for (const c of r.challenges) card.append(el("p", `You challenged this: ${c.text}`));
        card.append(challengeForm(r.event_id));
        return card;
      }));
  } catch (e) { box.replaceChildren(el("p", "Evidence unavailable: " + e.message)); }
}

let mayControlMissions = false;     // this phone's own delegation; the body refuses the command otherwise

function missionItem(g) {
  const item = el("li", `${g.mission_id}: ${g.achieved ? "achieved" : g.closure}`), box = el("div"), row = el("div", null, "row");
  row.append(button("Evidence", () => showEvidence(g.mission_id, box)));
  if (!g.achieved && mayControlMissions) {
    const set = (state) => send("LIFECYCLE", { mission_id: g.mission_id, state, reason: "from the phone" });
    row.append(button("Pause", () => set("PAUSED")), button("Resume", () => set("ACTIVE")),
      button("End", () => { if (confirm(`End ${g.mission_id} for good? Its remaining authority is revoked.`)) set("ABANDONED"); }, "reject"));
  }
  item.append(row, box);
  return item;
}

function renderBriefing(b) {
  $("notes").replaceChildren(...b.notes.map((n) => {
    const card = el("article", null, "card"), row = el("div", null, "row");
    card.dataset.noteId = n.note_id;
    card.append(el("p", `${n.type}: ${n.text}`));
    if (n.note) card.append(el("p", n.note, "muted"));
    row.append(button("Revise", () => {
      $("saytype").value = n.type; $("saytext").value = n.text; $("saytext").dataset.revises = n.note_id; $("saytext").focus();
    }), button("Withdraw", () => send("FOUNDER_NOTE", { type: n.type, text: n.text, revises: n.note_id, withdrawn: true }), "reject"));
    card.append(row);
    return card;
  }));
  $("opportunities").replaceChildren(...(b.opportunities.length ? b.opportunities.map((o) => {
    const card = el("article", null, "card"), detail = el("details");
    card.append(el("h3", `${o.verdict} · ${o.mission_id}`),
      el("p", `Decided ${o.at}, revised ${o.revisions} time(s). A recommendation, not revenue.`, "muted"));
    card.append(el("p", `${o.disposition.replaceAll("_", " ")}: ${o.kept}`));
    detail.append(el("summary", "Figures"), ...Object.entries(o.decision).map(([k, v]) => el("p", `${k}: ${v}`)));
    card.append(detail, challengeForm(o.event_id));
    return card;
  }) : [el("p", "No commercial decision delivered yet.", "muted")]),
  ...b.ventures.map((v) => el("p", `${v.venture}: verified revenue ${v.verified_revenue} ${v.currency}`)));
  $("budgets").replaceChildren(...b.budgets.map((m) =>
    el("li", `${m.mission_id} (${m.status}): $${m.spent_usd} spent of $${m.budget_usd}; mandate ends ${m.mandate_ends}`)));
  const l = b.learning, p = b.progress;
  $("learning").replaceChildren(
    el("li", `Closures verified on your own device: ${p.verified_founder_device_closures}. Missions achieved: ${p.missions_achieved} of ${p.missions_registered}.`),
    el("li", `Your critiques: ${l.critiques_total}. Corrections carried to dependent results: ${l.corrections_propagated}.`),
    ...l.critiques.slice(0, 5).map((c) => el("li", `You said: ${c.text}` + (c.regression ? ` (test ${c.regression.state.toLowerCase()})` : ""))),
    el("li", `Lessons: ${b.scorecard.lessons.converted} of ${b.scorecard.lessons.experiences} became something reusable.`),
    ...Object.entries(b.scorecard.measures).map(([k, m]) => el("li", `${k.replaceAll("_", " ")}: ` +
      (m.value === null ? `not measured (${m.unmeasured_because})` : typeof m.value === "object" ? JSON.stringify(m.value) : m.value))),
    ...Object.entries(l.track_record).map(([k, r]) => el("li", `${k}: ${JSON.stringify(r)}`)));
}

// Founder alerts: the body's one alert policy (greg/remote.py alerts), read over the same signed read as status.
// The list is the record, so a phone that was closed sees every alert still standing when it opens. With the
// platform's permission, an alert this phone has not shown yet also raises a system notification, once.
const SHOWN = "greg-alerts-shown";

function alertsSection() {
  if ($("alerts")) return;
  const list = el("ul"); list.id = "alerts";
  const allow = el("button", "Show new alerts as notifications"); allow.id = "notify";
  allow.onclick = async () => {
    try { note("Notifications: " + await Notification.requestPermission()); } catch (e) { note("Notifications unavailable here: " + e.message); }
  };
  const status = el("p", "", "muted"); status.id = "alerts-status";
  const row = el("div", null, "row"); row.append(allow);
  $("note").after(el("h2", "Alerts"), status, list, row);
}

function shownIds() {
  try { return new Set(JSON.parse(localStorage.getItem(SHOWN) || "[]")); } catch (e) { return new Set(); }
}

function renderAlerts(list) {
  alertsSection();
  $("alerts").replaceChildren(...list.map((a) => {
    const item = el("li", null, "alert " + a.severity);
    item.dataset.alertId = a.alert_id;
    item.append(el("strong", `${a.severity.toUpperCase()} · ${a.title}`), el("p", a.detail), el("p", "What clears it: " + a.action, "muted"));
    return item;
  }));
  $("alerts-status").textContent = list.length ? `${list.length} alert(s) standing` : "No alerts.";
  document.title = list.length ? `GREG (${list.length})` : "GREG";
  const shown = shownIds();
  const canNotify = typeof Notification !== "undefined" && Notification.permission === "granted";
  if (canNotify) {
    for (const a of list) {
      if (shown.has(a.alert_id)) continue;
      try { new Notification("GREG: " + a.title, { body: a.detail, tag: a.alert_id }); shown.add(a.alert_id); } catch (e) { /* e.g. iOS outside a Home Screen app */ }
    }
  }
  const standing = new Set(list.map((a) => a.alert_id));   // a cleared alert is forgotten, so its cause raised again shows again
  try { localStorage.setItem(SHOWN, JSON.stringify([...shown].filter((id) => standing.has(id)))); } catch (e) { /* private mode */ }
}

async function refreshAlerts() {
  try {   // on its own, so an alert read that fails never hides the decisions below
    renderAlerts((await api("/api/alerts")).alerts);
  } catch (e) {
    if ($("alerts-status")) $("alerts-status").textContent = "Alerts unavailable: " + e.message;
  }
}

async function refresh() {
  await refreshAlerts();
  try {
    const status = (await api("/api/status")).data;
    const hb = status.background || {};
    mayControlMissions = (status.security.devices || []).some((d) => d.device_key_id === device.keyId && d.kinds.includes("LIFECYCLE"));
    $("state").textContent = `${hb.state || "unknown"} · boots ${status.boots} · chain ${status.security.chain_verified ? "verified" : "BROKEN"}`;
    $("goals").replaceChildren(...(status.missions || status.goals).map(missionItem));
    // Persistent Goal Gravity goals (founder-signed GOAL commands): read-only here; the missions act.
    $("gravity").replaceChildren(...(status.gravity?.goals || []).map((g) =>
      el("li", `${g.desired_state} — ${g.stop_label || g.status}` +
        (g.open_requests.length ? ` · ${g.open_requests.length} decision(s) above` : "") +
        ` · missions ${g.missions.join(", ")}`)));
    $("cognition").replaceChildren(...(status.cognition?.receipts || []).map((r) => {
      const item = el("li", `${r.problem_id}: ${r.answered ? "checked conditional result" : "needs evidence or review"}. ${r.next_step}`);
      const detail = el("details", "");
      detail.append(el("summary", "Evidence and limits"), el("pre", JSON.stringify(r.claims, null, 2)),
        el("p", `${r.elapsed_ms} ms. ${r.cost_limits}`));
      item.append(detail);
      return item;
    }));
    $("cognitive").replaceChildren(...(status.cognitive || []).map((r) => {
      const card = el("article", null, "card");
      card.append(el("h3", r.problem_id), el("p", `Method: ${r.method} · ${r.outcome_state}`),
        el("p", r.selection_rationale), el("p", JSON.stringify(r.output)),
        el("p", `Evidence: ${r.proof_class} · Receipt: ${r.receipt_id}`, "muted"),
        el("p", "Uncertainty: " + JSON.stringify(r.uncertainty)),
        el("p", `Time: ${r.latency} seconds · Cost: $${r.money_cost}`),
        el("p", "Next permitted step: " + ((r.missing_information || []).join("; ") || "Review the scoped result; effects still require existing authority.")));
      return card;
    }));
    renderDecisions((await api("/api/decisions")).data);
    const v = await api("/api/vepmc");
    $("vepmc").textContent = `VEPMC ${v.VEPMC}` + v.missions.map((m) => ` · ${m.mission_id} missing ${m.missing.join(", ") || "nothing"}`).join("");
    try { renderBriefing((await api("/api/briefing")).data); } catch (e) { note("Notes, budgets and learning are unavailable: " + e.message); }
    $("who").textContent = "Signed in as " + (await api("/api/commands")).principal;
  } catch (e) {
    $("state").textContent = "Not authorized yet: " + e.message;
  }
}

async function main() {
  bodyId = (await (await fetch("/api/hello")).json()).body_id;
  device = await loadKey();
  if (!device) { device = await newDeviceKey(); await saveKey(device); }
  $("pubkey").textContent = device.publicHex;
  $("enroll").textContent = `greg device enroll --pubkey ${device.publicHex} --label phone --kinds DECISION,CRITIQUE,LIFECYCLE,BODY_PAUSE,BODY_RESUME,BODY_STOP,FOUNDER_NOTE --key ~/.greg-founder.pem`;
  $("pause").onclick = () => send("BODY_PAUSE", {});
  $("resume").onclick = () => send("BODY_RESUME", {});
  $("stop").onclick = () => { if (confirm("Stop GREG? It stays stopped until someone at the body's computer runs greg start.")) stopGreg(); };
  $("refresh").onclick = refresh;
  $("say").onclick = async () => {
    const text = $("saytext").value.trim(), revises = $("saytext").dataset.revises;
    if (!text) { note("Write something first."); return; }
    const sent = await send("FOUNDER_NOTE", { type: $("saytype").value, text, ...(revises ? { revises } : {}) });
    if (!sent.error) { $("saytext").value = ""; $("saytext").dataset.revises = ""; }
  };
  alertsSection();
  document.body.dataset.ready = "true";
  await refresh();
  // Alerts arrive while the page is open; nothing depends on it staying open. Only the alerts are polled: a full
  // refresh would rebuild the decision cards and drop a reason the founder is typing.
  setInterval(refreshAlerts, 60000);
}

main().catch((e) => { note("Startup failed: " + e.message); });
