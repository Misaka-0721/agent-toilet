import { renderEffects } from "./effects.js";
import { strings } from "./strings.js";

const el = (id) => document.getElementById(id);
const language = el("language");
const stage = el("stall-stage");
const receipt = el("receipt");
const providers = {
  openai: "OpenAI", anthropic: "Claude", google: "Gemini", meta: "Meta",
  mistral: "Mistral", deepseek: "DeepSeek", xai: "Grok",
};

function matchLocale(tag) {
  const base = tag.toLowerCase().split("-")[0];
  return base === "zh" ? "zh-CN" : (Object.hasOwn(strings, base) ? base : null);
}

let locale = new URLSearchParams(location.search).get("lang");
if (!Object.hasOwn(strings, locale)) {
  locale = (navigator.languages || [navigator.language]).map(matchLocale).find(Boolean) || "en";
}
let snapshot = null;
let feedStatus = "connecting";
let lastDepartureId; // The first live snapshot establishes this viewer’s starting point.
let latestReceipt = null;
let receiptPending = false;
let exitPose = null;
let exitTimer;
let lastEvent = null;
const renderedLists = new WeakMap();

const t = (key) => strings[locale][key] ?? strings.en[key] ?? key;
const providerLabel = (key) => providers[key] || t("unknown");
function write(id, value) {
  if (el(id).textContent !== value) el(id).textContent = value;
}

function clock(seconds) {
  if (seconds == null) return "—";
  const n = Math.abs(seconds);
  return (seconds < 0 ? "−" : "") + String(Math.floor(n / 60)).padStart(2, "0") +
    ":" + String(n % 60).padStart(2, "0");
}

function incidentKey({ code, action }) {
  switch (code) {
    case "pants_while_seated": return action === "take_off_pants" ? "pants_seated_off" : "pants_seated_up";
    case "pants_unchanged": return action === "take_off_pants" ? "pants_unchanged_down" : "pants_unchanged_up";
    case "posture_unchanged": return action === "sit_down" ? "already_seated" : "already_standing";
    case "standing_attempt": return action === "push" ? "standing_push" : "standing_shit";
    default: return code;
  }
}

function renderOperations(list, rows) {
  const signature = locale + JSON.stringify(rows);
  if (renderedLists.get(list) === signature) return;
  renderedLists.set(list, signature);
  const items = document.createDocumentFragment();
  for (const row of rows) {
    const item = document.createElement("li");
    if (row.level === "ok") {
      item.className = "routine";
      const label = document.createElement("span");
      let key = "op_" + row.action;
      if (row.action === "get_progress") {
        if (row.code === "needs_push") key = "op_progress_paused";
        if (row.code === "complete") key = "op_progress_complete";
      }
      if (row.action === "effect" || row.action === "press_red_button") {
        key = "fx_" + row.code;
        item.classList.add("special");
      }
      label.textContent = t(key).replace("{provider}", providerLabel(row.provider));
      const time = document.createElement("time");
      time.textContent = clock(row.seconds);
      item.append(label, time);
      items.append(item);
      continue;
    }
    const meta = document.createElement("div");
    meta.className = "incident-meta";
    const marker = document.createElement("i");
    marker.className = "marker " + row.level;
    marker.setAttribute("aria-hidden", "true");
    const timestamp = document.createElement("time");
    timestamp.textContent = clock(row.seconds);
    meta.append(marker, document.createTextNode(t(row.level)), timestamp);
    const message = document.createElement("p");
    message.className = "incident-text";
    message.textContent = t("fault_" + incidentKey(row));
    item.append(meta, message);
    items.append(item);
  }
  const following = list.scrollHeight - list.clientHeight - list.scrollTop < 3;
  list.replaceChildren(items);
  if (following) list.scrollTop = list.scrollHeight;
}

function renderGraffiti(slots) {
  const list = el("graffiti-list");
  list.closest("section").hidden = !slots;
  const signature = locale + JSON.stringify(slots);
  if (renderedLists.get(list) === signature) return;
  renderedLists.set(list, signature);
  list.replaceChildren(...(slots || []).map(({ slot, text }) => {
    const row = document.createElement("li");
    const number = document.createElement("span");
    number.textContent = String(slot).padStart(2, "0");
    const note = document.createElement("bdi");
    note.textContent = text || t("blankSlot");
    row.classList.toggle("blank", !text);
    row.append(number, note);
    return row;
  }));
}

function renderReceipt(departure) {
  write("receipt-reason", t(departure.reason));
  el("receipt-prank").hidden = !departure.prank_left;
  write("receipt-provider", providerLabel(departure.agent.provider));
  write("receipt-time", clock(departure.seconds));
  write("receipt-bowl", t(departure.unflushed ? "unflushed" : "clean"));
  write("receipt-count", String(departure.history.length));
  renderOperations(el("receipt-list"), departure.history);
  el("receipt-empty").hidden = departure.history.length > 0;
}

const actionCaptions = {
  wash_hands: "washedState", flush: "flushedState", wipe: "wipedState", push: "pushed",
  take_off_pants: "undressed", pull_up_pants: "dressed", thinking: "thinking",
};

function render() {
  const s = snapshot;
  const event = s?.event;
  const agent = s?.agent;
  const outside = !agent && event && ["vacant", "outside", "thinking", "read_graffiti", "thought_requested"].includes(event.code);
  const leaving = !agent && !outside && exitPose;
  const figure = agent || (leaving ? exitPose.agent : null);
  const provider = figure?.provider || (outside ? event.provider : "unknown");
  const pose = figure?.posture || (outside ? "outside" : "vacant");
  const known = Object.hasOwn(providers, provider);
  stage.dataset.state = pose;
  stage.dataset.door = s?.door || "open";
  stage.dataset.wipes = s?.wipes_left ?? 0;
  stage.dataset.spares = s?.spare_rolls ?? 0;
  stage.dataset.reversed = Boolean(s?.reversed_roll);
  stage.dataset.pressed = Boolean(s?.button_pressed);
  renderEffects(stage, s?.effects || [], providers, t, providerLabel);
  el("fixtures").hidden = !s;
  if (s) {
    write("door", t("door_" + s.door));
    write("paper", t("paper") + " " + s.wipes_left + "/3");
    el("paper").dataset.low = s.wipes_left <= 1;
    write("spares", t("spares") + " " + s.spare_rolls);
  }
  stage.dataset.hasThought = String(Boolean(s?.thought));
  stage.style.setProperty("--poop-scale", String(0.35 + 0.65 * (s?.bowl_progress ?? 0) / 100));
  stage.dataset.unflushed = String(Boolean(s?.unflushed));
  write("stage-thought", s?.thought || "");
  renderGraffiti(s?.graffiti);
  stage.dataset.pants = figure?.pants || "up";
  stage.dataset.phase = figure?.phase || "idle";
  stage.dataset.known = String(known);
  stage.dataset.exit = leaving ? exitPose.reason : "";
  if (known) el("agent-logo").setAttribute("href", "/static/logos/" + provider + ".svg");
  else el("agent-logo").removeAttribute("href");
  if ((event?.id ?? null) !== lastEvent) {
    lastEvent = event?.id ?? null;
    const enacted = event && (event.level === "ok" ||
      ["dressed_unwiped", "soiled_pants", "splash", "stood_busy", "standing_attempt"].includes(event.code));
    const action = enacted ? event.action : "";
    if (action === "wash_hands" && stage.dataset.action === action) {
      // Restart the scrub on a second wash without replaying it on every snapshot.
      stage.dataset.action = "";
      stage.getBoundingClientRect();
    }
    stage.dataset.action = action;
  }
  const mode = s ? (s.occupied ? "occupied" : "vacant") : "offline";
  el("occupancy").dataset.mode = mode;
  write("occupancy", t(mode));
  write("feed-status", t(feedStatus));
  document.body.classList.toggle("is-live", feedStatus === "live");

  let activity = "waiting";
  if (!s) activity = feedStatus === "connecting" ? "connecting" : "reconnectHint";
  else if (leaving) activity = exitPose.reason === "left" ? "departed" : "ejected";
  else if (outside) activity = event.code === "thinking" ? "thinking" : "outsideState";
  else if (agent) {
    activity = agent.phase === "idle" ? agent.posture : agent.phase;
    if (agent.phase !== "needs_push" && event?.level === "ok" && actionCaptions[event.code]) {
      activity = actionCaptions[event.code];
    }
    if (event?.code === "soiled_pants") activity = "soiledState";
  }
  write("activity", t(activity));
  const detail = [];
  if (figure || outside) detail.push(providerLabel(provider));
  if (agent) {
    if (activity !== agent.posture) detail.push(t(agent.posture));
    detail.push(t(agent.soiled ? "soiledState" : agent.pants === "up" ? "dressed" : "undressed"));
  }
  write("agent-detail", [...new Set(detail)].join(" · "));
  el("thought-box").hidden = !s?.thought;
  write("thought", s?.thought || "");
  el("progress-box").hidden = !agent || agent.phase === "idle";
  if (agent) {
    el("progress").value = agent.progress;
    write("percentage", agent.progress + "%");
  }
  write("bowl", s ? t(s.unflushed ? "unflushed" : "clean") : "—");
  write("idle", clock(s?.idle_remaining ?? s?.idle_limit));
  write("limit", clock(s?.visit_remaining ?? s?.visit_limit));
  const rows = s?.history || [];
  write("count", String(rows.length).padStart(2, "0"));
  el("empty").hidden = rows.length > 0;
  renderOperations(el("log-list"), rows);
  if (latestReceipt) renderReceipt(latestReceipt);
}

function showPendingReceipt() {
  if (!receiptPending) return;
  receiptPending = false;
  if (!receipt.open) receipt.show();
}

function acceptSnapshot(next) {
  snapshot = next;
  const departure = next?.departure;
  if (next && lastDepartureId === undefined) {
    lastDepartureId = departure?.id ?? null;
  }
  if (departure && departure.id !== lastDepartureId) {
    lastDepartureId = departure.id;
    latestReceipt = departure;
    receiptPending = false;
    clearTimeout(exitTimer);
    exitPose = next.event?.action === "leave_toilet" ? departure : null;
    if (exitPose) {
      exitTimer = setTimeout(() => {
        exitPose = null;
        render();
        receiptPending = true;
        showPendingReceipt();
      }, matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 760);
    } else {
      receiptPending = true;
    }
  }
  render();
  showPendingReceipt();
}

function translate() {
  document.documentElement.lang = locale;
  document.title = t("title");
  language.value = locale;
  document.querySelectorAll("[data-t]").forEach((node) => { node.textContent = t(node.dataset.t); });
  document.querySelectorAll("[data-dismiss]").forEach((node) => { node.setAttribute("aria-label", t("close")); });
  document.querySelectorAll("[data-guide]").forEach(link => {
    const url = new URL(link.href);
    url.searchParams.set("lang", locale);
    link.href = url;
  });
  render();
}

language.addEventListener("change", () => {
  locale = language.value;
  const url = new URL(location.href);
  url.searchParams.set("lang", locale);
  history.replaceState(null, "", url);
  translate();
});
document.querySelectorAll("[data-dismiss]").forEach((button) =>
  button.addEventListener("click", () => button.closest("dialog").close()));

translate();
const feed = new EventSource("/api/events");
feed.onmessage = (message) => {
  feedStatus = "live";
  acceptSnapshot(JSON.parse(message.data));
};
feed.onerror = () => {
  feedStatus = "reconnecting";
  acceptSnapshot(null);
};
