"use strict";
/* Imaging database: renders cache/data.json (written by `python -m photonlog build`).
   All totals are added up here from per-night sessions, so every sidebar filter recomputes them. */
(() => {
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  // ---------- formatting ----------
  const nf1 = new Intl.NumberFormat(undefined, { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  const nf0 = new Intl.NumberFormat(undefined, { maximumFractionDigits: 0 });
  const hrs = (sec) => nf1.format(sec / 3600);
  const int = (n) => nf0.format(n);
  const dur = (sec) => (sec >= 3600 ? `${nf1.format(sec / 3600)} h` : sec > 0 ? `${Math.max(1, Math.round(sec / 60))} min` : "—");
  const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const MONTH = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  const WD = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const parseDay = (iso) => { const [y, m, d] = iso.split("-").map(Number); return new Date(y, m - 1, d); };
  const fmtDay = (iso) => { const d = parseDay(iso); return `${MON[d.getMonth()]} ${d.getDate()}`; };
  const fmtDayYear = (iso) => { const d = parseDay(iso); return `${d.getDate()} ${MON[d.getMonth()]} ${d.getFullYear()}`; };
  /** Nights as a span: "Sep 11", "Sep 11 – Oct 12". */
  const nightRange = (a, b) => (!a || !b || a === b ? fmtDay(b || a) : `${fmtDay(a)} – ${fmtDay(b)}`);
  // when a processed image was made (the version's own date is its stack's newest night)
  const madeDay = (v) => (v.made ? v.made.slice(0, 10) : v.date);
  const hhmm = (iso) => (iso ? iso.slice(11, 16) : "");
  const yearsLabel = (set) => {
    const ys = [...set].sort();
    return ys.join(", ");
  };

  const CATEGORIES = ["Galaxy", "Emission Nebula", "Reflection Nebula", "Planetary Nebula", "Dark Nebula",
    "Supernova Remnant", "Star Cluster", "Star", "Solar System", "Satellite", "Wide Field", "Other"];
  const CAT_VAR = {
    "Galaxy": "--type-galaxy", "Emission Nebula": "--type-emission", "Reflection Nebula": "--type-reflection",
    "Planetary Nebula": "--type-planetary", "Dark Nebula": "--type-dark", "Supernova Remnant": "--type-snr",
    "Star Cluster": "--type-cluster", "Star": "--type-star", "Solar System": "--type-solar", "Satellite": "--type-satellite",
    "Wide Field": "--type-wide", "Other": "--type-other",
  };
  const catColor = (c) => `var(${CAT_VAR[c] || "--type-other"})`;
  const FILTER_SHORT = { IRCUT: "IR-cut", LP: "LP", none: "No filter" };

  // ---------- state ----------
  let DATA = null;
  let T = {};          // targets by key (also the ones cut out of plate-solved frames)
  let S = [];          // sessions (one per target per night)
  let V = [];          // copies of a frame target's sessions under each crop shown from it: cards and filters only, never totals
  const VIEWS = ["targets", "timeline", "stats", "solve"];
  const state = { view: "targets", q: "", year: "all", cat: "all", site: "all", filter: "all", sort: "hours" };
  const store = {
    get(k) { try { return localStorage.getItem("explorer." + k); } catch { return null; } },
    set(k, v) { try { localStorage.setItem("explorer." + k, v); } catch { /* private window */ } },
  };
  state.view = VIEWS.includes(store.get("view")) ? store.get("view") : "targets";
  // the sidebar's Year, Object type, Location and Filter lists fold to their heading (and the choice made in it)
  const folded = new Set((store.get("folded") || "").split(",").filter(Boolean));
  const applyFolds = () => document.querySelectorAll("[data-fold-section]").forEach((sec) => {
    const on = folded.has(sec.dataset.foldSection);
    sec.classList.toggle("folded", on);
    sec.querySelector("[data-fold]").setAttribute("aria-expanded", String(!on));
  });
  applyFolds();
  const shownCrop = (t) => t.crop?.visibility === "show";
  const listed = (t) => !t.crop || shownCrop(t);     // hidden crops only live in the Universe view
  state.sort = store.get("sort") || "hours";
  state.mainOnly = store.get("mainOnly") === "1";   // hide the targets cut out of another one's frame
  state.layout = store.get("layout") === "list" ? "list" : "grid";   // the Targets view as cards or as rows
  const cropPool = () => (state.mainOnly ? [] : V);

  const norm = (s) => String(s || "").toLowerCase().replace(/[^a-z0-9]/g, "");
  const siteOf = (s) => s.site || "unknown";
  const filtersOf = (s) => (s.filters.length ? s.filters.map((f) => f.code) : ["none"]);

  function siteLabel(key) {
    if (key === "unknown") return "No GPS position";
    const site = DATA.sites[key];
    return site ? site.name : key;
  }
  // EQMODE in the files: how the scope was set up that night
  const MOUNT_WORDS = { "EQ": "Equatorial (EQ) mode", "Alt-az": "Alt-az mode" };

  function sessionPlace(s) {
    if (s.site) return siteLabel(s.site);
    return s.gps ? `${s.gps[0].toFixed(2)}°, ${s.gps[1].toFixed(2)}°` : "—";
  }

  function matchesQuery(t) {
    if (!state.q) return true;
    const q = state.q.toLowerCase().trim();
    return t._search.includes(q) || t._searchFlat.includes(norm(q));
  }

  function passes(s, skip) {
    const t = T[s.target];
    if (skip !== "year" && state.year !== "all" && s.date.slice(0, 4) !== state.year) return false;
    if (skip !== "cat" && state.cat !== "all" && t.category !== state.cat) return false;
    if (skip !== "site" && state.site !== "all" && siteOf(s) !== state.site) return false;
    if (skip !== "filter" && state.filter !== "all" && !filtersOf(s).includes(state.filter)) return false;
    if (skip !== "q" && !matchesQuery(t)) return false;
    return true;
  }

  // Hours and frames of a session; with a filter selected, only the frames taken through it.
  function metric(s) {
    if (state.filter !== "all" && state.filter !== "none") {
      const f = s.filters.find((x) => x.code === state.filter);
      if (f) return { seconds: f.seconds, frames: f.frames };
    }
    return { seconds: s.seconds, frames: s.frames };
  }

  function aggregate(sessions, useMetric = true) {
    const out = {};
    for (const s of sessions) {
      const a = out[s.target] ||= { seconds: 0, frames: 0, nights: new Set(), years: new Set(), first: s.date, last: s.date };
      const m = useMetric ? metric(s) : s;
      a.seconds += m.seconds;
      a.frames += m.frames;
      a.nights.add(s.date);
      a.years.add(s.date.slice(0, 4));
      if (s.date < a.first) a.first = s.date;
      if (s.date > a.last) a.last = s.date;
    }
    return out;
  }

  // ---------- tooltip ----------
  const tip = $("#tip");
  let tipOwner = null;
  function showTip(html, x, y, owner) {
    tip.innerHTML = html;
    tip.hidden = false;
    tipOwner = owner;
    const r = tip.getBoundingClientRect();
    let left = x + 14, top = y + 14;
    if (left + r.width > innerWidth - 8) left = x - r.width - 14;
    if (top + r.height > innerHeight - 8) top = y - r.height - 14;
    tip.style.left = `${Math.max(8, left)}px`;
    tip.style.top = `${Math.max(8, top)}px`;
  }
  function hideTip(owner) { if (!owner || tipOwner === owner) { tip.hidden = true; tipOwner = null; } }
  document.addEventListener("mousemove", (e) => {
    const el = e.target.closest?.("[data-tip]");
    if (el) showTip(el.dataset.tip, e.clientX, e.clientY, "data");
    else hideTip("data");
  });

  // ---------- header ----------
  function renderHeader() {
    const m = DATA.meta;
    document.title = m.title || "Imaging Database";
    $("#title").textContent = m.title || "Imaging Database";
    $("#eyebrow").textContent = m.eyebrow || "";
    $("#subline").textContent = m.subtitle || "";
    $("#chartHeadline").innerHTML = m.tagline || "";   // from your own config file
    const total = S.reduce((n, s) => n + s.seconds, 0);
    const pills = [
      [hrs(total), "Hours"],
      [int(S.reduce((n, s) => n + s.frames, 0)), "Subframes"],
      [int(Object.values(T).filter(listed).length), "Targets"],
      [int(new Set(S.map((s) => s.date)).size), "Nights"],
    ];
    $("#statRow").innerHTML = pills.map(([v, k]) =>
      `<div class="stat-pill"><span class="stat-pill-val">${v}</span><span class="stat-pill-key">${k}</span></div>`).join("");
    const g = new Date(m.generated);
    $("#scanInfo").textContent = isNaN(g) ? "" : `Scanned ${g.getDate()} ${MON[g.getMonth()]}, ${String(g.getHours()).padStart(2, "0")}:${String(g.getMinutes()).padStart(2, "0")}`;
  }

  // ---------- cumulative chart ----------
  function niceStep(range, count) {
    const raw = range / count;
    const mag = 10 ** Math.floor(Math.log10(raw));
    const n = raw / mag;
    return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10) * mag;
  }

  function timeTicks(d0, d1, width) {
    const maxN = Math.max(2, Math.floor(width / 84));
    const days = (d1 - d0) / 864e5;
    const options = [["day", 1], ["day", 2], ["day", 7], ["day", 14], ["month", 1], ["month", 2], ["month", 3],
      ["month", 6], ["year", 1], ["year", 2], ["year", 5], ["year", 10]];
    const approx = { day: 1, month: 30.4, year: 365.25 };
    const [unit, step] = options.find(([u, k]) => days / (approx[u] * k) <= maxN) || options.at(-1);
    const ticks = [];
    const start = new Date(d0);
    let cur;
    if (unit === "day") {
      cur = new Date(start.getFullYear(), start.getMonth(), start.getDate() + 1);
      if (step === 7 || step === 14) while (cur.getDay() !== 1) cur.setDate(cur.getDate() + 1);  // Mondays
    } else if (unit === "month") {
      cur = new Date(start.getFullYear(), start.getMonth() + 1, 1);
      while (cur.getMonth() % step) cur.setMonth(cur.getMonth() + 1);
    } else {
      cur = new Date(start.getFullYear() + 1, 0, 1);
      while (cur.getFullYear() % step) cur.setFullYear(cur.getFullYear() + 1);
    }
    while (cur.getTime() <= d1) {
      const t = cur.getTime();
      let label;
      if (unit === "year") label = String(cur.getFullYear());
      else if (unit === "month") label = cur.getMonth() === 0 || !ticks.length ? `${MON[cur.getMonth()]} ${cur.getFullYear()}` : MON[cur.getMonth()];
      else label = `${MON[cur.getMonth()]} ${cur.getDate()}`;
      ticks.push({ t, label });
      if (unit === "day") cur.setDate(cur.getDate() + step);
      else if (unit === "month") cur.setMonth(cur.getMonth() + step);
      else cur.setFullYear(cur.getFullYear() + step);
    }
    return ticks;
  }

  function nightsSeries() {
    const by = new Map();
    for (const s of S) {
      const n = by.get(s.date) || { date: s.date, seconds: 0, items: [] };
      n.seconds += s.seconds;
      n.items.push({ name: T[s.target].name, seconds: s.seconds, frames: s.frames });
      by.set(s.date, n);
    }
    return [...by.values()].sort((a, b) => (a.date < b.date ? -1 : 1));
  }

  function drawChart() {
    const svg = $("#cumChart");
    const stage = $("#cumStage");
    const W = stage.clientWidth, H = stage.clientHeight;
    const nights = nightsSeries();
    if (!nights.length || !W) { svg.innerHTML = ""; return; }
    let cum = 0;
    const pts = nights.map((n) => ({ ...n, t: parseDay(n.date).getTime(), before: cum, after: (cum += n.seconds) }));
    const totalH = cum / 3600;
    const narrow = W < 560;
    const M = { l: narrow ? 36 : 52, r: narrow ? 12 : 28, t: 62, b: 34 };
    const t0 = pts[0].t, t1 = pts.at(-1).t;
    const span = Math.max(t1 - t0, 14 * 864e5);
    const d0 = t0 - span * 0.06, d1 = t1 + span * 0.06;
    const step = totalH > 0 ? niceStep(totalH * 1.1, narrow ? 3 : 5) : 1;
    const yMax = Math.max(step, Math.ceil((totalH * 1.1) / step) * step);
    const X = (t) => M.l + ((t - d0) / (d1 - d0)) * (W - M.l - M.r);
    const Y = (h) => H - M.b - (h / yMax) * (H - M.t - M.b);

    let line = `M${X(d0).toFixed(1)},${Y(0).toFixed(1)}`;
    for (const p of pts) line += `L${X(p.t).toFixed(1)},${Y(p.before / 3600).toFixed(1)}L${X(p.t).toFixed(1)},${Y(p.after / 3600).toFixed(1)}`;
    const end = pts.at(-1);
    const ex = X(end.t), ey = Y(totalH);
    const area = `${line}L${ex.toFixed(1)},${Y(0).toFixed(1)}Z`;

    const yTicks = [];
    for (let v = 0; v <= yMax + 1e-9; v += step) yTicks.push(v);
    const yFmt = new Intl.NumberFormat(undefined, { maximumFractionDigits: step < 1 ? 1 : 0 });
    const xTicks = timeTicks(d0, d1, W - M.l - M.r);
    const years = [...new Set(pts.map((p) => p.date.slice(0, 4)))];
    const range = years.length > 1 ? `${years[0]}–${years.at(-1)}` : years[0];
    const anchorEnd = ex > W * 0.35;

    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    svg.innerHTML = `
      <defs>
        <linearGradient id="cumFill" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stop-color="#c47b74" stop-opacity="0.34"/>
          <stop offset="1" stop-color="#c47b74" stop-opacity="0.02"/>
        </linearGradient>
      </defs>
      <g class="grid">${yTicks.map((v) => `<line x1="${M.l}" x2="${W - M.r}" y1="${Y(v)}" y2="${Y(v)}"/>`).join("")}</g>
      <g class="axis">
        ${yTicks.map((v) => `<text x="${M.l - 12}" y="${Y(v) + 4}" text-anchor="end">${yFmt.format(v)}</text>`).join("")}
        ${xTicks.map((k) => `<text x="${X(k.t)}" y="${H - M.b + 24}" text-anchor="middle">${k.label}</text>`).join("")}
      </g>
      <path d="${area}" fill="url(#cumFill)"/>
      <path d="${line}" fill="none" stroke="#c47b74" stroke-width="2" stroke-linejoin="round"/>
      <line class="cross" id="cumCross" x1="0" x2="0" y1="${M.t - 8}" y2="${H - M.b}" visibility="hidden"/>
      <circle id="cumHover" r="4.5" fill="#e8e4dc" stroke="#1a1e1f" stroke-width="2" visibility="hidden"/>
      <circle cx="${ex}" cy="${ey}" r="6" fill="#c47b74" opacity="0.25">
        <animate attributeName="r" values="6;13;6" dur="2.6s" repeatCount="indefinite"/>
        <animate attributeName="opacity" values="0.35;0;0.35" dur="2.6s" repeatCount="indefinite"/>
      </circle>
      <circle cx="${ex}" cy="${ey}" r="5" fill="#c47b74" stroke="#1a1e1f" stroke-width="2"/>
      <text class="end-kicker" x="${anchorEnd ? ex : ex + 10}" y="${ey - 30}" text-anchor="${anchorEnd ? "end" : "start"}">${nights.length} night${nights.length === 1 ? "" : "s"} · ${range}</text>
      <text class="end-value" x="${anchorEnd ? ex : ex + 10}" y="${ey - 12}" text-anchor="${anchorEnd ? "end" : "start"}">${nf1.format(totalH)} hours</text>
      <rect id="cumHit" x="${M.l}" y="${M.t - 10}" width="${W - M.l - M.r}" height="${H - M.t - M.b + 10}" fill="transparent"/>`;

    const cross = $("#cumCross"), dot = $("#cumHover");
    const hit = $("#cumHit");
    hit.addEventListener("mousemove", (e) => {
      const r = svg.getBoundingClientRect();
      const px = e.clientX - r.left;
      let best = pts[0];
      for (const p of pts) if (Math.abs(X(p.t) - px) < Math.abs(X(best.t) - px)) best = p;
      const x = X(best.t), y = Y(best.after / 3600);
      cross.setAttribute("x1", x); cross.setAttribute("x2", x); cross.setAttribute("visibility", "visible");
      dot.setAttribute("cx", x); dot.setAttribute("cy", y); dot.setAttribute("visibility", "visible");
      const rows = best.items.sort((a, b) => b.seconds - a.seconds)
        .map((i) => `${esc(i.name)} <span class="tip-v">${dur(i.seconds)}</span>`).join("<br>");
      showTip(`<div class="tip-k">${fmtDayYear(best.date)}</div>${rows}<div class="tip-k" style="margin-top:.35rem">Total so far · <span class="tip-v">${nf1.format(best.after / 3600)} h</span></div>`,
        r.left + x, r.top + y, "chart");
    });
    hit.addEventListener("mouseleave", () => {
      cross.setAttribute("visibility", "hidden");
      dot.setAttribute("visibility", "hidden");
      hideTip("chart");
    });
  }

  function drawStarfield() {
    const svg = $("#starfield");
    let seed = 7;
    const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
    let html = "";
    for (let i = 0; i < 110; i++) {
      html += `<circle cx="${(rnd() * 100).toFixed(2)}%" cy="${(rnd() * 100).toFixed(2)}%" r="${(0.3 + rnd() * 0.9).toFixed(2)}" fill="#e8e4dc" opacity="${(0.08 + rnd() * 0.4).toFixed(2)}"/>`;
    }
    svg.innerHTML = html;
  }

  // ---------- sidebar ----------
  function facetOptions(key) {
    const vals = new Map();
    if (key === "year") for (const s of S) vals.set(s.date.slice(0, 4), s.date.slice(0, 4));
    if (key === "cat") for (const t of Object.values(T)) vals.set(t.category, t.category);
    if (key === "site") for (const s of S) vals.set(siteOf(s), siteLabel(siteOf(s)));
    if (key === "filter") for (const s of S) for (const c of filtersOf(s)) vals.set(c, s.filters.find((f) => f.code === c)?.name || FILTER_SHORT[c] || c);
    let opts = [...vals.entries()].map(([value, label]) => ({ value, label }));
    if (key === "year") opts.sort((a, b) => a.value.localeCompare(b.value));
    if (key === "cat") opts.sort((a, b) => CATEGORIES.indexOf(a.value) - CATEGORIES.indexOf(b.value));
    if (key === "site" || key === "filter") opts.sort((a, b) => (a.value === "unknown" || a.value === "none") - (b.value === "unknown" || b.value === "none") || a.label.localeCompare(b.label));
    return opts;
  }

  const ALL_LABEL = { year: "All years", cat: "All types", site: "All locations", filter: "All filters" };

  function renderFacet(key) {
    const pool = S.concat(cropPool()).filter((s) => passes(s, key));     // counts targets, shown crops included
    const counts = new Map();
    const all = new Set();
    for (const s of pool) {
      all.add(s.target);
      const vals = key === "year" ? [s.date.slice(0, 4)] : key === "cat" ? [T[s.target].category] : key === "site" ? [siteOf(s)] : filtersOf(s);
      for (const v of vals) (counts.get(v) || counts.set(v, new Set()).get(v)).add(s.target);
    }
    const btn = (value, label, n, dot) =>
      `<button class="filter-btn${state[key] === value ? " active" : ""}${n ? "" : " empty"}" type="button" data-facet="${key}" data-value="${esc(value)}" aria-pressed="${state[key] === value}">
        <span class="lbl">${dot ? `<span class="dot" style="background:${dot}"></span>` : ""}${esc(label)}</span><span class="filter-count">${n}</span></button>`;
    $(`#facet-${key}`).innerHTML = btn("all", ALL_LABEL[key], all.size) +
      facetOptions(key).map((o) => btn(o.value, o.label, counts.get(o.value)?.size || 0, key === "cat" ? catColor(o.value) : null)).join("");
  }

  // ---------- targets ----------
  function stripVersions(vs) {
    if (vs.length <= 5) return vs;
    return [vs[0], ...vs.slice(-4)];
  }

  function noImage(label = "No image yet") {
    return `<div class="no-image"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.3"><circle cx="12" cy="12" r="4"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M4.9 19.1L7 17M17 7l2.1-2.1"/></svg>${label}</div>`;
  }

  // distance sorts put the targets without a catalogue distance last, whichever way it runs
  const distCmp = (dir) => (a, b) => {
    const x = a.t.distance_ly, y = b.t.distance_ly;
    if (!x !== !y) return x ? -1 : 1;
    return (x && y && x !== y ? dir * (x - y) : 0) || b.a.seconds - a.a.seconds;
  };

  function sortTargets(list) {
    const by = {
      far: distCmp(-1),
      near: distCmp(1),
      hours: (a, b) => b.a.seconds - a.a.seconds || b.a.frames - a.a.frames,
      new: (a, b) => (b.a.last > a.a.last ? 1 : b.a.last < a.a.last ? -1 : b.a.seconds - a.a.seconds),
      old: (a, b) => (a.a.first > b.a.first ? 1 : a.a.first < b.a.first ? -1 : b.a.seconds - a.a.seconds),
      frames: (a, b) => b.a.frames - a.a.frames,
      name: (a, b) => a.t.name.localeCompare(b.t.name),
    };
    return list.sort(by[state.sort] || by.hours);
  }

  function renderTargets(sessions) {
    const agg = aggregate(sessions);
    const list = sortTargets(Object.entries(agg).map(([k, a]) => ({ t: T[k], a })));
    $("#resultsCount").textContent = `${list.length} target${list.length === 1 ? "" : "s"}`;
    $("#view-targets").classList.toggle("list", state.layout === "list");
    if (!list.length) { $("#view-targets").innerHTML = emptyState(); return; }
    if (state.layout === "list") { $("#view-targets").innerHTML = targetRows(list); return; }
    const byDistance = state.sort === "far" || state.sort === "near";
    $("#view-targets").innerHTML = list.map(({ t, a }) => {
      const meta = [t.category, t.id !== t.name ? t.id : null, byDistance ? t.distance : null, yearsLabel(a.years)].filter(Boolean).join(" · ");
      const strip = stripVersions(t.versions);
      const badge = t.crop ? `<span class="tc-badge crop" data-tip="${esc(`Cut from the ${t.crop.parent_name} frame. Its hours and nights are that frame's, counted once under ${t.crop.parent_name}.`)}">From ${esc(t.crop.parent_name)}</span>`
        : t.mosaic ? `<span class="tc-badge">Mosaic</span>` : "";
      return `<article class="target-card" tabindex="0" role="button" data-target="${esc(t.key)}" aria-label="${esc(t.name)}">
        <div class="tc-thumb-wrap">${t.hero ? `<img class="tc-thumb" src="${t.hero.card}" alt="" loading="lazy">` : noImage()}
          ${badge}</div>
        <h3 class="tc-name">${esc(t.name)}</h3>
        <div class="tc-meta" style="color:${catColor(t.category)}">${esc(meta)}</div>
        <div class="tc-stats">
          <div><div class="tc-stat-val">${hrs(a.seconds)}</div><div class="tc-stat-key">Hours</div></div>
          <div><div class="tc-stat-val">${int(a.nights.size)}</div><div class="tc-stat-key">Nights</div></div>
          <div><div class="tc-stat-val">${a.frames ? int(a.frames) : "—"}</div><div class="tc-stat-key">Frames</div></div>
        </div>
        ${strip.length ? `<div class="tc-versions">${strip.map((v) => `<div class="tc-ver${v.kind === "stack" || v.kind === "photo" ? "" : " final"}" data-tip="${esc(versionTip(v))}">
            <img src="${v.card}" alt="" loading="lazy"><span>${v.kind === "final" ? "Final" : v.kind === "crop" ? "Crop" : fmtDay(v.date)}</span></div>`).join("")}</div>` : ""}
      </article>`;
    }).join("");
  }

  /** The Targets view as rows: a picture, what it is, how far, how big, and the hours behind it. */
  function targetRows(list) {
    const head = ["", "Target", "Distance", "Size", "Hours", "Nights", "Frames"];
    return `<div class="tr-row tr-head" aria-hidden="true">${head.map((h) => `<span>${h}</span>`).join("")}</div>` +
      list.map(({ t, a }) => {
        const sub = [t.category, t.id !== t.name ? t.id : null, t.crop ? `from ${t.crop.parent_name}` : t.mosaic ? "mosaic" : null].filter(Boolean).join(" · ");
        return `<article class="tr-row target-row" tabindex="0" role="button" data-target="${esc(t.key)}" aria-label="${esc(t.name)}">
          <div class="tr-thumb">${t.hero ? `<img src="${t.hero.card}" alt="" loading="lazy">` : ""}</div>
          <div class="tr-name"><div class="tr-title">${esc(t.name)}</div><div class="tr-sub" style="color:${catColor(t.category)}">${esc(sub)}</div></div>
          <span class="tr-num tr-dist">${esc(t.distance || "—")}</span>
          <span class="tr-num tr-size">${esc(t.size || "—")}</span>
          <span class="tr-num tr-hours">${hrs(a.seconds)}<small> h</small></span>
          <span class="tr-num tr-nights">${int(a.nights.size)}</span>
          <span class="tr-num tr-frames">${a.frames ? int(a.frames) : "—"}</span>
        </article>`;
      }).join("");
  }

  const kindLabel = (v) => (v.kind === "final" ? "Processed" : v.kind === "crop" ? "Cropped" : v.kind === "stack" ? "Onboard stack" : "Photo");
  function versionTip(v) {
    return `<div class="tip-k">${kindLabel(v)} · ${fmtDayYear(madeDay(v))}</div>${esc(v.kind === "crop" ? v.detail : v.file)}`;
  }

  /** The whole frame a crop came from, the crop outlined and the sky around it dimmed. */
  function frameSvg(f, aspect = "xMidYMid meet") {
    const [x0, y0, x1, y1] = f.box;
    const W = f.width, H = f.height;
    const rings = (f.circles || []).filter((c) => c.r).map((c) => `<circle cx="${c.x}" cy="${c.y}" r="${c.r}"/>`).join("");
    return `<svg class="frame-svg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="${aspect}" aria-hidden="true">
      <path class="fr-dim" fill-rule="evenodd" d="M0 0H${W}V${H}H0Z M${x0} ${y0}V${y1}H${x1}V${y0}Z"/>
      <rect class="fr-box" x="${x0}" y="${y0}" width="${x1 - x0}" height="${y1 - y0}"/>${rings}</svg>`;
  }

  function emptyState() {
    if (!S.length) {
      return `<div class="empty-state">No observing sessions found in <code>${esc(DATA.meta.raw_dir)}</code>.<br>Set <code>raw_dir</code> in <code>config/library.yaml</code> and press Rescan.</div>`;
    }
    return `<div class="empty-state">Nothing matches these filters.</div>`;
  }

  // ---------- timeline ----------
  function renderTimeline(sessions) {
    $("#resultsCount").textContent = `${sessions.length} session${sessions.length === 1 ? "" : "s"}`;
    if (!sessions.length) { $("#view-timeline").innerHTML = emptyState(); return; }
    const months = new Map();
    for (const s of sessions) {
      const k = s.date.slice(0, 7);
      (months.get(k) || months.set(k, []).get(k)).push(s);
    }
    const asc = state.sort === "old";
    const dist = (s) => T[s.target].distance_ly;
    const byDist = (dir) => (a, b) => (!dist(a) !== !dist(b) ? (dist(a) ? -1 : 1) : dir * ((dist(a) || 0) - (dist(b) || 0)));
    const within = {
      far: byDist(-1),
      near: byDist(1),
      hours: (a, b) => metric(b).seconds - metric(a).seconds,
      frames: (a, b) => metric(b).frames - metric(a).frames,
      name: (a, b) => T[a.target].name.localeCompare(T[b.target].name),
      old: (a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0),
      new: (a, b) => (a.date > b.date ? -1 : a.date < b.date ? 1 : 0),
    }[state.sort] || ((a, b) => 0);
    const keys = [...months.keys()].sort();
    if (!asc) keys.reverse();
    $("#view-timeline").innerHTML = keys.map((k) => {
      const rows = months.get(k).sort(within);
      const sec = rows.reduce((n, s) => n + metric(s).seconds, 0);
      const [y, m] = k.split("-").map(Number);
      return `<section class="tl-month">
        <div class="tl-month-head"><span class="tl-month-name">${MONTH[m - 1]} ${y}</span>
          <span class="tl-month-sum">${hrs(sec)} h · ${rows.length} session${rows.length === 1 ? "" : "s"}</span></div>
        ${rows.map(timelineRow).join("")}
      </section>`;
    }).join("");
  }

  function timelineRow(s) {
    const t = T[s.target];
    const m = metric(s);
    const d = parseDay(s.date);
    const exps = [...new Set(s.exposures.map((e) => e.exp).filter(Boolean))].map((e) => `${e}s`);
    const tags = [
      `<span class="tag">${esc(sessionPlace(s))}</span>`,
      ...s.filters.map((f) => `<span class="tag warm">${esc(FILTER_SHORT[f.code] || f.code)}</span>`),
      ...exps.map((e) => `<span class="tag">${e}</span>`),
    ].join("");
    const window = s.start && s.end ? `${hhmm(s.start)}–${hhmm(s.end)}` : s.end ? `until ${hhmm(s.end)}` : "";
    return `<button class="tl-row" type="button" data-target="${esc(t.key)}">
      <div class="tl-date">${s.date}<small>${WD[d.getDay()]}${window ? ` · ${window}` : ""}</small></div>
      <div class="tl-thumb">${s.image ? `<img src="${s.image.card}" alt="" loading="lazy">` : ""}</div>
      <div><div class="tl-name">${esc(t.name)}${s.rating ? ` ${starsHtml(s.rating)}` : ""}</div>${s.note ? `<div class="tl-note own-note">${esc(s.note)}</div>` : ""}<div class="tl-type" style="color:${catColor(t.category)}">${esc(t.category)}${t.id !== t.name ? ` · ${esc(t.id)}` : ""}</div></div>
      <div class="tl-tags">${tags}</div>
      <div class="tl-hours">${dur(m.seconds)}<small>${m.frames ? `${int(m.frames)} fr` : "—"}</small></div>
    </button>`;
  }

  // ---------- stats ----------
  function barRows(rows, { max, value, sub, clickable } = {}) {
    const top = max ?? Math.max(...rows.map((r) => r.value), 1e-9);
    return `<div class="bars">${rows.map((r) => `
      <div class="bar-row${clickable && r.key ? " clickable" : ""}" ${r.key ? `data-target="${esc(r.key)}"` : ""} ${r.tip ? `data-tip="${esc(r.tip)}"` : ""}>
        <span class="bar-name">${r.dot ? `<span class="dot" style="background:${r.dot}"></span>` : ""}${esc(r.name)}${r.note ? ` <small>${esc(r.note)}</small>` : ""}</span>
        <span class="bar-val">${value ? value(r) : r.value}</span>
        <div class="bar-track"><div class="bar-fill" style="width:${Math.max(0.5, (r.value / top) * 100).toFixed(1)}%"></div></div>
      </div>`).join("")}</div>`;
  }

  function colChart(cols) {
    const top = Math.max(...cols.map((c) => c.value), 1e-9);
    const showVals = cols.length <= 16;
    return `<div class="col-chart">${cols.map((c) => `
      <div class="col" data-tip="${esc(c.tip)}">
        ${showVals ? `<span class="col-val">${c.value ? c.label2 : ""}</span>` : ""}
        <div class="col-bar${c.value ? "" : " zero"}" style="height:${((c.value / top) * 100).toFixed(1)}%"></div>
        <span class="col-lbl">${c.label}</span>
      </div>`).join("")}</div>`;
  }

  function renderStats(sessions) {
    const agg = aggregate(sessions);
    const targets = Object.keys(agg);
    $("#resultsCount").textContent = `${sessions.length} session${sessions.length === 1 ? "" : "s"} · ${targets.length} target${targets.length === 1 ? "" : "s"}`;
    if (!sessions.length) { $("#view-stats").innerHTML = emptyState(); return; }
    const totalSec = sessions.reduce((n, s) => n + metric(s).seconds, 0);
    const totalFrames = sessions.reduce((n, s) => n + metric(s).frames, 0);
    const nights = new Set(sessions.map((s) => s.date));

    // hours over time: by calendar month once there are a few months of data, by night before that
    const monthsSeen = new Set(sessions.map((s) => s.date.slice(0, 7)));
    let timeCard;
    if (monthsSeen.size >= 4) {
      const byMonth = Array(12).fill(0), nightsByMonth = Array.from({ length: 12 }, () => new Set());
      for (const s of sessions) { const m = +s.date.slice(5, 7) - 1; byMonth[m] += metric(s).seconds; nightsByMonth[m].add(s.date); }
      timeCard = `<h3>Hours by month <small>all years</small></h3>` + colChart(byMonth.map((sec, i) => ({
        value: sec, label: MON[i], label2: nf0.format(sec / 3600),
        tip: `<div class="tip-k">${MONTH[i]}</div><span class="tip-v">${hrs(sec)} h</span> · ${nightsByMonth[i].size} nights`,
      })));
    } else {
      const byNight = new Map();
      for (const s of sessions) {
        const n = byNight.get(s.date) || { sec: 0, names: [] };
        n.sec += metric(s).seconds; n.names.push(T[s.target].name);
        byNight.set(s.date, n);
      }
      const cols = [...byNight.entries()].sort().map(([d, n]) => ({
        value: n.sec, label: fmtDay(d), label2: nf1.format(n.sec / 3600),
        tip: `<div class="tip-k">${fmtDayYear(d)}</div><span class="tip-v">${dur(n.sec)}</span><br>${n.names.map(esc).join(", ")}`,
      }));
      timeCard = `<h3>Hours by night</h3>` + colChart(cols);
    }

    const top = Object.entries(agg).sort((a, b) => b[1].seconds - a[1].seconds).slice(0, 10).map(([k, a]) => ({
      key: k, name: T[k].name, value: a.seconds, note: T[k].id !== T[k].name ? T[k].id : "",
      tip: `<div class="tip-k">${esc(T[k].category)}</div><b>${esc(T[k].name)}</b><br><span class="tip-v">${hrs(a.seconds)} h</span> · ${a.nights.size} nights · ${int(a.frames)} frames`,
    }));

    const byCat = new Map();
    for (const s of sessions) { const c = T[s.target].category; byCat.set(c, (byCat.get(c) || 0) + metric(s).seconds); }
    const pct = new Intl.NumberFormat(undefined, { style: "percent", minimumFractionDigits: 1, maximumFractionDigits: 1 });
    const cats = [...byCat.entries()].sort((a, b) => b[1] - a[1]).map(([c, sec]) => ({
      name: c, value: sec, dot: catColor(c), share: totalSec ? sec / totalSec : 0,
      tip: `<b>${esc(c)}</b><br><span class="tip-v">${hrs(sec)} h</span>`,
    }));

    const equip = new Map(), filt = new Map(), sites = new Map(), exps = new Map();
    for (const s of sessions) {
      const m = metric(s);
      if (s.telescope) equip.set(s.telescope, (equip.get(s.telescope) || 0) + m.seconds);
      for (const f of s.filters) if (state.filter === "all" || state.filter === f.code) filt.set(f.name, (filt.get(f.name) || 0) + f.seconds);
      const site = sites.get(siteOf(s)) || { sec: 0, nights: new Set() };
      site.sec += m.seconds; site.nights.add(s.date); sites.set(siteOf(s), site);
      for (const e of s.exposures) {
        if (!e.exp || (state.filter !== "all" && e.filter !== state.filter)) continue;
        const x = exps.get(e.exp) || { frames: 0 };
        x.frames += e.frames; exps.set(e.exp, x);
      }
    }
    const kv = (map) => [...map.entries()].sort((a, b) => b[1] - a[1]).map(([name, value]) => ({ name, value }));

    const distanceCards = renderDistanceStats(targets);

    const summary = [
      [hrs(totalSec), "Total hours"], [int(nights.size), "Nights"], [int(sessions.length), "Sessions"],
      [int(totalFrames), "Subframes"], [int(targets.length), "Targets"], [nights.size ? nf1.format(totalSec / 3600 / nights.size) : "—", "Hours per night"],
    ];

    $("#view-stats").innerHTML = `<div class="stats-grid">
      <div class="stat-card wide">${timeCard}</div>
      <div class="stat-card"><h3>Top targets</h3>${barRows(top, { value: (r) => `${hrs(r.value)} h`, clickable: true })}</div>
      <div class="stat-card"><h3>Object types <small>share of hours</small></h3>${barRows(cats, { value: (r) => pct.format(r.share) })}</div>
      <div class="stat-card"><h3>Summary</h3><div class="summary-grid">${summary.map(([v, k]) => `<div><div class="summary-val">${v}</div><div class="summary-key">${k}</div></div>`).join("")}</div></div>
      <div class="stat-card"><h3>Locations</h3>${barRows([...sites.entries()].sort((a, b) => b[1].sec - a[1].sec).map(([k, v]) => ({
        name: siteLabel(k), value: v.sec, note: DATA.sites[k]?.bortle ? `Bortle ${DATA.sites[k].bortle}` : "",
        tip: `<b>${esc(siteLabel(k))}</b>${DATA.sites[k]?.note ? ` · ${esc(DATA.sites[k].note)}` : ""}<br><span class="tip-v">${hrs(v.sec)} h</span> · ${v.nights.size} nights`,
      })), { value: (r) => `${hrs(r.value)} h` })}</div>
      <div class="stat-card"><h3>Optics</h3>${barRows(kv(equip), { value: (r) => `${hrs(r.value)} h` })}
        <h3 style="margin-top:1.6rem">Filters</h3>${filt.size ? barRows(kv(filt), { value: (r) => `${hrs(r.value)} h` }) : `<span class="bar-name">—</span>`}</div>
      <div class="stat-card"><h3>Sub exposures</h3>${barRows([...exps.entries()].sort((a, b) => a[0] - b[0]).map(([e, x]) => ({
        name: `${e} s`, value: x.frames, tip: `<b>${e} s subs</b><br>${int(x.frames)} frames · <span class="tip-v">${hrs(x.frames * e)} h</span>`,
      })), { value: (r) => `${int(r.value)} fr` })}</div>
      ${distanceCards}
    </div>`;
  }

  // ---------- stats: how far, how small, how faint ----------
  /** Apparent size of a target in arcminutes (its longer side), from the catalogue's "10.5′ × 3.7′". */
  function sizeArcmin(t) {
    const sides = [...String(t.size || "").matchAll(/([\d.]+)\s*([′″])/g)].map((m) => +m[1] / (m[2] === "″" ? 60 : 1));
    return sides.length ? Math.max(...sides) : null;
  }
  /** How long ago the light left: a distance of N light-years is N years. */
  const lightAge = (ly) => (ly >= 1e9 ? `${nf1.format(ly / 1e9)} billion years` : ly >= 1e6 ? `${nf0.format(ly / 1e6)} million years` : `${nf0.format(ly)} years`);
  const LADDER = [
    ["Under 1,000 ly", "next door", 0, 1e3],
    ["1 – 100 kly", "in the Milky Way", 1e3, 1e5],
    ["100 kly – 3 Mly", "Local Group", 1e5, 3e6],
    ["3 – 100 Mly", "nearby galaxies", 3e6, 1e8],
    ["100 – 1,000 Mly", "far galaxies", 1e8, 1e9],
    ["Over 1 Gly", "deep field", 1e9, Infinity],
  ];

  /** The distance cards of the Stats tab. Counts every target shown, the ones cut from a plate-solved frame
   *  included (they have no hours of their own, so there are no hours here). */
  function renderDistanceStats(keys) {
    const pool = new Map(keys.map((k) => [k, T[k]]));
    for (const s of V) if (passes(s)) pool.set(s.target, T[s.target]);
    const all = [...pool.values()];
    const solved = all.filter((t) => t.crop).length;
    const withDist = all.filter((t) => t.distance_ly > 0);
    if (!withDist.length) return "";
    const far = [...withDist].sort((a, b) => b.distance_ly - a.distance_ly);
    const near = far.at(-1);
    const sized = all.map((t) => [t, sizeArcmin(t)]).filter(([, s]) => s);
    const small = sized.sort((a, b) => a[1] - b[1])[0];
    const faint = all.map((t) => [t, parseFloat(t.magnitude)]).filter(([, m]) => !isNaN(m)).sort((a, b) => b[1] - a[1])[0];

    const rec = (label, t, value, sub) => `<div class="record${t ? " clickable" : ""}"${t ? ` data-target="${esc(t.key)}"` : ""}>
      <div class="summary-key">${label}</div><div class="summary-val">${esc(value)}</div>
      <div class="rec-name">${t ? esc(t.name) : "—"}</div><div class="rec-sub">${esc(sub)}</div></div>`;
    const records = [
      rec("Farthest", far[0], fmtLy(far[0].distance_ly), `light left ${lightAge(far[0].distance_ly)} ago`),
      rec("Nearest", near, fmtLy(near.distance_ly), `light left ${lightAge(near.distance_ly)} ago`),
      small ? rec("Smallest on the sky", small[0], small[0].size, [small[0].category, small[0].distance].filter(Boolean).join(" · ")) : "",
      faint ? rec("Faintest", faint[0], `mag ${nf1.format(faint[1])}`, faint[0].category) : "",
    ].join("");

    const ladder = LADDER.map(([name, note, lo, hi]) => {
      const here = withDist.filter((t) => t.distance_ly >= lo && t.distance_ly < hi);
      const names = here.sort((a, b) => a.distance_ly - b.distance_ly).map((t) => esc(t.name));
      return {
        name, note, value: here.length,
        tip: `<div class="tip-k">${esc(name)} · ${esc(note)}</div><span class="tip-v">${here.length}</span> target${here.length === 1 ? "" : "s"}${names.length ? `<br>${names.slice(0, 14).join(", ")}${names.length > 14 ? `, +${names.length - 14} more` : ""}` : ""}`,
      };
    });
    const top = far.slice(0, 10).map((t) => ({
      key: t.key, name: t.name, value: t.distance_ly, note: [t.id !== t.name ? t.id : null, t.crop ? `from ${t.crop.parent_name}` : null].filter(Boolean).join(" · "),
      label: fmtLy(t.distance_ly),
      tip: `<div class="tip-k">${esc(t.category)}</div><b>${esc(t.name)}</b><br><span class="tip-v">${esc(t.distance)}</span> · light left ${lightAge(t.distance_ly)} ago`,
    }));
    const noDist = all.length - withDist.length;
    return `<div class="stat-card wide"><h3>Records <small>${all.length} targets${solved ? ` · ${solved} found in plate-solved frames` : ""}</small></h3><div class="records">${records}</div></div>
      <div class="stat-card"><h3>Distance ladder <small>targets per range</small></h3>${barRows(ladder, { value: (r) => int(r.value) })}
        ${noDist ? `<p class="stat-foot">${noDist} without a catalogue distance, left out.</p>` : ""}</div>
      <div class="stat-card"><h3>Farthest ten <small>light-years away</small></h3>${barRows(top, { value: (r) => r.label, clickable: true })}</div>`;
  }

  // ---------- detail modal ----------
  let modalTarget = null;
  let lastFocus = null;
  // the targets walked through inside the open modal (a frame → one of its crops …), for Back
  let trail = [];

  function openTarget(key) {
    const t = T[key];
    if (!t) return;
    modalTarget = t;
    if ($("#modal").hidden) lastFocus = document.activeElement;
    const back = trail.length ? T[trail[trail.length - 1].key] : null;
    // a crop shows its frame target's nights: the same nights, not more of them
    const own = t.crop ? t.crop.parent : key;
    const ss = S.filter((s) => s.target === own).sort((a, b) => (a.date < b.date ? -1 : 1));
    const a = aggregate(ss, false)[own] || { seconds: 0, frames: 0, nights: new Set(), years: new Set() };
    const same = (x, y) => (x || "").trim().toLowerCase() === (y || "").trim().toLowerCase();
    const sub = [t.category, t.id !== t.name ? t.id : null, t.detail && !same(t.detail, t.category) ? t.detail : null, yearsLabel(a.years)].filter(Boolean).join(" · ");
    const about = [["Catalog", t.id], ["Constellation", t.constellation], ["Distance", t.distance], ["Magnitude", t.magnitude], ["Size", t.size],
      ...(t.crop && t.crop.members.length > 1 ? [["Members", t.crop.members.join(", ")]] : [])]
      .filter(([, v]) => v);
    const cropNote = t.crop ? `<p class="crop-note">${t.crop.visibility === "hidden" ? "<b>Hidden</b> · " : ""}Cut from the
      <button type="button" class="link-btn" data-target="${esc(t.crop.parent)}">${esc(t.crop.parent_name)}</button> frame
      (${esc(t.crop.frame.file)}). These are that frame's hours and nights: the totals count them once, under ${esc(t.crop.parent_name)}.
      ${t.versions.length > 1 ? `<br>Also cut from ${t.versions.length - 1} other plate-solved image${t.versions.length > 2 ? "s" : ""} of ${esc(t.crop.parent_name)}, each with its own stack and its own cards.` : ""}
      ${t.crop.export ? `<br>Full-resolution crop for the cards: <code>${esc(t.crop.export)}</code>` : ""}</p>` : "";
    const lbItems = lightboxItems(t);
    // the target's picture (the ★ one) opens the page, big, its numbers over it; the whole photo shows (contained,
    // its own blurred copy round it), and a click opens it in the viewer
    const heroAt = t.hero ? lbItems.findIndex((it) => !it.frame && it.v.file === t.hero.file) : -1;
    // a crop's versions: the frame's crop first, then the same crop from the other solved images, then the frame
    const versionsHtml = t.crop ? `<div class="versions">${lbItems.map((it, i) => it.frame ? frameColumn(it, i)
      : versionColumn(it.v, i, { frameCrop: it.v.file === t.crop.frame.file })).join("")}</div>`
      : versionSections(lbItems);
    const crops = Object.values(T).filter((c) => c.crop?.parent === key)
      .sort((x, y) => (shownCrop(y) - shownCrop(x)) || (x.distance_ly ?? 1e30) - (y.distance_ly ?? 1e30));
    const inFrame = crops.length ? `<h3 class="section-label">Also in this frame <small>${crops.filter(shownCrop).length} shown · ${crops.filter((c) => !shownCrop(c)).length} hidden</small></h3>
      <div class="frame-crops">${crops.map((c) => `<button type="button" class="fc${shownCrop(c) ? "" : " hidden-crop"}" data-target="${esc(c.key)}">
          ${c.hero ? `<img src="${c.hero.card}" alt="" loading="lazy">` : ""}<span class="fc-name">${esc(c.name)}</span>
          <span class="fc-meta">${esc([c.distance, shownCrop(c) ? null : "hidden"].filter(Boolean).join(" · "))}</span></button>`).join("")}</div>` : "";

    // a crop steps to the previous / next object of its frame, in the order of the frame's list (hidden crops are
    // skipped, unless this one is hidden itself); Back still leads to the frame
    let step = "";
    if (t.crop) {
      const sib = Object.values(T).filter((c) => c.crop?.parent === t.crop.parent && (shownCrop(c) || c.key === key))
        .sort((x, y) => (shownCrop(y) - shownCrop(x)) || (x.distance_ly ?? 1e30) - (y.distance_ly ?? 1e30));
      const i = sib.findIndex((c) => c.key === key);
      const arrow = (to, dir, d) => to ? `<button type="button" class="icon-btn step-btn" data-step="${esc(to.key)}" aria-label="${dir} object in this frame: ${esc(to.name)}" title="${dir} in ${esc(t.crop.parent_name)}: ${esc(to.name)}">
        <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="${d}"/></svg></button>` : `<span class="step-btn off"></span>`;
      if (sib.length > 1) step = `<div class="step-nav" aria-label="Objects in ${esc(t.crop.parent_name)}">
        ${arrow(sib[i - 1], "Previous", "M12 4l-6 6 6 6")}<span class="step-count">${i + 1} / ${sib.length}</span>${arrow(sib[i + 1], "Next", "M8 4l6 6-6 6")}</div>`;
    }

    // other telescopes' pictures of the same field beside the target's picture when it is plate-solved, else the
    // newest plate-solved one (a crop: its own), fetched on the first look: a sky survey, and Hubble or Webb
    // where they cover enough of it; else, in a row of its own, their close-up of the target beside the same
    // piece of your photo
    const solved = t.crop ? [] : finalsOf(t).filter((v) => v.solved);
    const sv = t.crop ? t.versions.find((v) => v.file === t.crop.frame.file)
      : solved.find((v) => v.file === t.hero?.file) || solved.sort((x, y) => (x.made < y.made ? -1 : 1)).at(-1);
    const surveyHtml = sv ? `<h3 class="section-label">Next to other telescopes <small>the same field, star for star</small></h3>
      <div class="survey" id="survey">
        <figure><a href="${sv.large}" data-sv-open data-label="Your photo" data-full="${esc(sv.full || "")}" data-caption="${esc(`<b>${esc(t.name)}</b> · Your photo<br>${esc(sv.file)}`)}"><img src="${sv.large}" alt="Your photo"></a>
          <figcaption>Your photo · ${esc(sv.file)}</figcaption></figure>
        <figure data-sv="survey"><div class="survey-slot"><span>Fetching the survey's picture…</span></div><figcaption>Sky survey</figcaption></figure>
        <figure data-sv="legacy"><div class="survey-slot"><span>Looking in the Legacy Surveys…</span></div><figcaption>Legacy Surveys</figcaption></figure>
        <figure data-sv="deep"><div class="survey-slot"><span>Looking for Hubble or Webb pictures…</span></div><figcaption>Hubble / Webb</figcaption></figure>
      </div>` : "";

    const pickable = !t.crop && ss.some((s) => s.exposures.some((e) => e.subs));
    const equip = new Map();
    for (const s of ss) {
      if (s.telescope) { const e = equip.get(s.telescope) || { sec: 0, frames: 0, kind: "" }; e.sec += s.seconds; e.frames += s.frames; equip.set(s.telescope, e); }
      for (const f of s.filters) { const e = equip.get(f.name) || { sec: 0, frames: 0, kind: "filter" }; e.sec += f.seconds; e.frames += f.frames; equip.set(f.name, e); }
      if (s.mount) { const k = MOUNT_WORDS[s.mount] || s.mount, e = equip.get(k) || { sec: 0, frames: 0, kind: "mount" }; e.sec += s.seconds; e.frames += s.frames; equip.set(k, e); }
    }

    const stacksHtml = !t.crop && t.stacks?.length ? `<h3 class="section-label dim">Stacks <small>what went into each one</small></h3>
          <div class="table-wrap"><table class="sessions stacks">
            <thead><tr><th>Stack</th><th>Saved</th><th>How</th><th class="r">Frames</th><th class="r">Hours</th><th>Nights used</th></tr></thead>
            <tbody>${t.stacks.slice().reverse().map(stackRow).join("")}</tbody>
          </table>${t.stacks.some((s) => !s.exact) ? `<p class="footnote">~ No record of which subs went in: the frames are shared out over the subs captured by then.</p>` : ""}</div>` : "";
    // two layouts: Detailed (data first, the default) and Overview (picture first, the details folded away)
    const overview = store.get("targetView") === "overview";
    const view = overview ? "overview" : "detailed";
    // a section that folds; it opens or closes as you last left it in this layout (localStorage), else as `open` says
    const fold = (id, title, sub, body, open = false) => {
      const kept = store.get(`fold.${view}.${id}`);
      return `<details class="cat-fold" data-win-fold="${view}.${id}"${(kept === null ? open : kept === "1") ? " open" : ""}><summary><span>${title}</span>${sub ? `<small>${sub}</small>` : ""}</summary><div class="cat-fold-body">${body}</div></details>`;
    };
    const noHead = (html) => html.replace(/^\s*<h3[^]*?<\/h3>\s*/, "");
    const compact = overview ? { place: false, stacks: ss.some((s) => (s.stacks || []).some((u) => u.frames)), labelled: true } : {};
    const sessionsHtml = `<div class="sessions-head">${overview ? `<h3 class="section-label dim">Sessions</h3>` : ""}${weatherBtn(t, ss)}</div>
        <div class="table-wrap"><table class="sessions${overview ? " compact" : ""}">
          <thead><tr>${pickable ? `<th aria-label="Pick nights"></th>` : ""}<th>Night</th>${compact.place === false ? "" : "<th>Location</th>"}<th>Filter</th><th class="r">Frames</th><th class="r">Shutter</th><th class="r">Gain</th><th class="r">Sensor</th><th class="r">Hours</th><th>Window</th><th>Moon</th><th>Sky</th>${compact.stacks === false ? "" : "<th>In stacks</th>"}</tr></thead>
          <tbody>${ss.map((s) => sessionRow(s, pickable, compact)).join("")}</tbody>
        </table>${ss.some((s) => s.source === "onboard stacks") ? `<p class="footnote">* Counted from the onboard stacks: the scope stacked more frames than it saved as subs.</p>` : ""}
        ${pickable ? `<div class="stackset-bar"><button type="button" class="ghost-btn" data-stackset="${esc(key)}">
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><rect x="2.5" y="5.5" width="9" height="8" rx="1"/><path d="M4.5 3.5h9v8"/></svg>
          <span>Stacking set from the ticked nights</span></button>
          <span class="muted stackset-msg">A folder of links to those subs, to point Stacking Wizard at. No copies.</span></div>` : ""}
        ${t.stacksets?.length ? `<div class="stacksets">${t.stacksets.map(stackSetRow).join("")}</div>` : ""}</div>`;
    const cal = calibrationHtml(t, ss);
    const calHtml = cal ? fold("calibration", "Calibration", cal.sub, cal.body) : "";
    const equipList = `<div class="equip-list">${[...equip.entries()].sort((x, y) => (x[1].kind > y[1].kind ? 1 : x[1].kind < y[1].kind ? -1 : y[1].sec - x[1].sec)).map(([name, e]) =>
          `<div class="equip-row"><span class="equip-name">${esc(name)}${e.frames ? `<small>${int(e.frames)} frames</small>` : ""}</span><span class="equip-hours">${dur(e.sec)}</span></div>`).join("")}</div>`;
    const viewBtns = `<div class="view-switch" role="group" aria-label="Layout of this window">
        <button type="button" data-win-layout="detailed" aria-pressed="${!overview}" title="Data first: every section, the Sessions table in full">Detailed</button>
        <button type="button" data-win-layout="overview" aria-pressed="${overview}" title="Picture first: the object, night by night, and the details folded away">Overview</button></div>`;
    const heroHtml = (share) => t.hero ? `<div class="modal-hero">
        <img class="modal-hero-bg" src="${t.hero.card}" alt="" aria-hidden="true">
        ${heroAt >= 0 ? `<button class="modal-hero-img" type="button" data-version="${heroAt}" aria-label="View ${esc(t.name)} full size">` : `<div class="modal-hero-img">`}
          <img src="${t.hero.large}" alt="${esc(t.name)}">${heroAt >= 0 ? "</button>" : "</div>"}
        ${heroAt >= 0 ? starSwitch(lbItems[heroAt].v) : ""}
        ${statBoxes(a, t)}
        ${share && heroAt >= 0 ? heroBtns(lbItems[heroAt].v, heroAt) : ""}
      </div>` : "";
    const backBtn = back ? `<button type="button" class="modal-back" id="modalBack" aria-label="Back to ${esc(back.name)}">
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="M10 3L5 8l5 5"/></svg>${esc(back.name)}</button>` : "";
    const closeBtn = `<button class="icon-btn" id="modalClose" type="button" aria-label="Close"><svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M5 5l10 10M15 5L5 15"/></svg></button>`;

    $("#modalBox").innerHTML = overview ? overviewHtml() : `
      <div class="modal-head">
        <div>${backBtn}
          <h2 class="modal-title" id="mTitle">${esc(t.name)}</h2><div class="modal-sub" style="color:${catColor(t.category)}">${esc(sub)}</div></div>
        ${step}
        <div class="modal-head-btns">${viewBtns}${closeBtn}</div>
      </div>
      ${heroHtml(false)}
      <div class="modal-body">
        ${t.hero ? "" : statBoxes(a, t)}
        ${heroAt >= 0 ? actionHub(t, lbItems[heroAt].v, heroAt) : ""}
        ${t.hero && !t.crop ? `<div class="hero-redo" id="heroRedo" hidden></div>` : ""}
        ${t.fact ? `<p class="fun-fact">${esc(t.fact)}</p>` : ""}
        ${cropNote}
        ${about.length ? `<div class="about">${about.map(([k, v]) => `<div><div class="about-k">${k}</div><div class="about-v">${esc(v)}</div></div>`).join("")}</div>` : ""}
        ${lbItems.length ? fold("versions", !t.crop ? "Version comparison" : t.versions.length > 1 ? "The crop from each solved image, and its frame" : "The crop and its frame",
          `${lbItems.length} picture${lbItems.length === 1 ? "" : "s"}`, `<div class="version-sections">${versionsHtml}</div>`, true) : ""}
        ${surveyHtml ? fold("survey", "Next to other telescopes", "the same field, star for star", noHead(surveyHtml), true) : ""}
        ${crops.length ? fold("inframe", "Also in this frame", `${crops.filter(shownCrop).length} shown · ${crops.filter((c) => !shownCrop(c)).length} hidden`, noHead(inFrame), true) : ""}
        ${stacksHtml ? fold("stacks", "Stacks", "what went into each one", noHead(stacksHtml), true) : ""}
        ${snrShown(t) ? `<section class="snr" id="snrBox"></section>` : ""}
        ${fold("sessions", "Sessions", `${ss.length} night${ss.length === 1 ? "" : "s"}`, sessionsHtml, true)}
        ${calHtml}
        ${fold("equipment", "Equipment used", "", equipList, true)}
      </div>`;

    /** The overview's buttons on the picture: its social cards, and for a processed one Explore and Video. */
    function heroBtns(v, i) {
      const final = v.kind === "final";
      return `<div class="cat-hero-btns">
        ${final ? `<button type="button" class="cat-hero-btn" data-solve-v="${i}" title="${v.solved ? "What's in it: objects, star distances, HR diagram, 3D, time machine, asteroids" : "Plate-solve it first (10–20 s), then: objects, star distances, 3D, time machine, asteroids"}">Explore</button>` : ""}
        ${final ? `<button type="button" class="cat-hero-btn" data-video-v="${i}"${v.solved ? "" : ` disabled title="Explore it first: a video needs the plate solve"`}>Video</button>` : ""}
        <button type="button" class="cat-hero-btn primary" data-post="${i}" title="Instagram cards of this picture">Make social card</button></div>`;
    }

    /** The Overview: pills, the picture, the object's facts, night by night, and the capture details, the versions,
     *  the survey and the stacks folded away. The same data as the Detailed layout. */
    function overviewHtml() {
      const pill = (text, cls = "", style = "") => `<span class="cat-pill${cls}"${style}>${esc(text)}</span>`;
      const pills = [pill(t.category, " warm", ` style="color:${catColor(t.category)};border-color:${catColor(t.category)}66"`),
        t.id !== t.name ? pill(t.id) : "", t.constellation ? pill(t.constellation) : "", a.years?.size ? pill(`Imaged ${yearsLabel(a.years)}`) : ""].join("");
      const scopes = [...equip.entries()].filter(([, e]) => !e.kind).map(([n]) => pill(n)).join("");
      const section = (title, body, extra = "") => `<section class="cat-section"><h3 class="cat-h">${title}${extra}</h3>${body}</section>`;
      const facts = about.map(([k, v]) => `<div class="cat-fact"><div class="cat-k">${k}</div><b>${esc(v)}</b></div>`).join("");
      // a night's own onboard stack as its picture, and cards of it
      const nightTile = (s) => {
        const at = lbItems.findIndex((it) => !it.frame && it.v.kind === "stack" && it.v.date === s.date);
        const v = at >= 0 ? lbItems[at].v : null, d = parseDay(s.date);
        const img = s.image?.card || v?.card;
        const kind = v ? `Onboard stack · ${int(v.frames)} frames` : s.exposures.length ? `${int(s.frames)} frames` : `${int(s.photos)} photo${s.photos === 1 ? "" : "s"}`;
        return `<div class="cat-night">
          <div class="cat-night-pic">${img ? (at >= 0 ? `<button type="button" class="cat-night-img" data-version="${at}" aria-label="View ${fmtDay(s.date)}'s stack"><img src="${img}" alt="" loading="lazy"></button>`
            : `<div class="cat-night-img"><img src="${img}" alt="" loading="lazy"></div>`) : `<div class="cat-night-img none"></div>`}${v ? heroStar(v) : ""}</div>
          <div class="cat-night-meta"><div class="cat-night-head"><strong>${fmtDay(s.date)} <span class="muted">${WD[d.getDay()]}</span></strong>${s.rating ? starsHtml(s.rating) : ""}</div>
            <small>${dur(s.seconds)} integration</small><span class="cat-night-kind">${kind}</span>
            <div class="cat-night-btns">${at >= 0 ? `<button type="button" class="post-btn" data-post="${at}" title="Instagram cards of this night's stack">Cards</button>` : ""}
              ${noteBtn("nights", s.date, s, true)}
              ${at >= 0 ? `<button type="button" class="post-btn" data-astrobin="${at}" title="AstroBin's acquisition table for this night's stack, to paste or upload in AstroBin's Import CSV">AstroBin</button>` : ""}</div></div></div>`;
      };
      const sites = [...new Set(ss.map((s) => s.site).filter(Boolean))];
      const tiles = [...[...equip.entries()].sort((x, y) => (x[1].kind > y[1].kind ? 1 : x[1].kind < y[1].kind ? -1 : y[1].sec - x[1].sec)).map(([name, e]) =>
          `<div><b>${esc(name)}</b>${e.frames ? `${int(e.frames)} frames · ` : ""}${dur(e.sec)}</div>`),
        ...sites.map((k) => `<div><b>${esc(DATA.sites[k]?.name || k)}</b>Site${DATA.sites[k]?.bortle ? ` · Bortle ${esc(String(DATA.sites[k].bortle))}` : ""}</div>`)].join("");
      const finals = lbItems.filter((it) => !it.frame && it.v.kind === "final").length;
      return `
      <div class="modal-head cat-head">
        <div>${backBtn}
          <h2 class="modal-title" id="mTitle">${esc(t.name)}</h2><div class="cat-pills">${pills}</div></div>
        ${step}
        <div class="modal-head-btns">${viewBtns}${closeBtn}</div>
      </div>
      ${heroHtml(true)}
      <div class="modal-body cat-body">
        ${t.hero ? "" : statBoxes(a, t)}
        ${scopes ? `<div class="cat-summary"><div class="cat-scopes">${scopes}</div></div>` : ""}
        ${t.hero && !t.crop ? `<div class="hero-redo" id="heroRedo" hidden></div>` : ""}
        ${cropNote}
        ${t.fact ? section("About this object", `<p class="cat-about">${esc(t.fact)}</p>`) : ""}
        ${facts ? section("Catalog facts", `<div class="cat-facts">${facts}</div>`) : ""}
        ${ss.length ? section("Night by night", `<div class="cat-nights">${ss.map(nightTile).join("")}</div>`) : ""}
        ${fold("capture", "Capture details", "Sessions, conditions, calibration and equipment", `${sessionsHtml}${calHtml}<div class="cat-equip">${tiles}</div>`, true)}
        ${t.crop ? (lbItems.length ? fold("versions", "The crop and its frame", `${lbItems.length} picture${lbItems.length === 1 ? "" : "s"}`, `<div class="version-sections">${versionsHtml}</div>`) : "")
          : finals ? fold("versions", "Version comparison", `${finals} processed picture${finals === 1 ? "" : "s"} · click one to compare`, `<div class="version-sections">${versionSections(lbItems, true)}</div>`) : ""}
        ${surveyHtml ? fold("survey", "Next to other telescopes", "the same field, star for star", noHead(surveyHtml)) : ""}
        ${snrShown(t) ? fold("snr", "Signal to noise", "what more hours would buy", `<section class="snr" id="snrBox"></section>`) : ""}
        ${crops.length ? fold("inframe", "Also in this frame", `${crops.filter(shownCrop).length} shown`, noHead(inFrame)) : ""}
        ${stacksHtml ? fold("stacks", "Stacks", "what went into each one", noHead(stacksHtml)) : ""}
      </div>`;
    }
    $("#modal").hidden = false;
    document.body.style.overflow = "hidden";
    $("#modal").scrollTop = 0;
    ($("#modalBack") || $("#modalClose")).focus();
    history.replaceState(null, "", `#t=${encodeURIComponent(key)}`);
    if (sv) loadSurvey(t, sv);
    if (snrShown(t)) loadSnr(t);
    if (t.hero && !t.crop) heroRedoHint(t);
  }

  /** What can be done with the target's picture (the ★ one), in one place under it: explore it, its cards, its videos.
   *  The same buttons sit on every version below; these are the ones for the picture you'd work on. */
  function actionHub(t, v, i) {
    const final = v.kind === "final";
    const btn = (attr, icon, title, what, off = "") => `<button type="button" class="hub-btn" ${attr}="${i}"${off ? ` disabled title="${esc(off)}"` : ""}>
        <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true">${icon}</svg>
        <span class="hub-text"><b>${title}</b><span>${off || what}</span></span></button>`;
    const ICON = {
      explore: `<circle cx="10" cy="10" r="5.5"/><circle cx="10" cy="10" r="1.2" fill="currentColor"/><path d="M10 1.5v3.5M10 15v3.5M1.5 10H5M15 10h3.5"/>`,
      cards: `<rect x="3" y="4.5" width="10" height="13" rx="1.5"/><path d="M6.5 2.5H16a1.5 1.5 0 0 1 1.5 1.5v11"/>`,
      video: `<rect x="2.5" y="4.5" width="11" height="11" rx="1.5"/><path d="M13.5 8.5l4-2.5v8l-4-2.5"/>`,
    };
    const chips = [final ? (v.solved ? `<span class="hub-chip on">◎ Plate-solved</span>` : `<span class="hub-chip">Not plate-solved yet</span>`) : "",
      `<span class="hub-chip" id="hubCounts" hidden></span>`].join("");
    return `<div class="action-hub">
        <div class="hub-head"><span class="hub-star">★</span><span class="hub-file" title="${esc(v.file)}">${esc(v.kind === "crop" ? v.file : v.detail || v.file)}</span>${chips}</div>
        <div class="hub-btns">
          ${final ? btn("data-solve-v", ICON.explore, "Explore", v.solved ? "What's in it: objects, star distances, HR diagram, 3D, time machine, asteroids"
            : "Plate-solve it first (10–20 s), then: objects, star distances, 3D, time machine, asteroids") : ""}
          ${btn("data-post", ICON.cards, "Cards", "Instagram cards: the photo, its facts, the stars, what else is in the frame")}
          ${final ? btn("data-video-v", ICON.video, "Video", "Tours of the photo, and stories: HR diagram, time machine, asteroid, stacking",
            v.solved ? "" : "Explore it first: a video needs the plate solve") : ""}
        </div></div>`;
  }

  /** Photo · Starless · Stars only over the ★ picture, when <image>_starless.jpg sits beside it: the stars-only one is
   *  your own <image>_starsonly.jpg, else the photo minus the starless copy, made on the PC the first time. */
  function starSwitch(v) {
    if (!v.starless) return "";
    const b = (k, label, on) => `<button type="button" class="hs-btn${on ? " on" : ""}" data-hero-stars="${k}" aria-pressed="${on}">${label}</button>`;
    return `<div class="hero-stars" role="group" aria-label="With or without the stars">
        ${b("photo", "Photo", true)}${b("starless", "Starless", false)}${b("starsonly", "Stars only", false)}</div>`;
  }

  async function showHeroStars(btn) {
    const t = modalTarget, v = t.versions.find((x) => x.file === t.hero?.file);
    const box = btn.closest(".hero-stars"), img = $(".modal-hero-img img");
    if (!v || !box || !img) return;
    const k = btn.dataset.heroStars;
    let src = k === "starless" ? v.starless : k === "starsonly" ? v.starsonly : t.hero.large;
    if (src === "make") {
      btn.disabled = true; btn.textContent = "Making…";
      try { src = (await api(`api/starsonly?${new URLSearchParams({ frame: v.path })}`)).url; }
      catch (err) { btn.title = err.message; return; }
      finally { btn.disabled = false; btn.textContent = "Stars only"; }
      if (modalTarget !== t || !box.isConnected) return;
    }
    for (const x of box.querySelectorAll(".hs-btn")) { x.classList.toggle("on", x === btn); x.setAttribute("aria-pressed", x === btn); }
    img.src = src;
  }

  /** The ★ picture of a target has no cards or videos yet while an older one does: say so, and offer the same set. */
  async function heroRedoHint(t) {
    const box = $("#heroRedo"), file = t.hero.file;
    try {
      const j = await api(`api/redo?${new URLSearchParams({ target: t.key, file, plan: "0" })}`);
      const counts = $("#hubCounts");
      if (modalTarget === t && counts && (j.own.cards || j.own.videos)) {
        const what = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
        counts.textContent = [j.own.cards ? what(j.own.cards, "card") : "", j.own.videos ? what(j.own.videos, "video") : ""].filter(Boolean).join(" · ");
        counts.hidden = false;
      }
      if (modalTarget !== t || !box?.isConnected || !j.sources.length || j.own.cards || j.own.videos) return;
      const s = j.sources[0], what = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
      const tail = (n) => n.replace(/\.[^.]+$/, "").match(/_(\d+f_v\d+.*)$/)?.[1] || n;
      box.innerHTML = `<span><b>★ ${esc(tail(file))}</b> has no cards or videos yet; <b>${esc(tail(s.file))}</b> has ${what(s.cards, "card")}${s.videos ? ` and ${what(s.videos, "video")}` : ""}.</span>
        <button type="button" class="ghost-btn" data-hero-redo>Make the same set…</button>`;
      box.hidden = false;
    } catch { /* a hint only: nothing to say */ }
  }

  function statBoxes(a, t) {
    return `<div class="stat-boxes">
      <div class="stat-box"><div class="stat-box-val">${hrs(a.seconds)}</div><div class="stat-box-key">Total hours${t.crop ? " · the frame's" : ""}</div></div>
      <div class="stat-box"><div class="stat-box-val">${int(a.nights.size)}</div><div class="stat-box-key">Nights</div></div>
      <div class="stat-box"><div class="stat-box-val">${a.frames ? int(a.frames) : "—"}</div><div class="stat-box-key">Subframes</div></div>
    </div>`;
  }

  // ---------- signal to noise: what more hours would buy, from the raw subs (library/snr.py) ----------
  const SNR_KINDS = new Set(["Galaxy", "Emission Nebula", "Reflection Nebula", "Planetary Nebula", "Dark Nebula", "Supernova Remnant"]);
  const SNR_STEPS = [1, 2, 5];                       // the hours marked on the forecast
  const SNR_SEC_PER_SUB = 0.1;                       // about how long a sub takes to read and set on the final
  const snrShown = (t) => SNR_KINDS.has(t.category) && !t.crop && !t.mosaic;
  const hLabel = (h) => (h >= 10 ? nf0.format(h) : nf1.format(h)) + " h";
  const pctRange = (a, b) => (Math.round(a) === Math.round(b) ? `${nf0.format(a)}` : `${nf0.format(Math.min(a, b))}–${nf0.format(Math.max(a, b))}`);

  /** The page's section: what was measured before, else a button to measure (reads every sub, a few minutes), and
   *  the measuring followed while it runs. Nothing is saved by the page itself: the PC keeps what it measured. */
  async function loadSnr(t) {
    const box = $("#snrBox");
    const here = () => modalTarget === t && box.isConnected;
    const head = `<h3 class="section-label dim">Signal to noise <small>what more hours would buy</small></h3>`;
    const url = `api/snr?target=${encodeURIComponent(t.key)}`;
    const show = (j) => {
      if (!here()) return;
      if (!j.possible) {
        box.innerHTML = j.why === "subs missing" ? `${head}<p class="muted">Measured from the raw subs only: the subs of
          ${j.missing.map(fmtDayYear).join(", ")} aren't on disk, so this one can't be.</p>` : "";
        if (j.why !== "subs missing") (box.closest("details[data-win-fold]") || box).remove();   // the Overview's fold too
        return;
      }
      if (j.job?.state === "running") {
        const pct = j.job.total ? Math.round(100 * j.job.done / j.job.total) : 0;
        box.innerHTML = `${head}<p class="muted">Reading the subs and setting each one on the stack… ${int(j.job.done)} of ${int(j.job.total)}</p>
          <div class="snr-progress"><div style="width:${pct}%"></div></div>`;
        setTimeout(() => here() && api(url).then(show, fail), 2000);
        return;
      }
      if (j.none || j.job?.state === "failed") {
        const mins = Math.max(1, Math.round(j.subs * SNR_SEC_PER_SUB / 60));
        box.innerHTML = `${head}${j.job?.error ? `<p class="muted">${esc(j.job.error)}</p>` : ""}
          <p class="snr-lead">Measured from your raw subs, never from a finished stack: ${int(j.subs || 0)} subs over ${j.nights} night${j.nights === 1 ? "" : "s"},
          each set on ${esc(j.final || "the stack")}. It reads every sub once (about ${mins} min) and keeps the result.</p>
          <button type="button" class="ghost-btn" data-snr-measure>Measure from the subs</button>`;
        box.querySelector("[data-snr-measure]").addEventListener("click", () =>
          api("api/snr", { target: t.key }).then(show, fail));
        return;
      }
      box.innerHTML = head + snrHtml(j);
    };
    const fail = (err) => { if (here()) box.innerHTML = `${head}<p class="muted">${esc(err.message)}</p>`; };
    api(url).then(show, fail);
  }

  function snrHtml(j) {
    const f = j.final, T = f.hours, p = j.growth.low, ideal = j.growth.ideal, S = f.snr;
    const after = (h, q) => S * Math.pow((T + h) / T, q);
    const tiles = SNR_STEPS.map((h) => `<div class="snr-tile"><div class="snr-tile-v">${snrRange(after(h, p), after(h, ideal))}</div>
      <div class="snr-tile-d">+${pctRange(100 * (after(h, p) / S - 1), 100 * (after(h, ideal) / S - 1))} %</div>
      <div class="snr-tile-k">S/N after +${h} h</div></div>`).join("") +
      `<div class="snr-tile"><div class="snr-tile-v">+${pctRange(T * (Math.pow(2, 1 / ideal) - 1), T * (Math.pow(2, 1 / p) - 1))}<small>h</small></div>
      <div class="snr-tile-d">to S/N ${nf1.format(2 * S)}</div><div class="snr-tile-k">to double the S/N</div></div>`;
    const outside = j.nights.filter((n) => !f.nights.some((x) => x.date === n.date));
    const spare = outside.length ? ` · ${outside.map((n) => shortDay(n.date)).join(", ")} on disk, not stacked: S/N ≈ ${nf1.format(Math.sqrt(S * S + outside.reduce((a, n) => a + n.snr * n.snr, 0)))} with ${outside.length === 1 ? "it" : "them"}` : "";
    const lead = `<p class="snr-lead"><b>${hLabel(T)}</b> stacked · S/N <b>${nf1.format(S)}</b>${spare}</p>`;
    return `${lead}<div class="snr-tiles">${tiles}</div>${snrChart(j)}${snrNights(j)}`;
  }

  const snrRange = (a, b) => (nf1.format(a) === nf1.format(b) ? nf1.format(a) : `${nf1.format(Math.min(a, b))}–${nf1.format(Math.max(a, b))}`);
  const shortDay = (iso) => new Date(iso + "T12:00").toLocaleDateString("en-GB", { day: "numeric", month: "short" });

  /** S/N against hours: the stack's nights added up one by one (each point named), carried on ahead as your subs
   *  grew (dashed) within a band up to the ideal √t, and the nights on disk not in the stack yet. */
  function snrChart(j) {
    const f = j.final, T = f.hours, p = j.growth.low, ideal = j.growth.ideal, S = f.snr, end = T + SNR_STEPS[SNR_STEPS.length - 1];
    // the path so far: the stack's nights in order, each by the share of its subs the stack used
    let hSum = 0, s2 = 0;
    const share = (n) => { const fn = f.nights.find((x) => x.date === n.date); return fn ? Math.min(1, fn.frames / Math.max(n.subs, 1)) : 0; };
    const path = [{ x: 0, y: 0 }, ...j.nights.filter((n) => share(n) > 0).map((n) => {
      hSum += f.nights.find((x) => x.date === n.date).hours;
      s2 += n.snr * n.snr * share(n);
      return { n, x: hSum, y: Math.sqrt(s2) };
    })];
    path[path.length - 1] = { ...path[path.length - 1], x: T, y: S };         // the last night's point is today
    const outside = j.nights.filter((n) => !f.nights.some((x) => x.date === n.date));
    const spare = outside.length ? { x: T + outside.reduce((a, n) => a + n.hours, 0), y: Math.sqrt(S * S + outside.reduce((a, n) => a + n.snr * n.snr, 0)) } : null;
    const ahead = (q) => (h) => S * Math.pow(h / T, q);
    const yMax = Math.max(ahead(ideal)(end), spare ? spare.y : 0) * 1.12;
    const W = 640, H = 280, L = 40, R = 132, TP = 22, B = 34;
    const X = (h) => L + (h / end) * (W - L - R), Y = (v) => TP + (1 - v / yMax) * (H - TP - B);
    const curve = (fn, a, b) => { const pts = []; for (let i = 0; i <= 60; i++) { const h = a + (b - a) * i / 60; pts.push([X(h), Y(fn(h))]); } return pts; };
    const d = (pts) => "M" + pts.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join("L");
    const hiPts = curve(ahead(ideal), T, end), loPts = curve(ahead(p), T, end);
    const band = `${d(hiPts)}L${loPts.reverse().map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join("L")}Z`;
    const yStep = yMax > 24 ? 5 : yMax > 10 ? 2 : 1;
    const yTicks = []; for (let v = 0; v <= yMax; v += yStep) yTicks.push(v);
    const xStep = end > 12 ? 4 : end > 6 ? 2 : 1;
    const xTicks = []; for (let h = 0; h <= end + 1e-9; h += xStep) xTicks.push(h);
    const grid = yTicks.map((v) => `<line class="snr-grid" x1="${L}" x2="${W - R}" y1="${Y(v)}" y2="${Y(v)}"/>
      <text class="snr-ax" x="${L - 8}" y="${Y(v) + 4}" text-anchor="end">${v}</text>`).join("") +
      xTicks.map((h) => `<text class="snr-ax" x="${X(h)}" y="${H - B + 18}" text-anchor="middle">${h} h</text>`).join("");
    const marks = SNR_STEPS.map((h) => {
      const x = X(T + h), yi = Y(ahead(ideal)(T + h)), yp = Y(ahead(p)(T + h));
      const tip = `<div class="tip-k">+${h} h · ${hLabel(T + h)} in all</div>S/N <span class="tip-v">${snrRange(ahead(p)(T + h), ahead(ideal)(T + h))}</span>
        <br>t<sup>${nf1.format(p)}</sup> as your subs grew, up to the ideal √t`;
      return `<line class="snr-tick" x1="${x}" x2="${x}" y1="${yp}" y2="${yi}"/>
        <rect class="snr-hit" x="${x - 12}" y="${yi - 12}" width="24" height="${yp - yi + 24}" data-tip="${esc(tip)}"/>`;
    }).join("");
    const nightTip = (n, y, last) => `<div class="tip-k">${last ? "Today · " : "After "}${fmtDayYear(n.date)}</div>${esc(n.site_name || "?")}${n.bortle ? ` (Bortle ${n.bortle})` : ""}${n.moon_illum != null ? ` · Moon ${n.moon_illum} %` : ""}
      <br>Sky ${nf1.format(n.sky_adu_s)} ADU/s · transparency ${n.transparency_pct} %<br>That night alone: S/N ${nf1.format(n.snr)}
      <br>The stack's nights up to here: S/N <span class="tip-v">${nf1.format(y)}</span>`;
    const points = path.slice(1).map((pt, i, all) => {
      const last = i === all.length - 1;
      const label = last ? `Today · ${hLabel(T)} · S/N ${nf1.format(S)}` : shortDay(pt.n.date);
      return `<circle class="${last ? "snr-now" : "snr-dot"}" cx="${X(pt.x)}" cy="${Y(pt.y)}" r="${last ? 6 : 5}"/>
        <text class="${last ? "snr-now-t" : "snr-dot-t"}" x="${X(pt.x) - 9}" y="${Y(pt.y) - 9}" text-anchor="end">${label}</text>
        <circle class="snr-hit" cx="${X(pt.x)}" cy="${Y(pt.y)}" r="13" data-tip="${esc(nightTip(pt.n, pt.y, last))}"/>`;
    }).join("");
    const spareMark = spare ? `<line class="snr-spare-l" x1="${X(T)}" y1="${Y(S)}" x2="${X(spare.x)}" y2="${Y(spare.y)}"/>
      <circle class="snr-spare" cx="${X(spare.x)}" cy="${Y(spare.y)}" r="5"/>
      <text class="snr-dot-t" x="${X(spare.x) - 6}" y="${Y(spare.y) - 11}" text-anchor="end">+ ${outside.map((n) => shortDay(n.date)).join(", ")}, on disk</text>
      <circle class="snr-hit" cx="${X(spare.x)}" cy="${Y(spare.y)}" r="13" data-tip="${esc(`<div class="tip-k">Already on disk, not in the stack</div>${outside.map((n) => `${fmtDayYear(n.date)} · ${hLabel(n.hours)} · S/N ${nf1.format(n.snr)} alone`).join("<br>")}<br>Stacked in: S/N <span class="tip-v">${nf1.format(spare.y)}</span>`)}"/>` : "";
    return `<figure class="snr-chart"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Signal to noise against hours: today ${nf1.format(S)} at ${hLabel(T)}. ${SNR_STEPS.map((h) => `+${h} h: ${snrRange(ahead(p)(T + h), ahead(ideal)(T + h))}`).join(", ")}">
      ${grid}<line class="snr-base" x1="${L}" x2="${W - R}" y1="${Y(0)}" y2="${Y(0)}"/>
      <text class="snr-ax snr-ax-t" x="${L}" y="${TP - 8}">S/N of the faint light</text>
      <path class="snr-band" d="${band}"/>
      <path class="snr-curve" d="${d(path.map((pt) => [X(pt.x), Y(pt.y)]))}"/>
      <path class="snr-curve ahead" d="${d(curve(ahead(p), T, end))}"/>
      <text class="snr-dot-t" x="${X(end) + 8}" y="${Y(ahead(p)(end)) + 4}">${hLabel(end)} · S/N ${snrRange(ahead(p)(end), ahead(ideal)(end))}</text>
      ${marks}${spareMark}${points}</svg>
      <figcaption>Dashed: S/N ∝ t<sup>${nf1.format(p)}</sup>, as your subs grew · shaded: up to the ideal √t</figcaption></figure>`;
  }

  /** Whether the nights added up as they should when stacked all together. */
  function snrTogether(j) {
    const tg = j.together;
    return `<p class="snr-check">Stacked all together, your nights reach ${nf0.format(100 * tg.ratio)} % of what they promise one by one
      (S/N ${nf1.format(tg.measured)} of ${nf1.format(tg.predicted)})${tg.ratio >= 0.9 ? ": they add up as they should." : tg.ratio >= 0.75 ? ": the same story as within a night, a little less than √t." :
      ": clearly short. Something besides the hours holds this one back, so more hours will buy less than even the dashed line says."}</p>`;
  }

  function snrNights(j) {
    const rows = j.nights.map((n) => `<tr><td>${fmtDayYear(n.date)}</td>
      <td>${esc(n.site_name || "—")}${n.bortle ? ` <small>B${n.bortle}</small>` : ""}</td><td class="r">${n.moon_illum != null ? `${n.moon_illum} %` : "—"}</td>
      <td class="r">${nf1.format(n.sky_adu_s)}</td><td class="r">${n.transparency_pct} %</td>
      <td class="r">${n.exposures.map((e) => `${nf0.format(e)} s`).join(" + ")}</td><td class="r">${hrs(n.hours * 3600)}</td>
      <td class="r">${nf1.format(n.snr)}</td><td class="r">${nf1.format(n.snr2_per_hour)}</td><td class="r">${n.growth != null ? `t<sup>${nf1.format(n.growth)}</sup>` : "—"}</td></tr>`).join("");
    return `<details class="snr-table"><summary>The nights, and how it is measured</summary><div class="table-wrap"><table class="sessions">
      <thead><tr><th>Night</th><th>Location</th><th class="r">Moon</th><th class="r" title="The sky's light above the camera's bias, per second">Sky ADU/s</th>
      <th class="r" title="How bright the same stars came out, per second of exposure; the best night 100 %">Transparency</th><th class="r">Shutter</th><th class="r">Hours</th>
      <th class="r">S/N</th><th class="r">S/N² an hour</th><th class="r" title="How S/N grew within the night">Grew as</th></tr></thead>
      <tbody>${rows}</tbody></table></div>${snrTogether(j)}
      <p class="footnote">S/N: the faint parts of the target against the noise of the sky round them, ${nf1.format(j.scale_arcsec)}″ a pixel. From
      ${int(j.nights.reduce((a, n) => a + n.subs, 0))} raw subs, each set on ${esc(j.final.file)} by its stars and averaged plainly night by night; each
      night's share of the faint light by how bright the same stars came out (its transparency). Ahead, S/N grows as t<sup>p</sup>: p measured within your
      nights (hours-weighted), the ideal √t being p = 0.5.</p></details>`;
  }

  function loadSurvey(t, v) {
    const box = $("#survey");
    const q = new URLSearchParams({ target: t.key, file: v.file });
    const fill = (fig, p) => {
      const src = `survey/${encodeURIComponent(p.file)}`;
      // in the viewer: the credit, then the original image's page and ESASky on the same field (new tabs)
      const links = (p.links || []).map((l) => `<a href="${esc(l.url)}" target="_blank" rel="noopener">${esc(l.label)} ↗</a>`).join(" · ");
      const caption = `<b>${esc(t.name)}</b> · ${esc(p.survey)}${p.note ? ` · ${esc(p.note)}` : ""}<br>${esc(p.credit)}${links ? `<br><span class="lb-links">${links}</span>` : ""}`;
      if (!fig.querySelector(".survey-slot")) fig.insertAdjacentHTML("afterbegin", `<div class="survey-slot"></div><figcaption></figcaption>`);
      fig.querySelector(".survey-slot").outerHTML = `<a href="${src}" data-sv-open data-label="${esc(p.survey)}" data-caption="${esc(caption)}"><img src="${src}" alt="${esc(p.survey)}'s picture of the same field"></a>`;
      const cap = fig.querySelector("figcaption");
      cap.textContent = `${p.survey}${p.note ? ` · ${p.note}` : ""}`;
      cap.title = `${p.credit}
${p.terms}`;            // what a card or a post would have to carry
    };
    const fail = (fig, err) => { fig.querySelector(".survey-slot").innerHTML = `<span>${esc(err.message)}</span>`; };
    const here = () => modalTarget === t && box.isConnected;
    const survey = box.querySelector('[data-sv="survey"]'), deep = box.querySelector('[data-sv="deep"]');
    const legacy = box.querySelector('[data-sv="legacy"]');
    api(`api/survey?${q}`).then((j) => here() && fill(survey, j), (err) => here() && fail(survey, err));
    api(`api/survey/legacy?${q}`).then((j) => {
      if (!here()) return;
      if (j.picture) fill(legacy, j.picture);
      else legacy.remove();                               // the Legacy Surveys don't cover this field
    }, () => here() && legacy.remove());                  // out of reach: the sky survey beside it still shows
    api(`api/survey/deep?${q}`).then((j) => {
      if (!here()) return;
      if (j.picture) fill(deep, j.picture);
      else deep.remove();                                 // no Hubble or Webb picture covers this field
      if (j.closeup) closeup(j.closeup);
    }, (err) => here() && fail(deep, err));

    // their piece of the target, and the same piece of your photo: aligned too, a set of its own in the viewer,
    // where your photo is all of it round the piece (its region), so zooming out shows the rest of it
    function closeup(c) {
      const photo = `survey/${encodeURIComponent(c.photo.file)}`;
      const whole = c.region ? `href="${v.large}" data-full="${esc(v.full || "")}" data-region="${esc(JSON.stringify(c.region))}"` : `href="${photo}"`;
      box.insertAdjacentHTML("afterend", `<h3 class="section-label">What ${esc(c.picture.survey)} saw of ${esc(c.object)}
          <small>the same piece of your photo beside theirs</small></h3>
        <div class="survey" id="surveyClose">
          <figure><a ${whole} data-sv-open data-label="Your photo" data-caption="${esc(`<b>${esc(t.name)}</b> · Your photo, the same piece<br>${esc(v.file)}`)}"><img src="${photo}" alt="Your photo, the same piece"></a>
            <figcaption>Your photo · the same piece</figcaption></figure>
          <figure data-sv="close"></figure>
        </div>`);
      fill($("#surveyClose [data-sv=close]"), c.picture);
    }
  }

  /** Your photo and the other telescopes' pictures of its field (or of the close-up), side by side in the viewer
   *  with one zoom for all of them: look round them together. Only the ones loaded so far. */
  function openSurvey(a) {
    const links = [...a.closest(".survey").querySelectorAll("[data-sv-open]")];
    Lightbox.compare(links.map((l) => ({ src: l.getAttribute("href"), full: l.dataset.full || null, caption: l.dataset.caption,
      alt: l.querySelector("img")?.alt, label: l.dataset.label, region: l.dataset.region ? JSON.parse(l.dataset.region) : null })));
  }

  /** Onboard stacks in a row of their own, then one block per stack of the processed images, newest processing first. */
  function versionSections(items, processedOnly = false) {
    const col = (it, i, opts) => (it.frame ? frameColumn(it, i) : versionColumn(it.v, i, { ...opts, star: true }));
    const onboard = processedOnly ? [] : items.map((it, i) => [it, i]).filter(([it]) => !it.frame && it.v.kind !== "final");
    const groups = new Map();
    items.forEach((it, i) => {
      if (it.frame || it.v.kind !== "final") return;
      const k = it.v.stack ? it.v.stack.keys.join("+") : "";
      if (!groups.has(k)) groups.set(k, []);
      groups.get(k).push([it, i]);
    });
    // the target's picture (★) leads its stack, large; the other processings follow, newest first
    const star = modalTarget?.hero?.file;
    const blocks = [...groups.values()].map((g) => g.sort(([a], [b]) => (b.v.file === star) - (a.v.file === star) || (a.v.made < b.v.made ? 1 : -1)))
      .sort(([[a]], [[b]]) => (a.v.date < b.v.date ? -1 : a.v.date > b.v.date ? 1 : 0));
    const head = (v) => {
      if (!v.stack) return `<b>Stack not known</b> <span>what was captured by then</span>`;
      const nights = `${v.nights} night${v.nights === 1 ? "" : "s"}`;
      return `<b>${esc(v.stack.label)}</b> <span>${int(v.frames)} fr · ${hrs(v.hours * 3600)} h · ${nights}</span>`;
    };
    return `${onboard.length ? `<div class="vgroup-head"><b>Onboard</b> <span>the scope's own stacks</span></div>
        <div class="versions">${onboard.map(([it, i]) => col(it, i)).join("")}</div>` : ""}
      ${blocks.map((g) => `<div class="vgroup-head">${head(g[0][0].v)}${g.length > 1 ? ` <span class="muted">· ${g.length} processings</span>` : ""}</div>
        <div class="versions vgroup">${g.map(([it, i], n) => col(it, i, { grouped: true, older: n > 0 })).join("")}</div>`).join("")}`;
  }

  /** The ★ on a version: makes it the target's picture (its card, the Universe view, the survey comparison). */
  function heroStar(v) {
    const hero = modalTarget?.hero;
    // only your own pick is a ★; the newest processed image stands in for the target until you pick one
    const on = !!hero?.picked && hero.file === v.file;
    const tip = !on ? "Make this the target's picture: its card, the Universe view and the sky-survey comparison"
      : "Your pick for the target's picture · click to go back to the newest processed image";
    return `<button type="button" class="hero-star${on ? " on picked" : ""}" data-hero="${esc(v.file)}"
      title="${tip}" aria-label="${on ? "The target's picture" : "Make this the target's picture"}" aria-pressed="${on}">${on ? "★" : "☆"}</button>`;
  }

  // ---------- calibration frames (library/calibration.py): a Dwarf's own masters, matched; the ones you shot ----------
  // a fold of the target window stays as you leave it: open or closed, per layout (fold() in openTarget)
  document.addEventListener("toggle", (e) => {
    const d = e.target;
    if (d instanceof HTMLDetailsElement && d.dataset.winFold) store.set(`fold.${d.dataset.winFold}`, d.open ? "1" : "0");
  }, true);
  const tempSpan = (lo, hi) => (lo === hi ? temp(lo) : `${temp(lo).replace(/ °[CF]$/, "")}–${temp(hi)}`);
  /** A target's calibration, from the files: per night, the master darks a Dwarf keeps that fit the night's exposure,
   *  gain and sensor temperature (it records no link, so a best match), and its factory bias and flats. */
  function calibrationHtml(t, ss) {
    if (t.crop || !ss.some((s) => s.calibration)) return null;
    const darkText = (d) => {
      const what = `${d.exp} s · gain ${d.gain}`;
      if (!d.masters.length) return `<span class="muted" data-tip="${esc(`The scope keeps no master dark at ${what}${d.temps ? ` near ${tempSpan(...d.temps)}` : ""}`)}">no dark at ${what}</span>`;
      const best = d.masters.reduce((x, y) => ((y.n || 0) > (x.n || 0) ? y : x));
      const tip = `Master darks the scope keeps at ${what}${d.temps ? `, for a sensor at ${tempSpan(...d.temps)} this night` : ""}:\n`
        + d.masters.map((m) => `${temp(m.temp)} · ${m.n} dark${m.n === 1 ? "" : "s"} averaged${m.made ? ` · made ${fmtDay(m.made)}` : ""}`).join("\n")
        + "\nThe scope doesn't record which one it used: matched by exposure, gain and temperature.";
      return `<span data-tip="${esc(tip)}">≈ ${best.n} darks at ${temp(best.temp)}${d.masters.length > 1 ? ` <span class="muted">(+${d.masters.length - 1} more)</span>` : ""} <span class="muted">· ${what}</span></span>`;
    };
    const line = (s) => {
      const c = s.calibration || {};
      const parts = [(c.darks || []).map(darkText).join(" · "),
        c.bias?.length || c.flats?.length ? `<span class="muted" data-tip="${esc([...(c.bias || []), ...(c.flats || [])].map((f) => f.file).join("\n"))}">bias and flats: factory</span>` : ""].filter(Boolean);
      return `<li><span class="cal-day">${fmtDay(s.date)} <span class="muted">${WD[parseDay(s.date).getDay()]}</span></span><span>${parts.join(" · ") || `<span class="muted">nothing found</span>`}</span></li>`;
    };
    return { sub: "the scope's own master frames, best match per night",
      body: `<ul class="cal-lines">${ss.map(line).join("")}</ul>
      <p class="footnote">≈ The Dwarf doesn't record which master dark it used, so this is the one that fits the night's exposure, gain and sensor temperature. Hover a line for all of them.</p>` };
  }

  // ---------- AstroBin's acquisition table (Edit image → Acquisition → Import CSV) ----------
  /** One row per night and exposure: what went into this picture, as AstroBin's CSV import wants it. */
  function astrobinRows(t, v) {
    const sessions = S.filter((s) => s.target === t.key && !s.virtual);
    const byNight = new Map();                 // night -> frames of it in this picture (null: all of them)
    if (v.kind === "final" && v.stack?.keys?.length) {
      for (const st of (t.stacks || []).filter((x) => v.stack.keys.includes(x.key))) {
        for (const n of st.nights || []) if (n.frames) byNight.set(n.date, (byNight.get(n.date) || 0) + n.frames);
      }
    } else if (v.kind === "final") {
      for (const s of sessions) if (s.date <= madeDay(v)) byNight.set(s.date, null);
    } else {
      byNight.set(v.date, v.frames || null);   // an onboard stack: that night's
    }
    const rows = [];
    for (const s of sessions.filter((x) => byNight.has(x.date)).sort((a, b) => (a.date < b.date ? -1 : 1))) {
      const groups = s.exposures.filter((e) => e.exp && e.frames);
      const total = groups.reduce((n, e) => n + e.frames, 0);
      const used = byNight.get(s.date);
      const w = s.weather;
      for (const e of groups) {
        // a stack that used some of the night's frames: shared out over its exposures as they were taken
        const number = used == null ? e.frames : Math.round((used * e.frames) / total);
        if (!number) continue;
        rows.push({
          date: s.date, filter: (e.filter && DATA.astrobin_filters?.[e.filter]) || "", number, duration: e.exp,
          gain: e.gain ?? "", bortle: DATA.sites[s.site]?.bortle || "",
          temperature: w ? Math.round(((w.temp_min + w.temp_max) / 2) * 10) / 10 : "",
        });
      }
    }
    return rows;
  }

  function astrobinCsv(rows) {
    const cols = ["date", "filter", "number", "duration", "gain", "bortle", "temperature"];
    return [cols.join(","), ...rows.map((r) => cols.map((c) => r[c]).join(","))].join("\n") + "\n";
  }

  function openAstrobin(t, v) {
    const rows = astrobinRows(t, v);
    const csv = astrobinCsv(rows);
    const frames = rows.reduce((n, r) => n + r.number, 0), secs = rows.reduce((n, r) => n + r.number * r.duration, 0);
    const noFilter = rows.some((r) => !r.filter) && rows.length;
    const el = document.createElement("div");
    el.id = "abEd";
    el.className = "ab-backdrop";
    el.innerHTML = `<div class="ab-ed" role="dialog" aria-modal="true" aria-labelledby="abTitle">
      <h3 id="abTitle">AstroBin acquisition <small>${esc(t.name)} · ${esc(v.file)}</small></h3>
      ${rows.length ? `<p class="ab-sum">${rows.length} row${rows.length === 1 ? "" : "s"} · ${int(frames)} frames · ${dur(secs)}${v.kind === "final" && !v.stack ? " · every night up to the day it was made (no stack known)" : ""}</p>
      <textarea id="abCsv" rows="8" readonly spellcheck="false">${esc(csv)}</textarea>
      <p class="ab-hint">On AstroBin: edit the image → <b>Acquisition</b> → <b>Import CSV</b>, and paste or upload this.
        ${noFilter ? "Filters are left blank: pick them there, or put their AstroBin numbers under <code>astrobin_filters</code> in config/library.yaml." : ""}
        ${rows.some((r) => r.temperature === "") ? "Temperature comes from <i>Look up weather</i> where you've pressed it." : ""}</p>`
        : `<p class="ab-hint">No subs with an exposure length are known for this picture, so there is nothing to put in AstroBin's table.</p>`}
      <div class="ab-actions"><button type="button" class="ghost-btn" data-ab-close>Close</button>
        ${rows.length ? `<button type="button" class="ghost-btn" data-ab-download>Download .csv</button><button type="button" class="ghost-btn ab-copy" data-ab-copy>Copy</button>` : ""}</div>
    </div>`;
    document.body.appendChild(el);
    const opener = document.activeElement;
    const close = () => { el.parentNode?.removeChild(el); document.removeEventListener("keydown", onKey, true); if (opener?.isConnected) opener.focus(); };
    const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } };
    document.addEventListener("keydown", onKey, true);
    el.addEventListener("click", async (e) => {
      if (e.target === el || e.target.closest("[data-ab-close]")) { close(); return; }
      if (e.target.closest("[data-ab-copy]")) {
        const b = e.target.closest("[data-ab-copy]");
        try { await navigator.clipboard.writeText(csv); b.textContent = "Copied"; }
        catch { el.querySelector("#abCsv").select(); document.execCommand("copy"); b.textContent = "Copied"; }
        return;
      }
      if (e.target.closest("[data-ab-download]")) {
        const a = document.createElement("a");
        a.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
        a.download = `${v.file.replace(/\.[^.]+$/, "")}_astrobin.csv`;
        document.body.appendChild(a);
        a.click();
        a.parentNode.removeChild(a);
        setTimeout(() => URL.revokeObjectURL(a.href), 1000);
      }
    });
    (el.querySelector("[data-ab-copy]") || el.querySelector("[data-ab-close]")).focus();
  }

  // ---------- the weather on your nights (Open-Meteo, on request: core/weather.py) ----------
  const US_UNITS = /^en-US\b/i.test(navigator.language || "");
  const temp = (c) => (US_UNITS ? `${Math.round(c * 9 / 5 + 32)} °F` : `${Math.round(c)} °C`);
  const tempDiff = (c) => (US_UNITS ? `${Math.round(c * 9 / 5)} °F` : `${Math.round(c)} °C`);
  const speed = (kmh) => (US_UNITS ? `${Math.round(kmh / 1.609)} mph` : `${Math.round(kmh)} km/h`);

  /** The Sessions table's Sky cell: mean cloud cover, a drop when the air came close to its dew point. */
  function weatherCell(w) {
    if (!w) return `<td class="muted">—</td>`;
    const tip = [`Clouds ${w.cloud}% on average`,
      w.temp_min === w.temp_max ? temp(w.temp_min) : `${temp(w.temp_max)} to ${temp(w.temp_min)}`,
      `humidity up to ${w.humidity}%`,
      `dew point ${temp(w.dew_point)}, the air came within ${tempDiff(Math.max(0, w.spread))} of it${w.dew_risk ? ": dew likely" : ""}`,
      `wind up to ${speed(w.wind)}`, "Open-Meteo"].join(" · ");
    const cloud = `<svg class="wx-ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" aria-hidden="true"><path d="M4.5 12.5h7a2.8 2.8 0 00.4-5.6A4 4 0 004.3 7.6 2.5 2.5 0 004.5 12.5z"/></svg>`;
    const drop = w.dew_risk ? ` <svg class="wx-dew" viewBox="0 0 16 16" aria-label="dew likely"><path d="M8 2.5C6 5.5 4.5 7.6 4.5 9.6a3.5 3.5 0 007 0c0-2-1.5-4.1-3.5-7.1z"/></svg>` : "";
    return `<td class="wx-cell" data-tip="${esc(tip)}">${cloud}${w.cloud}% <span class="muted">· ${temp(w.temp_min)}</span>${drop}</td>`;
  }

  /** "Look up weather" beside the Sessions heading, while some night with a position has none yet. */
  function weatherBtn(t, sessions) {
    if (t.crop || !sessions.some((s) => !s.weather && s.virtual !== true)) return "";
    return `<button type="button" class="ghost-btn wx-btn" data-weather
      title="Asks Open-Meteo for these nights' clouds, temperature, humidity, dew point and wind. It sends your site's position, rounded to about 10 km, and the dates; nothing else. Each night is asked about once.">Look up weather</button>`;
  }

  async function lookUpWeather(t, btn) {
    btn.disabled = true;
    btn.textContent = "Asking Open-Meteo…";
    try {
      const j = await api("api/weather", { target: t.key });
      for (const s of S) if (s.target === t.key && j.weather[s.id]) s.weather = j.weather[s.id];   // data.json has it too
      const top = $("#modal").scrollTop;
      openTarget(t.key);
      $("#modal").scrollTop = top;
      if (j.missing) {
        const b = $("[data-weather]");
        if (b) b.title = `${j.missing} day${j.missing === 1 ? " isn't" : "s aren't"} in Open-Meteo's records yet; try again in a few days.`;
      }
    } catch (err) {
      btn.disabled = false;
      btn.textContent = "Look up weather";
      btn.title = err.message;
      showTip(esc(err.message), btn.getBoundingClientRect().left, btn.getBoundingClientRect().bottom + 8, btn);
    }
  }

  // ---------- your notes and ratings (config/notes.yaml, library/notes.py) ----------
  const starsHtml = (n) => `<span class="own-stars" title="Your rating: ${n} of 5" aria-label="${n} of 5 stars">${"★".repeat(n)}<span class="off">${"★".repeat(5 - n)}</span></span>`;

  /** The button that opens the note editor for a night (its date) or a picture (its file name). */
  function noteBtn(kind, item, x, labelled = false) {
    const has = x.note || x.rating;
    const tip = has ? "Edit your note and rating" : kind === "nights" ? "Add a note or rating for this night" : "Add a note or rating for this picture";
    return `<button type="button" class="${labelled ? "post-btn" : "note-btn"}${has ? " has" : ""}" data-note-kind="${kind}" data-note-item="${esc(item)}" title="${tip}" aria-label="${tip}">${labelled ? (has ? "Note ✓" : "Note")
      : `<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" aria-hidden="true"><path d="M3 13l1-3.5 6.8-6.8a1.6 1.6 0 012.3 2.3L6.3 11.8 3 13z"/><path d="M9.8 3.7l2.4 2.4"/></svg>`}</button>`;
  }

  let noteEd = null;           // the open note: {t, kind, item, x, rating, opener}
  function openNote(t, kind, item) {
    const x = kind === "nights" ? S.find((s) => s.target === t.key && s.date === item) : t.versions.find((v) => v.file === item);
    if (!x) return;
    closeNote();
    noteEd = { t, kind, item, x, rating: x.rating || 0, opener: document.activeElement };
    const what = kind === "nights" ? `night of ${fmtDayYear(item)}` : item;
    const el = document.createElement("div");
    el.id = "noteEd";
    el.className = "note-backdrop";
    el.innerHTML = `<div class="note-ed" role="dialog" aria-modal="true" aria-labelledby="noteEdTitle">
      <h3 id="noteEdTitle">${esc(t.name)} <small>${esc(what)}</small></h3>
      <div class="note-rate" role="radiogroup" aria-label="Your rating">${[1, 2, 3, 4, 5].map((n) =>
        `<button type="button" data-rate="${n}" role="radio" aria-label="${n} of 5" title="${n} of 5 · click the same star again to clear">★</button>`).join("")}</div>
      <textarea id="noteText" rows="5" maxlength="2000" placeholder="${kind === "nights" ? "Seeing, clouds, wind, dew, what went wrong or right…" : "How you processed it, what you'd change, why it's a favourite…"}">${esc(x.note || "")}</textarea>
      <p class="note-msg">Kept in config/notes.yaml, on this computer only. Ctrl+Enter saves.</p>
      <div class="note-actions"><button type="button" class="ghost-btn" data-note-cancel>Cancel</button><button type="button" class="ghost-btn primary" data-note-save>Save</button></div>
    </div>`;
    document.body.appendChild(el);
    paintRating();
    el.addEventListener("click", (e) => {
      if (e.target === el || e.target.closest("[data-note-cancel]")) { closeNote(); return; }
      const r = e.target.closest("[data-rate]");
      if (r) { noteEd.rating = +r.dataset.rate === noteEd.rating ? 0 : +r.dataset.rate; paintRating(); return; }
      if (e.target.closest("[data-note-save]")) saveNote();
    });
    el.querySelector("#noteText").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) saveNote(); });
    el.querySelector("#noteText").focus();
  }

  function paintRating() {
    $$("#noteEd [data-rate]").forEach((b) => {
      b.classList.toggle("on", +b.dataset.rate <= noteEd.rating);
      b.setAttribute("aria-checked", String(+b.dataset.rate === noteEd.rating));
    });
  }

  function closeNote() {
    const el = $("#noteEd");
    if (el) el.parentNode.removeChild(el);
    if (noteEd?.opener?.isConnected) noteEd.opener.focus();
    noteEd = null;
  }

  async function saveNote() {
    const ed = noteEd, el = $("#noteEd");
    if (!ed || !el) return;
    const btn = el.querySelector("[data-note-save]");
    btn.disabled = true;
    try {
      const j = await api("api/notes", { target: ed.t.key, kind: ed.kind, item: ed.item, note: el.querySelector("#noteText").value, rating: ed.rating });
      // the server changed data.json too: change the page's copy instead of loading it all again
      const rows = ed.kind === "nights" ? S.filter((s) => s.target === ed.t.key && s.date === ed.item) : ed.t.versions.filter((v) => v.file === ed.item);
      for (const r of rows) { r.note = j.note || undefined; r.rating = j.rating || undefined; }
      const top = $("#modal").scrollTop;
      closeNote();
      index();
      render();
      openTarget(ed.t.key);
      $("#modal").scrollTop = top;
    } catch (err) {
      btn.disabled = false;
      el.querySelector(".note-msg").textContent = err.message;
    }
  }

  async function setHero(btn) {
    const t = modalTarget, file = btn.dataset.hero;
    const hero = t.hero;
    // the picked one again: back to the newest; anything else (the automatic one too): pin it
    const pick = hero?.file === file && hero.picked ? null : file;
    btn.disabled = true;
    try {
      await api("api/hero", { target: t.key, file: pick });
      const top = $("#modal").scrollTop;
      await load();
      openTarget(t.key);
      $("#modal").scrollTop = top;
    } catch (err) {
      btn.disabled = false;
      btn.title = err.message;
    }
  }

  function versionColumn(v, i, { grouped = false, older = false, frameCrop = false, star = false } = {}) {
    const kind = kindLabel(v);
    const processed = v.kind === "final" || v.kind === "crop";
    const nights = `${v.nights} night${v.nights === 1 ? "" : "s"}`;
    const stats = grouped ? ""
      : processed
      ? (v.stack ? `${int(v.frames)} fr · ${hrs(v.hours * 3600)} h · ${nights}` : `${hrs(v.hours * 3600)} h · ${nights} by then`)
      : v.kind === "stack" ? `${int(v.frames)} fr · ${dur(v.hours * 3600)}` : "";
    const also = v.also?.length ? `\nAlso saved as ${v.also.join(", ")}` : "";
    // a processed image is dated by the nights in its stack; the day it was made is the small print
    const date = v.kind === "final" && v.stack ? nightRange(v.stack.first, v.stack.last) : fmtDay(v.date);
    const made = v.kind === "final" ? ` ${fmtDay(madeDay(v))}` : "";
    return `<div class="version${processed ? " final" : ""}${older ? " older" : ""}">
      <button class="version-img" type="button" data-version="${i}" aria-label="View ${kind.toLowerCase()} from ${fmtDayYear(madeDay(v))}"><img src="${v.card}" alt="" loading="lazy">
        ${frameCrop ? `<i class="chip frame" title="Cut from the frame: this crop is the target's picture">Frame</i>` : ""}</button>
      ${star && v.card ? heroStar(v) : ""}
      <div class="version-text">
        <div class="version-date">${date}</div>
        <div class="version-kind">${kind}${made}${v.solved ? ` <span class="solved-dot" title="Plate-solved">◎</span>` : ""}</div>
        ${stats ? `<div class="version-stats">${stats}</div>` : ""}
        ${processed && (!grouped || v.stack?.how === "guess") ? stackNote(v) : ""}
        ${v.rating || v.note ? `<div class="version-note">${v.rating ? starsHtml(v.rating) : ""}${v.note ? `<span class="own-note" title="${esc(v.note)}">${esc(v.note)}</span>` : ""}</div>` : ""}
        ${processed ? `<div class="version-detail" title="${esc(v.file + also)}">${esc(v.kind === "crop" ? v.file : v.detail)}${v.also?.length ? ` <span class="muted">×${v.also.length + 1}</span>` : ""}</div>` : ""}
        <div class="version-btns">${v.kind === "final" ? `<button type="button" class="post-btn" data-solve-v="${i}" title="${v.solved ? "What's in this image: its objects, the stars' distances, 3D, the time machine, asteroids"
            : "Plate-solve this image with Siril to find what's in it: its objects, the stars' distances, 3D, the time machine, asteroids"}">Explore</button>` : ""}
          <button type="button" class="post-btn" data-post="${i}" title="Instagram cards of this image">Cards</button>
          ${v.kind === "final" || v.kind === "stack" ? `<button type="button" class="post-btn" data-astrobin="${i}" title="AstroBin's acquisition table for this picture (nights, frames, exposure, gain, Bortle), to paste or upload in AstroBin's Import CSV">AstroBin</button>` : ""}
          ${v.kind === "crop" ? "" : noteBtn("images", v.file, v, true)}
          ${v.kind === "final" && v.solved ? `<button type="button" class="post-btn" data-video-v="${i}" title="Videos of this image: tours of the photo, and stories (HR diagram, time machine, asteroid, stacking)">Video</button>` : ""}</div>
      </div>
    </div>`;
  }

  /** The stack a processed image was made from, as its file name says (…_310f…); a guess when it says none. */
  function stackNote(v) {
    if (!v.stack) return "";
    const guess = v.stack.how === "guess";
    const why = { guess: "Not in the file name: the newest stack saved before this image. Name the file …_<frames>f… to say which.",
      name: "Taken from the file name", confirmed: "Set in config/versions.yaml" }[v.stack.how] || "";
    return `<div class="version-stack${guess ? " guess" : ""}" title="${esc(why)}">
      ${guess ? `<span class="guess-chip">guess</span>` : ""}from ${esc(v.stack.label)}</div>`;
  }

  /** One stack: when, how, and which nights went into it (for StackingWizard: used of the subs on disk). */
  function stackRow(s) {
    const wiz = s.tool === "StackingWizard";
    const nights = s.nights.filter((n) => n.frames || n.on_disk).map((n) => {
      const tip = wiz ? `${int(n.frames)} of ${int(n.on_disk)} subs on the canvas · ${int(n.graded_out)} graded out · ${int(n.skipped)} could not be registered`
        : `${s.exact ? "" : "about "}${int(n.frames)} frames · ${hrs(n.hours * 3600)} h`;
      const val = wiz ? `${int(n.frames)}<span class="muted">/${int(n.on_disk)}</span>` : `${s.exact ? "" : "~"}${int(n.frames)}`;
      return `<span class="night-use${n.frames ? "" : " zero"}" data-tip="${esc(tip)}">${fmtDay(n.date)} ${val}</span>`;
    }).join("");
    const rejected = s.rejected != null;     // in a rejected/ folder; the reason is its <stack>_why.txt
    return `<tr${rejected ? ` class="rejected"` : ""}>
      <td title="${esc(s.file || s.key)}">${esc(s.label)}${rejected ? ` <span class="rejected-chip">rejected</span>` : ""}</td>
      <td>${fmtDay(s.made)}</td>
      <td class="muted">${esc([wiz ? "Stacking Wizard" : s.tool, s.detail].filter(Boolean).join(" · "))}${rejected && s.rejected
        ? `<div class="rejected-why">${esc(s.rejected)}</div>` : ""}</td>
      <td class="r">${int(s.frames)}</td>
      <td class="r hl">${hrs(s.hours * 3600)}</td>
      <td class="nights-used">${nights}</td>
    </tr>`;
  }

  async function makeStackSet(btn) {
    const nights = [...document.querySelectorAll(".night-pick:checked")].map((c) => c.value);
    const msg = btn.parentElement.querySelector(".stackset-msg");
    if (!nights.length) { msg.textContent = "Tick the nights to stack first."; return; }
    btn.disabled = true;
    try {
      const j = await api("api/stackset", { target: btn.dataset.stackset, nights });
      await reopenWith(`${j.linked ? `Linked ${int(j.linked)} subs` : "Nothing new to link"}${j.existing ? ` (${int(j.existing)} were already there)` : ""} into
        <code>${esc(j.folder)}</code>. Point Stacking Wizard at that folder; its stack and receipt land there and the next scan picks them up.
        ${j.exposures.length > 1 ? `<br>Mixed exposures (${j.exposures.map((e) => `${e} s`).join(", ")}): the wizard drizzles them onto one canvas.` : ""}`);
    } catch (err) {
      msg.textContent = err.message;
      btn.disabled = false;
    }
  }

  /** One stacking set of the target: its nights, and Remove unless a stack or receipt is still inside. */
  function stackSetRow(s) {
    const nights = s.nights.map((n) => `${fmtDay(n.date)} <span class="muted">${int(n.subs)}</span>`).join(" · ");
    const action = s.keep.length
      ? `<span class="ss-keep" title="${esc(s.keep.join("\n"))}">Holds a stack · move it and its receipt to PROCESSED first</span>`
      : `<button type="button" class="ghost-btn ss-remove" data-remove-set="${esc(s.name)}" data-links="${s.links}">Remove</button>`;
    return `<div class="stackset-row">
      <div class="ss-main"><code title="${esc(s.folder)}">${esc(s.name)}</code>
        <span class="muted">${int(s.links)} link${s.links === 1 ? "" : "s"}${nights ? ` · ${nights}` : ""}</span>
        ${s.other.length ? `<span class="muted ss-other" title="${esc(s.other.join("\n"))}">also ${esc(s.other.join(", "))}</span>` : ""}</div>
      ${action}
    </div>`;
  }

  async function removeStackSet(btn) {
    const name = btn.dataset.removeSet;
    if (!confirm(`Remove the ${btn.dataset.links} links in ${name}?\n\nYour subs stay in your telescope's folder; only the links go.`)) return;
    btn.disabled = true;
    try {
      const j = await api("api/stackset", { remove: name });
      await reopenWith(`Removed ${int(j.removed)} links from <code>${esc(j.name)}</code>.${j.folder_removed ? " The folder is gone."
        : ` Left in its folder (not links, so not touched): ${esc(j.left.join(", "))}.`}`);
    } catch (err) {
      btn.disabled = false;
      const msg = document.querySelector(".stackset-msg");
      if (msg) msg.textContent = err.message;
    }
  }

  /** Read the new scan, open the same target where it was, and say what happened under the stacking-set button. */
  async function reopenWith(html) {
    const top = $("#modal").scrollTop;
    await load();
    if (modalTarget) { openTarget(modalTarget.key); $("#modal").scrollTop = top; }
    const msg = document.querySelector(".stackset-msg");
    if (msg) msg.innerHTML = html;
  }

  function frameColumn(it, i) {
    return `<div class="version final">
      <button class="version-img frame-fig" type="button" data-version="${i}" aria-label="View the whole frame with the crop outlined">
        <img src="${it.card}" alt="" loading="lazy">${frameSvg(it.frame)}</button>
      <div class="version-text">
        <div class="version-date">Full frame</div>
        <div class="version-kind">${esc(it.title)} · crop outlined</div>
        <div class="version-detail" title="${esc(it.file)}">${esc(it.file)}</div>
      </div>
    </div>`;
  }

  /** What the lightbox steps through: the versions, and for a crop also the whole frame it was cut from. */
  function lightboxItems(t) {
    const items = t.versions.map((v) => ({ v, large: v.large, full: v.full, card: v.card, kind: v.kind === "stack" ? `Onboard stack · ${int(v.frames)} frames` : kindLabel(v),
      date: madeDay(v), file: v.kind === "crop" ? v.detail : v.file, title: t.name }));
    if (t.crop) {
      const f = t.crop.frame;
      items.push({ frame: f, large: f.large, full: f.full, card: f.card, kind: "Full frame, crop outlined", date: f.date, file: f.file, title: t.crop.parent_name });
    }
    return items;
  }

  function sessionRow(s, pickable = false, opts = {}) {
    const d = parseDay(s.date);
    // one line per exposure length and gain, the frames beside what each was shot at
    const frames = s.exposures.length
      ? s.exposures.map((e) => int(e.frames)).join("<br>")
      : `${int(s.photos)} <span class="muted">photo${s.photos === 1 ? "" : "s"}${s.videos ? ` + ${s.videos} video${s.videos === 1 ? "" : "s"}` : ""}</span>`;
    const shutter = s.exposures.map((e) => (e.exp ? `${e.exp} s` : "—")).join("<br>") || "—";
    const gain = s.exposures.map((e) => (e.gain != null ? e.gain : "—")).join("<br>") || "—";
    const bortle = DATA.sites[s.site]?.bortle;
    const subs = s.exposures.reduce((n, e) => n + e.subs, 0);
    const why = s.source === "onboard stacks" ? `Counted from the onboard stacks (${int(subs)} subs on disk)` : "";
    const window = s.start && s.end ? `${hhmm(s.start)}–${hhmm(s.end)}` : s.end ? `until ${hhmm(s.end)}` : "—";
    const filters = s.filters.map((f) => FILTER_SHORT[f.code] || f.code).join(", ") || "—";
    const inStacks = (s.stacks || []).filter((u) => u.frames).map((u) => `<span data-tip="${esc(u.tool === "StackingWizard"
      ? `${int(u.frames)} of ${int(u.on_disk)} subs · ${int(u.graded_out)} graded out · ${int(u.skipped)} could not be registered`
      : `${u.exact ? "" : "about "}${int(u.frames)} frames of this night`)}"${u.rejected ? ` class="muted"` : ""}>${u.exact ? "" : "~"}${int(u.frames)} in ${esc(u.label)}${u.rejected ? " (rejected)" : ""}</span>`).join("<br>") || "—";
    const hasSubs = s.exposures.some((e) => e.subs);
    return `<tr>
      ${pickable ? `<td>${hasSubs ? `<input type="checkbox" class="night-pick" value="${s.date}" aria-label="Pick ${fmtDay(s.date)}">` : ""}</td>` : ""}
      <td class="night-cell">${fmtDay(s.date)} <span class="muted">${WD[d.getDay()]}</span>${s.rating ? ` ${starsHtml(s.rating)}` : ""}${noteBtn("nights", s.date, s, !!opts.labelled)}</td>
      ${opts.place === false ? "" : `<td>${esc(sessionPlace(s))}${bortle ? ` <span class="muted">· Bortle ${esc(String(bortle))}</span>` : ""}</td>`}
      <td>${esc(filters)}</td>
      <td class="r" ${why ? `data-tip="${esc(why)}"` : ""}>${frames}${why ? ` <span class="muted">*</span>` : ""}</td>
      <td class="r muted">${shutter}</td>
      <td class="r muted">${gain}</td>
      <td class="r muted"${s.sensor_temp ? ` data-tip="Sensor temperature over the night, lowest to highest: what the darks have to match"` : ""}>${s.sensor_temp ? tempSpan(...s.sensor_temp) : "—"}</td>
      <td class="r hl">${dur(s.seconds)}</td>
      <td class="muted">${window}</td>
      ${moonCell(s.moon, T[s.target]?.name)}
      ${weatherCell(s.weather)}
      ${opts.stacks === false ? "" : `<td class="muted">${inStacks}</td>`}
    </tr>${s.note ? `<tr class="note-row"><td colspan="100"><p class="own-note">${esc(s.note)}</p></td></tr>` : ""}`;
  }

  /** The Moon's phase as a small disc, lit on the right while waxing (as seen from the northern hemisphere). */
  function moonIcon(illum, waxing) {
    const k = Math.min(1, Math.max(0, illum / 100)), r = 6, rx = Math.abs(1 - 2 * k) * r;
    const side = waxing ? 1 : 0;                    // the lit limb's half: right while waxing
    const term = k > 0.5 ? side : 1 - side;         // the terminator bulges toward the dark side once more than half is lit
    const lit = k <= 0.01 ? "" : k >= 0.99 ? `<circle cx="7" cy="7" r="${r}" class="moon-lit"/>`
      : `<path class="moon-lit" d="M7 1 A${r} ${r} 0 0 ${side} 7 13 A${rx.toFixed(2)} ${r} 0 0 ${term} 7 1Z"/>`;
    return `<svg class="moon-ico" viewBox="0 0 14 14" aria-hidden="true"><circle cx="7" cy="7" r="${r}" class="moon-dark"/>${lit}</svg>`;
  }

  /** A session's Moon (core/moon.py): how much was lit, how far from the target, how long it was up. */
  function moonCell(m, name) {
    if (!m) return `<td class="muted">—</td>`;
    const down = m.up_minutes === 0, all = m.window_minutes && m.up_minutes >= m.window_minutes;
    const up = m.up_minutes == null ? "" : down ? "below the horizon the whole time"
      : all ? "up the whole time" : `up for ${dur(m.up_minutes * 60)} of ${dur(m.window_minutes * 60)}`;
    const tip = [`${m.phase}, ${m.illum}% lit`, m.sep != null ? `${m.sep}° from ${name || "the target"}` : "", up]
      .filter(Boolean).join(" · ");
    return `<td class="moon-cell${down ? " muted" : ""}" data-tip="${esc(tip)}">${moonIcon(m.illum, m.waxing)}${m.illum}%${
      down ? ` <span class="muted">· not up</span>` : m.sep != null ? ` <span class="muted">· ${m.sep}°</span>` : ""}</td>`;
  }

  /** Back to the target this one was opened from, where it was scrolled to. */
  function goBack() {
    const prev = trail.pop();
    if (!prev) return;
    openTarget(prev.key);
    $("#modal").scrollTop = prev.top;
  }

  function closeModal() {
    $("#modal").hidden = true;
    document.body.style.overflow = "";
    modalTarget = null;
    trail = [];
    history.replaceState(null, "", location.pathname + location.search);
    lastFocus?.focus?.();
  }

  // ---------- lightbox ----------
  // the viewer is lightbox.js (the Universe view uses it too); this gives it a target's versions
  const COMPARABLE = ["final", "stack", "photo"];
  /** What the version slider can put against another: any plate-solved image of the target (it lines them up by their solves). */
  const comparable = (it) => COMPARABLE.includes(it.v?.kind) && !!it.v.solved;

  function openLightbox(t, i) {
    const items = lightboxItems(t);
    const compare = items.filter(comparable).length > 1;
    Lightbox.open(items.map((it) => ({
      src: it.large, full: it.full, alt: `${it.title}, ${it.kind}, ${fmtDayYear(it.date)}`,
      caption: `<b>${esc(it.title)}</b> · ${esc(it.kind)} · ${fmtDayYear(it.date)}<br>${esc(it.file)}`,
      overlay: it.frame ? frameSvg(it.frame, "none") : "",
      cards: it.v ? () => openPost(t, it.v) : null,
      keep: it.v?.kind === "final" ? (turns) => keepTurn(t, it.v, turns) : null,
      compare: compare && comparable(it) ? () => compareVersions(t, it) : null,
    })), i);
  }

  /** The viewer's Keep button: turn the processed picture's file for good (library/rotate.py), then show it again. */
  async function keepTurn(t, v, turns) {
    await api("api/rotate", { target: t.key, file: v.file, turns });
    await load();
    if (modalTarget) openTarget(modalTarget.key);
    const fresh = T[t.key];
    if (fresh) openLightbox(fresh, Math.max(0, lightboxItems(fresh).findIndex((x) => x.v?.file === v.file)));
  }

  /** Two images of the target as a slider (S in the viewer), each side chosen from all the plate-solved ones: the
   *  processed versions, the Seestar's onboard stacks and photos. The right one is moved onto the left one's pixels
   *  through the two plate solves. Offered only where two are solved (Solve all). Starts with the one made just before
   *  the open one. `view` is where the zoom and the divider were, when a side is swapped for another. */
  function compareVersions(t, left, right, view) {
    const all = lightboxItems(t).filter(comparable);
    if (all.length < 2) return;
    const id = (it) => it.v.file;
    const tag = (it) => { const s = it.v.file.replace(/\.[^.]+$/, ""); return s.match(/_(\d+f_v\d+.*)$/)?.[1] || s; };
    const name = (it) => (it.v.kind === "final" ? tag(it) : it.kind);
    const label = (it) => `${it.v.kind === "final" ? `${tag(it)} · ${fmtDay(it.date)}` : it.v.kind === "stack" ? `${fmtDay(it.date)} · ${int(it.v.frames)} fr` : `Photo · ${fmtDay(it.date)}`}`;
    const caption = (it, note = "") => `<b>${esc(t.name)}</b> · ${esc(name(it))} · ${fmtDayYear(it.date)}${note ? `<br>${note}` : ""}<br>${esc(it.file)}`;
    const when = (it) => it.v.made || it.v.date;
    if (!right) {                       // the processed one made just before, else just after, else the newest of the rest
      const rest = all.filter((it) => id(it) !== id(left));
      const finals = rest.filter((it) => it.v.kind === "final").sort((a, b) => (when(a) < when(b) ? -1 : 1));
      right = finals.filter((it) => when(it) < when(left)).at(-1) || finals[0] || rest.sort((a, b) => (when(a) < when(b) ? 1 : -1))[0];
    }
    const group = (title, kind) => ({ label: title, options: all.filter((it) => it.v.kind === kind)
      .sort((a, b) => (when(a) < when(b) ? 1 : -1)).map((it) => ({ value: id(it), label: label(it) })) });
    const groups = [group("Processed", "final"), group("Onboard stacks", "stack"), group("Photos", "photo")].filter((g) => g.options.length);
    const mine = { src: left.large, full: left.full, label: name(left), alt: `${t.name}, ${name(left)}`, caption: caption(left) };
    const theirs = {
      label: name(right), alt: `${t.name}, ${name(right)}`, caption: caption(right), waiting: "Moving it onto the same pixels…",
      later: async () => {
        try {
          const j = await api(`api/vcompare?${new URLSearchParams({ target: t.key, file: id(left), other: id(right) })}`);
          return { src: `survey/${encodeURIComponent(j.file)}`, caption: caption(right, `Moved onto the left picture's pixels by plate solve`) };
        } catch (err) {         // not plate-solved: each fitted to its pane, which is only right where the framing is the same
          return { src: right.large, full: right.full, caption: caption(right, `Not lined up: ${esc(err.message)}`) };
        }
      },
    };
    const pick = (side, value, now) => {
      const chosen = all.find((it) => id(it) === value);
      let [l, r] = [left, right];
      if (side === "swap") [l, r] = [r, l];
      else if (side === "left" && chosen) { if (id(chosen) === id(r)) r = l; l = chosen; }       // the same on both sides: they trade places
      else if (side === "right" && chosen) { if (id(chosen) === id(l)) l = r; r = chosen; }
      compareVersions(t, l, r, now);
    };
    // the ★ by each chooser, as on the versions in the target window: your pick for the target's picture
    const star = {
      on: (file) => !!(modalTarget?.hero?.picked && modalTarget.hero.file === file),
      toggle: async (file) => {
        const hero = modalTarget?.hero;
        await api("api/hero", { target: t.key, file: hero?.picked && hero.file === file ? null : file });
        const top = $("#modal").scrollTop;
        await load();
        openTarget(t.key);                       // the window behind shows the new ★ too
        $("#modal").scrollTop = top;
      },
    };
    Lightbox.compare([mine, theirs], { mode: view?.mode || "slider", view, choosers: { groups, left: id(left), right: id(right), pick, star } });
  }

  // ---------- Instagram cards ----------
  // The cards of one image (a processed version, an onboard stack or a crop). What the scan knows (object,
  // night, site, subs, integration) is shown, not asked: the panel asks for the crop, the cards, the language
  // and your own words. Render saves sessions/<image>.yaml and the PNGs in output/cards/<image>/.
  const CARD_LABEL = {
    glass_cover: ["Cover", "Your photo with the name on top and a few numbers in plain words along the bottom"],
    glass_starless: ["Without the stars", "The cover's crop of the starless copy (<image>_starless.jpg): next to the cover, a swipe takes the stars away"],
    glass_frame: ["What's in this frame", "Your photo with a ring and a name tag on each plate-solved object you pick, and how far the farthest is"],
    glass_stars: ["The stars in this photo", "How many stars Gaia measured in it, a histogram of how far they are, and the nearest and the farthest ringed on your photo"],
    glass_hr: ["What kind of stars", "The stars of your photo on an HR diagram: their colour against their true brightness, from Gaia, the Sun among them"],
    glass_compare: ["Your telescope vs Hubble", "The same patch of sky from Hubble or Webb under yours, star for star, with their credit on the card"],
    glass_session: ["Imaging session","Altitude through the night, the sky dome over your site, the big numbers and how it was captured"],
    glass_galaxy: ["Galactic radar", "Top-down: galactic longitude and log distance from the Sun, on glass"],
    glass_galaxy3d: ["Galactic 3D", "The galactic plane as a tilted disc, the object lifted off it by its latitude, on glass"],
    glass_milkyway: ["Milky Way to scale", "The whole galaxy at linear scale with the Sun and the object, on glass"],
    object: ["Data card", "Your photo with the technical readout and the altitude trace"],
    light: ["When that light left", "How long the light travelled, on a timeline of history"],
    ladder: ["Distance ladder", "From the Moon to Andromeda, with the object on the ruler"],
    galaxy: ["Galactic radar", "Top-down: galactic longitude and log distance from the Sun"],
    galaxy3d: ["Galactic 3D", "The galactic plane as a tilted disc, the object lifted off it by its latitude"],
    milkyway: ["Milky Way to scale", "The whole galaxy at linear scale with the Sun and the object"],
    universe_sky: ["On the sky", "From the Universe view: the target alone among the constellations, as seen from Earth, with your photo on its ring"],
  };
  const NEEDS_DISTANCE = new Set(["light", "ladder", "galaxy", "galaxy3d", "milkyway", "glass_galaxy", "glass_galaxy3d", "glass_milkyway"]);
  const DEFAULT_CARDS = ["glass_cover", "glass_frame", "glass_session", "object", "light", "galaxy"];
  /** Why a card can't be made from this image, or "" when it can. */
  const cardOff = (c, st) => (!st.facts.distance && NEEDS_DISTANCE.has(c) ? "Needs a distance, and the catalog has none"
    : c === "glass_frame" && !st.frame ? (pc.v.kind === "final" ? "Plate-solve this image first (Solve, next to Cards)"
      : "Only for a processed image that is plate-solved")
    : c === "glass_starless" && !st.starless ? "Needs the same image without its stars beside it, named <image>_starless.jpg"
    : (c === "glass_stars" || c === "glass_hr") && st.stardist === false ? "Only for a processed image that is plate-solved (Solve, next to Cards)"
    : c === "glass_compare" && st.compare === false ? "Hubble and Webb have nothing of this field (or the image isn't plate-solved)" : "");
  const ZOOM_MAX = 8;
  // the card's shape: 3:4 (1080 × 1440) unless 4:5 is picked; the crop, the bands and the preview follow it
  const cardAspect = () => (pc.st.sizes[pc.edits.aspect] ? pc.edits.aspect : "3:4");
  const cardSize = () => pc.st.sizes[cardAspect()];
  const minWords = (m) => (m < 60 ? `${Math.max(1, Math.round(m))} min` : `${Math.floor(m / 60)} h${Math.round(m % 60) ? ` ${Math.round(m % 60)} min` : ""}`);
  let pc = null;      // the open cards panel
  let trash = "Recycle Bin";   // where a delete goes on the PC: the Trash on macOS and Linux (api/setup)

  /** The cards panel of an image; `video` opens it on its Video tab (true), or on that story or tour ("time", "hr"…). */
  async function openPost(t, v, video = null) {
    hideTip();
    Lightbox.close();
    pc = { t, v, st: null, busy: "Loading…", msg: "", tab: "crop", pv: new Map() };
    $("#poster").hidden = false;
    document.body.style.overflow = "hidden";
    renderPost();
    try {
      const st = await api(`api/post?${new URLSearchParams({ target: t.key, file: v.file })}`);
      if (!pc || pc.v !== v) return;
      applyPostState(st);
    } catch (err) {
      pc.busy = "";
      pc.msg = `Could not load: ${err.message}`;
    }
    renderPost();
    loadRedo();
    if (!video || !pc?.st || pc.v !== v) return;
    if (!pc.st.frame) { pc.msg = "A video needs this image plate-solved: Explore it first."; renderPost(); return; }
    await openVideo();
    const vid = pc?.vid;
    if (typeof video === "string" && vid?.st && vid.opening !== video && !openingMissing(video)) { vid.opening = video; replanVideo(); }
  }

  /** The panel's choices from what the server says of the image: the design, cards and languages of its last render. */
  function applyPostState(st) {
    const done = st.rendered.map((r) => r.card);
    const ds = Object.keys(st.designs);       // config/library.yaml's card_designs: classic, glass or both
    const fits = (d) => done.length && done.every((c) => st.designs[d].includes(c));
    Object.assign(pc, {
      st, edits: st.edits, busy: "",
      // the design and cards of the last render, or the cover and the session on glass
      design: ds.find(fits) || (ds.includes("glass") ? "glass" : ds[0]),
      cards: new Set(done.length ? done : DEFAULT_CARDS.filter((c) => ds.some((d) => st.designs[d].includes(c)))),
      langs: new Set(st.rendered.length ? st.rendered.map((r) => r.lang) : ["en"]),
      highres: st.rendered.some((r) => r.scale !== 1),
    });
  }

  function closePost() {
    if (!pc) return;
    pc = null;                        // a render keeps going on the server; the corner note shows it now
    $("#ppPark")?.remove();
    $("#poster").hidden = true;
    $("#poster").innerHTML = "";
    if ($("#modal").hidden) document.body.style.overflow = "";
    drawJobs();
  }

  // ---------- the same set again ----------
  // What an older picture of the target got (its cards and videos, read from the file names in its output
  // folder, with its crop, words and tour stops from its session) made again for this one, in one go. The server
  // works out what this picture allows; the panel says what will be made, and the button starts it.
  const VIDEO_KIND = { tour: "Tour", zoom: "Slow zoom", fly: "3D fly-in", flyorbit: "3D fly-in + orbit", flyout: "3D fly-out", orbit: "3D orbit", hr: "HR diagram (card)",
    hrclean: "HR diagram", hrsort: "HR diagram (stars sorting)", time: "Time machine", asteroid: "Asteroid", stack: "Stacking" };
  const langsWords = (ls) => ls.map((l) => l.toUpperCase()).join("+");

  async function loadRedo(from = "") {
    const p = pc;
    if (!p?.st?.redo?.length) return;
    try {
      const j = await api(`api/redo?${new URLSearchParams({ target: p.t.key, file: p.v.file, from })}`);
      if (pc === p) pc.redo = { plan: j.plan, sources: j.sources, from: j.plan?.source, msg: "" };
    } catch (err) {
      if (pc === p) pc.redo = { ...pc.redo, msg: err.message };
    }
    if (pc === p) renderPost();
  }

  function redoHtml() {
    const r = pc.redo, srcs = pc.st.redo;
    if (!srcs?.length) return "";
    const p = r?.plan;
    const label = (s) => `${esc(s.label)} · ${s.cards} card${s.cards === 1 ? "" : "s"}${s.videos ? ` · ${s.videos} video${s.videos === 1 ? "" : "s"}` : ""}`;
    const from = srcs.length > 1
      ? `<select class="pc-redo-from" data-pc-redo-from aria-label="Copy the set of">${srcs.map((s) => `<option value="${esc(s.file)}"${s.file === r?.from ? " selected" : ""}>${label(s)}</option>`).join("")}</select>`
      : `<div class="pc-redo-src">${label(srcs[0])}</div>`;
    let body = `<p class="pc-hint">${esc(r?.msg || "Looking at what was made…")}</p>`;
    if (p) {
      const all = [...new Set(p.cards.flatMap((c) => c.langs))];
      const cardLine = p.cards.length ? `<li><b>${p.cards.length} card${p.cards.length === 1 ? "" : "s"}</b> · ${langsWords(all)}${p.cards.some((c) => c.highres) ? " · + 3× copies" : ""}<small>${
        p.cards.map((c) => esc(CARD_LABEL[c.card]?.[0] || c.card) + (c.langs.length < all.length ? ` (${langsWords(c.langs)})` : "")).join(", ")}</small></li>` : "";
      const vids = p.videos.map((v) => `<li><b>${VIDEO_KIND[v.kind] || v.kind}</b> · ${v.fmts.map((f) => FMT_LABEL[f] || f).join(" + ")} · ${v.res}p · ${langsWords(v.langs)}</li>`).join("");
      const skipped = p.skipped.map((s) => `<p class="sv-warn">${esc(s.what === "card" ? CARD_LABEL[s.id]?.[0] || s.id : `${VIDEO_KIND[s.id] || s.id} video`)} skipped: ${esc(s.why)}.</p>`).join("");
      const busy = !!pc.busy || !!jobs.cards?.running;
      body = `<ul class="pc-redo-list">${cardLine}${vids}</ul>${skipped}
        ${p.notes.map((n) => `<p class="pc-hint">${esc(n)}</p>`).join("")}
        <p class="pc-hint">With that picture's crop, words and tour stops. Its own files stay where they are; drafts aren't redone.</p>
        ${r.msg ? `<p class="pc-hint">${esc(r.msg)}</p>` : ""}
        <button type="button" class="ghost-btn primary" data-pc="redo"${busy || !p.files ? " disabled" : ""}>Make these ${int(p.files)} files</button>`;
    }
    return `<section class="pc-sec pc-redo"><h4>Same set as an older picture</h4>${from}${body}</section>`;
  }

  async function startRedo() {
    const r = pc.redo;
    if (!r?.plan || pc.busy) return;
    const p = pc;
    r.msg = "";
    try {
      const j = await api("api/redo", { target: p.t.key, file: p.v.file, from: r.from });
      if (j.cards) jobs.cards = j.cards;
      if (j.video) { jobs.video = j.video; if (pc?.vid) pc.vid.job = j.video; }
      if (pc === p) {
        p.redoing = !!j.cards;
        p.msg = `Started: ${j.plan.cards.length ? `${j.plan.cards.length} cards` : ""}${j.plan.cards.length && j.plan.videos.length ? " and " : ""}${j.plan.videos.length ? `${j.plan.videos.length} kinds of video, queued` : ""}.`;
        if (j.cards) p.busy = "Rendering…";
      }
      watchJobs();
    } catch (err) {
      if (pc === p) r.msg = err.message;
    }
    if (pc === p) renderPost();
  }

  /** The cards Render makes, in carousel order: the ticked ones of this design that the data allows. */
  function chosenCards() {
    const { st, design, edits } = pc;
    const ok = (c) => !cardOff(c, st) && (c !== "glass_frame" || edits.frame_labels.length);
    return st.designs[design].filter((c) => ok(c) && (c === "ladder" ? edits.ladder === "separate" : pc.cards.has(c)));
  }
  const postCount = () => chosenCards().length * pc.langs.size * (pc.highres ? 2 : 1);

  function renderPost() {
    const { t, v, st } = pc;
    const head = `<div class="sv-head">
        <div><div class="sv-sub">Instagram cards · ${esc(kindLabel(v))} · ${fmtDayYear(madeDay(v))}</div>
          <h2 class="sv-title">${esc(t.name)}</h2><div class="pc-file">${esc(st?.detail && !st.detail.includes(v.file) ? `${st.detail} · ${v.file}` : st?.detail || v.file)}</div></div>
        <button class="icon-btn" type="button" data-pc="close" aria-label="Close"><svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M5 5l10 10M15 5L5 15"/></svg></button>
      </div>`;
    if (!st) {
      $("#poster").innerHTML = `${head}<div class="sv-empty">${esc(pc.busy || pc.msg)}</div>`;
      return;
    }
    const n = st.rendered.filter((r) => r.scale === 1).length;
    const tabs = `<div class="pc-tabs" role="tablist">
        <button type="button" role="tab" data-pc-tab="crop" class="${pc.tab === "crop" ? "on" : ""}">Crop</button>
        <button type="button" role="tab" data-pc-tab="preview" class="${pc.tab === "preview" ? "on" : ""}" title="The ticked cards drawn here, before rendering them">Preview</button>
        <button type="button" role="tab" data-pc-tab="cards" class="${pc.tab === "cards" ? "on" : ""}">Rendered${n ? ` <small>${n}</small>` : ""}</button>
        ${st.frame ? `<button type="button" role="tab" data-pc-tab="video" class="${pc.tab === "video" ? "on" : ""}" title="A tour of the photo: out from the target, to each object Plate solving found, and back">Video</button>` : ""}</div>`;
    const video = pc.tab === "video";
    const body = video ? videoStageHtml() : pc.tab === "crop" ? postCropHtml() : pc.tab === "preview" ? postPreviewHtml() : postGalleryHtml();
    const count = postCount();
    const scrolled = $("#poster .pc-scroll")?.scrollTop || 0;      // ticking a box keeps the side panel where it was
    const stageScrolled = $("#poster .pc-body")?.scrollTop || 0;
    const player = $("#pvVideo");
    parkPreview();
    $("#poster").innerHTML = `${head}
      <div class="pc-main">
        <div class="pc-stage">${tabs}<div class="pc-body${pc.tab === "cards" || pc.tab === "preview" ? " scroll" : video ? " pv-body" : ""}">${body}</div></div>
        <aside class="sv-side pc-side"><div class="pc-scroll">${video ? videoSideHtml() : postSideHtml()}</div>
          ${video ? `<div class="sv-foot pv-foot">${videoFootHtml()}</div>` : `<div class="sv-foot"><span class="sv-msg">${esc(pc.busy || pc.msg)}</span>
            <button type="button" class="ghost-btn primary" data-pc="render"${pc.busy || !count ? " disabled" : ""}>${pc.busy.startsWith("Rendering") ? "Rendering…" : `Render ${count || ""} card${count === 1 ? "" : "s"}`}</button></div>`}
        </aside>
      </div>`;
    $("#poster .pc-scroll").scrollTop = scrolled;
    if (video) { mountPlayer(player); loadStill(); }
    if (pc.tab === "preview") {
      drawPreview();
      $("#poster .pc-body").scrollTop = stageScrolled;
      previewObserver.disconnect();
      if ($("#ppGrid")) previewObserver.observe($("#ppGrid"));
    }
    if (pc.tab === "crop") {
      const img = $("#pcImg");
      if (img.complete && img.naturalWidth) drawCrop(); else img.addEventListener("load", drawCrop, { once: true });
      cropObserver.disconnect();
      cropObserver.observe($("#pcCrop"));
    }
  }

  function postCropHtml() {
    const { st, design } = pc;
    const [W, H] = cardSize();
    const bands = st.bands[cardAspect()][design].map(([a, b]) => `<div class="pc-band" style="top:${(a / H) * 100}%;height:${((b - a) / H) * 100}%"></div>`).join("");
    return `<div class="pc-crop" id="pcCrop" style="aspect-ratio:${W} / ${H}" title="Drag to move the photo, scroll to zoom"><img id="pcImg" src="${st.preview}" alt="" draggable="false">${bands}</div>
      <div class="pc-aside">
        <div class="pc-whole" id="pcWhole" title="Click to centre the card there"><img src="${st.preview}" alt="" draggable="false"><div class="pc-win" id="pcWin"></div></div>
        <label class="pc-zoom"><span class="pc-k">Zoom</span><input type="range" id="pcZoom" min="1" max="${ZOOM_MAX}" step="0.05" value="${pc.edits.zoom}"><span id="pcZoomVal"></span></label>
        <button type="button" class="ghost-btn" data-pc="fit">Whole photo</button>
        <p class="pc-hint">Drag the card to move the photo, scroll on it to zoom. ${design === "glass"
          ? "The shaded band sits under the cover's frosted panel (name and facts); the other glass cards keep this crop, blurred, behind their panels."
          : "The shaded band sits under the data panel."}</p>
        ${pc.t.crop ? `<p class="pc-hint">A crop starts from its whole frame (${esc(st.frame_file)}), zoomed in on it.</p>` : ""}
      </div>`;
  }

  // The language the rendered cards and videos are shown in (English or Español), as on the phone: the last one
  // chosen, kept in this browser; else the browser's own. Only matters where an image has both.
  const LANG_WORDS = { en: "English", es: "Español" };
  let showLang = store.get("lang") || (navigator.language || "").slice(0, 2);
  const langOn = (have) => (have.includes(showLang) ? showLang : have[0]);
  const langToggle = (have, on) => have.length < 2 ? "" : `<span class="seg mini" role="group">${have.map((l) =>
    `<button type="button" class="${l === on ? "on" : ""}" data-show-lang="${l}">${LANG_WORDS[l] || l}</button>`).join("")}</span>`;

  function setShowLang(l) {
    // the same video in the other language stays the one shown
    const vid = pc?.vid, cur = vid?.st?.videos.find((x) => x.name === vid.sel);
    const twin = cur && vid.st.videos.find((x) => x.lang === l && x.kind === cur.kind && x.fmt === cur.fmt && x.res === cur.res
      && String(x.tags) === String(cur.tags));
    if (twin) vid.sel = twin.name;
    showLang = l;
    store.set("lang", l);
    renderPost();
  }

  function postGalleryHtml() {
    const all = pc.st.rendered;
    if (!all.length) return `<div class="sv-empty"><p>No cards for this image yet.</p><small>Pick the cards on the right and press Render.</small></div>`;
    const have = [...new Set(all.map((o) => o.lang))].sort(), on = langOn(have);
    const r = all.filter((o) => o.lang === on);
    const label = (o) => `${esc(CARD_LABEL[o.card]?.[0] || o.card)} <small>${o.lang.toUpperCase()}</small>`;
    const hi = r.filter((o) => o.scale !== 1);
    return `${have.length > 1 ? `<div class="pc-langbar">${langToggle(have, on)}</div>` : ""}<div class="pc-gallery">${r.filter((o) => o.scale === 1).map((o) => `<figure class="pc-tile">
        <a href="${o.url}" data-pc-shot data-caption="${esc(`<b>${label(o)}</b><br>${esc(o.name)}`)}"><img src="${o.url}" alt="" loading="lazy"></a>
        <figcaption><span>${label(o)}</span><a href="${o.url}" download="${esc(o.name)}">Download</a></figcaption></figure>`).join("")}</div>
      ${hi.length ? `<p class="pc-hint">3× copies: ${hi.map((o) => `<a href="${o.url}" download="${esc(o.name)}">${label(o)}</a>`).join(" · ")}</p>` : ""}
      <div class="pc-folder"><button type="button" class="ghost-btn" data-pc="folder">Open folder</button><code>${esc(pc.st.folder)}</code></div>`;
  }

  // Preview: the ticked cards drawn by this page from the same HTML Render screenshots (no Chromium, a second
  // or so a card), one card at a time in carousel order. Nothing is written. A tile keeps what it showed,
  // dimmed, until the card is drawn again after the crop or the words changed. The tiles are kept across the
  // panel's re-renders (moveBefore keeps an iframe loaded where the browser has it).
  const pvLang = () => (pc.langs.has("en") ? "en" : "es");
  const pvKey = () => JSON.stringify({ ...pc.edits, tour: undefined });
  const pvSlot = (c) => `${c}|${pvLang()}`;
  let pvTimer = 0;

  function postPreviewHtml() {
    const cards = chosenCards();
    if (!cards.length) return `<div class="sv-empty"><p>No cards ticked.</p><small>Tick the cards on the right to see them here.</small></div>`;
    return `<p class="pc-hint pp-hint">Drawn here from the same layout as Render${pc.langs.size > 1 ? ", in English" : ""}. Nothing is saved:
        leave out what you don't like, then Render.</p>
      <div class="pc-gallery pp-grid" id="ppGrid" style="--pp-ar:${cardSize()[0]} / ${cardSize()[1]};--pp-h:${cardSize()[1]}px">${cards.map((c) => `<div class="pp-slot" data-pp-slot="${esc(pvSlot(c))}"></div>`).join("")}</div>`;
  }

  /** Move a tile without reloading its iframe where the browser can (Element.moveBefore). */
  function moveTile(parent, el, before = null) {
    if (el.isConnected && parent.moveBefore) parent.moveBefore(el, before); else parent.insertBefore(el, before);
  }
  /** Before the panel is redrawn: the tiles out of the way, into a hidden holder. */
  function parkPreview() {
    if (!pc?.pv) return;
    let park = $("#ppPark");
    if (!park) {
      park = document.createElement("div");
      park.id = "ppPark";
      park.hidden = true;
      document.body.append(park);
    }
    for (const s of pc.pv.values()) if (s.el.isConnected && s.el.parentNode !== park) moveTile(park, s.el);
  }

  function pvTile(card) {
    const el = document.createElement("figure");
    el.className = "pc-tile pp-tile";
    el.innerHTML = `<div class="pp-frame"><iframe tabindex="-1" scrolling="no" title="${esc(CARD_LABEL[card][0])}"></iframe><span class="pp-msg"></span></div>
      <figcaption><span>${esc(CARD_LABEL[card][0])} <small>${pvLang().toUpperCase()}</small></span>
        <button type="button" class="link-btn" data-pp-out="${card}">Leave out</button></figcaption><p class="pp-note"></p>`;
    return { card, el, key: null, ok: false };
  }

  /** Put each ticked card's tile in its slot, mark the ones to draw again, and start drawing. */
  function drawPreview() {
    if (!pc?.pv || pc.tab !== "preview") return;
    const key = pvKey();
    for (const slot of $$("#ppGrid [data-pp-slot]")) {
      const id = slot.dataset.ppSlot;
      if (!pc.pv.has(id)) pc.pv.set(id, pvTile(id.split("|")[0]));
      const s = pc.pv.get(id);
      moveTile(slot.parentNode, s.el, slot);
      slot.remove();
    }
    for (const s of pc.pv.values()) {
      const stale = s.key !== key;
      s.el.classList.toggle("busy", stale);
      if (stale && !s.el.classList.contains("err")) s.el.querySelector(".pp-msg").textContent = s.ok ? "Updating…" : "Drawing…";
    }
    sizePreview();
    pumpPreview();
  }

  /** Ask for the next card that isn't up to date with the crop and the words; one at a time. */
  async function pumpPreview() {
    if (!pc?.pv || pc.pvBusy || pc.tab !== "preview") return;
    const me = pc, key = pvKey(), lang = pvLang();
    const s = chosenCards().map((c) => pc.pv.get(pvSlot(c))).find((x) => x && x.key !== key);
    if (!s) return;
    pc.pvBusy = true;
    let j = null, err = "";
    try {
      j = await api("api/post/preview", { target: pc.t.key, file: pc.v.file, card: s.card, lang, edits: pc.edits });
    } catch (e) {
      err = e.message;
    }
    if (pc !== me) return;
    pc.pvBusy = false;
    s.key = key;
    s.ok = !!j;
    s.el.classList.toggle("err", !j);
    s.el.classList.toggle("busy", pvKey() !== key);
    s.el.querySelector(".pp-msg").textContent = err;
    s.el.querySelector(".pp-note").textContent = j ? j.notes.join(" ") : "";
    if (j) { s.html = j.html; s.el.querySelector("iframe").srcdoc = j.html; }
    pumpPreview();
  }

  /** The drawn cards in the viewer, stepping from one to the next. Each card's page is shown at its own size
   *  inside an SVG over a clear picture of that size, so the viewer zooms and fits it like any image. */
  function openPreview(tile) {
    const [W, H] = cardSize();
    const drawn = chosenCards().map((c) => pc.pv.get(pvSlot(c))).filter((s) => s?.ok && s.html);
    const blank = `data:image/svg+xml,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}"/>`)}`;
    Lightbox.open(drawn.map((s) => ({
      src: blank,
      caption: `<b>${esc(CARD_LABEL[s.card][0])}</b> <small>${pvLang().toUpperCase()}</small><br>Drawn here, not saved: leave out what you don't like, then Render.`,
      overlay: `<svg viewBox="0 0 ${W} ${H}"><foreignObject width="${W}" height="${H}"><iframe style="width:${W}px;height:${H}px;border:0" scrolling="no" srcdoc="${esc(s.html)}"></iframe></foreignObject></svg>`,
    })), Math.max(0, drawn.findIndex((s) => s.el === tile)));
  }

  /** The iframes are cards at their own 1080 px, scaled to the tile. */
  function sizePreview() {
    const grid = $("#ppGrid"), frame = grid?.querySelector(".pp-frame");
    if (frame) grid.style.setProperty("--pp-k", frame.clientWidth / cardSize()[0]);
  }
  const previewObserver = new ResizeObserver(() => sizePreview());

  /** The rendered cards in the viewer, stepping from one to the next. */
  function openRendered(a) {
    const links = $$("#poster [data-pc-shot]");
    Lightbox.open(links.map((l) => ({ src: l.getAttribute("href"), caption: l.dataset.caption })), links.indexOf(a));
  }

  function postSideHtml() {
    const { st, design, edits: e } = pc, f = st.facts;
    const many = f.nights.length > 1;
    const facts = [
      ["Object", f.object],
      [many ? "Nights" : "Night", many ? `${f.nights.length} · ${nightRange(f.nights[0], f.nights[f.nights.length - 1])}` : fmtDayYear(f.date)],
      ...(many ? [["Curve & dome", `${fmtDay(f.date)}, the night with the most subs`]] : []),
      ["Window", f.start && f.end ? `${f.start}–${f.end}` : null],
      ["Site", `${f.site} · Bortle ${f.bortle}`],
      ["Subs", f.exposure],
      ["Integration", f.integration_min ? minWords(f.integration_min) : null],
    ].filter(([, x]) => x);
    const seg = (attr, opts, cur) => `<div class="seg" role="group">${opts.map(([val, lab]) =>
      `<button type="button" ${attr}="${val}" class="${cur === val ? "on show" : ""}">${lab}</button>`).join("")}</div>`;
    const langCur = pc.langs.size > 1 ? "both" : [...pc.langs][0];
    const boxes = st.designs[design].filter((c) => c !== "ladder").map((c) => {
      const off = cardOff(c, st);
      return `<label class="pc-card${off ? " off" : ""}" title="${esc(off || CARD_LABEL[c][1])}">
        <input type="checkbox" data-pc-card="${c}"${pc.cards.has(c) && !off ? " checked" : ""}${off ? " disabled" : ""}><span>${CARD_LABEL[c][0]}</span></label>`;
    }).join("");
    const es = pc.langs.has("es");
    const text = (key, label, rows, hint = "") => `<label class="pc-field"><span class="pc-k">${label}${hint ? ` <small>${hint}</small>` : ""}</span>
      ${rows ? `<textarea data-pc-field="${key}" rows="${rows}">${esc(e[key] || "")}</textarea>` : `<input type="text" data-pc-field="${key}" value="${esc(e[key] || "")}">`}</label>`;
    let words = "";
    if (design === "classic") {
      words = text("description", "Description", 3, "your own words · ≈120 characters look best, 185 max")
        + (es ? text("description_es", "Descripción (español)", 3, "your own translation") : "")
        + (pc.cards.has("light") ? text("light_text", "Lead sentence of the timeline card", 2, "empty: the computed one")
          + (es ? text("light_text_es", "Frase inicial (español)", 2) : "") : "");
    } else if (pc.cards.has("glass_session")) {
      words = text("software", "Software", 0, "shown under How it was captured");
    }
    return `${redoHtml()}<section class="pc-sec"><h4>From the scan</h4>
        <dl class="pc-facts">${facts.map(([k, x]) => `<dt>${k}</dt><dd>${esc(x)}</dd>`).join("")}</dl>
        ${st.notes.map((x) => `<p class="sv-warn">${esc(x)}</p>`).join("")}</section>
      <section class="pc-sec"><h4>Shape</h4>${seg("data-pc-aspect", [["3:4", "3:4 · 1080 × 1440"], ["4:5", "4:5 · 1080 × 1350"]], cardAspect())}
        <p class="pc-hint">${cardAspect() === "3:4" ? "Instagram's portrait now: 90 px taller than 4:5, more of the photo above each panel." : "The older portrait, for a carousel that has to match cards made before."} A carousel takes the shape of its first card.</p></section>
      ${Object.keys(st.designs).length > 1 ? `<section class="pc-sec"><h4>Design</h4>${seg("data-pc-design", [["glass", "Glass"], ["classic", "Technical"]], design)}
        <p class="pc-hint">${design === "glass" ? "Frosted panels over your photo; the accent colour comes from the photo." : "The data-rich cards: coordinates, the altitude trace, log scales."}</p></section>` : ""}
      <section class="pc-sec"><h4>Cards</h4><div class="pc-cards">${boxes}</div>
        ${design === "glass" && (pc.cards.has("glass_stars") || pc.cards.has("glass_hr")) && st.stardist === null ? `<p class="pc-hint">The stars in this photo: Render finds the stars with Siril and asks ESA's Gaia how far they are first, up to a minute the first time.</p>` : ""}
        ${design === "glass" && pc.cards.has("glass_compare") && st.compare !== false ? `<p class="pc-hint">${st.compare
          ? `Your telescope vs ${esc(st.compare.survey)}: their picture, with their credit on the card (${esc(st.compare.credit)}). ${esc(st.compare.terms)}`
          : "Your telescope vs Hubble: Render looks for Hubble's or Webb's picture of this field first (or open Next to other telescopes on the target page)."}</p>` : ""}
        ${design === "classic" ? `<div class="pc-row"><span class="pc-k">Distance ladder</span>${seg("data-pc-ladder", [["merged", "In the timeline"], ["separate", "Own card"], ["off", "Off"]], e.ladder || "merged")}</div>` : ""}</section>
      ${design === "glass" && st.frame && pc.cards.has("glass_frame") ? frameSecHtml() : ""}
      <section class="pc-sec"><h4>Language</h4>${seg("data-pc-lang", [["en", "English"], ["es", "Español"], ["both", "Both"]], langCur)}</section>
      ${words ? `<section class="pc-sec">${words}</section>` : ""}
      <section class="pc-sec"><label class="pc-card"><input type="checkbox" data-pc-hr${pc.highres ? " checked" : ""}><span>Also a ${st.high_res}× copy (${cardSize()[0] * st.high_res} × ${cardSize()[1] * st.high_res}) for printing</span></label></section>`;
  }

  /** What's in this frame: which plate-solved objects get a ring and a name on the card. */
  function frameSecHtml() {
    const objs = pc.st.frame, picked = new Set(pc.edits.frame_labels);
    const meta = (o) => [o.count > 1 ? `${o.count} galaxies` : o.type, o.distance, o.kind === "star" ? `mag ${o.mag}` : null,
      o.main ? "this image's target" : o.state === "hide" ? "hidden" : null].filter(Boolean).join(" · ");
    // the card's icon before each name: a sparkle for a star, a tilted disc for a galaxy
    const icon = (o) => (pc.st.icons[o.kind] ? `<svg class="pc-ic" viewBox="0 0 22 22" aria-hidden="true">${pc.st.icons[o.kind]}</svg>` : "");
    const row = (o) => `<label class="pc-obj${o.main ? " main" : ""}"><input type="checkbox" data-pc-obj="${esc(o.key)}"${picked.has(o.key) ? " checked" : ""}>
        <span class="pc-obj-name">${icon(o)}${esc(o.name)}</span><span class="pc-obj-meta">${esc(meta(o))}</span></label>`;
    const named = objs.filter((o) => o.state === "star");
    const rows = objs.filter((o) => o.state !== "star").map(row).join("")
      + (named.length ? `<div class="pc-objs-sub">Stars with a name</div>${named.map(row).join("")}` : "");
    const stars = pc.st.stars ? `<label class="pc-obj" title="In the card's sentence. Untick it for an image whose stars were reduced or removed.">
        <input type="checkbox" data-pc-stars${pc.edits.frame_stars ? " checked" : ""}>
        <span class="pc-obj-name">${int(pc.st.stars)} stars</span><span class="pc-obj-meta">found in this image by Siril</span></label>` : "";
    return `<section class="pc-sec"><h4>In this frame <small>${picked.size} of ${objs.length}</small></h4>
        ${objs.length ? `<div class="pc-objs">${stars}${rows}</div>
        <div class="pc-links"><button type="button" class="link-btn" data-pc-objs="all">All</button> ·
          <button type="button" class="link-btn" data-pc-objs="none">None</button> ·
          <button type="button" class="link-btn" data-pc-objs="solve">As in Plate solving</button></div>
        <p class="pc-hint">The card frames itself around the ones you tick: the crop on the left is the other cards'.</p>`
        : `<p class="pc-hint">Plate solving found nothing with a name in this image.</p>`}</section>`;
  }

  /** The part of the photo the card shows, in pixels of the preview (the same cut as the cards' crop_box). */
  function cropWindow(nw, nh) {
    const [W, H] = cardSize();
    const s = Math.max(W / nw, H / nh) * Math.max(1, pc.edits.zoom);       // card px per preview px
    const cw = W / s, ch = H / s;
    const [fx, fy] = pc.edits.focus;
    return { s, cw, ch, left: Math.min(Math.max(fx * nw - cw / 2, 0), nw - cw), top: Math.min(Math.max(fy * nh - ch / 2, 0), nh - ch) };
  }
  function drawCrop() {
    const img = $("#pcImg"), box = $("#pcCrop");
    if (!pc || !img || !img.naturalWidth || !box) return;
    const nw = img.naturalWidth, nh = img.naturalHeight, w = cropWindow(nw, nh);
    const k = box.clientWidth / cardSize()[0];                               // screen px per card px
    Object.assign(img.style, { width: `${nw * w.s * k}px`, height: `${nh * w.s * k}px`, left: `${-w.left * w.s * k}px`, top: `${-w.top * w.s * k}px` });
    Object.assign($("#pcWin").style, { left: `${(w.left / nw) * 100}%`, top: `${(w.top / nh) * 100}%`, width: `${(w.cw / nw) * 100}%`, height: `${(w.ch / nh) * 100}%` });
    $("#pcZoom").value = pc.edits.zoom;
    $("#pcZoomVal").textContent = `${pc.edits.zoom.toFixed(2)}×`;
  }
  const cropObserver = new ResizeObserver(() => drawCrop());
  /** Move the window so its top left corner is at (left, top), and keep its centre as the focus. */
  function setCropWindow(left, top) {
    const img = $("#pcImg"), nw = img.naturalWidth, nh = img.naturalHeight, w = cropWindow(nw, nh);
    left = Math.min(Math.max(left, 0), nw - w.cw);
    top = Math.min(Math.max(top, 0), nh - w.ch);
    pc.edits.focus = [(left + w.cw / 2) / nw, (top + w.ch / 2) / nh];
    drawCrop();
  }
  function zoomCrop(z) {
    const img = $("#pcImg");
    pc.edits.zoom = Math.round(Math.min(ZOOM_MAX, Math.max(1, z)) * 100) / 100;
    const w = cropWindow(img.naturalWidth, img.naturalHeight);
    setCropWindow(w.left, w.top);
  }

  async function renderPostCards() {
    const cards = chosenCards();
    if (!cards.length || pc.busy) return;
    pc.busy = "Rendering…";
    pc.msg = "";
    renderPost();
    try {
      const j = await api("api/post", { target: pc.t.key, file: pc.v.file, cards, langs: [...pc.langs], highres: pc.highres,
        edits: pc.edits });
      jobs.cards = j.job;
      watchJobs();
    } catch (err) {
      if (!pc) return;
      pc.busy = "";
      pc.msg = err.message;
      renderPost();
    }
  }

  /** What a finished cards render made, in a line. */
  function cardsDoneWords(job) {
    const j = job.result;
    if (!j) return job.error || "Stopped.";
    const notes = [...new Set(j.made.flatMap((m) => m.notes))];
    return `${j.made.length} card${j.made.length === 1 ? "" : "s"} rendered${j.skipped.length ? ` · skipped ${j.skipped.join("; ")}` : ""}${notes.length ? ` · ${notes.join(" ")}` : ""}`;
  }

  /** The panel's image's cards render is done: its gallery and the line under it. */
  function cardsDone(job) {
    const j = job.result;
    if (j) {
      Object.assign(pc.st, { rendered: j.rendered, saved: true, compare: j.compare, stardist: j.stardist });
      pc.tab = "cards";
    }
    pc.busy = "";
    pc.msg = cardsDoneWords(job);
    renderPost();
    if (j && pc.redoing) {              // a set made again carried the old crop and words over: the panel shows them now
      const p = pc;
      p.redoing = false;
      api(`api/post?${new URLSearchParams({ target: p.t.key, file: p.v.file })}`).then((st) => {
        if (pc !== p) return;
        const msg = p.msg;
        applyPostState(st);
        p.msg = msg;
        renderPost();
      }, () => {});
    }
  }

  $("#poster").addEventListener("click", (e) => {
    if (!pc) return;
    const act = e.target.closest("[data-pc]")?.dataset.pc;
    if (act === "close") { closePost(); return; }
    if (!pc.st) return;
    if (pc.tab === "video" && videoClick(e)) return;
    if (act === "render") { renderPostCards(); return; }
    if (act === "redo") { startRedo(); return; }
    if (act === "fit") { pc.edits.focus = [0.5, 0.5]; zoomCrop(1); return; }
    if (act === "folder") { api("api/post/open", { stem: pc.st.stem }).catch((err) => { pc.msg = err.message; renderPost(); }); return; }
    const frame = pc.tab === "preview" && e.target.closest(".pp-frame");
    if (frame) { openPreview(frame.closest(".pp-tile")); return; }
    const out = e.target.closest("[data-pp-out]")?.dataset.ppOut;
    if (out) { pc.cards.delete(out); renderPost(); return; }
    const tab = e.target.closest("[data-pc-tab]");
    if (tab) {
      if (tab.dataset.pcTab === "video") openVideo(); else { pc.tab = tab.dataset.pcTab; renderPost(); }
      return;
    }
    const design = e.target.closest("[data-pc-design]");
    if (design) { pc.design = design.dataset.pcDesign; renderPost(); return; }
    const shown = e.target.closest("[data-show-lang]")?.dataset.showLang;
    if (shown) { setShowLang(shown); return; }
    const lang = e.target.closest("[data-pc-lang]");
    if (lang) { pc.langs = new Set(lang.dataset.pcLang === "both" ? ["en", "es"] : [lang.dataset.pcLang]); renderPost(); return; }
    const ladder = e.target.closest("[data-pc-ladder]");
    if (ladder) { pc.edits.ladder = ladder.dataset.pcLadder; renderPost(); return; }
    const aspect = e.target.closest("[data-pc-aspect]");
    if (aspect) { pc.edits.aspect = aspect.dataset.pcAspect; renderPost(); return; }
    const objs = e.target.closest("[data-pc-objs]")?.dataset.pcObjs;
    if (objs) {
      const all = pc.st.frame;
      pc.edits.frame_labels = (objs === "all" ? all : objs === "none" ? [] : all.filter((o) => o.state === "show")).map((o) => o.key);
      renderPost();
      return;
    }
    const whole = e.target.closest("#pcWhole");
    if (whole) {
      const r = whole.getBoundingClientRect(), img = $("#pcImg");
      const w = cropWindow(img.naturalWidth, img.naturalHeight);
      setCropWindow(((e.clientX - r.left) / r.width) * img.naturalWidth - w.cw / 2, ((e.clientY - r.top) / r.height) * img.naturalHeight - w.ch / 2);
    }
  });
  $("#poster").addEventListener("change", (e) => {
    if (!pc?.st) return;
    if (e.target.matches("[data-pv-end]")) { renderPost(); return; }      // let go: the last frame is fetched again
    if (e.target.matches("[data-pc-redo-from]")) { pc.redo = { ...pc.redo, plan: null, from: e.target.value, msg: "" }; renderPost(); loadRedo(e.target.value); return; }
    const card = e.target.dataset.pcCard;
    if (card) { e.target.checked ? pc.cards.add(card) : pc.cards.delete(card); renderPost(); return; }
    if (e.target.matches("[data-pc-stars]")) { pc.edits.frame_stars = e.target.checked; renderPost(); return; }
    const obj = e.target.dataset.pcObj;
    if (obj) {
      const keep = new Set(pc.edits.frame_labels);
      e.target.checked ? keep.add(obj) : keep.delete(obj);
      pc.edits.frame_labels = pc.st.frame.map((o) => o.key).filter((k) => keep.has(k));    // in the list's order
      renderPost();
      return;
    }
    if (e.target.matches("[data-pc-hr]")) { pc.highres = e.target.checked; renderPost(); }
  });
  $("#poster").addEventListener("input", (e) => {
    if (!pc?.st) return;
    if (e.target.matches("[data-pv-end]")) {          // dragging: only the box and the words follow, the rest waits
      pc.vid.end = +e.target.value;
      $("#pvEndWords").textContent = `${endWords(endK())}.`;
      $$("#poster [data-pv-endbox]").forEach((r) => {
        const v = endView(r.dataset.pvEndbox);
        Object.entries({ x: v.x, y: v.y, width: v.w, height: v.h }).forEach(([a, x]) => r.setAttribute(a, x));
      });
      return;
    }
    if (e.target.dataset.pcField) {
      pc.edits[e.target.dataset.pcField] = e.target.value;
      clearTimeout(pvTimer);                 // the preview follows the words once you stop typing
      pvTimer = setTimeout(drawPreview, 700);
    } else if (e.target.id === "pcZoom") zoomCrop(+e.target.value);
  });
  let cropDrag = null;
  $("#poster").addEventListener("pointerdown", (e) => {
    const box = e.target.closest("#pcCrop");
    if (!box || !pc?.st || e.button !== 0) return;
    const img = $("#pcImg");
    const w = cropWindow(img.naturalWidth, img.naturalHeight);
    cropDrag = { x: e.clientX, y: e.clientY, left: w.left, top: w.top, k: (box.clientWidth / cardSize()[0]) * w.s };
    box.setPointerCapture(e.pointerId);
    box.classList.add("dragging");
  });
  $("#poster").addEventListener("pointermove", (e) => {
    if (!cropDrag) return;
    setCropWindow(cropDrag.left - (e.clientX - cropDrag.x) / cropDrag.k, cropDrag.top - (e.clientY - cropDrag.y) / cropDrag.k);
  });
  const endCropDrag = () => { cropDrag = null; $("#pcCrop")?.classList.remove("dragging"); };
  $("#poster").addEventListener("pointerup", endCropDrag);
  $("#poster").addEventListener("pointercancel", endCropDrag);
  $("#poster").addEventListener("wheel", (e) => {
    if (!e.target.closest("#pcCrop") || !pc?.st) return;
    e.preventDefault();
    zoomCrop(pc.edits.zoom * (e.deltaY < 0 ? 1.1 : 1 / 1.1));
  }, { passive: false });

  // ---------- tour video ----------
  // The Video tab of a plate-solved image: how it opens on the image's own target (close on it, pulling back,
  // or diving into it from the whole photo), the stops the camera visits then (picked here, in order, each held
  // a while), a quick half-size Draft to check the path, and the full render at 1080 or 1440 px wide. All of it
  // is kept as `tour:` in sessions/<image>.yaml when a video is made; the videos go to output/cards/<image>/
  // with the cards. Rendering runs on the server; the panel asks how far it got.
  const HOLDS = [[1.5, "Short"], [2.5, "Normal"], [4, "Long"]];       // seconds at a stop
  const MODE_LABEL = {
    auto: ["Auto", "Zoom in when it is big enough to look good, else ring it from as close as the pixels allow"],
    zoom: ["Zoom", "Always zoom in on it"],
    ring: ["Ring", "Ring it from further out, with more sky round it"],
  };
  const OPENING_LABEL = {
    pullback: ["Close, pull back", "Starts close on the target and pulls back to the whole photo"],
    dive: ["Wide, dive in", "Starts on the whole photo and dives into the target, then goes on to the stops"],
    zoomin: ["Slow zoom in", "No tour: one slow zoom from the whole photo into the target, ending on its name"],
    zoomout: ["Slow zoom out", "No tour: one slow zoom from close on the target out to the whole photo, ending on its name"],
    fly: ["3D fly-in", "The slow zoom in, in 3D: each star at its own distance (Gaia), the near ones flying past. Needs <image>_starless.jpg"],
    flyout: ["3D fly-out", "The 3D flight backwards, from the target out to the whole photo: the stars come into the frame and fill a histogram of their distances along the bottom. Needs <image>_starless.jpg"],
    hr: ["HR diagram", "No tour: the photo above, the HR diagram below, the stars coming in on both, the nearest first"],
    time: ["Time machine", "No tour: the stars move as Gaia measured them, thousands of years forward and back; a cluster's travel together. Needs <image>_starless.jpg"],
    asteroid: ["Asteroid", "No tour: an asteroid your subs caught, crossing them one after another; then its path on the photo (Explore → Asteroids finds them)"],
    stack: ["Stacking", "No tour: one raw sub, then the subs adding up, the noise melting away; then the finished photo"],
    orbit: ["3D orbit", "No tour: the camera turns round the photo's stars, each at its own distance (Gaia); with a galaxy, everything goes to scale halfway. Needs <image>_starless.jpg"],
  };
  const ZOOMS = new Set(["zoomin", "zoomout", "fly", "flyout"]);
  const STORIES = ["hr", "time", "asteroid", "stack", "orbit"];
  /** What a video start still needs for this image, in words; "" when it can be made. */
  // the Video tab's rows that can have a ★ favourite (video/make.py FAVOURITE_CHOICES), by their buttons' attribute
  const FAV_ROW = { "data-pv-open": "opening", "data-pv-style": "style", "data-pv-hrstars": "hrstars", "data-pv-hr3d": "hr3d",
    "data-pv-tmclean": "tmclean", "data-pv-orbit": "orbit", "data-pv-solar": "solar", "data-pv-stars": "stars", "data-pv-speed": "speed",
    "data-pv-fmt": "format", "data-pv-res": "res", "data-pv-fps": "fps", "data-pv-lang": "lang" };
  function openingMissing(k) {
    const st = pc?.vid?.st;
    if (!st) return "Loading…";
    if (["fly", "flyout", "time", "orbit"].includes(k) && !st.starless) return "Needs a starless copy: save <image>_starless.jpg next to the image";
    if (k === "asteroid" && !st.asteroid) return "No asteroid found in this image's subs yet: look for them in Explore → Asteroids";
    return "";
  }
  const STARS_LABEL = {
    keep: ["Keep", "The photo as it is"],
    fade: ["Fade out", "The stars fade away through the middle of the zoom and only the starless copy is left"],
    back: ["Out and back", "The stars fade away, then come back before the zoom comes to rest"],
  };
  const secs = (s) => (s >= 60 ? `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")} min` : `${Math.round(s)} s`);

  async function openVideo() {
    pc.tab = "video";
    if (pc.vid) { renderPost(); return; }
    pc.vid = { st: null, msg: "" };
    renderPost();
    try {
      const st = await api(`api/video?${new URLSearchParams({ target: pc.t.key, file: pc.v.file })}`);
      if (!pc?.vid) return;
      Object.assign(pc.vid, { st, stops: st.stops, durations: st.durations, timelines: st.timelines, fmt: st.format, opening: st.opening,
        res: st.res, stars: st.stars, fps: st.fps, speed: st.speed || 1, end: st.end, style: st.style, hrstars: st.hrstars, hr3d: st.hr3d || "window", tmclean: st.tmclean !== false, orbit: !!st.orbit, solar: st.solar !== false, still: null,
        langs: new Set(st.favourites?.lang === "both" ? ["en", "es"] : [st.favourites?.lang || "en"]),
        sel: st.videos[0]?.name || null, job: st.job });
      if (st.job.running) watchJobs();
    } catch (err) {
      if (pc?.vid) pc.vid.msg = `Could not load: ${err.message}`;
    }
    renderPost();
  }

  const vidKeys = () => new Set(pc.vid.stops.map((s) => s.key));
  const vidFmts = () => (pc.vid.fmt === "both" ? ["reel", "feed34"] : [pc.vid.fmt]);
  const VID_SIZE = { reel: [1080, 1920], feed34: [1080, 1440], feed: [1080, 1350] };
  const FMT_LABEL = { reel: "Reel", feed34: "Feed 3:4", feed: "Feed 4:5" };
  // a video's choices that weren't the defaults, from its file name (video/make.py option_tags); speeds read as they are
  const TAG_WORDS = { "3Dhist": "3D instead of the histogram", "3Doff": "3D off", dots: "dots", fade: "stars fade",
    fadeback: "stars fade and back", rings: "rings kept", photoend: "no Solar System", "30fps": "30 fps" };
  /** How close a slow zoom ends, in video px per photo px of the 1080 px wide video: the slider's, else the default. */
  const endRange = (fm = vidFmts()[0]) => pc.vid.st.ends[pc.vid.opening]?.[fm];
  const endK = (fm = vidFmts()[0]) => Math.min(Math.max(pc.vid.end || endRange(fm).default, endRange(fm).min), endRange(fm).max);
  /** The last frame's box on the photo (photo px), centred on the target. */
  function endView(fm) {
    const [W, H] = VID_SIZE[fm], w = W / endK(fm), h = (w * H) / W, [cx, cy] = pc.vid.st.target;
    return { x: cx - w / 2, y: cy - h / 2, w, h };
  }
  function endWords(k) {
    const n = (x) => x.toFixed(1).replace(/\.0$/, "");
    if (k <= 1.05) return `Sharp: each pixel of the video holds ${k < 0.95 ? `${n(1 / k)} of your photo's` : "one of your photo's"}`;
    return `${k < 1.65 ? "A little soft" : "Soft"}: each pixel of your photo spread over ${n(k)} of the video's`;
  }
  /** Ask the server for the last frame at the slider's end, once per opening, format and end. */
  async function loadStill() {
    const vid = pc?.vid;
    if (!vid?.st || !ZOOMS.has(vid.opening)) return;
    const fm = vidFmts()[0], k = endK(fm), key = `${vid.opening}|${fm}|${k.toFixed(3)}`;
    if (vid.still?.key === key) return;
    vid.still = { key, url: null };
    try {
      const j = await api(`api/video/still?${new URLSearchParams({ target: pc.t.key, file: pc.v.file, format: fm, opening: vid.opening, end: vid.end || 0 })}`);
      if (pc?.vid !== vid || vid.still.key !== key) return;
      vid.still.url = j.url;
      const box = $("#pvStill");
      if (box) box.innerHTML = `<img src="${j.url}" alt="" title="The last frame at full size: click to see all of it">`;
    } catch (err) { vid.still = null; vid.msg = err.message; }
  }

  /** The stops changed: ask the server how long the video now runs (and, with auto, for a better order). */
  async function replanVideo(auto = false) {
    const vid = pc.vid;
    renderPost();
    try {
      const j = await api("api/video/plan", { target: pc.t.key, file: pc.v.file, stops: vid.stops, auto,
        opening: vid.opening });
      if (pc?.vid !== vid) return;
      vid.stops = j.stops;
      vid.durations = j.durations;
      vid.timelines = j.timelines;
    } catch (err) { vid.msg = err.message; }
    renderPost();
  }

  function videoStageHtml() {
    const vid = pc.vid;
    if (!vid.st) return `<div class="sv-empty">${esc(vid.msg || "Loading…")}</div>`;
    const [W, H] = vid.st.photo, picked = vidKeys();
    const minR = Math.max(W, H) / 120, sw = Math.max(W, H) / 400;
    const byKey = Object.fromEntries(vid.st.candidates.map((c) => [c.key, c]));
    const main = vid.st.candidates.find((c) => c.main);
    const zoom = ZOOMS.has(vid.opening);              // a slow zoom has no stops: only its target is marked
    const noStops = zoom || STORIES.includes(vid.opening);   // nor have the HR diagram, the time machine, the asteroid and the stacking
    const path = noStops ? [] : [main, ...vid.stops.map((s) => byKey[s.key])].filter(Boolean);
    // every candidate faint (click to add it), the stops numbered along the camera's path
    const marks = noStops ? "" : vid.st.candidates.filter((c) => !c.main && !picked.has(c.key)).map((c) =>
      `<circle class="pv-cand" data-pv-add="${esc(c.key)}" cx="${c.x}" cy="${c.y}" r="${Math.max(c.r * 1.15, minR)}" style="stroke-width:${sw}"><title>${esc(c.name)} · click to add</title></circle>`).join("");
    const line = path.length > 1 ? `<polyline class="pv-path" points="${path.map((c) => `${c.x},${c.y}`).join(" ")}" style="stroke-width:${sw}"/>` : "";
    const stops = noStops ? "" : vid.stops.map((s, i) => {
      const c = byKey[s.key];
      if (!c) return "";
      const r = Math.max(c.r * 1.15, minR);
      return `<g class="pv-stop" data-pv-remove="${esc(c.key)}"><title>${i + 1}. ${esc(c.name)} · click to take it out</title>
        <circle cx="${c.x}" cy="${c.y}" r="${r}" style="stroke-width:${sw * 1.4}"/>
        <text x="${c.x + r * 0.75 + minR * 0.4}" y="${c.y - r * 0.75}" style="font-size:${minR * 2.4}px">${i + 1}</text></g>`;
    }).join("");
    // a slow zoom's last frame, where the "Ends at" slider puts it (one per format)
    const ends = zoom ? vidFmts().map((fm) => { const v = endView(fm); return `<rect class="pv-end-box" data-pv-endbox="${fm}" x="${v.x}" y="${v.y}" width="${v.w}" height="${v.h}" style="stroke-width:${sw * 1.4}"/>`; }).join("") : "";
    const start = main && !STORIES.includes(vid.opening) ? `${ends}<circle class="pv-main" cx="${main.x}" cy="${main.y}" r="${Math.max(main.r * 1.15, minR)}" style="stroke-width:${sw * 1.6}"><title>${esc(main.name)}: ${{ dive: "the video dives into it from the whole photo", zoomin: "the video zooms slowly into it", fly: "the video flies through the stars into it",
      flyout: "the video flies back out of it through the stars", zoomout: "the video zooms slowly out of it" }[vid.opening] || "the video starts close on it"}</title></circle>` : "";
    const map = `<div class="pv-map" style="aspect-ratio:${W} / ${H}"><img src="${pc.st.preview}" alt="" draggable="false">
        <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">${marks}${line}${start}${stops}</svg></div>`;
    const have = [...new Set(vid.st.videos.map((x) => x.lang))].sort(), on = have.length ? langOn(have) : null;
    const inLang = vid.st.videos.filter((x) => x.lang === on);
    const v = inLang.find((x) => x.name === vid.sel) || inLang[0];
    // the screen: the chosen video, or the shape the next one will have; Instagram's buttons over it on request
    const fm = v ? v.fmt : vidFmts()[0], [SW, SH] = VID_SIZE[fm] || VID_SIZE.reel, ig = store.get("igOverlay") === "1";
    const files = v ? `<div class="pv-files">${langToggle(have, on)}${inLang.map((x) =>`<button type="button" class="pv-file${x.name === v.name ? " on" : ""}" data-pv-sel="${esc(x.name)}">${{ zoom: "Zoom · ", fly: "3D · ", flyorbit: "3D + orbit · ", flyout: "3D out · ", orbit: "Orbit · ", hr: "HR card · ", hrclean: "HR · ", hrsort: "HR sorting · ", time: "Time · ", asteroid: "Asteroid · ", stack: "Stacking · " }[x.kind] || ""}${FMT_LABEL[x.fmt] || x.fmt} ·${x.lang.toUpperCase()}${(x.tags || []).map((g) => ` · ${TAG_WORDS[g] || g.replace(/^end/, "end ")}`).join("")}${x.res === 1440 ? " · 1440p" : ""}${x.draft ? " · draft" : ""}</button>`).join("")}</div>` : "<span></span>";
    const player = `<div class="pv-player">
        <div class="pv-bar">${files}<button type="button" class="pv-ig-btn" data-pv-ig aria-pressed="${ig}"
          title="Draw Instagram's buttons, name and caption over the video, as a phone shows a Reel, and the safe area the text keeps to">Instagram</button></div>
        <div class="pv-screen"><div class="pv-frame" style="--ar:${SW / SH}">
          ${v ? `<div id="pvSlot" data-src="${esc(v.url)}"></div>` : `<div class="pv-none"><p>No video yet</p><small>${FMT_LABEL[fm]} · pick the stops, then press Draft for a quick look.</small></div>`}
          ${ig ? igOverlay(fm) : ""}</div></div>
        ${v && v.info ? `<div class="pv-info" title="What the file really is (read from the MP4): size, frame rate, length, bitrate (Instagram takes up to 25 Mbps), file size, speed, encoder, when it was made">${esc(v.info)}</div>` : ""}
        ${videoStrip(v, byKey)}
        ${v ? `<div class="pc-hint"><a href="${esc(v.url)}" download="${esc(v.name)}">Download</a> · <button type="button" class="link-btn" data-pc="folder">Open folder</button> · <button type="button" class="link-btn" data-pv-delete="${esc(v.name)}" title="Move this video to the ${trash}">Delete</button></div>` : ""}</div>`;
    return `${map}${player}`;
  }

  /** Instagram over the video, in its own pixels (1080 wide): a Reel's top bar, the buttons down the right, the name,
   *  caption and audio at the foot, and the safe area the video's words keep to (video/make.py's SAFE, SAFE_RIGHT);
   *  a feed post has nothing over it, only the profile grid's 3:4 cut of a 4:5 one (its sides). */
  function igOverlay(fm) {
    const [W, H] = VID_SIZE[fm];
    if (fm !== "reel") {
      const g = fm === "feed" ? (W - (H * 3) / 4) / 2 : 0;
      return `<svg class="pv-ig" viewBox="0 0 ${W} ${H}" aria-hidden="true">
        ${g ? `<rect class="ig-safe" x="${g}" y="2" width="${W - 2 * g}" height="${H - 4}"/><text class="ig-note" x="${W / 2}" y="60">the profile grid shows inside the lines</text>`
          : `<text class="ig-note" x="${W / 2}" y="${H - 40}">nothing covers a feed post</text>`}</svg>`;
    }
    const x = 1006;                      // the buttons' column
    const btn = (y, path, n) => `<g transform="translate(${x - 30} ${y - 30})"><path d="${path}"/></g>${n ? `<text class="ig-n" x="${x}" y="${y + 62}">${n}</text>` : ""}`;
    return `<svg class="pv-ig" viewBox="0 0 ${W} ${H}" aria-hidden="true">
      <defs><linearGradient id="igTop" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#000" stop-opacity="0.45"/><stop offset="1" stop-color="#000" stop-opacity="0"/></linearGradient>
        <linearGradient id="igFoot" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#000" stop-opacity="0"/><stop offset="1" stop-color="#000" stop-opacity="0.6"/></linearGradient></defs>
      <rect x="0" y="0" width="${W}" height="260" fill="url(#igTop)"/><rect x="0" y="1380" width="${W}" height="540" fill="url(#igFoot)"/>
      <polyline class="ig-safe" points="2,250 ${W - 2},250 ${W - 2},960 ${W - 150},960 ${W - 150},1580 2,1580 2,250"/>
      <text class="ig-h" x="48" y="150">Reels</text>
      <g class="ig-ic" transform="translate(976 108)"><rect x="0" y="6" width="56" height="44" rx="10"/><circle cx="28" cy="28" r="11"/></g>
      <g class="ig-ic">
        ${btn(1150, "M30 54 C8 38 2 28 2 18 C2 9 9 3 17 3 C23 3 27 7 30 11 C33 7 37 3 43 3 C51 3 58 9 58 18 C58 28 52 38 30 54 Z", "1.2K")}
        ${btn(1300, "M30 4 C15 4 3 14 3 28 C3 34 5 39 9 43 L6 56 L19 50 C22 51 26 52 30 52 C45 52 57 42 57 28 C57 14 45 4 30 4 Z", "86")}
        ${btn(1450, "M4 26 L56 4 L40 56 L28 34 Z M28 34 L56 4", "")}
        ${btn(1580, "M10 30 h0.1 M30 30 h0.1 M50 30 h0.1", "")}</g>
      <rect class="ig-ic" x="${x - 30}" y="1680" width="60" height="60" rx="12"/>
      <circle class="ig-ic" cx="82" cy="1620" r="34"/>
      <text class="ig-user" x="132" y="1632">your.name</text>
      <rect class="ig-ic" x="380" y="1596" width="130" height="50" rx="12"/><text class="ig-n" x="445" y="1631">Follow</text>
      <text class="ig-cap" x="48" y="1712">The caption’s first line, and… more</text>
      <text class="ig-cap ig-dim" x="48" y="1772">♫ Original audio</text>
      <rect x="0" y="1810" width="${W}" height="110" fill="#000" fill-opacity="0.82"/>
      <g class="ig-ic">${[108, 324, 540, 756, 972].map((cx) => `<circle cx="${cx}" cy="1865" r="22"/>`).join("")}</g></svg>`;
  }

  /** What the video's kind is for an opening (the file names' word): a tour, a slow zoom, the fly-in … */
  const vidKind = (opening) => ({ pullback: "tour", dive: "tour", zoomin: "zoom", zoomout: "zoom", fly: pc?.vid?.orbit ? "flyorbit" : "fly", flyout: "flyout" })[opening] || opening;

  /** The video's parts along its length: the opening, each stop, the title, each with its seconds; a click on one
   *  plays the video from there when it is a video of these stops. */
  function videoStrip(v, byKey) {
    const vid = pc.vid, opening = vid.opening;
    const live = v && v.kind === vidKind(opening) && vid.timelines?.[v.fmt];
    const fm = live ? v.fmt : vidFmts()[0], parts = vid.timelines?.[fm] || [], dur = vid.durations?.[fm];
    if (!parts.length || !dur) return "";
    const [W, H] = vid.st.photo, side = Math.max(W, H) / 14;
    const thumb = (c) => {
      if (!c) return `<i class="pv-thumb t-title">T</i>`;
      const s = Math.min(Math.max(c.r * 2.6, side), W, H);
      const px = W > s ? ((c.x - s / 2) / (W - s)) * 100 : 50, py = H > s ? ((c.y - s / 2) / (H - s)) * 100 : 50;
      return `<i class="pv-thumb" style="background-image:url('${pc.st.preview}');background-size:${(W / s) * 100}% ${(H / s) * 100}%;background-position:${Math.min(Math.max(px, 0), 100)}% ${Math.min(Math.max(py, 0), 100)}%"></i>`;
    };
    const s1 = (t) => (t < 10 ? t.toFixed(1).replace(/\.0$/, "") : Math.round(t));
    let n = 0;
    const items = parts.map((p) => {
      const c = p.key ? byKey[p.key] : null;
      const tag = p.part === "stop" ? ++n : p.part === "title" ? "T" : "▶";    // the stops numbered as on the photo
      const name = p.part === "title" ? "Title" : p.part === "stop" ? c?.name || p.key : `${c?.name || "Start"}`;
      const what = p.part === "title" ? "The end title" : p.part === "stop" ? "Stop" : OPENING_LABEL[p.part]?.[0] || "Start";
      return `<button type="button" class="pv-part${p.part === "stop" ? "" : p.part === "title" ? " end" : " open"}" data-pv-seek="${p.t0}"
          style="left:${(p.t0 / dur) * 100}%;width:${((p.t1 - p.t0) / dur) * 100}%" title="${esc(`${what}: ${name} · ${s1(p.t0)}–${s1(p.t1)} s`)}">
        ${thumb(p.part === "title" ? null : c)}<b class="pv-part-n">${tag}</b><span class="pv-part-name">${esc(name)}</span><small>${s1(p.t0)} s</small></button>`;
    }).join("");
    const step = dur > 40 ? 10 : 5;
    const ticks = Array.from({ length: Math.floor(dur / step) + 1 }, (_, i) => i * step)
      .map((t) => `<span style="left:${(t / dur) * 100}%">${t}</span>`).join("");
    const long = fm === "reel" && dur > 30;
    return `<div class="pv-strip${live ? " live" : ""}" data-pv-dur="${dur}">
        <div class="pv-strip-head"><span>${FMT_LABEL[fm]} · ${secs(dur)}</span>${long ? `<span class="pv-long" title="Fewer stops or shorter holds bring it under 30 s">a Reel holds best under 30 s</span>` : ""}
          ${live ? "" : `<span class="muted">${v ? "not the video above: render it to play these" : "as the video will run"}</span>`}</div>
        <div class="pv-track">${items}<i class="pv-head" id="pvHead"></i></div>
        <div class="pv-ticks">${ticks}</div></div>`;
  }

  /** The strip's playhead follows the video when the video is of the stops shown. */
  function syncStripHead() {
    const head = $("#pvHead"), el = $("#pvVideo"), strip = $(".pv-strip.live");
    if (!head || !el || !strip) return;
    head.style.left = `${Math.min(el.currentTime / +strip.dataset.pvDur, 1) * 100}%`;
    head.style.opacity = 1;
  }

  function videoSideHtml() {
    const vid = pc.vid;
    if (!vid.st) return "";
    const byKey = Object.fromEntries(vid.st.candidates.map((c) => [c.key, c]));
    const icon = (c) => (pc.st.icons[c.kind] ? `<svg class="pc-ic" viewBox="0 0 22 22" aria-hidden="true">${pc.st.icons[c.kind]}</svg>` : "");
    // a row with a favourite: its ★ choice marked, and a ☆ after it to make the one picked now the favourite
    const favs = vid.st.favourites || {};
    const favMark = (row, val) => (favs[row] === String(val) ? `<span class="pv-fav-mark" aria-label="your favourite">★</span>` : "");
    const favTip = (row, val, tip) => (favs[row] === String(val) ? `${tip ? `${tip} · ` : ""}★ Your favourite` : tip);
    const favBtn = (row, cur, lab) => {
      const on = favs[row] === String(cur);
      return `<button type="button" class="pv-fav${on ? " on" : ""}" data-pv-fav="${row}" data-pv-fav-val="${cur}" title="${esc(on
        ? `“${lab}” is your favourite: an image with no video yet starts with it. Click to have no favourite here`
        : `Make “${lab}” your favourite: an image with no video yet starts with it`)}">${on ? "★" : "☆"}</button>`;
    };
    // a choice with an example clip (video/previews.py) plays it while the mouse rests on it; Speed plays the
    // chosen tour or story's own at that pace
    const clips = new Set(vid.st.previews || []);
    const prev = (row, val) => {
      const clip = row === "speed" ? `speed-${vid.opening}` : `${row}-${val}`;
      return clips.has(clip) ? ` data-pv-prev="${clip}"${row === "speed" ? ` data-pv-rate="${val}"` : ""}` : "";
    };
    const seg = (attr, opts, cur, tips = {}) => {
      const row = FAV_ROW[attr], tip = (val) => (row ? favTip(row, val, tips[val]) : tips[val]);
      const lab = opts.find(([val]) => String(val) === String(cur))?.[1];
      const html = `<div class="seg" role="group">${opts.map(([val, lab]) =>
        `<button type="button" ${attr}="${val}" class="${String(cur) === String(val) ? "on show" : ""}"${tip(val) ? ` title="${esc(tip(val))}"` : ""}${row ? prev(row, val) : ""}>${lab}${row ? favMark(row, val) : ""}</button>`).join("")}</div>`;
      return row && lab && attr !== "data-pv-open" ? `<div class="pv-seg-row">${html}${favBtn(row, cur, lab)}</div>` : html;
    };
    const modeTips = Object.fromEntries(Object.entries(MODE_LABEL).map(([k, [, tip]]) => [k, tip]));
    const openTips = Object.fromEntries(Object.entries(OPENING_LABEL).map(([k, [, tip]]) => [k, tip]));
    const main = vid.st.candidates.find((c) => c.main);
    const rows = vid.stops.map((s, i) => {
      const c = byKey[s.key];
      if (!c) return "";
      return `<div class="pv-row" data-pv-i="${i}">
        <div class="pv-row-head"><span class="pv-n">${i + 1}</span><span class="pc-obj-name">${icon(c)}${esc(c.name)}</span>
          <span class="pv-btns"><button type="button" data-pv-move="-1" title="Earlier"${i ? "" : " disabled"}>↑</button><button type="button" data-pv-move="1" title="Later"${i < vid.stops.length - 1 ? "" : " disabled"}>↓</button><button type="button" data-pv-remove="${esc(c.key)}" title="Take it out">×</button></span></div>
        <div class="pv-row-opts">${seg("data-pv-hold", HOLDS, s.hold)}
          ${seg("data-pv-mode", Object.entries(MODE_LABEL).map(([k, [lab]]) => [k, lab]), s.mode || "auto", modeTips)}</div></div>`;
    }).join("");
    const picked = vidKeys();
    const rest = vid.st.candidates.filter((c) => !c.main && !picked.has(c.key));
    const addRow = (c) => `<button type="button" class="pv-add" data-pv-add="${esc(c.key)}"><span class="pc-obj-name">${icon(c)}${esc(c.name)}</span><span class="pc-obj-meta">${esc([c.type, c.distance].filter(Boolean).join(" · "))}</span></button>`;
    const groups = [["Shown in Plate solving", rest.filter((c) => c.state === "show")], ["Hidden", rest.filter((c) => c.state === "hide")],
      ["Stars with a name", rest.filter((c) => c.state === "star")]].filter(([, l]) => l.length);
    const astSecs = vid.opening === "asteroid" && vid.st.asteroid?.seconds;   // with the Solar System part or without
    const durs = vidFmts().map((f) => (astSecs ? astSecs[vid.solar !== false ? "solar" : "photo"] : vid.durations?.[f])).filter(Boolean)
      .map((d) => d + (vid.opening === "fly" && vid.orbit ? vid.st.orbit_seconds?.after || 0 : 0));
    const langCur = vid.langs.size > 1 ? "both" : [...vid.langs][0];
    const target = esc(main?.name || "the middle of the photo");
    // the tours move round the photo; the stories tell one thing about it. With a starless copy the 3D fly-in takes
    // the slow zooms' place; a story this image can't have yet is shown greyed, with what it needs
    const tours = Object.keys(OPENING_LABEL).filter((k) => !STORIES.includes(k) && (vid.st.starless ? k !== "zoomin" && k !== "zoomout" : k !== "fly" && k !== "flyout"));
    const storyBtn = (k) => {
      const missing = vid.opening === k ? "" : openingMissing(k), [lab, tip] = OPENING_LABEL[k];
      return `<button type="button" data-pv-open="${k}" class="${vid.opening === k ? "on show" : ""}"${missing ? " disabled" : ""} title="${esc(missing || favTip("opening", k, tip))}"${prev("opening", k)}>${lab}${favMark("opening", k)}</button>`;
    };
    const start = `<section class="pc-sec"><h4>Tour of the photo</h4>${seg("data-pv-open", tours.map((k) => [k, OPENING_LABEL[k][0]]), vid.opening, openTips)}
      <h4 class="pc-h-sub">Or a story</h4><div class="pv-seg-row"><div class="seg" role="group">${STORIES.map(storyBtn).join("")}</div>${favBtn("opening", vid.opening, OPENING_LABEL[vid.opening]?.[0] || vid.opening)}</div>`;
    const pace = ["hr", "time", "asteroid", "stack", "orbit", "fly", "flyout"].includes(vid.opening) ? (vid.speed || 1) : 1;
    const speedSec = `<section class="pc-sec"><h4>Speed</h4>${seg("data-pv-speed", [[0.5, "0.5×"], [0.75, "0.75×"], [1, "Normal"], [1.5, "1.5×"], [2, "2×"]], pace, { 0.5: "Slow: twice as long", 2: "Fast: half as long" })}
        <p class="pc-hint">${durs.length ? `About ${secs(Math.max(...durs) / pace)}. ` : ""}The same video played slower or faster: nothing is cut or added.</p></section>`;
    const tail = `<section class="pc-sec"><h4>Format</h4>${seg("data-pv-fmt", [["reel", "Reel 9:16"], ["feed34", "Feed 3:4"], ["feed", "Feed 4:5"], ["both", "Both"]], vid.fmt)}
        ${seg("data-pv-res", [[1080, "1080p"], [1440, "1440p"]], vid.res, { 1080: "What Instagram shows", 1440: "The same video, sharper on a big screen or a phone that plays it as is" })}
        ${seg("data-pv-fps", [[60, "60 fps"], [30, "30 fps"]], vid.fps, { 60: "Smoother: a slow zoom glides. Twice the frames, so twice as long to render", 30: "Half the frames: quicker to render" })}
        <p class="pc-hint">Reel: ${vid.res === 1440 ? "1440 × 2560" : "1080 × 1920"}, the text kept clear of Instagram's buttons. Feed 3:4: ${vid.res === 1440 ? "1440 × 1920" : "1080 × 1440"}, Instagram's portrait now (Both makes it with the Reel); 4:5: ${vid.res === 1440 ? "1440 × 1800" : "1080 × 1350"}, the older one. ${vid.fps} fps, H.264. A draft is always half of 1080.</p></section>
      <section class="pc-sec"><h4>Language</h4>${seg("data-pv-lang", [["en", "English"], ["es", "Español"], ["both", "Both"]], langCur)}</section>`;
    // where a slow zoom (or the fly-in) ends, or one going out starts: the box on the photo, the detail in words,
    // that frame's own pixels
    const endSec = () => {
      const r = endRange(), k = endK(), out = vid.opening === "zoomout" || vid.opening === "flyout";
      const which = out ? "first" : "last";
      const still = vid.still?.url ? `<img src="${vid.still.url}" alt="" title="The ${which} frame at full size: click to see all of it">` : `<span>Loading the ${which} frame…</span>`;
      return `<section class="pc-sec"><h4>${out ? "Starts at" : "Ends at"} ${vid.end ? `<small><button type="button" class="link-btn" data-pv-end-reset>back to the default</button></small>` : "<small>the default</small>"}</h4>
        <input type="range" class="pv-end" data-pv-end min="${r.min}" max="${r.max}" step="0.01" value="${k}" aria-label="${out ? "How close the zoom starts" : "How close the zoom ends"}">
        <p class="pc-hint" id="pvEndWords">${endWords(k)}.</p>
        <div class="pv-still" id="pvStill">${still}</div>
        <p class="pc-hint">The box on the photo is the ${which} frame; above, the middle of it at the video's own pixels (click it for all of it).</p></section>`;
    };
    if (vid.opening === "hr") {
      const clean = vid.style === "clean", sort = vid.style === "sort", real = (clean || sort) && vid.hrstars === "real" && vid.st.starless;
      const hrStars = clean || sort ? `<section class="pc-sec"><h4>Stars</h4>${vid.st.starless
        ? seg("data-pv-hrstars", [["real", "Real stars"], ["dots", "Dots"]], vid.hrstars, sort ? { real: "Each star's own patch of light from the photo is what moves into the diagram", dots: "A dot in each star's colour, as big as it is bright, moves instead" } : { real: "The photo starts without its stars; each one switches on with its own light as it lands on the diagram", dots: "A dot in each star's colour over the photo" })
        : `<p class="pc-hint">Dots over the photo. Save the same image without its stars beside it as <code>&lt;image&gt;_starless.jpg</code> and the stars can switch on with their own light instead.</p>`}
        ${real ? `<p class="pc-hint">From ${esc(vid.st.starless)}, the same photo without its stars.</p>` : ""}</section>` : "";
      const hr3dSec = clean ? `<section class="pc-sec"><h4>3D view</h4>${seg("data-pv-hr3d", [["window", "Sliding window"], ["hist", "Instead of the histogram"], ["off", "Off"]], vid.hr3d,
          { window: "Under the histogram, a window slides in as the stars start coming in: the same stars in 3D, each at its own distance from the Earth, the view turning slowly round them while they fill it. It slides away before the loupe needs its place",
            hist: "The histogram's panel shows the stars in 3D instead of bars: a cone from the Earth seen from the side, turning a little, its depth opening out as the light-years go by; the loupe's star ringed in it",
            off: "As before: the histogram only" })}
        <p class="pc-hint">${{ window: "A window under the histogram while the stars come in: the same stars in 3D, turning slowly from our own view out to the side. The cluster or nebula's own distance is marked once the stars reach it.",
          hist: "The histogram's bars become the cone of stars seen from the side, turning a little to and fro; the loupe's star is ringed in it with a line from the Earth.",
          off: "The video as before, with the histogram of distances only." }[vid.hr3d] || ""}</p></section>` : "";
      return `${start}<p class="pc-hint">${sort
        ? `It opens on the finished photo; the nebula fades out and the stars are left alone on black. Then they leave their places: first they slide sideways by colour, hot blue to the left and cool red to the right, a colour bar growing under them; then they move up and down by how bright each one truly is, until they stand as the HR diagram. The Sun and the kinds of star are named, then the stars fly back home and the photo comes back as it began, so the Reel loops. The stars with no colour or distance from Gaia fade away while the others move`
        : clean
        ? `It opens on the finished photo with only your handle; the name comes in, the stars fade out, and the empty HR diagram and histogram come in. Then the stars come back the nearest first, on the photo and on the diagram (top right) at the same moment, a count at the top left and the histogram's axis opening out as the light-years go by. Then the nearest, the brightest to us, truly the brightest and the farthest ringed, the loupe (under the histogram) on each and a dashed line on the histogram at its distance, the Sun, the diagram grows and the kinds of star are named. Last a sweep from blue to red, a bar of the stars by colour filling in, and everything fades away to the photo alone, as it began, so the Reel loops cleanly. Only the stars in the frame count`
        : `The whole photo at the top, the HR diagram under it, as on the card <i>What kind of stars they are</i>. The stars come in on both at the same moment, the nearest first, a count of them and of the light-years above; then the nearest, the farthest and the brightest ringed on both, the Sun, and the kinds of star named`}.</p>
        <p class="pc-hint">Colours and distances from ESA's Gaia, asked once for this image (the first time takes a minute).</p></section>
        <section class="pc-sec"><h4>Style</h4>${seg("data-pv-style", [["clean", "Over the photo"], ["sort", "Stars sorting"], ["card", "Card"]], vid.style, { clean: "Only the photo, the diagram, a histogram and the loupe", sort: "The photo's own stars leave the sky and sort themselves into the diagram, by colour and then by brightness", card: "The glass card's panel, the photo small above the diagram" })}</section>
        ${hrStars}${hr3dSec}${speedSec}${tail}`;
    }
    if (vid.opening === "time") {
      const globular = /globular/i.test(main?.type || "");
      const pauseSec = `<section class="pc-sec"><h4>The pauses</h4>${seg("data-pv-tmclean", [["clean", "Photo alone"], ["marks", "Tails"]], vid.tmclean !== false ? "clean" : "marks",
          { clean: "When the years stop, the tails fade out: the photo itself is the sky in so many years", marks: "The tails stay on through the pauses" })}
        ${vid.tmclean === false ? "" : `<p class="${globular ? "sv-warn" : "pc-hint"}">${globular
          ? "This is a globular cluster: where it stood, the photo alone may show a dark disc with a faint ring (the starless copy there). Make a draft and look at the pause."
          : "With a globular cluster a dark disc may be left where it stood; an open cluster's stars are cut out one by one, so there it should not show. Make a draft and look at the pause."}</p>`}</section>`;
      return `${start}<p class="pc-hint">It opens on the finished photo with only your handle; the name and the diagram of motions at the top right come in (each star by how fast it drifts east and north, ESA's Gaia), and by the second second the years run forward, the sky held still, a star cluster's stars flaring gold one after another as they set off: each star slides along its own line with a short tail, the cluster's gold and all together, leaving the nebula behind. A pause (the photo alone, below) while the camera closes in on the cluster, then it rides back to today with it: the cluster stays put while the other stars and the nebula slide back past behind it. Then it pulls out and the finished photo is left alone, as it began, so the Reel loops. About 20 s at normal speed.</p>
        <p class="pc-hint">How many years: what moves the cluster about a third of the photo (without one, the field's stars a little). The same as the time machine in Explore shows.</p>
        ${vid.st.starless ? `<p class="pc-hint">The stars are cut out of your photo with ${esc(vid.st.starless)}.</p>`
          : `<p class="sv-warn">It needs the same image without its stars beside it, as <code>&lt;image&gt;_starless.jpg</code>.</p>`}</section>
        ${pauseSec}${speedSec}${tail}`;
    }
    if (vid.opening === "asteroid") {
      const a = vid.st.asteroid, others = (a?.all || []).filter((b) => b.name !== a.name);
      const solarSec = a ? `<section class="pc-sec"><h4>The end</h4>${seg("data-pv-solar", [["solar", "Solar System"], ["photo", "Photo"]], vid.solar !== false ? "solar" : "photo",
          { solar: "From its path, the patch of sky becomes a card in space at the asteroid, its real way round the Sun in those hours drawn over it; then the camera backs away and turns until it looks down on the Solar System, the line of sight on to the target; then back to the card, and out to the photo", photo: "After its path, the camera pulls out to the photo" })}
        ${vid.solar !== false ? `<p class="pc-hint">${others.length ? `All ${others.length + 1} asteroids seen in this image's subs are shown, each on its own night (${[a, ...others].map((b) => `${esc(b.name)}, ${fmtDay(b.night)}`).join("; ")}), the date counting from one to the next. ` : ""}Orbits from NASA/JPL's Small-Body Database (asked once per asteroid), the main belt behind from the Solar System view.</p>` : ""}</section>` : "";
      return `${start}${a ? `<p class="pc-hint">It opens on the finished photo with only your handle; the name comes in and the camera closes in on the patch of sky <b>${esc(a.name)}</b> crossed on the night of ${fmtDay(a.night)}, what it is, how big and how far coming in at the top left. Then the photo gives way to your subs, one after another (${nf0.format(a.subs)} of them, set on the photo's stars): the stars stand still and the asteroid creeps across, ringed in gold, the time of night counting and the km it has gone. Then the finished photo comes back with its path drawn on it, the line fading back so the faint streak the stack kept of it (if any) shows, and under it how far it went while you took the subs (km, and its speed round the Sun)${vid.solar !== false ? ". Then that view becomes a card in space at the asteroid, its real way round the Sun in those hours drawn over it in gold (not along the line on the photo: the Earth moves too), and the camera backs away and turns until it looks down on the Solar System, then turns slowly round it so the orbits show their tilt: the asteroid on its orbit, a gold line from it to the Earth and on, dashed, to the target. Then back to the card, and the camera pulls out to the photo alone, as it began, so the Reel loops" : "; then the camera pulls out to the photo alone, as it began, so the Reel loops"}.</p>
        <p class="pc-hint">The subs are read from your raw folder for this, a few seconds. Positions from IMCCE's SkyBoT, the subs set on ESA's Gaia stars.</p>`
        : `<p class="sv-warn">No asteroid seen in this image's subs yet: look for them in Explore (the Asteroids tab).</p>`}</section>
        ${solarSec}${speedSec}${tail}`;
    }
    if (vid.opening === "stack") {
      return `${start}<p class="pc-hint">It opens on the finished photo with only your handle; the name comes in, and under it how many frames went in. Then the photo gives way to a single raw sub of yours, set on the photo's stars: grain, a few stars, the target barely there. It holds; then the subs add up, doubling at an even pace to every one of them, each step the plain mean of the subs so far, so the noise sinks and the faint light comes up out of it. A small plot at the bottom left follows the signal to noise as they add up, beside the √N an ideal stack follows, both axes growing with the stack so the line always fills it, its head saying how many times one frame's it is. Then the finished photo comes back over the stack (<i>Stacked, then processed</i>) and the words fade away to the photo alone, as it began, so the Reel loops.</p>
        <p class="pc-hint">Every sub of the image's nights still in your raw folder is read and matched to ESA's Gaia stars, as for the asteroids: about a minute and a half for 800 subs, the draft too. All of them are shown with one stretch, the deepest one's, so the grain at the start is the noise there really is.</p></section>
        ${speedSec}${tail}`;
    }
    if (vid.opening === "orbit") {
      const scale = (vid.st.orbit_seconds?.alone || 0) > 22;
      return `${start}<p class="pc-hint">It opens on the finished photo with only your handle and the name. The camera backs away and starts to turn: the photo's sky fades off it (the ${esc(main?.type?.toLowerCase().includes("galaxy") ? "galaxy" : "nebula")} stays, with a light grid where the photo is) and the stars stand out in front of it, each at its own distance (ESA's Gaia, asked once for this image), a light-year ruler running from the Earth. ${scale
        ? `Half a turn round them; then everything goes to scale: the stars collapse into a dot at the Earth, the camera pulls far back and the frame's other galaxies slide out to their own distances, each named, the ruler counting millions of light-years. It holds, still turning, then comes back`
        : `A whole turn round them`}, ending on the finished photo, the words gone, so the Reel loops.</p>
        ${vid.st.starless ? `<p class="pc-hint">The stars are cut out of your photo with ${esc(vid.st.starless)}, as for the 3D fly-in. The same scene as <i>Look in 3D</i> in Plate solving. You can also add it after the 3D fly-in (Tour of the photo → 3D fly-in → Then).</p>`
          : `<p class="sv-warn">It needs the same image without its stars beside it, as <code>&lt;image&gt;_starless.jpg</code>.</p>`}</section>
        ${speedSec}${tail}`;
    }
    if (vid.opening === "fly" || vid.opening === "flyout") {
      const how = vid.opening === "fly"
        ? `From the whole photo slowly into ${target}, the camera flying through the stars: each one hangs at its own distance (ESA's Gaia, asked once for this image), so the near ones grow and fly past and the far ones barely move`
        : `From close on ${target} slowly back out to the whole photo, through the stars: each one hangs at its own distance (ESA's Gaia, asked once for this image), so the near ones come in from behind the camera and shrink to their places while the far ones slide in from the edges. Along the bottom, a histogram of the stars by distance fills as they come into the frame, its axis opening out to the farthest`;
      const then = vid.opening === "fly" ? `<section class="pc-sec"><h4>Then</h4>${seg("data-pv-orbit", [["name", "End on the name"], ["orbit", "3D orbit"]], vid.orbit ? "orbit" : "name",
          { name: "The fly-in alone: it rests on the target with its name", orbit: "After the name, the camera turns as it backs out through the stars and goes round them (the 3D orbit story), ending on the fly-in's first frame, so the Reel loops" })}
        ${vid.orbit ? `<p class="pc-hint">About ${secs(vid.st.orbit_seconds?.after || 0)} more. Try the orbit on its own first under <i>Or a story</i> → 3D orbit.</p>` : ""}</section>` : "";
      return `${start}<p class="pc-hint">${how}. A galaxy is far beyond every star of ours: its stars' depths are compressed.</p>
        ${vid.st.starless ? `<p class="pc-hint">The stars are cut out of your photo with ${esc(vid.st.starless)}.</p>`
          : `<p class="sv-warn">It needs the same image without its stars beside it, as <code>&lt;image&gt;_starless.jpg</code>.</p>`}</section>
        ${endSec()}${then}${speedSec}${tail}`;
    }
    if (ZOOMS.has(vid.opening)) {
      const starTips = Object.fromEntries(Object.entries(STARS_LABEL).map(([k, [, tip]]) => [k, tip]));
      return `${start}<p class="pc-hint">${vid.opening === "zoomin" ? `From the whole photo slowly into ${target}` : `From close on ${target} slowly out to the whole photo`}, at a steady pace, then its name. No stops, no rings${durs.length ? ` · about ${secs(Math.max(...durs))}` : ""}.</p></section>
        ${endSec()}
        <section class="pc-sec"><h4>Stars</h4>${vid.st.starless
          ? `${seg("data-pv-stars", Object.entries(STARS_LABEL).map(([k, [lab]]) => [k, lab]), vid.stars, starTips)}
             <p class="pc-hint">From ${esc(vid.st.starless)}, the same photo without its stars.</p>`
          : `<p class="pc-hint">Save the same image without its stars beside it as <code>&lt;image&gt;_starless.jpg</code> and the slow zooms make way for the 3D fly-in, each star at its own distance.</p>`}</section>
        ${tail}`;
    }
    return `${start}</section>
      <section class="pc-sec"><h4>Stops <small>${vid.stops.length}${durs.length ? ` · about ${secs(Math.max(...durs))}` : ""}</small></h4>
        <p class="pc-hint">${vid.opening === "dive" ? `Starts on the whole photo, dives into ${target}, then visits these in order` : `Starts close on ${target}, pulls back to the whole photo, visits these in order`} and ends on the whole photo with every ring and the title.</p>
        ${vid.stops.length ? `<div class="pv-rows">${rows}</div>` : `<p class="pc-hint">No stops: only the pull-back and the title. Add some below, or click them on the photo.</p>`}
        ${vid.stops.length > 2 ? `<div class="pc-links"><button type="button" class="link-btn" data-pv-auto>Order them along the shortest path</button></div>` : ""}</section>
      ${groups.length ? `<section class="pc-sec"><h4>Add</h4>${groups.map(([lab, l]) => `<div class="pc-objs-sub">${lab}</div><div class="pv-adds">${l.map(addRow).join("")}</div>`).join("")}</section>` : ""}
      ${tail}`;
  }

  function videoFootHtml() {
    return `<div class="pv-msg"><span class="sv-msg">${esc(videoMsg())}</span><div class="pv-queue">${videoQueueHtml()}</div></div>
      <span class="pv-foot-btns">${videoBtnsHtml()}</span>`;
  }

  /** While a video renders the same buttons put the next one in the queue: it starts on its own when the one before ends. */
  function videoBtnsHtml() {
    const vid = pc.vid, job = vid?.job, busy = !!job?.running;
    const n = vidFmts().length * (vid?.langs?.size || 1);
    const off = vid?.st ? "" : " disabled", after = " · it starts on its own when the video rendering now ends";
    const mine = busy && job.key === pc.t.key && job.file === pc.v.file;
    return `${busy ? `<button type="button" class="ghost-btn" data-pv="cancel" title="Stop the video rendering now${mine ? "" : ` (${esc(T[job.key]?.name || job.key)})`}; the next one waiting then starts">Cancel</button>` : ""}
      <button type="button" class="ghost-btn" data-pv="draft"${off} title="Half size and quick: to check the path${busy ? after : ""}">${busy ? "Queue draft" : "Draft"}</button>
      <button type="button" class="ghost-btn primary" data-pv="render"${off}${busy ? ` title="${after.slice(3)}"` : ""}>${busy ? "Queue" : "Render"} ${n > 1 ? `${n} videos` : "video"}</button>`;
  }

  /** A request in a few words: which video, in which format(s) and language(s), how sharp, how fast. */
  function videoWhat(w) {
    const bits = [OPENING_LABEL[w.opening]?.[0] || w.opening, w.fmts.map((f) => FMT_LABEL[f] || f).join(" + "),
      w.langs.map((l) => l.toUpperCase()).join(" + ")];
    if (w.draft) bits.push("draft");
    else bits.push(`${w.res}p${w.fps ? ` ${w.fps} fps` : ""}`);
    if (w.speed && w.speed !== 1) bits.push(`${w.speed}×`);
    return bits.join(" · ");
  }

  /** The videos waiting their turn, numbered as in "Video 1 of 7", each with a × to take it out; `attr` names the × for the panel or the corner note. */
  function videoQueueHtml(job = pc.vid?.job, attr = "data-pv-unq", clear = "data-pv-clearq") {
    const q = job?.running ? job.queue || [] : [];
    if (!q.length) return "";
    let n = job.overall_index - job.index + job.count;      // the videos before the first one waiting
    const rows = q.map((w) => {
      const from = n + 1;
      n += w.count;
      return `<div class="pv-q"><span class="pv-q-n">${w.count > 1 ? `${from}–${n}` : from}</span>
        <span class="pv-q-what"><b>${esc(T[w.key]?.name || w.key)}</b> ${esc(videoWhat(w))}</span>
        <button type="button" class="sv-x" ${attr}="${w.qid}" title="Take it out of the queue" aria-label="Take it out of the queue">×</button></div>`;
    }).join("");
    return `<div class="pv-q-head"><span>Waiting · ${q.length}</span>${q.length > 1 ? `<button type="button" class="link-btn" ${clear}>Clear all</button>` : ""}</div>
      <div class="pv-q-rows">${rows}</div>`;
  }

  /** The foot again while a render goes on: the words each time, the queue and the buttons only when they change (so a click on them isn't lost). */
  function refreshVideoFoot() {
    const foot = $("#poster .pv-foot");
    if (!foot) return;
    foot.querySelector(".sv-msg").textContent = videoMsg();
    for (const [sel, html] of [[".pv-queue", videoQueueHtml()], [".pv-foot-btns", videoBtnsHtml()]]) {
      const el = foot.querySelector(sel);
      if (el.dataset.html !== html) { el.innerHTML = html; el.dataset.html = html; }
    }
  }

  function videoMsg() {
    const vid = pc.vid, job = vid?.job;
    if (!job?.running) return vid?.msg || "";
    if (job.key !== pc.t.key || job.file !== pc.v.file) return `${T[job.key]?.name || job.key} · ${videoJobWords(job)}`;
    return videoJobWords(job);
  }

  function videoJobWords(job) {
    const what = `${job.draft ? "Draft" : "Video"}${job.overall_total > 1 ? ` ${job.overall_index + 1} of ${job.overall_total}` : ""}`;
    if (!job.total) return `${what}: ${job.phase}`;
    return `${what}: frame ${int(job.frame)} of ${int(job.total)}${job.eta != null ? ` · ${secs(job.eta)} left` : ""}`;
  }

  function videoDoneWords(job) {
    const done = job.done || [];
    return job.error || (job.phase === "Cancelled" ? "Cancelled."
      : `${done.length} video${done.length === 1 ? "" : "s"} made · ${done.map((d) => secs(d.seconds)).join(", ")}`);
  }

  async function startVideo(draft) {
    const vid = pc.vid;
    vid.msg = "";
    try {
      const j = await api("api/video", { target: pc.t.key, file: pc.v.file, stops: vid.stops, formats: vidFmts(),
        langs: [...vid.langs], draft, opening: vid.opening, res: vid.res, stars: vid.stars, fps: vid.fps, speed: vid.speed || 1, end: vid.end || 0,
        style: vid.style, hrstars: vid.hrstars, hr3d: vid.hr3d || "window", tmclean: vid.tmclean !== false, orbit: vid.opening === "fly" && !!vid.orbit, solar: vid.solar !== false });
      vid.job = jobs.video = j.job;
      watchJobs();
    } catch (err) { vid.msg = err.message; }
    renderPost();
  }

  /** The panel's image's video is done: the new videos in the list, the first one picked. */
  /** The shown video to the Recycle Bin (the Trash on macOS and Linux), after a yes; the next one along is shown instead. */
  async function deleteVideo(name) {
    const vid = pc.vid;
    if (!confirm(`Move ${name} to the ${trash}?`)) return;
    const el = $("#pvVideo");     // let go of the file first: Windows won't move one that's still being read
    if (el) { el.pause(); el.removeAttribute("src"); el.load(); el.dataset.src = ""; }
    try {
      const j = await api("api/video/delete", { target: pc.t.key, file: pc.v.file, name });
      if (pc?.vid !== vid) return;
      vid.st.videos = j.videos;
      vid.sel = null;            // the first video in the shown language
      vid.msg = `${name} is in the ${trash}.`;
    } catch (err) {
      if (pc?.vid !== vid) return;
      vid.msg = err.message;
    }
    renderPost();
  }

  async function videoDone(job) {
    const vid = pc.vid;
    try {
      const st = await api(`api/video?${new URLSearchParams({ target: pc.t.key, file: pc.v.file })}`);
      if (pc?.vid !== vid) return;
      vid.st.videos = st.videos;
      vid.sel = job.done?.[0]?.name || vid.sel;
      vid.msg = videoDoneWords(job);
    } catch (err) {
      if (pc?.vid !== vid) return;
      vid.msg = err.message;
    }
    renderPost();
  }

  /** Put the player in: a re-render of the panel keeps the same <video> (and where it was) when it shows the same file. */
  function mountPlayer(old) {
    const slot = $("#pvSlot");
    if (!slot) return;
    if (old && old.dataset.src === slot.dataset.src) { slot.replaceWith(old); syncStripHead(); return; }
    const el = document.createElement("video");
    Object.assign(el, { controls: true, loop: true, muted: true, playsInline: true, preload: "metadata", src: slot.dataset.src });
    el.id = "pvVideo";
    el.dataset.src = slot.dataset.src;
    el.addEventListener("timeupdate", syncStripHead);
    el.addEventListener("seeked", syncStripHead);
    slot.replaceWith(el);
  }

  // ---- a choice's example: its clip plays beside the button while the mouse rests on it ----
  const pvPrev = { box: null, btn: null, timer: 0 };
  function placePreview() {
    const { box, btn } = pvPrev;
    if (!box || !btn?.isConnected) return;
    const r = btn.getBoundingClientRect(), w = box.offsetWidth, h = box.offsetHeight;
    // left of the choices' column (on the right edge), so it covers none of them; level with the button, on the screen
    const col = (btn.closest(".pc-sec") || btn).getBoundingClientRect();
    box.style.left = `${Math.max(8, col.left - w - 12)}px`;
    box.style.top = `${Math.min(Math.max(8, r.top + r.height / 2 - h / 2), innerHeight - h - 8)}px`;
  }
  function showPreview(btn) {
    if (!pvPrev.box) {
      pvPrev.box = document.createElement("div");
      pvPrev.box.className = "pv-preview";
      pvPrev.box.innerHTML = `<video muted loop playsinline preload="auto"></video><span></span>`;
      pvPrev.box.querySelector("video").addEventListener("loadedmetadata", placePreview);
      document.body.append(pvPrev.box);
    }
    const v = pvPrev.box.querySelector("video"), src = `previews/${btn.dataset.pvPrev}.mp4`, rate = +btn.dataset.pvRate || 0;
    if (v.dataset.src !== src) { v.src = src; v.dataset.src = src; }
    v.currentTime = 0;
    v.playbackRate = rate || 1;
    v.play().catch(() => {});
    pvPrev.box.querySelector("span").textContent = rate ? (rate === 1 ? "At its normal pace" : `At ${rate}×`) : "Example, from the Pleiades";
    pvPrev.box.classList.add("on");
    placePreview();
  }
  function hidePreview() {
    clearTimeout(pvPrev.timer);
    pvPrev.btn = null;
    if (pvPrev.box) { pvPrev.box.classList.remove("on"); pvPrev.box.querySelector("video").pause(); }
  }
  document.addEventListener("mouseover", (e) => {
    const btn = e.target.closest?.("[data-pv-prev]");
    if (btn === pvPrev.btn) return;
    hidePreview();
    if (btn) { pvPrev.btn = btn; pvPrev.timer = setTimeout(() => showPreview(btn), 300); }
  });
  document.addEventListener("scroll", hidePreview, true);
  document.addEventListener("mousedown", hidePreview);

  /** A click in the Video tab; true when it was one of its controls. */
  function videoClick(e) {
    const vid = pc.vid;
    if (!vid?.st) return false;
    const fav = e.target.closest("[data-pv-fav]");
    if (fav) {
      const row = fav.dataset.pvFav, val = fav.dataset.pvFavVal;
      api("api/video/favourite", { row, value: vid.st.favourites?.[row] === val ? null : val })
        .then((j) => { vid.st.favourites = j.favourites; renderPost(); })
        .catch((err) => { vid.msg = err.message; renderPost(); });
      return true;
    }
    const act = e.target.closest("[data-pv]")?.dataset.pv;
    if (act === "draft" || act === "render") { startVideo(act === "draft"); return true; }
    if (act === "cancel") { api("api/video/cancel", {}).catch(() => {}); return true; }
    const unq = e.target.closest("[data-pv-unq]")?.dataset.pvUnq;
    if (unq || e.target.closest("[data-pv-clearq]")) {
      api("api/video/cancel", unq ? { qid: +unq } : { clear: true }).then((j) => { vid.job = jobs.video = j.job; refreshVideoFoot(); drawJobs(); }).catch(() => {});
      return true;
    }
    const row = e.target.closest("[data-pv-i]");
    const move = e.target.closest("[data-pv-move]")?.dataset.pvMove;
    if (row && move) {
      const i = +row.dataset.pvI, j = i + +move;
      if (j >= 0 && j < vid.stops.length) { [vid.stops[i], vid.stops[j]] = [vid.stops[j], vid.stops[i]]; replanVideo(); }
      return true;
    }
    const add = e.target.closest("[data-pv-add]")?.dataset.pvAdd;
    if (add) { vid.stops.push({ key: add, hold: 2.5, mode: "auto" }); replanVideo(); return true; }
    const remove = e.target.closest("[data-pv-remove]")?.dataset.pvRemove;
    if (remove) { vid.stops = vid.stops.filter((s) => s.key !== remove); replanVideo(); return true; }
    const hold = e.target.closest("[data-pv-hold]")?.dataset.pvHold;
    if (row && hold) { vid.stops[+row.dataset.pvI].hold = +hold; replanVideo(); return true; }
    const mode = e.target.closest("[data-pv-mode]")?.dataset.pvMode;
    if (row && mode) { vid.stops[+row.dataset.pvI].mode = mode; replanVideo(); return true; }
    if (e.target.closest("[data-pv-auto]")) { replanVideo(true); return true; }
    const open = e.target.closest("[data-pv-open]")?.dataset.pvOpen;
    if (open) { vid.opening = open; replanVideo(); return true; }
    const style = e.target.closest("[data-pv-style]")?.dataset.pvStyle;
    if (style) { vid.style = style; renderPost(); return true; }
    const hrstars = e.target.closest("[data-pv-hrstars]")?.dataset.pvHrstars;
    if (hrstars) { vid.hrstars = hrstars; renderPost(); return true; }
    const hr3d = e.target.closest("[data-pv-hr3d]")?.dataset.pvHr3d;
    if (hr3d) { vid.hr3d = hr3d; renderPost(); return true; }
    const tmclean = e.target.closest("[data-pv-tmclean]")?.dataset.pvTmclean;
    if (tmclean) { vid.tmclean = tmclean === "clean"; renderPost(); return true; }
    const orbitThen = e.target.closest("[data-pv-orbit]")?.dataset.pvOrbit;
    if (orbitThen) { vid.orbit = orbitThen === "orbit"; renderPost(); return true; }
    const solarEnd = e.target.closest("[data-pv-solar]")?.dataset.pvSolar;
    if (solarEnd) { vid.solar = solarEnd === "solar"; renderPost(); return true; }
    const stars = e.target.closest("[data-pv-stars]")?.dataset.pvStars;
    if (stars) { vid.stars = stars; renderPost(); return true; }
    const fps = e.target.closest("[data-pv-fps]")?.dataset.pvFps;
    if (fps) { vid.fps = +fps; renderPost(); return true; }
    const speed = e.target.closest("[data-pv-speed]")?.dataset.pvSpeed;
    if (speed) { vid.speed = +speed; renderPost(); return true; }
    if (e.target.closest("[data-pv-end-reset]")) { vid.end = null; renderPost(); return true; }
    if (e.target.closest("#pvStill img")) { Lightbox.open([{ src: e.target.getAttribute("src"), caption: "The last frame" }], 0); return true; }
    const res = e.target.closest("[data-pv-res]")?.dataset.pvRes;
    if (res) { vid.res = +res; renderPost(); return true; }
    const fmt = e.target.closest("[data-pv-fmt]")?.dataset.pvFmt;
    if (fmt) { vid.fmt = fmt; renderPost(); return true; }
    const shown = e.target.closest("[data-show-lang]")?.dataset.showLang;
    if (shown) { setShowLang(shown); return true; }
    const lang = e.target.closest("[data-pv-lang]")?.dataset.pvLang;
    if (lang) { vid.langs = new Set(lang === "both" ? ["en", "es"] : [lang]); renderPost(); return true; }
    const sel = e.target.closest("[data-pv-sel]")?.dataset.pvSel;
    if (sel) { vid.sel = sel; renderPost(); return true; }
    const del = e.target.closest("[data-pv-delete]")?.dataset.pvDelete;
    if (del) { deleteVideo(del); return true; }
    if (e.target.closest("[data-pv-ig]")) { store.set("igOverlay", store.get("igOverlay") === "1" ? "0" : "1"); renderPost(); return true; }
    const seek = e.target.closest("[data-pv-seek]")?.dataset.pvSeek;
    if (seek != null) {
      const el = $("#pvVideo");
      if (el && $(".pv-strip.live")) { el.currentTime = +seek; el.play().catch(() => {}); }
      return true;
    }
    return false;
  }

  // ---------- plate solving ----------
  // A target's processed images can be plate-solved with Siril (on the server); the solved "frame" lists
  // every catalog object in it. Each object (or a named group of them) is shown as a target of its own,
  // hidden (Universe view only, with "All plate-solved objects" on) or ignored. Saved to config/crops.yaml.
  const STATE_LABEL = { show: "Show", hide: "Hidden", ignore: "Ignore" };
  const STATE_TIP = {
    show: "Its own card and Universe ring, cut out of this frame",
    hide: "Only in the Universe view, with “All plate-solved objects” on",
    ignore: "Left out",
  };
  const finalsOf = (t) => t.versions.filter((v) => v.kind === "final" && v.path);
  const fmtLy = (ly) => (ly >= 1e9 ? `${nf1.format(ly / 1e9)} Gly` : ly >= 1e6 ? `${nf0.format(ly / 1e6)} Mly` : ly >= 1e4 ? `${nf0.format(ly / 1e3)} kly` : `${nf0.format(ly)} ly`);

  // ---- renders that go on in the background: the open panel shows its own image's, a note in the corner the rest ----
  const jobs = { video: null, cards: null };   // the server's last word on each
  const putAway = new Set();                    // finished renders not to show again (closed, opened, or seen in the panel)
  const jobsOpen = new Set();                   // the running notes unfolded to show their queue and buttons; folded to one line otherwise
  let jobsTimer = 0, jobsFirst = true;
  /** True when the open panel is the one that shows this render. */
  const onPanel = (kind, j) => !!(pc?.st && j.key === pc.t.key && j.file === pc.v.file && (kind === "cards" || pc.vid?.st));

  /** Ask both renders how far they got, again and again while one runs; the panel and the corner note follow. */
  async function watchJobs() {
    clearTimeout(jobsTimer);
    const was = { video: !!jobs.video?.running, cards: !!jobs.cards?.running }, lastSeen = jobs.video?.last?.id;
    const first = jobsFirst;
    const [v, c] = await Promise.all([api("api/video/status").then((j) => j.job, () => jobs.video),
      api("api/post/status").then((j) => j.job, () => jobs.cards)]);
    Object.assign(jobs, { video: v, cards: c });
    if (jobsFirst) {                             // a render that ended before the page opened isn't news
      jobsFirst = false;
      for (const j of [v, c, v?.last]) if (j?.id && !j.running) putAway.add(j.id);
    }
    if (v && pc?.vid) {
      pc.vid.job = v;
      // a video that ended since the last ask: the next one waiting may already be rendering in its place
      const fin = v.last;
      if (!first && fin && fin.id !== lastSeen && onPanel("video", fin)) { putAway.add(fin.id); videoDone(fin); }
      else refreshVideoFoot();
    }
    if (c && onPanel("cards", c)) {
      if (c.running) {
        const first = !pc.busy.startsWith("Rendering");
        pc.busy = `Rendering… ${int(c.done)} of ${int(c.total)}`;
        const msg = $("#poster .sv-foot:not(.pv-foot) .sv-msg");
        if (first) renderPost(); else if (msg) msg.textContent = pc.busy;
      } else if (was.cards) { putAway.add(c.id); cardsDone(c); }
    }
    drawJobs();
    if (v?.running || c?.running) jobsTimer = setTimeout(watchJobs, 800);
  }

  // the notes are redrawn every poll: not while a button in them is held down, or the click is lost
  let jobsHeld = false;
  $("#jobs").addEventListener("pointerdown", () => { jobsHeld = true; });
  addEventListener("pointerup", () => { setTimeout(() => { jobsHeld = false; }, 0); });

  function drawJobs() {
    if (jobsHeld) return;
    const box = $("#jobs");
    // with the Video tab open its foot shows any video rendering (and the queue), so the note would only hide its buttons
    const rows = ["video", "cards"].filter((k) => jobs[k]?.id && !putAway.has(jobs[k].id) && !onPanel(k, jobs[k])
        && !(k === "video" && jobs[k].running && pc?.vid?.st))
      .map((k) => jobRow(k, jobs[k]));
    box.hidden = !rows.length;
    box.innerHTML = rows.join("");
  }

  function jobRow(kind, j) {
    const name = T[j.key]?.name || j.key;
    const part = kind === "video" ? (j.index + (j.total ? j.frame / j.total : 0)) / (j.count || 1) : j.done / Math.max(j.total, 1);
    const words = kind === "video" ? (j.running ? videoJobWords(j) : videoDoneWords(j))
      : (j.running ? `Card ${int(Math.min(j.done + 1, j.total))} of ${int(j.total)}` : cardsDoneWords(j));
    const failed = !j.running && (j.error || (kind === "video" ? j.phase === "Cancelled" : !j.result));
    const bar = `<div class="job-bar"><i style="width:${(Math.min(part, 1) * 100).toFixed(1)}%"></i></div>`;
    const what = `<span class="job-what">${kind === "video" ? (j.draft ? "Draft video" : "Video") : "Cards"} · ${esc(name)}</span>`;
    if (j.running && !jobsOpen.has(kind)) {
      // folded: one line and the bar, so it hides little of the panel under it
      const of = kind === "video" ? (j.overall_total > 1 ? `${j.overall_index + 1}/${j.overall_total}` : "") : `${int(j.done)}/${int(j.total)}`;
      const left = kind === "video" ? (j.eta != null ? `${secs(j.eta)} left` : j.phase || "") : "";
      return `<div class="job running folded" data-job="${kind}" title="Show the queue and the buttons">
          <div class="job-head">${what}<span class="job-of">${of}</span><span class="job-fold" aria-hidden="true">▸</span></div>
          <div class="job-line">${bar}${left ? `<span class="job-left">${esc(left)}</span>` : ""}</div>
        </div>`;
    }
    return `<div class="job${j.running ? " running" : failed ? " failed" : ""}" data-job="${kind}">
        <div class="job-head"${j.running ? ` title="Fold it to one line"` : ""}>${what}
          ${j.running ? `<span class="job-fold" aria-hidden="true">▾</span>` : `<button class="job-x" type="button" data-job-act="close" aria-label="Close">×</button>`}</div>
        <div class="job-words">${esc(words)}</div>
        ${j.running && kind === "video" ? `<div class="job-what-now">${esc(videoWhat(j))}</div>` : ""}
        ${j.running ? bar : ""}
        ${j.running && kind === "video" && j.queue?.length ? `<div class="pv-queue">${videoQueueHtml(j, "data-job-unq", "data-job-clearq")}</div>` : ""}
        <div class="job-acts">
          <button type="button" class="ghost-btn" data-job-act="open">Open</button>
          ${j.running && kind === "video" ? `<button type="button" class="ghost-btn" data-job-act="cancel">Cancel</button>` : ""}
        </div>
      </div>`;
  }

  $("#jobs").addEventListener("click", async (e) => {
    jobsHeld = false;                            // the press is over: the redraws below must happen
    const head = e.target.closest(".job.running")?.querySelector(".job-head");
    if (head && (e.target.closest(".job.folded") || head.contains(e.target))) {
      const kind = e.target.closest("[data-job]").dataset.job;
      if (!jobsOpen.delete(kind)) jobsOpen.add(kind);
      drawJobs();
      return;
    }
    const unq = e.target.closest("[data-job-unq]")?.dataset.jobUnq;
    if (unq || e.target.closest("[data-job-clearq]")) {
      api("api/video/cancel", unq ? { qid: +unq } : { clear: true }).then((j) => { jobs.video = j.job; if (pc?.vid) pc.vid.job = j.job; refreshVideoFoot(); drawJobs(); }).catch(() => {});
      return;
    }
    const btn = e.target.closest("[data-job-act]");
    if (!btn) return;
    const kind = btn.closest("[data-job]").dataset.job, j = jobs[kind];
    const act = btn.dataset.jobAct;
    if (act === "cancel") { api("api/video/cancel", {}).catch(() => {}); return; }
    if (!j.running) putAway.add(j.id);
    if (act === "close") { drawJobs(); return; }
    const t = T[j.key], v = t?.versions.find((x) => x.file === j.file);
    if (!v) { drawJobs(); return; }
    closePost();
    await openPost(t, v);
    if (pc?.v !== v) return;
    if (kind === "video") await openVideo();
    else if (!j.running) { pc.tab = "cards"; renderPost(); }
    watchJobs();
  });

  async function api(url, body) {
    const r = await fetch(url, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : { cache: "no-store" });
    const j = await r.json().catch(() => ({ ok: false, error: `HTTP ${r.status}` }));
    if (!j.ok) throw new Error(j.error || `HTTP ${r.status}`);
    return j;
  }

  function renderSolveList() {
    const list = Object.values(T).filter((t) => !t.crop && finalsOf(t).length && matchesQuery(t))
      .sort((a, b) => (!!b.frame - !!a.frame) || a.name.localeCompare(b.name));
    $("#resultsCount").textContent = `${list.length} target${list.length === 1 ? "" : "s"} with processed images`;
    if (!list.length) {
      $("#view-solve").innerHTML = `<div class="empty-state">No processed images found. Put your finished images in a folder listed under <code>processed_dirs</code> in <code>config/library.yaml</code>.</div>`;
      return;
    }
    $("#view-solve").innerHTML = `<p class="solve-intro">Open a target to explore its picture. Plate-solving it with Siril (10–20 s) finds the
      other galaxies and nebulae in it, to pick the ones worth a card of their own; then come the stars' distances, the HR diagram, 3D,
      the time machine and the asteroids your subs caught. The rest stay hidden: they only appear in the Universe view with
      <em>All plate-solved objects</em> switched on.</p>
      <div class="solve-list">${list.map((t) => {
        const finals = finalsOf(t);
        const pic = (t.frame && finals.find((v) => v.path === t.frame.path)) || finals.at(-1);
        const crops = Object.values(T).filter((c) => c.crop?.parent === t.key);
        const shown = crops.filter(shownCrop);
        const status = t.frame ? `${shown.length} shown · ${crops.length - shown.length} hidden`
          : finals.some((v) => v.solved) ? "Solved · no frame yet" : "Not solved yet";
        return `<button type="button" class="solve-row" data-solve="${esc(t.key)}">
          <img src="${pic.card}" alt="" loading="lazy">
          <span class="sr-text"><span class="sr-name">${esc(t.name)}</span>
            <span class="sr-meta">${esc(t.frame ? `Frame · ${t.frame.file}` : `${finals.length} processed image${finals.length === 1 ? "" : "s"}`)}</span>
            ${shown.length ? `<span class="sr-crops">${shown.map((c) => esc(c.name)).join(" · ")}</span>` : ""}</span>
          <span class="sr-status${t.frame ? " on" : ""}">${status}</span></button>`;
      }).join("")}</div>`;
  }

  let sv = null;      // the open workspace

  /** Plate solving for a target, on `view` (one of its processed images) or else its frame. */
  async function openSolver(key, view) {
    const t = T[key];
    if (!t) return;
    sv = { key, view: view || t.frame?.path || finalsOf(t).at(-1)?.path, st: null, groups: [], states: {}, picked: new Set(),
      dirty: false, busy: "Loading…", msg: "", zoom: { k: 1, x: 0, y: 0 }, faintOpen: false, starsFolded: false };
    $("#solver").hidden = false;
    document.body.style.overflow = "hidden";
    renderSolver();
    await showFrame(sv.view);
    $("#svClose")?.focus();
  }

  function closeSolver() {
    if (!sv || sv.busy && sv.busy !== "Loading…") return;
    if (sv.dirty && !confirm("Close without saving your choices?")) return;
    sv = null;
    $("#solver").hidden = true;
    $("#solver").innerHTML = "";
    if ($("#modal").hidden) document.body.style.overflow = "";
    if (modalTarget) openTarget(modalTarget.key);
  }

  async function showFrame(path) {
    sv.busy = "Loading…";
    renderSolver();
    try {
      const q = new URLSearchParams({ target: sv.key, ...(path ? { frame: path } : {}) });
      takeState(await api(`api/frames?${q}`), path);
    } catch (err) {
      sv.busy = "";
      sv.msg = `Could not load: ${err.message}`;
      renderSolver();
    }
  }

  function takeState(j, path) {
    sv.st = j;
    sv.view = path || j.frame || sv.view;
    sv.groups = j.groups.map((g) => ({ name: g.name, id: g.id, members: [...g.members], state: g.state, size_arcmin: g.size_arcmin }));
    sv.states = Object.fromEntries(j.objects.filter((o) => !o.group && !o.own_target).map((o) => [o.id, o.state]));
    sv.picked = new Set();
    sv.dirty = false;
    sv.busy = "";
    sv.zoom = { k: 1, x: 0, y: 0 };
    const newView = sv.distView !== sv.view;
    if (newView) Object.assign(sv, { dist: null, distOn: false, distShown: 0, distView: sv.view, tm: null, ast: null, vars: null });
    renderSolver();
    if (newView && j.solution) loadDist(true);      // the distances kept from an earlier visit come back by themselves
    if (j.solution && !sv.ast) loadAst();
    if (j.solution && !sv.vars) loadVars();
  }

  const objState = (o) => (o.own_target ? (o.state === "parent" ? "parent" : "own")
    : sv.groups.find((g) => g.members.includes(o.id))?.state ?? sv.states[o.id] ?? o.state);
  const groupOf = (id) => sv.groups.find((g) => g.members.includes(id));
  // a star with a name: more than its card tag says ("mag 4.3 · B6IV · 342 ly")
  const starMeta = (s) => [`mag ${s.mag}`, s.sp, s.distance_ly ? fmtLy(s.distance_ly) : null].filter(Boolean).join(" · ");
  const starTip = (s) => `${s.name} · ${s.kind} · ${starMeta(s)}`;

  // ---------- star distances ----------
  // Every star Siril finds in the solved image, with the distance ESA's Gaia measured for it (library/stardist.py):
  // a layer of dots on the photo, each in the star's own colour as on the HR diagram (or by distance: warm near,
  // blue far), and a table, linked both ways.
  const DIST_STOPS = [[0, [255, 168, 96]], [0.5, [242, 238, 230]], [1, [118, 168, 255]]];
  /** A star's colour by its distance: 100 light-years warm, ~1,800 white, 30,000 blue (log scale). */
  function distColor(ly) {
    const t = Math.min(Math.max((Math.log10(Math.max(ly, 1)) - 2) / 2.5, 0), 1);
    const i = t <= 0.5 ? 0 : 1, [t0, a] = DIST_STOPS[i], [t1, b] = DIST_STOPS[i + 1], f = (t - t0) / (t1 - t0);
    return `rgb(${a.map((v, k) => Math.round(v + (b[k] - v) * f)).join(",")})`;
  }
  /** When a star's light left it, as seen in `year`: a calendar year while that reads well, else years ago. */
  function lightLeft(ly, year) {
    const y = Math.round(year - ly);
    if (ly >= 3000) return `left ${nf0.format(Math.round(ly / 100) * 100)} years ago`;
    return y > 0 ? `left in ${y}` : `left in ${1 - y} BCE`;
  }
  const DIST_PAGE = 100;
  /** `kept`: only take what was worked out before (nothing is asked of Siril or Gaia), and say nothing if there is none. */
  async function loadDist(kept = false) {
    const view = sv.view;
    if (!kept) {
      sv.dist = { loading: true };
      renderSolver();
    }
    try {
      const j = await api(`api/stardist?${new URLSearchParams({ frame: view, ...(kept ? { kept: 1 } : {}) })}`);
      if (!sv || sv.view !== view) return;
      if (j.none) return;
      sv.dist = j;
      sv.distOn = true;
    } catch (err) {
      if (!sv) return;
      sv.dist = { error: err.message };
    }
    renderSolver();
  }
  /** The table's stars in its order, as indexes into the list (nearest first as it comes). */
  function distOrder() {
    const s = sv.dist.stars, idx = s.map((_, i) => i);
    if (sv.distSort === "far") return idx.reverse();
    if (sv.distSort === "bright") return idx.sort((a, b) => s[a][3] - s[b][3]);
    return idx;
  }
  function distHistogram(h) {
    const n = h.counts.length, max = Math.max(...h.counts, 1), W = 300, H = 64, bw = W / n;
    const bars = h.counts.map((c, i) => `<rect x="${i * bw + 0.5}" y="${H - (c / max) * H}" width="${bw - 1}" height="${(c / max) * H}" fill="${distColor(10 ** (h.lo + (i + 0.5) * h.dex))}"><title>${nf0.format(Math.round(10 ** (h.lo + i * h.dex)))}–${nf0.format(Math.round(10 ** (h.lo + (i + 1) * h.dex)))} ly: ${nf0.format(c)} stars</title></rect>`).join("");
    const ticks = [];
    for (let k = Math.ceil(h.lo); k <= h.lo + n * h.dex; k++) {
      const x = ((k - h.lo) / h.dex) * bw;
      ticks.push(`<line x1="${x}" x2="${x}" y1="${H}" y2="${H + 4}"/><text x="${x}" y="${H + 15}">${nf0.format(10 ** k)}</text>`);
    }
    return `<svg class="sv-dist-hist" viewBox="0 -2 ${W} ${H + 20}" role="img" aria-label="How many stars at each distance">${bars}<g class="ax">${ticks.join("")}</g></svg>`;
  }
  function distSecHtml(viewing) {
    const d = sv.dist;
    const head = `<div class="sv-dist-head"><span class="sv-faint-title">Star distances · Gaia</span>`;
    if (!d) return `<div class="sv-dist">${head}</div>
      <p class="sv-dist-note">How far each star in this image is: Siril finds them, ESA's Gaia measured them.</p>
      <button type="button" class="ghost-btn" data-sd="load">Show the stars' distances</button>
      <p class="sv-dist-note">Up to a minute the first time (Siril and Gaia), then instant.</p></div>`;
    if (d.loading) return `<div class="sv-dist">${head}</div><p class="sv-dist-note">Finding the stars and asking Gaia how far they are…</p></div>`;
    if (d.error) return `<div class="sv-dist">${head}</div><p class="sv-warn">${esc(d.error)}</p><button type="button" class="ghost-btn" data-sd="load">Try again</button></div>`;
    if (!d.measured) return `<div class="sv-dist">${head}</div><p class="sv-note">Siril found ${nf0.format(d.found)} stars; Gaia measured none of them.</p></div>`;
    const year = +(viewing?.date || "").slice(0, 4) || new Date().getFullYear();
    const order = distOrder().slice(0, sv.distShown || DIST_PAGE);
    const sortSeg = `<div class="seg" role="group">${[["near", "Nearest"], ["far", "Farthest"], ["bright", "Brightest"]].map(([k, l]) =>
      `<button type="button" data-sd-sort="${k}" class="${(sv.distSort || "near") === k ? "on show" : ""}">${l}</button>`).join("")}</div>`;
    const rows = order.map((i) => { const [, , ly, g] = d.stars[i]; return `<div class="sv-obj sv-drow" data-di="${i}">
        <span class="sv-dot" style="background:${dotColor(d.stars[i])}"></span>
        <div class="sv-obj-text"><span class="sv-obj-name">${nf0.format(ly)} light-years${i === 0 ? " <small>the nearest</small>" : i === d.farthest_i ? " <small>the farthest</small>" : ""}</span>
          <span class="sv-obj-meta">G ${g.toFixed(1)} · its light ${lightLeft(ly, year)}</span></div></div>`; }).join("");
    return `<div class="sv-dist">${head}
        <label class="sv-dist-on"><input type="checkbox" data-sd-on${sv.distOn ? " checked" : ""}> on the photo</label></div>
      ${sv.distOn ? `<div class="sv-dist-colour"><span class="sv-obj-meta">Colour of the dots</span><div class="seg" role="group">${[["star", "The star's own"], ["dist", "Distance"]].map(([k, l]) =>
        `<button type="button" data-sd-colour="${k}" class="${(sv.distColor || "star") === k ? "on show" : ""}" title="${k === "star" ? "Each star's colour from Gaia (BP−RP), as on the HR diagram below" : "Orange near, white about 1,800 light-years, blue far, as on the histogram"}">${l}</button>`).join("")}</div></div>` : ""}
      <p class="sv-dist-sum"><b>${nf0.format(d.measured)}</b> of the ${nf0.format(d.found)} stars Siril found have a distance from Gaia:
        the nearest ${nf0.format(d.nearest)} light-years away, half of them within ${nf0.format(d.median)}, the farthest ${nf0.format(d.farthest)}.
        ${d.depth ? `The faintest Siril found are about magnitude ${nf1.format(d.depth)}, ${nf0.format(d.eye_times)}× fainter than the eye can see on a dark night.` : ""}</p>
      ${d.starless ? `<div class="sv-3d-row"><button type="button" class="ghost-btn" data-sd="3d">Look in 3D</button>
        <span class="sv-dist-note">The photo's own stars at their distances: turn it by hand${d.band === "cluster" ? ", only the cluster's, as picked above the photo" : d.band ? `, only the ${(BAND_LABEL[d.band] || d.band).toLowerCase()} ones, as picked above the photo` : ""}</span></div>` : ""}
      ${distHistogram(d.histogram)}
      ${hrSvg(d)}
      <div class="sv-dist-bar">${sortSeg}</div>
      <div class="sv-dist-rows">${rows}</div>
      ${d.measured > order.length ? `<button type="button" class="link-btn" data-sd="more">${nf0.format(Math.min(DIST_PAGE, d.measured - order.length))} more</button>` : ""}
      <p class="sv-obj-meta sv-dist-credit">${esc(d.credit)}</p></div>`;
  }
  // the HR diagram of the same stars: Gaia's colour BP−RP across, the true brightness up (both corrected for dust
  // where Gaia measured it), as on the card (photonlog/cards/render.py _hr_svg)
  // stronger than an eye would see them, so blue and orange-red stay apart for a colour-blind eye too (as render.py)
  const STAR_RGB = [[-0.4, [64, 112, 255]], [0, [98, 145, 255]], [0.4, [170, 196, 255]], [0.8, [255, 244, 226]],
    [1.2, [255, 204, 128]], [1.8, [255, 156, 64]], [2.6, [255, 108, 40]], [3.6, [238, 66, 34]]];
  function starRgb(c) {
    c = Math.min(Math.max(c, STAR_RGB[0][0]), STAR_RGB.at(-1)[0]);
    const i = Math.max(0, STAR_RGB.findIndex(([x]) => x >= c) - 1), [x0, a] = STAR_RGB[i], [x1, b] = STAR_RGB[i + 1], f = (c - x0) / (x1 - x0);
    return `rgb(${a.map((v, k) => Math.round(v + (b[k] - v) * f)).join(",")})`;
  }
  /** A star's place on the HR diagram, [colour, absolute magnitude], or null without a colour. */
  function hrOf(s) {
    const [, , ly, g, bprp, ag, ebr] = s;
    if (bprp == null || !(ly > 0)) return null;
    const mg = g - 5 * Math.log10(ly / 3.26156) + 5, dusty = ag != null && ebr != null;
    return [dusty ? bprp - ebr : bprp, dusty ? mg - ag : mg];
  }
  const HR = { x: [-0.5, 3.5], y: [-5.5, 14], w: 300, h: 300, l: 30, b: 22 };
  const hrX = (c) => HR.l + ((Math.min(Math.max(c, HR.x[0]), HR.x[1]) - HR.x[0]) / (HR.x[1] - HR.x[0])) * (HR.w - HR.l - 4);
  const hrY = (m) => 4 + ((Math.min(Math.max(m, HR.y[0]), HR.y[1]) - HR.y[0]) / (HR.y[1] - HR.y[0])) * (HR.h - HR.b - 4);
  // one colour's stars alone on the photo: the starless copy with only their light (library/starlight.py), the
  // others dimmed on the HR diagram; only a way of looking, nothing is kept
  const BAND_LABEL = { blue: "Blue", white: "White", yellow: "Yellow", orange: "Orange", red: "Red" };
  const BAND_TIP = { blue: "About 15,000 K and hotter", white: "About 8,000 K", yellow: "About 6,000 K, like the Sun", orange: "About 4,500 K", red: "About 3,500 K and cooler" };
  /** Whether star i is in the colour picked (every star when none is; a star without a colour is in none), or in
   *  the cluster when that is picked. */
  function inBand(s, i) {
    if (sv.dist?.band === "cluster") return !!sv.dist.cluster?.members.has(i);
    const b = sv.dist?.band && sv.dist.bands?.[sv.dist.band];
    if (!b) return true;
    const p = hrOf(s);
    return !!p && p[0] >= b[0] && p[0] < b[1];
  }
  /** The stars' layers (the distance dots, the colour row, one colour's photo) belong to the Stars and Time machine
   *  tabs; Objects and Asteroids show the photo as it is. */
  const starPanel = () => ["stars", "time"].includes(sv?.panel);
  function bandRow() {
    const d = sv?.dist;
    if (!d?.stars?.length || !d.starless || !starPanel()) return "";
    const cur = d.band || "";
    const btns = [["", "All"], ...Object.keys(d.bands).map((k) => [k, BAND_LABEL[k] || k])].map(([k, l]) =>
      `<button type="button" data-sd-band="${k}" class="${cur === k ? "on show" : ""}" title="${k ? `Only the ${l.toLowerCase()} stars (${BAND_TIP[k] || ""}); the others taken out, the starless copy where they were` : "Every star, the photo as it is"}">${k ? `<i class="sv-band-dot" style="background:${starRgb((d.bands[k][0] + d.bands[k][1]) / 2)}"></i>` : ""}${l}</button>`).join("")
      + (d.cluster ? `<button type="button" data-sd-band="cluster" class="${cur === "cluster" ? "on show" : ""}" title="Only the stars of ${esc(d.cluster.name)}, as the time machine found them (they travel together); the others taken out, the starless copy where they were. The HR diagram then says what kinds of star it holds"><i class="sv-band-dot" style="background:${TM_MEMBER}"></i>Cluster</button>` : "");
    const note = d.bandBusy ? "Taking the other stars out…" : d.bandErr ? d.bandErr
      : d.band === "cluster" && d.bandCount != null ? `${d.cluster.name}: ${nf0.format(d.bandCount)} of its stars`
      : d.band && d.bandCount != null ? `${nf0.format(d.bandCount)} ${BAND_LABEL[d.band].toLowerCase()} stars` : "";
    return `<div class="sv-colour"><div class="seg" role="group">${btns}</div>${note ? `<span class="sv-colour-note">${esc(note)}</span>` : ""}</div>`;
  }
  async function setBand(band) {
    const d = sv.dist;
    Object.assign(d, { band: band || null, bandUrl: null, bandCount: null, bandErr: "", bandBusy: !!band });
    renderSolver();
    if (!band) return;
    try {
      const j = await api(`api/starcolour?${new URLSearchParams({ frame: sv.view, band })}`);
      if (sv?.dist !== d || d.band !== band) return;
      Object.assign(d, { bandUrl: j.url, bandCount: j.count });
    } catch (err) {
      if (sv?.dist !== d || d.band !== band) return;
      Object.assign(d, { band: null, bandErr: err.message });
    }
    d.bandBusy = false;
    renderSolver();
  }
  function hrSvg(d) {
    const pts = d.stars.map((s, i) => [i, hrOf(s)]).filter(([, p]) => p);
    if (pts.length < 50) return "";
    const dot = ([i, [c, m]], off) => `<circle data-di="${i}"${off ? ` class="off"` : ""} cx="${hrX(c).toFixed(1)}" cy="${hrY(m).toFixed(1)}" r="1.4" fill="${starRgb(c)}"/>`;
    // the stars not picked first, so the picked ones lie on top of them
    const on = pts.filter(([i]) => inBand(d.stars[i], i)), off = pts.filter(([i]) => !inBand(d.stars[i], i));
    const dots = off.map((p) => dot(p, true)).join("") + on.map((p) => dot(p, false)).join("");
    const picking = off.length ? " picking" : "";
    const ticks = [[1e4, "10⁴"], [1e2, "10²"], [1, "☉"], [1e-2, "10⁻²"]].map(([L, t]) => { const y = hrY(4.67 - 2.5 * Math.log10(L)); return `<text x="${HR.l - 4}" y="${y + 3}" text-anchor="end">${t}</text>`; }).join("");
    return `<div class="sv-hr-head"><span class="sv-faint-title">What kind of stars · HR diagram</span>
        <span class="sv-obj-meta">colour across (hot → cool), true brightness up (the Sun ☉ = 1)</span></div>
      <svg class="sv-hr" viewBox="0 0 ${HR.w} ${HR.h}"><rect x="${HR.l}" y="4" width="${HR.w - HR.l - 4}" height="${HR.h - HR.b - 4}" class="fr"/>
        <g class="dots${picking}">${dots}</g><circle class="sun" cx="${hrX(0.82)}" cy="${hrY(4.67)}" r="4"/>
        <circle id="svHrHi" class="hi" cx="-99" cy="-99" r="6"/>
        <g class="ax">${ticks}<text x="${HR.l}" y="${HR.h - 6}">hot</text><text x="${HR.w - 4}" y="${HR.h - 6}" text-anchor="end">cool</text></g></svg>`;
  }

  /** A star's dot colour on the photo: its own (Gaia's BP−RP, as on the HR diagram; grey without one), or by distance. */
  function dotColor(s) {
    if (sv.distColor === "dist") return distColor(s[2]);
    const p = hrOf(s);
    return p ? starRgb(p[0]) : "rgb(150,150,150)";
  }
  /** The stars as dots on the photo, in their own colour (or by distance); the nearest and the farthest tagged. */
  function distLayer(W, H, minR) {
    const d = sv.dist;
    if (sv.tm?.data) return { svg: `<circle id="svDistHi" class="sv-dist-hi" cx="-999" cy="-999" r="${minR * 1.6}"/>`, labels: "" };
    if (!sv.distOn || !d?.stars?.length || !starPanel()) return { svg: "", labels: "" };
    // each dot a tiny circle drawn by its stroke, so it keeps the same few screen pixels at any zoom
    const r = minR * 0.5;
    const dots = d.stars.map((s, i) => (inBand(s, i) ? `<circle data-di="${i}" cx="${s[0]}" cy="${s[1]}" r="0.6" stroke="${dotColor(s)}"><title>${nf0.format(s[2])} light-years</title></circle>` : "")).join("");
    const tag = (i, what) => { const [x, y, ly] = d.stars[i]; return `<span class="sv-label sv-dist-tag" style="left:${((x + r * 3) / W) * 100}%;top:${((y - r * 3) / H) * 100}%;color:${dotColor(d.stars[i])}">${what} · ${nf0.format(ly)} ly</span>`; };
    return { svg: `<g class="sv-dist-dots">${dots}</g><circle id="svDistHi" class="sv-dist-hi" cx="-999" cy="-999" r="${minR * 1.6}"/>`,
             labels: tag(0, "Nearest") + tag(d.farthest_i, "Farthest") };
  }

  // ---------- the time machine ----------
  // How the same stars move across the sky (library/motion.py): Gaia's proper motions, each star a straight step a
  // year in the photo's own pixels. A slider runs the years back and forth over the starless copy; the stars of the
  // cluster SIMBAD knows here (its members found among them) light up and travel together, on the photo and on the
  // diagram of motions. Only a way of looking: nothing is kept.
  const TM_PLAY_S = 7;                           // s for ▶ to run from now to the slider's end
  const TM_MEMBER = "rgb(255, 206, 110)";
  const TM_FIELD = "rgb(170, 190, 230)";
  const TM_TAIL = 0.25;
  async function loadTm() {
    const view = sv.view;
    sv.tm = { loading: true, years: 0, follow: "sky", trails: true };
    renderSolver();
    try {
      const j = await api(`api/motion?${new URLSearchParams({ frame: view })}`);
      if (!sv || sv.view !== view || !sv.tm) return;
      Object.assign(sv.tm, { data: j, loading: false, member: new Set(j.cluster?.members || []) });
      // kept for the colour row's Cluster once the time machine is closed
      if (sv.dist && j.cluster?.members?.length) sv.dist.cluster = { name: j.cluster.label || j.cluster.name, members: new Set(j.cluster.members) };
    } catch (err) {
      if (!sv?.tm) return;
      sv.tm = { error: err.message };
    }
    renderSolver();
  }
  function tmClose() { tmStop(); sv.tm = null; renderSolver(); }
  /** The slider's reach: twice the span the image's motions call for, either way. */
  const tmMax = () => 2 * (sv.tm?.data?.span || 50000);
  function tmWhen(y) {
    y = Math.round(y);
    if (!y) return "Today";
    return y > 0 ? `In ${nf0.format(y)} years` : `${nf0.format(-y)} years ago`;
  }
  /** A star's place after `years` (photo px of the solve), the view travelling with the cluster if asked (where it
   *  is today when Gaia has no motion for it). */
  function tmPos(i, years = sv.tm.years) {
    const s = sv.dist.stars[i], m = sv.tm.data.px[i];
    if (!m) return [s[0], s[1]];
    const c = sv.tm.follow === "cluster" && sv.tm.data.cluster ? sv.tm.data.cluster.px : [0, 0];
    return [s[0] + (m[0] - c[0]) * years, s[1] + (m[1] - c[1]) * years];
  }
  function tmDraw() {
    const cv = $("#svTmCanvas"), tm = sv?.tm;
    if (!cv || !tm?.data || !sv.dist?.stars) return;
    const g = cv.getContext("2d"), W = cv.width, H = cv.height, r = Math.max(W, H) / 520;
    const stars = sv.dist.stars, y = tm.years;
    g.clearRect(0, 0, W, H);
    const field = [], members = [];
    stars.forEach((s, i) => (tm.member.has(i) ? members : field).push(i));
    if (tm.trails && y) {                        // a short tail behind each star: the last TM_TAIL of its way
      g.lineWidth = r * 0.6;
      for (const [list, colour, a] of [[field, TM_FIELD, 0.3], [members, TM_MEMBER, 0.45]]) {
        g.strokeStyle = colour;
        g.globalAlpha = a;
        g.beginPath();
        for (const i of list) {
          if (!tm.data.px[i]) continue;
          const [x0, y0] = tmPos(i, y * (1 - TM_TAIL)), [x1, y1] = tmPos(i);
          g.moveTo(x0, y0);
          g.lineTo(x1, y1);
        }
        g.stroke();
      }
    }
    // with a cluster its stars in gold and the others a cool grey, so they stand apart; else each in its own colour
    const own = !tm.member.size;
    for (const [list, a, big] of [[field, own ? 0.85 : 0.5, own ? 1 : 0.85], [members, 1, 1.8]]) {
      g.globalAlpha = a;
      for (const i of list) {
        const [x, yy] = tmPos(i);
        if (x < -10 || yy < -10 || x > W + 10 || yy > H + 10) continue;
        g.fillStyle = big > 1 ? TM_MEMBER : own ? dotColor(stars[i]) : TM_FIELD;
        g.beginPath();
        g.arc(x, yy, r * big, 0, 2 * Math.PI);
        g.fill();
      }
    }
    g.globalAlpha = 1;
    const when = $("#svTmWhen");
    if (when) when.textContent = tmWhen(y);
    const slider = $("#svTmYears");
    if (slider && document.activeElement !== slider) slider.value = Math.round(y);
    if (svDistLit != null) { const hi = $("#svDistHi"), [x, yy] = tmPos(+svDistLit); hi?.setAttribute("cx", x); hi?.setAttribute("cy", yy); }
  }
  let tmRaf = 0;
  function tmStop() {
    cancelAnimationFrame(tmRaf);
    tmRaf = 0;
    const b = $("#svTmPlay");
    if (b) b.textContent = "▶ Play";
  }
  /** ▶: on from where the slider is to its end (from today again when it is there already). */
  function tmPlay() {
    if (tmRaf) { tmStop(); return; }
    const max = tmMax();
    if (sv.tm.years >= max) sv.tm.years = 0;
    let last = performance.now();
    const step = (now) => {
      if (!sv?.tm?.data || !$("#svTmCanvas")) { tmRaf = 0; return; }
      sv.tm.years = Math.min(max, sv.tm.years + (max / TM_PLAY_S) * ((now - last) / 1000));
      last = now;
      tmDraw();
      if (sv.tm.years >= max) { tmStop(); return; }
      tmRaf = requestAnimationFrame(step);
    };
    tmRaf = requestAnimationFrame(step);
    $("#svTmPlay").textContent = "❚❚ Pause";
  }
  /** Under the photo while the time machine is on: ▶, the years' slider, and which way the view travels. */
  function tmStageRow() {
    const tm = sv.tm, max = tmMax(), cl = tm.data.cluster;
    return `<div class="sv-colour sv-tm-row">
      <button type="button" class="ghost-btn" id="svTmPlay" data-tm="play">${tmRaf ? "❚❚ Pause" : "▶ Play"}</button>
      <input type="range" id="svTmYears" class="sv-tm-slider" min="${-max}" max="${max}" step="${max / 200}" value="${Math.round(tm.years)}" aria-label="Years from today">
      <span class="sv-tm-when" id="svTmWhen">${tmWhen(tm.years)}</span>
      <button type="button" class="link-btn" data-tm="today">Today</button>
      ${cl ? `<div class="seg" role="group">${[["sky", "Sky fixed"], ["cluster", `With ${esc(cl.label || cl.name)}`]].map(([k, l]) =>
        `<button type="button" data-tm-follow="${k}" class="${tm.follow === k ? "on show" : ""}" title="${k === "sky" ? "The view stays put: the cluster drifts across it" : "The view travels with the cluster: the other stars slide past behind it"}">${l}</button>`).join("")}</div>` : ""}
      <label class="sv-dist-on"><input type="checkbox" data-tm-trails${tm.trails ? " checked" : ""}> trails</label></div>`;
  }
  /** The diagram of motions: each star by how fast it moves east (across) and north (up), the cluster's a tight clump. */
  function tmSecHtml() {
    const tm = sv.tm;
    const head = `<div class="sv-dist-head"><span class="sv-faint-title">Time machine · Gaia</span>
      ${tm?.data ? `<button type="button" class="link-btn" data-tm="close">Close</button>` : ""}</div>`;
    if (!tm) return `<div class="sv-dist">${head}
      <p class="sv-dist-note">Gaia also measured how each of these stars moves across the sky. Run the years forward or back and see who travels together.</p>
      <button type="button" class="ghost-btn" data-tm="open">Open the time machine</button></div>`;
    if (tm.loading) return `<div class="sv-dist">${head}<p class="sv-dist-note">Working out how the stars move, and asking SIMBAD for the clusters here…</p></div>`;
    if (tm.error) return `<div class="sv-dist">${head}<p class="sv-warn">${esc(tm.error)}</p><button type="button" class="ghost-btn" data-tm="open">Try again</button></div>`;
    const d = tm.data, cl = d.cluster, f = d.fastest;
    const span = `${nf0.format(d.span)} years`;
    const clLine = cl ? `<b>${nf0.format(cl.members.length)}</b> of these stars travel together: <b>${esc(cl.label || cl.name)}</b>, ${nf0.format(cl.ly)} light-years away, the gold ones on the photo.`
      : `No star cluster here travels as a group: each star goes its own way, the near ones fastest.`;
    const fast = f ? `The fastest, ${nf0.format(sv.dist.stars[f.i][2])} light-years away, would cross the whole photo in ${nf0.format(f.cross_years)} years.` : "";
    return `<div class="sv-dist">${head}
      <p class="sv-dist-sum">${clLine} ${fast}</p>
      <p class="sv-dist-note">Straight lines, as Gaia measures them today, for ${nf0.format(d.measured)} stars. The nebula and the galaxies stay put: Gaia can't follow their gas or their own stars.</p>
      <p class="sv-obj-meta sv-dist-credit">Motions ESA/Gaia/DPAC${cl ? " · the cluster from SIMBAD" : ""}</p></div>`;
  }


  // ---------- asteroids ----------
  // The known asteroids and comets that crossed the field on the image's nights (library/asteroids.py): IMCCE's
  // SkyBoT says where each one was, the subs are checked for it. The stack keeps what stands still, so in the photo a
  // body is at most a faint streak: the layer draws the way each one went while the subs were taken, and the list
  // says what it is.
  const AST_KIND = { MB: "main-belt asteroid", NEA: "near-Earth asteroid", "Mars-Crosser": "Mars-crosser",
    Hungaria: "Hungaria asteroid", Trojan: "Jupiter Trojan", Centaur: "centaur", KBO: "Kuiper-belt object", Comet: "comet" };
  const AST_SEEN = { yes: "Seen in your subs", faint: "Faint in your subs", no: "Not visible in your subs", null: "Too few subs to tell" };
  const AU_MKM = 149.5978707;
  let astTimer = 0;
  async function loadAst(quiet = false) {
    const view = sv.view;
    clearTimeout(astTimer);
    if (!quiet) { sv.ast = { loading: true }; renderSolver(); }
    try {
      const j = await api(`api/asteroids?${new URLSearchParams({ frame: view })}`);
      if (!sv || sv.view !== view) return;
      sv.ast = { ...j, on: sv.ast?.on ?? true };
      if (j.job.running) astTimer = setTimeout(() => sv && sv.view === view && loadAst(true), 1500);
    } catch (err) {
      if (!sv || sv.view !== view) return;
      sv.ast = { error: err.message };
    }
    renderSolver();
  }
  async function startAst() {
    try {
      await api("api/asteroids", { frame: sv.view });
    } catch (err) {
      sv.ast = { ...sv.ast, startError: err.message };
      renderSolver();
      return;
    }
    loadAst(true);
  }
  const astName = (o) => (o.number ? `(${o.number}) ${o.name}` : o.name);
  const astKm = (au) => { const m = au * AU_MKM; return m >= 1 ? `${nf0.format(m)} million km` : `${nf0.format(m * 1e6)} km`; };
  const astTime = (iso) => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  function astMeta(o) {
    const size = o.diameter_km ? `${o.diameter_estimated ? "about " : ""}${o.diameter_km >= 10 ? nf0.format(o.diameter_km) : nf1.format(o.diameter_km)} km across` : null;
    return [AST_KIND[o.kind] || "asteroid", size, `${astKm(o.dg_au)} away`, `mag ${(o.seen === "yes" || o.seen === "faint") && o.mag_measured != null ? o.mag_measured : o.mag}`].filter(Boolean).join(" · ");
  }
  function astTip(o) {
    return [`${astName(o)}: ${AST_SEEN[o.seen]}${o.snr != null ? ` (signal ${nf1.format(o.snr)}× the noise)` : ""}`,
      `the night of ${fmtDay(o.night)}, ${astTime(o.start)}–${astTime(o.end)}: it moved ${nf0.format(o.rate_arcsec_h)}″ an hour`,
      `IMCCE predicted magnitude ${o.mag}${o.mag_measured != null ? `, your subs measured ${o.mag_measured}` : ""}`,
      `its light took ${nf0.format((o.dg_au * 499) / 60)} minutes to reach you; ${nf1.format(o.dh_au)} AU from the Sun`,
      o.family ? `of the ${o.family} family` : null, o.diameter_estimated ? "size guessed from its brightness" : null].filter(Boolean).join("\n");
  }
  function astSecHtml() {
    const a = sv.ast;
    const head = (on) => `<div class="sv-dist-head"><span class="sv-faint-title">Asteroids · IMCCE</span>${on ? `<label class="sv-dist-on"><input type="checkbox" data-ast-on${a.on ? " checked" : ""}> on the photo</label>` : ""}</div>`;
    if (!a || a.loading) return `<div class="sv-dist">${head(false)}<p class="sv-dist-note">Loading…</p></div>`;
    if (a.error) return `<div class="sv-dist">${head(false)}<p class="sv-warn">${esc(a.error)}</p><button type="button" class="ghost-btn" data-ast="reload">Try again</button></div>`;
    const done = a.nights.filter((n) => n.done), todo = a.nights.filter((n) => !n.done);
    const job = a.job;
    const nightsWord = (n) => `${n} night${n === 1 ? "" : "s"}`;
    let status = "";
    if (job.running) {
      const k = (job.nights || []).length;
      const where = k > 1 ? `night ${job.index + 1} of ${k} (${fmtDay(job.night)})` : fmtDay(job.night);
      status = `<p class="sv-dist-note sv-ast-busy">Looking on ${where}: ${job.total ? `checking the subs, ${nf0.format(job.done)} of ${nf0.format(job.total)}` : "asking IMCCE what was there…"}</p>
        <div class="job-bar"><i style="width:${(((job.index + (job.total ? job.done / job.total : 0)) / Math.max(k, 1)) * 100).toFixed(1)}%"></i></div>`;
    } else if (todo.length) {
      status = `<button type="button" class="ghost-btn" data-ast="start"${job.busy ? " disabled" : ""}>${done.length ? `Look on the other ${nightsWord(todo.length)}` : "Look for asteroids"}</button>
        <p class="sv-dist-note">${job.busy ? "Already looking in another target's subs: this one waits for it." : `About 2 minutes a night (${nightsWord(todo.length)} ${done.length ? "left" : "in this image"}), then instant.`}</p>`;
    }
    const errs = a.nights.filter((n) => n.error).map((n) => `<p class="sv-warn">${fmtDay(n.night)}: ${esc(n.error)}</p>`).join("")
      + (a.startError ? `<p class="sv-warn">${esc(a.startError)}</p>` : "");
    if (!done.length) return `<div class="sv-dist">${head(false)}
      <p class="sv-dist-note">The known asteroids and comets that crossed this field while you took the subs: IMCCE says where each one was, then your subs are checked for it.</p>
      ${status}${errs}</div>`;
    const known = done.reduce((s, n) => s + n.known, 0);
    const objs = a.objects;
    const seen = objs.filter((o) => o.seen === "yes" || o.seen === "faint");
    const sum = `On ${done.length === 1 ? fmtDay(done[0].night) : `these ${nightsWord(done.length)}`} IMCCE knows <b>${nf0.format(known)}</b> bodies in this field;
      ${objs.length ? `<b>${objs.length}</b> ${objs.length === 1 ? "was" : "were"} bright enough for your telescope (magnitude ${a.limit} or brighter)${seen.length ? `, and your subs show <b>${seen.length === objs.length ? (objs.length === 1 ? "it" : "all of them") : seen.length}</b>` : objs.length === 1 ? ", but it isn't clear in your subs" : ", none of them clear in your subs"}.`
        : `none brighter than magnitude ${a.limit}, too faint for your telescope.`}`;
    const rows = objs.map((o, i) => `<div class="sv-obj sv-arow ${o.seen || "no"}" data-ai="${i}" title="${esc(astTip(o))}">
        <span class="sv-dot sv-ast-dot ${o.seen || "no"}"></span>
        <div class="sv-obj-text"><span class="sv-obj-name">${esc(astName(o))} <small>${esc(AST_SEEN[o.seen])}</small></span>
          <span class="sv-obj-meta">${esc(astMeta(o))}</span>
          <span class="sv-obj-meta">night of ${fmtDay(o.night)}, ${astTime(o.start)}–${astTime(o.end)} · ${nf0.format(o.rate_arcsec_h)}″ an hour</span></div></div>`).join("");
    return `<div class="sv-dist">${head(objs.length > 0)}
      <p class="sv-dist-sum">${sum}</p>
      ${objs.length ? `<p class="sv-dist-note">The stack keeps what stands still, so in the photo a moving body is at most a faint streak: the line is the way each one went while you took the subs (untick <i>on the photo</i> to look for its streak underneath).</p>` : ""}
      ${rows ? `<div class="sv-dist-rows sv-ast-rows">${rows}</div>` : ""}
      ${objs.length ? `<a class="ghost-btn" href="solar.html#${encodeURIComponent((seen[0] || objs[0]).number || (seen[0] || objs[0]).name.replace(/ /g, "_"))}" title="Their orbits among the planets, and the night each one crossed your field">See ${objs.length === 1 ? "its orbit" : "their orbits"} in the Solar System</a>` : ""}
      ${status}${errs}
      <p class="sv-obj-meta sv-dist-credit">Positions and sizes IMCCE SkyBoT / SsODNet · stars ESA/Gaia/DPAC</p></div>`;
  }
  /** Each body's way on the photo: a line from its first sub to its last, a ring where it was at the end, its name. */
  function astLayer(W, H, minR) {
    const a = sv.ast;
    if (sv.tm?.data || !a?.on || !a.objects?.length) return { svg: "", labels: "" };
    const lines = a.objects.map((o, i) => {
      const t = o.track, [x1, y1] = t.at(-1), [x0, y0] = t[0];
      return `<g class="sv-ast ${o.seen || "no"}" data-ai="${i}"><title>${esc(astTip(o))}</title>
        <polyline points="${t.map((p) => p.join(",")).join(" ")}"/>
        <circle class="from" cx="${x0}" cy="${y0}" r="0.6"/><circle class="at" cx="${x1}" cy="${y1}" r="${minR * 1.4}"/></g>`;
    }).join("");
    const twice = (o) => a.objects.filter((p) => p.name === o.name).length > 1;     // the same one on two nights: which
    const labels = a.objects.map((o) => { const [x, y] = o.track.at(-1); return `<span class="sv-label sv-ast-tag ${o.seen || "no"}" style="left:${((x + minR * 1.2) / W) * 100}%;top:${((y - minR * 1.2) / H) * 100}%">${esc(astName(o))}${twice(o) ? ` · ${fmtDay(o.night)}` : ""}</span>`; }).join("");
    return { svg: lines, labels };
  }
  function litAst(i) {
    $$("#solver [data-ai]").forEach((el) => el.classList.toggle("hl", i != null && el.dataset.ai === String(i)));
  }

  // --- the Variables tab: the stars the subs saw change (photonlog/library/lightcurves.py) ----------------------
  const nf2 = new Intl.NumberFormat(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  let varTimer = 0;
  async function loadVars(quiet = false) {
    const view = sv.view;
    clearTimeout(varTimer);
    if (!quiet) { sv.vars = { loading: true }; renderSolver(); }
    try {
      const j = await api(`api/lightcurves?${new URLSearchParams({ frame: view })}`);
      if (!sv || sv.view !== view) return;
      sv.vars = { ...j, sel: sv.vars?.sel ?? null };
      if (j.job.running) varTimer = setTimeout(() => sv && sv.view === view && loadVars(true), 2000);
    } catch (err) {
      if (!sv || sv.view !== view) return;
      sv.vars = { error: err.message };
    }
    renderSolver();
  }
  async function startVars() {
    try {
      await api("api/lightcurves", { frame: sv.view });
    } catch (err) {
      sv.vars = { ...sv.vars, startError: err.message };
      renderSolver();
      return;
    }
    loadVars(true);
  }
  /** What a star is, in words, from the AAVSO index's type ("EW/KW", "RRC", "BY+UV", "SRB" …). */
  const VAR_KINDS = [[/^(EW|EA|EB|E$|E\/|E\|)/, "eclipsing binary"], [/^ELL/, "egg-shaped binary"], [/^RR/, "RR Lyrae, pulsating"],
    [/^(DSCT|GDOR|SXPHE|ROAP)/i, "pulsating star"], [/^(M|MIRA)$/, "Mira, a pulsing red giant"], [/^(SR|L|LB|LC|LPV)/, "red giant, slowly changing"],
    [/^(ROT|BY|RS)/, "spotted star, turning"], [/^UV/, "flare star"], [/^(YSO|INS)/, "young star"], [/^ACV/, "magnetic star"], [/^(CEP|DCEP)/, "Cepheid"]];
  function varKind(s) {
    if (!s.name) return s.gaia ? "flagged by Gaia" : "not in any catalogue";
    const t = (s.type || "").replace(/:$/, "");
    return (VAR_KINDS.find(([re]) => re.test(t)) || [null, t ? `type ${t}` : "variable star"])[1];
  }
  const varName = (s) => s.name || (s.gaia ? "Gaia variable" : "Unlisted star");
  const varQ = (s) => !s.name && !s.gaia;
  function varPeriod(p) {
    if (!p) return null;
    return p < 1 ? `repeats every ${nf1.format(p * 24)} h` : p < 100 ? `repeats every ${nf1.format(p)} days` : `repeats in about ${nf0.format(p)} days`;
  }
  function varMeta(s) {
    return [s.between && s.nights.length > 1 ? `changed ${nf2.format(s.amp)} mag between nights` : `changed ${nf2.format(s.amp)} mag`,
      `mag ${nf1.format(s.g)}`, varPeriod(s.period)].filter(Boolean).join(" · ");
  }
  function varTip(s) {
    return [`${varName(s)}: ${varKind(s)}`,
      s.amp_listed != null ? `the AAVSO index says it changes by up to ${nf2.format(s.amp_listed)} mag` : null,
      `in your subs it changed ${nf2.format(s.amp)} mag, ${nf1.format(s.index)}× more than steady stars as bright`,
      s.name ? null : s.gaia ? "Gaia's own measurements found it varying; the AAVSO index doesn't list it"
        : "No catalogue lists it: worth a look on another night"].filter(Boolean).join("\n");
  }
  /** One star's nights side by side, brighter up: a line (or dots) per night, each night in its own slot. */
  function varCurve(s, w, h, pad, dots) {
    const all = s.nights.flatMap((n) => n.mag);
    let lo = Math.min(...all), hi = Math.max(...all);
    const span = Math.max(hi - lo, 0.06), mid = (hi + lo) / 2;
    lo = mid - span * 0.6; hi = mid + span * 0.6;
    const k = s.nights.length, gap = k > 1 ? w * 0.04 : 0, slot = (w - gap * (k - 1)) / k;
    const y = (m) => pad + ((m - lo) / (hi - lo)) * (h - 2 * pad);
    const svg = s.nights.map((n, j) => {
      const x0 = j * (slot + gap), t0 = n.t[0], t1 = Math.max(n.t.at(-1), t0 + 1 / 48);
      const pts = n.t.map((t, i) => [x0 + 2 + ((t - t0) / (t1 - t0)) * (slot - 4), y(n.mag[i])]);
      const d = dots ? pts.map(([a, b]) => `M${a.toFixed(1)} ${b.toFixed(1)}h0`).join("")
        : `M${pts.map(([a, b]) => `${a.toFixed(1)} ${b.toFixed(1)}`).join("L")}`;
      const sep = j ? `<line class="sep" x1="${(x0 - gap / 2).toFixed(1)}" y1="0" x2="${(x0 - gap / 2).toFixed(1)}" y2="${h}"/>` : "";
      return `${sep}<path d="${d}"/>`;
    }).join("");
    return { svg, lo, hi };
  }
  const varSpark = (s) => `<svg class="sv-spark" viewBox="0 0 84 26" preserveAspectRatio="none" aria-hidden="true">${varCurve(s, 84, 26, 3, false).svg}</svg>`;
  function varBig(s) {
    const c = varCurve(s, 300, 110, 8, true);
    const peer = Math.max(...s.nights.map((n) => n.peer || 0));
    const barH = Math.min(((2 * peer) / (c.hi - c.lo)) * 94, 98);
    const nights = s.nights.map((n) => `<span>${fmtDay(n.night)} · ${nf1.format((n.t.at(-1) - n.t[0]) * 24)} h</span>`).join("");
    return `<div class="sv-vcurve">
        <div class="sv-vcurve-plot">
          <div class="sv-vcurve-axis"><span>${nf2.format(c.lo)}</span><span>${nf2.format(c.hi)}</span></div>
          <svg viewBox="0 0 300 110" preserveAspectRatio="none" aria-label="Light curve of ${esc(varName(s))}">${c.svg}
            <line class="peer" x1="297" y1="6" x2="297" y2="${(6 + barH).toFixed(1)}"/></svg>
        </div>
        <div class="sv-vcurve-nights">${nights}</div>
        <p class="sv-dist-note">Brighter is up, in magnitudes. Each dot is ${sv.vars.bin_min} minutes of subs; the grey bar is how much a steady star as bright wanders.</p>
      </div>`;
  }
  function varSecHtml() {
    const v = sv.vars;
    const head = `<div class="sv-dist-head"><span class="sv-faint-title">Variable stars · AAVSO, Gaia</span></div>`;
    if (!v || v.loading) return `<div class="sv-dist">${head}<p class="sv-dist-note">Loading…</p></div>`;
    if (v.error) return `<div class="sv-dist">${head}<p class="sv-warn">${esc(v.error)}</p><button type="button" class="ghost-btn" data-var="reload">Try again</button></div>`;
    const done = v.nights.filter((n) => n.done), todo = v.nights.filter((n) => !n.done), job = v.job;
    const nightsWord = (n) => `${n} night${n === 1 ? "" : "s"}`;
    let status = "";
    if (job.running) {
      const k = (job.nights || []).length;
      const frac = job.reading ? 1 : (job.index + (job.total ? job.done / job.total : 0)) / Math.max(k, 1);
      status = `<p class="sv-dist-note sv-ast-busy">${job.reading ? "Reading the curves…"
          : `Measuring ${k > 1 ? `night ${job.index + 1} of ${k} (${fmtDay(job.night)})` : fmtDay(job.night)}: ${job.total ? `sub ${nf0.format(job.done)} of ${nf0.format(job.total)}` : "getting the stars ready…"}`}</p>
        <div class="job-bar"><i style="width:${(frac * 100).toFixed(1)}%"></i></div>`;
    } else if (todo.length) {
      status = `<button type="button" class="ghost-btn" data-var="start"${job.busy ? " disabled" : ""}>${done.length ? `Measure the other ${nightsWord(todo.length)}` : "Look for variable stars"}</button>
        <p class="sv-dist-note">${job.busy ? "Already measuring another target's subs: this one waits for it." : `About 3 minutes a night (${nightsWord(todo.length)} ${done.length ? "left" : "with subs on disk"}), then instant.`}</p>`;
    }
    const errs = v.nights.filter((n) => n.error).map((n) => `<p class="sv-warn">${fmtDay(n.night)}: ${esc(n.error)}</p>`).join("")
      + (v.startError ? `<p class="sv-warn">${esc(v.startError)}</p>` : "")
      + (v.known_error ? `<p class="sv-warn">${esc(v.known_error)}</p>` : "");
    if (!done.length) return `<div class="sv-dist">${head}
      <p class="sv-dist-note">Every star in the field, measured in every sub: the ones that got brighter or fainter while you took them, and the known variable stars among them.</p>
      ${v.nights.length ? status : `<p class="sv-dist-note">The subs of this target are no longer on disk.</p>`}${errs}</div>`;
    const unlisted = v.stars.filter(varQ).length;
    const sum = `${v.known_in_field != null ? `Of <b>${nf0.format(v.known_in_field)}</b> known variable stars in this field, your subs` : "Your subs"}
      show <b>${v.known_seen}</b> changing${unlisted ? `, and <b>${unlisted}</b> star${unlisted === 1 ? "" : "s"} no catalogue lists` : ""}
      (${nightsWord(done.length)}, ${nf0.format(v.measured)} stars measured).`;
    const rows = v.stars.map((s, i) => {
      const on = v.sel === i;
      return `<div class="sv-obj sv-vrow${on ? " on" : ""}${varQ(s) ? " q" : ""}" data-vi="${i}" title="${esc(varTip(s))}">
          <span class="sv-dot sv-var-dot${varQ(s) ? " q" : ""}"></span>
          <div class="sv-obj-text"><span class="sv-obj-name">${esc(varName(s))} <small>${esc(varKind(s))}</small></span>
            <span class="sv-obj-meta">${esc(varMeta(s))}</span></div>
          ${varSpark(s)}</div>${on ? varBig(s) : ""}`;
    }).join("");
    return `<div class="sv-dist">${head}
      <p class="sv-dist-sum">${sum}</p>
      ${rows ? `<div class="sv-dist-rows sv-var-rows">${rows}</div>
        <p class="sv-dist-note">Click a star for its curve.${unlisted ? " A star no catalogue lists is a candidate, not a discovery: look at it again on another night." : ""}</p>`
        : `<p class="sv-dist-note">None changed by more than these nights can tell: a steady star wanders a few hundredths of a magnitude from one five minutes to the next.</p>`}
      ${status}${errs}
      <p class="sv-obj-meta sv-dist-credit sv-wrap">Known variables AAVSO VSX (Watson et al. 2006) via VizieR (CDS) · stars ESA/Gaia/DPAC</p></div>`;
  }
  /** The varying stars on the photo: a ring each (dashed for one no catalogue lists), only while their tab is open. */
  function varLayer(W, H, minR) {
    const v = sv.vars;
    if ((sv.panel || "objects") !== "vars" || sv.tm?.data || !v?.stars?.length) return { svg: "", labels: "" };
    const r = minR * 2.6;
    const svg = v.stars.map((s, i) => `<g class="sv-var${varQ(s) ? " q" : ""}${v.sel === i ? " on" : ""}" data-vi="${i}"><title>${esc(varTip(s))}</title>
        <circle cx="${s.x}" cy="${s.y}" r="${r}"/></g>`).join("");
    const labels = v.stars.map((s, i) => `<span class="sv-label sv-var-tag${varQ(s) ? " q" : ""}" data-vi="${i}" style="left:${((s.x + r * 0.8) / W) * 100}%;top:${((s.y - r * 0.8) / H) * 100}%">${esc(varName(s))}</span>`).join("");
    return { svg, labels };
  }
  function litVar(i) {
    $$("#solver [data-vi]").forEach((el) => el.classList.toggle("hl", i != null && el.dataset.vi === String(i)));
  }

  /** Same square as photonlog/library/crops.py's crop_box(): the circles plus sky, at least 3′, inside the picture. */
  function cropBox(sol, circles, sizeArcmin) {
    const W = sol.width, H = sol.height, sc = sol.scale_arcsec, r0 = 15 / sc;
    const x0 = Math.min(...circles.map((c) => c.x - (c.r || r0))), x1 = Math.max(...circles.map((c) => c.x + (c.r || r0)));
    const y0 = Math.min(...circles.map((c) => c.y - (c.r || r0))), y1 = Math.max(...circles.map((c) => c.y + (c.r || r0)));
    let side = sizeArcmin ? sizeArcmin * 60 / sc : Math.max(Math.max(x1 - x0, y1 - y0) * 1.6, 180 / sc);
    side = Math.min(side, W, H);
    const left = Math.min(Math.max((x0 + x1) / 2 - side / 2, 0), W - side), top = Math.min(Math.max((y0 + y1) / 2 - side / 2, 0), H - side);
    return [left, top, side];
  }

  function renderSolver() {
    const t = T[sv.key];
    const finals = finalsOf(t);
    const st = sv.st;
    const sol = st?.solution;
    const configured = st?.configured_frame;
    const isFrame = !!sol && configured === sv.view;
    const viewing = finals.find((v) => v.path === sv.view);
    const sub = sol ? `${nf1.format(sol.scale_arcsec)}″ per pixel · ${nf0.format(sol.fov_arcmin[0])}′ × ${nf0.format(sol.fov_arcmin[1])}′ field · north ${sol.north_deg >= 0 ? "+" : ""}${nf0.format(sol.north_deg)}° from up · solved ${fmtDayYear(sol.solved.slice(0, 10))} (${esc(sol.solver)})` : "";
    const frames = finals.map((v) => `<button type="button" class="sv-frame${v.path === sv.view ? " on" : ""}" data-view="${esc(v.path)}" title="${esc(v.file)}">
        <img src="${v.card}" alt="" loading="lazy"><span>${esc(v.detail)}</span>
        ${v.path === configured ? `<i class="chip frame">Frame</i>` : v.solved ? `<i class="chip">Solved</i>` : ""}</button>`).join("");

    let stage;
    if (!st) stage = `<div class="sv-empty">${esc(sv.busy || sv.msg)}</div>`;
    else if (!sol) {
      stage = `<div class="sv-empty"><img src="${viewing?.card || ""}" alt="">
        <p>${esc(viewing?.file || "")} is not plate-solved yet.</p>
        <button type="button" class="ghost-btn primary" data-sv="solve"${sv.busy ? " disabled" : ""}>Solve with Siril</button>
        <small>Siril matches the stars against an online catalogue (needs internet), then each object is looked up on SIMBAD. About 10–20 s.</small></div>`;
    } else stage = `<div class="sv-canvas" id="svCanvas">${solverCanvas(sol, viewing)}</div>
      <div class="sv-zoom"><button type="button" data-zoom="1" aria-label="Zoom in">+</button><button type="button" data-zoom="-1" aria-label="Zoom out">−</button><button type="button" data-zoom="0" aria-label="Fit">⤢</button></div>
      ${sv.tm?.data ? tmStageRow() : bandRow()}`;

    const objs = st?.objects || [];
    // faint galaxies (only SIMBAD knows them) wait in a folded group until one is picked
    const folded = (o) => o.faint && objState(o) === "ignore";
    const loose = objs.filter((o) => !o.own_target && !groupOf(o.id) && !o.group_self);
    const free = loose.filter((o) => !folded(o)), faint = loose.filter(folded);
    const fixed = objs.filter((o) => o.own_target);
    const named = st?.named_stars || [];
    const seg = (attr, val, cur) => `<div class="seg" role="group">${["show", "hide", "ignore"].map((s) =>
      `<button type="button" ${attr}="${esc(val)}" data-state="${s}" class="${cur === s ? `on ${s}` : ""}" title="${STATE_TIP[s]}">${STATE_LABEL[s]}</button>`).join("")}</div>`;
    const meta = (o) => [o.type, o.distance_ly ? fmtLy(o.distance_ly) : null, o.diameter_arcmin ? `${o.diameter_arcmin}′` : "no size",
      o.magnitude != null ? `mag ${o.magnitude}` : null].filter(Boolean).join(" · ");
    // a small square of the crop by each name, cut from the image on show by the same box as the squares on it; a click
    // opens it in the viewer, the whole image round it to zoom out to
    const thumb = (circles, size, label) => {
      if (!sol || !viewing?.large || !circles.length) return `<span class="sv-thumb none"></span>`;
      const [l, tp, side] = cropBox(sol, circles, size), W = sol.width, H = sol.height;
      const pos = (a, full) => (full > side ? (a / (full - side)) * 100 : 0);
      return `<button type="button" class="sv-thumb" data-sv-crop="${l},${tp},${side}" data-sv-crop-name="${esc(label)}" title="${esc(label)}: open the crop" aria-label="Open the crop of ${esc(label)}"
        style="background-image:url('${esc(viewing.large)}');background-size:${(W / side) * 100}% ${(H / side) * 100}%;background-position:${pos(l, W)}% ${pos(tp, H)}%"></button>`;
    };
    const objRow = (o) => { const s = objState(o); return `<div class="sv-obj ${s}${sv.picked.has(o.id) ? " picked" : ""}" data-obj="${esc(o.id)}">
        <label class="sv-pick"><input type="checkbox" data-pick="${esc(o.id)}"${sv.picked.has(o.id) ? " checked" : ""} aria-label="Select ${esc(o.id)} to group it"></label>
        ${thumb([o], null, o.id)}
        <div class="sv-obj-text"><span class="sv-obj-name">${esc(o.id)}${o.common_name ? ` <small>${esc(o.common_name)}</small>` : ""}</span>
          <span class="sv-obj-meta">${esc(meta(o))}</span></div>
        ${seg("data-oset", o.id, s)}<span></span></div>`; };
    const rows = [
      ...sv.groups.map((g, i) => `<div class="sv-obj group ${g.state}" data-group-row="${i}">
        <span class="sv-pick-spacer"></span>
        ${thumb(objs.filter((o) => g.members.includes(o.id)), g.size_arcmin, g.name)}
        <div class="sv-obj-text"><input class="sv-gname" data-gname="${i}" value="${esc(g.name)}" aria-label="Name of this group">
          <span class="sv-obj-meta">${esc(g.members.join(" · "))}${g.id ? ` · ${esc(g.id)}` : ""}</span></div>
        ${seg("data-gset", i, g.state)}
        <button type="button" class="sv-x" data-ungroup="${i}" title="Split the group up again" aria-label="Ungroup">×</button></div>`),
      ...free.map(objRow),
      ...fixed.map((o) => `<div class="sv-obj fixed"><span class="sv-pick-spacer"></span>
        ${thumb([o], null, o.id)}
        <div class="sv-obj-text"><span class="sv-obj-name">${esc(o.id)}${o.common_name && o.common_name !== o.id ? ` <small>${esc(o.common_name)}</small>` : ""}</span>
          <span class="sv-obj-meta">${o.state === "parent" ? "this frame's own target" : `a target of its own (${esc(T[o.own_target]?.name || o.own_target)})`}</span></div></div>`),
    ].join("") + (faint.length ? `<details class="sv-faint"${sv.faintOpen ? " open" : ""}>
        <summary><span class="sv-faint-title">Faint galaxies · ${faint.length}</span>
          <span class="sv-obj-meta">Only in SIMBAD (UGC, PGC…), at least ${st.faint_min_px} px wide here · left out unless you pick one</span></summary>
        ${faint.map(objRow).join("")}</details>` : "")
      + (named.length ? `<details class="sv-stars"${sv.starsFolded ? "" : " open"}>
        <summary><span class="sv-faint-title">Stars with a name · ${named.length}</span>
          <span class="sv-obj-meta">From SIMBAD, brighter than mag 8 · tagged on the image as on the card</span></summary>
        ${named.map((s, i) => `<div class="sv-obj star" data-star="${i}" title="${esc(starTip(s))}">
          <svg class="sv-star-ic" viewBox="0 0 22 22" aria-hidden="true">${st.star_icon}</svg>
          <div class="sv-obj-text"><span class="sv-obj-name">${esc(s.name)} <small>${esc(s.kind)}</small></span>
            <span class="sv-obj-meta">${esc(starMeta(s))}</span></div></div>`).join("")}</details>` : "");
    const groupBar = sv.picked.size ? `<div class="sv-groupbar"><input id="svGroupName" type="text" placeholder="Name, e.g. Stephan's Quintet" aria-label="Name for the new target">
        <button type="button" class="ghost-btn" data-sv="group">${sv.picked.size > 1 ? `Make ${sv.picked.size} into one target` : "Show as named target"}</button></div>` : "";

    // the side panel in tabs, one thing each: the objects (and the crops), the stars, the time machine, the asteroids.
    // What a tab needs first is said in it, with the button that does it
    const panel = sv.panel || "objects", d = sv.dist;
    const mkVideo = (k, label) => `<button type="button" class="ghost-btn sv-mkvid" data-sv-video="${k}" title="Opens the Video tab of this image's cards, set to this">
        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><rect x="1.5" y="3.5" width="9" height="9" rx="1.2"/><path d="M10.5 7l4-2.2v6.4l-4-2.2"/></svg>${label}</button>`;
    const astSeen = (sv.ast?.objects || []).filter((o) => o.seen === "yes" || o.seen === "faint").length;
    const varSeen = sv.vars?.stars?.length || 0;
    const panelTabs = `<div class="sv-tabs" role="tablist">${[["objects", "Objects", loose.length + fixed.length || ""],
      ["stars", "Stars", d?.measured ? nf0.format(d.measured) : ""], ["time", "Time machine", ""], ["ast", "Asteroids", astSeen || ""], ["vars", "Variables", varSeen || ""]].map(([k, l, n]) =>
      `<button type="button" role="tab" data-sv-panel="${k}" class="${panel === k ? "on" : ""}" aria-selected="${panel === k}">${l}${n ? ` <small>${n}</small>` : ""}</button>`).join("")}</div>`;
    const needDist = (what) => d?.loading ? `<p class="sv-dist-note">Finding the stars and asking Gaia how far they are…</p>`
      : `<p class="sv-dist-note">${what} needs the stars' distances first (from Gaia, in the Stars tab).</p>
        <button type="button" class="ghost-btn" data-sd="load">Find the stars' distances</button>
        <p class="sv-dist-note">Up to a minute the first time, then instant.</p>`;
    const panelBody = panel === "stars" ? `<section class="sv-dist-sec">${distSecHtml(viewing)}</section>
        ${d?.measured ? `<div class="sv-mkvid-row">${mkVideo("hr", "HR diagram video")}${d.starless ? mkVideo("flyout", "3D fly-out video") + mkVideo("orbit", "3D orbit video") : ""}</div>` : ""}`
      : panel === "time" ? `<section class="sv-dist-sec" id="svTmSec">${d?.measured ? tmSecHtml()
          : `<div class="sv-dist"><div class="sv-dist-head"><span class="sv-faint-title">Time machine · Gaia</span></div>
            <p class="sv-dist-note">The stars moved as Gaia measured them, thousands of years forward and back; a cluster's stars travel together.</p>${needDist("The time machine")}</div>`}</section>
        ${d?.measured && d.starless ? `<div class="sv-mkvid-row">${mkVideo("time", "Time machine video")}</div>` : ""}`
      : panel === "ast" ? `<section class="sv-dist-sec" id="svAstSec">${astSecHtml()}</section>
        ${sv.ast?.objects?.length ? `<div class="sv-mkvid-row">${mkVideo("asteroid", "Asteroid video")}</div>` : ""}`
      : panel === "vars" ? `<section class="sv-dist-sec" id="svVarSec">${varSecHtml()}</section>`
      : rows || `<p class="sv-note">No catalog objects in this frame.</p>`;

    $("#solver").innerHTML = `
      <div class="sv-head">
        <div><div class="eyebrow">Explore · plate solving</div><h2 class="sv-title">${esc(t.name)}</h2><div class="sv-sub">${sub}</div></div>
        <button class="icon-btn" id="svClose" type="button" aria-label="Close" data-sv="close"><svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M5 5l10 10M15 5L5 15"/></svg></button>
      </div>
      <div class="sv-frames">${frames}</div>
      <div class="sv-main">
        <div class="sv-stage" id="svStage">${stage}</div>
        <aside class="sv-side">
          ${sol ? `<div class="sv-actions">
            ${isFrame ? `<span class="chip frame big">This is ${esc(t.name)}'s frame</span>` : `<button type="button" class="ghost-btn primary" data-sv="frame"${sv.busy ? " disabled" : ""}>Use as frame</button>`}
            <button type="button" class="ghost-btn" data-sv="solve"${sv.busy ? " disabled" : ""}>Solve again</button></div>
            ${sol.stale ? `<p class="sv-warn">This image was saved again after it was solved. Solve it again so the crops land in the right place.</p>` : ""}
            ${!isFrame && configured ? `<p class="sv-note">Your choices apply to whichever image is the frame; switching only changes where the crops are cut from.</p>` : ""}
            ${panelTabs}
            ${panel === "objects" ? `<div class="sv-legend"><span class="show">Show</span> its own card · <span class="hide">Hidden</span> Universe only · <span class="ignore">Ignore</span></div>` : ""}
            <div class="sv-list">${panelBody}</div>
            ${panel === "objects" ? groupBar : ""}` : `<p class="sv-note">Solve an image to see what's in it. The first one you solve becomes ${esc(t.name)}'s frame: the image the crops are cut from.</p>`}
          <div class="sv-foot"><span class="sv-msg">${esc(sv.busy || sv.msg)}</span>
            ${sol ? `<button type="button" class="ghost-btn primary" data-sv="save"${sv.busy || !(sv.dirty || !isFrame) ? " disabled" : ""}>${isFrame ? "Save" : "Save, with this frame"}</button>` : ""}</div>
        </aside>
      </div>`;
    if (sol) fitCanvas();
    tmDraw();
  }

  /** A row's crop in the viewer: the piece of the image on show, every pixel when zoomed in, the rest round it zoomed out. */
  function openSolverCrop(btn) {
    const sol = sv.st?.solution, v = finalsOf(T[sv.key]).find((x) => x.path === sv.view);
    if (!sol || !v) return;
    const [l, tp, side] = btn.dataset.svCrop.split(",").map(Number), W = sol.width, H = sol.height, name = btn.dataset.svCropName;
    Lightbox.compare([{ src: v.large, full: v.full || null, alt: `${name}, cut from ${v.file}`, label: name,
      caption: `<b>${esc(name)}</b> · cut from ${esc(T[sv.key].name)}<br>${esc(v.file)}`,
      region: [l / W, tp / H, (l + side) / W, (tp + side) / H] }]);
  }

  function solverCanvas(sol, viewing) {
    const W = sol.width, H = sol.height, minR = Math.max(W, H) / 260;
    const objs = sv.st.objects;
    const boxes = [];
    for (const g of sv.groups) {
      const ms = objs.filter((o) => g.members.includes(o.id));
      if (ms.length && g.state !== "ignore") boxes.push({ label: g.name, state: g.state, box: cropBox(sol, ms, g.size_arcmin) });
    }
    for (const o of objs) {
      if (!o.own_target && !groupOf(o.id) && !o.group_self && objState(o) === "show") boxes.push({ label: o.id, state: "show", box: cropBox(sol, [o]) });
    }
    const circles = objs.filter((o) => !o.group_self && !(o.faint && objState(o) === "ignore" && !sv.faintOpen)).map((o) => {
      const s = objState(o);
      return `<circle class="o ${s}${sv.picked.has(o.id) ? " picked" : ""}" data-obj="${esc(o.id)}" cx="${o.x}" cy="${o.y}" r="${Math.max(o.r || 0, minR)}"><title>${esc(o.id)}${o.common_name ? ` · ${esc(o.common_name)}` : ""}</title></circle>`;
    }).join("");
    const rects = boxes.map((b) => `<rect class="box ${b.state}" x="${b.box[0]}" y="${b.box[1]}" width="${b.box[2]}" height="${b.box[2]}"/>`).join("");
    const labels = [
      ...boxes.map((b) => ({ x: b.box[0], y: b.box[1], text: b.label, cls: `box ${b.state}` })),
      ...objs.filter((o) => !o.group_self && (objState(o) === "parent" || sv.picked.has(o.id))).map((o) => ({ x: o.x + (o.r || minR) * 0.75, y: o.y - (o.r || minR) * 0.75, text: o.id, cls: objState(o) })),
    ].map((l) => `<span class="sv-label ${l.cls}" style="left:${(l.x / W) * 100}%;top:${(l.y / H) * 100}%">${esc(l.text)}</span>`).join("");
    // the stars with a name, a ring and a tag each as on the glass frame card: the brighter, the wider the
    // ring (12–27 px on its 1350 px), here at this image's size; folding their list away takes them off
    const named = sv.starsFolded ? [] : sv.st.named_stars || [];
    const starR = (s) => (Math.max(W, H) * (12 + 3 * Math.min(Math.max(6 - (s.mag ?? 6), 0), 5))) / 1350;
    const starRings = named.map((s, i) => `<circle class="star" data-star="${i}" cx="${s.x}" cy="${s.y}" r="${starR(s)}"><title>${esc(starTip(s))}</title></circle>`).join("");
    const starTags = named.map((s, i) => {
      const r = starR(s);
      return `<span class="sv-label sv-star-tag" data-star="${i}" title="${esc(starTip(s))}" style="left:${((s.x + r * 0.75) / W) * 100}%;top:${((s.y - r * 0.75) / H) * 100}%">
        <svg viewBox="0 0 22 22" aria-hidden="true">${sv.st.star_icon}</svg>${esc(s.name)}</span>`;
    }).reverse().join("");                        // brightest first in the list: drawn last, on top where tags meet
    const dist = distLayer(W, H, minR), ast = astLayer(W, H, minR), vr = varLayer(W, H, minR);
    const tm = sv.tm?.data;
    return `<img src="${(tm && tm.starless) || (starPanel() && sv.dist?.bandUrl) || viewing?.large || ""}" alt="" draggable="false"${tm && !tm.starless ? ` class="sv-tm-dim"` : ""}>
      ${tm ? `<canvas id="svTmCanvas" class="sv-tm-canvas" width="${W}" height="${H}"></canvas>` : ""}
      <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">${dist.svg}${tm ? "" : `${rects}${circles}${starRings}`}${ast.svg}${vr.svg}</svg>${tm ? "" : `${labels}${starTags}`}${dist.labels}${ast.labels}${vr.labels}`;
  }

  /** Size the canvas to the stage at the image's aspect ratio, then apply the zoom. */
  function fitCanvas() {
    const stage = $("#svStage"), cv = $("#svCanvas");
    if (!stage || !cv || !sv?.st?.solution) return;
    const { width: W, height: H } = sv.st.solution;
    const sw = stage.clientWidth, sh = stage.clientHeight;
    const w = Math.min(sw, (sh * W) / H), h = (w * H) / W;
    cv.style.width = `${w}px`;
    cv.style.height = `${h}px`;
    cv.style.left = `${(sw - w) / 2}px`;
    cv.style.top = `${(sh - h) / 2}px`;
    applyZoom();
  }
  function applyZoom() {
    const cv = $("#svCanvas");
    if (!cv) return;
    const z = sv.zoom;
    cv.style.transform = `translate(${z.x}px, ${z.y}px) scale(${z.k})`;
    cv.style.setProperty("--zk", z.k);
  }
  function zoomAt(factor, cx, cy) {
    const cv = $("#svCanvas");
    if (!cv) return;
    const z = sv.zoom;
    const k = Math.min(16, Math.max(1, z.k * factor));
    // keep the point under the cursor where it is (cx, cy relative to the canvas's untransformed box)
    z.x = cx - ((cx - z.x) * k) / z.k;
    z.y = cy - ((cy - z.y) * k) / z.k;
    z.k = k;
    if (k === 1) { z.x = 0; z.y = 0; }
    applyZoom();
  }

  function svSetDirty() { sv.dirty = true; sv.msg = ""; renderSolver(); }

  async function svAction(act) {
    if (act === "close") { closeSolver(); return; }
    if (act === "group") {
      const name = $("#svGroupName").value.trim();
      const members = [...sv.picked];
      if (!name && members.length > 1) { $("#svGroupName").focus(); sv.msg = "Give the new target a name"; renderSolver(); return; }
      for (const g of sv.groups) g.members = g.members.filter((m) => !sv.picked.has(m));
      sv.groups = sv.groups.filter((g) => g.members.length);
      sv.groups.push({ name: name || members[0], id: null, members, state: "show" });
      for (const m of members) delete sv.states[m];
      sv.picked.clear();
      svSetDirty();
      return;
    }
    const t = T[sv.key];
    try {
      if (act === "solve") {
        sv.busy = "Solving with Siril, then looking the objects up on SIMBAD…";
        renderSolver();
        const j = await api("api/solve", { target: sv.key, path: sv.view });
        await load();
        takeState(j, sv.view);
        sv.msg = `Solved: ${j.objects.length} catalog objects in the frame`;
      } else if (act === "save" || act === "frame") {
        sv.busy = "Saving, looking up new targets and rescanning…";
        renderSolver();
        const j = await api("api/crops", { target: sv.key, frame: sv.view, groups: sv.groups, states: sv.states });
        await load();
        takeState(j, sv.view);
        const shown = Object.values(T).filter((c) => c.crop?.parent === t.key && shownCrop(c)).length;
        sv.msg = [`Saved to config/crops.yaml · ${shown} shown`, ...(j.notes || [])].join(" · ");
      }
    } catch (err) {
      sv.busy = "";
      sv.msg = `Failed: ${err.message}`;
    }
    renderSolver();
  }

  $("#solver").addEventListener("click", (e) => {
    if (!sv) return;
    const sd = e.target.closest("[data-sd]")?.dataset.sd;
    if (sd === "load") { loadDist(); return; }
    if (sd === "3d") {                           // the 3-D view (stars3d.js), over everything
      const frame = sv.view;
      // the colour row's choice comes along: only those stars in 3D, as on the photo
      const d = sv.dist, band = d?.band;
      const pick = band ? { keep: new Set(d.stars.map((_, i) => i).filter((i) => inBand(d.stars[i], i))),
        label: band === "cluster" ? `${d.cluster?.name || "The cluster"}: only its stars` : `Only the ${(BAND_LABEL[band] || band).toLowerCase()} stars` } : null;
      import("./stars3d.js").then((m) => m.show(() => api(`api/stars3d?${new URLSearchParams({ frame })}`).then((j) => j.url), T[sv.key]?.name || "", pick));
      return;
    }
    const astAct = e.target.closest("[data-ast]")?.dataset.ast;
    if (astAct === "start") { startAst(); return; }
    if (astAct === "reload") { loadAst(); return; }
    const varAct = e.target.closest("[data-var]")?.dataset.var;
    if (varAct === "start") { startVars(); return; }
    if (varAct === "reload") { loadVars(); return; }
    const vi = e.target.closest("[data-vi]")?.dataset.vi;
    if (vi != null && sv.vars?.stars) { sv.vars.sel = sv.vars.sel === +vi ? null : +vi; renderSolver(); return; }
    const tmAct = e.target.closest("[data-tm]")?.dataset.tm;
    if (tmAct === "open") { loadTm(); return; }
    if (tmAct === "close") { tmClose(); return; }
    if (tmAct === "play") { tmPlay(); return; }
    if (tmAct === "today") { tmStop(); sv.tm.years = 0; tmDraw(); return; }
    const follow = e.target.closest("[data-tm-follow]")?.dataset.tmFollow;
    if (follow) { sv.tm.follow = follow; renderSolver(); return; }
    if (sd === "more") { sv.distShown = (sv.distShown || DIST_PAGE) + DIST_PAGE; renderSolver(); return; }
    const sort = e.target.closest("[data-sd-sort]")?.dataset.sdSort;
    if (sort) { Object.assign(sv, { distSort: sort, distShown: 0 }); renderSolver(); return; }
    const colour = e.target.closest("[data-sd-colour]")?.dataset.sdColour;
    if (colour) { sv.distColor = colour; renderSolver(); return; }
    const band = e.target.closest("[data-sd-band]");
    if (band) { setBand(band.dataset.sdBand); return; }
    const pnl = e.target.closest("[data-sv-panel]");
    if (pnl) { sv.panel = pnl.dataset.svPanel; renderSolver(); $("#solver .sv-list")?.scrollTo(0, 0); return; }
    const mk = e.target.closest("[data-sv-video]");
    if (mk) {
      const t = T[sv.key], v = finalsOf(t).find((x) => x.path === sv.view);
      if (!v || sv.dirty && !confirm("Leave without saving your choices?")) return;
      sv.dirty = false;
      closeSolver();
      if (!sv) openPost(t, v, mk.dataset.svVideo);
      return;
    }
    const dot = e.target.closest("circle[data-di]");
    if (dot) {                                   // a star on the photo: its row, brought into the table if it isn't there
      const i = +dot.dataset.di, pos = distOrder().indexOf(i);
      if (sv.panel !== "stars") { sv.panel = "stars"; renderSolver(); }
      if (pos >= (sv.distShown || DIST_PAGE)) { sv.distShown = Math.ceil((pos + 1) / DIST_PAGE) * DIST_PAGE; renderSolver(); }
      const row = $(`#solver .sv-drow[data-di="${i}"]`);
      row?.scrollIntoView({ block: "center", behavior: "smooth" });
      litDist(String(i));
      return;
    }
    const a = e.target.closest("[data-sv]");
    if (a && !a.disabled) { svAction(a.dataset.sv); return; }
    const fr = e.target.closest("[data-view]");
    if (fr && !sv.busy) { if (!sv.dirty || confirm("Look at another image? Your unsaved choices stay as they are.")) { const d = sv.dirty; const g = sv.groups, s = sv.states; showFrame(fr.dataset.view).then(() => { if (d) { sv.groups = g; sv.states = s; sv.dirty = true; renderSolver(); } }); } return; }
    const z = e.target.closest("[data-zoom]");
    if (z) {
      const cv = $("#svCanvas");
      if (+z.dataset.zoom === 0) { sv.zoom = { k: 1, x: 0, y: 0 }; applyZoom(); }
      else zoomAt(+z.dataset.zoom > 0 ? 1.6 : 1 / 1.6, cv.clientWidth / 2, cv.clientHeight / 2);
      return;
    }
    const crop = e.target.closest("[data-sv-crop]");
    if (crop) { openSolverCrop(crop); return; }
    const ob = e.target.closest("[data-oset]");
    if (ob) { sv.states[ob.dataset.oset] = ob.dataset.state; svSetDirty(); return; }
    const gb = e.target.closest("[data-gset]");
    if (gb) { sv.groups[+gb.dataset.gset].state = gb.dataset.state; svSetDirty(); return; }
    const ug = e.target.closest("[data-ungroup]");
    if (ug) {
      const g = sv.groups.splice(+ug.dataset.ungroup, 1)[0];
      for (const m of g.members) sv.states[m] = g.state === "ignore" ? "ignore" : "hide";
      svSetDirty();
      return;
    }
    const circle = e.target.closest("circle[data-obj]");
    if (circle && !svDrag.moved) {
      const id = circle.dataset.obj;
      const o = sv.st.objects.find((x) => x.id === id);
      if (!o || o.own_target) return;
      sv.panel = "objects";
      const g = groupOf(id);
      if (g) { renderSolver(); $(`[data-group-row="${sv.groups.indexOf(g)}"]`)?.scrollIntoView({ block: "nearest", behavior: "smooth" }); return; }
      sv.picked.has(id) ? sv.picked.delete(id) : sv.picked.add(id);
      renderSolver();
      $(`.sv-obj[data-obj="${CSS.escape(id)}"]`)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
  });
  $("#solver").addEventListener("change", (e) => {
    if (!sv) return;
    if (e.target.matches("[data-sd-on]")) { sv.distOn = e.target.checked; renderSolver(); return; }
    if (e.target.matches("[data-ast-on]")) { sv.ast.on = e.target.checked; renderSolver(); return; }
    if (e.target.matches("[data-tm-trails]")) { sv.tm.trails = e.target.checked; tmDraw(); return; }
    const p = e.target.closest("[data-pick]");
    if (p) { p.checked ? sv.picked.add(p.dataset.pick) : sv.picked.delete(p.dataset.pick); renderSolver(); return; }
    const gn = e.target.closest("[data-gname]");
    if (gn) { sv.groups[+gn.dataset.gname].name = gn.value.trim() || sv.groups[+gn.dataset.gname].name; svSetDirty(); }
  });
  $("#solver").addEventListener("toggle", (e) => {      // toggle doesn't bubble: caught on the way down
    if (sv && e.target.matches?.(".sv-stars") && e.target.open === sv.starsFolded) {
      sv.starsFolded = !e.target.open;
      renderSolver();
      return;
    }
    if (!sv || !e.target.matches?.(".sv-faint") || e.target.open === sv.faintOpen) return;
    sv.faintOpen = e.target.open;
    renderSolver();
    if (sv.faintOpen) $(".sv-faint")?.scrollIntoView({ block: "nearest" });
  }, true);
  $("#solver").addEventListener("input", (e) => {          // the years' slider, as it is dragged
    if (!sv?.tm?.data || e.target.id !== "svTmYears") return;
    tmStop();
    sv.tm.years = +e.target.value;
    tmDraw();
  });
  $("#solver").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && e.target.id === "svGroupName") { e.preventDefault(); svAction("group"); }
  });
  // a star's row in the list, its ring and its tag light up together
  let svStarLit = null;
  /** Light one star of the distances: its ring on the photo and its row in the table. */
  let svDistLit = null;
  function litDist(i) {
    if (i === svDistLit) return;
    svDistLit = i;
    $$("#solver .sv-drow.hl").forEach((el) => el.classList.remove("hl"));
    const hi = $("#svDistHi"), hr = $("#svHrHi");
    if (i == null || !sv?.dist?.stars) { hi?.setAttribute("cx", -999); hr?.setAttribute("cx", -99); showLoupe(null); return; }
    $(`#solver .sv-drow[data-di="${i}"]`)?.classList.add("hl");
    showLoupe(+i);
    const [x, y] = sv.dist.stars[+i];
    hi?.setAttribute("cx", x);
    hi?.setAttribute("cy", y);
    const p = hrOf(sv.dist.stars[+i]);             // and its place on the HR diagram
    hr?.setAttribute("cx", p ? hrX(p[0]) : -99);
    hr?.setAttribute("cy", p ? hrY(p[1]) : -99);
  }
  // The loupe: the star you point at (a dot on the photo or the HR diagram, or a row) in the original full-size
  // photo, its own pixels a few times larger with no dot or ring on it, and its distance, colour and magnitude under
  // it. It sits in the stage's black margin beside a portrait photo, else in the stage's corner farthest from the star.
  const LOUPE = { px: 220, src: 48 };            // css px across; photo px it shows across (4.6× larger)
  let loupeImg = null;
  /** The full-size photo of the image in Plate solving, loaded once on the first hover. */
  function loupePhoto() {
    const url = finalsOf(T[sv.key]).find((v) => v.path === sv.view)?.full;
    if (!url) return null;
    if (loupeImg?.dataset.url !== url) {
      loupeImg = new Image();
      loupeImg.dataset.url = url;
      loupeImg.onload = () => { if (svDistLit != null) showLoupe(+svDistLit); };
      loupeImg.src = url;
    }
    return loupeImg;
  }
  /** A star's colour in words, by its BP−RP. */
  const colourWords = (c) => (c < 0.3 ? "blue-white" : c < 0.65 ? "white" : c < 0.95 ? "yellow-white" : c < 1.35 ? "yellow-orange" : c < 2 ? "orange" : "red");
  function showLoupe(i) {
    const stage = $("#svStage"), cv = $("#svCanvas");
    let lp = $("#svLoupe");
    if (i == null || !stage || !cv || !sv?.dist?.stars?.[i]) {
      if (lp) lp.hidden = true;
      const ln = $("#svLoupeLine");
      if (ln) ln.style.display = "none";
      return;
    }
    const img = loupePhoto();
    if (!img) return;
    if (!lp) {
      lp = document.createElement("div");
      lp.id = "svLoupe";
      lp.className = "sv-loupe";
      lp.innerHTML = `<canvas width="${LOUPE.px * 2}" height="${LOUPE.px * 2}"></canvas><div class="sv-loupe-text"></div>`;
      stage.append(lp);
    }
    const s = sv.dist.stars[i], [x, y, ly, g] = s, p = hrOf(s);
    const { width: W, height: H } = sv.st.solution;
    // the photo's own pixels round the star, a few times larger: nothing drawn on them
    const ctx = lp.querySelector("canvas").getContext("2d");
    ctx.imageSmoothingEnabled = false;
    ctx.fillStyle = "#000";
    ctx.fillRect(0, 0, LOUPE.px * 2, LOUPE.px * 2);
    if (img.complete && img.naturalWidth) {
      const k = img.naturalWidth / W, half = (LOUPE.src * k) / 2;
      ctx.drawImage(img, x * k - half, y * k - half, half * 2, half * 2, 0, 0, LOUPE.px * 2, LOUPE.px * 2);
    }
    const year = +(finalsOf(T[sv.key]).find((v) => v.path === sv.view)?.date || "").slice(0, 4) || new Date().getFullYear();
    lp.querySelector(".sv-loupe-text").innerHTML = `<span><b>${nf0.format(ly)} light-years</b></span><span>its light ${lightLeft(ly, year)}</span>
      <span>${p ? `<i class="sv-dot" style="background:${starRgb(p[0])}"></i>${colourWords(p[0])} · BP−RP ${nf1.format(p[0])}` : "no colour from Gaia"}</span>
      <span>Magnitude G ${nf1.format(g)}</span>`;
    lp.hidden = false;
    // where: in a black margin beside the photo when one is wide enough, else the corner farthest from the star
    const z = sv.zoom, sw = stage.clientWidth, sh = stage.clientHeight, w = lp.offsetWidth, h = lp.offsetHeight;
    const sx = cv.offsetLeft + z.x + (x / W) * cv.offsetWidth * z.k, sy = cv.offsetTop + z.y + (y / H) * cv.offsetHeight * z.k;
    const left = cv.offsetLeft + z.x, right = sw - (left + cv.offsetWidth * z.k), pad = 12;
    const top = Math.min(Math.max(sy - h / 2, pad), sh - h - pad);
    const fitsL = left >= w + 2 * pad, fitsR = right >= w + 2 * pad;
    let at;
    if (fitsL || fitsR) {                        // the margin on the star's side, level with it
      const useL = fitsL && (!fitsR || sx < sw / 2);
      at = [useL ? (left - w) / 2 : sw - right + (right - w) / 2, top];
    } else at = [sx < sw / 2 ? sw - w - pad - 44 : pad, sy < sh / 2 ? sh - h - pad : pad];    // clear of the zoom buttons
    lp.style.left = `${at[0]}px`;
    lp.style.top = `${at[1]}px`;
    // a dashed line from the loupe's nearest edge to the star, stopping just short of its ring
    let ln = $("#svLoupeLine");
    if (!ln) {
      ln = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      ln.id = "svLoupeLine";
      ln.setAttribute("class", "sv-loupe-line");
      ln.innerHTML = `<line/>`;
      stage.append(ln);
    }
    const ex = Math.min(Math.max(sx, at[0]), at[0] + w), ey = Math.min(Math.max(sy, at[1]), at[1] + h);
    const d = Math.hypot(sx - ex, sy - ey), stop = 12;
    ln.style.display = d > stop + 4 ? "" : "none";
    const seg = ln.firstChild;
    seg.setAttribute("x1", ex); seg.setAttribute("y1", ey);
    seg.setAttribute("x2", sx - ((sx - ex) / d) * stop); seg.setAttribute("y2", sy - ((sy - ey) / d) * stop);
  }
  $("#solver").addEventListener("mouseover", (e) => {
    if (sv?.dist?.stars) litDist(e.target.closest?.("[data-di]")?.dataset.di ?? null);
    if (sv?.ast?.objects?.length) litAst(e.target.closest?.("[data-ai]")?.dataset.ai ?? null);
    if (sv?.vars?.stars?.length) litVar(e.target.closest?.("[data-vi]")?.dataset.vi ?? null);
    const i = e.target.closest?.("[data-star]")?.dataset.star ?? null;
    if (i === svStarLit) return;
    svStarLit = i;
    for (const el of $$("#solver [data-star]")) el.classList.toggle("hl", el.dataset.star === i);
  });
  $("#solver").addEventListener("wheel", (e) => {
    const cv = $("#svCanvas");
    if (!cv || !e.target.closest("#svStage")) return;
    e.preventDefault();
    const r = $("#svStage").getBoundingClientRect();
    zoomAt(e.deltaY < 0 ? 1.25 : 1 / 1.25, e.clientX - r.left - cv.offsetLeft, e.clientY - r.top - cv.offsetTop);
  }, { passive: false });
  const svDrag = { on: false, moved: false, x: 0, y: 0 };
  $("#solver").addEventListener("pointerdown", (e) => {
    if (!sv || !e.target.closest("#svCanvas") || e.button !== 0) return;
    Object.assign(svDrag, { on: true, moved: false, x: e.clientX, y: e.clientY });
  });
  window.addEventListener("pointermove", (e) => {
    if (!svDrag.on || !sv) return;
    const dx = e.clientX - svDrag.x, dy = e.clientY - svDrag.y;
    if (!svDrag.moved && Math.hypot(dx, dy) < 4) return;
    svDrag.moved = true;
    sv.zoom.x += dx; sv.zoom.y += dy;
    svDrag.x = e.clientX; svDrag.y = e.clientY;
    applyZoom();
  });
  window.addEventListener("pointerup", () => { svDrag.on = false; setTimeout(() => { svDrag.moved = false; }, 0); });
  window.addEventListener("resize", () => { if (sv?.st?.solution) fitCanvas(); });

  // ---------- render ----------
  function render() {
    for (const k of ["year", "cat", "site", "filter"]) renderFacet(k);
    $$(".view-tab").forEach((b) => {
      const on = b.dataset.view === state.view;
      b.classList.toggle("active", on);
      b.setAttribute("aria-selected", on);
    });
    for (const v of VIEWS) $(`#view-${v}`).hidden = v !== state.view;
    $("#sortSel").value = state.sort;
    $("#sortSel").hidden = state.view === "stats" || state.view === "solve";
    $("#mainToggle").hidden = state.view !== "targets";
    $("#layoutToggle").hidden = state.view !== "targets";
    $$("#layoutToggle button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.layout === state.layout));
    $("#mainToggle").setAttribute("aria-pressed", state.mainOnly);
    const sessions = S.filter((s) => passes(s));
    if (state.view === "targets") renderTargets(sessions.concat(cropPool().filter((s) => passes(s))));
    else if (state.view === "timeline") renderTimeline(sessions);
    else if (state.view === "stats") renderStats(sessions);
    else renderSolveList();
  }

  function index() {
    T = {};
    for (const t of DATA.targets) {
      const notes = [...DATA.sessions.filter((s) => s.target === t.key), ...(t.versions || [])].map((x) => x.note).filter(Boolean);
      t._search = [t.name, t.id, t.category, t.detail, ...(t.aliases || []), ...notes].join(" ").toLowerCase();
      t._searchFlat = norm(t._search);
      T[t.key] = t;
    }
    S = DATA.sessions;
    V = DATA.targets.filter(shownCrop).flatMap((t) => S.filter((s) => s.target === t.crop.parent).map((s) => ({ ...s, target: t.key, virtual: true })));
    // drop filter selections that no longer exist after a rescan
    const exists = (k, v) => v === "all" || facetOptions(k).some((o) => o.value === v);
    for (const k of ["year", "cat", "site", "filter"]) if (!exists(k, state[k])) state[k] = "all";
  }

  async function load() {
    const r = await fetch(`data.json?ts=${Date.now()}`, { cache: "no-store" });
    if (!r.ok) throw new Error(`data.json: HTTP ${r.status}`);
    DATA = await r.json();
    index();
    renderHeader();
    drawChart();
    render();
    if (!wasSolving) refreshSolveAll();
  }

  // ---------- events ----------
  document.addEventListener("click", (e) => {
    const shot = e.target.closest("[data-pc-shot]");
    if (shot && pc) { e.preventDefault(); openRendered(shot); return; }
    if (e.target.closest("#poster")) return;
    const fold = e.target.closest("[data-fold]");
    if (fold) {
      const k = fold.dataset.fold;
      if (!folded.delete(k)) folded.add(k);
      store.set("folded", [...folded].join(","));
      applyFolds();
      return;
    }
    const facet = e.target.closest("[data-facet]");
    if (facet) { state[facet.dataset.facet] = facet.dataset.value; render(); return; }
    const tab = e.target.closest(".view-tab");
    if (tab) { state.view = tab.dataset.view; store.set("view", state.view); render(); return; }
    const set = e.target.closest("[data-stackset]");
    if (set) { makeStackSet(set); return; }
    const drop = e.target.closest("[data-remove-set]");
    if (drop) { removeStackSet(drop); return; }
    const svOpen = e.target.closest("[data-sv-open]");
    if (svOpen) { e.preventDefault(); openSurvey(svOpen); return; }
    const ab = e.target.closest("[data-astrobin]");
    if (ab && modalTarget) { openAstrobin(modalTarget, lightboxItems(modalTarget)[+ab.dataset.astrobin].v); return; }
    const wx = e.target.closest("[data-weather]");
    if (wx && modalTarget) { lookUpWeather(modalTarget, wx); return; }
    const noteB = e.target.closest("[data-note-kind]");
    if (noteB && modalTarget) { openNote(modalTarget, noteB.dataset.noteKind, noteB.dataset.noteItem); return; }
    const star = e.target.closest("[data-hero]");
    if (star && modalTarget) { setHero(star); return; }
    const heroStars = e.target.closest("[data-hero-stars]");
    if (heroStars && modalTarget) { showHeroStars(heroStars); return; }
    const again = e.target.closest("[data-hero-redo]");
    if (again && modalTarget) {
      const v = modalTarget.versions.find((x) => x.file === modalTarget.hero?.file);
      if (v) openPost(modalTarget, v);
      return;
    }
    const lay = e.target.closest("[data-win-layout]");
    if (lay && modalTarget) {
      if (lay.getAttribute("aria-pressed") !== "true") { store.set("targetView", lay.dataset.winLayout); openTarget(modalTarget.key); }
      return;
    }
    const post = e.target.closest("[data-post]");
    if (post && modalTarget) { openPost(modalTarget, lightboxItems(modalTarget)[+post.dataset.post].v); return; }
    const videoV = e.target.closest("[data-video-v]");
    if (videoV && modalTarget && !videoV.disabled) { openPost(modalTarget, lightboxItems(modalTarget)[+videoV.dataset.videoV].v, true); return; }
    const solveV = e.target.closest("[data-solve-v]");
    if (solveV && modalTarget) { openSolver(modalTarget.key, lightboxItems(modalTarget)[+solveV.dataset.solveV].v.path); return; }
    const ver = e.target.closest("[data-version]");
    if (ver && modalTarget) { openLightbox(modalTarget, +ver.dataset.version); return; }
    if (e.target.closest("#modalClose") || e.target === $("#modal")) { closeModal(); return; }
    if (e.target.closest("#modalBack")) { goBack(); return; }
    const stepTo = e.target.closest("[data-step]");
    if (stepTo) { hideTip(); openTarget(stepTo.dataset.step); return; }
    const solve = e.target.closest("[data-solve]");
    if (solve) { hideTip(); openSolver(solve.dataset.solve); return; }
    if (e.target.closest("#solver")) return;
    const card = e.target.closest("[data-target]");
    if (card) {
      hideTip();
      const key = card.dataset.target;
      if (!$("#modal").hidden && modalTarget && modalTarget.key !== key) trail.push({ key: modalTarget.key, top: $("#modal").scrollTop });
      openTarget(key);
    }
  });
  document.addEventListener("keydown", (e) => {
    if (!$("#setup").hidden) { if (e.key === "Escape" && !su?.busy) closeSetup(); return; }
    if (!$("#poster").hidden) { if (e.key === "Escape") closePost(); return; }
    if (!$("#solver").hidden) { if (e.key === "Escape") closeSolver(); return; }
    if ($("#noteEd") && e.key === "Escape") { closeNote(); return; }
    if (!$("#modal").hidden && e.key === "Escape") { closeModal(); return; }
    if ((e.key === "Enter" || e.key === " ") && e.target.matches?.(".target-card, .target-row")) {
      e.preventDefault();
      openTarget(e.target.dataset.target);
    }
  });

  let searchTimer;
  $("#search").addEventListener("input", (e) => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => { state.q = e.target.value; render(); }, 120);
  });
  $("#sortSel").addEventListener("change", (e) => { state.sort = e.target.value; store.set("sort", state.sort); render(); });
  $("#layoutToggle").addEventListener("click", (e) => {
    const b = e.target.closest("[data-layout]");
    if (!b) return;
    state.layout = b.dataset.layout;
    store.set("layout", state.layout);
    render();
  });
  $("#mainToggle").addEventListener("click", () => { state.mainOnly = !state.mainOnly; store.set("mainOnly", state.mainOnly ? "1" : "0"); render(); });
  $("#filterToggle").addEventListener("click", (e) => {
    const open = $("#sidebar").classList.toggle("open");
    e.currentTarget.classList.toggle("open", open);
    e.currentTarget.setAttribute("aria-expanded", open);
    // the panel opens above wherever the sticky bar is: bring it into view
    if (open) window.scrollTo({ top: $(".explorer").offsetTop - $(".filter-toggle-bar").offsetHeight });
  });

  $("#rescanBtn").addEventListener("click", async () => {
    const btn = $("#rescanBtn");
    btn.disabled = true;
    btn.classList.add("busy");
    btn.querySelector("span").textContent = "Scanning…";
    try {
      const r = await fetch("api/rescan", { method: "POST" });
      const j = await r.json().catch(() => ({ ok: false, error: `HTTP ${r.status}` }));
      if (!j.ok) throw new Error(j.error || "scan failed");
      await load();
      if (modalTarget) openTarget(modalTarget.key);
    } catch (err) {
      $("#scanInfo").textContent = `Scan failed: ${err.message}`;
    } finally {
      btn.disabled = false;
      btn.classList.remove("busy");
      btn.querySelector("span").textContent = "Rescan";
    }
  });

  // ---------- Solve all ----------
  // The version slider lines two images up through their plate solves, so every image of a target is wanted
  // solved: processed images, onboard stacks, photos. After a Rescan brings new ones, this button (library/solveall.py)
  // solves them all in the background, one after another, then scans again.
  let solveTimer = 0, wasSolving = false;

  async function refreshSolveAll() {
    clearTimeout(solveTimer);
    const btn = $("#solveAllBtn");
    let j;
    try { j = await api("api/solveall"); } catch { return; }
    const job = j.job, running = !!job.running;
    btn.hidden = !running && !j.pending;
    btn.disabled = running;
    btn.querySelector("span").textContent = running ? (job.phase === "Solving" ? `Solving ${int(job.done + 1)}/${int(job.total)}…` : "Scanning again…") : `Solve all (${int(j.pending)})`;
    btn.title = running ? (job.current ? `Plate-solving ${job.current}` : job.phase)
      : `Plate-solve the ${int(j.pending)} images that aren't yet (onboard stacks and processed images): a few seconds each, in the background. It lets the version slider line any two of them up.`;
    if (running) {
      wasSolving = true;
      solveTimer = setTimeout(refreshSolveAll, 1500);
    } else if (wasSolving) {
      wasSolving = false;
      await load();
      if (modalTarget) openTarget(modalTarget.key);
      const bad = (job.failed || []).length;
      if (job.total) $("#scanInfo").textContent = job.error ? `Solving stopped: ${job.error}`
        : `Solved ${int(job.total - bad)} of ${int(job.total)} images${bad ? `; Siril could not solve ${job.failed.map((f) => f.file).join(", ")}` : ""}.`;
    }
  }
  $("#solveAllBtn").addEventListener("click", async () => {
    try { await api("api/solveall", {}); } catch (err) { $("#scanInfo").textContent = err.message; }
    refreshSolveAll();
  });

  // ---------- on the phone ----------
  // The phone opens the library straight from this PC (photonlog/web/share.py): the phone's viewer, live, on the home
  // Wi-Fi or through a VPN into it. There is no copy to export.
  const phone = { share: null, shareBusy: false, shareMsg: "" };
  function renderPhone() {
    $("#phonePop").innerHTML = shareHtml();
  }
  function shareHtml() {
    const s = phone.share;
    const head = `<h3>PhotonLog on the phone</h3>`;
    if (!s) return `${head}<p>Loading…</p>`;
    const why = `The phone opens the library straight from this PC, on your home Wi-Fi or from anywhere through a VPN into
      it (WireGuard, Tailscale): always what the PC has now, nothing to copy, look-only. It needs PhotonLog running here.`;
    const msg = phone.shareMsg || s.error ? `<p class="phone-msg">${esc(phone.shareMsg || s.error)}</p>` : "";
    if (!s.on) return `${head}<p>${why} Once on, it starts with PhotonLog every time, until you stop it.</p>
      <div class="phone-acts"><button type="button" class="ghost-btn primary" data-phone-act="share"${phone.shareBusy ? " disabled" : ""}>Share on my network</button></div>${msg}`;
    const pub = s.addresses.filter((a) => a.public).map((a) => a.name);
    const rows = s.addresses.length ? s.addresses.map((a) => `<div class="share-addr">${a.qr}
        <div><b>${esc(a.url)}</b><small>${esc(a.name || "this PC")}${a.public ? " · Windows calls this network Public" : ""}</small></div></div>`).join("")
      : `<p class="phone-msg">This PC has no network address a phone could reach.</p>`;
    return `${head}<p>Shared on port ${s.port}. Scan the code with the phone's camera (on the same Wi-Fi, or with the VPN on), or type the address in Chrome.
      The code holds a key: only a phone that scanned it gets in, and it remembers it. <b>New key</b> locks out every phone that has the old one.</p>
      ${rows}
      <p class="phone-hint">"This site can't be reached" on Android: the browser may need the <b>Nearby devices</b> permission to open
        anything on the home network (Settings → Apps → Chrome → Permissions → Nearby devices → Allow). Without it the phone
        doesn't even reach the FRITZ!Box.</p>
      ${pub.length ? `<p class="phone-hint">Windows' firewall keeps phones out of a network it calls Public (${esc(pub.join(", "))}): make it Private
        (Settings → Network &amp; internet → ${esc(pub[0])} → Private network), or allow Python when Windows asks.</p>` : `<p class="phone-hint">If the phone can't open it, allow Python through Windows' firewall when it asks.</p>`}
      <div class="phone-acts"><button type="button" class="ghost-btn" data-phone-act="renew"${phone.shareBusy ? " disabled" : ""} title="Make a new key: every phone has to scan the new code">New key</button>
        <button type="button" class="ghost-btn" data-phone-act="unshare"${phone.shareBusy ? " disabled" : ""}>Stop sharing</button></div>${msg}`;
  }
  async function loadShare(on) {
    phone.shareMsg = "";
    try {
      phone.share = on === undefined ? await api("api/share") : await api("api/share", on === "renew" ? { renew: true } : { on });
    } catch (err) {
      phone.shareMsg = err.message;
    }
    phone.shareBusy = false;
    renderPhone();
  }
  $("#phoneBtn").addEventListener("click", (e) => {
    const pop = $("#phonePop"), open = pop.hidden;
    pop.hidden = !open;
    e.currentTarget.setAttribute("aria-expanded", open);
    if (open) { renderPhone(); loadShare(); }
  });
  $("#phonePop").addEventListener("click", (e) => {
    const act = e.target.closest("[data-phone-act]")?.dataset.phoneAct;
    if (act === "renew" && !phone.shareBusy) {
      if (!confirm("Make a new key? Every phone has to scan the new code to get in.")) return;
      phone.shareBusy = true;
      renderPhone();
      loadShare("renew");
      return;
    }
    if ((act === "share" || act === "unshare") && !phone.shareBusy) {
      phone.shareBusy = true;
      renderPhone();
      loadShare(act === "share");
    }
  });

  // ---------- Settings (web/setup.py) ----------
  // Where the files are, the observing sites, the telescopes, the Instagram name: what config/library.yaml,
  // locations.yaml and telescopes.yaml say, changed here and written only by Save, which scans again. Opens by itself when the telescope's folder
  // isn't found (a first start); the sites to name come from the GPS positions the last scan found.
  let su = null;      // the open settings screen

  async function openSetup(first = false, msg = "") {
    let st;
    try { st = await api("api/setup"); } catch (err) { $("#scanInfo").textContent = `Settings: ${err.message}`; return; }
    su = {
      first, msg, busy: "", scanned: st.scanned, radius: st.site_radius_km,
      raw: { ...st.raw_dir }, processed: st.processed_dirs.map((p) => ({ ...p })), handle: st.handle,
      sites: st.sites.map((s) => ({ ...s, bortle: s.bortle ?? "", remove: false })),
      // the telescopes the last scan found; an unknown one gets empty fields to give it a profile
      // (one telescopes.yaml gives but PhotonLog can't use keeps what was readable, and says what is wrong)
      scopes: (st.telescopes || []).map((t) => (t.known ? { ...t } : {
        ...t, aperture_mm: t.aperture_mm ?? "", focal_mm: t.focal_mm ?? "", pixel_um: t.pixel_um ?? "",
        sensor_w: t.sensor_px?.[0] ?? "", sensor_h: t.sensor_px?.[1] ?? "", remove: false })),
      builtin: st.builtin_telescopes || [],
      choices: st.telescope_choices || [], main: st.main_telescope || "",
      // nights with no position: default_site, else the one site there was before a second is named
      ignoredPlaces: st.ignored_places || 0,
      defaultSite: st.default_site || (st.sites.filter((r) => r.key).length === 1 ? st.sites.find((r) => r.key).key : ""),
      // the PC's own time zone, which the altitude charts and the nights' dates use
      timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || st.timezone,
    };
    $("#setup").hidden = false;
    document.body.style.overflow = "hidden";
    renderSetup();
  }

  function closeSetup() {
    su = null;
    $("#setup").hidden = true;
    $("#setupBox").innerHTML = "";
    if ($("#modal").hidden && $("#poster").hidden) document.body.style.overflow = "";
  }

  const coord = (lat, lon) => `${Math.abs(lat).toFixed(2)}° ${lat >= 0 ? "N" : "S"} · ${Math.abs(lon).toFixed(2)}° ${lon >= 0 ? "E" : "W"}`;

  function folderNote(f, raw) {
    if (!f.text) return raw ? `<p class="su-note">Not set yet.</p>` : "";
    if (!f.found) return `<p class="su-note bad">✗ Not found: ${esc(f.path)}</p>`;
    return `<p class="su-note ${raw && f.check.startsWith("No ") ? "bad" : "good"}">${raw && f.check.startsWith("No ") ? "!" : "✓"} ${esc(f.path)}${raw && f.check ? ` · ${esc(f.check)}` : ""}</p>`;
  }

  const num = (v) => (v === null || v === undefined || v === "" ? "" : String(+(+v).toFixed(2)));
  function scopeRow(t, i, s) {
    const nights = [t.nights && `${t.nights} night${t.nights === 1 ? "" : "s"}`,
      t.wide_nights && `${t.wide_nights} wide-angle`].filter(Boolean).join(", ") || "no nights yet";
    if (t.known) {
      const main = s.many && t.name === s.main ? `<span class="su-tag">main</span>` : "";
      const optics = `${num(t.aperture_mm)} mm · ${num(t.focal_mm)} mm focal · ${num(t.pixel_um)} µm · ${t.sensor_px.join(" × ")} px`
        + (t.wide ? ` · wide ${num(t.wide.focal_mm)} mm` : "");
      return `<details class="su-scope"><summary>${main}<b>${esc(t.name)}</b><span class="su-scope-meta">${esc(t.source)} · ${esc(nights)}</span><span class="su-more">optics</span></summary>
        <div class="su-scope-optics">${esc(optics)}</div></details>`;
    }
    const problem = t.error ? `<p class="su-note bad">✗ ${esc(t.error)}</p>` : "";
    if (t.file_error) return `<div class="su-scope new">${problem}</div>`;
    if (t.remove) return `<div class="su-scope new off"><div class="su-scope-line"><b>${esc(t.model)}</b><span class="su-scope-meta">taken out of telescopes.yaml when you save</span></div></div>`;
    const field = (k, label, ph, step = "any") => `<label class="su-num"><span>${label}</span><input type="number" min="0" step="${step}" data-su-scope="${i}" data-k="${k}" value="${esc(t[k])}" placeholder="${ph}"></label>`;
    const head = t.added
      ? `<div class="su-scope-line"><input type="text" data-su-scope="${i}" data-k="model" value="${esc(t.model)}" placeholder="Model, as its files name it (e.g. RedCat51)" aria-label="Telescope model" spellcheck="false">
          <button class="ghost-btn" type="button" data-su-unscope="${i}">Remove</button></div>`
      : t.error ? `<div class="su-scope-line"><b>${esc(t.model)}</b><span class="su-scope-meta">in telescopes.yaml, left out · ${esc(nights)}</span>
          <button class="ghost-btn" type="button" data-su-dropscope="${i}">Remove</button></div>`
      : `<div class="su-scope-line"><b>${esc(t.model)}</b><span class="su-scope-meta">no optics yet · ${esc(nights)}</span>
          ${t.open ? "" : `<button class="ghost-btn" type="button" data-su-openscope="${i}">Add its optics</button>`}</div>`;
    const form = t.added || t.error || t.open ? `<div class="su-scope-form">
          <input type="text" data-su-scope="${i}" data-k="name" value="${esc(t.name)}" placeholder="Name on pages and cards" aria-label="Telescope name">
          ${field("aperture_mm", "Lens mm", "80")}${field("focal_mm", "Focal mm", "480")}${field("pixel_um", "Pixel µm", "3.76")}
          ${field("sensor_w", "Sensor px", "6248", "1")}<span class="su-x">×</span>${field("sensor_h", "", "4176", "1")}
        </div>` : "";
    return `<div class="su-scope new">${head}${problem}${form}</div>`;
  }

  // under a site: where its Bortle number comes from, typed by you or Clear Outside's estimate, and a way to ask again
  /** When a found place's nights were: "June 2026", or "June – December 2026". */
  function foundWhen(r) {
    const m = (d) => parseDay(d).toLocaleDateString("en", { month: "long", year: "numeric" });
    const a = m(r.first), b = m(r.last);
    return a === b ? a : `${a} – ${b}`;
  }

  // under a site being added or moved: a town or address, looked up on OpenStreetMap only when Find is pressed
  function findRow(r, i) {
    const pick = r.places?.length > 1 ? `<select data-su-place="${i}" aria-label="Places OpenStreetMap found">${r.places.map((p, j) =>
      `<option value="${j}"${j === r.placeIdx ? " selected" : ""}>${esc(p.label)}</option>`).join("")}</select>` : "";
    return `<div class="su-find">
        <input type="text" data-su-site="${i}" data-k="findText" value="${esc(r.findText || "")}" placeholder="Town or place, e.g. San Marcos, CA" aria-label="Town or place to find" spellcheck="false">
        <button class="ghost-btn" type="button" data-su-find="${i}"${r.finding ? " disabled" : ""}>${r.finding ? "Finding…" : "Find"}</button>
        ${pick}${r.findErr ? `<span class="bad">${esc(r.findErr)}</span>` : ""}
      </div>`;
  }

  /** A place OpenStreetMap found: its position, and its region where none is typed (or the last find put it there). */
  function usePlace(r, j) {
    const p = r.places[j];
    r.placeIdx = j;
    r.lat = p.lat; r.lon = p.lon;
    if (!String(r.region || "").trim() || r.region === r.foundRegion) r.region = r.foundRegion = p.region;
    r.estimate = null;                  // Clear Outside's estimate was for the old spot
    if (r.key) r.moved = true;
  }

  function bortleNote(r, i) {
    const e = r.estimate;
    const page = e ? `<a href="${esc(e.url)}" target="_blank" rel="noopener">Clear Outside</a>` : "Clear Outside";
    const said = r.bortle === "" || r.bortle === null ? (e ? `No number yet; ${page} estimates ${e.bortle} here.` : "")
      : !e ? "" : String(r.bortle) === String(e.bortle)
      ? `${page} estimates Bortle ${e.bortle} here (sky quality ${e.sqm} mag/arcsec²); type your own to change it.`
      : `Your own number; ${page} estimates ${e.bortle} here.`;
    const btn = r.looking ? `<span>Looking up…</span>`
      : `<button class="link-btn" type="button" data-su-bortle="${i}"${e ? "" : ` title="Sends this site's position to clearoutside.com"`}>${e ? "Use Clear Outside's estimate" : "Look up online"}</button>`;
    const showBtn = !e || String(r.bortle) !== String(e.bortle);
    return `<p class="su-bortle-note">${said || "Type the Bortle number, or look it up on Clear Outside."} ${showBtn ? btn : ""}${r.bortleErr ? ` <span class="bad">${esc(r.bortleErr)}</span>` : ""}</p>`;
  }

  function renderSetup() {
    if (!su) return;
    const s = su;
    // with more than one telescope in your files you pick the main one; with one, it is the main one
    const used = s.scopes.filter((t) => t.known && t.nights + t.wide_nights > 0);
    s.many = used.length > 1;
    if (used.length === 1) s.main = used[0].name;
    if (!s.choices.includes(s.main)) s.choices = [...s.choices, s.main];
    const named = s.sites.filter((r) => !r.remove && String(r.name || "").trim());   // sites a night with no position can go to
    const folder = (f, attrs, browseTitle, removable) => `<div class="su-folder">
        <input type="text" ${attrs} value="${esc(f.text)}" spellcheck="false" placeholder="C:\\…">
        <button class="ghost-btn" type="button" data-su-browse="${esc(browseTitle)}" ${attrs}>Browse…</button>
        ${removable ? `<button class="ghost-btn" type="button" data-su-unproc="${removable - 1}" title="Leave this folder out">Remove</button>` : ""}
      </div>`;
    const site = (r, i) => `<div class="su-site${r.remove || r.ignore ? " off" : ""}">
        <input type="text" data-su-site="${i}" data-k="name" value="${esc(r.name)}" placeholder="${r.key ? "" : "Name this place"}" aria-label="Site name">
        <input type="text" data-su-site="${i}" data-k="region" value="${esc(r.region)}" placeholder="Region, e.g. Bavaria, Germany" aria-label="Region printed on the cards">
        ${r.manual || r.moving ? `<span class="su-where su-latlon">
            <input type="number" step="any" min="-90" max="90" data-su-site="${i}" data-k="lat" value="${esc(r.lat)}" placeholder="Lat, e.g. 33.14" aria-label="Latitude (north positive)">
            <input type="number" step="any" min="-180" max="180" data-su-site="${i}" data-k="lon" value="${esc(r.lon)}" placeholder="Lon, e.g. -117.2" aria-label="Longitude (east positive, west negative)">
          </span>` : `<span class="su-where">${coord(r.lat, r.lon)}<small>${r.nights ? `${r.nights} night${r.nights === 1 ? "" : "s"}` : "no nights yet"}${r.key ? "" : " · new"}</small>${r.key ? `<button class="link-btn su-move" type="button" data-su-move="${i}">Change position</button>` : ""}</span>`}
        <label class="su-bortle"><span>Bortle</span><input type="number" min="1" max="9" step="1" data-su-site="${i}" data-k="bortle" value="${esc(r.bortle)}"></label>
        ${r.manual ? `<button class="ghost-btn" type="button" data-su-unsite="${i}">Remove</button>` : r.key ? `<label class="su-remove"><input type="checkbox" data-su-site="${i}" data-k="remove"${r.remove ? " checked" : ""}> Remove</label>`
          : `<button class="ghost-btn" type="button" data-su-ignore="${i}" title="Leave this place out of the list for good">${r.ignore ? "Undo" : "Not a site"}</button>`}
        ${!r.key && !r.manual ? `<p class="su-bortle-note">${r.ignore ? "Left out of this list when you save."
          : `Found in your photos (${r.nights} night${r.nights === 1 ? "" : "s"}${r.first ? `, ${foundWhen(r)}` : ""}). Name it to keep it as a site, or leave it blank.`}</p>` : ""}
        ${r.manual || r.moving ? findRow(r, i) : ""}
        ${r.ignore ? "" : bortleNote(r, i)}
      </div>`;
    $("#setupBox").innerHTML = `
      <div class="modal-head">
        <div><h2 class="modal-title">${s.first ? "Set up PhotonLog" : "Settings"}</h2>
          <div class="modal-sub">Where your files are · where you observe</div></div>
        <button class="icon-btn" type="button" data-su-close aria-label="Close"${s.busy ? " disabled" : ""}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M6 6l12 12M18 6L6 18"/></svg></button>
      </div>
      <div class="su-body">
        ${s.msg ? `<p class="su-msg">${esc(s.msg)}</p>` : ""}
        <section class="pc-sec"><h4>1 · Your telescope's folder</h4>
          <p class="pc-hint">The folder you copy off the scope, as it is: a Seestar's (with <code>M 31</code>, <code>M 31_sub</code> and so on inside) or a Dwarf's <code>Astronomy</code> folder.</p>
          ${folder(s.raw, 'data-su-raw', "Pick the folder you copy off your telescope")}
          ${folderNote(s.raw, true)}</section>
        <section class="pc-sec"><h4>2 · Your processed images</h4>
          <p class="pc-hint">Where your finished pictures are (looked through with every folder inside). Each image is matched to its target by the catalog number in its name, such as <code>M31_…</code> or <code>NGC7331_…</code>.</p>
          ${s.processed.map((p, i) => folder(p, `data-su-proc="${i}"`, "Pick a folder of processed images", i + 1) + folderNote(p, false)).join("")}
          <div><button class="ghost-btn" type="button" data-su-addproc>+ Add a folder</button></div></section>
        <section class="pc-sec"><h4>3 · Where you observe</h4>
          <p class="pc-hint">A Seestar writes its GPS position into every file, so the places it has been are listed here: name each one to make it a site. The name is only for you; the cards print the <b>region</b> (a broad place such as "Bavaria, Germany", never the name or the position) and the <b>Bortle</b> number, how dark the sky is, from 1 (darkest) to 9 (inner city). Don't know it? <b>Look up online</b> under a site asks Clear Outside for its estimate; this sends that site's position to clearoutside.com, and only when you press it. A night counts for a site within ${esc(String(s.radius))} km of it.</p>
          <p class="pc-hint">A Dwarf puts its position only in each run's <code>stacked.jpg</code>, and only when Location is on in the DWARFLAB app (Settings → Location). Nights with no position go to your only site, or to the one you pick below. You can also add a site by hand, or change a site's position: type its latitude and longitude, or a town and press <b>Find</b>, which asks OpenStreetMap for its position and region (it sends only what you typed, and only when you press it).</p>
          ${s.sites.length ? `<div class="su-sites">${s.sites.map(site).join("")}</div>` : ""}
          ${named.length > 1 ? `<label class="pc-field su-main"><span class="pc-k">Nights with no position go to</span>
            <select data-su-defsite><option value="">No site</option>${named.map((r) => `<option value="${esc(r.key || r.name)}"${(r.key || r.name) === s.defaultSite ? " selected" : ""}>${esc(r.name)}</option>`).join("")}</select></label>` : ""}
          ${!s.sites.some((r) => !r.key) ? `<p class="pc-hint">${s.scanned ? "Every place your telescope's files give is a site already." : "Once your folder is set and scanned, the places a Seestar has been show up here to name."}</p>` : ""}
          <div><button class="ghost-btn" type="button" data-su-addsite>+ Add a site</button></div>
          ${s.ignoredPlaces ? `<p class="pc-hint">${s.showIgnored ? `The ${s.ignoredPlaces} place${s.ignoredPlaces === 1 ? "" : "s"} you marked "Not a site" come back when you save.`
            : `${s.ignoredPlaces} place${s.ignoredPlaces === 1 ? "" : "s"} marked "Not a site". <button class="link-btn" type="button" data-su-showignored>Show again</button>`}</p>` : ""}
          <p class="pc-hint">Time zone: <b>${esc(s.timezone)}</b> (this computer's).</p></section>
        <section class="pc-sec"><h4>4 · Your telescopes</h4>
          <p class="pc-hint">The telescopes your files name, and the optics used for plate solving and the cards. Click one to see them.</p>
          ${s.scopes.length ? `<div class="su-scopes">${s.scopes.map((t, i) => scopeRow(t, i, s)).join("")}</div>`
            : `<p class="pc-hint">${s.scanned ? "The last scan found no telescope named in your files." : "Once your folder is scanned, the telescopes your files name show up here."}</p>`}
          ${s.many ? `<label class="pc-field su-main"><span class="pc-k">Main telescope, named at the top of the page</span>
            <select data-su-main>${s.choices.map((n) => `<option${n === s.main ? " selected" : ""}>${esc(n)}</option>`).join("")}</select></label>` : ""}
          <div><button class="link-btn su-addscope" type="button" data-su-addscope>+ Add a telescope by hand</button></div></section>
        <section class="pc-sec"><h4>5 · Your Instagram name <small>optional</small></h4>
          <label class="pc-field"><span class="pc-k">Printed faintly on your videos; leave it empty for none.</span>
            <input type="text" data-su-handle value="${esc(s.handle)}" placeholder="@yourname" spellcheck="false"></label></section>
      </div>
      <div class="su-foot">
        <span class="su-err">${s.err ? esc(s.err) : s.busy ? esc(s.busy) : ""}</span>
        <button class="ghost-btn primary" type="button" data-su-save${s.busy ? " disabled" : ""}>${s.busy ? "Saving…" : "Save and scan"}</button>
      </div>`;
  }

  async function findPlace(r) {
    r.finding = true; r.findErr = ""; renderSetup();
    try {
      const j = await api(`api/setup/place?${new URLSearchParams({ q: r.findText || "" })}`);
      r.places = j.places; usePlace(r, 0);
    } catch (err) { r.findErr = err.message; r.places = null; }
    r.finding = false; renderSetup();
  }

  async function checkFolder(f) {
    try { Object.assign(f, await api(`api/setup/check?${new URLSearchParams({ path: f.text })}`)); } catch { /* keep the old note */ }
  }

  async function saveSetup() {
    const s = su;
    s.busy = "Saving, then reading your folders (a minute or two the first time)…";
    s.err = "";
    renderSetup();
    try {
      await api("api/setup", {
        raw_dir: s.raw.text, processed_dirs: s.processed.map((p) => p.text), handle: s.handle, timezone: s.timezone,
        sites: s.sites.map(({ key, name, region, bortle, lat, lon, remove, moved, ignore }) => ({ key, name, region, bortle, lat, lon, remove, moved: !!moved, ignore: !!ignore })),
        show_ignored: !!s.showIgnored,
        main_telescope: s.main, default_site: s.defaultSite,
        telescopes: s.scopes.filter((t) => !t.known && !t.file_error).map((t) => ({
          model: t.model, remove: t.remove, name: t.name, aperture_mm: t.aperture_mm, focal_mm: t.focal_mm, pixel_um: t.pixel_um,
          sensor_px: t.sensor_w === "" && t.sensor_h === "" ? null : [t.sensor_w, t.sensor_h],
        })),
      });
    } catch (err) {
      if (su !== s) return;
      s.busy = "";
      s.err = err.message;
      renderSetup();
      return;
    }
    const first = s.first;
    closeSetup();
    await load();
    // a first start: the scan has just found where a Seestar was, so the places to name are there now
    if (first) {
      const st = await api("api/setup").catch(() => null);
      if (st?.sites.some((r) => !r.key)) openSetup(false, "Your folders are read. Now name the places your telescope has been, then Save once more.");
    }
  }

  $("#setupBtn").addEventListener("click", () => openSetup());
  $("#setup").addEventListener("click", async (e) => {
    if (!su) return;
    if (e.target === e.currentTarget || e.target.closest("[data-su-close]")) { if (!su.busy) closeSetup(); return; }
    const browse = e.target.closest("[data-su-browse]");
    if (browse) {
      const f = browse.hasAttribute("data-su-raw") ? su.raw : su.processed[+browse.dataset.suProc];
      browse.disabled = true;
      try {
        const r = await api("api/setup/pick", { title: browse.dataset.suBrowse, start: f.text || su.raw.text });
        if (r.path) { f.text = r.path; await checkFolder(f); }
      } catch (err) { su.err = err.message; }
      renderSetup();
      return;
    }
    const ign = e.target.closest("[data-su-ignore]");
    if (ign) { const r = su.sites[+ign.dataset.suIgnore]; r.ignore = !r.ignore; renderSetup(); return; }
    if (e.target.closest("[data-su-showignored]")) { su.showIgnored = true; renderSetup(); return; }
    const move = e.target.closest("[data-su-move]");
    if (move) { su.sites[+move.dataset.suMove].moving = true; renderSetup(); return; }
    const find = e.target.closest("[data-su-find]");
    if (find) { await findPlace(su.sites[+find.dataset.suFind]); return; }
    const look = e.target.closest("[data-su-bortle]");
    if (look) {
      const r = su.sites[+look.dataset.suBortle];
      if (r.estimate) { r.bortle = r.estimate.bortle; renderSetup(); return; }
      r.looking = true; r.bortleErr = ""; renderSetup();
      try {
        const j = await api(`api/setup/bortle?${new URLSearchParams({ lat: r.lat, lon: r.lon })}`);
        r.estimate = j.estimate; r.bortle = j.estimate.bortle;
      } catch (err) { r.bortleErr = err.message; }
      r.looking = false; renderSetup();
      return;
    }
    if (e.target.closest("[data-su-addproc]")) { su.processed.push({ text: "", path: "", found: false }); renderSetup(); return; }
    if (e.target.closest("[data-su-addsite]")) {
      su.sites.push({ key: null, name: "", region: "", bortle: "", lat: "", lon: "", nights: 0, remove: false, manual: true });
      renderSetup();
      return;
    }
    const unsite = e.target.closest("[data-su-unsite]");
    if (unsite) { su.sites.splice(+unsite.dataset.suUnsite, 1); renderSetup(); return; }
    if (e.target.closest("[data-su-addscope]")) {
      su.scopes.push({ model: "", name: "", known: false, added: true, nights: 0, wide_nights: 0, aperture_mm: "", focal_mm: "", pixel_um: "", sensor_w: "", sensor_h: "" });
      renderSetup();
      return;
    }
    const drop = e.target.closest("[data-su-dropscope]");
    if (drop) { su.scopes[+drop.dataset.suDropscope].remove = true; renderSetup(); return; }
    const opn = e.target.closest("[data-su-openscope]");
    if (opn) { su.scopes[+opn.dataset.suOpenscope].open = true; renderSetup(); return; }
    const unscope = e.target.closest("[data-su-unscope]");
    if (unscope) { su.scopes.splice(+unscope.dataset.suUnscope, 1); renderSetup(); return; }
    const un = e.target.closest("[data-su-unproc]");
    if (un) { su.processed.splice(+un.dataset.suUnproc, 1); renderSetup(); return; }
    if (e.target.closest("[data-su-save]") && !su.busy) saveSetup();
  });
  // Enter in the town box is Find
  $("#setup").addEventListener("keydown", (e) => {
    if (su && e.key === "Enter" && e.target.matches('[data-su-site][data-k="findText"]')) {
      e.preventDefault();
      findPlace(su.sites[+e.target.dataset.suSite]);
    }
  });
  // a site named or renamed: the "Nights with no position go to" list follows once the field is left
  $("#setup").addEventListener("change", (e) => { if (su && e.target.matches('[data-su-site][data-k="name"]')) renderSetup(); });
  // typing only updates what Save sends; a folder is checked when its field is left
  // a Bortle number typed in: the note under it says whose it is once the field is left
  $("#setup").addEventListener("change", (e) => { if (su && e.target.matches('[data-su-site][data-k="bortle"]')) renderSetup(); });
  $("#setup").addEventListener("input", (e) => {
    if (!su) return;
    const el = e.target;
    if (el.matches("[data-su-raw]")) su.raw.text = el.value;
    else if (el.matches("[data-su-proc]")) su.processed[+el.dataset.suProc].text = el.value;
    else if (el.matches("[data-su-handle]")) su.handle = el.value;
    else if (el.matches("[data-su-main]")) su.main = el.value;
    else if (el.matches("[data-su-defsite]")) su.defaultSite = el.value;
    else if (el.matches("[data-su-scope]")) su.scopes[+el.dataset.suScope][el.dataset.k] = el.value;
    else if (el.matches("[data-su-place]")) { usePlace(su.sites[+el.dataset.suPlace], +el.value); renderSetup(); }
    else if (el.matches("[data-su-site]")) {
      const r = su.sites[+el.dataset.suSite];
      r[el.dataset.k] = el.type === "checkbox" ? el.checked : el.value;
      if (r.key && (el.dataset.k === "lat" || el.dataset.k === "lon")) { r.moved = true; r.estimate = null; }
      if (el.type === "checkbox") renderSetup();
    }
  });
  $("#setup").addEventListener("change", async (e) => {
    if (!su || !e.target.matches("input[type=text][data-su-raw], input[type=text][data-su-proc]")) return;
    const f = e.target.matches("[data-su-raw]") ? su.raw : su.processed[+e.target.dataset.suProc];
    await checkFolder(f);
    renderSetup();
  });

  let raf = 0;
  new ResizeObserver(() => { cancelAnimationFrame(raf); raf = requestAnimationFrame(() => DATA && drawChart()); }).observe($("#cumStage"));

  drawStarfield();
  load().then(() => {
    api("api/setup").then((st) => { trash = st.trash || trash; if (st.needs_setup) openSetup(true); }).catch(() => {});    // a first start
    watchJobs();                      // a render still going from before the page was opened
    const m = location.hash.match(/^#t=(.+)$/);
    if (m) openTarget(decodeURIComponent(m[1]));
  }).catch((err) => {
    $("#view-targets").innerHTML = `<div class="empty-state">Could not load the data (${esc(err.message)}).<br>Start the page with <code>python -m photonlog</code>.</div>`;
    api("api/setup").then((st) => { trash = st.trash || trash; if (st.needs_setup) openSetup(true); }).catch(() => {});
  });
})();
