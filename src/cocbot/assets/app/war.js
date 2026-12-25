// The enemies of the clan war. The user chooses; nothing here ever chooses for him.
import { $, list, make, show, stars, text } from "./dom.js";

function drawBases({ bases, busy, wanted }, pick) {
  return bases.map((base) => {
    const node = make("button", "base");
    node.type = "button";
    node.disabled = busy;
    if (base.stars === 3) node.classList.add("done");
    if (base.number === wanted) node.classList.add("wanted");
    node.append(make("b", "", String(base.number)));
    node.append(base.name ? make("span", "name", base.name)
      : make("span", "name none", "Name not readable"));
    node.append(stars(base.stars));
    node.addEventListener("click", () => pick(base));
    return node;
  });
}

export function drawWar(war, doing, pick) {
  const facts = [];
  if (war.list_id) {
    facts.push(war.phase, war.age);
    if (war.watching) facts.push("You are only watching");
    if (!war.complete) facts.push("The list is not complete");
    if (war.old) facts.push("Better read it again");
  }
  text("war-facts", facts.join("  ·  "));
  text("war-safety", war.list_id
    ? "Click the enemy you want. The bot only finds it, it does not attack yet."
    : "You pick the enemy. The bot only finds it, it does not attack yet.");
  text("war-note", war.message);
  show("war-note", Boolean(war.message));
  const busy = doing || war.busy;
  show("war-busy", Boolean(busy));
  text("war-busy-text", busy);
  $("war-reload").disabled = Boolean(war.busy);
  show("war-go-on", Boolean(war.go_on) && !war.busy);
  list("bases", { bases: war.bases, busy: Boolean(war.busy), wanted: war.looking_for },
    (value) => drawBases(value, pick));
}
