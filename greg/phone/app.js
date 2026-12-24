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

// A question is a signed read: the words are in the signed path, and the answer cites the records it rests on.
async function askQuestion() {
  const text = $("question").value.trim();
  if (!text) return;
  const box = $("answer");
  try {
    const out = (await api("/api/question/" + encodeURIComponent(text))).data;
    const card = el("article", null, "card");
    for (const s of out.answer) {
      card.append(el("p", s.text));
      if (s.evidence.length) card.append(el("p", "records: " + s.evidence.join(", "), "muted"));
    }
    if (!out.known) card.append(el("p", "Evidence that would answer it: " + out.evidence_needed, "muted"));
    for (const q of out.you_can_ask || []) card.append(el("p", "• " + q, "muted"));
    box.replaceChildren(card);
  } catch (e) {
    box.replaceChildren(el("p", "Not answered: " + e.message, "muted"));
  }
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
    $("state").textContent = `${hb.state || "unknown"} · boots ${status.boots} · chain ${status.security.chain_verified ? "verified" : "BROKEN"}`;
    $("goals").replaceChildren(...(status.missions || status.goals).map((g) => el("li", `${g.mission_id}: ${g.achieved ? "achieved" : g.closure}`)));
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
  $("enroll").textContent = `greg device enroll --pubkey ${device.publicHex} --label phone --key ~/.greg-founder.pem`;
  $("pause").onclick = () => send("BODY_PAUSE", {});
  $("resume").onclick = () => send("BODY_RESUME", {});
  $("stop").onclick = () => { if (confirm("Stop GREG? It stays stopped until someone at the body's computer runs greg start.")) send("BODY_STOP", {}); };
  $("refresh").onclick = refresh;
  $("ask").onclick = askQuestion;
  alertsSection();
  document.body.dataset.ready = "true";
  await refresh();
  // Alerts arrive while the page is open; nothing depends on it staying open. Only the alerts are polled: a full
  // refresh would rebuild the decision cards and drop a reason the founder is typing.
  setInterval(refreshAlerts, 60000);
}

main().catch((e) => { note("Startup failed: " + e.message); });
