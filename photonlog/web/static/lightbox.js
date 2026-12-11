"use strict";
/* The image viewer both pages share (the imaging database and the Universe view), so a picture opens here
   instead of in a new browser tab.

   Lightbox.open(items, i) shows items[i] and steps through the others with ← →. An item is
     { src, full?, alt?, caption? (HTML), overlay? (HTML drawn over the image), cards? (a function: the Cards button),
       keep? (a function of the quarter turns: once the picture is turned, a Keep button saves the turn to the file;
       it returns a promise, and the page reopens the viewer with the turned picture when it is done) }
   src is the copy shown first; zooming in swaps it for every pixel of `full`, loaded once per item shown.
   rot is quarter turns clockwise; it stays while stepping so the items compare the same way up.
   z is the zoom over the fitted size and (x, y) where the image's centre sits from the stage's, in CSS px.

   Lightbox.compare(items) shows them all at once, side by side (or one above the other, whichever leaves the
   pictures bigger), each with its caption: the same field at the same framing (your photo and the other
   telescopes' pictures cut to its plate solve). They share one view: zooming or dragging in any of them does
   the same in all, so you look round them together. Each is fitted to its pane, small ones blown up, so the
   same place is in the same spot in every pane. An item there may also have
     label (its name on the slider's picker) and region ([x0, y0, x1, y1]: the field inside a bigger picture,
     as fractions of it, so zooming out shows more of it round the field).
   The S key, or the button, turns it into a slider: your photo (the first item) and one other over each other,
   a divider to drag across them. Lightbox.compare(items, { mode: "slider", other: 1 }) opens on the slider.
   Hold (the button, or H) shows the first item alone in the same place, and the other while you hold the mouse
   button down on it; Space held does the same from any view, and letting go goes back to it.
   An item there may have later() instead of a src: a promise of { src, full?, caption? }, asked for only when
   the item is shown (the other versions of a target, each moved onto the first one's pixels by the server).
   An item in Lightbox.open may have compare(): the S key and the button then call it (it opens Lightbox.compare).
   Lightbox.compare(two, { choosers: { groups: [{ label, options: [{ value, label }] }], left, right, pick(side, value, view) } })
   puts a chooser on each side (and a swap button) over the pictures: picking calls pick("left" | "right" | "swap",
   value, view), which opens the comparison again with `view` ({ z, x, y, split, mode, hold } as it was) in opts.view.
   choosers.star (optional): { on(value) -> true | false | null (no star for it), toggle(value) -> a promise } puts a
   star by each chooser, to pick the picture that stands for the target from the comparison. */
(() => {
  const SVG = (d) => `<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true">${d}</svg>`;
  let root, el = {};
  let lb = { items: [], i: 0, rot: 0 };
  let cmp = null;               // the side-by-side view, while it is open
  let lastFocus = null;

  function build() {
    if (root) return;
    root = document.createElement("div");
    root.className = "lightbox";
    root.hidden = true;
    root.setAttribute("role", "dialog");
    root.setAttribute("aria-modal", "true");
    root.setAttribute("aria-label", "Image viewer");
    root.innerHTML = `
      <div class="lb-zoom" hidden></div>
      <div class="lb-pick" role="group" aria-label="Compare your photo with"></div>
      <div class="lb-tools">
        <button class="lb-btn lb-hold" type="button" aria-pressed="false" aria-label="Hold to compare"
          title="Hold to compare (H): the left picture alone; hold the mouse button down on it, or Space, to see the other">
          ${SVG(`<rect x="2.5" y="5.5" width="10" height="10" rx="1"/><path d="M7.5 5.5V3.5h10v10h-5"/>`)}</button>
        <button class="lb-btn lb-mode" type="button"></button>
        <a class="lb-btn lb-open" target="_blank" rel="noopener" aria-label="Open the original in a new tab" title="Open the original in a new tab">
          ${SVG(`<path d="M11.5 3.5h5v5M16.5 3.5 9.5 10.5M14.5 12v4.5h-11v-11H8"/>`)}</a>
        <button class="lb-btn lb-cards" type="button" aria-label="Instagram cards of this image" title="Instagram cards of this image (C)">
          ${SVG(`<rect x="3.5" y="5.5" width="10" height="12" rx="1.5"/><path d="M7 2.5h8a1.5 1.5 0 0 1 1.5 1.5v10"/>`)}</button>
        <button class="lb-btn lb-rotate" type="button" aria-label="Rotate 90° clockwise" title="Rotate (R, Shift+R the other way)">
          ${SVG(`<path d="M16 10a6 6 0 1 1-2-4.5M16 3v3.5h-3.5"/>`)}</button>
        <button class="lb-btn lb-keep" type="button" hidden title="Save this turn to the picture file, so the cards and videos use it too">Keep turn</button>
        <button class="lb-btn lb-full" type="button" aria-label="Fullscreen" title="Fullscreen (F)">
          ${SVG(`<path d="M3.5 7.5v-4h4M12.5 3.5h4v4M16.5 12.5v4h-4M7.5 16.5h-4v-4"/>`)}</button>
        <button class="lb-btn lb-close" type="button" aria-label="Close" title="Close (Esc)">${SVG(`<path d="M5 5l10 10M15 5L5 15"/>`)}</button>
      </div>
      <button class="lb-btn lb-nav lb-prev" type="button" aria-label="Previous">${SVG(`<path d="M12.5 4l-6 6 6 6"/>`)}</button>
      <div class="lb-stage"><div class="lb-rot"><img class="lb-img" alt="" draggable="false"><div class="lb-overlay"></div></div></div>
      <div class="lb-panes"></div>
      <div class="lb-caption"></div>
      <button class="lb-btn lb-nav lb-next" type="button" aria-label="Next">${SVG(`<path d="M7.5 4l6 6-6 6"/>`)}</button>`;
    document.body.append(root);
    for (const k of ["zoom", "pick", "hold", "mode", "open", "cards", "rotate", "keep", "full", "close", "prev", "next", "stage", "rot", "img",
      "overlay", "panes", "caption"]) {
      el[k] = root.querySelector(`.lb-${k}`);
    }
    wire();
  }

  function reveal(compare) {
    if (root.hidden) lastFocus = document.activeElement;
    root.classList.toggle("compare", compare);
    root.hidden = false;
  }

  function open(items, i = 0) {
    if (!items.length) return;
    build();
    endCompare();
    lb = { items, i: Math.min(items.length - 1, Math.max(0, i)), rot: 0 };
    show();
    reveal(false);
    layout();
    el.close.focus();
  }

  function close() {
    if (!root || root.hidden) return;
    if (document.fullscreenElement === root) document.exitFullscreen().catch(() => {});
    root.hidden = true;
    root.classList.remove("can-compare");
    el.img.removeAttribute("src");
    el.overlay.innerHTML = "";
    endCompare();
    lastFocus?.focus?.();
  }

  const isOpen = () => !!root && !root.hidden;

  /** The room the lightbox leaves inside its padding, less what sits below (h0). */
  function room(below = 0) {
    const cs = getComputedStyle(root);
    return [root.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight),
      root.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom) - below];
  }

  /** Give the stage all the room the lightbox leaves (more in fullscreen) and fit the image, as turned, into it. */
  function layout() {
    if (!isOpen()) return;
    if (cmp) { layoutCompare(); return; }
    const capCs = getComputedStyle(el.caption);
    const [sw, sh] = room(el.caption.offsetHeight + parseFloat(capCs.marginTop));
    el.stage.style.width = `${sw}px`;
    el.stage.style.height = `${sh}px`;
    if (!lb.nat) return;
    const [nw, nh] = lb.nat, turned = lb.rot % 2 !== 0;
    let scale = Math.min(sw / (turned ? nh : nw), sh / (turned ? nw : nh));
    if (!document.fullscreenElement) scale = Math.min(scale, 1);
    lb.fit = { dw: nw * scale, dh: nh * scale, sw, sh };
    apply();
  }

  /** Keep the image covering the stage where it is bigger than it, then draw. */
  function apply() {
    if (!lb.fit) return;
    const { dw, dh, sw, sh } = lb.fit, turned = lb.rot % 2 !== 0;
    const mx = Math.max(0, ((turned ? dh : dw) * lb.z - sw) / 2), my = Math.max(0, ((turned ? dw : dh) * lb.z - sh) / 2);
    lb.x = Math.min(mx, Math.max(-mx, lb.x));
    lb.y = Math.min(my, Math.max(-my, lb.y));
    el.rot.style.width = `${dw * lb.z}px`;
    el.rot.style.height = `${dh * lb.z}px`;
    el.rot.style.setProperty("--lb-x", `${lb.x}px`);
    el.rot.style.setProperty("--lb-y", `${lb.y}px`);
    el.rot.style.setProperty("--lb-rot", `${lb.rot * 90}deg`);
    const zoomed = lb.z > 1.001;
    el.stage.classList.toggle("zoomed", zoomed);
    el.zoom.hidden = !zoomed;
    // 100% is one pixel of the image on one pixel of the screen
    const pct = lb.fullW ? `${Math.round(dw * lb.z * devicePixelRatio / lb.fullW * 100)}%` : `${lb.z.toFixed(1)}×`;
    el.zoom.textContent = lb.loading ? `${pct} · loading full resolution…` : pct;
  }

  /** The zoom at which one pixel of the full image is one pixel of the screen, once its size is known. */
  const oneToOne = () => (lb.fullW && lb.fit ? lb.fullW / (lb.fit.dw * devicePixelRatio) : null);

  /** Zoom by f, keeping the point (cx, cy) from the stage's centre where it is. */
  function zoom(f, cx = 0, cy = 0) {
    if (cmp) { zoomCompare(f, 0, cx, cy); return; }
    if (!lb.fit) return;
    const z = Math.min(Math.max(8, (oneToOne() || 0) * 4), Math.max(1, lb.z * f));
    lb.x = cx - (cx - lb.x) * (z / lb.z);
    lb.y = cy - (cy - lb.y) * (z / lb.z);
    lb.z = z;
    if (z > 1.001) loadFull();
    apply();
  }
  function fit() {
    if (cmp) { Object.assign(cmp, { z: 1, x: 0, y: 0 }); applyCompare(); return; }
    lb.z = 1; lb.x = lb.y = 0; apply();
  }
  function pan(dx, dy) {
    if (cmp) { const f = refFit(); if (f) { cmp.x += dx / f.fdw; cmp.y += dy / f.fdh; applyCompare(); } return; }
    lb.x += dx; lb.y += dy; apply();
  }
  function rotate(d) { lb.rot = (lb.rot + d + 4) % 4; showKeep(); layout(); }
  /** The Keep button, while the picture is turned and the page can save the turn. */
  function showKeep() {
    const it = lb.items[lb.i];
    el.keep.hidden = !it?.keep || lb.rot === 0;
    el.keep.disabled = false;
    el.keep.textContent = "Keep turn";
  }
  async function keep() {
    const it = lb.items[lb.i];
    if (!it?.keep || lb.rot === 0 || el.keep.disabled) return;
    el.keep.disabled = true;
    el.keep.textContent = "Saving…";
    try {
      await it.keep(lb.rot);
    } catch (err) {
      el.keep.disabled = false;
      el.keep.textContent = "Keep turn";
      el.caption.insertAdjacentHTML("beforeend", `<br>Could not save the turn: ${String(err.message || err).replace(/[<&]/g, (c) => (c === "<" ? "&lt;" : "&amp;"))}`);
    }
  }
  function toggleFullscreen() {
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    else root.requestFullscreen().catch(() => {});
  }

  function loadFull() {
    const it = lb.items[lb.i];
    if (!it.full || it.full === it.src || lb.fullFor === it.full) return;
    lb.fullFor = it.full;
    lb.loading = true;
    const im = new Image();
    im.onload = () => {
      if (lb.fullFor !== it.full || lb.items[lb.i] !== it) return;
      lb.fullW = im.naturalWidth;
      lb.loading = false;
      el.img.onload = null;
      el.img.src = it.full;
      apply();
    };
    im.onerror = () => { if (lb.fullFor === it.full) { lb.loading = false; apply(); } };
    im.src = it.full;
  }

  /** Show items[i], fitted, once it has loaded so nothing jumps. */
  function show() {
    const it = lb.items[lb.i];
    const token = (lb.token || 0) + 1;
    Object.assign(lb, { fullFor: null, fullW: 0, loading: false, token, z: 1, x: 0, y: 0, nat: null, fit: null });
    el.zoom.hidden = true;
    el.stage.classList.remove("zoomed");
    el.overlay.innerHTML = "";
    const im = new Image();
    im.onload = () => {
      if (lb.token !== token) return;
      el.img.onload = null;
      el.img.src = it.src;
      el.overlay.innerHTML = it.overlay || "";
      lb.nat = [im.naturalWidth, im.naturalHeight];
      layout();
    };
    im.onerror = () => { if (lb.token === token) el.caption.insertAdjacentHTML("beforeend", "<br>Could not load this picture."); };
    im.src = it.src;
    el.img.alt = it.alt || "";
    el.caption.innerHTML = it.caption || "";
    el.prev.hidden = lb.i === 0;
    el.next.hidden = lb.i === lb.items.length - 1;
    el.cards.hidden = !it.cards;
    showKeep();
    el.open.href = it.full || it.src;
    root.classList.toggle("can-compare", !!it.compare);
    if (it.compare) setModeButton(false, "Compare with another version (S)");
  }

  function go(i) {
    const n = Math.min(lb.items.length - 1, Math.max(0, i));
    if (n === lb.i) return;
    lb.i = n;
    show();
  }

  // ---------- side by side, or a slider ----------

  /* The field: what every item shows at zoom 1, fitted to its pane. An item with a region is a bigger picture
     with the field inside it, [x0, y0, x1, y1] as fractions of it (your whole photo round the piece Hubble saw):
     zoomed out, the rest of it shows round the field, and the others are black there. (x, y) is where the
     field's centre sits from the pane's, in fitted field widths and heights (at the current zoom). */
  const SIDE_ICON = SVG(`<rect x="2.5" y="4.5" width="6.5" height="11" rx="1"/><rect x="11" y="4.5" width="6.5" height="11" rx="1"/>`);
  const SLIDER_ICON = SVG(`<rect x="2.5" y="4.5" width="15" height="11" rx="1"/><path d="M10 2.5v15"/>`);

  function compare(items, opts = {}) {
    if (!items.length) return;
    build();
    endCompare();
    lb = { items: [], i: 0, rot: 0 };
    el.img.removeAttribute("src");
    el.caption.innerHTML = "";
    cmp = { z: 1, x: 0, y: 0, cols: true, mode: "side", other: Math.min(Math.max(1, opts.other || 1), items.length - 1), split: 0.5, hold: false, peek: false, panes: [] };
    items.forEach((it, n) => {
      const pane = document.createElement("div");
      pane.className = "lb-pane";
      pane.innerHTML = `<div class="lb-pview"><div class="lb-pimg"><img alt="" draggable="false"></div></div><div class="lb-pcap"></div>`;
      const p = { it, n, el: pane, view: pane.querySelector(".lb-pview"), wrap: pane.querySelector(".lb-pimg"),
        img: pane.querySelector("img"), cap: pane.querySelector(".lb-pcap"), nat: null, fit: null, fullFor: null, started: false };
      p.img.alt = it.alt || "";
      p.cap.innerHTML = it.caption || "";
      cmp.panes.push(p);
      el.panes.append(pane);
    });
    el.divider = document.createElement("div");
    el.divider.className = "lb-divider";
    el.divider.innerHTML = `<span>${SVG(`<path d="M7.5 6l-4 4 4 4M12.5 6l4 4-4 4"/>`)}</span>`;
    el.divider.setAttribute("role", "slider");
    el.divider.setAttribute("aria-label", "Divider between the first picture (left) and the other (right)");
    el.panes.append(el.divider);
    wireDivider(el.divider);
    if (opts.choosers) {
      cmp.choosers = opts.choosers;
      const plain = (s) => String(s).replace(/[<>&"]/g, "");
      const options = (sel) => opts.choosers.groups.map((g) => `<optgroup label="${plain(g.label)}">${g.options.map((o) =>
        `<option value="${plain(o.value)}"${o.value === sel ? " selected" : ""}>${plain(o.label)}</option>`).join("")}</optgroup>`).join("");
      el.pick.className = "lb-pick choosers";
      el.pick.innerHTML = `${starBtn("left")}<select data-lb-side="left" aria-label="Left picture">${options(opts.choosers.left)}</select>
        <button type="button" data-lb-swap aria-label="Swap the sides" title="Swap the sides">${SVG(`<path d="M4 7h11M12 4l3 3-3 3M16 13H5M8 10l-3 3 3 3"/>`)}</button>
        <select data-lb-side="right" aria-label="Right picture">${options(opts.choosers.right)}</select>${starBtn("right")}`;
      drawStars();
    } else {
      el.pick.innerHTML = items.length > 2 ? items.slice(1).map((it, k) => `<button type="button" data-lb-pick="${k + 1}">${
        (it.label || `${k + 2}`).replace(/[<&]/g, "")}</button>`).join("") : "";
    }
    if (opts.view) Object.assign(cmp, { z: opts.view.z, x: opts.view.x, y: opts.view.y, split: opts.view.split });   // as it was, with another picture
    el.zoom.hidden = true;
    reveal(true);
    root.classList.toggle("can-hold", items.length > 1);
    root.classList.toggle("alone", items.length < 2);
    setMode(opts.mode === "slider" && items.length > 1 ? "slider" : "side");
    if (opts.view?.hold && items.length > 1) setHold(true);
    el.close.focus();
  }

  /** What the viewer is looking at, to carry over when a picture is swapped for another. */
  const viewOf = () => ({ z: cmp.z, x: cmp.x, y: cmp.y, split: cmp.split, mode: cmp.mode, hold: cmp.hold });

  /** The star by a chooser: the picture on that side is the target's (filled), can be made it (hollow), or can't (none). */
  const starBtn = (side) => (cmp.choosers.star ? `<button type="button" class="lb-star" data-lb-star="${side}"></button>` : "");
  function drawStars() {
    const st = cmp?.choosers?.star;
    if (!st) return;
    for (const b of el.pick.querySelectorAll("[data-lb-star]")) {
      const on = st.on(cmp.choosers[b.dataset.lbStar]);
      b.hidden = on == null;
      b.textContent = on ? "\u2605" : "\u2606";
      b.classList.toggle("on", !!on);
      b.setAttribute("aria-pressed", String(!!on));
      b.title = on ? "The target's picture \u00b7 click to go back to the newest processed image" : "Make this the target's picture";
      b.setAttribute("aria-label", b.title);
    }
  }
  async function toggleStar(side) {
    const st = cmp?.choosers?.star;
    if (!st) return;
    const c = cmp;
    try { await st.toggle(c.choosers[side]); } catch (err) { console.warn(err); }
    if (cmp === c) drawStars();
  }

  /** Hold: the first picture alone where the slider puts both, the other one there while held (cmp.peek). */
  function setHold(on) {
    if (!cmp || cmp.panes.length < 2) return;
    cmp.hold = on;
    cmp.peek = false;
    if (on && cmp.mode !== "slider") setMode("slider");
    root.classList.toggle("hold", on);
    root.classList.remove("peek");
    el.hold.classList.toggle("on", on);
    el.hold.setAttribute("aria-pressed", String(on));
    applyCompare();
  }
  function setPeek(on) {
    if (!cmp?.hold || cmp.peek === on) return;
    cmp.peek = on;
    root.classList.toggle("peek", on);
    applyCompare();
  }
  let spaceFrom = null;          // the view Space was pressed in, to go back to

  /** Start a pane's picture, the first time it is shown: at once, or once its later() has said where it is. */
  function ensure(p) {
    if (p.started) return;
    p.started = true;
    const load = () => {
      const im = new Image();
      im.onload = () => {
        if (!cmp || !cmp.panes.includes(p)) return;
        p.img.src = p.it.src;
        p.nat = [im.naturalWidth, im.naturalHeight];
        layoutCompare();
      };
      im.onerror = () => p.cap.insertAdjacentHTML("beforeend", "<br>Could not load this picture.");
      im.src = p.it.src;
    };
    if (!p.it.later) { load(); return; }
    p.cap.insertAdjacentHTML("beforeend", `<br>${p.it.waiting || "Loading…"}`);
    p.it.later().then((r) => {
      if (!cmp || !cmp.panes.includes(p)) return;
      Object.assign(p.it, r, { later: null });
      p.cap.innerHTML = p.it.caption || "";
      layoutCompare();           // the caption's height may have changed
      load();
    }, (err) => {
      if (cmp?.panes.includes(p)) p.cap.insertAdjacentHTML("beforeend", `<br>${String(err?.message || err).replace(/[<&]/g, "")}`);
    });
  }

  function endCompare() {
    if (!cmp) return;
    cmp = null;
    el.panes.innerHTML = "";
    el.panes.removeAttribute("style");
    el.panes.className = "lb-panes";
    el.pick.innerHTML = "";
    el.pick.className = "lb-pick";
    root.classList.remove("compare", "slider", "hold", "peek", "can-hold");
    el.hold.classList.remove("on");
    spaceFrom = null;
  }

  /** Side by side, or one over the other with a divider to drag across (your photo left, another right). */
  function setMode(mode) {
    if (mode === "slider" && cmp.panes.length < 2) return;     // one picture alone (a crop of a frame): nothing to slide over
    if (mode !== "slider" && cmp.hold) {            // side by side: no more holding
      cmp.hold = cmp.peek = false;
      root.classList.remove("hold", "peek");
      el.hold.classList.remove("on");
    }
    cmp.mode = mode;
    const slider = mode === "slider";
    root.classList.toggle("slider", slider);
    setModeButton(slider);
    for (const b of el.pick.querySelectorAll("[data-lb-pick]")) b.classList.toggle("on", +b.dataset.lbPick === cmp.other);
    cmp.panes.forEach((p) => {
      const shown = !slider || p.n === 0 || p.n === cmp.other;
      p.el.hidden = !shown;
      p.el.classList.toggle("lb-left", slider && p.n === 0);
      p.el.classList.toggle("lb-right", slider && p.n === cmp.other);
      if (shown) ensure(p);
    });
    layoutCompare();
  }

  /** The mode button shows what a press turns it into (title: the single viewer's own words, where it opens a comparison). */
  function setModeButton(slider, title = "") {
    el.mode.innerHTML = slider ? SIDE_ICON : SLIDER_ICON;
    el.mode.title = title || (slider ? "Side by side (S)" : "Slider (S)");
    el.mode.setAttribute("aria-label", title ? title.replace(/ \(S\)$/, "") : slider ? "Side by side" : "Slider");
  }

  const shownPanes = () => cmp.panes.filter((p) => !p.el.hidden);

  /** Side by side or one above the other, whichever shows the pictures bigger (a slider: one place for all);
   *  every picture the same height whatever its caption, so the same place sits at the same height in each. */
  function layoutCompare() {
    const panes = shownPanes(), slider = cmp.mode === "slider";
    const n = slider ? 1 : panes.length, gap = 10;
    const [sw, sh] = room();
    const nat = panes.find((p) => p.nat);
    const capH = () => Math.max(0, ...panes.map((p) => p.cap.offsetHeight + 6));
    if (nat && !slider) {
      const [fw, fh] = fieldSize(nat), a = fw / fh;
      const fitted = (w, h) => Math.min(w, h * a) * Math.min(w / a, h);          // the field's area in a w × h box
      const c = capH(), cols = fitted((sw - gap * (n - 1)) / n, sh - c), rows = fitted(sw, (sh - gap * (n - 1)) / n - c);
      cmp.cols = cols >= rows;
    }
    Object.assign(el.panes.style, { width: `${sw}px`, height: `${sh}px`, gap: `${gap}px`,
      gridTemplateColumns: !slider && cmp.cols ? `repeat(${n}, minmax(0, 1fr))` : "minmax(0, 1fr)",
      gridTemplateRows: !slider && !cmp.cols ? `repeat(${n}, minmax(0, 1fr))` : "minmax(0, 1fr)" });
    const viewH = Math.max(0, (slider || cmp.cols ? sh : (sh - gap * (n - 1)) / n) - capH());
    for (const p of panes) p.view.style.height = `${viewH}px`;
    for (const p of panes) {
      const pw = p.view.clientWidth, ph = p.view.clientHeight;
      if (!p.nat || !pw || !ph) { p.fit = null; continue; }
      const [fw, fh] = fieldSize(p), s = Math.min(pw / fw, ph / fh);
      p.fit = { fdw: fw * s, fdh: fh * s, pw, ph };
    }
    el.divider.style.height = `${viewH}px`;
    applyCompare();
  }

  /** The field's size in the item's own pixels (its region of it, or all of it). */
  function fieldSize(p) {
    const r = p.it.region || [0, 0, 1, 1];
    return [p.nat[0] * (r[2] - r[0]), p.nat[1] * (r[3] - r[1])];
  }

  /** Where each picture lies round the field's centre at zoom z, in fitted field widths and heights:
   *  [left, top, right, bottom] of all of them together. */
  function extent(z) {
    let e = null;
    for (const p of shownPanes()) {
      if (!p.fit) continue;
      const r = p.it.region || [0, 0, 1, 1], w = z / (r[2] - r[0]), h = z / (r[3] - r[1]);
      const ox = (0.5 - (r[0] + r[2]) / 2) * w, oy = (0.5 - (r[1] + r[3]) / 2) * h;
      const b = [ox - w / 2, oy - h / 2, ox + w / 2, oy + h / 2];
      e = e ? [Math.min(e[0], b[0]), Math.min(e[1], b[1]), Math.max(e[2], b[2]), Math.max(e[3], b[3])] : b;
    }
    return e;
  }

  const refFit = () => shownPanes().find((p) => p.fit)?.fit;

  /** How far out the zoom goes: the field fitted (1), or further where a picture has more round it, until it all fits. */
  function minZoom() {
    const f = refFit(), e = extent(1);
    if (!f || !e) return 1;
    return Math.min(1, (f.pw / f.fdw) / (e[2] - e[0]), (f.ph / f.fdh) / (e[3] - e[1]));
  }

  /** Keep the pictures covering the panes where they are bigger than them (else in the middle), then draw. */
  function applyCompare() {
    const f = refFit(), e = extent(cmp.z);
    if (f && e) {
      const hx = f.pw / 2 / f.fdw, hy = f.ph / 2 / f.fdh;
      cmp.x = e[2] - e[0] >= 2 * hx ? Math.min(-hx - e[0], Math.max(hx - e[2], cmp.x)) : -(e[0] + e[2]) / 2;
      cmp.y = e[3] - e[1] >= 2 * hy ? Math.min(-hy - e[1], Math.max(hy - e[3], cmp.y)) : -(e[1] + e[3]) / 2;
      cmp.movable = e[2] - e[0] > 2 * hx + 0.5 / f.fdw || e[3] - e[1] > 2 * hy + 0.5 / f.fdh;
    }
    for (const p of shownPanes()) {
      if (!p.fit) continue;
      const { fdw, fdh } = p.fit, r = p.it.region || [0, 0, 1, 1];
      const w = fdw * cmp.z / (r[2] - r[0]), h = fdh * cmp.z / (r[3] - r[1]);
      p.wrap.style.width = `${w}px`;
      p.wrap.style.height = `${h}px`;
      p.wrap.style.setProperty("--lb-x", `${cmp.x * fdw + (0.5 - (r[0] + r[2]) / 2) * w}px`);
      p.wrap.style.setProperty("--lb-y", `${cmp.y * fdh + (0.5 - (r[1] + r[3]) / 2) * h}px`);
      if (w > p.nat[0] * 1.05) loadFullPane(p);            // blown up past its pixels: every pixel there is
    }
    if (cmp.mode === "slider") {
      const right = shownPanes().find((p) => p.n !== 0);
      const split = cmp.hold ? (cmp.peek ? 0 : 1) : cmp.split;
      if (right) right.view.style.clipPath = `inset(0 0 0 ${split * 100}%)`;
      el.divider.style.left = `${cmp.split * 100}%`;
    }
    for (const p of cmp.panes) if (cmp.mode !== "slider" || p.n === 0) p.view.style.clipPath = "";
    el.panes.classList.toggle("zoomed", !!cmp.movable);
    const off = Math.abs(cmp.z - 1) > 0.001;
    el.zoom.hidden = !off;
    el.zoom.textContent = `${cmp.z < 1 ? cmp.z.toFixed(2) : cmp.z.toFixed(1)}×`;
  }

  /** Zoom by f keeping the point (cx, cy), in CSS px from pane i's centre, where it is in every pane. */
  function zoomCompare(f, i, cx = 0, cy = 0) {
    const fit = cmp.panes[i]?.fit || refFit();
    if (!fit) return;
    const z = Math.min(16, Math.max(minZoom(), cmp.z * f));
    const ux = cx / fit.fdw, uy = cy / fit.fdh;
    cmp.x = ux - (ux - cmp.x) * (z / cmp.z);
    cmp.y = uy - (uy - cmp.y) * (z / cmp.z);
    cmp.z = z;
    applyCompare();
  }

  /** A pane swaps its picture for every pixel of it (your photo's full copy) once it is blown up past its own. */
  function loadFullPane(p) {
    const full = p.it.full;
    if (!full || full === p.it.src || p.fullFor) return;
    p.fullFor = full;
    const im = new Image();
    im.onload = () => { if (cmp && cmp.panes.includes(p)) p.img.src = full; };
    im.src = full;
  }

  /** The slider's divider: drag it (or click along the bar under it) to uncover more of one or the other. */
  function wireDivider(d) {
    let id = null;
    const to = (e) => {
      const r = el.panes.getBoundingClientRect();
      cmp.split = Math.min(1, Math.max(0, (e.clientX - r.left) / r.width));
      applyCompare();
    };
    d.addEventListener("pointerdown", (e) => {
      e.stopPropagation();                      // not a drag of the pictures
      id = e.pointerId;
      try { d.setPointerCapture(id); } catch { /* gone already */ }
    });
    d.addEventListener("pointermove", (e) => { if (e.pointerId === id) to(e); });
    const end = (e) => { if (e.pointerId === id) id = null; };
    d.addEventListener("pointerup", end);
    d.addEventListener("pointercancel", end);
    d.addEventListener("click", (e) => e.stopPropagation());
    d.addEventListener("dblclick", (e) => e.stopPropagation());
  }

  // ---------- keys, pointer ----------

  function onKey(e) {
    if (!isOpen()) return;
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const zoomed = cmp ? !!cmp.movable : lb.z > 1.001;
    const panBy = { ArrowLeft: [1, 0], ArrowRight: [-1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }[e.key];
    const it = lb.items[lb.i];
    const step = cmp ? refFit() : lb.fit && { pw: lb.fit.sw, ph: lb.fit.sh };
    let done = true;
    if (e.key === "Escape") close();
    // the arrows look round a zoomed picture; not zoomed, ← → step through the pictures
    else if (panBy && zoomed && step) pan(panBy[0] * step.pw / 4, panBy[1] * step.ph / 4);
    else if (!cmp && (e.key === "ArrowLeft" || e.key === "ArrowRight")) go(lb.i + (e.key === "ArrowLeft" ? -1 : 1));
    else if (e.key === "f" || e.key === "F") toggleFullscreen();
    else if (cmp && e.key === " ") {
      if (!e.repeat && cmp.panes.length > 1 && !spaceFrom) {
        spaceFrom = { mode: cmp.mode, hold: cmp.hold };
        if (!cmp.hold) setHold(true);
        setPeek(true);
      }
    }
    else if (cmp && (e.key === "h" || e.key === "H")) setHold(!cmp.hold);
    else if (cmp && (e.key === "s" || e.key === "S")) setMode(cmp.mode === "slider" ? "side" : "slider");
    else if (!cmp && (e.key === "s" || e.key === "S") && it?.compare) it.compare();
    else if (!cmp && (e.key === "r" || e.key === "R")) rotate(e.shiftKey ? -1 : 1);
    else if (!cmp && (e.key === "c" || e.key === "C") && it?.cards) { close(); it.cards(); }
    else if (e.key === "+" || e.key === "=") zoom(1.5);
    else if (e.key === "-" || e.key === "_") zoom(1 / 1.5);
    else if (e.key === "0") fit();
    else done = false;          // Tab, Enter on a focused button …
    // the page's own keys (closing its window on Escape, its shortcuts) wait while the viewer is open
    if (done) e.preventDefault();
    e.stopImmediatePropagation();
  }

  /** Wheel zooms where the pointer is, dragging moves the zoomed picture, a double click zooms in and back.
   *  area: the element listened on; at(e): where the pointer is, as onZoom(f, ...at(e)) takes it (f null: the
   *  double click's zoom); isZoomed(): now (a double click goes back)? canDrag(): is there anywhere to move to? */
  function pointer(area, at, onZoom, onFit, isZoomed, onDrag, onClick, canDrag = isZoomed) {
    area.addEventListener("wheel", (e) => {
      e.preventDefault();
      const dy = e.deltaMode === 1 ? e.deltaY * 33 : e.deltaY;
      onZoom(Math.exp(-dy * 0.002), ...at(e));
    }, { passive: false });
    area.addEventListener("dblclick", (e) => { if (isZoomed()) onFit(); else onZoom(null, ...at(e)); });
    let drag = null;
    // two fingers on a touch screen: pinching zooms round the point between them, moving them together pans
    const touches = new Map();
    let pinch = null;
    const twoFingers = () => {
      const [a, b] = [...touches.values()];
      return { d: Math.hypot(a.x - b.x, a.y - b.y) || 1, mx: (a.x + b.x) / 2, my: (a.y + b.y) / 2, target: a.target };
    };
    area.addEventListener("pointerdown", (e) => {
      if (e.pointerType === "touch") {
        touches.set(e.pointerId, { x: e.clientX, y: e.clientY, target: e.target });
        try { area.setPointerCapture(e.pointerId); } catch { /* gone already */ }
        if (touches.size === 2) { pinch = twoFingers(); drag = null; area.dataset.dragged = "1"; return; }
        if (touches.size > 2) return;
      }
      if (e.button !== 0 || !canDrag()) return;
      drag = { id: e.pointerId, lx: e.clientX, ly: e.clientY, moved: 0 };
      try { area.setPointerCapture(e.pointerId); } catch { /* a pointer already gone: the drag still follows it */ }
    });
    area.addEventListener("pointermove", (e) => {
      if (touches.has(e.pointerId)) {
        Object.assign(touches.get(e.pointerId), { x: e.clientX, y: e.clientY });
        if (pinch && touches.size === 2) {
          const now = twoFingers();
          onDrag(now.mx - pinch.mx, now.my - pinch.my);
          onZoom(now.d / pinch.d, ...at({ clientX: now.mx, clientY: now.my, target: now.target }));
          pinch = now;
          return;
        }
      }
      if (!drag || e.pointerId !== drag.id) return;
      const dx = e.clientX - drag.lx, dy = e.clientY - drag.ly;
      drag.moved += Math.abs(dx) + Math.abs(dy);
      if (drag.moved > 3) area.classList.add("dragging");
      drag.lx = e.clientX; drag.ly = e.clientY;
      onDrag(dx, dy);
    });
    const endDrag = (e) => {
      if (touches.delete(e.pointerId) && pinch && touches.size < 2) {
        pinch = null; area.dataset.dragged = "1";                 // the lift is no tap; the next tap still is
        setTimeout(() => { if (!touches.size) area.dataset.dragged = ""; }, 350);
      }
      if (!drag || e.pointerId !== drag.id) return;
      area.classList.remove("dragging");
      area.dataset.dragged = drag.moved > 3 ? "1" : "";
      drag = null;
    };
    area.addEventListener("pointerup", endDrag);
    area.addEventListener("pointercancel", endDrag);
    area.addEventListener("click", (e) => {
      const dragged = area.dataset.dragged;
      area.dataset.dragged = "";
      if (!dragged) onClick(e);
    });
  }

  function wire() {
    addEventListener("keydown", onKey, true);
    el.close.addEventListener("click", close);
    el.prev.addEventListener("click", () => go(lb.i - 1));
    el.next.addEventListener("click", () => go(lb.i + 1));
    el.rotate.addEventListener("click", (e) => rotate(e.shiftKey ? -1 : 1));
    el.keep.addEventListener("click", keep);
    el.cards.addEventListener("click", () => { const it = lb.items[lb.i]; if (it.cards) { close(); it.cards(); } });
    if (document.fullscreenEnabled) el.full.addEventListener("click", toggleFullscreen);
    else el.full.hidden = true;
    document.addEventListener("fullscreenchange", () => {
      const on = document.fullscreenElement === root;
      el.full.title = on ? "Exit fullscreen (F)" : "Fullscreen (F)";
      el.full.setAttribute("aria-label", on ? "Exit fullscreen" : "Fullscreen");
      layout();
    });
    addEventListener("resize", layout);

    // one picture: a double click goes to one image pixel per screen pixel and back
    const stage = el.stage;
    const fromCentre = (e) => { const r = stage.getBoundingClientRect(); return [e.clientX - r.left - r.width / 2, e.clientY - r.top - r.height / 2]; };
    pointer(stage, fromCentre,
      (f, cx, cy) => zoom(f ?? Math.max(2, oneToOne() || 4), cx, cy), fit, () => lb.z > 1.001,
      (dx, dy) => { lb.x += dx; lb.y += dy; apply(); },
      (e) => { if (e.target === stage && lb.z <= 1.001) close(); });       // the dark around a fitted image closes
    // side by side: the pane under the pointer leads, every pane follows
    const inPane = (e) => {
      const pane = e.target.closest(".lb-pane"), i = cmp ? cmp.panes.findIndex((p) => p.el === pane) : -1;
      if (i < 0) return [0, 0, 0];
      const r = cmp.panes[i].view.getBoundingClientRect();
      return [i, e.clientX - r.left - r.width / 2, e.clientY - r.top - r.height / 2];
    };
    pointer(el.panes, inPane, (f, i, cx, cy) => cmp && zoomCompare(f ?? 3, i, cx, cy), fit,
      () => !!cmp && Math.abs(cmp.z - 1) > 0.001, (dx, dy) => pan(dx, dy),
      (e) => { if (e.target.classList.contains("lb-pview") && cmp && !cmp.movable && Math.abs(cmp.z - 1) <= 0.001) close(); },
      () => !!cmp?.movable);              // the dark round them closes; drag wherever there is more to see
    el.hold.addEventListener("click", () => setHold(!cmp?.hold));
    // hold: the other picture while the mouse button is down on the pictures (dragging still moves them)
    el.panes.addEventListener("pointerdown", (e) => { if (e.button === 0 && cmp?.hold && !e.target.closest(".lb-divider")) setPeek(true); });
    for (const ev of ["pointerup", "pointercancel", "pointerleave"]) el.panes.addEventListener(ev, () => { if (cmp?.hold && !spaceFrom) setPeek(false); });
    addEventListener("keyup", (e) => {
      if (e.key !== " " || !spaceFrom || !cmp) return;
      const was = spaceFrom;
      spaceFrom = null;
      setPeek(false);
      if (!was.hold) { setHold(false); setMode(was.mode); }
      e.preventDefault();
    }, true);
    el.mode.addEventListener("click", () => (cmp ? setMode(cmp.mode === "slider" ? "side" : "slider") : lb.items[lb.i]?.compare?.()));
    el.pick.addEventListener("click", (e) => {
      const b = e.target.closest("[data-lb-pick]");
      if (b && cmp) { cmp.other = +b.dataset.lbPick; setMode("slider"); }
      else if (cmp?.choosers && e.target.closest("[data-lb-swap]")) cmp.choosers.pick("swap", "", viewOf());
      else if (cmp?.choosers && e.target.closest("[data-lb-star]")) toggleStar(e.target.closest("[data-lb-star]").dataset.lbStar);
    });
    el.pick.addEventListener("change", (e) => {
      const s = e.target.closest("[data-lb-side]");
      if (s && cmp?.choosers) cmp.choosers.pick(s.dataset.lbSide, s.value, viewOf());
    });

    root.addEventListener("click", (e) => {
      if (e.target === root) close();
      e.stopPropagation();          // the page underneath doesn't act on clicks in the viewer
    });
  }

  window.Lightbox = { open, compare, close, isOpen };
})();
