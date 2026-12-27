// The numbers of today and of the last seven days, the activity log, and the page "About".
import { drawChart } from "./chart.js";
import { $, icon, lines, list, loot, make, plural, show, stars, text } from "./dom.js";

function tile(name, value, unit, more) {
  const node = make("article", "panel tile");
  const line = make("p", "value");
  line.append(make("b", "", value));
  if (unit) line.append(make("span", "", unit));
  node.append(make("h2", "", name), line, more);
  return node;
}

function meter(share) {
  const node = make("span", "level");
  const fill = make("span");
  fill.style.width = `${share}%`;
  node.append(fill);
  return node;
}

function cell(tag, scope, content) {
  const node = make(tag, "", content);
  if (scope) node.scope = scope;
  return node;
}

function lootTile(sum) {
  const node = make("article", "panel tile wide");
  const table = make("table");
  const timed = sum.per_hour.length > 0;
  const head = make("tr");
  for (const word of ["Loot", "Total", ...(timed ? ["Per hour"] : [])]) {
    head.append(cell("th", "col", word));
  }
  table.append(head);
  for (const row of sum.loot) {
    const line = make("tr");
    const name = cell("th", "row");
    name.append(...loot([{ ...row, value: row.name }]));
    line.append(name, cell("td", "", row.value));
    const hour = sum.per_hour.find((each) => each.key === row.key);
    if (timed) line.append(cell("td", "", hour ? hour.value : ""));
    table.append(line);
  }
  node.append(table);
  return node;
}

function drawTiles(sum) {
  if (!sum.attacks) {
    const empty = make("article", "panel tile none");
    const more = sum.night
      ? `${sum.night} ${plural(sum.night, "battle", "battles")} at the Builder Base so far.`
      : "Start Home Farm and the numbers show up here.";
    empty.append(icon("farm"), make("h2", "", "No attacks yet"), make("p", "", more));
    return [empty];
  }
  const all = sum.night ? `and ${sum.night} at the Builder Base` : `${sum.stars} stars in total`;
  const tiles = [tile("Attacks", String(sum.attacks), "", make("p", "more", all))];
  if (sum.average !== null) {
    const triples = `${sum.triples} ${plural(sum.triples, "attack", "attacks")} with three stars`;
    tiles.push(tile("Stars per attack", sum.average, "", make("p", "more", triples)));
  }
  if (sum.percent !== null) {
    tiles.push(tile("Average destruction", String(sum.percent), "%", meter(sum.percent)));
  }
  if (sum.loot.length) tiles.push(lootTile(sum));
  return tiles;
}

function drawBattles(rows) {
  if (!rows.length) return [make("li", "empty", "No battles yet.")];
  return rows.map((row) => {
    const node = make("li");
    const head = make("p");
    head.append(stars(row.stars, row.night ? 6 : 3));
    if (row.percent !== null) head.append(make("b", "", `${row.percent}%`));
    if (row.night) head.append(make("em", "", "Builder Base"));
    head.append(make("time", "", row.at));
    node.append(head);
    if (row.loot.length) {
      const taken = make("p", "taken");
      taken.append(...loot(row.loot));
      node.append(taken);
    }
    return node;
  });
}

function choices(rows, chosen) {
  return rows.map(([value, name, count]) => {
    const node = make("button", "", name);
    node.type = "button";
    node.dataset.value = value;
    node.setAttribute("aria-pressed", String(value === chosen));
    if (count) node.append(make("small", "", count));
    return node;
  });
}

export function drawStats(state, view) {
  const { stats } = state;
  const sum = stats[view.range];
  const facts = [];
  if (sum.active) facts.push(`The bot ran for ${sum.active}`);
  if (stats.since && view.range === "week") facts.push(stats.since);
  text("stats-note", facts.join("  ·  "));
  for (const node of $("range").children) {
    node.setAttribute("aria-pressed", String(node.dataset.value === view.range));
  }
  list("tiles", sum, drawTiles);
  const metrics = [...stats.metrics.map((each) => [each.key, each.name]), ["attacks", "Attacks"]];
  const [metric, name] = metrics.find(([key]) => key === view.metric) || metrics[0];
  list("metric", [metrics, metric], () => choices(metrics, metric));
  const what = metric === "attacks" ? "Attacks" : `${name} looted`;
  text("plot-title", `${what} ${view.range === "today" ? "by hour" : "by day"}`);
  show("plot", sum.bars.length > 0);
  drawChart(sum.bars, metric, what);
  list("battles", stats.battles, drawBattles);
}

// -- the activity log ----------------------------------------------------------------------
const FILTERS = { all: "All", battle: "Battles", upgrade: "Upgrades", problem: "Problems" };
const NOTHING = {
  all: "Nothing has happened yet.", battle: "No battles yet.", upgrade: "No upgrades yet.",
  problem: "No problems. All good!",
};

export function drawActivity(state, view) {
  const chips = Object.entries(FILTERS).map(([key, name]) => {
    const many = state.activity.filter((row) => row.group === key).length;
    return [key, name, key === "all" ? "" : String(many)];
  });
  list("filter", [chips, view.filter], () => choices(chips, view.filter));
  const rows = state.activity.filter((row) => view.filter === "all" || row.group === view.filter);
  list("activity", [view.filter, rows], () => lines(rows, NOTHING[view.filter]));
}

/** Until the user has chosen, the configuration of the bot counts. */
export const asksClan = (state, view) => view.castle ?? Boolean(state.about.castle);

export function drawAbout(state, view) {
  const { about } = state;
  text("version", about.version || "");
  $("release").dataset.state = about.state;
  $("release").querySelector("span").textContent = about.text || "";
  text("release-more", about.more || "");
  show("hall", Boolean(about.town_hall));
  text("hall", `Town Hall ${about.town_hall}`);
  $("option-sound").setAttribute("aria-checked", String(view.sound));
  $("option-compact").setAttribute("aria-checked", String(view.compact));
  $("option-castle").setAttribute("aria-checked", String(asksClan(state, view)));
  show("report-said", Boolean(state.report));
  text("report-said", state.report || "");
}
