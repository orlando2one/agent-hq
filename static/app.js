"use strict";
const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const ICON_ALT = { youtube: "YouTube", twitch: "Twitch", shopify: "Shopify", meta: "Meta", windows: "Windows", obsidian: "Obsidian", claude: "Claude", react: "React", python: "Python" };
const icon = (n) => `<img src="icons/${n}.svg" alt="${ICON_ALT[n] || n}" width="18" height="18">`;
const STATE_WORD = { working: "Working", watching: "Watching", sleeping: "Sleeping", blocked: "Blocked", error: "Error" };
let STATE = null;

function when(iso) {
  if (!iso) return "–";
  const d = new Date(iso), now = new Date();
  const day = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const diff = Math.round((day - today) / 864e5);
  const hm = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
  if (diff === 0) return `today ${hm}`;
  if (diff === -1) return `yesterday ${hm}`;
  if (diff === 1) return `tomorrow ${hm}`;
  return d.toLocaleDateString([], { month: "short", day: "numeric" }) + " " + hm;
}
function ago(iso) {
  if (!iso) return "";
  const m = Math.round((Date.now() - new Date(iso)) / 6e4);
  if (m < 1) return "just now";
  if (m < 60) return `${m} min ago`;
  if (m < 48 * 60) return `${Math.round(m / 60)} h ago`;
  return `${Math.round(m / 1440)} d ago`;
}

/* ---------- announcements: what each bot just did ---------- */
const BOT = { clipper: "Clipper bot", store: "Ads bot", janitor: "Janitor bot" };   // renamed from config.json on load
const KIND = { clip: "New clip", posted: "Posted", sale: "Sale", cleaned: "Cleaned", status: "Status", disk: "Disk" };
const SEEN_KEY = "hq.newsSeen";
const pad = (n) => String(n).padStart(2, "0");
const isoLocal = (ms) => { const d = new Date(ms); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`; };
let SEEN = (() => { try { return JSON.parse(localStorage.getItem(SEEN_KEY)); } catch { return null; } })();
if (!SEEN) { const t = isoLocal(Date.now() - 12 * 36e5); SEEN = { clipper: t, store: t, janitor: t }; }   // first visit: the last 12 h count as new
const saveSeen = () => localStorage.setItem(SEEN_KEY, JSON.stringify(SEEN));
saveSeen();
const unread = (e) => e.t > (SEEN[e.agent] || "");
let toastedUpTo = null;   // newest announcement already shown as a pop-up in this window

function markRead(agent) {
  const now = isoLocal(Date.now());
  (agent ? [agent] : Object.keys(BOT)).forEach((a) => { SEEN[a] = now; });
  saveSeen();
  if (STATE) renderNews();
}
function newsRow(e) {
  return `<li class="news-item ${unread(e) ? "fresh" : ""}" data-tone="${esc(e.tone)}">
    <button class="news-bot" type="button" data-agent="${e.agent}" title="${esc(BOT[e.agent])}">${esc(BOT[e.agent] || e.agent)}</button>
    <span class="k-tag" data-tone="${esc(e.tone)}">${esc(KIND[e.kind] || e.kind)}</span>
    <div class="news-text"><b>${esc(e.title)}</b><span>${esc(e.text)}</span></div>
    ${e.url ? `<a class="tag" href="${esc(e.url)}" target="_blank" rel="noopener">${icon("youtube")}Watch</a>` : "<span></span>"}
    <time title="${esc(e.t)}">${esc(ago(e.t))}</time>
  </li>`;
}
function say(a) {
  const e = (STATE.news.items || []).find((x) => x.agent === a.id);
  if (!e || Date.now() - new Date(e.t) > 36 * 36e5) return "";
  return `<div class="say ${unread(e) ? "fresh" : ""}" data-tone="${esc(e.tone)}">
    ${unread(e) ? `<span class="say-new">New</span>` : ""}<b>${esc(e.title)}</b><span class="say-text">${esc(e.text)}</span><time>${esc(ago(e.t))}</time></div>`;
}
function renderNews() {
  const n = STATE.news || { items: [], alerts: {} };
  const items = n.items || [];
  const count = items.filter(unread).length;
  const b = $("#news-badge");
  b.hidden = !count; b.textContent = count > 99 ? "99+" : count;
  document.title = count ? `(${count}) Agent HQ` : "Agent HQ";
  const sh = n.shop || { state: "off", msg: "" };
  $("#shop-status").dataset.tone = sh.state === "ok" ? "ok" : sh.state === "error" ? "bad" : "warn";
  $("#shop-status").innerHTML = `${icon("shopify")}<b>Live Shopify sales</b><span>${esc(sh.state === "ok" ? sh.msg + (sh.checked ? ` · last check ${when(sh.checked)}` : "") : sh.state === "off" ? "Not connected yet. Until then, sales show at the 08:02 refresh." : sh.msg)}</span>`;
  $("#news-list").innerHTML = items.length ? items.slice(0, 40).map(newsRow).join("") : `<li class="muted">Nothing announced yet.</li>`;
  $("#news-alerts").innerHTML = Object.keys(BOT).map((id) => `<label class="switch"><input type="checkbox" role="switch" data-alert="${id}" ${n.alerts[id] !== false ? "checked" : ""}><span class="track" aria-hidden="true"></span><span>${BOT[id]}<small>Windows notifications</small></span></label>`).join("");
  document.querySelectorAll(".bot").forEach((card) => {
    const a = STATE.agents.find((x) => x.id === card.dataset.agent);
    const old = card.querySelector(".say");
    const html = a ? say(a) : "";
    if (old) old.outerHTML = html || "<i hidden></i>"; else if (html) card.insertAdjacentHTML("afterbegin", html);
  });
}
function popToasts() {
  const items = (STATE.news && STATE.news.items) || [];
  const top = items.length ? items[0].t : "";
  if (toastedUpTo === null) { toastedUpTo = top; return; }   // page just opened: badges only, no pop-ups
  const fresh = items.filter((e) => e.t > toastedUpTo && unread(e));
  toastedUpTo = top > toastedUpTo ? top : toastedUpTo;
  const show = fresh.length > 3
    ? [{ agent: fresh[0].agent, tone: "accent", title: `${fresh.length} new announcements`, text: fresh.slice(0, 3).map((e) => e.title).join(" · "), all: true }]
    : fresh.reverse();
  show.forEach((e) => {
    const el = document.createElement("button");
    el.type = "button";
    el.className = "toast";
    el.dataset.tone = e.tone;
    el.innerHTML = `${robot(STATE.agents.find((a) => a.id === e.agent) || { id: e.agent, name: "", state: "working", health: { level: "ok" } }, "mini")}<div><small>${esc(e.all ? "Agent HQ" : BOT[e.agent])}</small><b>${esc(e.title)}</b><span>${esc(e.text)}</span></div>`;
    el.addEventListener("click", () => { el.remove(); location.hash = "#news"; });
    $("#toasts").append(el);
    setTimeout(() => el.classList.add("out"), 8000);
    setTimeout(() => el.remove(), 8600);
  });
}

/* each bot gets its own chest badge */
function chest(id) {
  if (id === "clipper") return `<circle cx="50" cy="86" r="9" fill="#0b0e15" stroke="#2a3242" stroke-width="2"/><circle cx="50" cy="86" r="4" class="glow"/>`;
  if (id === "store") return `<circle cx="50" cy="86" r="9.5" fill="#0b0e15" stroke="#2a3242" stroke-width="2"/><text x="50" y="90.5" text-anchor="middle" font-size="12" font-weight="700" font-family="Geist, sans-serif" class="glow">$</text>`;
  return `<rect x="42" y="79" width="16" height="14" rx="3" fill="#0b0e15" stroke="#2a3242" stroke-width="2"/><path d="M45 87h10M45 83.5h10M45 90h6" stroke-width="1.6" stroke-linecap="round" class="glowline"/>`;
}
function hand(id) {
  if (id === "janitor") return `<path d="M86 58 L94 98" stroke="#5b6476" stroke-width="2.4" stroke-linecap="round"/><path d="M88 96 l12 0 l3 12 l-18 0z" fill="#c99a3c"/>`;
  if (id === "clipper") return `<rect x="80" y="64" width="16" height="11" rx="2" fill="#2a3242"/><path d="M80 64l4-5h4l-4 5M86 64l4-5h4l-4 5" fill="#aeb7c6"/>`;
  return `<rect x="81" y="66" width="13" height="16" rx="2" fill="#2a3242"/><path d="M84 71h7M84 75h7M84 79h4" stroke="#aeb7c6" stroke-width="1.4"/>`;
}
function robot(a, size = "") {
  return `<svg class="robot ${size}" viewBox="0 0 100 112" data-state="${a.state}" data-level="${a.health.level}" role="img" aria-label="${esc(a.name)}: ${STATE_WORD[a.state] || a.state}">
    <g class="whole">
      <line x1="50" y1="24" x2="50" y2="12" stroke="#5b6476" stroke-width="2.4"/>
      <circle class="antenna glow" cx="50" cy="9" r="5"/>
      <rect x="22" y="24" width="56" height="40" rx="13" fill="#aeb7c6"/>
      <rect x="29" y="31" width="42" height="26" rx="8" fill="#0b0e15"/>
      <g class="eyes"><circle class="eye" cx="41" cy="44" r="4.6"/><circle class="eye" cx="59" cy="44" r="4.6"/></g>
      <path class="lid" d="M36 45 q5 3 10 0 M54 45 q5 3 10 0" fill="none"/>
      <path class="x" d="M37 40l8 8M45 40l-8 8M55 40l8 8M63 40l-8 8"/>
      <rect x="16" y="38" width="6" height="12" rx="3" fill="#6c7689"/><rect x="78" y="38" width="6" height="12" rx="3" fill="#6c7689"/>
      <rect x="30" y="68" width="40" height="34" rx="10" fill="#353d4d"/>
      ${chest(a.id)}
      <path d="M30 76 q-12 2 -14 16" stroke="#6c7689" stroke-width="6" fill="none" stroke-linecap="round"/>
      <path d="M70 76 q12 0 14 -6" stroke="#6c7689" stroke-width="6" fill="none" stroke-linecap="round"/>
      ${hand(a.id)}
    </g>
    <text class="zz" x="76" y="22">z</text><text class="zz z2" x="84" y="14">z</text>
  </svg>`;
}

function chart(c) {
  if (!c) return "";
  const vals = [...c.a.values, ...(c.b ? c.b.values : [])].filter((v) => v != null);
  const max = Math.max(1, ...vals);
  const isGB = c.a.label.includes("GB");
  const min = isGB && vals.length ? Math.min(...vals) - 2 : 0;
  const h = (v) => (v == null ? 0 : Math.max(2, Math.round((52 * (v - min)) / (max - min || 1))));
  const cols = c.days.map((d, i) => {
    const a = c.a.values[i], b = c.b ? c.b.values[i] : undefined;
    const title = `${d}: ${a ?? "no run"} ${c.a.label}${c.b ? `, ${b} ${c.b.label}` : ""}`;
    return `<div class="col" title="${esc(title)}"><div class="bars">
      <i class="b ${a == null || a === 0 ? "empty" : ""}" style="height:${a ? h(a) : 2}px"></i>
      ${c.b ? `<i class="b b2 ${!b ? "empty" : ""}" style="height:${b ? h(b) : 2}px"></i>` : ""}
    </div><span class="d">${d.slice(0, 2)}</span></div>`;
  }).join("");
  return `<div><div class="legend"><span><i></i>${esc(c.a.label)}</span>${c.b ? `<span><i class="b2"></i>${esc(c.b.label)}</span>` : ""}<span style="margin-left:auto">last 7 days</span></div>
    <div class="chart" role="img" aria-label="${esc(c.a.label)} per day, last 7 days">${cols}</div></div>`;
}
function meter(m) {
  if (!m) return "";
  const pct = Math.min(100, (100 * m.value) / m.max);
  return `<div><div class="meter-label"><span>${esc(m.label)}</span><span>${pct.toFixed(0)}%</span></div><div class="meter"><i style="width:${pct}%"></i></div></div>`;
}

function botCard(a) {
  return `<button class="bot" type="button" data-agent="${a.id}" data-state="${a.state}" aria-haspopup="dialog">
    <div class="bay" data-level="${a.health.level}">
      <div class="port in"><span class="port-label">In</span><div class="port-icons">${(a.input.icons || []).map((i) => `<span>${icon(i)}</span>`).join("")}</div><span class="port-text">${esc(a.input.summary)}</span></div>
      <span class="wire l"></span>
      <div class="bot-figure">${robot(a)}</div>
      <span class="wire r"></span>
      <div class="port out"><span class="port-label">Out</span><div class="port-icons">${(a.output.icons || []).map((i) => `<span>${icon(i)}</span>`).join("")}</div><span class="port-text">${esc(a.output.summary)}</span></div>
    </div>
    <div class="bot-body">
      <div class="bot-title"><div><h3>${esc(a.name)}</h3><p class="muted">${esc(a.role)}</p></div>
        <span class="pill ${a.health.level}"><span class="dot ${a.health.level}"></span>${esc(a.health.label)}</span></div>
      <div class="doing"><span class="dot ${a.state === "working" ? "ok live" : a.health.level}"></span>${esc(STATE_WORD[a.state] || a.state)} · ${esc(a.doing)}</div>
      <div class="stats">${a.stats.map((s) => `<div class="stat"><b>${esc(s.value)}</b><span>${esc(s.label)}</span></div>`).join("")}</div>
      ${chart(a.chart)}${meter(a.meter)}
      <div class="times"><span>Last ${when(a.last)}</span><span>${a.next ? "Next " + when(a.next) : esc(a.cadence || "")}</span></div>
    </div>
  </button>`;
}

function watchLine(t) {
  const w = t.watch || {};
  if (w.gave_up) return `<p class="watch bad">Crashed ${w.restarts_10m} times in 10 min, so HQ stopped restarting it. Press Start to try again.</p>`;
  if (!t.autostart) return "";
  if (w.manual_off && !t.up) return `<p class="watch">Stopped by you. Stays off until you press Start.</p>`;
  if (w.restarts_10m) return `<p class="watch warn">Restarted after a crash ${w.restarts_10m}× in 10 min · last ${when(w.last_restart)}</p>`;
  return "";
}

function screenCard(t) {
  const proj = STATE.projects.find((p) => p.note === t.project);
  return `<article class="screen">
    ${t.up
      ? `<a class="glass" href="#t/${t.id}" aria-label="Open ${esc(t.name)} here"><iframe src="${t.url}" title="${esc(t.name)} preview" loading="lazy" tabindex="-1" aria-hidden="true"></iframe></a>`
      : `<div class="glass off"><div class="off-inner"><span>Not running on :${t.port}</span><button class="btn btn-primary" type="button" data-start="${t.id}">Start terminal</button></div></div>`}
    <div class="screen-body">
      <div class="screen-title"><span class="dot ${t.up ? "ok live" : "idle"}"></span><h3>${esc(t.name)}</h3><span class="mono muted">:${t.port}</span><span class="icons">${t.icons.map(icon).join("")}</span></div>
      <div class="screen-actions">
        ${t.up ? `<a class="btn btn-primary" href="#t/${t.id}">Open terminal here</a><a class="btn btn-ghost" href="${t.url}" target="_blank" rel="noopener">Open in a new tab</a>` : ""}
        ${proj ? `<a class="btn btn-ghost" href="${proj.obsidian}">Open project note</a>` : ""}
      </div>
      <div class="screen-power">
        <label class="switch"><input type="checkbox" role="switch" data-autostart="${t.id}" ${t.autostart ? "checked" : ""}><span class="track" aria-hidden="true"></span><span>Keep running<small>Starts at login, restarts if it crashes</small></span></label>
        ${t.up ? `<button class="btn btn-ghost btn-stop" type="button" data-stop="${t.id}">Stop</button>` : `<span class="mono muted">off</span>`}
      </div>
      ${watchLine(t)}
      <p class="power-msg" data-msg="${t.id}" role="status"></p>
    </div>
  </article>`;
}

function projectRow(p) {
  const tags = [
    ...p.agents.map((id) => { const a = STATE.agents.find((x) => x.id === id); return a ? `<button class="tag" type="button" data-agent="${id}"><span class="dot ${a.health.level}"></span>${esc(a.name)}</button>` : ""; }),
    ...p.terminals.map((id) => { const t = STATE.terminals.find((x) => x.id === id); return `<a class="tag" href="${t.up ? "#t/" + id : "#terminals"}"><span class="dot ${t.up ? "ok" : "idle"}"></span>Terminal</a>`; }),
    `<a class="tag" href="${p.obsidian}">${icon("obsidian")}Note</a>`,
  ].join("");
  const lvl = /active/.test(p.status) ? "ok" : /idea/.test(p.status) ? "idle" : "warn";
  return `<div class="proj">
    <div class="proj-name"><b>${esc(p.name)}</b><span>updated ${esc(p.updated)}</span></div>
    <div><span class="pill ${lvl}">${esc(p.status)}</span></div>
    <p class="proj-log">${p.latest ? `<time>${esc(p.latest.date)}</time>${esc(p.latest.text)}` : "No log yet."}</p>
    <div class="proj-links">${tags}</div>
  </div>`;
}

function render() {
  const s = STATE;
  const needs = s.agents.filter((a) => a.health.level !== "ok");
  const up = s.terminals.filter((t) => t.up).length;
  const active = s.projects.filter((p) => /active/.test(p.status)).length;
  $("#summary").innerHTML = [
    `<span class="chip"><span class="dot ${needs.length ? "warn" : "ok"}"></span>${s.agents.length} agents${needs.length ? ` · ${needs.length} need${needs.length > 1 ? "" : "s"} you` : " · all fine"}</span>`,
    `<span class="chip"><span class="dot ${up ? "ok" : "idle"}"></span>${up} of ${s.terminals.length} terminals up</span>`,
    `<span class="chip"><span class="dot ok"></span>${active} active projects</span>`,
    ...s.terminals.filter((t) => t.watch && t.watch.gave_up).map((t) => `<a class="chip" href="#terminals"><span class="dot bad"></span>${esc(t.name)} keeps crashing</a>`),
    ...needs.map((a) => `<span class="chip"><span class="dot ${a.health.level}"></span>${esc(a.name)}: ${esc(a.health.label)}</span>`),
  ].join("");
  $("#updated").textContent = `Updated ${when(s.updated)}`;
  $("#fleet-grid").innerHTML = s.agents.map(botCard).join("");
  renderNews();
  popToasts();

  // keep live previews if the up/down set did not change, so iframes don't reload every poll
  const sig = s.terminals.map((t) => t.id + t.up + t.autostart + JSON.stringify(t.watch)).join();
  if ($("#screens").dataset.sig !== sig) {
    $("#screens").innerHTML = s.terminals.map(screenCard).join("");
    $("#screens").dataset.sig = sig;
  }
  $("#rail-terminals").innerHTML = s.terminals.map((t) => `<a href="${t.up ? "#t/" + t.id : "#terminals"}" data-nav="t/${t.id}"><span class="dot ${t.up ? "ok" : "idle"}"></span>${esc(t.name)}</a>`).join("");
  $("#project-list").innerHTML = s.projects.map(projectRow).join("");
  route();
  if ($("#drawer").open) openAgent($("#drawer").dataset.agent, true);
}

function openAgent(id, keep) {
  const a = STATE.agents.find((x) => x.id === id);
  if (!a) return;
  const t = a.terminal && STATE.terminals.find((x) => x.id === a.terminal);
  const p = STATE.projects.find((x) => x.note === a.project);
  const list = (items) => items && items.length ? `<ul class="d-list">${items.map((i) => `<li>${esc(i)}</li>`).join("")}</ul>` : `<p class="muted">Nothing yet.</p>`;
  $("#drawer-body").innerHTML = `
    <div class="d-head"><div style="width:76px">${robot(a)}</div>
      <div><h2 id="d-name">${esc(a.name)}</h2><p class="muted">${esc(a.role)}</p><p class="mono" style="margin-top:6px">${esc(STATE_WORD[a.state] || a.state)} · ${esc(a.doing)}</p></div>
      <button class="btn btn-ghost" type="button" id="d-close">Close</button></div>
    <div class="d-sec"><div class="d-actions">
      ${t ? (t.up ? `<a class="btn btn-primary" href="#t/${t.id}">Open its terminal</a>` : `<button class="btn btn-primary" type="button" data-start="${t.id}">Start its terminal</button>`) : ""}
      ${p ? `<a class="btn btn-ghost" href="${p.obsidian}">Open project note</a>` : ""}
      <span class="mono muted" style="align-self:center">${esc(a.cadence || "")}</span></div></div>
    ${(() => { const mine = (STATE.news.items || []).filter((e) => e.agent === id).slice(0, 6); return mine.length ? `<div class="d-sec"><h3>Announcements</h3><ol class="news compact">${mine.map(newsRow).join("")}</ol></div>` : ""; })()}
    <div class="d-sec"><h3>Input · ${esc(a.input.summary)}</h3>${list(a.input.items)}</div>
    <div class="d-sec"><h3>Output · ${esc(a.output.summary)}</h3>
      ${a.output.status ? `<p class="note">${esc(a.output.status)}</p>` : ""}
      ${list(a.output.items)}
      ${a.output.note ? `<p class="muted" style="font-size:13px">${esc(a.output.note)}</p>` : ""}
      ${a.output.links && a.output.links.length ? `<div class="d-actions">${a.output.links.map((u, i) => `<a class="tag" href="${esc(u)}" target="_blank" rel="noopener">${icon("youtube")}Posted Short ${i + 1}</a>`).join("")}</div>` : ""}</div>
    <div class="d-sec"><h3>Stats</h3><div class="stats">${a.stats.map((s) => `<div class="stat"><b>${esc(s.value)}</b><span>${esc(s.label)}</span></div>`).join("")}</div>${chart(a.chart)}${meter(a.meter)}</div>
    <div class="d-sec"><h3>Activity</h3>${a.feed && a.feed.length ? `<ul class="feed">${a.feed.map((f) => `<li><time title="${esc(f.t)}">${esc(ago(f.t))}</time><span class="k ${esc(f.kind)}">${esc(f.kind)}</span><span>${f.who ? `<b>${esc(f.who)}</b> · ` : ""}${esc(f.text)}</span></li>`).join("")}</ul>` : `<p class="muted">No activity logged.</p>`}</div>`;
  const d = $("#drawer");
  d.dataset.agent = id;
  if (!keep) markRead(id);
  if (!keep && !d.open) d.showModal();
}

function route() {
  const h = location.hash.slice(1);
  const m = h.match(/^t\/(\w+)$/);
  const t = m && STATE && STATE.terminals.find((x) => x.id === m[1]);
  $("#view-home").hidden = !!t;
  $("#view-terminal").hidden = !t;
  if (t) {
    $("#term-title").textContent = t.name;
    $("#term-url").textContent = t.url;
    $("#term-newtab").href = t.url;
    const f = $("#term-iframe");
    if (f.dataset.src !== t.url) { f.src = t.url; f.dataset.src = t.url; f.title = t.name; }
  }
  document.querySelectorAll("[data-nav]").forEach((a) => a.classList.toggle("on", a.dataset.nav === (h || "fleet")));
}

async function load() {
  try {
    const r = await fetch("/api/state", { cache: "no-store" });
    STATE = await r.json();
    STATE.agents.forEach((a) => { if (a.name) BOT[a.id] = a.name; });
    render();
  } catch (e) {
    $("#updated").textContent = "HQ server not reachable";
  }
}

async function startTerminal(id, btn) {
  btn.disabled = true;
  btn.textContent = "Starting…";
  try {
    await post(`/api/terminal/${id}/start`);
    for (let i = 0; i < 20; i++) {
      await new Promise((r) => setTimeout(r, 1000));
      await load();
      if (STATE.terminals.find((t) => t.id === id).up) return;
    }
    btn.disabled = false;
    btn.textContent = "Still down: try again";
  } catch {
    btn.disabled = false;
    btn.textContent = "Start failed";
  }
}

async function post(url, body) {
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
  return r.json();
}
function msg(id, text) { const el = document.querySelector(`[data-msg="${id}"]`); if (el) el.textContent = text; }

async function stopTerminal(id, btn) {
  btn.disabled = true;
  btn.textContent = "Stopping…";
  const r = await post(`/api/terminal/${id}/stop`).catch(() => ({ ok: false, error: "HQ not reachable" }));
  if (!r.ok) { btn.disabled = false; btn.textContent = "Stop"; msg(id, r.error); return; }
  for (let i = 0; i < 10; i++) {
    await new Promise((res) => setTimeout(res, 700));
    await load();
    if (!STATE.terminals.find((t) => t.id === id).up) return;
  }
}

document.addEventListener("change", async (e) => {
  const al = e.target.closest("[data-alert]");
  if (al) {
    al.disabled = true;
    const r = await post("/api/news/alerts", { agent: al.dataset.alert, on: al.checked }).catch(() => ({ ok: false }));
    al.disabled = false;
    if (!r.ok) { al.checked = !al.checked; $("#news-msg").textContent = "Could not save, try again"; return; }
    STATE.news.alerts[al.dataset.alert] = al.checked;
    $("#news-msg").textContent = `${BOT[al.dataset.alert]}: Windows notifications ${al.checked ? "on" : "off"}. Its announcements still show here.`;
    return;
  }
  const sw = e.target.closest("[data-autostart]");
  if (!sw) return;
  const id = sw.dataset.autostart;
  sw.disabled = true;
  const r = await post(`/api/terminal/${id}/autostart`, { on: sw.checked }).catch(() => ({ ok: false }));
  sw.disabled = false;
  if (!r.ok) { sw.checked = !sw.checked; msg(id, "Could not save, try again"); return; }
  msg(id, sw.checked ? "HQ keeps it running: starts at login, restarts after a crash" : "HQ leaves it alone: no start at login, no restarts");
  const t = STATE.terminals.find((x) => x.id === id);
  if (t) { t.autostart = sw.checked; $("#screens").dataset.sig = STATE.terminals.map((t) => t.id + t.up + t.autostart + JSON.stringify(t.watch)).join(); }
});

document.addEventListener("click", (e) => {
  const stop = e.target.closest("[data-stop]");
  if (stop) { e.preventDefault(); return stopTerminal(stop.dataset.stop, stop); }
  const start = e.target.closest("[data-start]");
  if (start) { e.preventDefault(); e.stopPropagation(); return startTerminal(start.dataset.start, start); }
  if (e.target.closest("#d-close")) return $("#drawer").close();
  const ag = e.target.closest("[data-agent]");
  if (ag && !e.target.closest("#drawer")) return openAgent(ag.dataset.agent);
  if (e.target === $("#drawer")) $("#drawer").close();
  if (e.target.closest("#drawer a[href^='#']")) $("#drawer").close();
});
$("#refresh").addEventListener("click", load);
$("#news-read").addEventListener("click", () => markRead());
$("#news-test").addEventListener("click", async (e) => {
  const btn = e.currentTarget;
  btn.disabled = true;
  const r = await post("/api/news/test").catch(() => ({ ok: false, error: "HQ not reachable" }));
  btn.disabled = false;
  $("#news-msg").textContent = r.ok ? "Sent. Look at the bottom-right corner of your screen." : `Could not send: ${r.error || "unknown error"}`;
});
window.addEventListener("hashchange", route);
load();
setInterval(load, 15000);
