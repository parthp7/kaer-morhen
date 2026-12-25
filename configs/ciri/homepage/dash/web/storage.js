// kaer morhen storage page — proposal 021.
// Reads data/storage.json: one tree, Lab → host → disk → volume → folder. Each
// byte sits under the disk that stores it; NFS and virtiofs views are only a
// `via` note, so nothing is counted twice. Names come from file systems, so
// they are only ever written with textContent.
"use strict";

const CATS = { lib: "Libraries", bak: "Backups", guest: "VMs and containers", sys: "System" };
const STALE_MS = 36 * 3600 * 1000;           // nightly scan + half a day
const GAP = 2, HEAD = 24;
const $ = (id) => document.getElementById(id);
let data = null, path = [], tiles = [];

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}
function button(cls, onClick) {
  const b = el("button", cls);
  b.type = "button";
  b.addEventListener("click", onClick);
  return b;
}
function bytes(n) {
  const u = ["B", "KiB", "MiB", "GiB", "TiB"];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return `${n >= 100 || i === 0 ? Math.round(n) : n.toFixed(1)} ${u[i]}`;
}
function share(part, whole) {
  const p = whole ? (100 * part) / whole : 0;
  return p > 0 && p < 1 ? "<1%" : `${Math.round(p)}%`;
}

// ---- tree -------------------------------------------------------------------

// Walk names from the root. Stops at the first name that no longer exists, so
// an old bookmark opens the nearest surviving parent.
function walk(names) {
  const chain = [data.tree];
  for (const n of names) {
    const next = (chain[chain.length - 1].c || []).find((x) => x.n === n);
    if (!next) break;
    chain.push(next);
  }
  return chain;
}
const catOf = (chain) => chain.reduce((c, n) => n.cat || c, null);
const sum = (list) => list.reduce((t, x) => t + x.s, 0);

function hasCat(node) { return !!node.cat || (!node.inner && (node.c || []).some(hasCat)); }
function byCat(node, inherited, out) {
  const cat = node.cat || inherited;
  const split = node.inner ? [] : (node.c || []).filter(hasCat);
  split.forEach((k) => byCat(k, cat, out));
  const own = node.s - sum(split);
  if (own > 0) out[cat || "sys"] = (out[cat || "sys"] || 0) + own;
  return out;
}

function go(names, scroll) {
  const hash = names.map(encodeURIComponent).join("/");
  if (location.hash.slice(1) === hash) renderExplorer();
  else location.hash = hash;
  if (scroll) $("explorer").scrollIntoView({ block: "start" });
}
function readHash() {
  let names = [];
  try { names = location.hash.slice(1).split("/").filter(Boolean).map(decodeURIComponent); } catch (e) { /* malformed link: start at the top */ }
  path = walk(names).slice(1).map((n) => n.n);
}

// ---- summary, findings, disks ------------------------------------------------

function segments(bar, node) {
  const cats = byCat(node, null, {});
  bar.replaceChildren();
  for (const k of Object.keys(CATS)) {
    if (!cats[k]) continue;
    const s = el("span", `cat-${k}`);
    s.style.width = `${(100 * cats[k]) / node.cap}%`;
    bar.append(s);
  }
  bar.append(el("span", "cat-free"));
  const free = node.cap - node.s;
  bar.setAttribute("role", "img");
  bar.setAttribute("aria-label", [...Object.keys(CATS).filter((k) => cats[k]).map((k) => `${CATS[k]} ${bytes(cats[k])}`), `Free ${bytes(free)}`].join(", "));
  return { cats, free };
}

function renderTotal() {
  const t = data.tree;
  $("total-used").textContent = bytes(t.s);
  $("total-cap").textContent = `used of ${bytes(t.cap)} across ${t.c.reduce((n, h) => n + h.c.length, 0)} disks`;
  const { cats, free } = segments($("total-bar"), t);
  const item = (cls, name, size) => {
    const li = el("li");
    li.append(el("span", `key cat-${cls}`), el("span", null, name), el("span", "muted", bytes(size)));
    return li;
  };
  $("legend").replaceChildren(...Object.keys(CATS).map((k) => item(k, CATS[k], cats[k] || 0)), item("free", "Free", free));
}

function renderFindings() {
  const list = data.findings || [];
  $("find-section").hidden = !list.length;
  $("findings").replaceChildren(...list.map((f) => {
    const b = button("finding", () => go(f.path, true));
    const t = el("span", "finding-text");
    t.append(el("b", null, f.title), el("span", "muted small", f.text));
    b.append(el("span", `dot ${f.level === "warn" ? "lvl-warn" : "lvl-none"}`), t, el("span", "mono small", bytes(f.size)));
    return b;
  }));
}

function renderDisks() {
  $("disks").replaceChildren(...data.tree.c.flatMap((h) => h.c.map((d) => {
    const b = button("card disk", () => go([h.n, d.n], true));
    const top = el("span", "disk-top");
    top.append(el("b", null, d.n), el("span", "muted small", h.n));
    const bar = el("span", "seg");
    segments(bar, d);
    const foot = el("span", "disk-top small");
    foot.append(el("span", "mono", `${bytes(d.s)} / ${bytes(d.cap)}`), el("span", "muted", `${share(d.s, d.cap)} used`));
    b.append(top, el("span", "muted small", `${d.model} · ${d.media}`), bar, foot);
    return b;
  })));
}

// ---- treemap ----------------------------------------------------------------

// Squarified layout (Bruls, Huizing, van Wijk): items sorted large → small.
function squarify(items, x, y, w, h) {
  const out = [], total = sum(items);
  if (!total || w <= 0 || h <= 0) return out;
  const scale = (w * h) / total;
  let rest = items.filter((i) => i.s > 0).map((i) => ({ i, a: i.s * scale }));
  const worst = (row, side) => {
    const s = row.reduce((t, r) => t + r.a, 0);
    return Math.max((side * side * row[0].a) / (s * s), (s * s) / (side * side * row[row.length - 1].a));
  };
  while (rest.length) {
    const side = Math.min(w, h);
    let n = 1;
    while (n < rest.length && worst(rest.slice(0, n + 1), side) <= worst(rest.slice(0, n), side)) n++;
    const row = rest.slice(0, n), thick = row.reduce((t, r) => t + r.a, 0) / side;
    let pos = 0;
    for (const r of row) {
      const len = r.a / thick;
      out.push(w >= h ? { item: r.i, x, y: y + pos, w: thick, h: len } : { item: r.i, x: x + pos, y, w: len, h: thick });
      pos += len;
    }
    if (w >= h) { x += thick; w -= thick; } else { y += thick; h -= thick; }
    rest = rest.slice(n);
  }
  return out;
}

const bigFirst = (list) => [...list].sort((a, b) => b.s - a.s);

function addCell(r, node, names, cat, nested, whole) {
  const w = r.w - GAP, h = r.h - GAP;
  if (w < 2 || h < 2) return;
  const drill = !!node.c;
  const c = drill ? button("cell", () => go(names)) : el("div", "cell");
  c.classList.add(`cat-${cat || "sys"}`);
  if (nested) c.classList.add("parent");
  Object.assign(c.style, { left: `${r.x}px`, top: `${r.y}px`, width: `${w}px`, height: `${h}px` });
  if (w > 54 && h > 24) {
    c.classList.add("labelled");
    c.append(el("span", null, node.n));
    if (nested) c.firstChild.append(" ", el("span", "cell-size", bytes(node.s)));
    else if (h > 42) c.append(el("span", "cell-size", bytes(node.s)));
  }
  if (drill) c.setAttribute("aria-label", `${node.n}, ${bytes(node.s)}`);
  if (names.length > path.length + 1) c.tabIndex = -1;     // the table is the keyboard route
  c.addEventListener("pointermove", (e) => showTip(e.clientX, e.clientY, node, whole));
  c.addEventListener("pointerleave", hideTip);
  c.addEventListener("focus", () => { const b = c.getBoundingClientRect(); showTip(b.left + 12, b.top + 12, node, whole); });
  c.addEventListener("blur", hideTip);
  const top = names[path.length];
  c.addEventListener("pointerenter", () => mark(top, true));
  c.addEventListener("pointerleave", () => mark(top, false));
  $("map").append(c);
  tiles.push({ top, el: c, first: names.length === path.length + 1 });
}

function mark(name, on) {
  document.querySelectorAll("#rows tr").forEach((tr) => tr.classList.toggle("hot", on && tr.dataset.name === name));
}
function markTile(name, on) {
  tiles.forEach((t) => { if (t.first) t.el.classList.toggle("hot", on && t.top === name); });
}

function showTip(x, y, node, whole) {
  const t = $("tip");
  t.replaceChildren(el("b", null, bytes(node.s)), el("span", null, node.n), el("div", "muted", `${share(node.s, whole)} of this view`));
  t.hidden = false;
  const r = t.getBoundingClientRect();
  t.style.left = `${Math.max(8, Math.min(x + 14, innerWidth - r.width - 8))}px`;
  t.style.top = `${y + 14 + r.height > innerHeight ? y - r.height - 10 : y + 14}px`;
}
function hideTip() { $("tip").hidden = true; }

function renderExplorer() {
  hideTip();
  const chain = walk(path), node = chain[chain.length - 1], cat = catOf(chain);
  const free = node.cap && $("show-free").checked ? Math.max(0, node.cap - node.s) : 0;
  const kids = bigFirst(node.c || []);
  const items = free ? bigFirst([...kids, { n: "Free", s: free, free: true }]) : kids;
  const whole = sum(items);

  $("crumbs").replaceChildren(...chain.flatMap((n, i) => {
    const b = button("", () => go(path.slice(0, i)));
    b.textContent = n.n;
    if (i === chain.length - 1) b.setAttribute("aria-current", "location");
    return i ? [el("span", null, "/"), b] : [b];
  }));

  const facts = [`${bytes(node.s)} on disk`];
  if (node.cap) facts.push(`${bytes(node.cap)} ${node.k === "volume" || node.k === "LXC" ? "maximum" : "capacity"}`);
  if (node.k && !["host", "lab", "disk", "rest"].includes(node.k)) facts.push(node.k);
  if (node.via) facts.push(node.via);
  $("here").replaceChildren(el("p", null, facts.join(" · ")));
  if (node.note) $("here").append(el("p", "muted small", node.note));

  const map = $("map");
  map.replaceChildren();
  tiles = [];
  if (!items.length) map.append(el("div", "empty", "Nothing larger than 50 MiB to break down here."));
  for (const r of squarify(items, 0, 0, map.clientWidth + GAP, map.clientHeight + GAP)) {
    const k = r.item, kc = k.free ? "free" : k.cat || cat;
    const nested = !!k.c && r.w > 90 && r.h > 70;
    addCell(r, k, [...path, k.n], kc, nested, whole);
    if (!nested) continue;
    for (const s of squarify(bigFirst(k.c), r.x + 4, r.y + HEAD, r.w - GAP - 6, r.h - GAP - HEAD - 2)) {
      addCell(s, s.item, [...path, k.n, s.item.n], s.item.cat || kc, false, sum(k.c));
    }
  }

  $("rows").replaceChildren(...items.map((k) => {
    const tr = el("tr"), name = el("div", "name");
    tr.dataset.name = k.n;
    const mixed = !k.cat && !cat && !k.free;
    if (!mixed) name.append(el("span", `key cat-${k.free ? "free" : k.cat || cat}`));
    if (k.c) { const b = button("", () => go([...path, k.n])); b.textContent = k.n; name.append(b); }
    else name.append(el("span", null, k.n));
    const td = el("td");
    td.append(name);
    if (k.note && !k.c) td.append(el("div", "muted small", k.note));
    tr.append(td, el("td", "num", bytes(k.s)), el("td", "num", share(k.s, whole)));
    tr.addEventListener("pointerenter", () => markTile(k.n, true));
    tr.addEventListener("pointerleave", () => markTile(k.n, false));
    return tr;
  }));
}

// ---- data and chrome ----------------------------------------------------------

function renderStatus() {
  const age = Date.now() - Date.parse(data.generated);
  const failed = Object.entries(data.hosts || {}).filter(([, h]) => !h.ok).map(([n]) => n);
  const when = new Date(data.generated).toLocaleString("en-GB", { timeZone: "Asia/Kolkata", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  const msg = [];
  if (data.sample) msg.push("Prototype: a one-time scan, not live data.");
  if (failed.length) msg.push(`The last scan failed on ${failed.join(", ")}. Showing its previous figures.`);
  if (!data.sample && age > STALE_MS) msg.push(`These figures are from ${when}. The nightly scan has not run since.`);
  $("banner").hidden = !msg.length;
  $("banner").textContent = msg.join(" ");
  $("summary").className = `pill ${failed.length || (!data.sample && age > STALE_MS) ? "lvl-warn" : "lvl-good"}`;
  $("summary").lastElementChild.textContent = `scanned ${when}`;
}

function initTheme() {
  const b = $("theme-toggle"), root = document.documentElement;
  const label = () => b.setAttribute("aria-label", root.dataset.theme === "dark" ? "Switch to light mode" : "Switch to dark mode");
  label();
  b.addEventListener("click", () => {
    root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
    try { localStorage.setItem("dash-theme", root.dataset.theme); } catch (e) { /* private mode: session only */ }
    label();
  });
}

async function init() {
  initTheme();
  try {
    const r = await fetch("data/storage.json", { cache: "no-store", credentials: "same-origin" });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    data = await r.json();
    if (data.schema !== 1) throw new Error(`unknown schema ${data.schema}`);
  } catch (e) {
    $("banner").hidden = false;
    $("banner").textContent = `Can't load the storage scan (${e.message}).`;
    $("summary").lastElementChild.textContent = "no data";
    return;
  }
  renderStatus(); renderTotal(); renderFindings(); renderDisks();
  readHash(); renderExplorer();
  window.addEventListener("hashchange", () => { readHash(); renderExplorer(); });
  $("show-free").addEventListener("change", renderExplorer);
  let w = innerWidth;
  window.addEventListener("resize", () => { if (innerWidth !== w) { w = innerWidth; renderExplorer(); } });
}

init();
