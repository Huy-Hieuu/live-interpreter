// The window of the app. It holds no state of its own: `show` receives one ordered stream of
// events, and `send` passes on what he presses. The same page replays an invented call.
"use strict";
const $ = (id) => document.getElementById(id);
const send = (action, extra) =>
  window.webkit?.messageHandlers?.app?.postMessage({ do: action, ...extra }) ?? window.demo?.(action, extra);

const KINDS = {
  none: "Câu nên nói",
  wait: "Đang nghĩ câu trả lời",
  follow: "Có thể nói",
  question: "Khách hỏi, nói câu này",
  help: "Nói câu này",
  risk: "Cẩn thận, đừng hứa",
  misunderstanding: "Khách đang hiểu nhầm",
  contradiction: "Khác với ghi chú",
  typed: "Câu của bạn",
  past: "Chưa có câu mới",
};
const PHASES = { on: "Đang nghe", paused: "Đã tạm dừng, micro tắt" };
const EMPTY = "Câu nên nói hiện ở đây, đổi theo lời khách.";
const KEPT = 80; // messages on the page; everything is in the saved text
const SHORT = 60, LONG = 240; // letters: a message ends with the first sentence that ends after SHORT, or at LONG
const PATIENCE = 12000; // ms that "thinking" stays; the app says nothing when no words come

let started = 0, elapsed = 0, ticking = 0;
const clock = () => {
  const s = Math.floor((elapsed + (started ? Date.now() - started : 0)) / 1000);
  $("clock").textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
};

function phase({ phase }) {
  const before = document.body.dataset.phase;
  document.body.dataset.phase = phase;
  clearInterval(ticking);
  if (phase === "on") {
    if (before !== "paused") reset();
    started = Date.now();
    ticking = setInterval(clock, 1000);
  } else if (started) {
    elapsed += Date.now() - started;
    started = 0;
  }
  clock();
  $("state").textContent = PHASES[phase] ?? "";
  const paused = phase === "paused";
  $("pause").lastChild.textContent = $("pause").title = paused ? "Nghe tiếp" : "Tạm dừng";
  $("pause").firstChild.firstChild.setAttribute("href", paused ? "#i-play" : "#i-pause");
  $("start").disabled = phase === "starting";
  $("start").textContent = phase === "starting" ? "Đang bật micro và tiếng máy" : $("start").dataset.label;
  if (phase === "stopped") ended({ summary: "Đang lưu nội dung cuộc gọi.", saved: false });
  if (phase !== "on") level({ them: 0, me: 0, lost: false });
}

function reset() {
  elapsed = 0;
  lines.innerHTML = '<li class="empty">Chưa nghe thấy khách nói.</li>';
  lines.append(spare);
  parts.clear();
  [following, held, marked, asked, waiting, room] = [true, null, null, "", false, 0];
  spare.style.height = "";
  $("now").hidden = true;
  say({ kind: "none" });
  alert({});
}

// --- The talk: both sides in order, the newest at the bottom ---------------------------------

const lines = $("lines");
const parts = new Map(); // the number of a line: its message, and its words in both languages
// Empty room below the newest message. A message of the client gets it when it begins, and then
// grows into it: what is above stands still while she speaks, and his own words land there too.
const spare = Object.assign(document.createElement("li"), { className: "room" });
const ROOM = 44; // px: two more lines of meaning
let room = 0;
const newest = () => spare.previousElementSibling;
const english = (item) => item.querySelector(".en");

function bubble(who, at) {
  const item = document.createElement("li");
  item.className = who;
  Object.assign(item.dataset, { who, at: at ?? "" });
  item.innerHTML = `<div class="words">${who === "them" ? '<p class="vi"></p>' : ""}<p class="en"></p></div>`;
  return item;
}
const put = (part, item) => {
  english(item).append(" ", part.en);
  item.querySelector(".vi")?.append(" ", part.vi);
  part.item = item;
};

// The message that new words belong to. What one speaker says in a row is one message until a
// sentence ends: that gives messages, not a wall of text. The talk is in the order in which the
// words began, also when his own words come late: they come whole, after he stopped.
function message(who, at) {
  let after = newest(), before = spare;
  while (after && after.dataset.who !== who && at < Number(after.dataset.at)) [before, after] = [after, after.previousElementSibling];
  // What the client began after his words is a message of its own, below them
  const later = after?.dataset.who === who ? [] : [...parts.values()].filter((part) => part.item === after && at < part.at);
  if (later.length) {
    after.firstChild.style.minHeight = "";
    after.after((before = bubble(after.dataset.who, later[0].at)));
    for (const part of later) put(part, before);
  }
  const text = after?.dataset.who === who ? english(after).textContent.trim() : "";
  if (text && text.length < LONG && !(text.length >= SHORT && /[.?!…]["')]?$/.test(text))) return after;
  return lines.insertBefore(bubble(who, at), before);
}

function line({ id, who, en, vi, mic, failed, done, at }) {
  let part = parts.get(id);
  if (!part) {
    lines.querySelector(".empty")?.remove();
    part = { at, en: document.createElement("span"), vi: who === "them" ? document.createElement("span") : null };
    put(part, message(who, at));
    parts.set(id, part);
    for (const old of [...lines.children].slice(0, -KEPT - 1)) forget(old);
    if (!following) $("now").lastChild.textContent = "Có lời mới";
  }
  if (en !== undefined) part.en.textContent = en;
  // A meaning that is not settled yet is marked, and so is one that did not come
  if (vi) [part.vi.textContent, part.vi.className] = [vi, done === false ? "open" : ""];
  else if (failed && !part.vi.textContent) {
    [part.vi.textContent, part.vi.className] = ["(một câu không dịch được)", "failed"];
    part.item.classList.add("both"); // without a meaning, the English stays
  }
  part.vi?.parentNode.classList.toggle("coming", !part.vi.parentNode.textContent.trim());
  if (mic && !part.item.querySelector(".note")) part.item.firstChild.insertAdjacentHTML("beforeend", '<p class="note">Nghe qua micro, có thể là lời của bạn</p>');
  hold(part.item);
  if (vi && done !== false && part === current.part) $("say-to").textContent = quote();
}

function drop({ id }) {
  const part = parts.get(id);
  if (!part) return;
  parts.delete(id);
  part.en.remove();
  part.vi?.remove();
  if (!english(part.item).textContent.trim()) part.item.remove();
}

function forget(item) {
  item.remove();
  for (const [id, part] of parts) if (part.item === item) parts.delete(id);
}

// The newest message of the client is the one with its English. The page marks it itself: the
// web view of the app does not always notice a later message that a style rule depends on.
let saying = null;
function mark() {
  let item = newest();
  while (item && item.dataset.who !== "them") item = item.previousElementSibling;
  if (item === saying) return;
  saying?.classList.remove("latest");
  item?.classList.add("latest");
  saying = item;
}

// The newest message only grows: a shorter version of its words does not pull the talk back
let held = null;
function hold(item) {
  if (item !== newest()) return;
  if (held !== item.firstChild) {
    if (held) held.style.minHeight = "";
    held = item.firstChild;
  }
  held.style.minHeight = `${held.offsetHeight}px`;
}

// The newest words stay in view. When he has scrolled up to read, the talk stands still under
// his eyes whatever comes in, and one button brings him back.
let following = true, edge = 0, width = 0;
const pin = () => (lines.scrollTop = lines.scrollHeight);
const spot = () => {
  const top = lines.getBoundingClientRect().top;
  const item = [...lines.children].find((item) => item.getBoundingClientRect().bottom > top);
  return item && { item, top: item.getBoundingClientRect().top };
};
// Only his hand takes the talk away from the newest words, never a scroll that the web view did
let touched = -Infinity;
for (const kind of ["wheel", "touchmove", "pointerdown", "keydown"]) lines.addEventListener(kind, () => (touched = performance.now()), { passive: true });
lines.onscroll = () => {
  const near = lines.scrollHeight - lines.scrollTop - lines.clientHeight < 24;
  if (following && !near && performance.now() - touched > 1500) return pin();
  following = near;
  if (following === $("now").hidden) return;
  $("now").hidden = following;
  $("now").lastChild.textContent = "Về câu mới nhất";
};
$("now").onclick = () => {
  [following, $("now").hidden] = [true, true];
  pin();
};
new ResizeObserver(() => {
  const top = lines.getBoundingClientRect().top;
  if (lines.clientWidth !== width && held) held.style.minHeight = "";
  if (following) pin();
  else lines.scrollTop += top - edge;
  [edge, width] = [top, lines.clientWidth];
  $("say-to").textContent = quote();
  cut();
}).observe(lines);

// --- The words to say: one place of one size ------------------------------------------------

const real = ({ kind }) => kind !== "none";
let current = { kind: "none" }; // what the place shows, and the part of the talk that it answers
let marked = null; // the message that carries the mark of the answer
let asked = ""; // what he typed, until its English comes
let waiting = false, thinking = 0;

// The part of the talk that an answer is for: the message of the client that has most of the
// last words of `to`, up to where it stands now. The recognition may have rewritten a word
// meanwhile, so the words need not be the same; without any, it is the newest message.
const tokens = (text) => text.toLowerCase().match(/[\p{L}\p{N}']+/gu) ?? [];
function answered(to) {
  const end = new Set(tokens(to).slice(-8)), seen = new Set();
  let best = null, most = 0;
  for (const part of [...parts.values()].reverse()) {
    if (!part.vi || seen.has(part.item)) continue;
    if (seen.size === 12) break;
    seen.add(part.item);
    const said = new Set(tokens(english(part.item).textContent));
    const same = [...end].filter((word) => said.has(word)).length;
    if (same > most || !best) [best, most] = [part, same];
  }
  return best;
}

// One line that says what the answer is for: the end of the client's words, in Vietnamese as
// soon as their meaning is there, or what he typed
function quote() {
  if (waiting && asked) return `Bạn gõ: ${asked}`;
  if (current.kind === "typed") return current.asked ? `Bạn gõ: ${current.asked}` : "";
  if (!real(current)) return "";
  let text = current.to;
  const part = current.part;
  if (part?.vi.isConnected && part.vi.textContent) {
    const meanings = [...part.vi.parentNode.children];
    text = meanings.slice(0, meanings.indexOf(part.vi) + 1).map((words) => words.textContent).join(" ").trim();
  }
  const room = Math.max(24, Math.floor($("say-to").clientWidth / 6.5) - 8);
  if (text.length > room) text = `…${text.slice(-room).replace(/^\S*\s/, "")}`;
  // Words that the microphone heard may be his own, and the line does not claim more
  return text && `${part?.item.querySelector(".note") ? "Qua micro" : "Khách"}: ${text}`;
}

const cut = () => {
  const box = $("say-words");
  box.classList.toggle("cut", box.scrollHeight - box.scrollTop - box.clientHeight > 4);
};
$("say-words").onscroll = cut;

function paint() {
  const { kind, en = "", vi = "", why = "", old } = current;
  const state = waiting ? "wait" : old ? "past" : "";
  $("say").dataset.kind = kind;
  $("say").className = state;
  $("say-kind").textContent = KINDS[state || kind] ?? KINDS.question;
  $("help").firstChild.textContent = real(current) && !state && kind !== "typed" ? "Câu khác" : "Tôi nên nói gì?";
  $("say-en").textContent = real(current) ? en : "";
  $("say-vi").textContent = real(current) ? vi : waiting ? "" : en || EMPTY;
  $("say-why").textContent = why;
  $("say-to").textContent = quote();
  const item = real(current) && !old ? current.part?.item : null;
  if (item !== marked) {
    marked?.classList.remove("answered");
    item?.classList.add("answered");
    marked = item;
  }
  cut();
}

function say({ kind, en = "", vi = "", why = "", to = "" }) {
  clearTimeout(thinking);
  waiting = kind === "wait";
  if (waiting) {
    // What is there stays readable while the next words are made
    thinking = setTimeout(() => {
      [waiting, asked] = [false, ""];
      paint();
    }, PATIENCE);
    return paint();
  }
  if (real(current) && en !== current.en) keep(current);
  // A late answer is news until the next words to say are there
  for (const press of lines.querySelectorAll(".fresh")) press.classList.remove("fresh");
  current = { kind, en, vi, why, to, part: real({ kind }) && kind !== "typed" ? answered(to) : null };
  if (kind === "typed") [current.asked, asked] = [asked, ""];
  $("say-words").scrollTop = 0;
  paint();
}
function meaning({ vi = "", why = "" }) {
  Object.assign(current, { vi, why });
  paint();
}
// What he has answered, or what the talk has left behind, stays where it is and steps back
function past() {
  current.old = real(current);
  paint();
}

// Words that were in the place before, or that came too late for it, wait behind the message
// they answer. They take no room until he presses, so they never compete with the words to say.
const MORE = '<button class="more" aria-expanded="false" title="Câu gợi ý cho lời này"><svg><use href="#i-idea" /></svg><span></span></button><ol class="ideas" hidden></ol>';
function keep({ en, vi = "", part }, late = false) {
  const item = part?.item;
  if (!item?.isConnected) return;
  if (!item.querySelector(".ideas")) item.insertAdjacentHTML("beforeend", MORE);
  const [press, list] = [item.querySelector(".more"), item.querySelector(".ideas")];
  const idea = document.createElement("li");
  for (const [name, text] of [["en", en], ["vi", vi]]) {
    if (text) idea.append(Object.assign(document.createElement("p"), { className: name, textContent: text }));
  }
  list.prepend(idea);
  press.lastChild.textContent = list.children.length > 1 ? list.children.length : "";
  press.classList.toggle("many", list.children.length > 1);
  if (late && list.hidden) press.classList.add("fresh");
}
const beside = ({ en, vi, to }) => keep({ en, vi, part: answered(to) }, true);
lines.onclick = ({ target }) => {
  const press = target.closest(".more");
  if (press) {
    const list = press.nextElementSibling;
    list.hidden = !list.hidden;
    press.setAttribute("aria-expanded", !list.hidden);
    press.classList.remove("fresh");
  } else if (getSelection().isCollapsed) {
    // One press on an earlier message of the client shows its English again
    target.closest(".them > .words")?.parentNode.classList.toggle("both");
  }
  if (following) pin();
};

function alert({ text, button, action }) {
  const box = $("alert");
  box.hidden = !text;
  if (!text) return;
  box.querySelector("p").textContent = text;
  const press = box.querySelector("button");
  press.hidden = !button;
  press.textContent = button ?? "";
  press.onclick = () => send(action);
}

function level({ them, me, lost }) {
  const bar = (id, value) => ($(id).querySelector("i").style.transform = `scaleX(${value})`);
  bar("m-them", them);
  bar("m-me", me);
  if (lost !== undefined) $("m-them").classList.toggle("off", lost);
}

function notes({ list, chosen, recipient, agreed }) {
  const last = localStorage.getItem("notes");
  if (!chosen) chosen = list.some(({ name }) => name === last) ? last : "";
  const field = $("notes");
  field.querySelectorAll("label").forEach((label) => label.remove());
  for (const { name, title, about } of [...list, { name: "", title: "Không dùng ghi chú", about: "" }]) {
    const label = document.createElement("label");
    const radio = Object.assign(document.createElement("input"), { type: "radio", name: "notes", value: name, checked: name === chosen });
    const small = Object.assign(document.createElement("small"), { textContent: about });
    label.append(radio, title, small);
    field.append(label);
  }
  $("start").dataset.label = agreed ? "Bắt đầu nghe" : "Đồng ý và bắt đầu nghe";
  $("start").textContent = $("start").dataset.label;
  if (recipient) $("recipient").textContent = recipient;
}

function choose({ name }) {
  const radio = [...document.querySelectorAll("#notes input")].find(({ value }) => value === name);
  if (radio) radio.checked = true;
}

function ended({ summary, saved }) {
  $("summary").textContent = summary;
  $("transcript").hidden = !saved;
  $("recap").hidden = true;
}

// What is left to do after the call; it comes some seconds after the end
function recap({ state, text }) {
  $("recap").hidden = false;
  $("recap").dataset.state = state;
  $("recap").querySelector("p").textContent = text;
  $("open-recap").hidden = $("copy-message").hidden = state !== "ready";
  $("write-recap").hidden = state !== "failed";
}

const SHOW = { phase, ended, recap, say, beside, meaning, past, line, drop, alert, level, notes, choose, type: () => $("typed").focus() };
const TALK = new Set(["phase", "line", "drop", "beside"]); // what can change the height of the talk
window.show = (events) => {
  if (!events.some(({ k }) => TALK.has(k))) return events.forEach((event) => SHOW[event.k]?.(event));
  const read = following ? null : spot();
  const last = newest(), below = spare.offsetTop - (last?.offsetTop ?? 0);
  const above = [last?.previousElementSibling, last?.previousElementSibling?.previousElementSibling].filter(Boolean).map((item) => [item, item.offsetHeight]);
  for (const event of events) SHOW[event.k]?.(event);
  mark();
  // What the newest message grew and what came below it takes from the room, and so does a late
  // meaning for the message before it: where he reads, a line more never lifts the lines above
  let grown = last?.isConnected ? spare.offsetTop - last.offsetTop - below : 0;
  for (const [item, height] of above) if (item.isConnected) grown += item.offsetHeight - height;
  room = Math.max(newest() !== last && newest()?.dataset.who === "them" ? ROOM : 0, room - grown);
  spare.style.height = `${room}px`;
  if (following) pin();
  else if (read?.item.isConnected) lines.scrollTop += read.item.getBoundingClientRect().top - read.top;
};

const picked = () => document.querySelector("#notes :checked")?.value ?? "";
const start = () => {
  localStorage.setItem("notes", picked());
  send("agree");
  send("start", { notes: picked() });
};
$("start").onclick = start;
$("again").onclick = () => send("ready");
$("pause").onclick = () => send(document.body.dataset.phase === "paused" ? "resume" : "pause");
for (const id of ["stop", "close", "transcript", "help", "open-recap", "copy-message", "write-recap"]) $(id).onclick = () => send(id);
$("open-notes").onclick = () => send("open-notes", { name: picked() });
$("new-notes").onsubmit = (event) => {
  event.preventDefault();
  const name = $("new-name").value.trim();
  if (name) send("new-notes", { name });
  $("new-name").value = "";
};
$("ask").onsubmit = (event) => {
  event.preventDefault();
  const text = $("typed").value.trim();
  if (text) asked = text;
  if (text) send("type", { text });
  $("typed").value = "";
};
addEventListener("keydown", (event) => {
  if (event.key === "Escape") document.activeElement.blur();
  if (event.key === "Enter" && document.body.dataset.phase === "ready" && (event.target.type === "radio" || event.target === document.body)) start();
});
addEventListener("error", ({ message, lineno }) => send("note", { text: `${message} (${lineno})` }));
send("loaded");
// index.html?demo plays an invented call, to look at the page without a call
if (new URLSearchParams(location.search).has("demo")) document.head.append(Object.assign(document.createElement("script"), { src: "demo.js" }));
