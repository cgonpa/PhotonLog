/* The Solar System view: the asteroids your subs caught (library/orbits.py), on their real orbits, among the
   planets and the real main belt, on any date.

   Positions come from Kepler's equation: each body's osculating elements (JPL's SBDB for the asteroids, JPL's
   approximate elements for the planets, Standish 1992, valid 1800–2050), J2000 ecliptic, heliocentric.
   Frame: 1 unit = 1 AU; three.js x is the ecliptic x (to the March equinox), y the ecliptic north pole,
   z = −ecliptic y, so the ecliptic is the horizontal plane.

   On a night one of them crossed your field, a line of sight runs from the Earth through the asteroid and on to
   your target, light-years behind it: the asteroid is on that line, which is why it is in your subs.

   Your own pictures of the Sun, the Moon and the planets (library/orbits.py own_bodies) are in it too: each night
   you shot one, a line of sight runs from the Earth to it, and the Moon's place and phase come from Meeus'
   Astronomical Algorithms (ch. 47, its main terms: a few hundred km, a fraction of a degree). */

const THREE = await import("./vendor/three.module.min.js").catch(() => null);

const $ = (s, r = document) => r.querySelector(s);
// inside the Universe view, as its Solar tab (universe.js): its bar above has the way back and full screen
if (new URLSearchParams(location.search).has("embed")) document.documentElement.classList.add("embed");
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const clamp = (x, a, b) => Math.min(b, Math.max(a, x));
const D2R = Math.PI / 180;
const OBL = 23.4392911 * D2R;           // the obliquity of the ecliptic at J2000
const J2000 = 2451545.0;
const AU_KM = 149597870.7;
const LIGHT_MIN_PER_AU = 499.004784 / 60;
const jdOf = (ms) => ms / 86400000 + 2440587.5;
const msOf = (jd) => (jd - 2440587.5) * 86400000;
const nf0 = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
const sig = (x, d = 2) => Number(x.toPrecision(d + (x >= 10 ? 1 : 0))).toString();

function fail(html) {
  $("#uvError").innerHTML = html;
  $("#uvError").hidden = false;
}
if (!THREE) {
  fail(`The 3-D engine isn't there yet. Start PhotonLog once while online: it downloads three.js into <code>photonlog/web/static/vendor/</code>.`);
  throw new Error("three.js missing");
}

// ---------- orbits ----------
// [a, da, e, de, I, dI, L, dL, ϖ, dϖ, Ω, dΩ] at J2000 and per Julian century
const PLANETS = [
  { name: "Mercury", c: "#a7a29a", s: 5, el: [0.38709927, 0.00000037, 0.20563593, 0.00001906, 7.00497902, -0.00594749, 252.25032350, 149472.67411175, 77.45779628, 0.16047689, 48.33076593, -0.12534081] },
  { name: "Venus", c: "#d9c08a", s: 6, el: [0.72333566, 0.00000390, 0.00677672, -0.00004107, 3.39467605, -0.00078890, 181.97909950, 58517.81538729, 131.60246718, 0.00268329, 76.67984255, -0.27769418] },
  { name: "Earth", c: "#6f9fc4", s: 7, el: [1.00000261, 0.00000562, 0.01671123, -0.00004392, -0.00001531, -0.01294668, 100.46457166, 35999.37244981, 102.93768193, 0.32327364, 0, 0] },
  { name: "Mars", c: "#c47b55", s: 6, el: [1.52371034, 0.00001847, 0.09339410, 0.00007882, 1.84969142, -0.00813131, -4.55343205, 19140.30268499, -23.94362959, 0.44441088, 49.55953891, -0.29257343] },
  { name: "Jupiter", c: "#c9a77c", s: 10, el: [5.20288700, -0.00011607, 0.04838624, -0.00013253, 1.30439695, -0.00183714, 34.39644051, 3034.74612775, 14.72847983, 0.21252668, 100.47390909, 0.20469106] },
  { name: "Saturn", c: "#d8c08f", s: 9, el: [9.53667594, -0.00125060, 0.05386179, -0.00050991, 2.48599187, 0.00193609, 49.95424423, 1222.49362201, 92.59887831, -0.41897216, 113.66242448, -0.28867794] },
  { name: "Uranus", c: "#8fc7c9", s: 8, el: [19.18916464, -0.00196176, 0.04725744, -0.00004397, 0.77263783, -0.00242939, 313.23810451, 428.48202785, 170.95427630, 0.40805281, 74.01692503, 0.04240589] },
  { name: "Neptune", c: "#6f86c9", s: 8, el: [30.06992276, 0.00026291, 0.00859048, 0.00005105, 1.77004347, 0.00035372, -55.12002969, 218.45945325, 44.96476227, -0.32241464, 131.78422574, -0.00508664] },
];

/** {a, e, i, om, w, M} (AU, degrees) of a planet on a date. */
function planetElements(p, jd) {
  const T = (jd - J2000) / 36525, q = p.el;
  const at = (k) => q[k] + q[k + 1] * T;
  const a = at(0), e = at(2), i = at(4), L = at(6), wbar = at(8), om = at(10);
  return { a, e, i, om, w: wbar - om, M: L - wbar };
}

/** {a, e, i, om, w, M} of an asteroid on a date, from JPL's elements at their epoch (two-body motion). */
function asteroidElements(o, jd) {
  return { a: o.a, e: o.e, i: o.i, om: o.om, w: o.w, M: o.ma + (0.9856076686 / o.a ** 1.5) * (jd - o.epoch) };
}

function eccentric(M, e) {
  M = ((M % (2 * Math.PI)) + 3 * Math.PI) % (2 * Math.PI) - Math.PI;
  let E = e < 0.8 ? M + e * Math.sin(M) : Math.PI * Math.sign(M || 1);
  for (let k = 0; k < 12; k++) {
    const d = (E - e * Math.sin(E) - M) / (1 - e * Math.cos(E));
    E -= d;
    if (Math.abs(d) < 1e-10) break;
  }
  return E;
}

/** The orbit's two in-plane axes in ecliptic coordinates: P towards perihelion, Q 90° ahead. */
function axes(el) {
  const O = el.om * D2R, w = el.w * D2R, I = el.i * D2R;
  const cO = Math.cos(O), sO = Math.sin(O), cw = Math.cos(w), sw = Math.sin(w), cI = Math.cos(I), sI = Math.sin(I);
  return [[cO * cw - sO * sw * cI, sO * cw + cO * sw * cI, sw * sI], [-cO * sw - sO * cw * cI, -sO * sw + cO * cw * cI, cw * sI]];
}

/** Heliocentric ecliptic [x, y, z] (AU) from elements, at eccentric anomaly E (or from M when E is null). */
function eclXYZ(el, E = null) {
  if (E == null) E = eccentric(el.M * D2R, el.e);
  const [P, Q] = axes(el);
  const xv = el.a * (Math.cos(E) - el.e), yv = el.a * Math.sqrt(1 - el.e * el.e) * Math.sin(E);
  return [P[0] * xv + Q[0] * yv, P[1] * xv + Q[1] * yv, P[2] * xv + Q[2] * yv];
}
const toScene = (p, out = new THREE.Vector3()) => out.set(p[0], p[2], -p[1]);

/** A unit vector (ecliptic) towards an equatorial RA/Dec. */
function eqToEcl(raDeg, decDeg) {
  const r = raDeg * D2R, d = decDeg * D2R;
  const x = Math.cos(d) * Math.cos(r), y = Math.cos(d) * Math.sin(r), z = Math.sin(d);
  return [x, y * Math.cos(OBL) + z * Math.sin(OBL), -y * Math.sin(OBL) + z * Math.cos(OBL)];
}
/** [RA, Dec] (degrees) of an ecliptic vector. */
function eclToEq(v) {
  const x = v[0], y = v[1] * Math.cos(OBL) - v[2] * Math.sin(OBL), z = v[1] * Math.sin(OBL) + v[2] * Math.cos(OBL);
  return [((Math.atan2(y, x) / D2R) + 360) % 360, Math.asin(z / Math.hypot(x, y, z)) / D2R];
}

const earthAt = (jd) => eclXYZ(planetElements(PLANETS[2], jd));
const bodyAt = (b, jd) => eclXYZ(asteroidElements(b.orbit, jd));
const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const len = (v) => Math.hypot(v[0], v[1], v[2]);

// ---------- the Moon ----------
// [D, M, M', F, Σl (1e-6°), Σr (m)] and [D, M, M', F, Σb (1e-6°)]: the largest terms of Meeus' tables 47.A and 47.B
const MOON_LR = [[0, 0, 1, 0, 6288774, -20905355], [2, 0, -1, 0, 1274027, -3699111], [2, 0, 0, 0, 658314, -2955968],
  [0, 0, 2, 0, 213618, -569925], [0, 1, 0, 0, -185116, 48888], [0, 0, 0, 2, -114332, -3149], [2, 0, -2, 0, 58793, 246158],
  [2, -1, -1, 0, 57066, -152138], [2, 0, 1, 0, 53322, -170733], [2, -1, 0, 0, 45758, -204586], [0, 1, -1, 0, -40923, -129620],
  [1, 0, 0, 0, -34720, 108743], [0, 1, 1, 0, -30383, 104755], [2, 0, 0, -2, 15327, 10321], [0, 0, 1, 2, -12528, 0],
  [0, 0, 1, -2, 10980, 79661], [4, 0, -1, 0, 10675, -34782], [0, 0, 3, 0, 10034, -23210], [4, 0, -2, 0, 8548, -21636],
  [2, 1, -1, 0, -7888, 24208], [2, 1, 0, 0, -6766, 30824], [1, 0, -1, 0, -5163, -8379], [1, 1, 0, 0, 4987, -16675],
  [2, -1, 1, 0, 4036, -12831]];
const MOON_B = [[0, 0, 0, 1, 5128122], [0, 0, 1, 1, 280602], [0, 0, 1, -1, 277693], [2, 0, 0, -1, 173237],
  [2, 0, -1, 1, 55413], [2, 0, -1, -1, 46271], [2, 0, 0, 1, 32573], [0, 0, 2, 1, 17198], [2, 0, 1, -1, 9266], [0, 0, 2, -1, 8822]];
/** The Moon as the Earth's centre sees it: {lon, lat} (degrees, J2000 ecliptic) and km (centre to centre). */
function moonAt(jd) {
  const T = (jd - J2000) / 36525;
  const L = 218.3164477 + 481267.88123421 * T, D = 297.8501921 + 445267.1114034 * T, M = 357.5291092 + 35999.0502909 * T,
    Mp = 134.9633964 + 477198.8675055 * T, F = 93.272095 + 483202.0175233 * T;
  let l = 0, r = 0, b = 0;
  for (const [d, m, mp, f, sl, sr] of MOON_LR) {
    const a = (d * D + m * M + mp * Mp + f * F) * D2R;
    l += sl * Math.sin(a);
    r += sr * Math.cos(a);
  }
  for (const [d, m, mp, f, sb] of MOON_B) b += sb * Math.sin((d * D + m * M + mp * Mp + f * F) * D2R);
  const lon = L + l / 1e6 - 1.3969713 * T;           // of the date, back to J2000 (the planets' frame)
  return { lon: ((lon % 360) + 360) % 360, lat: b / 1e6, km: 385000.56 + r / 1000 };
}
const PHASES = [[10, "new Moon"], [80, "waxing crescent"], [100, "first quarter"], [170, "waxing gibbous"], [190, "full Moon"],
  [260, "waning gibbous"], [280, "last quarter"], [350, "waning crescent"], [360, "new Moon"]];
/** The Moon's phase: how far round from the Sun it is (0–360°, as it goes), the part of its disc lit, and its name. */
function moonPhase(jd) {
  const m = moonAt(jd), e = earthAt(jd);
  const sunLon = Math.atan2(-e[1], -e[0]) / D2R;
  const elong = (((m.lon - sunLon) % 360) + 360) % 360;
  const cosPsi = Math.cos(m.lat * D2R) * Math.cos(elong * D2R);
  return { ...m, elong, lit: (1 - cosPsi) / 2, waxing: elong < 180, name: PHASES.find(([x]) => elong < x)[1] };
}

// ---------- words ----------
const KIND = { MB: "main-belt asteroid", NEA: "near-Earth asteroid", "Mars-Crosser": "Mars-crosser", Hungaria: "Hungaria asteroid",
  Trojan: "Jupiter Trojan", Centaur: "centaur", KBO: "Kuiper-belt object", Comet: "comet" };
const PART = { Inner: "inner", Middle: "middle", Outer: "outer" };
function kindWords(b) {
  const [k, part] = String(b.class || "").split(">");
  const base = KIND[k] || "asteroid";
  return k === "MB" && PART[part] ? `${PART[part]} ${base}` : base;
}
const SPEC = { S: "stony (S-type)", C: "carbon-rich, dark (C-type)", B: "carbon-rich, bluish (B-type)", X: "X-type (metal or dark rock)",
  M: "metallic (M-type)", V: "basaltic, like Vesta (V-type)", D: "dark and red (D-type)", P: "dark (P-type)", E: "bright enstatite (E-type)",
  K: "K-type (between stony and carbon-rich)", L: "L-type (stony)", A: "olivine-rich (A-type)", Q: "fresh stony surface (Q-type)" };
const specWords = (s) => (s ? SPEC[s[0].toUpperCase()] || `${s}-type` : null);
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
const fmtDay = (iso) => new Date(`${iso}T12:00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
const fmtDayShort = (iso) => new Date(`${iso}T12:00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
function fmtLy(ly) {
  if (ly == null) return "";
  if (ly >= 1e6) return `${sig(ly / 1e6)} million light-years`;
  return `${nf0.format(ly)} light-years`;
}
function fmtLightAgo(ly) {
  if (ly >= 1e6) return `${sig(ly / 1e6)} million years ago`;
  return `${nf0.format(ly)} years ago`;
}
const fmtKm = (au) => (au * AU_KM >= 1e9 ? `${sig(au * AU_KM / 1e9)} billion km` : `${sig(au * AU_KM / 1e6)} million km`);
const fmtLightTime = (au) => { const m = au * LIGHT_MIN_PER_AU; return m < 60 ? `${m.toFixed(1)} minutes` : `${(m / 60).toFixed(1)} hours`; };
const designation = (b) => (b.number ? `(${b.number}) ${b.name}` : b.name);
const nightsOf = (b) => [...new Set(b.caught.map((c) => c.night))].sort();

// ---------- scene ----------
const canvas = $("#gl");
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
const scene = new THREE.Scene();
scene.background = new THREE.Color(0x090d12);
const camera = new THREE.PerspectiveCamera(45, 1, 0.001, 20000);
const overlay = $("#overlay");

const VIEWS = { inner: 4.6, belt: 13, planets: 90 };
const cam = { az: -0.9, el: 0.62, dist: VIEWS.belt, target: new THREE.Vector3(), goal: { dist: VIEWS.belt, target: new THREE.Vector3() } };
// the belt: "all" its asteroids, the BELT_FEW biggest ("few", where a phone starts: all of them hide the map there), or "off"
const BELT_FEW = 4000;
const layers = { belt: true, beltMode: matchMedia("(max-width: 820px)").matches ? "few" : "all", orbits: true, faint: false, names: true };
const state = { jd: jdOf(Date.now()), playing: false, speed: 10, sel: null, data: null, follow: null, belt: null,
  video: null,                   // "<key>|<night>" while the panel plays that night's asteroid video
  folded: true };                // a phone: the panel folded to its bar (drawPanel)

function sunSprite() {
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  const g = c.getContext("2d"), grad = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  grad.addColorStop(0, "rgba(255,250,235,1)");
  grad.addColorStop(0.12, "rgba(255,236,190,0.95)");
  grad.addColorStop(0.35, "rgba(255,200,120,0.28)");
  grad.addColorStop(1, "rgba(255,180,90,0)");
  g.fillStyle = grad;
  g.fillRect(0, 0, 128, 128);
  const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: new THREE.CanvasTexture(c), depthWrite: false, transparent: true, sizeAttenuation: false }));
  s.scale.set(0.09, 0.09, 1);
  return s;
}
scene.add(sunSprite());

/** A closed orbit as a line, sampled in eccentric anomaly so the curve is smooth where the body is fast too. */
function orbitLine(el, color, opacity, dashed = false) {
  const pts = [];
  for (let k = 0; k <= 360; k++) pts.push(toScene(eclXYZ(el, (k / 360) * 2 * Math.PI)));
  const geo = new THREE.BufferGeometry().setFromPoints(pts);
  const mat = dashed
    ? new THREE.LineDashedMaterial({ color, transparent: true, opacity, dashSize: 0.06, gapSize: 0.06, depthWrite: false })
    : new THREE.LineBasicMaterial({ color, transparent: true, opacity, depthWrite: false });
  const line = new THREE.Line(geo, mat);
  if (dashed) line.computeLineDistances();
  return line;
}

// labels drawn over the canvas
function label(cls, html, color, size) {
  const el = document.createElement("div");
  el.className = `sb ${cls}`;
  if (color) el.style.setProperty("--c", color);
  if (size) el.style.setProperty("--s", `${size}px`);
  el.innerHTML = `<div class="sb-dot"></div><div class="sb-hit"></div><div class="sb-label">${html}</div>`;
  overlay.appendChild(el);
  return el;
}
const tmpV = new THREE.Vector3();
function place(el, v) {
  tmpV.copy(v).project(camera);
  if (tmpV.z > 1 || Math.abs(tmpV.x) > 1.2 || Math.abs(tmpV.y) > 1.2) { el.style.display = "none"; return; }
  el.style.display = "";
  el.style.transform = `translate(${((tmpV.x + 1) / 2) * innerWidth}px, ${((1 - tmpV.y) / 2) * innerHeight}px)`;
}

const planets = PLANETS.map((p) => {
  const line = orbitLine(planetElements(p, state.jd), p.c, p.name === "Earth" ? 0.55 : 0.28);
  scene.add(line);
  const tag = label(p.name === "Earth" ? "planet earth" : "planet", p.name === "Earth" ? "Earth <small>you</small>" : p.name, p.c, p.s);
  return { ...p, line, tag, pos: new THREE.Vector3() };
});

// ---------- the main belt ----------
let beltPts = null, beltEls = null, beltNames = [];
function makeBelt(belt) {
  // the biggest (brightest, lowest H) first, so the "fewer" choice draws only the first BELT_FEW of them
  const order = belt.rows.map((r, k) => k).sort((x, y) => belt.rows[x][7] - belt.rows[y][7]), at = new Map(order.map((k, i) => [k, i]));
  const names = Object.fromEntries(Object.entries(belt.names || {}).map(([k, v]) => [at.get(+k), v]));
  belt = { ...belt, rows: order.map((k) => belt.rows[k]), names };
  const n = belt.rows.length;
  beltEls = new Float64Array(n * 9);            // a, e, b/a·a, n (deg/day), M0, epoch, and P and Q packed below
  const PQ = new Float64Array(n * 6);
  belt.rows.forEach((r, k) => {
    const [a, e, i, om, w, ma, epoch] = r;
    const [P, Q] = axes({ i, om, w });
    PQ.set([...P, ...Q], k * 6);
    beltEls.set([a, e, a * Math.sqrt(1 - e * e), 0.9856076686 / a ** 1.5, ma, epoch], k * 9);
  });
  beltEls.PQ = PQ;
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(n * 3), 3));
  // the closer to the Sun, the warmer and brighter the dot, so the inner belt, the Hildas and the Trojans read apart
  const col = new Float32Array(n * 3);
  belt.rows.forEach((r, k) => {
    const t = clamp((r[0] - 2.0) / 3.4, 0, 1);
    col.set([0.62 - 0.18 * t, 0.62 - 0.1 * t, 0.6 + 0.1 * t], k * 3);
  });
  geo.setAttribute("color", new THREE.BufferAttribute(col, 3));
  beltPts = new THREE.Points(geo, new THREE.PointsMaterial({ size: 1.6, sizeAttenuation: false, vertexColors: true, transparent: true, opacity: 0.55, depthWrite: false }));
  beltPts.frustumCulled = false;
  scene.add(beltPts);
  beltNames = Object.entries(belt.names || {}).filter(([k]) => belt.rows[k][7] < 5.6).map(([k, name]) => ({ k: +k, el: label("minor", esc(name.replace(/^\d+\s+/, "").replace(/\s*\(.*\)$/, "")), "#97a1a1", 4), pos: new THREE.Vector3() }));
  updateBelt();
}
function updateBelt() {
  if (!beltPts) return;
  const arr = beltPts.geometry.attributes.position.array, E = beltEls, PQ = E.PQ, n = arr.length / 3, jd = state.jd;
  for (let k = 0; k < n; k++) {
    const o = k * 9, a = E[o], e = E[o + 1], b = E[o + 2];
    let M = ((E[o + 4] + E[o + 3] * (jd - E[o + 5])) * D2R) % (2 * Math.PI);
    let X = M + e * Math.sin(M);
    for (let it = 0; it < 5; it++) X -= (X - e * Math.sin(X) - M) / (1 - e * Math.cos(X));
    const xv = a * (Math.cos(X) - e), yv = b * Math.sin(X), q = k * 6;
    const x = PQ[q] * xv + PQ[q + 3] * yv, y = PQ[q + 1] * xv + PQ[q + 4] * yv, z = PQ[q + 2] * xv + PQ[q + 5] * yv;
    arr[k * 3] = x; arr[k * 3 + 1] = z; arr[k * 3 + 2] = -y;
  }
  beltPts.geometry.attributes.position.needsUpdate = true;
  for (const bn of beltNames) bn.pos.set(arr[bn.k * 3], arr[bn.k * 3 + 1], arr[bn.k * 3 + 2]);
}

// ---------- your asteroids ----------
let bodies = [], own = [];
function makeBodies(list) {
  bodies = list.filter((b) => b.orbit).map((b) => {
    const faint = b.seen !== "yes" && b.seen !== "faint";
    const line = orbitLine(asteroidElements(b.orbit, state.jd), faint ? 0x8f8a7c : 0xb2914f, faint ? 0.35 : 0.75, faint);
    scene.add(line);
    const el = label(`mine${faint ? " faint" : ""}`, esc(b.name));
    el.dataset.key = b.key;
    // a ring where each night caught it, and the line of sight from the Earth that night
    const pins = b.caught.map((c) => {
      const earth = earthAt(c.jd), ast = bodyAt(b, c.jd), dir = eqToEcl(c.cone?.ra ?? c.ra, c.cone?.dec ?? c.dec);
      const dist = len(sub(ast, earth)), reach = Math.max(dist * 2.6, 3.2);
      const far = [earth[0] + dir[0] * reach, earth[1] + dir[1] * reach, earth[2] + dir[2] * reach];
      const geo = new THREE.BufferGeometry().setFromPoints([toScene(earth), toScene(ast), toScene(far)]);
      geo.setAttribute("color", new THREE.BufferAttribute(new Float32Array([0.70, 0.57, 0.31, 0.70, 0.57, 0.31, 0.62, 0.71, 0.84]), 3));
      const sight = new THREE.Line(geo, new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, opacity: 0.9, depthWrite: false }));
      sight.visible = false;
      scene.add(sight);
      const pin = label(`pin${faint ? " faint" : ""}`, fmtDayShort(c.night));
      const end = label("sight", `${esc(c.target_name)}${c.distance_ly ? ` <small>${esc(fmtLy(c.distance_ly))} behind</small>` : ""}`);
      return { c, sight, pin, end, at: toScene(ast), far: toScene(far), dist };
    });
    return { ...b, faint, line, el, pins, pos: new THREE.Vector3() };
  });
}

// ---------- your Sun, Moon and planets ----------
const PLANET_FACTS = {
  mercury: { n: "first", size: 4879, day: "59 days", tilt: "0°" },
  venus: { n: "second", size: 12104, day: "243 days, turning backwards", tilt: "177°, upside down" },
  mars: { n: "fourth", size: 6779, day: "24.6 hours", tilt: "25°" },
  jupiter: { n: "fifth", size: 139820, day: "9.9 hours", tilt: "3°" },
  saturn: { n: "sixth", size: 116460, day: "10.7 hours", tilt: "27°" },
  uranus: { n: "seventh", size: 50724, day: "17.2 hours", tilt: "98°, on its side" },
  neptune: { n: "eighth", size: 49244, day: "16.1 hours", tilt: "28°" },
};
const SUN_C = "#ffd98a", MOON_C = "#d9d4c7";
function makeOwn(list) {
  own = (list || []).map((o) => {
    const planet = planets.find((p) => p.name.toLowerCase() === o.body) || null;
    let el;
    if (planet) { el = planet.tag; el.classList.add("mine", "own"); }      // its own label, marked as yours
    else el = label(`mine own ${o.body}`, esc(o.name), o.body === "sun" ? SUN_C : MOON_C, 5);
    el.dataset.key = o.key;
    const caught = o.shots.map((s) => ({ ...s, target_name: o.name }));
    // the planets and the Sun: a line of sight from the Earth to where it was that night (the Moon's is too short to see)
    const pins = caught.map((c) => {
      const earth = earthAt(c.jd), at = planet ? eclXYZ(planetElements(planet, c.jd)) : [0, 0, 0];
      const geo = new THREE.BufferGeometry().setFromPoints([toScene(earth), toScene(at)]);
      const sight = new THREE.Line(geo, new THREE.LineBasicMaterial({ color: 0xb2914f, transparent: true, opacity: 0.9, depthWrite: false }));
      sight.visible = false;
      if (o.body !== "moon") scene.add(sight);
      const pin = label("pin", fmtDayShort(c.night));
      return { c, sight, pin, at: toScene(at), drawn: !!planet };
    });
    return { ...o, own: true, planet, el, caught, pins, pos: new THREE.Vector3() };
  });
}
const ownPlace = (o) => (o.planet ? o.planet.pos : o.body === "moon" ? planets[2].pos : null);

// ---------- time ----------
function setJd(jd, { keepPlaying = false } = {}) {
  state.jd = jd;
  if (!keepPlaying) setPlaying(false);
  updateBelt();
  for (const p of planets) toScene(eclXYZ(planetElements(p, jd)), p.pos);
  for (const b of bodies) toScene(bodyAt(b, jd), b.pos);
  for (const o of own) { const at = ownPlace(o); if (at) o.pos.copy(at); else o.pos.set(0, 0, 0); }
  drawTime();
}
const slider = $("#daySlider");
function drawTime() {
  const d = new Date(msOf(state.jd));
  const iso = d.toISOString().slice(0, 10);
  const caught = bodies.flatMap((b) => b.pins.filter((p) => Math.abs(p.c.jd - state.jd) < 1 && (!b.faint || layers.faint)).map((p) => [b.name, p.c.night]));
  const shot = own.flatMap((o) => o.pins.filter((p) => Math.abs(p.c.jd - state.jd) < 1).map((p) => [o.planet ? o.name : `the ${o.name}`, p.c.night]));
  const tonight = [...caught, ...shot].map((x) => x[0]);
  caught.push(...shot);
  const day = (iso) => new Date(`${iso}T12:00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });
  $("#dateRead").innerHTML = `${caught.length ? `Night of ${day(caught[0][1])}` : day(iso)}${tonight.length ? `<small>${shot.length ? "you caught" : "your subs caught"} ${esc(andJoin([...new Set(tonight)]))}</small>` : iso === new Date().toISOString().slice(0, 10) ? "<small>today</small>" : ""}`;
  if (document.activeElement !== slider) slider.value = state.jd;
  for (const ch of document.querySelectorAll("[data-night]")) {
    const on = Math.abs(+ch.dataset.jd - state.jd) < 1;
    // on a phone the nights are one row swiped sideways: the night shown slides into view
    if (on && !ch.classList.contains("on")) {
      const row = ch.parentElement;
      if (row.scrollWidth > row.clientWidth) row.scrollTo({ left: ch.offsetLeft - row.offsetLeft - (row.clientWidth - ch.offsetWidth) / 2, behavior: "smooth" });
    }
    ch.classList.toggle("on", on);
  }
  for (const b of bodies) for (const p of b.pins) p.sight.visible = Math.abs(p.c.jd - state.jd) < 1 && (!b.faint || layers.faint);
  for (const o of own) for (const p of o.pins) p.sight.visible = Math.abs(p.c.jd - state.jd) < 1;
}
const andJoin = (xs) => (xs.length > 1 ? `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}` : xs.join(""));
function setPlaying(on) {
  state.playing = on;
  $("#playBtn").innerHTML = on
    ? `<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4.5 3h2.4v10H4.5zM9.1 3h2.4v10H9.1z" fill="currentColor"/></svg>`
    : `<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M5 3.2v9.6L12.6 8z" fill="currentColor"/></svg>`;
  $("#playBtn").setAttribute("aria-label", on ? "Pause" : "Play");
}
$("#playBtn").addEventListener("click", () => setPlaying(!state.playing));
$("#todayBtn").addEventListener("click", () => setJd(jdOf(Date.now())));
slider.addEventListener("input", () => setJd(+slider.value));
for (const b of document.querySelectorAll("[data-speed]")) {
  b.classList.toggle("on", +b.dataset.speed === state.speed);
  b.addEventListener("click", () => {
    state.speed = +b.dataset.speed;
    for (const x of document.querySelectorAll("[data-speed]")) x.classList.toggle("on", x === b);
    setPlaying(true);
  });
}
/** The capture night as a moment: the middle of that night's subs. */
const nightJd = (night) => Math.min(...[...bodies, ...own].flatMap((b) => b.pins.filter((p) => p.c.night === night).map((p) => p.c.jd)));
function drawNights() {
  const shown = [...bodies.filter((b) => !b.faint || layers.faint), ...own];
  const nights = [...new Set(shown.flatMap((b) => b.caught.map((c) => c.night)))].sort();
  $("#nights").innerHTML = nights.map((n) => {
    const who = shown.filter((b) => b.caught.some((c) => c.night === n)).map((b) => b.name);
    return `<button type="button" class="ps-chip" data-night="${n}" data-jd="${nightJd(n)}" title="The night of ${esc(fmtDay(n))}: ${esc(who.join(", "))}">${esc(fmtDayShort(n))} · ${esc(who.join(", "))}</button>`;
  }).join("");
}
$("#nights").addEventListener("click", (e) => {
  const ch = e.target.closest("[data-night]");
  if (ch) setJd(+ch.dataset.jd);
});

// ---------- camera ----------
function resize() {
  renderer.setSize(innerWidth, innerHeight, false);
  camera.aspect = innerWidth / innerHeight;
  // the Sun in the middle of the room the panel leaves, not behind it
  const shift = innerWidth > 820 ? (panel.offsetWidth + 20) / 2 : 0;
  camera.setViewOffset(innerWidth, innerHeight, shift, 0, innerWidth, innerHeight);
  camera.updateProjectionMatrix();
}
addEventListener("resize", resize);
let drag = null;
const pointers = new Map();
canvas.addEventListener("pointerdown", (e) => {
  canvas.setPointerCapture(e.pointerId);
  pointers.set(e.pointerId, [e.clientX, e.clientY]);
  drag = { x: e.clientX, y: e.clientY, pinch: pointers.size === 2 ? pinchDist() : null };
  canvas.classList.add("dragging");
});
canvas.addEventListener("pointermove", (e) => {
  if (!drag || !pointers.has(e.pointerId)) return;
  pointers.set(e.pointerId, [e.clientX, e.clientY]);
  if (pointers.size === 2) {
    const d = pinchDist();
    if (drag.pinch) zoomBy(drag.pinch / d);
    drag.pinch = d;
    return;
  }
  cam.az += (e.clientX - drag.x) * 0.006;           // the planets follow the finger (or mouse), as a globe you turn
  cam.el = clamp(cam.el + (e.clientY - drag.y) * 0.006, -1.52, 1.52);
  drag.x = e.clientX; drag.y = e.clientY;
});
const endDrag = (e) => {
  pointers.delete(e.pointerId);
  if (!pointers.size) { drag = null; canvas.classList.remove("dragging"); }
};
canvas.addEventListener("pointerup", endDrag);
canvas.addEventListener("pointercancel", endDrag);
function pinchDist() { const [a, b] = [...pointers.values()]; return Math.hypot(a[0] - b[0], a[1] - b[1]); }
function zoomBy(f) { cam.goal.dist = clamp(cam.goal.dist * f, 0.15, 160); }
canvas.addEventListener("wheel", (e) => { e.preventDefault(); zoomBy(Math.exp(e.deltaY * 0.0012)); }, { passive: false });
canvas.addEventListener("dblclick", () => { state.follow = null; cam.goal.target.set(0, 0, 0); });

function setView(v) {
  state.follow = null;
  cam.goal.dist = VIEWS[v];
  cam.goal.target.set(0, 0, 0);
  for (const b of document.querySelectorAll("[data-view]")) b.classList.toggle("active", b.dataset.view === v);
}
for (const b of document.querySelectorAll("[data-view]")) b.addEventListener("click", () => setView(b.dataset.view));
$("#fsBtn").addEventListener("click", () => (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen()));

// ---------- layers ----------
const BELT_MODES = [["all", "All"], ["few", "Fewer"], ["off", "Off"]];
const LAYERS = [
  ["orbits", "Planet orbits", ""],
  ["names", "Biggest asteroids", "Ceres, Vesta, Pallas…"],
  ["faint", "Too faint to see", "in your field those nights, not in the subs"],
];
function drawLayers() {
  const total = beltPts ? beltPts.geometry.attributes.position.count : 0;
  const words = { all: `all ${total ? nf0.format(total) : "25,000"} real asteroids brighter than H 14`, few: `the ${nf0.format(BELT_FEW)} biggest`, off: "none" };
  $("#layersMenu").innerHTML = `<div class="layer-row layer-belt"><span>Main belt<small>${words[layers.beltMode]}</small></span>
    <span class="ss-bmodes">${BELT_MODES.map(([k, w]) => `<button type="button" class="ps-chip${layers.beltMode === k ? " on" : ""}" data-belt="${k}">${w}</button>`).join("")}</span></div>`
    + LAYERS.map(([k, name, small]) =>
    `<label class="layer-row"><span>${name}${small ? `<small>${small}</small>` : ""}</span><input type="checkbox" data-layer="${k}"${layers[k] ? " checked" : ""}></label>`).join("");
}
$("#layersBtn").addEventListener("click", () => {
  const m = $("#layersMenu");
  m.hidden = !m.hidden;
  $("#layersBtn").setAttribute("aria-expanded", String(!m.hidden));
  $("#layersBtn").classList.toggle("on", !m.hidden);
});
$("#layersMenu").addEventListener("click", (e) => {
  const m = e.target.closest("[data-belt]")?.dataset.belt;
  if (!m) return;
  layers.beltMode = m;
  layers.belt = m !== "off";
  drawLayers();
  applyLayers();
});
$("#layersMenu").addEventListener("change", (e) => {
  const k = e.target.dataset.layer;
  if (!k) return;
  layers[k] = e.target.checked;
  applyLayers();
});
function applyLayers() {
  layers.belt = layers.beltMode !== "off";
  if (beltPts) {
    beltPts.visible = layers.belt;
    beltPts.geometry.setDrawRange(0, layers.beltMode === "few" ? BELT_FEW : Infinity);
  }
  for (const p of planets) p.line.visible = layers.orbits;
  for (const b of bodies) b.line.visible = !b.faint || layers.faint;
  drawNights();
  drawTime();
  drawPanel();
}

// ---------- panel ----------
const panel = $("#panel");
function select(key, { jump = true } = {}) {
  state.sel = key ? bodies.find((b) => b.key === key) || own.find((o) => o.key === key) || null : null;
  state.video = null;
  if (state.sel) state.folded = false;
  if (state.sel?.faint && !layers.faint) { layers.faint = true; drawLayers(); applyLayers(); }
  for (const b of bodies) {
    b.el.classList.toggle("sel", b === state.sel);
    b.line.material.opacity = b === state.sel ? 1 : b.faint ? 0.35 : state.sel ? 0.4 : 0.75;
  }
  for (const o of own) o.el.classList.toggle("sel", o === state.sel);
  // an asteroid: its first night; your Sun, Moon or planet: the night you shot it nearest the date shown
  if (state.sel && jump) {
    const near = state.sel.own ? [...state.sel.pins].sort((a, b) => Math.abs(a.c.jd - state.jd) - Math.abs(b.c.jd - state.jd))[0] : state.sel.pins[0];
    setJd(near.c.jd);
  }
  history.replaceState(null, "", state.sel ? `#${state.sel.key}` : location.pathname + location.search);
  drawPanel();
}
function cropHtml(c) {
  const ph = c.photo;
  if (!ph?.track?.length) return `<div class="ss-top empty"></div>`;
  // a square around the way it went, in units of the photo's height, kept inside the photo
  const xs = ph.track.map((p) => p[0] * ph.aspect), ys = ph.track.map((p) => p[1]);
  const cx = (Math.min(...xs) + Math.max(...xs)) / 2, cy = (Math.min(...ys) + Math.max(...ys)) / 2;
  const size = clamp(Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys)) * 2.4, 0.16, Math.min(1, ph.aspect));
  const x0 = clamp(cx - size / 2, 0, ph.aspect - size), y0 = clamp(cy - size / 2, 0, 1 - size);
  const bgW = (ph.aspect / size) * 100, bgH = (1 / size) * 100;
  const px = ph.aspect - size > 0 ? (x0 / (ph.aspect - size)) * 100 : 50, py = 1 - size > 0 ? (y0 / (1 - size)) * 100 : 50;
  const pts = ph.track.map((p) => [(p[0] * ph.aspect - x0) / size, (p[1] - y0) / size]);
  const [a, b] = [pts[0], pts[pts.length - 1]];
  return `<figure class="ss-crop" style="margin:0;background-image:url('${esc(ph.src)}');background-size:${bgW}% ${bgH}%;background-position:${px}% ${py}%">
    <svg viewBox="0 0 1 1" preserveAspectRatio="none" aria-hidden="true">
      <polyline class="trk" points="${pts.map((p) => p.map((v) => v.toFixed(4)).join(",")).join(" ")}"/>
    </svg>
    <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"><circle class="end" cx="${(b[0] * 100).toFixed(2)}" cy="${(b[1] * 100).toFixed(2)}" r="3.2"/></svg>
    <figcaption>Its way across your subs on the night of ${esc(fmtDay(c.night))}${c.subs ? `, ${nf0.format(c.subs)} subs` : ""} · ${esc(c.target_name)}</figcaption>
  </figure>`;
}
// ---------- its video ----------
// the asteroid video made of that night's picture (video/asteroid.py), played where the crop is: the squarest shape
// first, in the language last chosen (kept on this device, as the phone viewer keeps it), else the browser's
const VIDEO_FMTS = ["feed", "feed34", "reel"];
const LANG_WORDS = { en: "English", es: "Español" };
let lang = (() => { try { return localStorage.getItem("photonlog.lang"); } catch { return null; } })()
  || (navigator.language || "").slice(0, 2);
function clipsOf(c) {
  const vs = c.videos || [];
  const fmt = VIDEO_FMTS.find((f) => vs.some((v) => v.fmt === f)) || vs[0]?.fmt;
  return vs.filter((v) => v.fmt === fmt).sort((a, b) => (a.lang !== "en") - (b.lang !== "en"));
}
function topHtml(b, c) {
  const clips = clipsOf(c);
  if (clips.length && state.video === `${b.key}|${c.night}`) {
    const on = clips.find((v) => v.lang === lang) || clips[0];
    return `<div class="ss-video"><video src="${esc(on.src)}" controls autoplay playsinline preload="metadata"></video></div>
      <div class="ss-vbar">${clips.length > 1 ? clips.map((v) => `<button type="button" class="ps-chip${v === on ? " on" : ""}" data-vlang="${esc(v.lang)}">${esc(LANG_WORDS[v.lang] || v.lang)}</button>`).join("") : ""}
        <button type="button" class="ps-chip" data-act="photo">Back to the photo</button></div>`;
  }
  return cropHtml(c) + (clips.length ? `<button type="button" class="ss-vplay" data-act="play"><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M5 3.2v9.6L12.6 8z" fill="currentColor"/></svg>Its video</button>` : "");
}

const SEEN_WORDS = { yes: "clearly in your subs", faint: "faintly in your subs", no: "in your field, too faint for the subs" };
/** On a phone the panel would cover half the map: a bar on top folds it to one line and opens it again. It starts
 *  folded; picking an asteroid or a planet opens it. (On a wider screen the bar is hidden and nothing folds.) */
function drawPanel() {
  drawPanelBody();
  const title = panel.querySelector(".p-title")?.textContent || "";
  panel.insertAdjacentHTML("afterbegin", `<button type="button" class="ss-fold" data-act="fold" aria-expanded="${!state.folded}">
    <span>${esc(title)}</span><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="m4 6 4 4 4-4"/></svg></button>`);
  panel.classList.toggle("folded", state.folded);
}
function drawPanelBody() {
  const b = state.sel;
  if (!b) {
    const shown = bodies.filter((x) => !x.faint), faint = bodies.filter((x) => x.faint);
    const item = (x) => {
      const c = x.caught[0];
      return `<button type="button" class="ss-item${x.faint ? " faint" : ""}" data-key="${esc(x.key)}"><i></i>
        <span><b>${esc(x.name)}</b><small>${esc(cap(kindWords(x)))} · ${esc(c.target_name)}, ${esc(nightsOf(x).map(fmtDayShort).join(" & "))}</small></span>
        <span class="d">${x.diameter_km ? `${x.diameter_estimated ? "~" : ""}${sig(x.diameter_km)} km` : ""}</span></button>`;
    };
    panel.innerHTML = `<div class="p-body">
      <div class="p-kicker" style="--c:var(--gold)">Solar System</div>
      <h1 class="p-title">Your asteroids</h1>
      <p class="p-sub">${shown.length ? `${shown.length} asteroid${shown.length > 1 ? "s" : ""} your subs caught crossing your targets, on ${shown.length > 1 ? "their" : "its"} real orbit${shown.length > 1 ? "s" : ""}.` : "No asteroid seen in your subs yet: look for them in Plate solving (Asteroids, under the list)."}</p>
      <div class="ss-list">${shown.map(item).join("")}</div>
      ${faint.length && layers.faint ? `<div class="ss-k">In the field, too faint to see</div><div class="ss-list">${faint.map(item).join("")}</div>` : ""}
      ${own.length ? `<div class="ss-k">Also in your photos</div><div class="ss-list">${own.map((o) => `<button type="button" class="ss-item own" data-key="${esc(o.key)}"><i style="--c:${o.planet ? o.planet.c : o.body === "sun" ? SUN_C : MOON_C}"></i>
        <span><b>${esc(o.name)}</b><small>${esc(ownKind(o))} · ${esc(o.caught.length > 3 ? `${o.caught.length} nights` : o.caught.map((c) => fmtDayShort(c.night)).join(" & "))}</small></span>
        <span class="d">${nf0.format(ownSize(o))} km</span></button>`).join("")}</div>` : ""}
      <p class="p-small">Pick a night below: a line runs from the Earth through the asteroid to your target, far behind it. Drag to turn, scroll to zoom.</p>
      ${state.data?.note ? `<p class="p-small">${esc(state.data.note)}</p>` : ""}
    </div>`;
    return;
  }
  if (b.own) { drawOwn(b); return; }
  const c = b.pins.find((p) => Math.abs(p.c.jd - state.jd) < 1)?.c || b.caught[0];
  const earth = earthAt(c.jd), ast = bodyAt(b, c.jd), dg = len(sub(ast, earth)), dh = len(ast);
  const period = b.period_d ? b.period_d / 365.25 : b.orbit.a ** 1.5;
  const spec = specWords(b.spec);
  const playing = panel.querySelector(".ss-video video");      // kept playing through a redraw of the panel
  const facts = [
    ["Size", b.diameter_km ? `${b.diameter_estimated ? "about " : ""}${sig(b.diameter_km)} km` : "unknown"],
    ["One orbit", `${period.toFixed(2)} years`],
    ["From the Sun", `${sig(b.q ?? b.orbit.a * (1 - b.orbit.e), 3)}–${sig(b.ad ?? b.orbit.a * (1 + b.orbit.e), 3)} AU`],
    ["Tilt to the planets", `${b.orbit.i.toFixed(1)}°`],
    b.rot_h ? ["A day on it", `${sig(b.rot_h, 3)} hours`] : null,
    c.mag_measured != null ? ["Your measure", `mag ${c.mag_measured}${c.snr ? ` · SNR ${c.snr}` : ""}`] : ["Predicted", `mag ${c.mag}`],
  ].filter(Boolean);
  panel.innerHTML = `<div class="ss-top${c.photo || c.videos?.length ? "" : " empty"}">${topHtml(b, c)}
      <button type="button" class="p-close" data-act="close" aria-label="Back to the list"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M4 4l8 8M12 4l-8 8"/></svg></button></div>
    <div class="p-body">
      <div class="p-kicker" style="--c:${b.faint ? "#8f8a7c" : "var(--gold)"}">${esc(cap(kindWords(b)))}</div>
      <h1 class="p-title">${esc(b.name)}</h1>
      <div class="p-sub">${esc([b.number ? `No. ${nf0.format(b.number)}` : null, b.first_obs ? `first seen ${b.first_obs.slice(0, 4)}` : null, spec].filter(Boolean).join(" · "))}</div>
      <p class="p-light">On the night of ${esc(fmtDay(c.night))} it was <b>${sig(dg, 3)} AU</b> from you (${fmtKm(dg)}) and ${sig(dh, 3)} AU from the Sun, ${esc(SEEN_WORDS[c.seen] || "in your field")}, passing in front of ${esc(c.target_name)}.
        Its light took ${fmtLightTime(dg)} to reach you${c.distance_ly ? `; ${esc(c.target_name)}${/s$/i.test(c.target_name) ? "'" : "'s"} left ${esc(fmtLightAgo(c.distance_ly))}` : ""}.</p>
      <div class="p-facts">${facts.map(([k, v]) => `<div><div class="k">${k}</div><div class="v">${esc(v)}</div></div>`).join("")}</div>
      <div class="ss-k">Nights in your subs</div>
      <div class="ss-nchips">${b.caught.map((x) => `<button type="button" class="ps-chip${Math.abs(x.jd - state.jd) < 1 ? " on" : ""}" data-jd="${x.jd}" title="${esc(SEEN_WORDS[x.seen] || "")}">${esc(fmtDayShort(x.night))} · ${esc(x.target_name)}${x.seen === "yes" || x.seen === "faint" ? "" : " · not seen"}</button>`).join("")}</div>
      <div class="p-actions">
        <button type="button" class="p-btn" data-act="follow">${state.follow === b ? "Stop following" : "Follow it"}</button>
        <button type="button" class="p-btn" data-act="close">All your asteroids</button>
      </div>
      <p class="p-small">Orbit from NASA/JPL's Small-Body Database${b.fullname ? ` (${esc(b.fullname)})` : ""}.</p>
    </div>`;
  const slot = panel.querySelector(".ss-video video");
  if (playing && slot && playing.getAttribute("src") === slot.getAttribute("src")) slot.replaceWith(playing);
}
const ownKind = (o) => (o.body === "sun" ? "Our star" : o.body === "moon" ? "Our Moon" : "Planet");
const ownSize = (o) => (o.body === "sun" ? 1392700 : o.body === "moon" ? 3475 : PLANET_FACTS[o.body].size);
const fmtKmExact = (km) => `${nf0.format(Math.round(km / 100) * 100)} km`;
/** The Moon that night, from above the Earth's north pole (the Sun far to the left), and as you saw it. */
function phaseSvg(ph) {
  const a = Math.PI + ph.elong * D2R, mx = 150 + 46 * Math.cos(a), my = 66 - 46 * Math.sin(a);
  const r = 27, rx = r * Math.abs(1 - 2 * ph.lit);
  const lit = `M0 ${-r}A${r} ${r} 0 0 1 0 ${r}A${rx.toFixed(2)} ${r} 0 0 ${ph.lit > 0.5 ? 1 : 0} 0 ${-r}Z`;
  // the small Moon on its orbit: the half facing the Sun (to the left) lit
  const half = `M${mx.toFixed(1)} ${(my - 6).toFixed(1)}A6 6 0 0 0 ${mx.toFixed(1)} ${(my + 6).toFixed(1)}Z`;
  return `<svg class="ss-phase" viewBox="0 0 320 140" role="img" aria-label="The Moon ${esc(ph.name)}, ${Math.round(ph.lit * 100)}% lit">
    <defs><radialGradient id="ssSun"><stop offset="0" stop-color="${SUN_C}"/><stop offset="1" stop-color="${SUN_C}" stop-opacity="0"/></radialGradient></defs>
    <circle cx="-6" cy="66" r="40" fill="url(#ssSun)"/>
    <text x="8" y="128" class="t">Sun</text>
    ${[40, 66, 92].map((y) => `<path d="M44 ${y}h40" class="ray"/>`).join("")}
    <circle cx="150" cy="66" r="46" class="orb"/>
    <circle cx="150" cy="66" r="6.5" fill="#6f9fc4"/><text x="150" y="88" class="t" text-anchor="middle">Earth</text>
    <circle cx="${mx.toFixed(1)}" cy="${my.toFixed(1)}" r="6" class="dark"/><path d="${half}" class="lit"/>
    <g transform="translate(270 60)"><circle r="${r}" class="dark"/><path d="${lit}" class="lit"${ph.waxing ? "" : ' transform="scale(-1 1)"'}/></g>
    <text x="270" y="110" class="t" text-anchor="middle">as you saw it</text>
  </svg>`;
}
function drawOwn(o) {
  const c = o.pins.find((p) => Math.abs(p.c.jd - state.jd) < 1)?.c || o.caught[0];
  const earth = earthAt(c.jd), pf = PLANET_FACTS[o.body];
  let text, facts, credit = "Positions from JPL's approximate planetary elements (Standish).", extra = "";
  if (o.planet) {
    const el = planetElements(o.planet, c.jd), at = eclXYZ(el), dg = len(sub(at, earth)), dh = len(at);
    text = `On the night of ${esc(fmtDay(c.night))} it was <b>${sig(dg, 3)} AU</b> from you (${fmtKm(dg)}) and ${sig(dh, 3)} AU from the Sun.
      Its light took ${fmtLightTime(dg)} to reach you.`;
    facts = [["Size", `${nf0.format(pf.size)} km`], ["One orbit", `${sig(el.a ** 1.5, 3)} years`],
      ["From the Sun", `${sig(el.a * (1 - el.e), 3)}–${sig(el.a * (1 + el.e), 3)} AU`], ["A day on it", pf.day], ["Its axis", pf.tilt]];
  } else if (o.body === "sun") {
    const dg = len(earth);
    text = `On ${esc(fmtDay(c.night))} it was <b>${sig(dg, 4)} AU</b> from you (${fmtKm(dg)}): its light took ${fmtLightTime(dg)} to reach you,
      so you saw it as it was that long before. The Earth is closest to it in early January, farthest in early July.`;
    facts = [["Size", "1,392,700 km"], ["A day on it", "25 days at its equator, 35 near its poles"], ["Its age", "4.6 billion years"], ["At its surface", "5,500 °C"]];
  } else {
    const ph = moonPhase(c.jd);
    text = `On the night of ${esc(fmtDay(c.night))} it was <b>${fmtKmExact(ph.km)}</b> from you: its light took ${(ph.km / 299792.458).toFixed(2)} seconds to reach you.
      It was a <b>${esc(ph.name)}</b>, ${Math.round(ph.lit * 100)}% of the side facing you lit by the Sun.`;
    extra = `<div class="ss-k">Why it looked like that</div>${phaseSvg(ph)}
      <p class="p-small">Seen from above the Earth's north pole. The half of the Moon facing the Sun is always lit; how much of that half faces you is its phase. "As you saw it" is from the northern hemisphere.</p>`;
    facts = [["Size", "3,475 km"], ["One orbit", "27.3 days"], ["A day on it", "29.5 days, sunrise to sunrise"], ["From the Earth", "356,500–406,700 km"]];
    credit = "The Moon's place from Meeus' Astronomical Algorithms (its main terms); the Earth's from JPL's approximate elements.";
  }
  const taken = new Date(c.taken).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  // a planet is a dot in a wide field: the middle of the photo, where the scope pointed, ringed
  const photo = o.planet
    ? `<figure class="ss-photo mid" style="background-image:url('${esc(c.src)}')" role="img" aria-label="The middle of your photo of ${esc(o.name)}">
        <svg viewBox="0 0 100 100" aria-hidden="true"><circle cx="50" cy="50" r="7"/></svg>
        <figcaption>${esc(o.name)} in the ring, the middle of your photo of the night of ${esc(fmtDay(c.night))}, ${esc(taken)} · ${esc(c.detail || c.kind)}</figcaption></figure>`
    : `<figure class="ss-photo"><img src="${esc(c.src)}" alt="Your photo of the ${esc(o.name)}">
        <figcaption>Your photo of the night of ${esc(fmtDay(c.night))}, ${esc(taken)} · ${esc(c.detail || c.kind)}</figcaption></figure>`;
  panel.innerHTML = `<div class="ss-top">${photo}
      <button type="button" class="p-close" data-act="close" aria-label="Back to the list"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M4 4l8 8M12 4l-8 8"/></svg></button></div>
    <div class="p-body">
      <div class="p-kicker" style="--c:var(--gold)">${esc(ownKind(o))}</div>
      <h1 class="p-title">${esc(o.name)}</h1>
      <div class="p-sub">${esc(o.planet ? `The ${pf.n} planet from the Sun` : o.body === "sun" ? "The star the Solar System turns around" : "The Earth's one natural satellite")}</div>
      <p class="p-light">${text}</p>
      ${extra}
      <div class="p-facts">${facts.map(([k, v]) => `<div><div class="k">${k}</div><div class="v">${esc(v)}</div></div>`).join("")}</div>
      <div class="ss-k">Nights you shot it</div>
      <div class="ss-nchips">${o.caught.map((x) => `<button type="button" class="ps-chip${Math.abs(x.jd - state.jd) < 1 ? " on" : ""}" data-jd="${x.jd}">${esc(fmtDayShort(x.night))}</button>`).join("")}</div>
      <div class="p-actions">
        ${o.planet ? `<button type="button" class="p-btn" data-act="follow">${state.follow === o ? "Stop following" : "Follow it"}</button>` : ""}
        <button type="button" class="p-btn" data-act="close">Back to the list</button>
      </div>
      <p class="p-small">${credit}</p>
    </div>`;
}
panel.addEventListener("click", (e) => {
  const item = e.target.closest("[data-key]");
  if (item) { select(item.dataset.key); return; }
  const vl = e.target.closest("[data-vlang]")?.dataset.vlang;
  if (vl) {
    lang = vl;
    try { localStorage.setItem("photonlog.lang", vl); } catch { /* private window: this time only */ }
    drawPanel();
    return;
  }
  const chip = e.target.closest("[data-jd]");
  if (chip) { setJd(+chip.dataset.jd); drawPanel(); return; }
  const act = e.target.closest("[data-act]")?.dataset.act;
  if (act === "fold") { state.folded = !state.folded; drawPanel(); return; }
  if (act === "play" || act === "photo") {
    const c = state.sel.pins.find((p) => Math.abs(p.c.jd - state.jd) < 1)?.c || state.sel.caught[0];
    state.video = act === "play" ? `${state.sel.key}|${c.night}` : null;
    drawPanel();
    return;
  }
  if (act === "close") { state.follow = null; cam.goal.target.set(0, 0, 0); select(null); }
  if (act === "follow") {
    state.follow = state.follow === state.sel ? null : state.sel;
    if (state.follow) cam.goal.dist = Math.min(cam.goal.dist, 3.5);
    else cam.goal.target.set(0, 0, 0);
    drawPanel();
  }
});
overlay.addEventListener("click", (e) => {
  const el = e.target.closest(".sb.mine");
  if (el) select(el.dataset.key);
});

// ---------- the loop ----------
let last = performance.now();
function frame(now) {
  const dt = Math.min(0.1, (now - last) / 1000);
  last = now;
  if (state.playing) setJd(state.jd + state.speed * dt, { keepPlaying: true });
  if (state.follow) cam.goal.target.copy(state.follow.pos);
  const k = 1 - Math.exp(-dt * 6);
  cam.dist += (cam.goal.dist - cam.dist) * k;
  cam.target.lerp(cam.goal.target, k);
  camera.position.set(
    cam.target.x + cam.dist * Math.cos(cam.el) * Math.cos(cam.az),
    cam.target.y + cam.dist * Math.sin(cam.el),
    cam.target.z + cam.dist * Math.cos(cam.el) * Math.sin(cam.az));
  camera.lookAt(cam.target);
  camera.updateMatrixWorld();

  for (const p of planets) place(p.tag, p.pos);
  for (const bn of beltNames) { if (layers.belt && layers.names) place(bn.el, bn.pos); else bn.el.style.display = "none"; }
  for (const b of bodies) {
    const on = !b.faint || layers.faint;
    if (on) place(b.el, b.pos); else b.el.style.display = "none";
    for (const p of b.pins) {
      if (on && (b === state.sel || p.sight.visible)) place(p.pin, p.at); else p.pin.style.display = "none";
      if (p.sight.visible) place(p.end, p.far); else p.end.style.display = "none";
    }
  }
  for (const o of own) {
    if (!o.planet) place(o.el, o.pos);                // a planet's label is the planet's own, placed above
    for (const p of o.pins) if (p.drawn && (o === state.sel || p.sight.visible)) place(p.pin, p.at); else p.pin.style.display = "none";
  }
  renderer.render(scene, camera);
  requestAnimationFrame(frame);
}

// ---------- start ----------
async function getJson(url) {
  const kept = self.PHOTONLOG_SOLAR?.[url];        // the phone's copy: written into solar-data.js (photonlog/web/phone.py)
  if (kept) return kept;
  const r = await fetch(url);
  const j = await r.json().catch(() => ({}));
  if (!r.ok || j.ok === false) throw new Error(j.error || `${r.status} ${r.statusText}`);
  return j;
}

/** Each night's place worked out here against IMCCE's (which found it in the subs): the check of the whole chain. */
window.__solarCheck = () => bodies.flatMap((b) => b.caught.map((c) => {
  const v = sub(bodyAt(b, c.jd), earthAt(c.jd));
  const [ra, dec] = eclToEq(v);
  const sep = Math.acos(clamp(Math.sin(dec * D2R) * Math.sin(c.dec * D2R) + Math.cos(dec * D2R) * Math.cos(c.dec * D2R) * Math.cos((ra - c.ra) * D2R), -1, 1)) / D2R;
  return { name: b.name, night: c.night, sep_arcmin: +(sep * 60).toFixed(2), dist_au: +len(v).toFixed(4), imcce_au: +c.dg_au.toFixed(4) };
}));

resize();
drawLayers();
setView("belt");
requestAnimationFrame(frame);
try {
  const data = await getJson("api/solar");
  state.data = data;
  makeBodies(data.bodies);
  makeOwn(data.own);
  $("#credit").textContent = data.credit;
  const jds = [...bodies, ...own].flatMap((b) => b.pins.map((p) => p.c.jd));
  const now = jdOf(Date.now());
  slider.min = Math.floor(Math.min(now, ...jds) - 400);
  slider.max = Math.ceil(Math.max(now, ...jds) + 400);
  drawNights();
  // open on the night that caught the most of them, else today
  const byNight = {};
  for (const b of bodies) if (!b.faint) for (const c of b.caught) if (c.seen === "yes" || c.seen === "faint") (byNight[c.night] ||= new Set()).add(b.key);
  const best = Object.entries(byNight).sort((a, b) => b[1].size - a[1].size || b[0].localeCompare(a[0]))[0];
  const hash = decodeURIComponent(location.hash.slice(1));
  setJd(best ? nightJd(best[0]) : now);
  applyLayers();
  if (hash && [...bodies, ...own].some((b) => b.key === hash)) select(hash);
} catch (err) {
  panel.innerHTML = `<div class="p-body"><h1 class="p-title">Your asteroids</h1><p class="p-sub">${esc(err.message)}</p></div>`;
  setJd(jdOf(Date.now()));
}
try {
  makeBelt(await getJson("api/solar/belt"));
  drawLayers();
  applyLayers();
} catch (err) {
  console.warn("main belt:", err.message);
}
