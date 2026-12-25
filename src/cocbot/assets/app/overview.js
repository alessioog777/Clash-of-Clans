// The first page: the modes, the storages, today and the latest events.
import { $, icon, lines, list, make, plural, show, text } from "./dom.js";

const cards = {};
const LATEST = 12;

export function drawCards(state, choose) {
  for (const card of state.cards) {
    let node = cards[card.mode];
    if (!node) {
      node = make("button", `card ${card.mode}`);
      node.type = "button";
      const mark = make("span", "mark");
      mark.append(icon(card.mode));
      node.append(mark, make("strong", "", card.title), make("span", "what"), make("span", "tag"));
      node.title = `${card.title} (${card.key})`;
      node.addEventListener("click", () => choose(card.mode));
      cards[card.mode] = node;
      $("cards").append(node);
    }
    let tag = "";
    if (card.active) tag = { paused: "Paused", starting: "Starting" }[state.status] || "Running";
    if (card.next) tag = "Up next";
    const free = state.status === "stopped" && !card.locked;
    if (free) tag = card.mode === "war" ? "Open" : "Start";
    const what = card.own ? card.locked : card.text;
    const [, , whatNode, tagNode] = node.children;
    if (whatNode.textContent !== what) whatNode.textContent = what;
    if (tagNode.textContent !== tag) tagNode.replaceChildren(...(free ? [icon("play")] : []), tag);
    node.classList.toggle("free", free);
    node.classList.toggle("active", card.active);
    node.classList.toggle("next", card.next);
    node.setAttribute("aria-pressed", String(card.active));
    node.setAttribute("aria-disabled", String(Boolean(card.locked)));
  }
}

const stores = {};

function store(row) {
  const node = make("div", `store ${row.key}`);
  const line = make("p");
  line.append(icon(row.key === "gold" ? "gold" : "elixir"), make("span", "name", row.name),
    make("b"), make("span", "max"));
  const level = make("span", "level");
  level.append(make("span"));
  node.append(line, level);
  return node;
}

// The bars stay the same elements, so they glide to a new value.
function drawStores(rows) {
  const box = $("stores");
  if (!rows.length) {
    if (!box.querySelector(".empty")) {
      box.append(make("p", "empty", "The bot reads them as soon as it runs."));
    }
    return;
  }
  box.querySelector(".empty")?.remove();
  for (const row of rows) {
    if (!stores[row.key]) {
      stores[row.key] = store(row);
      box.append(stores[row.key]);
    }
    const node = stores[row.key];
    const [line, level] = node.children;
    const known = row.share !== null;
    line.children[2].textContent = row.value;
    line.children[3].textContent = row.max ? `of ${row.max}` : "";
    level.hidden = !known;
    level.firstChild.style.width = `${row.share ?? 0}%`;
    node.classList.toggle("full", known && row.share >= 98);
  }
}

function drawToday(today) {
  const figures = [[String(today.attacks), plural(today.attacks, "attack", "attacks")]];
  if (today.average !== null) figures.push([today.average, "stars each"]);
  if (today.percent !== null) figures.push([`${today.percent}%`, "destroyed"]);
  return figures.map(([value, name]) => {
    const node = make("p", "figure");
    node.append(make("b", "", value), make("span", "", name));
    return node;
  });
}

function drawLoot([rows, run]) {
  return rows.map((row) => {
    const node = make("tr", row.key);
    const head = make("th", "", row.name);
    head.scope = "row";
    node.append(head, make("td", "", row.value), make("td", "", run ? run[row.key] : ""));
    return node;
  });
}

export function drawOverview(state) {
  drawStores(state.storages);
  text("stores-at", state.storages.length ? state.storages_at : "");
  text("gems", state.gems);
  show("gems-line", Boolean(state.gems));
  const { builders } = state;
  show("builders-line", Boolean(builders));
  if (builders) {
    const { free, total } = builders;
    let words = free ? `${free} ${plural(free, "builder", "builders")} free` : "All builders busy";
    if (total && free) words = `${free} of ${total} builders free`;
    text("builders", words);
    text("builders-at", state.builders_at);
    list("huts", builders, () => Array.from({ length: total },
      (_, index) => make("i", index < free ? "free" : "")));
  }
  const { today } = state.stats;
  list("today", today, drawToday);
  show("loot-table", today.loot.length > 0);
  list("loot", [today.loot, state.run], drawLoot);
  list("latest", state.activity.slice(0, LATEST),
    (rows) => lines(rows, "Nothing has happened yet."));
}
