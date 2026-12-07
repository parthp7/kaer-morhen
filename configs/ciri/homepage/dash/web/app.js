// kaer morhen dashboard — proposal 014, phase 3.
// Reads the collector's data/perf.json + data/health.json (every 15 s and when
// the tab regains focus) and the static services.json. No framework, no build.
// Every value from the network goes through esc() before it reaches innerHTML;
// widths are set through the CSSOM because the CSP forbids inline styles.
"use strict";

const POLL_MS = 15000;
const TZ = "Asia/Kolkata";
const state = { perf: null, health: null, services: null, fetchError: null, filter: "" };

// ---- small helpers ----------------------------------------------------------

const $ = (id) => document.getElementById(id);

function esc(v) {
  return String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function bytes(n) {
  if (n == null || isNaN(n)) return "–";
  const u = ["B", "KiB", "MiB", "GiB", "TiB"];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return `${n >= 100 || i === 0 ? Math.round(n) : n.toFixed(1)} ${u[i]}`;
}

function int(n) { return n == null ? "–" : Number(n).toLocaleString("en-IN"); }

function uptime(s) {
  if (s == null) return "–";
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m`;
}

function clockTime(iso, withSeconds) {
  if (!iso) return "–";
  return new Date(iso).toLocaleTimeString("en-GB", { timeZone: TZ, hour: "2-digit", minute: "2-digit", second: withSeconds ? "2-digit" : undefined });
}

function ago(iso) {
  if (!iso) return "never";
  const s = Math.max(0, (Date.now() - Date.parse(iso)) / 1000);
  if (s < 45) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} d ago`;
}

// A source entry → how to present it: fine, stale (old numbers), error (last good numbers + why), missing.
function status(entry) {
  if (!entry) return { cls: "is-error", note: "no data from the collector yet", values: null };
  const age = entry.updated ? (Date.now() - Date.parse(entry.updated)) / 1000 : Infinity;
  if (!entry.ok) return { cls: "is-error", note: `error: ${entry.error}${entry.values ? ` · showing ${ago(entry.updated)}` : ""}`, values: entry.values };
  if (age > entry.stale_after) return { cls: "is-stale", note: `stale · updated ${ago(entry.updated)}`, values: entry.values };
  return { cls: "", note: "", values: entry.values };
}

const src = (file, name) => state[file] && state[file].sources ? state[file].sources[name] : undefined;
const lvl = (l) => (l === "good" || l === "warn" || l === "bad" ? `lvl-${l}` : "lvl-none");
// Card-level colour: an error is red, merely stale data is amber, else the data's own level.
const cardLevel = (st, level) => (st.cls === "is-error" ? "bad" : st.cls === "is-stale" ? "warn" : level);

// ---- performance ----------------------------------------------------------

function meter(label, pct, detail, level) {
  const p = pct == null ? 0 : Math.max(0, Math.min(100, pct));
  return `<div class="metric">
    <div class="metric-row"><span class="label">${esc(label)}</span><span class="mono">${esc(detail)}</span></div>
    <div class="bar ${lvl(level)}" role="meter" aria-label="${esc(label)}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${p}"><span data-pct="${p}"></span></div>
  </div>`;
}

function perfCard({ name, sub, href, st, uptimeText, uptimeLevel, metrics, footL, footR }) {
  const title = href ? `<a href="${esc(href)}">${esc(name)}</a>` : esc(name);
  return `<article class="card perf ${st.cls}">
    <div class="perf-head">
      <div class="perf-title"><h3>${title}</h3><span class="muted small" title="${esc(sub)}">${esc(sub)}</span></div>
      <span class="uptime ${lvl(uptimeLevel)}"><span class="dot" aria-hidden="true"></span>${esc(uptimeText)}</span>
    </div>
    ${st.note ? `<div class="note">${esc(st.note)}</div>` : ""}
    <div class="body">${metrics.join("")}</div>
    <div class="perf-foot"><span>${esc(footL)}</span><span class="mono">${esc(footR)}</span></div>
  </article>`;
}

function nodeCard(name, sub) {
  const st = status(src("perf", name));
  const v = st.values || {};
  const L = v.levels || {};
  return perfCard({
    name, sub, href: `https://${name}.kaermorhen.fyi`, st,
    uptimeText: st.values ? uptime(v.uptime_s) : "–",
    uptimeLevel: cardLevel(st, v.level),
    metrics: [
      meter("CPU", v.cpu_pct, v.cpu_pct == null ? "–" : `${v.cpu_pct}%`, L.cpu),
      meter("Memory", v.mem_pct, `${bytes(v.mem_used)} / ${bytes(v.mem_total)}`, L.mem),
      meter("Root disk", v.disk_pct, `${bytes(v.disk_used)} / ${bytes(v.disk_total)}`, L.disk),
    ],
    footL: v.vms ? `${v.vms.running}/${v.vms.total} VMs · ${v.lxc.running}/${v.lxc.total} LXCs` : "",
    footR: v.version ? `PVE ${v.version}` : "",
  });
}

function ciriCard() {
  const st = status(src("perf", "ciri"));
  const v = st.values || {};
  const L = v.levels || {};
  const data = (v.disks || []).find((d) => d.label === "/data") || {};
  const docker = (src("health", "docker") || {}).values;
  return perfCard({
    name: "ciri", sub: "Docker VM 150", st,
    uptimeText: st.values ? uptime(v.uptime_s) : "–",
    uptimeLevel: cardLevel(st, v.level),
    metrics: [
      meter("CPU", v.cpu_pct, v.cpu_pct == null ? "–" : `${v.cpu_pct}%`, L.cpu),
      meter("Memory", v.mem_pct, `${bytes(v.mem_used)} / ${bytes(v.mem_total)}`, L.mem),
      meter("/data", data.pct, `${bytes(data.used)} / ${bytes(data.total)}`, data.level),
    ],
    footL: "docker",
    footR: docker ? `${docker.running}/${docker.total} containers` : "",
  });
}

function storageCard() {
  const media = status(src("perf", "media_share"));
  const pbs = status(src("perf", "pbs_datastore"));
  const ciri = status(src("perf", "ciri"));
  const m = media.values || {}, p = pbs.values || {};
  const scratch = ((ciri.values || {}).disks || []).find((d) => d.label === "/mnt/torrents") || {};
  const worstCls = [media, pbs].map((s) => s.cls).find(Boolean) || "";
  const notes = [media.note && `media: ${media.note}`, pbs.note && `PBS: ${pbs.note}`].filter(Boolean).join(" · ");
  const shareText = m.state && m.state !== "ok" ? m.state : `${bytes(m.avail)} free`;
  return perfCard({
    name: "Storage", sub: "media share · scratch · backups", st: { cls: worstCls, note: notes },
    uptimeText: m.state || "–",
    uptimeLevel: m.state === "ok" ? "good" : "bad",
    metrics: [
      meter("Media share (NFS)", m.pct, m.pct == null ? shareText : `${m.pct}% · ${shareText}`, m.level),
      meter("Scratch (torrents)", scratch.pct, `${bytes(scratch.used)} / ${bytes(scratch.total)}`, scratch.level),
      meter(`PBS datastore${p.store ? ` (${p.store})` : ""}`, p.pct, `${bytes(p.used)} / ${bytes(p.total)}`, p.level),
    ],
    footL: "NFS from geralt",
    footR: m.pct == null ? "" : `share ${m.pct}% used`,
  });
}

function renderPerf() {
  $("perf").innerHTML = [
    nodeCard("geralt", "Proxmox node · ciri, Kuma, Pi-hole 1"),
    nodeCard("yennefer", "Proxmox node · PBS, Pi-hole 2, proxy, Beszel, Pulse"),
    ciriCard(),
    storageCard(),
  ].join("");
  const gen = state.perf && state.perf.generated;
  $("perf-age").textContent = gen ? `collector ${clockTime(gen, true)}` : "";
}

// ---- health -------------------------------------------------------------------

function tile({ label, href, st, value, sub, level }) {
  const tag = href ? "a" : "div";
  const attrs = href ? ` href="${esc(href)}"` : "";
  return `<${tag} class="card tile ${st.cls} ${lvl(cardLevel(st, level))}"${attrs}>
    <span class="tile-head"><span class="dot" aria-hidden="true"></span>${esc(label)}</span>
    <span class="tile-value body">${esc(value)}</span>
    <span class="tile-sub">${esc(st.note || sub)}</span>
  </${tag}>`;
}

function renderHealth() {
  const out = [];
  let st = status(src("health", "kuma")), v = st.values || {};
  out.push(tile({
    label: "Uptime Kuma", href: "https://kuma.kaermorhen.fyi", st, level: v.level,
    value: st.values ? `${v.up} / ${v.total}` : "–",
    sub: v.down ? `down: ${(v.down_names || []).join(", ")}` : v.pending ? `${v.pending} pending` : "monitors up",
  }));

  st = status(src("health", "backups")); v = st.values || {};
  out.push(tile({
    label: "Backups", href: "https://pbs.kaermorhen.fyi", st, level: v.level,
    value: v.last_backup ? clockTime(v.last_backup) : "none",
    sub: v.failed_24h ? `${v.failed_24h} failed in 24 h` : `${v.backups_24h ?? 0} in 24 h · ${v.last_status || "–"}`,
  }));

  st = status(src("health", "updates")); v = st.values || {};
  out.push(tile({
    label: "Pending updates", href: "https://olivetin.kaermorhen.fyi", st, level: v.level,
    value: st.values ? int(v.pending_total) : "–",
    sub: (v.failed_hosts || []).length ? `check failed: ${v.failed_hosts.join(", ")}`
      : `packages · checked ${ago((src("health", "updates") || {}).updated)}`,
  }));

  st = status(src("health", "pihole")); v = st.values || {};
  out.push(tile({
    label: "Pi-hole", href: "https://pihole-1.kaermorhen.fyi", st, level: v.level,
    value: st.values ? `${v.pct_blocked}%` : "–",
    sub: `of ${int(v.queries)} queries blocked`,
  }));

  st = status(src("health", "qbit_move")); v = st.values || {};
  out.push(tile({
    label: "qBit move", href: "https://qbit.kaermorhen.fyi", st, level: v.level,
    value: v.moving ? `${v.moving} moving` : st.values ? "idle" : "–",
    sub: v.moving ? `${v.current} · ${v.pct}%` : "scratch → media share",
  }));

  st = status(src("health", "docker"));
  const cs = (st.values || {}).containers || {};
  const vpns = ["gluetun", "manga-gluetun", "book-gluetun"];
  const bad = vpns.filter((n) => !cs[n] || cs[n].state !== "running" || cs[n].health === "unhealthy");
  out.push(tile({
    label: "VPN egress", st, level: bad.length ? "bad" : "good",
    value: st.values ? (bad.length ? "down" : "up") : "–",
    sub: bad.length ? `down: ${bad.join(", ")}` : "gluetun · manga · book",
  }));

  $("health").innerHTML = out.join("");
}

// ---- services -------------------------------------------------------------------

function containerState(name) {
  if (!name) return { text: "", level: null };
  const d = (src("health", "docker") || {}).values;
  if (!d) return { text: "", level: null };
  const c = d.containers[name];
  if (!c) return { text: "missing", level: "bad" };
  if (c.state !== "running") return { text: c.state, level: "bad" };
  if (c.health === "unhealthy") return { text: "unhealthy", level: "bad" };
  if (c.health === "starting") return { text: "starting", level: "warn" };
  return { text: c.health || "running", level: "good" };
}

function renderServices() {
  if (!state.services) return;
  const q = state.filter.trim().toLowerCase();
  let shown = 0;
  const html = state.services.groups.map((g) => {
    const rows = g.items.map((it) => {
      const cs = containerState(it.container);
      const match = !q || `${it.name} ${it.desc}`.toLowerCase().includes(q);
      if (match) shown++;
      const tag = it.href ? "a" : "div";
      const attrs = it.href ? ` href="${esc(it.href)}"` : "";
      return `<${tag} class="row"${attrs}${match ? "" : " hidden"}>
        <span class="mono-tile" aria-hidden="true">${esc(it.mono)}</span>
        <span class="row-text"><span class="row-name">${esc(it.name)}</span><span class="row-desc">${esc(it.desc)}</span></span>
        <span class="row-metric ${cs.level === "good" ? "" : lvl(cs.level)}">${esc(cs.text)}</span>
        <span class="dot ${lvl(cs.level)}" aria-hidden="true"></span>
      </${tag}>`;
    });
    const any = !q || g.items.some((it) => `${it.name} ${it.desc}`.toLowerCase().includes(q));
    return `<div class="card group"${any ? "" : " hidden"}>
      <div class="group-head"><h3>${esc(g.name)}</h3><span class="muted small">${g.items.length} services</span></div>
      ${rows.join("")}
    </div>`;
  });
  $("services").innerHTML = html.join("");
  $("filter-note").textContent = q ? (shown ? `${shown} match${shown === 1 ? "" : "es"}` : "no matches") : "";
}

// ---- header summary + banner ------------------------------------------------

function renderSummary() {
  const el = $("summary");
  const items = state.services ? state.services.groups.flatMap((g) => g.items).filter((i) => i.container) : [];
  const states = items.map((i) => containerState(i.container));
  const failing = ["perf", "health"].flatMap((f) =>
    Object.entries((state[f] || {}).sources || {}).filter(([, e]) => !e.ok).map(([n]) => n));
  if (!states.length || !states[0].text) {
    el.className = "pill lvl-none";
    el.lastElementChild.textContent = state.fetchError ? "no data" : "loading…";
    return;
  }
  const down = states.filter((s) => s.level === "bad").length;
  const up = states.length - down;
  const level = down || failing.length ? (down ? "bad" : "warn") : "good";
  el.className = `pill ${lvl(level)}`;
  el.lastElementChild.textContent =
    `${up} up` + (down ? ` · ${down} down` : "") + (failing.length ? ` · ${failing.length} source${failing.length > 1 ? "s" : ""} failing` : "");
}

function renderBanner() {
  const b = $("banner");
  if (state.fetchError) {
    b.hidden = false;
    b.textContent = `Can't reach the collector's data (${state.fetchError}). Showing what was last loaded.`;
  } else {
    b.hidden = true;
  }
}

function applyWidths() {
  document.querySelectorAll("[data-pct]").forEach((el) => { el.style.width = `${el.dataset.pct}%`; });
}

function render() {
  renderPerf();
  renderHealth();
  renderServices();
  renderSummary();
  renderBanner();
  applyWidths();
  const g = state.health && state.health.generated;
  $("foot").textContent = `kaer morhen · data ${g ? clockTime(g, true) : "–"} IST · refreshes every 15 s`;
}

// ---- data ------------------------------------------------------------------

async function getJSON(path) {
  const r = await fetch(path, { cache: "no-store", credentials: "same-origin" });
  if (!r.ok) throw new Error(`${path}: HTTP ${r.status}`);
  return r.json();
}

let inflight = false;
async function load() {
  if (inflight) return;
  inflight = true;
  try {
    const [perf, health] = await Promise.all([getJSON("data/perf.json"), getJSON("data/health.json")]);
    state.perf = perf;
    state.health = health;
    state.fetchError = null;
  } catch (e) {
    state.fetchError = e.message || String(e);
  } finally {
    inflight = false;
    render();
  }
}

// ---- chrome: clock, theme, filter ----------------------------------------------

function tickClock() {
  const now = new Date();
  const d = now.toLocaleDateString("en-GB", { timeZone: TZ, weekday: "short", day: "numeric", month: "short" });
  const t = now.toLocaleTimeString("en-GB", { timeZone: TZ, hour: "2-digit", minute: "2-digit" });
  const el = $("clock");
  el.textContent = `${d} · ${t} IST`;
  el.dateTime = now.toISOString();
}

function syncToggleLabel() {
  const dark = document.documentElement.getAttribute("data-theme") === "dark";
  $("theme-toggle").setAttribute("aria-label", dark ? "Switch to light mode" : "Switch to dark mode");
}

function initTheme() {
  syncToggleLabel();
  $("theme-toggle").addEventListener("click", () => {
    const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    try { localStorage.setItem("dash-theme", next); } catch (e) { /* private mode: session only */ }
    syncToggleLabel();
  });
}

function initFilter() {
  const input = $("filter");
  input.addEventListener("input", () => { state.filter = input.value; renderServices(); });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { input.value = ""; state.filter = ""; renderServices(); }
    if (e.key === "Enter") {
      const first = document.querySelector("#services a.row:not([hidden])");
      if (first) window.location.href = first.href;
    }
  });
}

async function init() {
  initTheme();
  initFilter();
  tickClock();
  setInterval(tickClock, 10000);
  try {
    state.services = await getJSON("services.json");
  } catch (e) {
    state.fetchError = e.message || String(e);
  }
  await load();
  setInterval(() => { if (!document.hidden) load(); }, POLL_MS);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
}

init();
