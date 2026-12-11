// PhotonLog on the phone, to look at only: the targets, each one's processed images (the ★ one first, the rest
// newest first), the facts, the cards and the videos, the stats, from data.js (photonlog/web/phone.py), served live by
// the PC (web/share.py). Nothing is changed here, except Make on the PC, and Delete on a card or video full screen.
(() => {
  const D = self.PHOTONLOG;
  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const nf0 = new Intl.NumberFormat(undefined, { maximumFractionDigits: 0 });
  const nf1 = new Intl.NumberFormat(undefined, { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  const dur = (h) => (h >= 1 ? `${nf1.format(h)} h` : `${Math.max(1, Math.round(h * 60))} min`);
  const day = (d) => new Date(`${d}T12:00`).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
  const T = Object.fromEntries(D.targets.map((t) => [t.key, t]));
  const asOf = "live from the PC";
  let query = "";
  let sel = 0, shown = null;                   // the version shown large, on the target page `shown`
  // the language of the cards and videos (English or Español): the last one chosen, kept on this phone; else the
  // phone's own, English when there is nothing in it
  let lang = (() => { try { return localStorage.getItem("photonlog.lang"); } catch { return null; } })()
    || (navigator.language || "").slice(0, 2);
  function setLang(l) {
    lang = l;
    try { localStorage.setItem("photonlog.lang", l); } catch { /* private window: this time only */ }
  }
  const LANG = { en: "English", es: "Español" };

  $("#brand").textContent = D.title || "PhotonLog";

  // ---------- the targets ----------
  function listHtml() {
    const q = query.trim().toLowerCase();
    const shown = D.targets.filter((t) => !t.parent && (!q || [t.name, t.id, t.detail, t.constellation].join(" ").toLowerCase().includes(q)));
    return `<div class="eyebrow">${esc(D.eyebrow)}</div><h1>${esc(D.title)}</h1>
      <p class="sub">${shown.length} targets · ${esc(asOf)}</p>
      ${D.live ? `<a class="solar uni" href="universe.html"><b>Universe</b><small>Your targets in 3-D, at their real distances</small></a>` : ""}
      ${D.solar && !D.live ? `<a class="solar" href="solar.html"><b>Solar System</b><small>${esc(D.solar)}</small></a>` : ""}
      ${D.stats?.sessions.length ? `<a class="solar st" href="#stats"><b>Stats</b><small>${statsLine()}</small></a>` : ""}
      <input class="search" id="search" type="search" placeholder="Search: M31, nebula, Cassiopeia…" value="${esc(query)}">
      <div class="grid">${shown.map(tileHtml).join("")}</div>`;
  }
  const tileHtml = (t) => `<a class="tile" href="#t=${encodeURIComponent(t.key)}">
      <img src="${t.hero}" alt="" loading="lazy"><div><b>${esc(t.name)}</b>
      <small>${esc([t.name !== t.id ? t.id : "", t.detail].filter(Boolean).join(" · "))}</small>
      <small>${t.hours ? `${dur(t.hours)} · ${t.nights} night${t.nights === 1 ? "" : "s"}` : ""}</small></div></a>`;

  // ---------- stats ----------
  // The PC's Stats tab (web/static/app.js renderStats, all years and filters) in one column: the summary first. No
  // hover here: a tap on a column or a bar shows what the PC's tooltip says, under its chart; a target's bar opens it.
  const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const MONTH = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  const CAT_COLOR = { "Galaxy": "#a484b4", "Emission Nebula": "#c47b74", "Reflection Nebula": "#72968a", "Planetary Nebula": "#6f9fc4",
    "Dark Nebula": "#8e9698", "Supernova Remnant": "#d98f5a", "Star Cluster": "#B2914F", "Star": "#e8d9a8", "Solar System": "#d4a843",
    "Satellite": "#9fb4cc", "Wide Field": "#7f8fb8", "Other": "#97a1a1" };
  const hrs = (sec) => nf1.format(sec / 3600);
  const fmtLy = (ly) => (ly >= 1e9 ? `${nf1.format(ly / 1e9)} Gly` : ly >= 1e6 ? `${nf0.format(ly / 1e6)} Mly` : ly >= 1e4 ? `${nf0.format(ly / 1e3)} kly` : `${nf0.format(ly)} ly`);
  const lightAge = (ly) => (ly >= 1e9 ? `${nf1.format(ly / 1e9)} billion years` : ly >= 1e6 ? `${nf0.format(ly / 1e6)} million years` : `${nf0.format(ly)} years`);
  const LADDER = [["Under 1,000 ly", "next door", 0, 1e3], ["1 – 100 kly", "in the Milky Way", 1e3, 1e5],
    ["100 kly – 3 Mly", "Local Group", 1e5, 3e6], ["3 – 100 Mly", "nearby galaxies", 3e6, 1e8],
    ["100 – 1,000 Mly", "far galaxies", 1e8, 1e9], ["Over 1 Gly", "deep field", 1e9, Infinity]];
  const sizeArcmin = (t) => {
    const sides = [...String(t.size || "").matchAll(/([\d.]+)\s*([′″])/g)].map((m) => +m[1] / (m[2] === "″" ? 60 : 1));
    return sides.length ? Math.max(...sides) : null;
  };
  const sessions = () => (D.stats?.sessions || []).map(([target, date, seconds, frames, site, telescope, filters, exposures]) =>
    ({ target, date, seconds, frames, site, telescope, filters, exposures }));
  function statsLine() {
    const ss = sessions(), sec = ss.reduce((n, s) => n + s.seconds, 0), nights = new Set(ss.map((s) => s.date)).size;
    return `${hrs(sec)} h over ${nf0.format(nights)} night${nights === 1 ? "" : "s"} · ${nf0.format(new Set(ss.map((s) => s.target)).size)} targets · records, distances`;
  }
  function bars(rows, value, max) {
    const top = max ?? Math.max(...rows.map((r) => r.value), 1e-9);
    return `<div class="bars">${rows.map((r) => {
      const inner = `<span class="bar-name">${r.dot ? `<i class="dot" style="background:${r.dot}"></i>` : ""}<span>${esc(r.name)}</span>${r.note ? ` <small>${esc(r.note)}</small>` : ""}</span>
        <span class="bar-val">${value(r)}</span><span class="bar-track"><span style="width:${Math.max(0.5, (r.value / top) * 100).toFixed(1)}%"></span></span>`;
      return r.key && T[r.key] ? `<a class="bar-row" href="#t=${encodeURIComponent(r.key)}">${inner}</a>`
        : `<div class="bar-row"${r.tip ? ` data-tip="${esc(r.tip)}"` : ""}>${inner}</div>`;
    }).join("")}</div>`;
  }
  function cols(list) {
    const top = Math.max(...list.map((c) => c.value), 1e-9), vals = list.length <= 16;
    return `<div class="cols${vals ? "" : " many"}">${list.map((c) => `<button type="button" class="col" data-tip="${esc(c.tip)}">
        ${vals ? `<span class="col-val">${c.value ? c.label2 : ""}</span>` : ""}
        <span class="col-bar${c.value ? "" : " zero"}" style="height:${((c.value / top) * 100).toFixed(1)}%"></span>
        <span class="col-lbl">${esc(c.label)}</span><span class="col-mon">${esc(c.month || "")}</span></button>`).join("")}</div>`;
  }
  const card = (title, body, small) => `<section class="st-card"><h3>${title}${small ? ` <small>${small}</small>` : ""}</h3>${body}<p class="st-tip" hidden></p></section>`;
  function statsHtml() {
    const ss = sessions(), ST = D.stats.targets, sites = D.stats.sites;
    const name = (k) => ST[k]?.name || k;
    const totalSec = ss.reduce((n, s) => n + s.seconds, 0), totalFrames = ss.reduce((n, s) => n + s.frames, 0);
    const nights = new Set(ss.map((s) => s.date));
    const agg = {};
    for (const s of ss) {
      const a = agg[s.target] ||= { seconds: 0, frames: 0, nights: new Set() };
      a.seconds += s.seconds; a.frames += s.frames; a.nights.add(s.date);
    }
    const keys = Object.keys(agg);
    const summary = [[hrs(totalSec), "Total hours"], [nf0.format(nights.size), "Nights"], [nf0.format(ss.length), "Sessions"],
      [nf0.format(totalFrames), "Subframes"], [nf0.format(keys.length), "Targets"], [nights.size ? nf1.format(totalSec / 3600 / nights.size) : "—", "Hours per night"]];

    // hours over time: by calendar month once there are a few months, by night before that (as the PC)
    let time;
    if (new Set(ss.map((s) => s.date.slice(0, 7))).size >= 4) {
      const sec = Array(12).fill(0), nn = Array.from({ length: 12 }, () => new Set());
      for (const s of ss) { const m = +s.date.slice(5, 7) - 1; sec[m] += s.seconds; nn[m].add(s.date); }
      time = card("Hours by month", cols(sec.map((v, i) => ({ value: v, label: MON[i], label2: nf0.format(v / 3600),
        tip: `${MONTH[i]}: ${hrs(v)} h · ${nn[i].size} night${nn[i].size === 1 ? "" : "s"}` }))), "all years");
    } else {
      const by = new Map();
      for (const s of ss) { const n = by.get(s.date) || { sec: 0, names: [] }; n.sec += s.seconds; n.names.push(name(s.target)); by.set(s.date, n); }
      // the day under each night, its month under the first night of each month (a phone has no room for "Sep 14")
      time = card("Hours by night", cols([...by.entries()].sort().map(([d, n], i, all) => ({ value: n.sec, label: String(+d.slice(8, 10)),
        month: !i || all[i - 1][0].slice(0, 7) !== d.slice(0, 7) ? MON[+d.slice(5, 7) - 1] : "", label2: nf1.format(n.sec / 3600),
        tip: `${day(d)}: ${dur(n.sec / 3600)} · ${n.names.join(", ")}` }))));
    }
    const top = Object.entries(agg).sort((a, b) => b[1].seconds - a[1].seconds).slice(0, 10).map(([k, a]) => ({
      key: k, name: name(k), value: a.seconds, note: ST[k] && ST[k].id !== ST[k].name ? ST[k].id : "" }));
    const byCat = new Map();
    for (const s of ss) { const c = ST[s.target]?.category || "Other"; byCat.set(c, (byCat.get(c) || 0) + s.seconds); }
    const pct = new Intl.NumberFormat(undefined, { style: "percent", minimumFractionDigits: 1, maximumFractionDigits: 1 });
    const cats = [...byCat.entries()].sort((a, b) => b[1] - a[1]).map(([c, v]) => ({ name: c, value: v, dot: CAT_COLOR[c] || "#97a1a1",
      tip: `${c}: ${hrs(v)} h` }));
    const equip = new Map(), filt = new Map(), place = new Map(), exps = new Map();
    for (const s of ss) {
      if (s.telescope) equip.set(s.telescope, (equip.get(s.telescope) || 0) + s.seconds);
      for (const [f, v] of s.filters) filt.set(f, (filt.get(f) || 0) + v);
      const k = s.site || "unknown", p = place.get(k) || { sec: 0, nights: new Set() };
      p.sec += s.seconds; p.nights.add(s.date); place.set(k, p);
      for (const [e, fr] of s.exposures) exps.set(e, (exps.get(e) || 0) + fr);
    }
    const kv = (m) => [...m.entries()].sort((a, b) => b[1] - a[1]).map(([n, value]) => ({ name: n, value, tip: `${n}: ${hrs(value)} h` }));
    const h = (r) => `${hrs(r.value)} h`;
    const siteName = (k) => (k === "unknown" ? "No GPS position" : sites[k]?.name || k);

    // how far, how small, how faint: every target with nights and the crops shown from them
    const all = Object.entries(ST).map(([key, t]) => ({ key, ...t }));
    const withDist = all.filter((t) => t.distance_ly > 0), far = [...withDist].sort((a, b) => b.distance_ly - a.distance_ly);
    let dist = "";
    if (far.length) {
      const near = far.at(-1);
      const small = all.map((t) => [t, sizeArcmin(t)]).filter(([, s]) => s).sort((a, b) => a[1] - b[1])[0];
      const faint = all.map((t) => [t, parseFloat(t.magnitude)]).filter(([, m]) => !isNaN(m)).sort((a, b) => b[1] - a[1])[0];
      const rec = (label, t, value, sub) => { const inner = `<span class="summary-key">${label}</span><span class="summary-val">${esc(value)}</span>
          <span class="rec-name">${esc(t.name)}</span><span class="rec-sub">${esc(sub)}</span>`;
        return T[t.key] ? `<a class="record" href="#t=${encodeURIComponent(t.key)}">${inner}</a>` : `<div class="record">${inner}</div>`; };
      const solved = all.filter((t) => t.from).length, noDist = all.length - withDist.length;
      dist = card("Records", `<div class="records">${[
        rec("Farthest", far[0], fmtLy(far[0].distance_ly), `light left ${lightAge(far[0].distance_ly)} ago`),
        rec("Nearest", near, fmtLy(near.distance_ly), `light left ${lightAge(near.distance_ly)} ago`),
        small ? rec("Smallest on the sky", small[0], small[0].size, [small[0].category, small[0].distance].filter(Boolean).join(" · ")) : "",
        faint ? rec("Faintest", faint[0], `mag ${nf1.format(faint[1])}`, faint[0].category || "") : ""].join("")}</div>`,
        `${all.length} targets${solved ? ` · ${solved} found in plate-solved frames` : ""}`)
        + card("Distance ladder", bars(LADDER.map(([n, note, lo, hi]) => {
          const here = withDist.filter((t) => t.distance_ly >= lo && t.distance_ly < hi).sort((a, b) => a.distance_ly - b.distance_ly);
          return { name: n, note, value: here.length, tip: `${n} · ${note}: ${here.length ? here.map((t) => t.name).join(", ") : "none"}` };
        }), (r) => nf0.format(r.value)) + (noDist ? `<p class="st-foot">${noDist} without a catalogue distance, left out.</p>` : ""), "targets per range")
        + card("Farthest ten", bars(far.slice(0, 10).map((t) => ({ key: t.key, name: t.name, value: t.distance_ly,
          note: [t.id !== t.name ? t.id : null, t.from ? `from ${t.from}` : null].filter(Boolean).join(" · "),
          tip: `${t.name}: ${t.distance} · light left ${lightAge(t.distance_ly)} ago` })), (r) => fmtLy(r.value)), "light-years away");
    }
    return `<div class="eyebrow">${esc(D.eyebrow)}</div><h1>Stats</h1>
      <p class="sub">${nf0.format(ss.length)} sessions · ${nf0.format(keys.length)} targets · ${esc(asOf)}</p>
      ${card("Summary", `<div class="summary">${summary.map(([v, k]) => `<div><span class="summary-val">${v}</span><span class="summary-key">${k}</span></div>`).join("")}</div>`)}
      ${time}
      ${card("Top targets", bars(top, h))}
      ${card("Object types", bars(cats, (r) => pct.format(totalSec ? r.value / totalSec : 0)), "share of hours")}
      ${dist}
      ${card("Locations", bars([...place.entries()].sort((a, b) => b[1].sec - a[1].sec).map(([k, p]) => ({ name: siteName(k), value: p.sec,
        note: sites[k]?.bortle ? `Bortle ${sites[k].bortle}` : "", tip: `${siteName(k)}: ${hrs(p.sec)} h · ${p.nights.size} night${p.nights.size === 1 ? "" : "s"}` })), h))}
      ${card("Optics", bars(kv(equip), h))}
      ${filt.size ? card("Filters", bars(kv(filt), h)) : ""}
      ${exps.size ? card("Sub exposures", bars([...exps.entries()].sort((a, b) => a[0] - b[0]).map(([e, fr]) => ({ name: `${e} s`, value: fr,
        tip: `${e} s subs: ${nf0.format(fr)} frames · ${hrs(fr * e)} h` })), (r) => `${nf0.format(r.value)} fr`)) : ""}
      <p class="foot">Counted on the PC with PhotonLog · ${esc(asOf)}</p>`;
  }

  // ---------- one target ----------
  function targetHtml(t) {
    const facts = [["Type", t.detail], ["Constellation", t.constellation], ["Distance", t.distance], ["Size", t.size],
      ["Magnitude", t.magnitude], ["Imaged", t.hours ? `${dur(t.hours)} over ${t.nights} night${t.nights === 1 ? "" : "s"}` : null]].filter(([, v]) => v);
    const crops = D.targets.filter((c) => c.parent === t.key);
    const parent = t.parent && T[t.parent];
    const line = [t.detail, t.hours ? `${dur(t.hours)} over ${t.nights} night${t.nights === 1 ? "" : "s"}` : null].filter(Boolean).join(" · ");
    // one version large (the hero first: phone.py puts it first), the others a row to swipe; its cards and videos
    // under the row follow the one shown
    return `<div class="eyebrow">${esc([t.id !== t.name ? t.id : "", t.category].filter(Boolean).join(" · "))}</div>
      <h1>${esc(t.name)}</h1>
      <p class="sub">${esc(line)}</p>
      ${parent ? `<p class="sub">Cut from the frame of <a href="#t=${encodeURIComponent(parent.key)}">${esc(parent.name)}</a></p>` : ""}
      <div id="verPic">${picHtml(t)}</div>
      ${t.versions.length > 1 ? `<div class="label">Versions · ${t.versions.length}</div>
        <div class="strip vers">${t.versions.map((v, i) => `<button type="button" class="${i === sel ? "on" : ""}" data-sel="${i}">
          <img src="${v.card || v.large}" alt="" loading="lazy">${v.star ? `<span class="star" aria-label="Picked">★</span>` : ""}
          <small>${esc(v.detail)}</small></button>`).join("")}</div>` : ""}
      <div id="verMore">${moreHtml(t)}</div>
      <details class="more"><summary>Facts</summary>
        <dl class="facts">${facts.map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join("")}</dl>
        ${t.fact ? `<p class="fact">${esc(t.fact)}</p>` : ""}</details>
      ${crops.length ? `<div class="label">Cut from this frame · ${crops.length}</div><div class="grid crops">${crops.map(tileHtml).join("")}</div>` : ""}
      <p class="foot">Made on the PC with PhotonLog · ${esc(asOf)}</p>`;
  }
  function picHtml(t) {
    const v = t.versions[sel];
    const what = { final: "Processed", crop: "Crop", stack: "Onboard stack", photo: "Photo" }[v.kind] || v.kind;
    const sub = [what, day(v.date), v.hours ? dur(v.hours) : null, v.frames ? `${nf0.format(v.frames)} subs` : null,
      v.nights > 1 ? `${v.nights} nights` : null].filter(Boolean).join(" · ");
    const copies = v.copies.length ? `<div class="seg" role="group">${[{ what: "As made", large: v.large }, ...v.copies].map((c, k) =>
      `<button type="button" class="${k ? "" : "on"}" data-pic data-src="${c.large}">${esc(c.what)}</button>`).join("")}</div>` : "";
    // the lighter copy on the page, the large one (data-large) full screen
    return `<button class="pic" type="button" data-view><img id="pic" src="${v.mid || v.large}" data-large="${v.large}" alt="${esc(`${t.name}, ${v.detail}`)}"></button>
      <p class="vcap">${v.star ? `<span class="star">★</span> ` : ""}<b>${esc(v.detail)}</b> · ${esc(sub)}</p>${copies}
      ${v.solve ? `<button type="button" class="ps-open" data-solve><svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6"><circle cx="10" cy="10" r="6.5"/><circle cx="10" cy="10" r="1.6"/><path d="M10 1v3M10 16v3M1 10h3M16 10h3"/></svg>Explore · what's in it</button>` : ""}`;
  }
  const RATIO = { reel: "9 / 16", feed34: "3 / 4", feed: "4 / 5" };
  /** A version's cards in one language: each card in the chosen one, else in the one it was made in (English first). */
  function cardsShown(v) {
    const by = {};
    for (const c of v.cards) (by[c.card] ||= []).push(c);
    return Object.values(by).map((cs) => cs.find((c) => c.lang === lang) || cs[0]);
  }
  function moreHtml(t) {
    const v = t.versions[sel], cards = cardsShown(v), langs = [...new Set(v.cards.map((c) => c.lang))];
    const on = langs.includes(lang) ? lang : langs[0];
    return `${cards.length ? `<div class="label row">Cards · ${cards.length}${langs.length > 1 ? `<span class="seg mini" role="group">${langs.map((l) =>
          `<button type="button" class="${l === on ? "on" : ""}" data-clang="${l}">${LANG[l] || l}</button>`).join("")}</span>` : ""}</div>
        <div class="strip">${cards.map((c, k) => `<button type="button" data-card="${k}"><img src="${c.src}" alt="" loading="lazy"></button>`).join("")}</div>` : ""}
      ${v.videos.length ? `<div class="label">Videos · ${v.videos.length}</div>
        <div class="strip vids">${v.videos.map((x, k) => `<div class="vt">
          <button type="button" data-video="${k}" style="aspect-ratio: ${RATIO[x.fmt] || "9 / 16"}" aria-label="Play ${esc(x.what)}">
            ${x.poster ? `<img src="${x.poster}" alt="" loading="lazy">` : ""}<span class="play"><i></i></span></button>
          <small>${esc(x.what)}</small>${x.langs.length > 1 ? `<span class="langs">${x.langs.map((l) => l.lang.toUpperCase()).join(" · ")}</span>` : ""}
        </div>`).join("")}</div>` : ""}
      ${surveyHtml(t, v)}
      ${D.live && ["final", "crop"].includes(v.kind) ? `<div class="label row">Make on the PC<span class="seg mini" role="group">
          <button type="button" data-make="cards">Cards</button><button type="button" data-make="video">Video</button></span></div>
        <div id="makeQ">${queueHtml()}</div>` : ""}`;
  }

  // ---------- next to other telescopes ----------
  // The same field from a sky survey, the Legacy Surveys, Hubble or Webb, lined up star for star by the plate solve:
  // the ones the PC page looked up (photonlog/web/phone.py _survey), each with its credit printed under it and in
  // the viewer. Else, in a row of its own, their close-up of the target beside the same piece of your photo.
  function skyItems(t, v) {
    const s = v.survey, cap = (p) => `${p.what}${p.note ? ` · ${p.note}` : ""} · ${p.credit}`;
    const field = [{ src: v.large, caption: `${t.name} · Your photo`, what: "Your photo" },
      ...s.pictures.map((p) => ({ src: p.src, caption: cap(p), what: p.what, credit: p.credit }))];
    const close = s.closeup ? [{ src: s.closeup.mine, caption: `${t.name} · Your photo, the same piece`, what: "Your photo" },
      { src: s.closeup.theirs.src, caption: cap(s.closeup.theirs), what: s.closeup.theirs.what, credit: s.closeup.theirs.credit }] : [];
    field.sky = close.sky = true;                // lined up star for star: the viewer offers the slider
    return { field, close };
  }
  function surveyHtml(t, v) {
    const s = v.survey;
    if (!s) return "";
    const tile = (src, what, credit, attr) => `<div class="vt sky"><button type="button" ${attr}><img src="${src}" alt="${esc(what)}" loading="lazy"></button>
        <small>${esc(what)}</small>${credit ? `<span class="credit">${esc(credit)}</span>` : ""}</div>`;
    const c = s.closeup;
    return `${s.pictures.length ? `<div class="label row">Next to other telescopes<span class="seg mini" role="group"><button type="button" data-skyslide>Slider</button></span></div><p class="sub tight">The same field, star for star</p>
        <div class="strip">${tile(v.mid || v.large, "Your photo", "", `data-sky="0"`)}${s.pictures.map((p, k) => tile(p.src, p.what, p.credit, `data-sky="${k + 1}"`)).join("")}</div>` : ""}
      ${c ? `<div class="label row">What ${esc(c.theirs.what)} saw of ${esc(c.object)}<span class="seg mini" role="group"><button type="button" data-skyslidec>Slider</button></span></div><p class="sub tight">The same piece of your photo beside theirs</p>
        <div class="strip">${tile(c.mine, "Your photo", "", `data-skyc="0"`)}${tile(c.theirs.src, c.theirs.what, c.theirs.credit, `data-skyc="1"`)}</div>` : ""}`;
  }

  // ---------- Make on the PC (live only) ----------
  // The cards or the video of the version shown, rendered by the PC: the cards picked, the video set up here (its
  // stops as last set in the PC page); one after another, as on the PC, the queue under the buttons and in the panel
  const CARD_NAME = { glass_cover: "Cover", glass_starless: "Without the stars", glass_frame: "What's in this frame",
    glass_stars: "The stars in this photo", glass_hr: "What kind of stars", glass_compare: "Your telescope vs Hubble",
    glass_session: "Imaging session", glass_galaxy: "Galactic radar", glass_galaxy3d: "Galactic 3D",
    glass_milkyway: "Milky Way to scale", object: "Data card", light: "When that light left", ladder: "Distance ladder",
    galaxy: "Galactic radar", galaxy3d: "Galactic 3D", milkyway: "Milky Way to scale", universe_sky: "On the sky" };
  const OPEN_NAME = { pullback: "Close, pull back", dive: "Wide, dive in", zoomin: "Slow zoom in", zoomout: "Slow zoom out",
    fly: "3D fly-in", flyout: "3D fly-out", hr: "HR diagram", time: "Time machine", asteroid: "Asteroid", stack: "Stacking", orbit: "3D orbit" };
  let queue = [], qTimer = 0, mk = null;       // mk: the open panel {t, v, what, o (the options), cards, video, langs}
  function queueHtml() {
    return queue.length ? `<ul class="mkq">${queue.map((x, k) => `<li class="${x.now ? "now" : ""}${x.error ? " err" : ""}">
      <span><b>${x.what === "cards" ? "Cards" : "Video"} · ${esc(x.name)}</b><small>${esc(x.line)}</small></span>
      ${x.error ? "" : `<button type="button" data-unq="${k}" aria-label="${x.now ? "Stop" : "Remove"}">✕</button>`}</li>`).join("")}</ul>` : "";
  }
  function showQueue(j) {
    if (j.ok === false) { mkMsg(j.error); return; }
    queue = j.items || [];
    document.querySelectorAll("#makeQ, #mkQ").forEach((el) => { el.innerHTML = queueHtml(); });
    clearTimeout(qTimer);
    if (j.running) qTimer = setTimeout(pollQueue, 3000);
    else if (j.done) { mkMsg("Done: loading them…"); setTimeout(() => location.reload(), 1500); }
  }
  function pollQueue() { fetch("api/render").then((r) => r.json()).then(showQueue).catch(() => {}); }
  function post(url, body) {
    return fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
      .then((r) => r.json()).then((j) => { showQueue(j); return j; })
      .catch(() => { mkMsg("The PC can't be reached."); return { ok: false }; });
  }
  function unqueue(k) {
    const x = queue[k];
    if (x) post("api/render/cancel", { what: x.what, qid: x.qid ?? null });
  }
  function mkMsg(s) { const el = $("#mkMsg"); if (el) el.textContent = s; }
  // off: {value: why it can't be picked}, the button greyed out
  const seg = (name, opts, cur, off = {}) => `<div class="seg" role="group">${opts.map(([k, lab]) =>
    `<button type="button" class="${String(k) === String(cur) ? "on" : ""}" data-${name}="${k}"${off[k] ? ` disabled title="${esc(off[k])}"` : ""}>${lab}</button>`).join("")}</div>`;
  async function openMake(t, what) {
    const v = t.versions[sel];
    mk = { t, v, what, o: null, langs: new Set([lang === "es" ? "es" : "en"]) };
    let el = $("#mk");
    if (!el) {
      el = document.createElement("div");
      el.id = "mk";
      el.className = "mk";
      document.body.append(el);
      el.addEventListener("click", onMake);
    }
    el.hidden = false;
    el.innerHTML = `<p class="sub">Asking the PC…</p>`;
    try {
      mk.o = await fetch(`api/render/options?target=${encodeURIComponent(t.key)}&file=${encodeURIComponent(v.file)}`).then((r) => r.json());
    } catch { mk.o = { ok: false, error: "The PC can't be reached." }; }
    if (mk.o.ok) {
      mk.cards = new Set(mk.o.picked.filter((c) => !mk.o.off[c]));
      mk.video = mk.o.video ? { ...mk.o.video, draft: false } : null;
    }
    drawMake();
  }
  function drawMake() {
    const { t, v, o } = mk, vd = mk.video;
    const head = `<div class="mk-top"><div><b>${esc(t.name)}</b><small>${esc(v.detail)}</small></div>
      <button type="button" class="vw-x" data-mkx aria-label="Close"><svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M5 5l10 10M15 5 5 15"/></svg></button></div>
      ${seg("mkwhat", [["cards", "Cards"], ["video", "Video"]], mk.what)}`;
    let body = "";
    if (!o.ok) body = `<p class="sub">${esc(o.error)}</p>`;
    else if (mk.what === "cards") {
      body = Object.entries(o.designs).map(([d, cs]) => `<div class="label">${d === "glass" ? "Glass" : d === "classic" ? "Classic" : esc(d)}</div>
        ${cs.map((c) => `<label class="mk-c${o.off[c] ? " off" : ""}"><input type="checkbox" data-mkc="${c}" ${mk.cards.has(c) ? "checked" : ""} ${o.off[c] ? "disabled" : ""}>
          <span>${esc(CARD_NAME[c] || c)}${o.made.includes(c) ? " <i>made</i>" : ""}<small>${esc(o.off[c])}</small></span></label>`).join("")}`).join("");
    } else if (!vd) body = `<p class="sub">${esc(o.video_off)}</p>`;
    else {
      const opens = Object.keys(OPEN_NAME).filter((k) => vd.starless ? k !== "zoomin" && k !== "zoomout" : !["fly", "flyout", "time", "orbit"].includes(k));
      const zoom = ["zoomin", "zoomout", "fly", "flyout"].includes(vd.opening), paced = ["hr", "time", "asteroid", "stack", "orbit", "fly", "flyout"].includes(vd.opening);
      // as in the PC page: the tours move round the photo, the stories tell one thing about it; the asteroid greyed
      // out (with why) while none is found in the subs
      const story = (k) => ["hr", "time", "asteroid", "stack", "orbit"].includes(k), tours = opens.filter((k) => !story(k)), stories = opens.filter(story);
      const noAst = vd.asteroid ? {} : { asteroid: "No asteroid found in this image's subs yet" };
      body = `<div class="label">Tour of the photo</div>${seg("mkopen", tours.map((k) => [k, OPEN_NAME[k]]), vd.opening)}
        ${stories.length ? `<div class="label">Or a story</div>${seg("mkopen", stories.map((k) => [k, OPEN_NAME[k]]), vd.opening, noAst)}` : ""}
        ${vd.asteroid ? "" : `<p class="sub">Asteroid: none found in this image's subs yet. Look for them on the PC in Explore → Asteroids.</p>`}
        ${vd.opening === "orbit" ? `<p class="sub">The camera turns round the photo's stars, each at its own distance (Gaia); with a galaxy, everything goes to scale halfway.</p>` : ""}
        ${vd.opening === "fly" ? `<div class="label">Then</div>${seg("mkthen", [["name", "End on the name"], ["orbit", "3D orbit"]], vd.orbit ? "orbit" : "name")}` : ""}
        ${["pullback", "dive"].includes(vd.opening) ? `<p class="sub">A tour of ${vd.stops} stop${vd.stops === 1 ? "" : "s"}, as last set in the PC page.</p>` : ""}
        ${zoom && vd.starless ? `<div class="label">Stars</div>${seg("mkstars", [["keep", "Keep"], ["fade", "Fade out"], ["back", "Out and back"]], vd.stars)}` : ""}
        ${vd.opening === "hr" ? `<div class="label">Look</div>${seg("mkstyle", [["clean", "Over the photo"], ["card", "Card"]], vd.style)}` : ""}
        ${paced ? `<div class="label">Speed</div>${seg("mkspeed", [[0.5, "0.5×"], [0.75, "0.75×"], [1, "Normal"], [1.5, "1.5×"], [2, "2×"]], vd.speed)}` : ""}
        <div class="label">Format</div>${seg("mkfmt", [["reel", "Reel 9:16"], ["feed34", "Feed 3:4"], ["feed", "Feed 4:5"], ["both", "Both"]], vd.format)}
        ${seg("mkres", [[1080, "1080p"], [1440, "1440p"]], vd.res)} ${seg("mkfps", [[60, "60 fps"], [30, "30 fps"]], vd.fps)}
        ${seg("mkdraft", [["0", "Final"], ["1", "Quick draft"]], vd.draft ? "1" : "0")}`;
    }
    const lang2 = mk.langs.size > 1 ? "both" : [...mk.langs][0];
    const can = o.ok && (mk.what === "cards" || vd);
    $("#mk").innerHTML = `${head}<div class="mk-body">${body}
      ${can ? `<div class="label">Language</div>${seg("mklang", [["en", "English"], ["es", "Español"], ["both", "Both"]], lang2)}
        <button type="button" class="mk-go" data-mkgo>Make ${mk.what === "cards" ? `${mk.cards.size} card${mk.cards.size === 1 ? "" : "s"}` : "the video"}</button>` : ""}
      <p class="sub" id="mkMsg"></p>
      <div class="label">On the PC</div><div id="mkQ">${queueHtml() || `<p class="sub">Nothing rendering.</p>`}</div></div>`;
  }
  function onMake(e) {
    const b = e.target.closest("button, input");
    if (!b) return;
    const d = b.dataset, vd = mk.video;
    if ("mkx" in d) { $("#mk").hidden = true; mk = null; return; }
    if ("unq" in d) { unqueue(+d.unq); return; }
    if ("mkgo" in d) {
      if (mk.what === "cards" && !mk.cards.size) { mkMsg("Pick a card."); return; }
      mkMsg("Asking the PC…");
      post("api/render", { target: mk.t.key, file: mk.v.file, what: mk.what, langs: [...mk.langs], cards: [...mk.cards], video: vd })
        .then((j) => { if (j.ok) mkMsg("Added to the queue."); });
      return;
    }
    if ("mkc" in d) { if (b.checked) mk.cards.add(d.mkc); else mk.cards.delete(d.mkc); }
    else if ("mkwhat" in d) mk.what = d.mkwhat;
    else if ("mklang" in d) mk.langs = new Set(d.mklang === "both" ? ["en", "es"] : [d.mklang]);
    else if ("mkopen" in d) vd.opening = d.mkopen;
    else if ("mkthen" in d) vd.orbit = d.mkthen === "orbit";
    else if ("mkstars" in d) vd.stars = d.mkstars;
    else if ("mkstyle" in d) vd.style = d.mkstyle;
    else if ("mkspeed" in d) vd.speed = +d.mkspeed;
    else if ("mkfmt" in d) vd.format = d.mkfmt;
    else if ("mkres" in d) vd.res = +d.mkres;
    else if ("mkfps" in d) vd.fps = +d.mkfps;
    else if ("mkdraft" in d) vd.draft = d.mkdraft === "1";
    else return;
    drawMake();
  }
  if (D.live) pollQueue();                     // renders asked for before this load: the queue
  function select(t, i) {                      // another version large, its cards and videos with it
    sel = i;
    $("#verPic").innerHTML = picHtml(t);
    $("#verMore").innerHTML = moreHtml(t);
    document.querySelectorAll("[data-sel]").forEach((b) => b.classList.toggle("on", +b.dataset.sel === i));
  }

  // ---------- the viewer ----------
  let gallery = [], at = 0, turns = 0;
  function openViewer(items, i, slider) {
    gallery = items;
    at = i;
    turns = 0;
    $("#viewer").hidden = false;
    history.pushState({ viewer: true }, "");     // the phone's Back closes the picture, not the target
    if (slider && items.sky && items.length > 1) openSlider(i || 1);
    else {
      $("#vwScroll").hidden = false;
      showViewer();
    }
  }

  // ---------- the slider (next to other telescopes) ----------
  // Your photo (the gallery's first) and one other over each other in one box, the other uncovered right of the
  // divider; a finger on the divider drags it, two fingers zoom both together, one finger moves round once zoomed,
  // a double tap zooms 3× there and back. As the PC's viewer's slider (web/static/lightbox.js).
  const cmp = { other: 1, split: 0.5, z: 1, x: 0, y: 0, w: 0, h: 0, ptrs: new Map(), drag: null, lastTap: 0 };
  function openSlider(other) {
    cmp.other = Math.min(Math.max(1, other), gallery.length - 1);
    Object.assign(cmp, { split: 0.5, z: 1, x: 0, y: 0 });
    $("#vwScroll").hidden = true;
    $("#vwCmp").hidden = false;
    sliderOther();                               // the caption first: the box fits the space above it
    const a = $("#cmpA");
    a.onload = fitSlider;
    a.src = gallery[0].src;
    if (a.complete && a.naturalWidth) fitSlider();
  }
  function sliderOther() {
    const o = gallery[cmp.other];
    $("#cmpB").src = o.src;
    $("#cmpTagA").textContent = gallery[0].what || "Your photo";
    $("#cmpTagB").textContent = o.what || "";
    $("#vwCap").innerHTML = `${esc(o.caption)}${gallery.length > 2 ? `<div class="seg" role="group">${gallery.slice(1).map((g, k) =>
      `<button type="button" class="${k + 1 === cmp.other ? "on" : ""}" data-other="${k + 1}">${esc(g.what)}</button>`).join("")}</div>` : ""}
      <div><button type="button" class="vw-mode" data-mode="side">Side by side</button></div>`;
  }
  /** The box at your photo's shape, as big as the space above the caption allows. */
  function fitSlider() {
    const a = $("#cmpA"), area = $("#vwCmp").getBoundingClientRect();
    if (!a.naturalWidth || !area.width) return;
    const s = Math.min(area.width / a.naturalWidth, area.height / a.naturalHeight);
    cmp.w = Math.round(a.naturalWidth * s);
    cmp.h = Math.round(a.naturalHeight * s);
    Object.assign($("#cmpBox").style, { width: `${cmp.w}px`, height: `${cmp.h}px` });
    drawSlider();
  }
  function drawSlider() {
    cmp.z = Math.min(8, Math.max(1, cmp.z));
    cmp.x = Math.min(0, Math.max(cmp.w * (1 - cmp.z), cmp.x));
    cmp.y = Math.min(0, Math.max(cmp.h * (1 - cmp.z), cmp.y));
    const tf = `translate(${cmp.x}px, ${cmp.y}px) scale(${cmp.z})`;
    $("#cmpA").style.transform = $("#cmpB").style.transform = tf;
    $("#cmpR").style.clipPath = `inset(0 0 0 ${cmp.split * 100}%)`;
    $("#cmpDiv").style.left = `${cmp.split * 100}%`;
  }
  function zoomAt(z, px, py) {                   // to zoom z, the box point (px, py) staying where it is
    const nz = Math.min(8, Math.max(1, z));
    cmp.x = px - ((px - cmp.x) * nz) / cmp.z;
    cmp.y = py - ((py - cmp.y) * nz) / cmp.z;
    cmp.z = nz;
    drawSlider();
  }
  function closeSlider() {
    $("#vwCmp").hidden = true;
    cmp.ptrs.clear();
    cmp.drag = null;
  }
  const box = $("#cmpBox"), boxPt = (e) => { const r = box.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
  box.addEventListener("pointerdown", (e) => {
    box.setPointerCapture(e.pointerId);
    const [px, py] = boxPt(e);
    cmp.ptrs.set(e.pointerId, [px, py]);
    if (cmp.ptrs.size === 2) {                   // two fingers: pinch, from wherever they are
      const [p, q] = [...cmp.ptrs.values()];
      cmp.drag = { pinch: true, d: Math.hypot(p[0] - q[0], p[1] - q[1]), z: cmp.z, mx: (p[0] + q[0]) / 2, my: (p[1] + q[1]) / 2 };
      return;
    }
    if (cmp.ptrs.size > 2) return;
    const now = Date.now();
    if (now - cmp.lastTap < 300) {               // double tap: 3× there, and back
      cmp.lastTap = 0;
      if (cmp.z > 1) { Object.assign(cmp, { z: 1, x: 0, y: 0 }); drawSlider(); } else zoomAt(3, px, py);
      cmp.drag = null;
      return;
    }
    cmp.lastTap = now;
    // near the divider, or anywhere while not zoomed: the divider follows the finger; zoomed, elsewhere: move round
    const nearDiv = Math.abs(px - cmp.split * cmp.w) < 30;
    cmp.drag = nearDiv || cmp.z === 1 ? { div: true } : { pan: true, sx: px, sy: py, x: cmp.x, y: cmp.y };
    if (cmp.drag.div && cmp.z === 1 && !nearDiv) cmp.drag.wait = px;   // a tap alone (half of a double tap) leaves it
  });
  box.addEventListener("pointermove", (e) => {
    if (!cmp.ptrs.has(e.pointerId) || !cmp.drag) return;
    const [px, py] = boxPt(e);
    cmp.ptrs.set(e.pointerId, [px, py]);
    const d = cmp.drag;
    if (d.pinch && cmp.ptrs.size >= 2) {
      const [p, q] = [...cmp.ptrs.values()], mx = (p[0] + q[0]) / 2, my = (p[1] + q[1]) / 2;
      cmp.x += mx - d.mx;                        // the two fingers' middle moves the pictures too
      cmp.y += my - d.my;
      d.mx = mx;
      d.my = my;
      zoomAt(d.z * (Math.hypot(p[0] - q[0], p[1] - q[1]) / d.d), mx, my);
    } else if (d.div) {
      if (d.wait != null && Math.abs(px - d.wait) < 8) return;
      d.wait = null;
      cmp.split = Math.min(1, Math.max(0, px / cmp.w));
      drawSlider();
    } else if (d.pan) {
      cmp.x = d.x + px - d.sx;
      cmp.y = d.y + py - d.sy;
      drawSlider();
    }
  });
  const ptrUp = (e) => {
    cmp.ptrs.delete(e.pointerId);
    if (!cmp.ptrs.size) cmp.drag = null;
    else if (cmp.drag?.pinch) {                  // one finger left after a pinch: it moves round from here
      const [p] = [...cmp.ptrs.values()];
      cmp.drag = { pan: true, sx: p[0], sy: p[1], x: cmp.x, y: cmp.y };
    }
  };
  box.addEventListener("pointerup", ptrUp);
  box.addEventListener("pointercancel", ptrUp);
  window.addEventListener("resize", () => { if (!$("#vwCmp").hidden) { Object.assign(cmp, { z: 1, x: 0, y: 0 }); fitSlider(); } });
  // a video as big as the screen, playing; its languages as buttons under it
  let clip = null;
  function openVideo(x, caption, del) {
    clip = { x, caption, del };
    $("#vwScroll").hidden = true;
    $("#vwVid").hidden = false;
    $("#viewer").hidden = false;
    history.pushState({ viewer: true }, "");
    playLang((x.langs.find((l) => l.lang === lang) || x.langs[0]).lang);
  }
  function playLang(l) {
    const v = $("#vwVid"), was = v.getAttribute("src") ? v.currentTime : 0;
    const on = clip.x.langs.find((x) => x.lang === l);
    v.src = on.src;
    if (was) v.addEventListener("loadedmetadata", () => { v.currentTime = was; }, { once: true });
    v.play().catch(() => {});
    $("#vwCap").innerHTML = `${esc(clip.caption)}${on.info ? `<div class="vw-info">${esc(on.info)}</div>` : ""}${clip.x.langs.length > 1 ? `<div class="seg" role="group">${clip.x.langs.map((x) =>
      `<button type="button" class="${x.lang === l ? "on" : ""}" data-lang="${x.lang}">${LANG[x.lang] || x.lang}</button>`).join("")}</div>` : ""}${delHtml(clip.del)}`;
  }
  $("#vwCap").addEventListener("click", (e) => {
    if (e.target.closest("[data-del]")) { deleteShown(); return; }
    if (e.target.closest("[data-turn]")) { turns = (turns + 1) % 4; showViewer(); return; }
    if (e.target.closest("[data-keep]")) { keepTurn(); return; }
    const mode = e.target.closest("[data-mode]");
    if (mode) {                                  // the slider and back, with the picture shown
      if (mode.dataset.mode === "slider") openSlider(at || 1);
      else {
        at = cmp.other;
        closeSlider();
        $("#vwScroll").hidden = false;
        showViewer();
      }
      return;
    }
    const other = e.target.closest("[data-other]");
    if (other) {                                 // which one goes against your photo
      cmp.other = +other.dataset.other;
      sliderOther();
      return;
    }
    const b = e.target.closest("[data-lang]");
    if (!b) return;
    setLang(b.dataset.lang);
    playLang(lang);
  });

  // ---------- Delete (live only) ----------
  // The card or video shown full screen to the PC's Recycle Bin or Trash (D.trash; it can be restored there), after a yes: a card in
  // every language it was made in, a video's tile in each of its languages and sizes (web/share.py _delete).
  const delHtml = (d) => (d ? `<div><button type="button" class="vw-del" data-del>Delete</button><span class="vw-msg" id="vwMsg"></span></div>` : "");
  async function deleteShown() {
    const video = !$("#vwVid").hidden, d = video ? clip.del : gallery[at]?.del;
    if (!d) return;
    const many = video ? clip.x.langs.length > 1 : d.v.cards.filter((c) => c.card === d.card).length > 1;
    if (!confirm(`Delete this ${video ? "video" : "card"}${many ? " in every language" : ""}?

It goes to the ${D.trash || "Recycle Bin"} on the PC, where it can be restored.`)) return;
    const msg = (s) => { const el = $("#vwMsg"); if (el) el.textContent = s; };
    msg("Deleting…");
    if (video) {                                 // let go of the file first, or Windows won't move it
      const v = $("#vwVid");
      v.pause();
      v.removeAttribute("src");
      v.load();
      await new Promise((ok) => setTimeout(ok, 600));
    }
    const body = { target: d.t.key, file: d.v.file, what: d.what, card: d.card, names: d.x?.names };
    const j = await fetch("api/delete", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
      .then((r) => r.json()).catch(() => ({ ok: false, error: "The PC can't be reached." }));
    if (!j.ok) { msg(j.error || "Not deleted."); return; }
    if (video) d.v.videos = d.v.videos.filter((x) => x !== d.x);
    else d.v.cards = d.v.cards.filter((c) => c.card !== d.card);
    closeViewer();
    if (shown === d.t.key && d.t.versions[sel] === d.v) $("#verMore").innerHTML = moreHtml(d.t);
  }
  function hideViewer() {
    $("#viewer").hidden = true;
    closeSlider();
    const v = $("#vwVid");
    if (!v.hidden) {                             // stop the video and its download
      v.pause();
      v.removeAttribute("src");
      v.load();
      v.hidden = true;
    }
  }
  function closeViewer() {
    if (history.state?.viewer) history.back();   // popstate hides it
    else hideViewer();
  }
  function showViewer() {
    const it = gallery[at];
    $("#vwScroll").classList.remove("zoom");
    $("#vwImg").src = it.src;
    turnImg();
    $("#vwCap").innerHTML = `${esc(it.caption)}${gallery.length > 1 ? ` · ${at + 1} of ${gallery.length}` : ""}${delHtml(it.del)}${turnHtml(it.turn)}${gallery.sky && gallery.length > 1
      ? `<div><button type="button" class="vw-mode" data-mode="slider">Slider</button></div>` : ""}`;
  }
  function step(d) {
    if (gallery.length < 2) return;
    at = (at + d + gallery.length) % gallery.length;
    showViewer();
  }

  // ---------- Turn and Keep turn (live only) ----------
  // Turn shows the picture a quarter turn clockwise (on the phone only); Keep turn saves it to the processed
  // picture's file on the PC, so its cards and videos are made turned too (web/share.py _rotate, library/rotate.py).
  const turnHtml = (x) => (x ? `<div class="vw-turn"><button type="button" class="vw-mode" data-turn>Turn ↻</button>${turns
    ? ` <button type="button" class="vw-mode vw-keep" data-keep>Keep turn</button>` : ""}<span class="vw-msg" id="vwTurnMsg"></span></div>` : "");
  function turnImg() {
    const img = $("#vwImg"), box = $("#vwScroll"), odd = turns % 2 === 1;
    img.style.transform = turns ? `rotate(${turns * 90}deg)` : "";
    img.style.maxWidth = odd ? `${box.clientHeight}px` : "";
    img.style.maxHeight = odd ? `${box.clientWidth}px` : "";
  }
  async function keepTurn() {
    const x = gallery[at]?.turn;
    if (!x || !turns) return;
    const msg = (s) => { const el = $("#vwTurnMsg"); if (el) el.textContent = s; };
    document.querySelectorAll("[data-turn],[data-keep]").forEach((b) => { b.disabled = true; });
    msg("Saving on the PC…");
    const j = await fetch("api/rotate", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ target: x.t.key, file: x.v.file, turns }) })
      .then((r) => r.json()).catch(() => ({ ok: false, error: "The PC can't be reached." }));
    if (!j.ok) {
      msg(j.error || "Not saved.");
      document.querySelectorAll("[data-turn],[data-keep]").forEach((b) => { b.disabled = false; });
      return;
    }
    msg("Saved. Loading the turned picture…");
    location.reload();                           // the copy is made again on the PC, with the turned picture
  }
  $("#vwClose").addEventListener("click", closeViewer);
  window.addEventListener("popstate", (e) => { if (!e.state?.viewer) hideViewer(); });
  if (history.state?.viewer) history.replaceState(null, "");   // reloaded with the picture open: it is closed now
  let lastTap = 0, touch = null;
  $("#vwScroll").addEventListener("click", (e) => {
    const now = Date.now(), zoomed = $("#vwScroll").classList.contains("zoom");
    if (now - lastTap < 300) {                   // double tap: 3× and back, the tapped spot staying under the finger
      const box = $("#vwScroll"), r = $("#vwImg").getBoundingClientRect();
      const fx = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)), fy = Math.min(1, Math.max(0, (e.clientY - r.top) / r.height));
      box.classList.toggle("zoom");
      lastTap = 0;
      if (turns) { box.classList.remove("zoom"); return; }   // a turned picture is only looked at whole
      if (box.classList.contains("zoom")) {
        const z = $("#vwImg").getBoundingClientRect(), b = box.getBoundingClientRect();
        box.scrollLeft = fx * z.width - (e.clientX - b.left);
        box.scrollTop = fy * z.height - (e.clientY - b.top);
      }
      return;
    }
    lastTap = now;
    if (zoomed) return;
    setTimeout(() => { if (lastTap === now) step(e.clientX < innerWidth / 3 ? -1 : e.clientX > (innerWidth * 2) / 3 ? 1 : 0); }, 310);
  });
  $("#vwScroll").addEventListener("touchstart", (e) => { touch = e.touches.length === 1 ? e.touches[0].clientX : null; }, { passive: true });
  $("#vwScroll").addEventListener("touchend", (e) => {
    if (touch == null || $("#vwScroll").classList.contains("zoom")) return;
    const dx = e.changedTouches[0].clientX - touch;
    if (Math.abs(dx) > 60) step(dx < 0 ? 1 : -1);
    touch = null;
  });

  // ---------- pages ----------
  function route() {
    const m = location.hash.match(/^#t=(.+)$/), t = m && T[decodeURIComponent(m[1])];
    const stats = !t && location.hash === "#stats" && D.stats?.sessions.length;
    hideViewer();
    $("#back").hidden = !t && !stats;
    if (t && t.key !== shown) sel = 0;           // a new target opens on its hero
    shown = t ? t.key : null;
    $("#main").innerHTML = t ? targetHtml(t) : stats ? statsHtml() : listHtml();
    if (stats) window.scrollTo(0, 0);
    if (!t && !stats) $("#search").addEventListener("input", (e) => {
      query = e.target.value;
      const pos = e.target.selectionStart;
      route();
      $("#search").focus();
      $("#search").setSelectionRange(pos, pos);
    });
    if (t) window.scrollTo(0, 0);
  }
  $("#back").addEventListener("click", () => { if (history.length > 1) history.back(); else location.hash = ""; });
  $("#main").addEventListener("click", (e) => {
    const m = location.hash.match(/^#t=(.+)$/), t = m && T[decodeURIComponent(m[1])];
    const tipped = e.target.closest("[data-tip]");
    if (tipped) {                                // Stats: what the PC's tooltip says, under the chart, the tapped one lit
      const box = tipped.closest(".st-card"), line = box.querySelector(".st-tip");
      const again = tipped.classList.contains("on");
      box.querySelectorAll("[data-tip].on").forEach((x) => x.classList.remove("on"));
      tipped.classList.toggle("on", !again);
      line.textContent = tipped.dataset.tip;
      line.hidden = again;
      return;
    }
    if (!t) return;
    const pic = e.target.closest("[data-pic]");
    if (pic) {                                   // the starless or labelled copy in the same place
      $("#pic").src = $("#pic").dataset.large = pic.dataset.src;
      pic.parentNode.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b === pic));
      return;
    }
    if (e.target.closest("[data-solve]")) {      // plate solving to look at (solver.js)
      self.PhotonSolver?.open(t, t.versions[sel]);
      return;
    }
    const pick = e.target.closest("[data-sel]");
    if (pick) {
      select(t, +pick.dataset.sel);
      return;
    }
    if (e.target.closest("[data-view]")) {       // full screen: every version, swiping from the one shown
      const items = t.versions.map((v) => ({ src: v.large, caption: `${t.name} · ${v.detail} · ${day(v.date)}`,
        turn: D.live && v.kind === "final" ? { t, v } : null }));
      items[sel].src = $("#pic").dataset.large;
      openViewer(items, sel);
      return;
    }
    const clang = e.target.closest("[data-clang]");
    if (clang) {                                 // the cards in the other language (the videos follow it too)
      setLang(clang.dataset.clang);
      $("#verMore").innerHTML = moreHtml(t);
      return;
    }
    const slide = e.target.closest("[data-skyslide],[data-skyslidec]");
    if (slide) {                                 // straight to the slider: your photo against the first other one
      const it = skyItems(t, t.versions[sel]);
      openViewer(slide.dataset.skyslide != null ? it.field : it.close, 1, true);
      return;
    }
    const sky = e.target.closest("[data-sky],[data-skyc]");
    if (sky) {
      const it = skyItems(t, t.versions[sel]);
      if (sky.dataset.sky != null) openViewer(it.field, +sky.dataset.sky);
      else openViewer(it.close, +sky.dataset.skyc);
      return;
    }
    const card = e.target.closest("[data-card]");
    if (card) {
      const v = t.versions[sel];
      openViewer(cardsShown(v).map((c, n) => ({ src: c.src, caption: `${t.name} · card ${n + 1}`,
        del: D.live ? { t, v, what: "card", card: c.card } : null })), +card.dataset.card);
      return;
    }
    const mkb = e.target.closest("[data-make]");
    if (mkb) {
      openMake(t, mkb.dataset.make);
      return;
    }
    const unq = e.target.closest("[data-unq]");
    if (unq) {
      unqueue(+unq.dataset.unq);
      return;
    }
    const video = e.target.closest("[data-video]");
    if (video) {
      const x = t.versions[sel].videos[+video.dataset.video];
      openVideo(x, `${t.name} · ${x.what}`, D.live && x.names ? { t, v: t.versions[sel], what: "video", x } : null);
    }
  });
  window.addEventListener("hashchange", route);
  route();
})();
