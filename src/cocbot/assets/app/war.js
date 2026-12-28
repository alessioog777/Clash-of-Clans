// The enemies of the clan war. The user chooses; nothing here ever chooses for him.
import { $, list, make, show, stars, text } from "./dom.js";

// What the bot does with the chosen enemy (war.attack).
const DOES = {
  off: "The bot only finds it, it does not attack.",
  dry: "This is a test: the bot does everything but the tap on Attack!.",
  on: "The bot attacks it once, with a full army.",
};

function drawBases({ bases, busy, wanted, closed }, pick) {
  return bases.map((base) => {
    const node = make("button", "base");
    node.type = "button";
    node.disabled = busy || closed;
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
    if (!war.complete) facts.push("The list is not complete");
    if (war.old) facts.push("Better read it again");
  }
  text("war-facts", facts.join("  ·  "));
  text("war-status", war.beside ? `${war.status} Another account now? Click Read again.` : war.status);
  text("war-safety", war.no_target ? war.no_target : `${war.list_id
    ? "Click the enemy you want." : "You pick the enemy."} ${DOES[war.attack]}`);
  text("war-note", war.message);
  show("war-note", Boolean(war.message));
  const busy = doing || war.busy;
  show("war-busy", Boolean(busy));
  text("war-busy-text", busy);
  $("friend-go").disabled = $("friend-last").disabled = Boolean(war.busy);
  $("friend-enemy").max = war.complete ? war.bases.length : 50;
  $("friend-hall").max = war.newest_hall;
  text("friend-plan-text", war.plan.join("\n"));
  show("friend-plan", war.plan.length > 0);
  $("war-reload").disabled = Boolean(war.busy);
  show("war-go-on", Boolean(war.go_on) && !war.busy);
  list("bases", { bases: war.bases, busy: Boolean(war.busy), wanted: war.looking_for,
    closed: Boolean(war.no_target) },
    (value) => drawBases(value, pick));
}
