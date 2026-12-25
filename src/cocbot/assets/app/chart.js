// A small bar chart, drawn by hand: one row of bars, one scale.
import { $, make, plural, shape } from "./dom.js";

const LEFT = 46;
const TOP = 20;
const BOTTOM = 24;

function short(value) {
  if (value >= 1e6) return `${Number((value / 1e6).toFixed(1))}M`;
  if (value >= 1e3) return `${Number((value / 1e3).toFixed(1))}K`;
  return String(value);
}

// The distance of the lines: 1, 2 or 5 with zeros behind it, at most four lines.
function step(most) {
  const size = 10 ** Math.floor(Math.log10(most / 3));
  const fit = [1, 2, 5, 10].map((each) => each * size).find((each) => most / each <= 3.5);
  return Math.max(1, fit);
}

// Round at the end of the value, flat on the ground.
function column(x, y, width, height) {
  const r = Math.min(4, width / 2, height);
  return `M${x} ${y + height}V${y + r}q0 ${-r} ${r} ${-r}h${width - 2 * r}`
    + `q${r} 0 ${r} ${r}V${y + height}z`;
}

function tooltip(box, bar, metric, x, y) {
  const node = make("div", "tip");
  const attacks = `${bar.attacks} ${plural(bar.attacks, "attack", "attacks")}`;
  node.append(make("b", "", metric === "attacks" ? attacks : bar.shown[metric]));
  node.append(make("span", "", metric === "attacks" ? bar.name : `${bar.name}, ${attacks}`));
  box.append(node);
  const half = node.offsetWidth / 2;
  node.style.left = `${Math.max(half, Math.min(box.clientWidth - half, x))}px`;
  node.style.top = `${Math.max(node.offsetHeight, y - 8)}px`;
}

function drawScale(svg, width, inner, high, each) {
  for (let value = 0; value <= high; value += each) {
    const y = TOP + inner * (1 - value / high);
    svg.append(shape("line", { x1: LEFT, x2: width, y1: y, y2: y, class: value ? "grid" : "base" }));
    svg.append(shape("text", { x: LEFT - 10, y: y + 4, class: "side" }, short(value)));
  }
}

function plot(box, bars, metric, name) {
  const { clientWidth: width, clientHeight: height } = box;
  box.replaceChildren();
  if (width < 80 || height < 60) return;
  const values = bars.map((bar) => (metric === "attacks" ? bar.attacks : bar.loot[metric]));
  const most = Math.max(...values);
  if (!most) {
    box.append(make("p", "empty", "Nothing to show here yet."));
    return;
  }
  const inner = height - TOP - BOTTOM;
  const each = step(most);
  const high = Math.ceil(most / each) * each;
  const slot = (width - LEFT) / bars.length;
  const wide = Math.min(30, Math.max(4, slot * 0.62));
  const every = bars.length > 12 ? 4 : 1;
  const svg = shape("svg", {
    viewBox: `0 0 ${width} ${height}`, class: `bars ${metric}`, role: "img",
    "aria-label": `${name}: ${bars.map((bar, index) => `${bar.name} ${short(values[index])}`).join(", ")}`,
  });
  drawScale(svg, width, inner, high, each);
  bars.forEach((bar, index) => {
    const x = LEFT + slot * index;
    const middle = x + slot / 2;
    const group = shape("g", { class: "slot" });
    group.append(shape("rect", { x, y: TOP, width: slot, height: inner, class: "hit" }));
    if (values[index]) {
      const size = Math.max(2, inner * (values[index] / high));
      const y = TOP + inner - size;
      group.append(shape("path", { d: column(middle - wide / 2, y, wide, size) }));
      if (values[index] === most) {
        group.append(shape("text", { x: middle, y: y - 6, class: "most" }, short(most)));
      }
      group.addEventListener("pointerenter", () => tooltip(box, bar, metric, middle, y));
      group.addEventListener("pointerleave", () => box.querySelector(".tip")?.remove());
    }
    if (index % every === 0) {
      group.append(shape("text", { x: middle, y: height - 6, class: "below" }, bar.label));
    }
    svg.append(group);
  });
  box.append(svg);
}

let drawn = "";
let again = () => {};

export function drawChart(bars, metric, name) {
  again = () => {
    const key = JSON.stringify([bars, metric]);
    if (!bars.length || key === drawn) return;
    drawn = key;
    plot($("chart"), bars, metric, name);
  };
  again();
}

new ResizeObserver(() => { drawn = ""; again(); }).observe($("chart"));
