// Small helpers for all parts of the page.
export const $ = (id) => document.getElementById(id);

export function text(id, value) {
  const node = $(id);
  if (node.textContent !== value) node.textContent = value;
}

export function show(id, visible) {
  if ($(id).hidden === visible) $(id).hidden = !visible;
}

export function make(tag, name, content) {
  const node = document.createElement(tag);
  if (name) node.className = name;
  if (content !== undefined) node.textContent = content;
  return node;
}

const SVG = "http://www.w3.org/2000/svg";

export function shape(tag, values = {}, content) {
  const node = document.createElementNS(SVG, tag);
  for (const [name, value] of Object.entries(values)) node.setAttribute(name, value);
  if (content !== undefined) node.textContent = content;
  return node;
}

export function icon(name) {
  const svg = shape("svg", { "aria-hidden": "true" });
  svg.append(shape("use", { href: `#i-${name}` }));
  return svg;
}

export function symbol(node, name) {
  const use = node.querySelector("use");
  if (use.getAttribute("href") !== `#i-${name}`) use.setAttribute("href", `#i-${name}`);
}

// Builds a list anew only when it says something else than before.
const drawn = {};
export function list(id, value, build) {
  const key = JSON.stringify(value);
  if (drawn[id] === key) return;
  drawn[id] = key;
  $(id).replaceChildren(...build(value));
}

export function button(id, label, visible, name) {
  show(id, visible);
  if (!visible) return;
  const span = $(id).querySelector("span");
  if (span.textContent !== label) span.textContent = label;
  if (name) symbol($(id), name);
}

export const plural = (count, one, many) => (Number(count) === 1 ? one : many);

export function stars(won, all = 3) {
  const node = make("span", "stars");
  if (won === null) {
    node.append(make("em", "", "not read"));
    return node;
  }
  node.setAttribute("role", "img");
  node.setAttribute("aria-label", `${won} of ${all} stars`);
  for (let index = 0; index < all; index += 1) {
    const star = icon("star");
    if (index < won) star.classList.add("won");
    node.append(star);
  }
  return node;
}

export function loot(rows) {
  return rows.map((row) => {
    const node = make("span", `coin ${row.key}`);
    node.title = row.name;
    node.append(icon(row.key === "gold" ? "gold" : "elixir"), row.value);
    return node;
  });
}

export function lines(rows, empty) {
  if (!rows.length) return [make("li", "empty", empty)];
  return rows.map((row) => {
    const node = make("li", row.kind);
    node.append(icon(`n-${row.kind}`), make("span", "", row.text), make("time", "", row.at));
    return node;
  });
}
