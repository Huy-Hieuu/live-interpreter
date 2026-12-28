// The window of the app. It holds no state of its own: `show` receives one ordered stream of
// events, and `send` passes on what he presses. The same page replays an invented call.
"use strict";
const $ = (id) => document.getElementById(id);
const send = (action, extra) =>
  window.webkit?.messageHandlers.app.postMessage({ do: action, ...extra }) ?? window.demo?.(action, extra);

const KINDS = {
  none: "Câu gợi ý",
  wait: "Đang nghĩ câu trả lời",
  follow: "Có thể nói",
  question: "Khách hỏi, nói câu này",
  help: "Nói câu này",
  risk: "Cẩn thận, đừng hứa",
  misunderstanding: "Khách đang hiểu nhầm",
  contradiction: "Khác với ghi chú",
  typed: "Câu của bạn, bằng tiếng Anh",
};
const PHASES = { on: "Đang nghe", paused: "Micro đã tắt" };
const EMPTY = "Câu nên nói tiếp luôn hiện ở đây, đổi theo lời khách.";
const KEPT = 60; // lines on the page; everything is in the saved text
const KEPT_SAID = 30; // suggestions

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
  $("pause").lastChild.textContent = paused ? "Nghe tiếp" : "Tạm dừng";
  $("pause").firstChild.firstChild.setAttribute("href", paused ? "#i-play" : "#i-pause");
  $("start").disabled = phase === "starting";
  $("start").textContent = phase === "starting" ? "Đang bật micro và tiếng máy" : $("start").dataset.label;
  if (phase === "stopped") ended({ summary: "Đang lưu nội dung cuộc gọi.", saved: false });
  if (phase !== "on") level({ them: 0, me: 0, lost: false });
}

function reset() {
  elapsed = 0;
  $("lines").innerHTML = '<li class="empty">Chưa nghe thấy khách nói.</li>';
  $("before").textContent = "";
  current = { kind: "none" };
  say({ kind: "none", en: EMPTY });
  alert({});
}

// The end of what the client said is what the answer belongs to
const about = (to) => {
  const text = to.length > 46 ? `…${to.slice(-44).replace(/^\S*\s/, "")}` : to;
  return text && `Khách: ${text}`;
};

// A talk is faster than an answer: every suggestion stays in a list, the newest first, and he
// picks. The list does not move under his eyes while he has scrolled into it.
const real = ({ kind }) => !["none", "wait"].includes(kind);
const helps = (again) => ($("help").firstChild.textContent = again ? "Câu khác" : "Tôi nên nói gì?");
function older({ kind, en, vi = "", to = "" }) {
  const box = $("say"), list = $("before"), height = box.scrollHeight;
  const item = document.createElement("li");
  item.dataset.kind = kind;
  for (const [name, text] of [["to", about(to)], ["en", en], ["vi", vi]]) {
    if (text) item.append(Object.assign(document.createElement("p"), { className: name, textContent: text }));
  }
  list.prepend(item);
  while (list.children.length > KEPT_SAID) list.lastChild.remove();
  if (box.scrollTop > 40) box.scrollTop += box.scrollHeight - height;
}

let current = { kind: "none" };
function say({ kind, en = "", vi = "", why = "", to = "" }) {
  const box = $("say");
  if (real(current) && en !== current.en) older(current);
  current = { kind, en, vi, to };
  $("say-to").textContent = about(to);
  box.className = en.length > 105 ? "long" : "";
  box.dataset.kind = kind;
  box.firstElementChild.textContent = KINDS[kind] ?? KINDS.question;
  $("say-en").textContent = en;
  helps(real(current) && kind !== "typed");
  meaning({ vi, why });
  if (box.scrollTop <= 40) box.scrollTop = 0;
}
function meaning({ vi = "", why = "" }) {
  current.vi = vi;
  $("say-vi").textContent = vi;
  $("say-why").textContent = why;
}
// What he has answered, or what the talk has left behind, stays readable but steps back
function past() {
  if (!real(current)) return say({ kind: "none", en: EMPTY });
  $("say").classList.add("past");
  $("say").firstElementChild.textContent = "Câu trước";
  helps(false);
}

function line({ id, who, en, vi, mic, failed }) {
  const list = $("lines");
  let item = $(`line-${id}`);
  if (!item) {
    list.querySelector(".empty")?.remove();
    item = document.createElement("li");
    item.id = `line-${id}`;
    if (who === "them") item.innerHTML = '<p class="vi pending"></p><p class="en"></p>';
    list.append(item);
    if (who === "them") list.querySelector(".now")?.classList.remove("now");
    while (list.children.length > KEPT) list.firstChild.remove();
  }
  if (who === "them" && !item.nextElementSibling?.matches(".them")) item.className = "them now";
  if (who === "me") item.className = "me";
  if (who === "me") item.textContent = `Tôi: ${en}`;
  else {
    if (en !== undefined) item.querySelector(".en").textContent = en;
    const text = item.querySelector(".vi");
    if (vi) {
      text.textContent = vi;
      text.classList.remove("pending");
    } else if (failed && text.classList.contains("pending")) text.textContent = "Chưa dịch được câu này";
    if (mic && !item.querySelector(".mic")) item.insertAdjacentHTML("beforeend", '<p class="mic">nghe qua micro, có thể là lời của bạn</p>');
  }
}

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

const SHOW = { phase, ended, recap, say, beside: older, meaning, past, line, alert, level, notes, choose, type: () => $("typed").focus(), drop: ({ id }) => $(`line-${id}`)?.remove() };
window.show = (events) => {
  for (const event of events) SHOW[event.k]?.(event);
  follow();
};

// The newest words stay in view, unless he has scrolled up to read
const room = $("heard");
let following = true;
const follow = () => following && (room.scrollTop = room.scrollHeight);
room.onscroll = () => (following = room.scrollHeight - room.scrollTop - room.clientHeight < 40);
new ResizeObserver(follow).observe(room);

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
  if (text) send("type", { text });
  $("typed").value = "";
};
addEventListener("keydown", (event) => {
  if (event.key === "Escape") document.activeElement.blur();
  if (event.key === "Enter" && document.body.dataset.phase === "ready" && (event.target.type === "radio" || event.target === document.body)) start();
});
addEventListener("error", ({ message, lineno }) => send("note", { text: `${message} (${lineno})` }));
send("loaded");
