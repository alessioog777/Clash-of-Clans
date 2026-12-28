// The page of the control panel. It draws the state it gets once a second and sends clicks;
// what they mean is decided by the panel (app_state.py, app_orders.py).
import { $, button, show, symbol, text } from "./dom.js";
import { drawCards, drawOverview } from "./overview.js";
import { asksClan, drawAbout, drawActivity, drawStats } from "./stats.js";
import { drawWar } from "./war.js";

const LOOK_MS = 1000;
// The panel is gone, and with it the use of this window: so many looks in a row failed, over
// so long. One alone says nothing, the PC may have slept in the middle of it.
const FAILED_LOOKS = 3;
const CLOSE_MS = 25000;
const UPDATE_MS = 600000;  // an update may load a lot before the panel is back
const HINT_MS = 6000;
// A window smaller than this shows the compact view by itself.
const SMALL = [560, 470];
const COMPACT = [460, 640];

const number = new URLSearchParams(location.search).get("w") || "0";
const headers = { "X-Cocbot-Window": number };

let state = null;
let view = null;           // what the user has chosen to see
let session = "";
let updating = false;
let sending = false;
let failures = 0;
let failedSince = 0;
let timer = 0;
let doing = "";            // an order that takes a while
let hint = "";             // the answer to a click that sends no order
let hintTimer = 0;
let trouble = "";          // the problem the user has been told about

// -- talking to the panel ------------------------------------------------------------------
async function look() {
  clearTimeout(timer);
  try {
    const answer = await fetch("api/state", { headers, signal: AbortSignal.timeout(8000) });
    if (!answer.ok) throw new Error(String(answer.status));
    take(await answer.json());
  } catch {
    lost();
  }
  clearTimeout(timer);
  timer = setTimeout(look, LOOK_MS);
}

const post = (order) => fetch("api/order", {
  method: "POST",
  headers: { ...headers, "Content-Type": "application/json" },
  body: JSON.stringify(order),
});

async function send(order) {
  if (sending) return;
  sending = true;
  hint = "";
  document.body.classList.add("sending");
  const slow = setTimeout(() => {
    doing = order.do === "hard_stop" ? "Ending the bot. This can take a moment ..."
      : "One moment ...";
    document.body.classList.add("slow");
    draw();
  }, 300);
  try {
    const answer = await post(order);
    if (answer.ok) take(await answer.json());
  } catch {
    // The next look says whether the panel is still there.
  }
  clearTimeout(slow);
  sending = false;
  doing = "";
  document.body.classList.remove("sending", "slow");
  if (!updating) draw();
}

function take(next) {
  failures = 0;
  if (next.close) {
    finish("Cocbot is already open", "This window is not needed any more.");
    return;
  }
  if (session && next.session !== session) {
    location.reload();
    return;
  }
  session = next.session;
  updating = next.updating;
  state = next;
  view ??= next.view;
  if (updating) {
    cover("Loading the new version", "This window comes back by itself in a moment.");
    return;
  }
  show("cover", false);
  draw();
  document.body.dataset.ready = "yes";
}

function lost() {
  if (!failures) failedSince = Date.now();
  failures += 1;
  const silent = Date.now() - failedSince;
  if (failures >= FAILED_LOOKS && silent > (updating ? UPDATE_MS : CLOSE_MS)) {
    finish("Cocbot was closed", "Just start it again.");
  } else if (!updating && failures > 1) {
    cover("One moment", "Looking for the connection to the bot.");
  }
}

function closeDialogs() {
  for (const each of document.querySelectorAll("dialog[open]")) each.close();
}

function cover(title, content) {
  closeDialogs();
  text("cover-title", title);
  text("cover-text", content);
  show("cover", true);
}

function finish(title, content) {
  cover(title, `${content} You can close this window.`);
  window.close();
}

// -- questions -----------------------------------------------------------------------------
let onYes = null;
let onOther = null;

// `other`: a second way to say yes, as [label, order].
function ask(title, content, yes, no, order, other) {
  text("ask-title", title);
  text("ask-text", content);
  text("ask-yes", yes);
  text("ask-no", no);
  text("ask-other", other?.[0] ?? "");
  show("ask-other", Boolean(other));
  onYes = order;
  onOther = other?.[1];
  $("dialog").showModal();
  $("ask-no").focus();
}

$("ask-no").addEventListener("click", () => $("dialog").close());
function answer(order) {
  $("dialog").close();
  if (order) send(order);
}
$("ask-yes").addEventListener("click", () => answer(onYes));
$("ask-other").addEventListener("click", () => answer(onOther));
$("dialog").addEventListener("close", () => { onYes = onOther = null; });

function askHardStop() {
  ask("End the bot right now?",
    "It has not responded for a long time. A battle or an open window in the game stays as it is."
    + (state.mode === "ranked" ? " A ranked battle counts, also when nobody plays it." : ""),
    "End it now", "Keep waiting", { do: "hard_stop" });
}

function askStop() {
  ask("Stop the bot?",
    "It finishes what it is doing and then stops. During a battle this can take a few minutes.",
    "Stop", "Keep running", { do: "stop" });
}

const SWITCH = {
  care: ["Switch to Village Care?", "Then it looks after your village and stops attacking."],
  farm: ["Switch to Home Farm?", "Then it attacks from your home village, one after another."],
  walls: ["Switch to Wall Farm?", "Then it attacks from your home village and spends the loot on walls only."],
  night: ["Switch to Night Farm?", "Then it battles at the Builder Base, one after another."],
  both: ["Switch to Home + Night Farm?", "Then it farms at home and takes the boat in the breaks."],
  single: ["Switch to Single Attack?", "Then it makes one attack at home and stops."],
  night_single: ["Switch to Night Attack?", "Then it makes one battle at the Builder Base and stops."],
};

const READS = "The bot finishes up and stops. Then it reads all enemies, which takes about a "
  + "minute.";

function say(words) {
  clearTimeout(hintTimer);
  hint = words;
  hintTimer = setTimeout(() => { hint = ""; draw(); }, HINT_MS);
  draw();
}

function choose(mode) {
  const card = state.cards.find((each) => each.mode === mode);
  if (card.locked) {
    say(card.locked);
    return;
  }
  const order = { do: "mode", mode };
  if (card.active && !card.ask) {
    if (state.controls.toggle === "resume") send({ do: "resume" });
  } else if (card.question) {
    ask(card.question.title, card.question.text, "All that are left", "Cancel",
      { ...order, count: "all" }, ["Only one", { ...order, count: "one" }]);
  } else if (!card.ask) {
    send(order);
  } else if (mode === "war") {
    ask("Switch to Clan War?",
      `${READS} ${state.drops}`.trim(), "Switch", "Cancel", order);
  } else {
    const [question, then] = SWITCH[mode];
    const drops = card.next ? "" : state.drops;
    ask(question, `The bot finishes what it is doing first. ${then} ${drops}`.trim(),
      "Switch", "Cancel", order);
  }
}

function pick(base) {
  const who = base.name ? `No. ${base.number}, ${base.name}` : `No. ${base.number}`;
  const attacks = state.war.attack === "on";
  ask(attacks ? `Attack ${who}?` : `Look at ${who}?`,
    attacks ? "The bot finds exactly this village and attacks it with one real war attack, only "
      + "with full troops, spells and heroes. The clan castle is not checked and may be empty. "
      + "It cannot be taken back."
      : "The bot finds exactly this village in the game and opens it. Nothing is attacked.",
    attacks ? "Yes, attack it" : "Yes, this village", "No, another one",
    { do: "war_pick", number: base.number, list_id: state.war.list_id });
}

// -- how the user likes it -----------------------------------------------------------------
function prefer(name, value) {
  view[name] = value;
  post({ do: "view", name, value }).catch(() => {});
  draw();
}

const small = () => window.innerWidth < SMALL[0] || window.innerHeight < SMALL[1];

let before = [1100, 760];  // the size to go back to

function setCompact(on) {
  if (on && !view.compact) before = [window.outerWidth, window.outerHeight];
  prefer("compact", on);
  // Bigger or smaller together with the view, where the browser allows it.
  window.resizeTo(...(on ? COMPACT : before));
}

let audio = null;

function chime() {
  audio ??= new AudioContext();
  audio.resume().catch(() => {});
  [660, 880].forEach((pitch, index) => {
    const from = audio.currentTime + index * 0.16;
    const tone = audio.createOscillator();
    const volume = audio.createGain();
    tone.frequency.value = pitch;
    volume.gain.setValueAtTime(0.0001, from);
    volume.gain.exponentialRampToValueAtTime(0.16, from + 0.02);
    volume.gain.exponentialRampToValueAtTime(0.0001, from + 0.4);
    tone.connect(volume).connect(audio.destination);
    tone.start(from);
    tone.stop(from + 0.45);
  });
}

function setSound(on) {
  if (on) chime();
  prefer("sound", on);
}

// The taskbar shows the title, also when the window is behind the game.
function notice() {
  const now = state.problem ? state.problem.title : "";
  if (now === trouble) return;
  trouble = now;
  document.title = now ? `Cocbot: ${now}` : "Cocbot";
  if (now && view.sound) chime();
}

// -- drawing -------------------------------------------------------------------------------
function drawBanner(prefix) {
  const { problem } = state;
  show(`${prefix}banner`, Boolean(problem));
  show(`${prefix}hard-stop`, state.controls.hard_stop);
  button(`${prefix}fix`, problem?.fix, Boolean(problem?.fix));
  if (!problem) return;
  $(`${prefix}banner`).classList.toggle("error", problem.level === "error");
  text(`${prefix}banner-title`, problem.title);
  text(`${prefix}banner-text`, problem.text);
}

function chip() {
  const name = state.mode_title || "The bot";
  const words = {
    stopped: state.last || "Stopped", starting: "Starting", running: `${name} is running`,
    paused: `${name} is paused`, foreign: "Busy",
  };
  let line = words[state.status];
  if (state.running_for) {
    line = state.status === "paused" ? `${line}, started ${state.running_for} ago`
      : `${name} for ${state.running_for}`;
  }
  return state.dry_run ? `${line}, trial run only` : line;
}

function drawHero() {
  const { controls } = state;
  text("chip-text", chip());
  text("title", state.title);
  const said = doing || hint || state.message;
  text("sub", said || state.sub);
  $("sub").classList.toggle("said", Boolean(said));
  show("sub", Boolean(said || state.sub));
  show("working", Boolean(doing));
  text("pending", state.pending);
  show("pending", Boolean(state.pending));
  const stopped = state.status === "stopped";
  button("go-on", `Carry on with ${controls.go_on}`, Boolean(controls.go_on) && stopped);
  button("toggle", controls.toggle_label, Boolean(controls.toggle),
    controls.toggle === "pause" ? "pause" : "play");
  $("toggle").classList.toggle("primary", controls.toggle === "resume");
  button("stop", controls.stop_label, controls.stop);
}

function drawHome(tab) {
  drawHero();
  drawBanner("");
  for (const node of document.querySelectorAll(".view")) {
    node.hidden = node.dataset.view !== tab;
  }
  if (tab === "overview") {
    drawCards(state, choose);
    drawOverview(state);
  } else if (tab === "stats") {
    drawStats(state, view);
  } else if (tab === "activity") {
    drawActivity(state, view);
  } else {
    drawAbout(state, view);
  }
}

function drawFrame(tab, compact) {
  const { classList, dataset } = document.body;
  classList.toggle("in-war", Boolean(state.war));
  classList.toggle("compact", compact);
  classList.toggle("trouble", Boolean(state.problem));
  dataset.status = state.status;
  for (const node of document.querySelectorAll(".rail .tab")) {
    if (node.dataset.tab === tab) node.setAttribute("aria-current", "page");
    else node.removeAttribute("aria-current");
  }
  show("update-mark", state.about.state === "found");
  show("expand", compact && view.compact);
  symbol($("tool-sound"), view.sound ? "sound" : "mute");
  $("tool-sound").setAttribute("aria-pressed", String(view.sound));
  text("footer", state.footer);
}

function draw() {
  if (!state || !view) return;
  const inWar = Boolean(state.war);
  const compact = view.compact || small();
  const tab = compact ? "overview" : view.tab;
  const turned = $("war").hidden === inWar;
  show("home", !inWar);
  show("war", inWar);
  drawFrame(tab, compact);
  notice();
  if (turned) closeDialogs();
  if (inWar) {
    drawBanner("war-");
    drawWar(state.war, doing, pick);
  } else {
    drawHome(tab);
  }
  if (turned) {
    window.scrollTo(0, 0);
    if (inWar) $("war-back").focus({ focusVisible: false });
  }
}

// -- clicks and keys -----------------------------------------------------------------------
function open(tab) {
  if (view.tab !== tab) window.scrollTo(0, 0);
  prefer("tab", tab);
}

function toggle() {
  if (state.controls.toggle) send({ do: state.controls.toggle });
}

const click = (id, act) => $(id).addEventListener("click", () => { if (state) act(); });
click("toggle", toggle);
click("stop", askStop);
click("go-on", () => send({ do: "go_on" }));
click("hard-stop", askHardStop);
click("war-hard-stop", askHardStop);
click("fix", () => send({ do: "fix_screen" }));
click("war-fix", () => send({ do: "fix_screen" }));
click("war-back", () => send({ do: "war_back" }));
click("war-reload", () => {
  if (!state.war?.ask_reload) {
    send({ do: "war_reload" });
    return;
  }
  ask("Stop the bot and read again?", `${READS} ${state.drops}`.trim(), "Read again", "Cancel",
    { do: "war_reload", asked: true });
});
click("friend-close", () => send({ do: "war_plan_close" }));
$("friend-number").addEventListener("input", () => { $("friend-hall").value = ""; });
click("war-go-on", () => send({ do: "go_on" }));
$("friend").addEventListener("submit", (event) => {
  event.preventDefault();
  if (!state?.war) return;
  const [number, enemy] = ["friend-number", "friend-enemy"].map((id) => Number($(id).value));
  const hall = Number($("friend-hall").value) || null;
  const early = state.war.too_early
    ? "It is Preparation Day: the bot may not get to the profile before Battle Day." : "";
  ask(`Make a plan for our no. ${number} against enemy no. ${enemy}?`,
    ["The bot has to stop for it. It looks at both in the game and goes back to the village.",
      "Nothing is attacked.", early, state.drops].filter(Boolean).join(" "),
    "Make the plan", "Cancel", { do: "war_friend", number, enemy, hall });
});
click("friend-last", () => {
  if ($("friend-number").reportValidity()) {
    send({ do: "war_friend", number: Number($("friend-number").value) });
  }
});
click("tool-help", () => $("help").showModal());
click("help-close", () => $("help").close());
click("expand", () => setCompact(false));
click("tool-compact", () => setCompact(true));
click("option-compact", () => setCompact(!view.compact));
click("tool-sound", () => setSound(!view.sound));
click("option-sound", () => setSound(!view.sound));
click("report", () => send({ do: "report" }));
click("option-castle", () => prefer("castle", !asksClan(state, view)));
for (const node of document.querySelectorAll("[data-tab]")) {
  node.addEventListener("click", () => open(node.dataset.tab));
}
for (const name of ["range", "metric", "filter"]) {
  $(name).addEventListener("click", (event) => {
    const { value } = event.target.closest("button")?.dataset ?? {};
    if (value) prefer(name, value);
  });
}

const KEYS = {
  p: toggle,
  s: () => { if (state.controls.stop) askStop(); },
  o: () => open("overview"),
  t: () => open("stats"),
  l: () => open("activity"),
  a: () => open("about"),
  c: () => setCompact(!view.compact),
  m: () => setSound(!view.sound),
};

document.addEventListener("keydown", (event) => {
  const other = event.repeat || event.ctrlKey || event.altKey || event.metaKey;
  if (other || !state || !view || !$("cover").hidden) return;
  if (document.querySelector("dialog[open]")) return;
  if (event.key === "?") {
    event.preventDefault();
    $("help").showModal();
  } else if (state.war) {
    if (event.key === "Escape") send({ do: state.war.plan.length ? "war_plan_close" : "war_back" });
  } else {
    const card = state.cards.find((each) => each.key === event.key);
    if (card) choose(card.mode);
    else KEYS[event.key.toLowerCase()]?.();
  }
});
document.addEventListener("visibilitychange", () => { if (!document.hidden) look(); });
window.addEventListener("resize", draw);
window.addEventListener("pagehide", () => {
  fetch("api/bye", { method: "POST", headers, keepalive: true }).catch(() => {});
});

look();
