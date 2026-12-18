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
async function askQuestion(spoken) {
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
    if (spoken === true) speakAnswer(out.answer.map((s) => s.text).join(" "));
  } catch (e) {
    box.replaceChildren(el("p", "Not answered: " + e.message, "muted"));
  }
}

// Voice is a way to type and to listen, nothing more: a spoken question fills the question box and asks it (a
// signed read), and the answer is read aloud. Voice never sends a command. Speech stays on the phone: recognition
// runs only where the browser itself confirms on-device processing (SpeechRecognition.processLocally), never on a
// recognizer that may send audio to a speech service, and answers are read only in voices marked localService.
function speechLang() { return (document.documentElement && document.documentElement.lang) || "en"; }
function onDevice() { return { langs: [speechLang()], processLocally: true }; }

function voiceNote(text) { $("voice").textContent = "Voice: " + text; }

// Chrome may expose the recognizer only under its prefixed name; either name qualifies only with the on-device API.
function onDeviceRecognizer() {
  const R = globalThis.SpeechRecognition || globalThis.webkitSpeechRecognition;
  if (!R || !("processLocally" in R.prototype)) return null;   // available() is asked on a press; a throw leaves voice off
  return R;
}

// Loading the page never asks the browser whether on-device speech is available: on some Chromium builds that
// query (SpeechRecognition.available) takes the whole page down, and this page carries the stop control. The
// question is asked only when the founder presses Speak or Install, so a browser that fails it loses voice, not GREG.
function setupVoice() {
  const R = onDeviceRecognizer();
  $("install-speech").hidden = true;
  if (!R || typeof R.available !== "function") {
    $("speak").disabled = true;
    voiceNote("off. This browser cannot promise to keep speech on the phone, so it is never sent anywhere to be recognised.");
    return;
  }
  $("speak").disabled = false;
  voiceNote("press Speak; the phone is asked first whether it can recognise speech without sending it anywhere.");
}

// Asks the browser now; true only when on-device recognition is available for the page's language.
async function voiceAvailable(R) {
  let state;
  try { state = await R.available(onDevice()); } catch (e) { $("speak").disabled = true; voiceNote("off (" + e.message + ")."); return false; }
  if (state === "available") {
    $("speak").disabled = false;
    $("install-speech").hidden = true;
    voiceNote("on. Speech is recognised on this phone; GREG receives only the question's words, signed.");
    return true;
  }
  $("speak").disabled = true;
  if (state === "downloadable" || state === "downloading") {
    $("install-speech").hidden = false;
    voiceNote("off until this phone installs its on-device speech pack for " + speechLang() + ".");
  } else {
    voiceNote("off. On-device speech for " + speechLang() + " is " + state + " here.");
  }
  return false;
}

async function installSpeech() {
  const R = onDeviceRecognizer();
  if (!R || typeof R.install !== "function") return setupVoice();
  voiceNote("installing the on-device speech pack…");
  try { await R.install(onDevice()); } catch (e) { voiceNote("install failed (" + e.message + ")."); return; }
  await voiceAvailable(R);
}

async function speak() {
  const R = onDeviceRecognizer();
  if (!R || typeof R.available !== "function") return setupVoice();
  if (await voiceAvailable(R)) listen(R);
}

function listen(R) {
  const rec = new R();
  rec.lang = speechLang();
  rec.processLocally = true;
  if (rec.processLocally !== true) { voiceNote("off. This browser would not keep this recognition on the phone."); return; }
  rec.interimResults = false;
  rec.maxAlternatives = 1;
  rec.onresult = (e) => {
    const words = e.results[0][0].transcript;
    $("question").value = words;
    askQuestion(true);
  };
  rec.onerror = (e) => voiceNote("stopped (" + e.error + ").");
  voiceNote("listening on this phone…");
  rec.start();
}

function localVoice() {
  const synth = globalThis.speechSynthesis;
  if (!synth) return null;
  const base = speechLang().toLowerCase().split("-")[0];
  const local = synth.getVoices().filter((v) => v.localService === true && (v.lang || "").toLowerCase().split("-")[0] === base);
  return local.find((v) => v.default) || local[0] || null;
}

function speakAnswer(text) {
  const voice = localVoice();
  if (!voice) { voiceNote("the answer is on screen; this phone has no on-device voice to read it aloud."); return; }
  const say = new SpeechSynthesisUtterance(text);
  say.voice = voice;
  say.lang = voice.lang;
  globalThis.speechSynthesis.speak(say);
}

async function refresh() {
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
  $("ask").onclick = () => askQuestion(false);
  $("speak").onclick = speak;
  $("install-speech").onclick = installSpeech;
  setupVoice();   // synchronous: availability is asked only when the founder presses Speak
  document.body.dataset.ready = "true";
  await refresh();
}

main().catch((e) => { note("Startup failed: " + e.message); });
