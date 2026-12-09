// PhotonLog on the phone: Plate solving to look at, for one solved image. The photo with what solving found on it
// (the objects and the stars with a name, the stars' distances from Gaia, the asteroids in the subs, the time
// machine), pinch to zoom; under it a tab for each, its list, and a tap on the photo or a row says what is there.
// The data is the image's script in media/ (photonlog/web/phone_solve.py); nothing is changed here.
(() => {
  const $ = (s, el = document) => el.querySelector(s);
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const nf0 = new Intl.NumberFormat(undefined, { maximumFractionDigits: 0 });
  const nf1 = new Intl.NumberFormat(undefined, { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  const day = (d) => new Date(`${d.slice(0, 10)}T12:00`).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
  const dayShort = (d) => new Date(`${d.slice(0, 10)}T12:00`).toLocaleDateString(undefined, { day: "numeric", month: "short" });
  const fmtLy = (ly) => (ly >= 1e9 ? `${nf1.format(ly / 1e9)} Gly` : ly >= 1e6 ? `${nf0.format(ly / 1e6)} Mly` : ly >= 1e4 ? `${nf0.format(ly / 1e3)} kly` : `${nf0.format(ly)} ly`);
  const TABS = { objects: "In the frame", dist: "Distances", ast: "Asteroids", time: "Time machine" };
  const STATE_WORD = { parent: "this photo's target", own: "a target of its own", show: "a card of its own", hide: "in the Universe view" };

  // ---------- colours, as Plate solving on the PC ----------
  const STAR_RGB = [[-0.4, [64, 112, 255]], [0, [98, 145, 255]], [0.4, [170, 196, 255]], [0.8, [255, 244, 226]],
    [1.2, [255, 204, 128]], [1.8, [255, 156, 64]], [2.6, [255, 108, 40]], [3.6, [238, 66, 34]]];
  function starRgb(c) {
    c = Math.min(Math.max(c, STAR_RGB[0][0]), STAR_RGB.at(-1)[0]);
    const i = Math.max(0, STAR_RGB.findIndex(([x]) => x >= c) - 1), [x0, a] = STAR_RGB[i], [x1, b] = STAR_RGB[i + 1], f = (c - x0) / (x1 - x0);
    return `rgb(${a.map((v, k) => Math.round(v + (b[k] - v) * f)).join(",")})`;
  }
  const DIST_STOPS = [[0, [255, 168, 96]], [0.5, [242, 238, 230]], [1, [118, 168, 255]]];
  /** A star's colour by its distance: 100 light-years warm, ~1,800 white, 30,000 blue (log scale). */
  function distColor(ly) {
    const t = Math.min(Math.max((Math.log10(Math.max(ly, 1)) - 2) / 2.5, 0), 1);
    const i = t <= 0.5 ? 0 : 1, [t0, a] = DIST_STOPS[i], [t1, b] = DIST_STOPS[i + 1], f = (t - t0) / (t1 - t0);
    return `rgb(${a.map((v, k) => Math.round(v + (b[k] - v) * f)).join(",")})`;
  }
  function lightLeft(ly, year) {
    const y = Math.round(year - ly);
    if (ly >= 3000) return `left ${nf0.format(Math.round(ly / 100) * 100)} years ago`;
    return y > 0 ? `left in ${y}` : `left in ${1 - y} BCE`;
  }
  const TM_MEMBER = "rgb(255, 206, 110)", TM_FIELD = "rgb(170, 190, 230)", TM_TAIL = 0.25, TM_PLAY_S = 7;
  const AST_KIND = { MB: "main-belt asteroid", NEA: "near-Earth asteroid", "Mars-Crosser": "Mars-crosser",
    Hungaria: "Hungaria asteroid", Trojan: "Jupiter Trojan", Centaur: "centaur", KBO: "Kuiper-belt object", Comet: "comet" };
  const AST_SEEN = { yes: "seen in your subs", faint: "faint in your subs", no: "not visible in your subs", null: "too few subs to tell" };
  const astName = (o) => (o.number ? `(${o.number}) ${o.name}` : o.name);
  const astKm = (au) => { const m = au * 149.5978707; return m >= 1 ? `${nf0.format(m)} million km` : `${nf0.format(m * 1e6)} km`; };
  const astTime = (iso) => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  function astMeta(o) {
    const size = o.diameter_km ? `${o.diameter_estimated ? "about " : ""}${o.diameter_km >= 10 ? nf0.format(o.diameter_km) : nf1.format(o.diameter_km)} km across` : null;
    return [AST_KIND[o.kind] || "asteroid", size, `${astKm(o.dg_au)} away`, `mag ${(o.seen === "yes" || o.seen === "faint") && o.mag_measured != null ? o.mag_measured : o.mag}`].filter(Boolean).join(" · ");
  }

  // ---------- the open image ----------
  let ps = null;                                 // {t, v, S: its data, tab, z: zoom, lit, …}
  const root = document.createElement("div");
  root.className = "ps";
  root.hidden = true;
  document.body.appendChild(root);

  const loaded = {};
  function loadScript(src) {
    return (loaded[src] ||= new Promise((ok, no) => {
      const s = document.createElement("script");
      s.src = src;
      s.onload = ok;
      s.onerror = () => { delete loaded[src]; no(new Error("not in this copy")); };
      document.head.appendChild(s);
    }));
  }

  async function open(t, v) {
    if (!v.solve) return;
    ps = { t, v, S: null, tab: v.solve.layers[0] || "objects", z: { k: 1, x: 0, y: 0 }, lit: null, colour: "star", sort: "near", shown: 50, tall: false };
    root.hidden = false;
    document.body.style.overflow = "hidden";
    history.pushState({ solver: true }, "");     // the phone's Back closes it
    root.innerHTML = `<div class="ps-empty">Loading…</div>`;
    try {
      await loadScript(v.solve.src);
    } catch (err) {
      if (ps) root.innerHTML = `<div class="ps-empty">Plate solving isn't in this copy: ${esc(err.message)}.<button type="button" class="ps-close-txt" data-ps="close">Close</button></div>`;
      return;
    }
    if (!ps || ps.v !== v) return;
    ps.S = self.PHOTONLOG_SOLVE?.[v.file];
    if (!ps.S) { root.innerHTML = `<div class="ps-empty">Plate solving isn't in this copy.<button type="button" class="ps-close-txt" data-ps="close">Close</button></div>`; return; }
    if (ps.S.motion) ps.tm = { years: 0, follow: "sky", trails: true, member: new Set(ps.S.motion.cluster?.members || []) };
    render();
  }
  function close() {
    if (history.state?.solver) history.back();   // popstate puts it away
    else hide();
  }
  function hide() {
    tmStop();
    ps = null;
    root.hidden = true;
    root.innerHTML = "";
    document.body.style.overflow = "";
  }
  addEventListener("popstate", () => { if (ps && !history.state?.solver) hide(); });
  if (history.state?.solver) history.replaceState(null, "");

  // ---------- the page ----------
  function render() {
    const { S, t, v } = ps, sol = S.solution;
    const sub = `${nf1.format(sol.scale_arcsec)}″ a pixel · ${nf0.format(sol.fov_arcmin[0])}′ × ${nf0.format(sol.fov_arcmin[1])}′ of sky · north ${sol.north_deg >= 0 ? "+" : ""}${nf0.format(sol.north_deg)}° from up`;
    const tabs = v.solve.layers.filter((k) => TABS[k]);
    root.classList.toggle("tall", ps.tall);
    root.innerHTML = `
      <header class="ps-head">
        <div class="ps-title"><div class="eyebrow">Explore · plate solving</div><h2>${esc(t.name)} <small>${esc(v.detail)}</small></h2><p class="ps-sub">${sub}</p></div>
        <button class="ps-x" type="button" data-ps="close" aria-label="Close"><svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M5 5l10 10M15 5 5 15"/></svg></button>
      </header>
      <div class="ps-stage" id="psStage">
        <div class="ps-box" id="psBox"><img id="psImg" alt="" draggable="false"><svg id="psSvg" viewBox="0 0 ${sol.width} ${sol.height}" preserveAspectRatio="none"></svg><div class="ps-tags" id="psTags"></div></div>
        <canvas id="psDots"></canvas>
        <div class="ps-info" id="psInfo" hidden></div>
        <button class="ps-fit" type="button" data-ps="fit" aria-label="Fit the photo" hidden>⤢</button>
      </div>
      <button type="button" class="ps-handle" data-ps="grow" aria-label="${ps.tall ? "A smaller list, a bigger photo" : "A bigger list"}"><i></i></button>
      <nav class="ps-tabs">${tabs.map((k) => `<button type="button" data-tab="${k}" class="${k === ps.tab ? "on" : ""}">${TABS[k]}</button>`).join("")}</nav>
      <div class="ps-panel" id="psPanel"></div>`;
    $("#psImg").addEventListener("load", fit, { once: true });
    showTab();
    fit();
  }

  function showTab() {
    for (const b of root.querySelectorAll("[data-tab]")) b.classList.toggle("on", b.dataset.tab === ps.tab);
    if (ps.tab !== "time") tmStop();
    const img = $("#psImg"), bare = ps.tab === "time" && ps.v.solve.starless;
    const src = bare || ps.v.large;
    if (img.getAttribute("src") !== src) img.src = src;
    img.classList.toggle("dim", ps.tab === "time" && !bare);
    ps.lit = null;
    drawOverlay();
    $("#psPanel").innerHTML = panelHtml();
    $("#psPanel").scrollTop = 0;
    info();
    draw();
  }

  // ---------- the photo: fitted, then pinched, dragged, double-tapped ----------
  const box = {};                                // the photo's place at k = 1: left, top, width, height in the stage
  function fit() {
    const stage = $("#psStage");
    if (!stage) return;
    const { width: W, height: H } = ps.S.solution, sw = stage.clientWidth, sh = stage.clientHeight;
    const w = Math.min(sw, (sh * W) / H), h = (w * H) / W;
    Object.assign(box, { l: (sw - w) / 2, t: (sh - h) / 2, w, h, s: w / W, sw, sh });
    const el = $("#psBox");
    el.style.width = `${w}px`;
    el.style.height = `${h}px`;
    el.style.left = `${box.l}px`;
    el.style.top = `${box.t}px`;
    const cv = $("#psDots"), dpr = devicePixelRatio || 1;
    cv.width = Math.round(sw * dpr);
    cv.height = Math.round(sh * dpr);
    cv.style.width = `${sw}px`;
    cv.style.height = `${sh}px`;
    clampZoom();
    applyZoom();
  }
  function clampZoom() {
    const z = ps.z;
    z.k = Math.min(24, Math.max(1, z.k));
    for (const [p, size, room, off] of [["x", box.w, box.sw, box.l], ["y", box.h, box.sh, box.t]]) {
      const big = size * z.k;
      z[p] = big <= room ? (room - big) / 2 - off : Math.min(-off, Math.max(room - big - off, z[p]));
    }
  }
  function applyZoom() {
    const el = $("#psBox"), z = ps.z;
    if (!el) return;
    el.style.transform = `translate(${z.x}px, ${z.y}px) scale(${z.k})`;
    el.style.setProperty("--zk", z.k);
    $(".ps-fit", root).hidden = z.k <= 1.01;
    draw();
  }
  /** Zoom by `f` keeping the stage point (cx, cy) where it is. */
  function zoomAt(f, cx, cy) {
    const z = ps.z, k = Math.min(24, Math.max(1, z.k * f));
    z.x = cx - box.l - ((cx - box.l - z.x) * k) / z.k;
    z.y = cy - box.t - ((cy - box.t - z.y) * k) / z.k;
    z.k = k;
    clampZoom();
    applyZoom();
  }
  const toStage = (px, py) => [box.l + ps.z.x + ps.z.k * box.s * px, box.t + ps.z.y + ps.z.k * box.s * py];
  const toPhoto = (sx, sy) => [(sx - box.l - ps.z.x) / (ps.z.k * box.s), (sy - box.t - ps.z.y) / (ps.z.k * box.s)];
  /** Glide to photo point (px, py) at zoom k (at least where it is, unless `exact`). */
  let glide = 0;
  function zoomTo(px, py, k, exact = false) {
    cancelAnimationFrame(glide);
    const z = ps.z, from = { ...z };
    const to = { k: exact ? k : Math.max(z.k, k) };
    to.x = box.sw / 2 - box.l - to.k * box.s * px;
    to.y = box.sh / 2 - box.t - to.k * box.s * py;
    const keep = ps.z;
    Object.assign(z, to);
    clampZoom();
    Object.assign(to, z);
    Object.assign(z, from);
    const t0 = performance.now();
    const step = (now) => {
      if (!ps || ps.z !== keep) return;
      const f = Math.min(1, (now - t0) / 280), e = 1 - (1 - f) ** 3;
      for (const p of ["k", "x", "y"]) z[p] = from[p] + (to[p] - from[p]) * e;
      applyZoom();
      if (f < 1) glide = requestAnimationFrame(step);
    };
    glide = requestAnimationFrame(step);
  }

  const pts = new Map();
  let gesture = null, lastTap = { t: 0, x: 0, y: 0 };
  root.addEventListener("pointerdown", (e) => {
    const stage = e.target.closest("#psStage");
    if (!stage || e.target.closest("button")) return;
    stage.setPointerCapture(e.pointerId);
    const r = stage.getBoundingClientRect();
    pts.set(e.pointerId, { x: e.clientX - r.left, y: e.clientY - r.top });
    cancelAnimationFrame(glide);
    if (pts.size === 1) gesture = { at: performance.now(), moved: false, ...pts.get(e.pointerId) };
    else if (gesture) gesture.moved = true;
  });
  root.addEventListener("pointermove", (e) => {
    if (!pts.has(e.pointerId)) return;
    const r = $("#psStage").getBoundingClientRect(), p = { x: e.clientX - r.left, y: e.clientY - r.top };
    const before = [...pts.values()];
    const old = pts.get(e.pointerId);
    pts.set(e.pointerId, p);
    if (pts.size >= 2) {
      const after = [...pts.values()];
      const d0 = Math.hypot(before[0].x - before[1].x, before[0].y - before[1].y), d1 = Math.hypot(after[0].x - after[1].x, after[0].y - after[1].y);
      const m0 = [(before[0].x + before[1].x) / 2, (before[0].y + before[1].y) / 2], m1 = [(after[0].x + after[1].x) / 2, (after[0].y + after[1].y) / 2];
      ps.z.x += m1[0] - m0[0];
      ps.z.y += m1[1] - m0[1];
      zoomAt(d0 > 0 ? d1 / d0 : 1, m1[0], m1[1]);
      return;
    }
    if (gesture && Math.hypot(p.x - gesture.x, p.y - gesture.y) > 8) gesture.moved = true;
    if (gesture?.moved && ps.z.k > 1) {
      ps.z.x += p.x - old.x;
      ps.z.y += p.y - old.y;
      clampZoom();
      applyZoom();
    }
  });
  const lift = (e) => {
    if (!pts.has(e.pointerId)) return;
    const p = pts.get(e.pointerId);
    pts.delete(e.pointerId);
    if (pts.size || !gesture) return;
    const g = gesture;
    gesture = null;
    if (e.type === "pointercancel" || g.moved || performance.now() - g.at > 400) return;
    const now = performance.now();
    if (now - lastTap.t < 320 && Math.hypot(p.x - lastTap.x, p.y - lastTap.y) < 40) {   // double tap: 3× here, or back
      lastTap.t = 0;
      if (ps.z.k > 1.01) zoomTo(...toPhoto(box.sw / 2, box.sh / 2), 1, true);
      else zoomTo(...toPhoto(p.x, p.y), 3);
      return;
    }
    lastTap = { t: now, x: p.x, y: p.y };
    tapAt(p.x, p.y);
  };
  root.addEventListener("pointerup", lift);
  root.addEventListener("pointercancel", lift);
  root.addEventListener("wheel", (e) => {
    const stage = e.target.closest("#psStage");
    if (!stage) return;
    e.preventDefault();
    const r = stage.getBoundingClientRect();
    zoomAt(Math.exp(-e.deltaY / 400), e.clientX - r.left, e.clientY - r.top);
  }, { passive: false });
  addEventListener("resize", () => { if (ps?.S) fit(); });

  // ---------- what is on the photo, per tab ----------
  const minR = () => Math.max(ps.S.solution.width, ps.S.solution.height) / 260;
  const starR = (s) => (Math.max(ps.S.solution.width, ps.S.solution.height) * (12 + 3 * Math.min(Math.max(6 - (s.mag ?? 6), 0), 5))) / 1350;
  const tag = (x, y, cls, html, i) => `<span class="ps-tag ${cls}"${i != null ? ` data-i="${i}"` : ""} style="left:${(x / ps.S.solution.width) * 100}%;top:${(y / ps.S.solution.height) * 100}%">${html}</span>`;
  function drawOverlay() {
    const { S } = ps, lit = ps.lit;
    let svg = "", tags = "";
    if (ps.tab === "objects") {
      const named = new Set();
      S.objects.forEach((o, i) => {
        const r = Math.max(o.r || 0, minR()), hl = lit?.kind === "obj" && lit.i === i;
        svg += `<circle class="o ${o.state}${hl ? " hl" : ""}" cx="${o.x}" cy="${o.y}" r="${r}"/>`;
        const label = o.group || o.id;
        if (hl || ((o.state !== "hide") && !named.has(label))) {
          named.add(label);
          tags += tag(o.x + r * 0.72, o.y - r * 0.72, `${o.state}${hl ? " hl" : ""}`, esc(hl && o.group ? `${o.id} · ${o.group}` : label));
        }
      });
      S.stars.forEach((s, i) => {
        const r = starR(s), hl = lit?.kind === "star" && lit.i === i;
        svg += `<circle class="star${hl ? " hl" : ""}" cx="${s.x}" cy="${s.y}" r="${r}"/>`;
        tags += tag(s.x + r * 0.72, s.y - r * 0.72, `star${hl ? " hl" : ""}`, `<svg viewBox="0 0 22 22" aria-hidden="true">${S.star_icon || ""}</svg>${esc(s.name)}`);
      });
    } else if (ps.tab === "ast" && S.ast) {
      S.ast.objects.forEach((o, i) => {
        const tr = o.track, [x1, y1] = tr.at(-1), [x0, y0] = tr[0], hl = lit?.kind === "ast" && lit.i === i;
        svg += `<g class="ast ${o.seen || "no"}${hl ? " hl" : ""}"><polyline points="${tr.map((p) => p.join(",")).join(" ")}"/>
          <circle class="from" cx="${x0}" cy="${y0}" r="0.6"/><circle class="at" cx="${x1}" cy="${y1}" r="${minR() * 1.4}"/></g>`;
        const twice = S.ast.objects.filter((p) => p.name === o.name).length > 1;
        tags += tag(x1 + minR() * 1.2, y1 - minR() * 1.2, `ast ${o.seen || "no"}${hl ? " hl" : ""}`, `${esc(astName(o))}${twice ? ` · ${dayShort(o.night)}` : ""}`);
      });
    }
    $("#psSvg").innerHTML = svg;
    $("#psTags").innerHTML = tags;
  }

  /** The dots (distances, the time machine) on a canvas over the stage, drawn again at every zoom. */
  let drawRaf = 0;
  function draw() {
    if (drawRaf) return;
    drawRaf = requestAnimationFrame(() => { drawRaf = 0; drawNow(); });
  }
  const dotColor = (i) => {
    const d = ps.S.dist;
    if (ps.colour === "dist") return distColor(d.ly[i]);
    return d.c[i] != null ? starRgb(d.c[i]) : "rgb(150,150,150)";
  };
  function tmPos(i, years = ps.tm.years) {
    const d = ps.S.dist, m = ps.S.motion.px[i];
    if (!m) return [d.x[i], d.y[i]];
    const c = ps.tm.follow === "cluster" && ps.S.motion.cluster ? ps.S.motion.cluster.px : [0, 0];
    return [d.x[i] + (m[0] - c[0]) * years, d.y[i] + (m[1] - c[1]) * years];
  }
  function drawNow() {
    const cv = $("#psDots");
    if (!cv || !ps?.S) return;
    const g = cv.getContext("2d"), dpr = devicePixelRatio || 1, d = ps.S.dist;
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, box.sw, box.sh);
    if (!d || (ps.tab !== "dist" && ps.tab !== "time")) return;
    g.save();                                    // only on the photo: a star the time machine carries off it is gone
    g.beginPath();
    g.rect(...toStage(0, 0), box.w * ps.z.k, box.h * ps.z.k);
    g.clip();
    const n = d.x.length;
    const inView = (x, y) => x > -6 && y > -6 && x < box.sw + 6 && y < box.sh + 6;
    const r = Math.min(3.2, 0.8 + 0.5 * Math.log2(ps.z.k));
    // the brighter the star, the bigger its dot, so the whole field still reads as stars, not a carpet
    const size = (i) => Math.min(1.9, Math.max(0.55, (17 - d.g[i]) / 6));
    let hi = null;
    if (ps.tab === "dist") {
      g.globalAlpha = 0.75;
      for (let i = 0; i < n; i++) {
        const [x, y] = toStage(d.x[i], d.y[i]);
        if (!inView(x, y)) continue;
        g.fillStyle = dotColor(i);
        g.beginPath();
        g.arc(x, y, r * size(i), 0, 2 * Math.PI);
        g.fill();
      }
      g.globalAlpha = 1;
      g.font = `600 12px ${getComputedStyle(root).fontFamily}`;
      g.shadowColor = "rgba(0,0,0,0.9)";
      g.shadowBlur = 4;
      for (const [i, what] of [[0, "Nearest"], [d.farthest_i, "Farthest"]]) {
        const [x, y] = toStage(d.x[i], d.y[i]);
        g.fillStyle = dotColor(i);
        g.fillText(`${what} · ${nf0.format(d.ly[i])} ly`, x + 7, y - 6);
      }
      g.shadowBlur = 0;
      if (ps.lit?.kind === "dot") hi = toStage(d.x[ps.lit.i], d.y[ps.lit.i]);
    } else {
      const tm = ps.tm, M = ps.S.motion, y = tm.years, own = !tm.member.size;
      const field = [], members = [];
      for (let i = 0; i < n; i++) (tm.member.has(i) ? members : field).push(i);
      if (tm.trails && y) {
        g.lineWidth = Math.max(0.8, r * 0.55);
        for (const [list, colour, a] of [[field, TM_FIELD, 0.3], [members, TM_MEMBER, 0.45]]) {
          g.strokeStyle = colour;
          g.globalAlpha = a;
          g.beginPath();
          for (const i of list) {
            if (!M.px[i]) continue;
            const [x0, y0] = toStage(...tmPos(i, y * (1 - TM_TAIL))), [x1, y1] = toStage(...tmPos(i));
            if (!inView(x1, y1) && !inView(x0, y0)) continue;
            g.moveTo(x0, y0);
            g.lineTo(x1, y1);
          }
          g.stroke();
        }
      }
      for (const [list, a, big] of [[field, own ? 0.85 : 0.5, own ? 1 : 0.85], [members, 1, 1.6]]) {
        g.globalAlpha = a;
        for (const i of list) {
          const [x, yy] = toStage(...tmPos(i));
          if (!inView(x, yy)) continue;
          g.fillStyle = big > 1 ? TM_MEMBER : own ? dotColor(i) : TM_FIELD;
          g.beginPath();
          g.arc(x, yy, r * big * size(i), 0, 2 * Math.PI);
          g.fill();
        }
      }
      g.globalAlpha = 1;
      if (ps.lit?.kind === "dot") hi = toStage(...tmPos(ps.lit.i));
      const when = $("#psWhen");
      if (when) when.textContent = tmWhen(y);
      const slider = $("#psYears");
      if (slider && document.activeElement !== slider) slider.value = Math.round(y);
    }
    if (hi) {
      g.strokeStyle = "#fff";
      g.lineWidth = 2;
      g.beginPath();
      g.arc(hi[0], hi[1], Math.max(9, r * 4), 0, 2 * Math.PI);
      g.stroke();
    }
    g.restore();
  }

  // ---------- a tap: what is there ----------
  function tapAt(sx, sy) {
    const [px, py] = toPhoto(sx, sy), tol = 20 / (ps.z.k * box.s), S = ps.S;
    let best = null;
    const consider = (kind, i, x, y, r) => {
      const dd = Math.hypot(px - x, py - y);
      const score = dd < tol ? dd : dd <= r ? r : Infinity;    // on it, or inside its ring (the smaller ring wins)
      if (score < (best?.score ?? Infinity)) best = { kind, i, score };
    };
    if (ps.tab === "objects") {
      S.stars.forEach((s, i) => consider("star", i, s.x, s.y, starR(s)));
      S.objects.forEach((o, i) => consider("obj", i, o.x, o.y, Math.max(o.r || 0, minR())));
    } else if (ps.tab === "ast" && S.ast) {
      S.ast.objects.forEach((o, i) => o.track.forEach(([x, y]) => consider("ast", i, x, y, 0)));
    } else if (S.dist) {
      for (let i = 0; i < S.dist.x.length; i++) {
        const [x, y] = ps.tab === "time" ? tmPos(i) : [S.dist.x[i], S.dist.y[i]];
        if (Math.abs(px - x) < tol && Math.abs(py - y) < tol) consider("dot", i, x, y, 0);
      }
    }
    light(best && { kind: best.kind, i: best.i });
  }
  function light(lit, glideTo = false) {
    ps.lit = lit;
    drawOverlay();
    draw();
    info();
    for (const el of root.querySelectorAll("[data-row]")) el.classList.toggle("hl", !!lit && el.dataset.row === `${lit.kind}:${lit.i}`);
    if (glideTo && lit) {
      const S = ps.S;
      const at = lit.kind === "obj" ? [S.objects[lit.i].x, S.objects[lit.i].y, S.objects[lit.i].r]
        : lit.kind === "star" ? [S.stars[lit.i].x, S.stars[lit.i].y, starR(S.stars[lit.i])]
          : lit.kind === "ast" ? [...S.ast.objects[lit.i].track.at(-1), 0]
            : ps.tab === "time" ? [...tmPos(lit.i), 0] : [S.dist.x[lit.i], S.dist.y[lit.i], 0];
      // close enough to see it well: its ring about a third of the photo's width, else 4×
      const k = at[2] > 0 ? Math.min(8, Math.max(1, (box.w / 3) / (2 * at[2] * box.s))) : 4;
      zoomTo(at[0], at[1], k);
    }
  }
  function info() {
    const el = $("#psInfo"), lit = ps.lit, S = ps.S;
    if (!el) return;
    let html = "";
    if (lit?.kind === "obj") {
      const o = S.objects[lit.i];
      html = `<b>${esc(o.id)}</b>${o.name ? ` ${esc(o.name)}` : ""} · ${esc([o.type, o.ly ? fmtLy(o.ly) : null, o.size ? `${o.size}′` : null, o.mag != null ? `mag ${o.mag}` : null].filter(Boolean).join(" · "))}
        <small>${esc(o.group ? `part of ${o.group}, ` : "")}${esc(STATE_WORD[o.state] || "")}</small>`;
    } else if (lit?.kind === "star") {
      const s = S.stars[lit.i];
      html = `<b>${esc(s.name)}</b> ${esc(s.kind || "")}<small>${esc([`mag ${s.mag}`, s.sp, s.ly ? fmtLy(s.ly) : null].filter(Boolean).join(" · "))}</small>`;
    } else if (lit?.kind === "dot") {
      const d = S.dist, i = lit.i, year = +(S.date || "").slice(0, 4) || new Date().getFullYear();
      html = `<b>${nf0.format(d.ly[i])} light-years</b> · G ${d.g[i].toFixed(1)}<small>its light ${lightLeft(d.ly[i], year)}</small>`;
    } else if (lit?.kind === "ast") {
      const o = S.ast.objects[lit.i];
      html = `<b>${esc(astName(o))}</b> ${esc(AST_SEEN[o.seen])}<small>${esc(astMeta(o))}<br>night of ${dayShort(o.night)}, ${astTime(o.start)}–${astTime(o.end)} · ${nf0.format(o.rate_arcsec_h)}″ an hour</small>`;
    }
    el.hidden = !html;
    el.innerHTML = html;
  }
  // ---------- the panel under the photo ----------
  function panelHtml() {
    return { objects: objectsHtml, dist: distHtml, ast: astHtml, time: timeHtml }[ps.tab]();
  }
  function objectsHtml() {
    const S = ps.S, objs = S.objects;
    const meta = (o) => [o.type, o.ly ? fmtLy(o.ly) : null, o.size ? `${o.size}′` : null, o.mag != null ? `mag ${o.mag}` : null].filter(Boolean).join(" · ");
    const rows = objs.map((o, i) => `<button type="button" class="ps-row" data-row="obj:${i}">
        <i class="ps-dot ${o.state}"></i><span><b>${esc(o.id)}</b>${o.name ? ` <small>${esc(o.name)}</small>` : ""}
        <small class="m">${esc(meta(o))}</small><small class="m">${esc([o.group ? `part of ${o.group}` : null, STATE_WORD[o.state]].filter(Boolean).join(" · "))}</small></span></button>`).join("");
    const stars = S.stars.map((s, i) => `<button type="button" class="ps-row" data-row="star:${i}">
        <svg class="ps-star-ic" viewBox="0 0 22 22" aria-hidden="true">${S.star_icon || ""}</svg><span><b>${esc(s.name)}</b> <small>${esc(s.kind || "")}</small>
        <small class="m">${esc([`mag ${s.mag}`, s.sp, s.ly ? fmtLy(s.ly) : null].filter(Boolean).join(" · "))}</small></span></button>`).join("");
    const sol = S.solution;
    return `<p class="ps-sum">${objs.length ? `<b>${objs.length}</b> object${objs.length === 1 ? "" : "s"} from the catalogues in this photo` : "No catalogue objects in this photo"}${S.stars.length ? `, and <b>${S.stars.length}</b> star${S.stars.length === 1 ? "" : "s"} with a name` : ""}.
        Solved ${day(sol.solved)} with ${esc(sol.solver)}. Tap a ring or a row.</p>
      <p class="ps-legend"><span class="parent">Gold</span> the target · <span class="show">red</span> a card of its own · <span class="hide">dashed</span> only in the Universe view</p>
      ${rows ? `<div class="ps-rows">${rows}</div>` : ""}
      ${stars ? `<div class="ps-label">Stars with a name · ${S.stars.length}</div><p class="ps-note">From SIMBAD, brighter than magnitude 8</p><div class="ps-rows">${stars}</div>` : ""}`;
  }

  // the HR diagram, as on the PC: colour across, the true brightness up (the Sun ☉)
  const HR = { x: [-0.5, 3.5], y: [-5.5, 14], w: 300, h: 300, l: 30, b: 22 };
  const hrX = (c) => HR.l + ((Math.min(Math.max(c, HR.x[0]), HR.x[1]) - HR.x[0]) / (HR.x[1] - HR.x[0])) * (HR.w - HR.l - 4);
  const hrY = (m) => 4 + ((Math.min(Math.max(m, HR.y[0]), HR.y[1]) - HR.y[0]) / (HR.y[1] - HR.y[0])) * (HR.h - HR.b - 4);
  function hrSvg(d) {
    const idx = d.c.map((c, i) => (c != null ? i : -1)).filter((i) => i >= 0);
    if (idx.length < 50) return "";
    const dots = idx.map((i) => `<circle cx="${hrX(d.c[i]).toFixed(1)}" cy="${hrY(d.m[i]).toFixed(1)}" r="1.4" fill="${starRgb(d.c[i])}"/>`).join("");
    const ticks = [[1e4, "10⁴"], [1e2, "10²"], [1, "☉"], [1e-2, "10⁻²"]].map(([L, t]) => { const y = hrY(4.67 - 2.5 * Math.log10(L)); return `<text x="${HR.l - 4}" y="${y + 3}" text-anchor="end">${t}</text>`; }).join("");
    return `<div class="ps-label">What kind of stars · HR diagram</div>
      <p class="ps-note">Colour across (hot → cool), true brightness up (the Sun ☉ = 1)</p>
      <svg class="ps-hr" viewBox="0 0 ${HR.w} ${HR.h}"><rect x="${HR.l}" y="4" width="${HR.w - HR.l - 4}" height="${HR.h - HR.b - 4}" class="fr"/>
        <g>${dots}</g><circle class="sun" cx="${hrX(0.82)}" cy="${hrY(4.67)}" r="4"/>
        <g class="ax">${ticks}<text x="${HR.l}" y="${HR.h - 6}">hot</text><text x="${HR.w - 4}" y="${HR.h - 6}" text-anchor="end">cool</text></g></svg>`;
  }
  function histSvg(h) {
    const n = h.counts.length, max = Math.max(...h.counts, 1), W = 300, H = 64, bw = W / n;
    const bars = h.counts.map((c, i) => `<rect x="${i * bw + 0.5}" y="${H - (c / max) * H}" width="${Math.max(bw - 1, 0.5)}" height="${(c / max) * H}" fill="${distColor(10 ** (h.lo + (i + 0.5) * h.dex))}"/>`).join("");
    const ticks = [];
    for (let k = Math.ceil(h.lo); k <= h.lo + n * h.dex; k++) {
      const x = ((k - h.lo) / h.dex) * bw;
      ticks.push(`<line x1="${x}" x2="${x}" y1="${H}" y2="${H + 4}"/><text x="${x}" y="${H + 15}">${nf0.format(10 ** k)}</text>`);
    }
    return `<div class="ps-label">How far · light-years</div><svg class="ps-hist" viewBox="0 -2 ${W} ${H + 20}">${bars}<g class="ax">${ticks.join("")}</g></svg>`;
  }
  function distRows() {
    const d = ps.S.dist, n = d.x.length, year = +(ps.S.date || "").slice(0, 4) || new Date().getFullYear();
    let idx = [...Array(n).keys()];
    if (ps.sort === "far") idx.reverse();
    else if (ps.sort === "bright") idx.sort((a, b) => d.g[a] - d.g[b]);
    const rows = idx.slice(0, ps.shown).map((i) => `<button type="button" class="ps-row" data-row="dot:${i}">
        <i class="ps-dot" style="background:${dotColor(i)}"></i><span><b>${nf0.format(d.ly[i])} light-years</b>${i === 0 ? " <small>the nearest</small>" : i === d.farthest_i ? " <small>the farthest</small>" : ""}
        <small class="m">G ${d.g[i].toFixed(1)} · its light ${lightLeft(d.ly[i], year)}</small></span></button>`).join("");
    return `<div class="ps-rows" id="psDistRows">${rows}</div>${n > ps.shown ? `<button type="button" class="ps-more" data-ps="more">${nf0.format(Math.min(50, n - ps.shown))} more</button>` : ""}`;
  }
  const seg = (attr, cur, opts) => `<div class="ps-seg" role="group">${opts.map(([k, l]) => `<button type="button" ${attr}="${k}" class="${cur === k ? "on" : ""}">${l}</button>`).join("")}</div>`;
  function distHtml() {
    const d = ps.S.dist;
    return `<p class="ps-sum"><b>${nf0.format(d.measured)}</b> of the ${nf0.format(d.found)} stars Siril found have a distance from Gaia:
        the nearest ${nf0.format(d.nearest)} light-years away, half of them within ${nf0.format(d.median)}, the farthest ${nf0.format(d.farthest)}.
        ${d.depth ? `The faintest are about magnitude ${nf1.format(d.depth)}, ${nf0.format(d.eye_times)}× fainter than the eye can see on a dark night.` : ""}
        ${d.kept < d.measured ? `The ${nf0.format(d.kept)} brightest are on the photo.` : ""}</p>
      <div class="ps-line"><span class="ps-note">Dots coloured by</span>${seg("data-colour", ps.colour, [["star", "The star's own"], ["dist", "Distance"]])}</div>
      ${ps.v.solve.s3d ? `<button type="button" class="ps-open ps-3d" data-ps="3d"><svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M10 2.5 17 6.5v7L10 17.5 3 13.5v-7z"/><path d="M3 6.5 10 10.5l7-4M10 10.5v7"/></svg>Look in 3D</button>
        <p class="ps-note">The photo's own stars at their distances: turn it with a finger, two fingers to come closer.</p>` : ""}
      ${histSvg(d.histogram)}
      ${hrSvg(d)}
      <div class="ps-label">The stars</div>${seg("data-sort", ps.sort, [["near", "Nearest"], ["far", "Farthest"], ["bright", "Brightest"]])}
      ${distRows()}
      <p class="ps-credit">${esc(d.credit || "")}</p>`;
  }
  function astHtml() {
    const a = ps.S.ast, objs = a.objects;
    const seen = objs.filter((o) => o.seen === "yes" || o.seen === "faint");
    const nights = a.nights.length === 1 ? day(a.nights[0]) : `these ${a.nights.length} nights`;
    const sum = `On ${nights} IMCCE knows <b>${nf0.format(a.known)}</b> bodies in this field;
      ${objs.length ? `<b>${objs.length}</b> ${objs.length === 1 ? "was" : "were"} bright enough for your telescope (magnitude ${a.limit} or brighter)${seen.length ? `, and your subs show <b>${seen.length === objs.length ? (objs.length === 1 ? "it" : "all of them") : seen.length}</b>` : objs.length === 1 ? ", but it isn't clear in your subs" : ", none of them clear in your subs"}.`
        : `none brighter than magnitude ${a.limit}, too faint for your telescope.`}
      ${a.left ? `${a.left} more night${a.left === 1 ? "" : "s"} not looked at yet (on the PC).` : ""}`;
    const rows = objs.map((o, i) => `<button type="button" class="ps-row" data-row="ast:${i}">
        <i class="ps-dot ast ${o.seen || "no"}"></i><span><b>${esc(astName(o))}</b> <small>${esc(AST_SEEN[o.seen])}</small>
        <small class="m">${esc(astMeta(o))}</small><small class="m">night of ${dayShort(o.night)}, ${astTime(o.start)}–${astTime(o.end)} · ${nf0.format(o.rate_arcsec_h)}″ an hour</small></span></button>`).join("");
    const first = seen[0] || objs[0];
    const orbit = objs.length && self.PHOTONLOG?.solar ? `<a class="ps-link" href="solar.html#${encodeURIComponent(first.number || first.name.replace(/ /g, "_"))}">See ${objs.length === 1 ? "its orbit" : "their orbits"} in the Solar System</a>` : "";
    return `<p class="ps-sum">${sum}</p>
      ${objs.length ? `<p class="ps-note">The stack keeps what stands still, so a moving body is at most a faint streak: the line is the way each one went while you took the subs.</p>` : ""}
      ${rows ? `<div class="ps-rows">${rows}</div>` : ""}${orbit}
      <p class="ps-credit">Positions and sizes IMCCE SkyBoT / SsODNet · stars ESA/Gaia/DPAC</p>`;
  }

  // ---------- the time machine ----------
  const tmMax = () => 2 * (ps.S.motion?.span || 50000);
  function tmWhen(y) {
    y = Math.round(y);
    if (!y) return "Today";
    return y > 0 ? `In ${nf0.format(y)} years` : `${nf0.format(-y)} years ago`;
  }
  let tmRaf = 0;
  function tmStop() {
    cancelAnimationFrame(tmRaf);
    tmRaf = 0;
    const b = $("#psPlay");
    if (b) b.textContent = "▶ Play";
  }
  function tmPlay() {
    if (tmRaf) { tmStop(); return; }
    const max = tmMax();
    if (ps.tm.years >= max) ps.tm.years = 0;
    let last = performance.now();
    const step = (now) => {
      if (!ps?.tm || ps.tab !== "time") { tmRaf = 0; return; }
      ps.tm.years = Math.min(max, ps.tm.years + (max / TM_PLAY_S) * ((now - last) / 1000));
      last = now;
      drawNow();
      if (ps.tm.years >= max) { tmStop(); return; }
      tmRaf = requestAnimationFrame(step);
    };
    tmRaf = requestAnimationFrame(step);
    $("#psPlay").textContent = "❚❚ Pause";
  }
  function timeHtml() {
    const tm = ps.tm, M = ps.S.motion, d = ps.S.dist, cl = M.cluster, f = M.fastest, max = tmMax();
    const clLine = cl ? `<b>${nf0.format(cl.members.length)}</b> of these stars travel together: <b>${esc(cl.label || cl.name)}</b>${cl.ly ? `, ${nf0.format(cl.ly)} light-years away` : ""}, the gold ones on the photo.`
      : "No star cluster here travels as a group: each star goes its own way, the near ones fastest.";
    const fast = f ? `The fastest, ${nf0.format(d.ly[f.i])} light-years away, would cross the whole photo in ${nf0.format(f.cross_years)} years.` : "";
    return `<div class="ps-tm">
        <div class="ps-line"><button type="button" class="ps-btn" id="psPlay" data-ps="play">${tmRaf ? "❚❚ Pause" : "▶ Play"}</button>
          <span class="ps-when" id="psWhen">${tmWhen(tm.years)}</span><button type="button" class="ps-txt" data-ps="today">Today</button></div>
        <input type="range" id="psYears" min="${-max}" max="${max}" step="${max / 200}" value="${Math.round(tm.years)}" aria-label="Years from today">
        <div class="ps-line">${cl ? seg("data-follow", tm.follow, [["sky", "Sky fixed"], ["cluster", `With ${esc(cl.label || cl.name)}`]]) : ""}
          <label class="ps-check"><input type="checkbox" data-trails${tm.trails ? " checked" : ""}> trails</label></div></div>
      <p class="ps-sum">${clLine} ${fast}</p>
      <p class="ps-note">Straight lines, as Gaia measures them today, for ${nf0.format(M.measured)} stars. The nebula and the galaxies stay put: Gaia can't follow their gas or their own stars.${ps.v.solve.starless ? "" : " Without a starless copy the photo is dimmed under the moving stars."}</p>
      <p class="ps-credit">Motions ESA/Gaia/DPAC${cl ? " · the cluster from SIMBAD" : ""}</p>`;
  }

  // ---------- buttons ----------
  root.addEventListener("click", (e) => {
    if (!ps) return;
    const act = e.target.closest("[data-ps]")?.dataset.ps;
    if (act === "close") { close(); return; }
    if (!ps.S) return;
    if (act === "fit") { zoomTo(0, 0, 1, true); return; }
    if (act === "grow") {                        // the handle: the list taller (the photo smaller), and back
      ps.tall = !ps.tall;
      root.classList.toggle("tall", ps.tall);
      e.target.closest("button").setAttribute("aria-label", ps.tall ? "A smaller list, a bigger photo" : "A bigger list");
      requestAnimationFrame(fit);
      return;
    }
    if (act === "more") { ps.shown += 50; repaintPanel(); return; }
    if (act === "3d") { look3d(); return; }
    if (act === "play") { tmPlay(); return; }
    if (act === "today") { tmStop(); ps.tm.years = 0; drawNow(); return; }
    const tab = e.target.closest("[data-tab]")?.dataset.tab;
    if (tab) { ps.tab = tab; showTab(); return; }
    const row = e.target.closest("[data-row]")?.dataset.row;
    if (row) {
      const [kind, i] = row.split(":");
      if (ps.lit?.kind === kind && ps.lit.i === +i) light(null);
      else light({ kind, i: +i }, true);
      return;
    }
    const b = e.target.closest("[data-colour],[data-sort],[data-follow]");
    if (b) {
      if (b.dataset.colour) ps.colour = b.dataset.colour;
      if (b.dataset.sort) { ps.sort = b.dataset.sort; ps.shown = 50; }
      if (b.dataset.follow) ps.tm.follow = b.dataset.follow;
      repaintPanel();
      draw();
    }
  });
  // ---------- Look in 3D ----------
  // The PC page's own 3-D view (stars3d.js, a module, with three.js beside it), on the scene the PC made: media/<name>.
  // scene.json, .atlas.png, .back.jpg. A module and WebGL textures need the copy served (https, or live from the PC):
  // opened as a file, it says so. The phone's Back closes it, back to the plate solving.
  let s3d = null;
  async function look3d() {
    if (location.protocol === "file:") {
      alert("The 3D view needs the copy opened over https (or live from the PC): a page opened as a file can't load it.");
      return;
    }
    const prefix = ps.v.solve.s3d, title = ps.t.name;
    try {
      s3d = await import("./stars3d.js");
    } catch {
      alert("The 3D view isn't in this copy: export it again from the PC.");
      return;
    }
    history.pushState({ solver: true, s3d: true }, "");
    s3d.show(() => Promise.resolve(prefix), title);
    // its × takes it off the page: then the Back this pushed goes too
    const gone = new MutationObserver(() => {
      if (document.querySelector(".s3d")) return;
      gone.disconnect();
      if (history.state?.s3d) history.back();
    });
    gone.observe(document.body, { childList: true });
  }
  addEventListener("popstate", () => { if (s3d && !history.state?.s3d) s3d.close(); });

  /** The panel again (a choice in it changed), where it was scrolled to and the row lit still lit. */
  function repaintPanel() {
    const el = $("#psPanel"), top = el.scrollTop;
    el.innerHTML = panelHtml();
    el.scrollTop = top;
    const lit = ps.lit;
    for (const r of root.querySelectorAll("[data-row]")) r.classList.toggle("hl", !!lit && r.dataset.row === `${lit.kind}:${lit.i}`);
  }
  root.addEventListener("input", (e) => {
    if (e.target.id === "psYears") { tmStop(); ps.tm.years = +e.target.value; drawNow(); }
    if (e.target.matches("[data-trails]")) { ps.tm.trails = e.target.checked; drawNow(); }
  });

  self.PhotonSolver = { open };
})();
