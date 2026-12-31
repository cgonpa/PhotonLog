/* The Universe view: every target you have photographed (and the ones you want to) around the Sun.

   One zoom axis `z` drives everything:
     z < 0        inside the sky globe, standing at the Sun (scrolling narrows the field of view)
     0 … 1        stepping backwards out of the globe
     1 … Z_TRUE   unfolding: the camera keeps pulling back (the globe shrinks and fades) while each
                  target slides along its arrow from the globe to its true distance
     Z_TRUE …     true (linear) scale; the camera pulls back on through the Milky Way (centred on the
                  Galactic Center) to the Local Group and beyond
   From z = 1 on the camera distance is one log scale, D = D_OUT · 10^(z − 1). Clicking a target in the
   true-scale view orbits it instead ("focus"), which can zoom in below the globe's scale.

   Frame: galactic. Three.js x points to the Galactic Center (l = 0°), y to the north galactic pole,
   z to l = 270°, so the Milky Way's disc is the horizontal plane. 1 unit = 1 light-year. */

const THREE = await import("./vendor/three.module.min.js").catch(() => null);
import * as NS from "./nightsky.js";

const $ = (s, r = document) => r.querySelector(s);
// served to the phone by web/share.py: to look at only, so no wishlist, distances, online lookup or export
const LOOK = document.documentElement.classList.contains("look-only");
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const clamp = (x, a, b) => Math.min(b, Math.max(a, x));
const lerp = (a, b, t) => a + (b - a) * t;
const smooth = (x) => { x = clamp(x, 0, 1); return x * x * (3 - 2 * x); };
const easeInOut = (s) => (s < 0.5 ? 4 * s * s * s : 1 - (-2 * s + 2) ** 3 / 2);
const norm = (s) => String(s || "").toLowerCase().replace(/[^a-z0-9]/g, "");
const D2R = Math.PI / 180;
const QS = new URLSearchParams(location.search);
const EXPORT = QS.has("export");
// a card of one target for the Cards panel (photonlog/cards/post.py): only that target, its photo on the ring,
// and the header the panel worded (in the card's language)
const ONLY = EXPORT ? QS.get("only") : null;

function fail(html) {
  $("#uvError").innerHTML = html;
  $("#uvError").hidden = false;
  window.__universeReady = "error";
}
if (!THREE) {
  fail(`The 3-D engine isn't there yet. Start the page with <code>python -m photonlog</code> once while online:<br>it downloads three.js and the sky data into <code>photonlog/web/static/vendor/</code>.`);
  throw new Error("three.js missing");
}

// ---------- formatting ----------
const sig = (x) => { const s = x < 10 ? x.toFixed(2) : x < 100 ? x.toFixed(1) : x.toFixed(0); return s.includes(".") ? s.replace(/\.?0+$/, "") : s; };
const nf0 = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
const nf1 = new Intl.NumberFormat("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
function fmtDist(ly) {
  if (ly == null) return "";
  if (ly >= 1e9) return `${sig(ly / 1e9)} Gly`;
  if (ly >= 1e6) return `${sig(ly / 1e6)} Mly`;
  if (ly >= 1e4) return `${sig(ly / 1e3)} kly`;
  return `${nf0.format(ly)} ly`;
}
function fmtYears(ly) {
  if (ly >= 1e9) return `${sig(ly / 1e9)} billion years`;
  if (ly >= 1e6) return `${sig(ly / 1e6)} million years`;
  return `${nf0.format(Math.round(ly))} years`;
}
/** "52.2–439 Mly", or "800 ly–2.5 kly" when the ends need different units. */
function fmtRange(a, b) {
  const A = fmtDist(a), B = fmtDist(b);
  if (A === B) return A;
  const ua = A.split(" ")[1], ub = B.split(" ")[1];
  return ua === ub ? `${A.split(" ")[0]}–${B}` : `${A}–${B}`;
}
function fmtDistWords(ly) {
  if (ly >= 1e6) return `${sig(ly / 1e6)} million ly`;
  return `${nf0.format(Math.round(ly))} ly`;
}
const NOUNS = ["galaxy", "nebula", "cluster", "pleiades", "remnant", "companion", "member", "triplet", "wanderer", "veil"];
/** "the Andromeda Galaxy", "the Pleiades", but "Alkaid", "Bode's Galaxy" (same rule as the cards). */
const withArticle = (name) => (name.includes("'") || !NOUNS.some((w) => name.toLowerCase().includes(w)) ? name : `the ${name}`);
const MON = ["Jan","Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const fmtDay = (iso) => { const [y, m, d] = iso.split("-").map(Number); return `${d} ${MON[m - 1]} ${y}`; };
const hrs = (sec) => nf1.format(sec / 3600);

// ---------- geometry ----------
const R_G = 1000;                 // radius of the sky globe (ly); also where the true-scale view starts
const D_OUT = 2.6 * R_G;          // camera distance when looking at the globe from outside
const GC_LY = 26500;              // Sun to Galactic Center, as on the cards
const Z_TRUE = 1.9;                // the unfolding is complete here
const Z_MIN = -1, Z_FOCUS_MIN = -2.3;
let Z_MAX = 6.15;                  // raised in buildObjects() so the farthest target fits (Stephan's Quintet: ~290 Mly)
const FOV_TRUE = 50;
const TAN_HALF = Math.tan((FOV_TRUE / 2) * D2R);
const STOPS = { sky: -0.25, globe: 1, universe: 2.62 };

const dirLB = (l, b) => new THREE.Vector3(Math.cos(b * D2R) * Math.cos(l * D2R), Math.sin(b * D2R), -Math.cos(b * D2R) * Math.sin(l * D2R));
const EQ2GAL = [
  [-0.0548755604162154, -0.8734370902348850, -0.4838350155487132],
  [+0.4941094278755837, -0.4448296299600112, +0.7469822444972189],
  [-0.8676661490190047, -0.1980763734312015, +0.4559837761750669],
];
function eqToGal(ra, dec) {
  const a = ra * D2R, d = dec * D2R;
  const v = [Math.cos(d) * Math.cos(a), Math.cos(d) * Math.sin(a), Math.sin(d)];
  const [x, y, z] = EQ2GAL.map((r) => r[0] * v[0] + r[1] * v[1] + r[2] * v[2]);
  return [((Math.atan2(y, x) / D2R) + 360) % 360, Math.asin(clamp(z, -1, 1)) / D2R];
}
const ORIGIN = new THREE.Vector3();
const GC_POS = dirLB(0, 0).multiplyScalar(GC_LY);
const M31_POS = dirLB(121.17, -21.57).multiplyScalar(2.537e6);
const LG_CENTRE = M31_POS.clone().multiplyScalar(0.5);   // halfway to M31

/** z → camera distance D (ly), field of view and unfold fraction t. */
function viewFromZ(z, trueScale) {
  if (!trueScale && z <= 0) return { D: 0, fov: 70 * 5 ** Math.max(z, -1), t: 0 };
  if (!trueScale && z <= 1) { const s = smooth(z); return { D: D_OUT * s, fov: 70 - 20 * s, t: 0 }; }
  return { D: zToD(z), fov: FOV_TRUE, t: trueScale ? 1 : smooth((z - 1) / (Z_TRUE - 1)) };
}
const zToD = (z) => D_OUT * 10 ** (z - 1);
const zOfD = (D) => 1 + Math.log10(D / D_OUT);
const zForHalfWidth = (v) => zOfD(v / TAN_HALF);

/** Where the camera looks when nothing is focused: the Sun, then the Galactic Center, then the Local Group. */
function autoFocus(D, out) {
  const a = smooth((Math.log10(Math.max(D, 1)) - 4.4) / (5.08 - 4.4));      // after the unfolding is done
  const b = smooth((Math.log10(Math.max(D, 1)) - 6.0) / (6.6 - 6.0));
  return out.copy(ORIGIN).lerp(GC_POS, a).lerp(LG_CENTRE, b);
}

// ---------- state ----------
let DATA = null, CAT = [], WISH = [], SKY = null;
let OBS = { timezone: "Europe/Berlin", sites: {} };    // config/locations.yaml, for the altitude chart
let objs = [];
const byKey = new Map();
const view = { yaw: Math.PI, pitch: 0.42, z: 1 };
const goal = { yaw: Math.PI, pitch: 0.42, z: 1 };
let focusObj = null;              // orbited in the true-scale view (null: automatic)
let trueLock = false;             // keep true scale while z climbs back to Z_TRUE after leaving a focus
let pendingStop = null, pendingFly = null;
let flight = null, replay = null;
let selected = null, hovered = null;
let lookupObj = null;
const focusPoint = new THREE.Vector3();
const SUN_FOCUS = { key: "@sun", name: "Solar neighbourhood", truePos: () => ORIGIN };
const LAYERS = [
  ["photos", "Photos", "your images on the targets"],
  ["arrows", "Arrows", "from the Sun to each target"],
  ["wishlist", "Wishlist", "targets you want to image"],
  ["catalog", "Catalog", "everything else in data/objects.json"],
  ["solved", "All plate-solved objects", "also the ones you left hidden in your solved frames"],
  ["labels", "Labels", "names next to the rings"],
  ["milkyway", "Milky Way", "the band on the globe, the disc to scale with lines down to it, the map in the corner"],
  ["constellations", "Constellations", "lines and names on the globe"],
  ["grid", "Grid & rings", "galactic grid, distance rings"],
  ["celestial", "Celestial equator & pole", "the Earth's sky, on the globe and on the distance spheres"],
  ["cosmicweb", "Cosmic web", "44,000 galaxies of the 2MASS Redshift Survey behind the targets, past 50 million ly"],
];
const LAYERS_OFF = new Set(["solved", "cosmicweb"]);      // off until ticked
const layers = Object.fromEntries(LAYERS.map(([k]) => [k, !LAYERS_OFF.has(k)]));
const store = {
  get(k) { try { return JSON.parse(localStorage.getItem("universe." + k)); } catch { return null; } },
  set(k, v) { try { localStorage.setItem("universe." + k, JSON.stringify(v)); } catch { /* private window */ } },
};
const savedLayers = store.get("layers") || {};
if (store.get("layersV") !== 2) {          // the cosmic web was on by default before: forget that once
  delete savedLayers.cosmicweb;
  store.set("layers", savedLayers);
  store.set("layersV", 2);
}
Object.assign(layers, savedLayers);

const CAT_VAR = {
  "Galaxy": "--type-galaxy", "Emission Nebula": "--type-emission", "Reflection Nebula": "--type-reflection",
  "Planetary Nebula": "--type-planetary", "Dark Nebula": "--type-dark", "Supernova Remnant": "--type-snr",
  "Star Cluster": "--type-cluster", "Star": "--type-star", "Solar System": "--type-solar", "Satellite": "--type-satellite",
  "Wide Field": "--type-wide", "Other": "--type-other",
};
/** The broad group for a catalog type, as photonlog/library/build.py's category_of() decides it. */
function categoryOf(type) {
  const d = String(type || "").toLowerCase();
  for (const [p, c] of [["emission", "Emission Nebula"], ["reflection", "Reflection Nebula"], ["dark", "Dark Nebula"],
    ["molecular cloud", "Dark Nebula"], ["planetary", "Planetary Nebula"], ["supernova", "Supernova Remnant"],
    ["sun", "Solar System"], ["moon", "Solar System"], ["planet", "Solar System"], ["comet", "Solar System"],
    ["asteroid", "Solar System"], ["space station", "Satellite"], ["satellite", "Satellite"],
    ["wide field", "Wide Field"]]) if (d.startsWith(p)) return c;
  if (d.includes("galaxy")) return "Galaxy";
  if (d.includes("cluster") || d.includes("association")) return "Star Cluster";
  if (d === "star" || d.endsWith(" star") || d.includes("*")) return "Star";
  if (d.includes("nebula")) return "Emission Nebula";
  return "Other";
}
const rootCss = getComputedStyle(document.documentElement);
const catColor = (c) => rootCss.getPropertyValue(CAT_VAR[c] || "--type-other").trim() || "#97a1a1";
const WISH_COLOR = rootCss.getPropertyValue("--wish").trim() || "#62c7b5";

// ---------- renderer ----------
const canvas = $("#gl");
let renderer;
try {
  renderer = new THREE.WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: EXPORT });
} catch (e) {
  fail("This browser could not start WebGL, which the Universe view needs.");
  throw e;
}
renderer.setPixelRatio(EXPORT ? devicePixelRatio : Math.min(devicePixelRatio, 2));
renderer.setClearColor(0x090d12, 1);
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(50, 1, 1, 1e9);
const additive = { transparent: true, depthTest: false, depthWrite: false, blending: THREE.AdditiveBlending };

// a point on the globe is on its far side when seen from outside; the shaders dim it
const FACING_GLSL = `
  uniform vec3 uCam; uniform float uR;
  float facing(vec3 w) {
    float d = length(uCam);
    if (d < uR * 1.02) return 1.0;
    float k = dot(normalize(w), uCam / d) - uR / d;
    return mix(0.26, 1.0, smoothstep(-0.03, 0.03, k));
  }`;
const shellUniforms = () => ({ uCam: { value: new THREE.Vector3() }, uR: { value: R_G }, uOpacity: { value: 1 } });

function shellLines(positions, colors) {
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
  g.setAttribute("aColor", new THREE.Float32BufferAttribute(colors, 3));
  const m = new THREE.ShaderMaterial({
    uniforms: shellUniforms(), ...additive,
    vertexShader: `attribute vec3 aColor; varying vec3 vColor; varying vec3 vW;
      void main() { vColor = aColor; vec4 w = modelMatrix * vec4(position, 1.0); vW = w.xyz; gl_Position = projectionMatrix * viewMatrix * w; }`,
    fragmentShader: `uniform float uOpacity; varying vec3 vColor; varying vec3 vW; ${FACING_GLSL}
      void main() { gl_FragColor = vec4(vColor * uOpacity * facing(vW), 1.0); }`,
  });
  return new THREE.LineSegments(g, m);
}

/** Great-circle polyline points (unit vectors) from l/b pairs, subdivided so chords hug the sphere. */
function arcPoints(lbs, maxStepDeg = 3) {
  const out = [];
  for (let i = 0; i < lbs.length - 1; i++) {
    const a = dirLB(...lbs[i]), b = dirLB(...lbs[i + 1]);
    const ang = a.angleTo(b) / D2R;
    const n = Math.max(1, Math.ceil(ang / maxStepDeg));
    for (let k = 0; k < n; k++) {
      const p = a.clone().lerp(b, k / n).normalize();
      const q = a.clone().lerp(b, (k + 1) / n).normalize();
      out.push(p, q);
    }
  }
  return out;
}

// ---------- layers: stars ----------
function bvRGB(bv) {
  const S = [[-0.4, [0.62, 0.72, 1.0]], [0.0, [0.8, 0.87, 1.0]], [0.45, [1.0, 0.98, 0.95]], [0.85, [1.0, 0.9, 0.74]],
    [1.3, [1.0, 0.78, 0.56]], [2.0, [1.0, 0.64, 0.44]]];
  if (bv <= S[0][0]) return S[0][1];
  for (let i = 1; i < S.length; i++) {
    if (bv <= S[i][0]) { const t = (bv - S[i - 1][0]) / (S[i][0] - S[i - 1][0]); return S[i - 1][1].map((v, k) => lerp(v, S[i][1][k], t)); }
  }
  return S.at(-1)[1];
}

let starPoints;
function makeStars(stars) {
  const n = stars.length;
  const pos = new Float32Array(n * 3), col = new Float32Array(n * 3), size = new Float32Array(n);
  stars.forEach(([l, b, mag, bv], i) => {
    const d = dirLB(l, b);
    pos.set([d.x, d.y, d.z], i * 3);
    const a = clamp(1.25 - mag * 0.15, 0.2, 1.2);
    col.set(bvRGB(bv).map((v) => v * a), i * 3);
    size[i] = clamp(5.2 - 0.66 * mag, 1.3, 5.6);
  });
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  g.setAttribute("aColor", new THREE.BufferAttribute(col, 3));
  g.setAttribute("aSize", new THREE.BufferAttribute(size, 1));
  const m = new THREE.ShaderMaterial({
    uniforms: { uScale: { value: renderer.getPixelRatio() * (ONLY ? 1.6 : 1) }, uDim: { value: 1 } }, ...additive,   // a card's stars carry on a phone
    vertexShader: `attribute vec3 aColor; attribute float aSize; uniform float uScale; uniform float uDim; varying vec3 vColor;
      void main() { vColor = aColor * uDim; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); gl_PointSize = aSize * uScale; }`,
    fragmentShader: `varying vec3 vColor;
      void main() { float r = length(gl_PointCoord - 0.5); float a = smoothstep(0.5, 0.0, r); gl_FragColor = vec4(vColor * a * a, 1.0); }`,
  });
  starPoints = new THREE.Points(g, m);
  starPoints.frustumCulled = false;
  starPoints.renderOrder = -10;
  scene.add(starPoints);
}

// ---------- layers: the sky globe (Milky Way band, grid, constellations) ----------
const globe = new THREE.Group();
scene.add(globe);
let mwSphere, gridLines, celestLines, constLines, globeRim;

/** A see-through sphere that only glows towards its edge (a soap bubble), so it reads as a ball. */
const SHELL_GEO = new THREE.SphereGeometry(1, 96, 48);
function shellMesh(rgb, power = 3.2) {
  const m = new THREE.Mesh(SHELL_GEO, new THREE.ShaderMaterial({
    uniforms: { uOpacity: { value: 0 }, uColor: { value: new THREE.Color(...rgb) }, uPower: { value: power } },
    ...additive, side: THREE.DoubleSide,
    vertexShader: `varying vec3 vN; varying vec3 vW;
      void main() { vec4 w = modelMatrix * vec4(position, 1.0); vW = w.xyz; vN = normalize(mat3(modelMatrix) * normal);
        gl_Position = projectionMatrix * viewMatrix * w; }`,
    fragmentShader: `uniform float uOpacity; uniform vec3 uColor; uniform float uPower; varying vec3 vN; varying vec3 vW;
      void main() {
        float f = 1.0 - abs(dot(normalize(vN), normalize(cameraPosition - vW)));
        gl_FragColor = vec4(uColor * (pow(f, uPower) + pow(f, 2.0) * 0.05) * uOpacity, 1.0);
      }`,
  }));
  m.frustumCulled = false;
  return m;
}

function makeGlobe(sky) {
  const tex = new THREE.TextureLoader().load("vendor/milkyway.png", () => markDirty());
  tex.colorSpace = THREE.NoColorSpace;
  tex.anisotropy = 4;
  mwSphere = new THREE.Mesh(new THREE.SphereGeometry(R_G, 160, 80), new THREE.ShaderMaterial({
    uniforms: { ...shellUniforms(), uMap: { value: tex } }, ...additive, side: THREE.DoubleSide,
    vertexShader: `varying vec2 vUv; varying vec3 vW;
      void main() { vUv = uv; vec4 w = modelMatrix * vec4(position, 1.0); vW = w.xyz; gl_Position = projectionMatrix * viewMatrix * w; }`,
    fragmentShader: `uniform sampler2D uMap; uniform float uOpacity; varying vec2 vUv; varying vec3 vW; ${FACING_GLSL}
      void main() {
        float v = texture2D(uMap, vUv).r;
        vec3 c = mix(vec3(0.42, 0.5, 0.72), vec3(1.0, 0.9, 0.78), v) * v * 0.55;
        gl_FragColor = vec4(c * uOpacity * facing(vW), 1.0);
      }`,
  }));
  mwSphere.renderOrder = -5;
  globe.add(mwSphere);

  // galactic grid: equator, parallels every 30°, meridians every 30° (the celestial equator: below)
  const P = [], C = [];
  const add = (pts, rgb) => { for (const p of pts) { P.push(p.x * R_G, p.y * R_G, p.z * R_G); C.push(...rgb); } };
  const circle = (fn, n = 180) => { const pts = []; for (let i = 0; i <= n; i++) pts.push(fn(i / n)); return pts; };
  const asSegs = (pts) => { const s = []; for (let i = 0; i < pts.length - 1; i++) s.push(pts[i], pts[i + 1]); return s; };
  add(asSegs(circle((t) => dirLB(t * 360, 0))), [0.4, 0.48, 0.5]);
  for (const b of [-60, -30, 30, 60]) add(asSegs(circle((t) => dirLB(t * 360, b))), [0.1, 0.12, 0.14]);
  for (let l = 0; l < 360; l += 30) add(asSegs(circle((t) => dirLB(l, -90 + t * 180), 90)), l === 0 ? [0.26, 0.22, 0.17] : [0.08, 0.1, 0.12]);
  gridLines = shellLines(P, C);
  globe.add(gridLines);
  P.length = C.length = 0;
  const ceq = circle((t) => dirLB(...eqToGal(t * 360, 0)), 240);
  for (let i = 0; i < ceq.length - 1; i += 2) add([ceq[i], ceq[i + 1]], [0.2, 0.24, 0.34]);     // dashed
  celestLines = shellLines(P, C);
  globe.add(celestLines);

  globeRim = shellMesh([0.42, 0.56, 0.78], 4.5);
  globeRim.scale.setScalar(R_G);
  globeRim.renderOrder = -6;
  globe.add(globeRim);

  const LP = [], LC = [];
  for (const line of sky.lines) {
    for (const p of arcPoints(line)) { LP.push(p.x * R_G, p.y * R_G, p.z * R_G); LC.push(0.3, 0.38, 0.5); }
  }
  constLines = shellLines(LP, LC);
  globe.add(constLines);
}

// ---------- layers: the Milky Way to scale ----------
let disc;
const ARMS = [   // schematic log spirals (pitch 12°) placed after the Reid et al. 2019 arm radii at the Sun's azimuth
  { name: "Scutum–Centaurus Arm", R0: 5.43, from: -100, to: 250, w: 0.42, label: 70 },
  { name: "Perseus Arm", R0: 10.07, from: -110, to: 250, w: 0.45, label: -35 },
  { name: "Sagittarius–Carina Arm", R0: 6.87, from: -60, to: 200, w: 0.33, label: 40 },
  { name: "Norma Arm", R0: 4.44, from: -40, to: 150, w: 0.3, label: 110 },
  { name: "Outer Arm", R0: 12.44, from: -110, to: 150, w: 0.45, label: -60 },
  { name: "Local Arm", R0: 8.53, from: -25, to: 35, w: 0.25, label: 18, local: true },
];
const KPC = GC_LY / 8.15;                 // the arm model's kpc, scaled to our Sun–GC distance
const TAN_PITCH = Math.tan(12 * D2R);
const armR = (arm, beta) => arm.R0 * Math.exp(-beta * D2R * TAN_PITCH);
const galacto = (R, beta, z = 0) => new THREE.Vector3(GC_LY - R * KPC * Math.cos(beta * D2R), z * KPC, -R * KPC * Math.sin(beta * D2R));

function mulberry32(a) { return () => { a |= 0; a = (a + 0x6d2b79f5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }

function makeDisc() {
  const rnd = mulberry32(20261014);
  const gauss = () => { let u = 0, v = 0; while (!u) u = rnd(); while (!v) v = rnd(); return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * v); };
  const P = [], C = [], S = [];
  const put = (p, rgb, k, size) => { P.push(p.x, p.y, p.z); C.push(rgb[0] * k, rgb[1] * k, rgb[2] * k); S.push(size); };
  for (const arm of ARMS) {
    const n = arm.local ? 3000 : 9000;
    for (let i = 0; i < n; i++) {
      const beta = lerp(arm.from, arm.to, rnd());
      const R = armR(arm, beta) + gauss() * arm.w * (0.6 + armR(arm, beta) / 12);
      if (R < 2.6 || R > 16.5) continue;
      const fade = Math.exp(-R / 9) * (arm.local ? 0.8 : 1);
      if (rnd() < 0.035) put(galacto(R, beta + gauss() * 1.5, gauss() * 0.05), [1.0, 0.5, 0.6], 0.38 * fade, 520);
      else put(galacto(R, beta + gauss() * 1.5, gauss() * 0.09), [0.74, 0.81, 1.0], (0.1 + rnd() * 0.12) * fade, 420 + rnd() * 300);
    }
  }
  for (let i = 0; i < 9000; i++) {         // the smooth disc
    const R = Math.min(16, -3.2 * Math.log(1 - rnd() * 0.995));
    if (R < 1) continue;
    put(galacto(R, rnd() * 360, gauss() * 0.12), [0.62, 0.64, 0.75], 0.07 * Math.exp(-R / 8), 520);
  }
  const barAng = 27 * D2R;                 // near end toward positive longitudes
  const ax = new THREE.Vector3(-Math.cos(barAng), 0, -Math.sin(barAng));
  const across = new THREE.Vector3(-ax.z, 0, ax.x);
  for (let i = 0; i < 6000; i++) {         // bar and bulge
    const bulge = rnd() < 0.4;
    const p = GC_POS.clone()
      .addScaledVector(ax, gauss() * (bulge ? 1.0 : 2.2) * KPC)
      .addScaledVector(across, gauss() * (bulge ? 1.0 : 0.65) * KPC);
    p.y = gauss() * (bulge ? 0.75 : 0.35) * KPC;
    put(p, [1.0, 0.84, 0.62], 0.12 + rnd() * 0.1, 560);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(P, 3));
  g.setAttribute("aColor", new THREE.Float32BufferAttribute(C, 3));
  g.setAttribute("aSize", new THREE.Float32BufferAttribute(S, 1));
  disc = new THREE.Points(g, new THREE.ShaderMaterial({
    uniforms: { uPx: { value: 800 }, uOpacity: { value: 0 } }, ...additive,
    vertexShader: `attribute vec3 aColor; attribute float aSize; uniform float uPx; uniform float uOpacity; varying vec3 vColor;
      void main() {
        vec4 mv = modelViewMatrix * vec4(position, 1.0);
        gl_Position = projectionMatrix * mv;
        float px = aSize * uPx / max(-mv.z, 1.0);
        // capped small: up close the disc stays a field of points rather than turning into blurry blobs
        gl_PointSize = clamp(px, 1.0, 7.0);
        vColor = aColor * uOpacity * min(1.0, px / 1.5) * mix(1.0, 0.55, smoothstep(7.0, 30.0, px));
      }`,
    fragmentShader: `varying vec3 vColor;
      void main() { float r = length(gl_PointCoord - 0.5); float a = exp(-r * r * 18.0); gl_FragColor = vec4(vColor * a, 1.0); }`,
  }));
  disc.frustumCulled = false;
  disc.renderOrder = -4;
  scene.add(disc);
}

// ---------- layers: the cosmic web ----------
// The 2MASS Redshift Survey (Huchra et al. 2012; vendor/cosmicweb.json, built by web/assets.py): galaxies at their
// redshift distances, so the Virgo and Coma clusters, the filaments and voids and the empty band along the Milky
// Way's disc show up behind the targets. The page works without the file.
let cosmic = null;
const COSMIC_NEAR = 7.2, COSMIC_FULL = 7.9;       // log10 of the view's half-width (ly): fades in from 16 Mly to 80 Mly across
function makeCosmicWeb(cw) {
  const n = cw.l.length;
  const pos = new Float32Array(n * 3), br = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const d = dirLB(cw.l[i], cw.b[i]).multiplyScalar(cw.d[i] * 1e6);
    pos.set([d.x, d.y, d.z], i * 3);
    br[i] = clamp(1.1 - (cw.k[i] - 6) * 0.13, 0.22, 1);        // the brighter in K, the bigger and brighter
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  g.setAttribute("aBr", new THREE.BufferAttribute(br, 1));
  const c = new THREE.Color(catColor("Galaxy")).lerp(new THREE.Color(1, 1, 1), 0.55);
  cosmic = new THREE.Points(g, new THREE.ShaderMaterial({
    uniforms: { uOpacity: { value: 0 }, uScale: { value: renderer.getPixelRatio() }, uColor: { value: new THREE.Vector3(c.r, c.g, c.b) } }, ...additive,
    vertexShader: `attribute float aBr; uniform float uScale; varying float vBr;
      void main() { vBr = aBr; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); gl_PointSize = (1.3 + 1.9 * aBr) * uScale; }`,
    fragmentShader: `uniform float uOpacity; uniform vec3 uColor; varying float vBr;
      void main() { float r = length(gl_PointCoord - 0.5); float a = smoothstep(0.5, 0.0, r); gl_FragColor = vec4(uColor * vBr * a * a * uOpacity, 1.0); }`,
  }));
  cosmic.frustumCulled = false;
  cosmic.renderOrder = -6;
  cosmic.visible = false;
  scene.add(cosmic);
}
const cosmicAlpha = (logH) => (layers.cosmicweb ? 1 : 0) * smooth((logH - COSMIC_NEAR) / (COSMIC_FULL - COSMIC_NEAR));

// ---------- layers: the disc's size, a faint slab ----------
// Up close the star cloud is only a field of points: a see-through slab, 100,000 ly across and about 2,000
// thick (as on the cards), shows whether a target lies inside the disc, near its edge or above it in the halo.
const EDGE_LY = 50000, HALF_THICK = 1000;
const slab = new THREE.Group();
function makeSlab() {
  const mat = (frag) => new THREE.ShaderMaterial({
    uniforms: { uOpacity: { value: 0 } }, ...additive, side: THREE.DoubleSide,
    vertexShader: `varying vec3 vL; void main() { vL = position; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
    fragmentShader: `uniform float uOpacity; varying vec3 vL; void main() { ${frag} }`,
  });
  // the faces: a little brighter toward the bulge, fading out just inside the edge
  const face = mat(`float r = length(vL.xz) / ${EDGE_LY.toFixed(1)};
    float a = (0.55 + 0.45 * exp(-r * 3.0)) * smoothstep(1.0, 0.94, r) * 0.075;
    gl_FragColor = vec4(vec3(0.5, 0.6, 0.86) * a * uOpacity, 1.0);`);
  for (const y of [-HALF_THICK, HALF_THICK]) {
    const g = new THREE.CircleGeometry(EDGE_LY, 256).rotateX(-Math.PI / 2);
    const m = new THREE.Mesh(g, face);
    m.position.y = y;
    slab.add(m);
  }
  // the rim: a band as thick as the disc, and its two edges as lines
  slab.add(new THREE.Mesh(new THREE.CylinderGeometry(EDGE_LY, EDGE_LY, 2 * HALF_THICK, 256, 1, true),
    mat(`gl_FragColor = vec4(vec3(0.5, 0.6, 0.86) * 0.1 * uOpacity, 1.0);`)));
  const edge = mat(`gl_FragColor = vec4(vec3(0.58, 0.66, 0.86) * 0.42 * uOpacity, 1.0);`);
  for (const y of [-HALF_THICK, HALF_THICK]) {
    const pts = [];
    for (let i = 0; i <= 256; i++) { const a = (i / 256) * Math.PI * 2; pts.push(new THREE.Vector3(EDGE_LY * Math.cos(a), y, EDGE_LY * Math.sin(a))); }
    slab.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), edge));
  }
  for (const m of slab.children) { m.frustumCulled = false; m.renderOrder = -4.5; }
  slab.position.copy(GC_POS);
  scene.add(slab);
}

// ---------- the Milky Way face-on in the corner, with the part of it in view ----------
const MAP_R = 58000;                      // ly from the Galactic Center to the map's edge
const mapEl = $("#minimap"), mapCv = mapEl.querySelector("canvas"), mapCtx = mapCv.getContext("2d");
let mapBase = null, mapBox = null, mapRect = null;
/** Map pixel for a point on the disc: the Galactic Center in the middle and, as on the cards, seen from the
 *  north with l = 0° straight up from the Sun. */
const mapXY = (x, z, n) => [n / 2 + ((z - GC_POS.z) / MAP_R) * (n / 2), n / 2 - ((x - GC_POS.x) / MAP_R) * (n / 2)];
function makeMinimap() {
  const n = Math.round(124 * Math.min(devicePixelRatio, 2)), k = n / 124;
  mapCv.width = mapCv.height = n;
  mapBase = document.createElement("canvas");
  mapBase.width = mapBase.height = n;
  const c = mapBase.getContext("2d");
  c.globalCompositeOperation = "lighter";             // the same stars as the disc in the scene
  const P = disc.geometry.attributes.position.array, C = disc.geometry.attributes.aColor.array;
  for (let i = 0; i < P.length; i += 3) {
    const [x, y] = mapXY(P[i], P[i + 2], n);
    const m = Math.max(C[i], C[i + 1], C[i + 2], 1e-6);    // its hue at full strength, its brightness as alpha
    c.fillStyle = `rgba(${(C[i] / m * 255) | 0},${(C[i + 1] / m * 255) | 0},${(C[i + 2] / m * 255) | 0},${Math.min(1, m * 0.4).toFixed(3)})`;
    c.fillRect(x - 0.6 * k, y - 0.6 * k, 1.2 * k, 1.2 * k);
  }
  c.globalCompositeOperation = "source-over";
  c.strokeStyle = "rgba(148, 168, 220, 0.4)";          // the slab's edge
  c.lineWidth = k;
  c.beginPath(); c.arc(n / 2, n / 2, (EDGE_LY / MAP_R) * (n / 2), 0, 2 * Math.PI); c.stroke();
}

function drawMinimap() {
  const a = EXPORT ? 0 : (layers.milkyway ? 1 : 0) * smooth((V.t - 0.5) / 0.4) * (1 - smooth((Math.log10(V.V) - 4.85) / 0.3));
  const op = String(Math.round(a * 100) / 100);
  if (mapEl.style.opacity !== op) mapEl.style.opacity = op;
  mapRect = a > 0.1 ? mapBox : null;
  if (a < 0.01 || !mapBase) return;
  const n = mapCv.width, k = n / 124, c = mapCtx;
  c.clearRect(0, 0, n, n);
  c.drawImage(mapBase, 0, 0);
  for (const o of objs) {                 // your targets in the Milky Way
    if (o.kind !== "imaged" || !o.dist || o.dist >= MW_LY || hiddenByReplay(o)) continue;
    const p = truePos(o, tmp);
    const [x, y] = mapXY(p.x, p.z, n);
    c.fillStyle = o.color;
    c.beginPath(); c.arc(x, y, (o === selected || o === hovered ? 2.6 : 1.5) * k, 0, 2 * Math.PI); c.fill();
  }
  const [gx, gy] = mapXY(GC_POS.x, GC_POS.z, n);
  c.strokeStyle = "rgba(232, 228, 220, 0.75)";
  c.lineWidth = k;
  c.beginPath(); c.moveTo(gx - 4 * k, gy); c.lineTo(gx + 4 * k, gy); c.moveTo(gx, gy - 4 * k); c.lineTo(gx, gy + 4 * k); c.stroke();
  const [sx, sy] = mapXY(0, 0, n);
  c.fillStyle = "#fff3d6";
  c.beginPath(); c.arc(sx, sy, 2 * k, 0, 2 * Math.PI); c.fill();

  // the part in view: the screen's rectangle around the focus, laid down on the disc (stretched in depth
  // when the view is low over it, up to a limit)
  const me = camera.matrixWorld.elements;
  const rl = Math.hypot(me[0], me[2]) || 1, rx = me[0] / rl, rz = me[2] / rl;    // camera right, along the disc
  const fx = rz, fz = -rx;                                                        // and straight ahead
  const hx = V.halfW * (W / V.fit), hd = V.halfW / Math.max(Math.abs(Math.sin(view.pitch)), 0.25);
  const F = focusPoint;
  const pts = [[1, 1], [1, -1], [-1, -1], [-1, 1]].map(([u, w]) => mapXY(F.x + rx * hx * u + fx * hd * w, F.z + rz * hx * u + fz * hd * w, n));
  c.beginPath();
  pts.forEach(([x, y], i) => (i ? c.lineTo(x, y) : c.moveTo(x, y)));
  c.closePath();
  c.fillStyle = "rgba(232, 228, 220, 0.1)";
  c.fill();
  c.strokeStyle = "rgba(232, 228, 220, 0.9)";
  c.lineWidth = 1.2 * k;
  c.stroke();
  if ((hx / MAP_R) * (n / 2) < 3 * k) {   // smaller than a few pixels: ring it
    const [fx0, fy0] = mapXY(F.x, F.z, n);
    c.beginPath(); c.arc(fx0, fy0, 5 * k, 0, 2 * Math.PI); c.stroke();
  }
}

// ---------- layers: distance shells around the Sun, rings around the Galactic Center ----------
// Distances from the Sun are spheres (a target on a shell is that far away, whatever its direction);
// the Galactic Center's rings stay flat, because they measure the disc.
const rings = [];
function makeRings() {
  const circle = (r) => {
    const pts = [];
    for (let i = 0; i <= 192; i++) { const a = (i / 192) * Math.PI * 2; pts.push(new THREE.Vector3(r * Math.cos(a), 0, r * Math.sin(a))); }
    return new THREE.BufferGeometry().setFromPoints(pts);
  };
  const add = (r, centre, set, dashed = false, label = null) => {
    const mat = dashed
      ? new THREE.LineDashedMaterial({ color: 0x9aa3a6, dashSize: r * 0.02, gapSize: r * 0.02, ...additive, opacity: 0 })
      : new THREE.LineBasicMaterial({ color: 0x8e9698, ...additive, opacity: 0 });
    const line = new THREE.Line(circle(r), mat);
    if (dashed) line.computeLineDistances();
    line.position.copy(centre);
    line.frustumCulled = false;
    scene.add(line);
    let shell = null, eq = null;
    if (set !== "galaxy") {                 // around the Sun: a sphere, with its equator in the galactic plane
      shell = shellMesh([0.6, 0.68, 0.8], 7);
      shell.scale.setScalar(r);
      shell.position.copy(centre);
      shell.renderOrder = -3;
      scene.add(shell);
      // and the celestial equator around it, dashed as on the globe
      eq = new THREE.Line(new THREE.BufferGeometry().setFromPoints(Array.from({ length: 241 }, (_, i) => dirLB(...eqToGal(i * 1.5, 0)).multiplyScalar(r))),
        new THREE.LineDashedMaterial({ color: CELESTIAL, dashSize: r * 0.03, gapSize: r * 0.022, ...additive, opacity: 0 }));
      eq.computeLineDistances();
      eq.position.copy(centre);
      eq.frustumCulled = false;
      scene.add(eq);
    }
    rings.push({ line, shell, eq, r, centre, set, label: label ?? fmtDist(r), fx: null });
  };
  for (const r of [10, 30, 100, 300, 1000, 3000, 10000]) add(r, ORIGIN, "near");
  for (const r of [10000, 20000, 30000, 40000, 50000]) add(r, GC_POS, "galaxy");
  add(GC_LY, GC_POS, "galaxy", true, "the Sun's orbit");
  for (const r of [1e5, 3e5, 1e6, 3e6, 1e7, 3e7, 1e8, 3e8, 1e9]) add(r, ORIGIN, "far");
}

function ringAlpha(ring, V) {
  const band = smooth((ring.r / V - 0.1) / 0.08) * (1 - smooth((ring.r / V - 0.95) / 0.25));
  if (ring.set === "near") return band * (1 - smooth((V - 12000) / 8000));
  if (ring.set === "galaxy") return smooth((V - 9000) / 9000) * (1 - smooth((V - 150000) / 100000));
  return band * smooth((V - 60000) / 60000);
}

// ---------- layers: the celestial equator and pole ----------
// The globe shows the Earth's sky with a dashed celestial equator and its pole. At true scale the same equator
// runs around every distance sphere (beside the sphere's flat galactic circle, 62.9° from it; see makeRings),
// and a dashed line from the Sun points to the north celestial pole. It shows a direction only, so it is drawn
// at the size of the view.
const NCP = dirLB(...eqToGal(0, 90));
const CELESTIAL = rootCss.getPropertyValue("--celestial").trim() || "#9db4d6";
const POLE_N = 1.45, POLE_S = 0.3;          // its length north and south, in half-widths of the view
const pole = new THREE.Group();
let poleLen = 1;
function makePole() {
  const dashed = (k, op) => {                // (a unit line, scaled each frame: the dashes keep their size on screen)
    const l = new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(), NCP.clone().multiplyScalar(k)]),
      new THREE.LineDashedMaterial({ color: CELESTIAL, dashSize: 0.025, gapSize: 0.018, ...additive, opacity: 0 }));
    l.computeLineDistances();
    l.userData.op = op;
    l.frustumCulled = false;
    return l;
  };
  pole.add(dashed(POLE_N, 0.8), dashed(-POLE_S, 0.3));     // with a southern stub, so it reads as an axis
  scene.add(pole);
}

/** The pole's strength: on once the globe has gone (the globe has its own), with its layer. */
const celestAlpha = (v) => (layers.celestial ? 1 : 0) * smooth((v.t - 0.6) / 0.3);

// ---------- layers: arrows from the Sun, lines down to the disc ----------
let arrowLines, wishLines, dropLines;
const FOOT_N = 20;                // segments in the little circle where a line down to the disc lands
function makeArrows() {
  const mk = (n, dashed) => {
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(new Float32Array(n * 6), 3));
    g.setAttribute("color", new THREE.BufferAttribute(new Float32Array(n * 6), 3));
    const m = dashed
      ? new THREE.LineDashedMaterial({ color: WISH_COLOR, vertexColors: true, dashSize: 30, gapSize: 25, ...additive, opacity: 0.6 })
      : new THREE.LineBasicMaterial({ vertexColors: true, ...additive, opacity: 1 });
    const l = new THREE.LineSegments(g, m);
    l.frustumCulled = false;
    scene.add(l);
    return l;
  };
  arrowLines?.removeFromParent(); wishLines?.removeFromParent(); dropLines?.removeFromParent();
  arrowLines = mk(Math.max(1, objs.length), false);
  wishLines = mk(Math.max(1, objs.length), true);
  dropLines = mk(Math.max(1, objs.length) * (1 + FOOT_N), false);
}

// ---------- objects ----------
function aggregates() {
  const out = {};
  for (const s of DATA.sessions) {
    const a = out[s.target] ||= { seconds: 0, frames: 0, nights: new Set(), first: s.date, firstStart: s.start || s.date, last: s.date };
    a.seconds += s.seconds; a.frames += s.frames; a.nights.add(s.date);
    if (s.date < a.first) { a.first = s.date; a.firstStart = s.start || s.date; }
    if (s.date > a.last) a.last = s.date;
  }
  return out;
}

function buildObjects() {
  for (const o of objs) o.el?.remove();
  objs = [];
  byKey.clear();
  const agg = aggregates();
  const catById = new Map(CAT.map((c) => [norm(c.id), c]));
  const wishById = new Map(WISH.map((w) => [norm(w.id), w]));
  const imagedCat = new Set(), hiddenCat = new Set();

  for (const t of DATA.targets) {
    const c = t.catalog_id ? catById.get(norm(t.catalog_id)) : null;
    // a crop left hidden in its frame is a "solved" object: only with that layer on
    const hidden = t.crop?.visibility === "hidden";
    if (c) (hidden ? hiddenCat : imagedCat).add(norm(c.id));
    const home = t.category === "Solar System";
    const l = t.l ?? c?.l, b = t.b ?? c?.b;
    const o = {
      key: t.key, kind: home ? "home" : hidden ? "solved" : "imaged", id: t.id, name: t.name, category: t.category,
      type: t.detail || c?.type || "", constellation: t.constellation || c?.constellation,
      dir: l != null ? dirLB(l, b) : null, l, b, dist: t.distance_ly ?? c?.distance_ly ?? null,
      // a crop shows its frame's hours and nights (the same ones, not more: totals skip crops)
      target: t, cat: c, wish: c ? wishById.get(norm(c.id)) : null, agg: agg[t.crop ? t.crop.parent : t.key], crop: t.crop || null,
    };
    if (!home && o.dist == null && /milky\s*way/i.test(t.name)) o.anchor = GC_POS;   // the wide-angle shot of our galaxy
    if (!home && !o.dir) continue;
    objs.push(o);
  }
  for (const c of CAT) {
    if (imagedCat.has(norm(c.id))) continue;
    const w = wishById.get(norm(c.id));
    objs.push({
      key: "c:" + c.id, kind: w ? "wish" : "catalog", id: c.id, name: c.name, category: c.category, type: c.type,
      constellation: c.constellation, dir: dirLB(c.l, c.b), l: c.l, b: c.b, dist: c.distance_ly, cat: c, wish: w,
      solvedTwin: hiddenCat.has(norm(c.id)),
    });
  }
  if (ONLY) {
    objs = objs.filter((o) => o.key === ONLY);
    if (objs[0]?.target && QS.get("photo")) objs[0].target = { ...objs[0].target, hero: { card: QS.get("photo") } };
  }
  // zoom out far enough for the farthest target (with some room), but not to the edge of the universe
  const far = Math.max(1e8, ...objs.filter((o) => o.dist && (o.kind === "imaged" || o.kind === "solved" || o.kind === "wish")).map((o) => o.dist));
  Z_MAX = clamp(zForHalfWidth(far * 1.35), 6.15, 7.6);
  LAD.hi = clamp(Math.ceil((Math.log10(far) + 0.3) * 2) / 2, 8.5, 10);
  $("#ladder").setAttribute("aria-valuemax", LAD.hi);
  if (lookupObj && !objs.some((o) => norm(o.id) === norm(lookupObj.id))) objs.push(lookupObj);
  for (const o of objs) {
    o.color = o.kind === "wish" || o.kind === "lookup" ? WISH_COLOR : catColor(o.category);
    o.pos = new THREE.Vector3();
    byKey.set(o.key, o);
    makeMarker(o);
  }
  // the crops cut out of each main target's frame: small photos around it while it is hovered in the sky
  for (const o of objs) {
    o.kids = o.crop ? [] : objs.filter((k) => k.crop?.parent === o.key && k.target?.hero);
    if (o.kids.length) makeSatellites(o);
  }
  makeArrows();
  // keep the selection and the orbit when an object changes identity (a lookup saved to the catalog)
  const same = (old) => old && (byKey.get(old.key) || objs.find((o) => norm(o.id) === norm(old.id))) || null;
  if (selected) selected = same(selected);
  if (focusObj && focusObj !== SUN_FOCUS) {
    focusObj = same(focusObj);
    if (!focusObj && view.z < Z_TRUE) { trueLock = true; goal.z = Math.max(goal.z, Z_TRUE); }
  }
  hovered = null;
  renderLegend();
  buildLadder();
  markDirty();
}

/** True 3-D position (t = 1). */
function truePos(o, out = new THREE.Vector3()) {
  if (o.truePos) return out.copy(o.truePos());
  if (o.kind === "home") return out.set(0, 0, 0);
  if (o.anchor) return out.copy(o.anchor);
  return out.copy(o.dir).multiplyScalar(o.dist ?? R_G);
}
/** Position at unfold fraction t: on the globe at 0, true at 1, sliding along the arrow in between. */
function objPos(o, t, out) {
  if (o.kind === "home") return out.set(0, 0, 0);
  if (o.anchor) return out.copy(o.dir).multiplyScalar(R_G).lerp(o.anchor, t);
  const r = o.dist ? R_G ** (1 - t) * o.dist ** t : R_G;
  return out.copy(o.dir).multiplyScalar(r);
}

// ---------- overlay markers ----------
const overlay = $("#overlay");
function makeMarker(o) {
  const el = document.createElement("div");
  el.className = `mk ${o.kind === "imaged" || o.kind === "home" ? "imaged" : o.kind}${o.wish && o.kind === "imaged" ? " wish-too" : ""}`;
  el.style.setProperty("--c", o.color);
  const photo = o.target?.hero ? `<div class="mk-lead"></div><div class="mk-photo" style="opacity:0"><img alt="" decoding="async" src="${esc(o.target.hero.card)}"></div>` : "";
  const d = o.dist ? `<span class="d">${fmtDist(o.dist)}</span>` : "";
  el.innerHTML = `${photo}<div class="mk-ring"></div><div class="mk-hit" data-key="${esc(o.key)}"></div>
    ${o.wish && o.kind === "imaged" ? `<span class="mk-badge">★</span>` : ""}<div class="mk-label">${esc(o.name)}${d}</div>`;
  el.style.display = "none";
  el.dataset.key = o.key;
  overlay.appendChild(el);
  o.el = el;
  o.ringEl = el.querySelector(".mk-ring");
  o.photoEl = el.querySelector(".mk-photo");
  o.leadEl = el.querySelector(".mk-lead");
  o.hitEl = el.querySelector(".mk-hit");
  o.labelEl = el.querySelector(".mk-label");
  o.badgeEl = el.querySelector(".mk-badge");
  o.labelW = 0;
  o.st = {};
  const hours = o.agg ? o.agg.seconds / 3600 : 0;
  o.r = o.kind === "catalog" ? 2.5 : o.kind === "solved" ? 6 : o.kind === "imaged" || o.kind === "home" ? clamp(7 + 3.2 * Math.sqrt(hours), 8, 22) : 9;
  o.ringEl.style.setProperty("--r", `${o.r}px`);
}

// In the sky a frame's crops sit under its main target's photo. Hovering (or selecting) the main target
// rings it with small photos of them, each on the side where it really is, linked to the main photo.
const SAT_R = 23;                 // radius of those small photos (px); .mk-sat in universe.css is 46 px wide
function makeSatellites(o) {
  const box = document.createElement("div");
  box.className = "mk-sats";
  box.innerHTML = o.kids.map((k) => `<div class="mk-satw"><div class="mk-sat-lead"></div>
    <div class="mk-sat" data-key="${esc(k.key)}" style="--c:${k.color}"><img alt="" decoding="async" src="${esc(k.target.hero.card)}">
      <span class="mk-sat-label">${esc(k.name)}${k.dist ? ` <span class="d">${fmtDist(k.dist)}</span>` : ""}</span></div></div>`).join("");
  o.el.appendChild(box);
  o.kids.forEach((k, i) => { k.satEl = box.children[i]; });
}

/** Where the small photos go around a hovered main target, or null: only crops that are hidden or
 *  cramped next to it get one (zoomed in far enough, a crop shows on its own). */
function satellites(o) {
  const R = o.photoSize / 2;
  let d = R + SAT_R + 12;
  const kids = o.kids.filter((k) => k.alpha > 0.01 && k.s && Math.hypot(k.s.x - o.s.x, k.s.y - o.s.y) < d + SAT_R);
  if (!kids.length) return null;
  const n = kids.length;
  if (n > 1) d = Math.max(d, (SAT_R + 5) / Math.sin(Math.PI / n));        // room for all of them around the circle
  const gap = 2 * Math.asin(Math.min(1, (SAT_R + 5) / d));
  const items = kids.map((k) => {
    const dx = k.s.x - o.s.x, dy = k.s.y - o.s.y;
    return { k, a: Math.hypot(dx, dy) > 0.5 ? Math.atan2(dy, dx) : Math.PI / 2 };
  }).sort((p, q) => p.a - q.a);
  const wrap = (a) => ((((a + Math.PI) % (2 * Math.PI)) + 2 * Math.PI) % (2 * Math.PI)) - Math.PI;
  for (let it = 0; it < 80 && n > 1; it++) {     // spread them apart, keeping each near its true direction
    for (const p of items) p.a = wrap(p.a);
    items.sort((p, q) => p.a - q.a);             // (a push can swap two neighbours: compare them in order again)
    let moved = false;
    for (let i = 0; i < n; i++) {
      const p = items[i], q = items[(i + 1) % n];
      const delta = q.a - p.a + (i === n - 1 ? 2 * Math.PI : 0);
      if (delta < gap - 1e-3) { const push = (gap - delta) / 2; p.a -= push; q.a += push; moved = true; }
    }
    if (!moved) break;
  }
  return { d, R, items };
}

// fixed points and labels that live in the scene: the Sun, the Galactic Center, grid and ring labels …
const fxs = [];
function addFx(cls, html, pos, alpha) {
  const el = document.createElement("div");
  el.className = `fx ${cls}`;
  el.innerHTML = html;
  el.style.display = "none";
  overlay.appendChild(el);
  const fx = { el, pos, alpha, st: {} };
  fxs.push(fx);
  return fx;
}

let sunFx, gcFx;
function makeFx(sky) {
  sunFx = addFx("sun", `<div class="fx-dot"></div><div class="fx-label" style="transform:translate(10px,-50%)">Sun <small>· you are here</small></div>`,
    () => ORIGIN, (v) => (v.trueScale ? 1 : smooth((v.D - 0.45 * R_G) / (0.5 * R_G))) * (1 - mergeMW));   // hidden while you stand on it
  sunFx.el.title = "Step inside the sky (or, at true scale, zoom in to the Sun's neighbourhood)";
  sunFx.el.addEventListener("click", sunClicked);
  gcFx = addFx("gc", `<div class="fx-dot"></div><div class="fx-label" style="transform:translate(16px,-50%)">Galactic Center <small>· 26,500 ly</small></div>`,
    (v, out) => out.copy(dirLB(0, 0)).multiplyScalar(R_G ** (1 - v.t) * GC_LY ** v.t), (v) => (v.inside ? 0.85 : 1) * (layers.grid || v.t > 0.5 ? 1 : 0));
  const onGlobe = (l, b) => (v, out) => out.copy(dirLB(l, b)).multiplyScalar(R_G);
  const globeAlpha = (k = 1) => (v) => (1 - v.t) * k * (layers.grid ? 1 : 0);
  addFx("grid", `<div class="fx-label">North galactic pole</div>`, onGlobe(0, 90), globeAlpha());
  addFx("grid", `<div class="fx-label">South galactic pole</div>`, onGlobe(0, -90), globeAlpha());
  const celestGlobe = (k) => (v) => (1 - v.t) * k * (layers.celestial ? 1 : 0);
  addFx("grid", `<div class="fx-label">✦ Celestial north pole</div>`, onGlobe(...eqToGal(0, 90)), celestGlobe(0.9));
  addFx("grid", `<div class="fx-label">celestial equator</div>`, onGlobe(...eqToGal(60, 0)), celestGlobe(0.7));
  for (let l = 30; l < 360; l += 30) addFx("grid deg", `<div class="fx-label">${l}°</div>`, onGlobe(l, 0), globeAlpha(0.55));
  for (const [name, l, b, rank] of sky.names) {
    addFx("const", `<div class="fx-label">${esc(name.toUpperCase())}</div>`, onGlobe(l, b),
      (v) => (1 - v.t) * (layers.constellations ? 1 : 0) * (ONLY || rank <= (v.fov > 45 ? 1 : v.fov > 25 ? 2 : 3) ? 1 : 0) * (v.inside ? 1 : 0.8));
  }
  for (const ring of rings) {             // a shell is labelled on its outline, a flat ring on its near side
    ring.fx = addFx("ring", `<div class="fx-label">${esc(ring.label)}</div>`,
      (v, out) => out.copy(ring.centre).addScaledVector(ring.shell ? limbDir : ringLabelDir, ring.r),
      (v) => ringAlpha(ring, v.V) * v.t * (layers.grid ? 1 : 0) * 1.6);
    ring.fx.yields = 2;        // gives way to the targets' labels, and then to the arms'
  }
  for (const arm of ARMS) {
    addFx("arm", `<div class="fx-label">${esc(arm.name.toUpperCase())}</div>`, () => galacto(armR(arm, arm.label), arm.label),
      (v) => v.discAlpha * (layers.milkyway ? 1 : 0) * (arm.local ? smooth((v.V - 2500) / 2500) * (1 - smooth((v.V - 25000) / 15000))
        : smooth((v.V - 14000) / 8000) * (1 - smooth((v.V - 220000) / 150000)))).yields = 1;
  }
  // the pole's label just past the tip of its line, or further in along it when the tip is off screen or crowded
  const poleFx = addFx("celest", `<div class="fx-label">✦ Celestial north pole</div>`,
    (v, out) => out.copy(NCP).multiplyScalar(poleLen * 1.07), celestAlpha);
  poleFx.yields = 1;
  poleFx.alts = () => [0.9, 0.75, 0.6, 0.45].map((k) => NCP.clone().multiplyScalar(poleLen * k));
  // the edge straight out from the Sun, away from the Galactic Center: the nearest one
  const edgeOut = new THREE.Vector3(GC_LY - EDGE_LY, HALF_THICK, 0);
  addFx("arm edge", `<div class="fx-label">Edge of the disc <small>· ${fmtDistWords(EDGE_LY - GC_LY)} from the Sun</small></div>`,
    () => edgeOut, (v) => v.slabAlpha * (layers.milkyway ? 1 : 0) * smooth((v.V - 4000) / 4000) * (1 - smooth((v.V - 35000) / 25000))).yields = 1;
}
const ringLabelDir = new THREE.Vector3(1, 0, 0);
const limbDir = new THREE.Vector3(0, 1, 0);

// ---------- the sky as seen from the observing site ----------
// "Today 22:00" (or any other day at 22:00): the sky turned the way it looks from the site at that hour, with the
// horizon, the compass and the ground dimmed. The scene stays in galactic coordinates; only the camera's up changes.
const HZ_SECS = 22 * 3600;
const hz = {
  on: false, day: null, site: null, az: 0, alt: 0.35, ms: 0, cond: null,       // az from north through east, alt: radians
  Z: new THREE.Vector3(0, 1, 0), N: new THREE.Vector3(1, 0, 0), E: new THREE.Vector3(0, 0, 1),   // zenith, north, east
};
let hzGroup;
const hzLive = () => hz.on && view.z <= 0 && !(focusObj || flight || trueLock);
const hzBar = $("#hzBar");

function eqToScene(x, y, z, out) {
  const g = EQ2GAL.map((r) => r[0] * x + r[1] * y + r[2] * z);
  return out.set(g[0], g[2], -g[1]);
}
/** The clock at a site: its own time zone, else locations.yaml's. */
const siteTz = (key) => OBS.sites[key]?.timezone || OBS.timezone;
const todayLocal = () => new Date(Date.now() + NS.tzOffset(Date.now(), siteTz(hz.site || Object.keys(OBS.sites)[0])) * 60000).toISOString().slice(0, 10);

function makeHorizon() {
  hzGroup = new THREE.Group();            // its x is north, y the zenith, z east
  hzGroup.matrixAutoUpdate = false;
  hzGroup.visible = false;
  const rad = R_G * 0.95;
  const ring = (alt, opacity) => {
    const c = Math.cos(alt * D2R) * rad, y = Math.sin(alt * D2R) * rad;
    const pts = Array.from({ length: 181 }, (_, i) => new THREE.Vector3(c * Math.cos(i / 90 * Math.PI), y, c * Math.sin(i / 90 * Math.PI)));
    const l = new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts),
      new THREE.LineBasicMaterial({ color: 0x9db4d6, transparent: true, opacity, depthTest: false, depthWrite: false }));
    l.renderOrder = 6;
    l.frustumCulled = false;
    return l;
  };
  hzGroup.add(ring(0, 0.85), ring(30, 0.16), ring(60, 0.16));
  const ground = new THREE.Mesh(new THREE.SphereGeometry(R_G * 0.96, 64, 32), new THREE.ShaderMaterial({
    transparent: true, depthTest: false, depthWrite: false, side: THREE.BackSide,
    vertexShader: `varying float vUp; void main() { vUp = normalize(position).y; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
    fragmentShader: `varying float vUp; void main() { gl_FragColor = vec4(0.012, 0.02, 0.03, 0.62 * (1.0 - smoothstep(-0.004, 0.004, vUp))); }`,
  }));
  ground.renderOrder = 5;
  ground.frustumCulled = false;
  hzGroup.add(ground);
  scene.add(hzGroup);
  NS.DIRS.forEach((name, i) => {
    const az = i * 45 * D2R;
    addFx(`hz${i % 2 ? " sub" : ""}`, `<div class="fx-label">${name}</div>`,
      (v, out) => out.copy(hz.N).multiplyScalar(Math.cos(az)).addScaledVector(hz.E, Math.sin(az)).multiplyScalar(rad), () => (hzLive() ? 1 : 0));
  });
}

function hzLook(out) {
  const ca = Math.cos(hz.alt);
  return out.copy(hz.N).multiplyScalar(ca * Math.cos(hz.az)).addScaledVector(hz.E, ca * Math.sin(hz.az)).addScaledVector(hz.Z, Math.sin(hz.alt));
}

/** Point the frame at the sky over the site at 22:00 of `day`. */
function hzSet(day) {
  const site = OBS.sites[hz.site];
  hz.day = day;
  hz.ms = NS.localMs(day, HZ_SECS, siteTz(hz.site));
  hz.cond = NS.conditionsAt(hz.ms, site);
  const L = hz.cond.lst * D2R, p = site.lat * D2R;
  eqToScene(Math.cos(p) * Math.cos(L), Math.cos(p) * Math.sin(L), Math.sin(p), hz.Z);
  eqToScene(-Math.sin(p) * Math.cos(L), -Math.sin(p) * Math.sin(L), Math.cos(p), hz.N);
  eqToScene(-Math.sin(L), Math.cos(L), 0, hz.E);
  hzGroup.matrix.makeBasis(hz.N, hz.Z, hz.E);
  hzGroup.matrixWorldNeedsUpdate = true;
  renderHzBar();
  markDirty();
}

function hzStart(day) {
  hz.site ||= Object.keys(OBS.sites)[0];             // the first site in config/locations.yaml
  if (!hz.site) { toast("No observing site in config/locations.yaml"); return; }
  if (!hz.on) { hz.az = 0; hz.alt = 0.35; }          // looking north
  hz.on = true;
  hzSet(day);
  if (view.z > -0.05) goStop("sky");
}

/** Back to the free sky, keeping the way you were looking. */
function hzStop() {
  if (!hz.on) return;
  if (hzLive()) {
    const d = hzLook(tmp3).negate();
    view.yaw = goal.yaw = Math.atan2(d.z, d.x);
    view.pitch = goal.pitch = clamp(Math.asin(clamp(d.y, -1, 1)), -1.5, 1.5);
  }
  hz.on = false;
  renderHzBar();
  markDirty();
}

const hzDayFmt = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
const hzYear = (day) => +day.slice(0, 4);
const hzDayOfYear = (day) => (Date.parse(day) - Date.UTC(hzYear(day), 0, 1)) / 864e5;
const hzSunWord = (a) => (a > -0.833 ? "daylight" : a > -6 ? "civil twilight" : a > -12 ? "nautical twilight" : a > NS.DARK ? "astronomical twilight" : "dark");

function renderHzBar() {
  for (const b of hzBar.querySelectorAll(".hz-btn")) b.classList.toggle("active", b.dataset.hz === "free" ? !hz.on : hz.on && hz.day === todayLocal());
  $("#hzMore").hidden = !hz.on;
  if (!hz.on) return;
  const y = hzYear(hz.day), last = (Date.UTC(y + 1, 0, 1) - Date.UTC(y, 0, 1)) / 864e5 - 1;
  const slider = $("#hzDay");
  slider.max = last;
  slider.value = hzDayOfYear(hz.day);
  $("#hzDate").value = hz.day;
  const c = hz.cond, site = OBS.sites[hz.site];
  const moon = c.moon > 0 ? `${nf0.format(c.moon)}° up, ${Math.round(c.illum * 100)}% lit` : "below the horizon";
  $("#hzRead").innerHTML = `<b>${hzDayFmt.format(Date.parse(hz.day))} · 22:00</b> · ${esc(site.name)} · ${hzSunWord(c.sun)} · Moon ${moon}`;
}

hzBar.addEventListener("click", (e) => {
  const act = e.target.closest("[data-hz]")?.dataset.hz;
  if (act === "free") hzStop();
  else if (act === "today") hzStart(todayLocal());
  else if (act === "prev" || act === "next") hzStart(NS.addDays(hz.day, act === "prev" ? -1 : 1));
});
$("#hzDate").addEventListener("change", (e) => { if (e.target.value) hzStart(e.target.value); });
$("#hzDay").addEventListener("input", (e) => hzSet(new Date(Date.UTC(hzYear(hz.day), 0, 1 + +e.target.value)).toISOString().slice(0, 10)));

// ---------- per-frame update ----------
const tmp = new THREE.Vector3(), tmp2 = new THREE.Vector3(), tmp3 = new THREE.Vector3(), footV = new THREE.Vector3();
let W = innerWidth, H = innerHeight;
let V = { D: D_OUT, fov: 50, t: 0, V: 1000, inside: false, discAlpha: 0 };

function project(p, out) {
  tmp.copy(p).applyMatrix4(camera.matrixWorldInverse);
  out.cz = tmp.z;
  out.cx = tmp.x; out.cy = tmp.y;
  if (tmp.z > -camera.near) { out.ok = false; return out; }
  tmp.applyMatrix4(camera.projectionMatrix);
  out.ok = true;
  out.x = (tmp.x + 1) / 2 * W;
  out.y = (1 - tmp.y) / 2 * H;
  return out;
}

function setStyle(o, key, value, fn) {
  if (o.st[key] !== value) { o.st[key] = value; fn(value); }
}
const px = (x) => Math.round(x * 10) / 10;

function updateScene(now) {
  const trueScale = !!(focusObj || flight || trueLock);
  const vz = viewFromZ(view.z, trueScale);
  if (!flight) {
    const want = focusObj ? truePos(focusObj, tmp2) : autoFocus(vz.D, tmp2);
    focusPoint.lerp(want, focusObj ? 1 - Math.exp(-dtLast * 7) : 1 - Math.exp(-dtLast * 5));
    if (focusPoint.distanceTo(want) < vz.D * 1e-4 + 1e-6) focusPoint.copy(want);
  }
  const dir = tmp3.set(Math.cos(view.pitch) * Math.cos(view.yaw), Math.sin(view.pitch), Math.cos(view.pitch) * Math.sin(view.yaw));
  const horizon = hzLive();                // looking around from the site: the zenith is up
  if (horizon) dir.copy(hzLook(tmp)).negate();
  hzGroup.visible = horizon;
  // the field of view spans the free area between the top bar and the ladder (or its width, if narrower),
  // and the scene is centred in that area rather than on the whole window
  const fit = Math.max(120, Math.min(SAFE.bottom - SAFE.top, W));
  camera.fov = 2 * Math.atan(Math.tan((vz.fov / 2) * D2R) * (H / fit)) / D2R;
  camera.setViewOffset(W, H, 0, H / 2 - (SAFE.top + SAFE.bottom) / 2, W, H);
  camera.aspect = W / H;
  camera.near = Math.max(0.02, vz.D * 0.002);
  camera.far = Math.max(vz.D, R_G) * 1e7;
  camera.position.copy(focusPoint).addScaledVector(dir, vz.D);
  if (horizon) camera.up.copy(hz.Z); else camera.up.set(0, 1, 0);
  if (vz.D > 1e-6) camera.lookAt(focusPoint); else camera.lookAt(tmp2.copy(focusPoint).sub(dir));
  camera.updateProjectionMatrix();
  camera.updateMatrixWorld();

  const halfW = vz.D * Math.tan((vz.fov / 2) * D2R);
  const camR = camera.position.length();
  const logH = Math.log10(Math.max(halfW, 1)), tGal = smooth((vz.t - 0.55) / 0.45);
  const discFull = smooth((logH - 3.9) / (4.45 - 3.9));
  V = {
    ...vz, V: Math.max(halfW, 1), inside: vz.t < 0.5 && camR < R_G * 1.02, camR, trueScale, fit, halfW,
    // the star cloud comes in faintly from a few thousand ly across, so the arms show behind the targets
    discAlpha: Math.max(0.3 * smooth((logH - 3.0) / 0.6), discFull) * tGal,
    // the slab gives the disc's size and thickness from the same zoom on, and steps back once the cloud is full
    slabAlpha: smooth((logH - 3.0) / 0.5) * (1 - smooth((logH - 5.0) / 0.4)) * tGal,
    discFull,
  };

  // stars: a sky at infinity around the camera
  starPoints.position.copy(camera.position);
  starPoints.scale.setScalar(camera.far * 0.5);
  starPoints.material.uniforms.uDim.value = lerp(1, 0.55, vz.t);

  // globe: fades a little faster than the targets travel, while the camera pulls away from it
  const globeOn = 1 - smooth(vz.t / 0.8);
  globe.visible = globeOn > 0.003;
  for (const m of [mwSphere, gridLines, celestLines, constLines]) m.material.uniforms.uCam.value.copy(camera.position);
  mwSphere.material.uniforms.uOpacity.value = globeOn * (layers.milkyway ? 1 : 0);
  gridLines.material.uniforms.uOpacity.value = globeOn * (layers.grid ? 1 : 0);
  celestLines.material.uniforms.uOpacity.value = globeOn * (layers.celestial ? 1 : 0);
  constLines.material.uniforms.uOpacity.value = globeOn * (layers.constellations ? 0.8 : 0) * (V.inside ? 1 : 0.62);
  globeRim.material.uniforms.uOpacity.value = globeOn * 0.42 * smooth((camR - 1.05 * R_G) / (0.5 * R_G));

  if (cosmic) {
    const ca = cosmicAlpha(logH) * vz.t;
    cosmic.material.uniforms.uOpacity.value = ca * 0.9;
    cosmic.visible = ca > 0.003;
  }

  // the disc to scale
  disc.material.uniforms.uOpacity.value = V.discAlpha * (layers.milkyway ? 1 : 0);
  disc.material.uniforms.uPx.value = (H * renderer.getPixelRatio()) / 2 / Math.tan((camera.fov / 2) * D2R);
  disc.visible = disc.material.uniforms.uOpacity.value > 0.002;
  const sa = V.slabAlpha * (layers.milkyway ? 1 : 0);
  for (const m of slab.children) {
    m.material.uniforms.uOpacity.value = sa * (m.isLine ? 1 : 1 - 0.55 * V.discFull);
    m.visible = sa > 0.003;
  }

  // rings, labelled on the side facing the viewer
  ringLabelDir.set(camera.matrixWorld.elements[0], 0, camera.matrixWorld.elements[2]).normalize();
  tmp2.set(camera.matrixWorld.elements[8], 0, camera.matrixWorld.elements[10]).normalize();
  ringLabelDir.multiplyScalar(0.55).addScaledVector(tmp2, 0.84).normalize();
  const me = camera.matrixWorld.elements;      // camera right (0–2) and up (4–6): upper right on screen
  limbDir.set(me[0] * 0.6 + me[4] * 0.8, me[1] * 0.6 + me[5] * 0.8, me[2] * 0.6 + me[6] * 0.8).normalize();
  for (const ring of rings) {
    const a = ringAlpha(ring, V.V) * vz.t * (layers.grid ? 1 : 0);
    ring.line.material.opacity = a * (ring.set === "galaxy" ? 0.32 : 0.2);
    ring.line.visible = a > 0.003;
    if (ring.shell) {
      ring.shell.material.uniforms.uOpacity.value = a * 0.5;
      ring.shell.visible = a > 0.003;
    }
    if (ring.eq) {                          // (its own layer: it stays when the grid is off)
      const e = ringAlpha(ring, V.V) * vz.t * (layers.celestial ? 1 : 0);
      ring.eq.material.opacity = e * 0.3;
      ring.eq.visible = e > 0.003;
    }
    if (ring.line.material.isLineDashedMaterial) { ring.line.material.dashSize = ring.r * 0.025; ring.line.material.gapSize = ring.r * 0.02; }
  }

  // the line toward the north celestial pole, from the Sun, at the size of the view
  const pa = celestAlpha(V);
  pole.visible = pa > 0.003;
  if (pole.visible) {
    poleLen = halfW * POLE_N;
    pole.scale.setScalar(halfW);
    for (const l of pole.children) l.material.opacity = pa * l.userData.op;
  }

  // positions and arrows
  const arrowA = smooth((vz.D - 0.55 * R_G) / (0.6 * R_G)) * (layers.arrows ? 1 : 0);
  const ap = arrowLines.geometry.attributes.position.array, ac = arrowLines.geometry.attributes.color.array;
  const wp = wishLines.geometry.attributes.position.array, wc = wishLines.geometry.attributes.color.array;
  let na = 0, nw = 0;
  const col = new THREE.Color();
  // an arrow to a target far outside the view only cuts across the screen (the galaxies behind M13, seen at the
  // Milky Way's scale): it fades out, and the chip on the edge points the way; the selected or hovered one stays
  const reach = (o) => (o === selected || o === hovered ? 1 : 1 - smooth((o.pos.distanceTo(focusPoint) / Math.max(halfW, 1) - 6) / 14));
  for (const o of objs) {
    objPos(o, vz.t, o.pos);
    if (!o.dir || o.kind === "home" || o.kind === "catalog" || hiddenByReplay(o)) continue;
    if (!o.dist && !o.anchor && vz.t > 0.5) continue;
    const draws = o.kind === "imaged" || (o.kind === "wish" && layers.wishlist) || o.kind === "lookup";
    const f = draws ? reach(o) : 0;
    if (f < 0.003 || !inView(o.pos)) continue;
    if (o.kind === "imaged") {
      ap.set([segA.x, segA.y, segA.z, segB.x, segB.y, segB.z], na * 6);
      col.set(o.color);
      const k = (o === selected || o === hovered ? 1.3 : 0.75) * (o.anchor ? 0.5 : 1) * f;
      ac.set([0, 0, 0, col.r * k, col.g * k, col.b * k], na * 6);
      na++;
    } else {
      wp.set([segA.x, segA.y, segA.z, segB.x, segB.y, segB.z], nw * 6);
      wc.set([f, f, f, f, f, f], nw * 6);
      nw++;
    }
  }
  arrowLines.geometry.setDrawRange(0, na * 2);
  arrowLines.geometry.attributes.position.needsUpdate = true;
  arrowLines.geometry.attributes.color.needsUpdate = true;
  arrowLines.material.opacity = arrowA;
  arrowLines.visible = arrowA > 0.003 && na > 0;
  wishLines.geometry.setDrawRange(0, nw * 2);
  wishLines.geometry.attributes.position.needsUpdate = true;
  wishLines.geometry.attributes.color.needsUpdate = true;
  wishLines.computeLineDistances();
  wishLines.material.dashSize = vz.D * 0.012 + 2;
  wishLines.material.gapSize = vz.D * 0.01 + 2;
  wishLines.material.opacity = arrowA * 0.55;
  wishLines.visible = arrowA > 0.003 && nw > 0;

  // a line straight down to the disc's plane, with a small circle where it lands: at the Milky Way's scale it
  // shows which targets lie in the disc (the Pleiades, the Heart Nebula) and which far above it (M13)
  const dropA = (layers.milkyway ? 1 : 0) * smooth((vz.t - 0.6) / 0.3) * (1 - smooth((logH - 5.35) / 0.35));
  let nd = 0;
  for (const o of objs) o.drop = false;
  if (dropA > 0.003) {
    const dp = dropLines.geometry.attributes.position.array, dc = dropLines.geometry.attributes.color.array;
    const e = camera.matrixWorldInverse.elements, lim = -camera.near * 1.5;
    const camZ = (x, y, z) => e[2] * x + e[6] * y + e[10] * z + e[14];
    const fr = halfW * 0.022;          // the circle keeps its size on screen at any zoom
    const seg = (ax, ay, az, bx, by, bz, ka, kb) => {
      dp.set([ax, ay, az, bx, by, bz], nd * 6);
      dc.set([col.r * ka, col.g * ka, col.b * ka, col.r * kb, col.g * kb, col.b * kb], nd * 6);
      nd++;
    };
    for (const o of objs) {
      if (!(o.kind === "imaged" || (o.kind === "wish" && layers.wishlist) || o.kind === "lookup")) continue;
      if (o.anchor || !o.dist || o.dist >= MW_LY || hiddenByReplay(o)) continue;
      const p = o.pos;
      if (camZ(p.x, p.y, p.z) > lim || camZ(p.x, 0, p.z) > lim) continue;    // (an end behind the camera)
      col.set(o.color);
      const k = o === selected || o === hovered ? 1.3 : 0.75;       // (as bright as the arrows: over the disc's glow)
      seg(p.x, p.y, p.z, p.x, 0, p.z, k, k * 0.55);
      for (let i = 0; i < FOOT_N; i++) {
        const a0 = (i / FOOT_N) * 2 * Math.PI, a1 = ((i + 1) / FOOT_N) * 2 * Math.PI;
        seg(p.x + fr * Math.cos(a0), 0, p.z + fr * Math.sin(a0), p.x + fr * Math.cos(a1), 0, p.z + fr * Math.sin(a1), k * 0.8, k * 0.8);
      }
      o.drop = dropA > 0.3;
    }
    dropLines.geometry.attributes.position.needsUpdate = true;
    dropLines.geometry.attributes.color.needsUpdate = true;
  }
  dropLines.geometry.setDrawRange(0, nd * 2);
  dropLines.material.opacity = dropA;
  dropLines.visible = nd > 0;

  drawMinimap();
}

// The part of the arrow from the Sun to p that lies in front of the camera, in segA–segB; false if none does.
// A target far behind the viewer (the galaxies beyond the Hercules Cluster, seen from the Milky Way's side)
// gives a line that crosses the camera plane, and the GPU can then drop the whole line instead of its hidden end.
const segA = new THREE.Vector3(), segB = new THREE.Vector3();
function inView(p) {
  const e = camera.matrixWorldInverse.elements;          // camera looks down −z
  const za = e[14], zb = e[2] * p.x + e[6] * p.y + e[10] * p.z + e[14];
  const lim = -camera.near * 1.5;
  if (za > lim && zb > lim) return false;
  segA.set(0, 0, 0);
  segB.copy(p);
  if (zb > lim) segB.multiplyScalar((lim - za) / (zb - za));
  else if (za > lim) segA.copy(p).multiplyScalar((lim - za) / (zb - za));
  return true;
}

function hiddenByReplay(o) {
  return replay && (o.kind === "imaged" || o.kind === "home") && !replay.shown.has(o.key);
}

// Zoomed far enough out, everything inside the Milky Way sits on one pixel, and further out the whole
// Local Group does: those targets fade into one label on the Galactic Center's marker.
const MW_LY = 1.5e5, LG_LY = 6e6;
let mergeMW = 0, mergeLG = 0;
const mergeOf = (o) => (o.kind === "home" || o.anchor || (o.dist && o.dist < MW_LY) ? mergeMW : o.dist && o.dist < LG_LY ? mergeLG : 0);
function updateOverlay(now) {
  mergeMW = smooth((Math.log10(V.V) - 5.35) / 0.35) * V.t;
  mergeLG = smooth((Math.log10(V.V) - 7.15) / 0.3) * V.t;
  const mine = objs.filter((o) => (o.kind === "imaged" || o.kind === "home") && !hiddenByReplay(o));
  const inMW = mine.filter((o) => o.kind === "home" || o.anchor || (o.dist && o.dist < MW_LY)).length;
  const inLG = mine.filter((o) => o.kind === "home" || o.anchor || (o.dist && o.dist < LG_LY)).length;
  const gcText = mergeLG > 0.5 ? `Local Group <small>· ${inLG} of your targets</small>`
    : mergeMW > 0.5 ? `Milky Way <small>· ${inMW} of your targets</small>` : `Galactic Center <small>· 26,500 ly</small>`;
  if (gcFx.text !== gcText) { gcFx.text = gcText; gcFx.el.querySelector(".fx-label").innerHTML = gcText; gcFx.labelW = 0; }
  // photos only where targets have settled: not while they travel between the globe and their distance
  const flightK = 1 - smooth(V.t / 0.12) + smooth((V.t - 0.88) / 0.12);
  const sp = {};
  const sunScreen = project(ORIGIN, { ...sp });
  const globeMode = V.t < 0.5 && !V.inside;
  const ratio = R_G / Math.max(V.camR, 1e-6);
  const camN = tmp2.copy(camera.position).normalize();
  const vis = [];

  for (const o of objs) {
    let alpha = 1;
    if (o.kind === "catalog" && !layers.catalog && o !== selected) alpha = 0;
    if (o.kind === "wish" && !layers.wishlist && o !== selected) alpha = 0;
    if (o.kind === "solved" && !layers.solved && o !== selected) alpha = 0;
    if (o.solvedTwin && layers.solved && o !== selected) alpha = 0;      // the solved object stands in for it
    if (hiddenByReplay(o)) alpha = 0;
    if (!o.dist && !o.anchor && o.kind !== "home") alpha *= 1 - V.t;
    o.merged = false;
    if (V.t > 0.5 && o !== selected && o !== hovered && o.kind !== "catalog") {
      const m = mergeOf(o);
      alpha *= 1 - m;
      o.merged = m > 0.5;
    }
    let s = null;
    if (alpha > 0.01) {
      if (o.kind === "home") {
        if (!sunScreen.ok || (!V.trueScale && V.D < 0.5 * R_G)) alpha = 0;
        else {
          const homes = objs.filter((h) => h.kind === "home");
          const i = homes.indexOf(o), a = (-150 + i * 60) * D2R;
          s = { ok: true, x: sunScreen.x + Math.cos(a) * 26, y: sunScreen.y + Math.sin(a) * 26 };
          if (!V.trueScale) alpha *= smooth((V.D - 0.5 * R_G) / (0.4 * R_G));
        }
      } else {
        s = project(o.pos, {});
        if (!s.ok) alpha = 0;
      }
    }
    o.front = true;
    if (alpha > 0.01 && globeMode && o.kind !== "home") {
      const k = tmp.copy(o.pos).normalize().dot(camN) - ratio;
      o.front = k > -0.01;
      if (!o.front) alpha *= o.kind === "catalog" ? 0.25 : 0.35;
    }
    o.s = s;
    o.alpha = alpha;
    o.onScreen = alpha > 0.01 && s && s.x > -30 && s.x < W + 30 && s.y > -30 && s.y < H + 30;
    if (o.onScreen && o.kind !== "catalog" && o.front) vis.push(o);
  }

  // photos where targets have room for them; always on the hovered/selected one. Main targets claim their
  // room first: the crops cut out of their frame sit right next to them on the sky, and must neither shrink
  // nor cover the main photo.
  for (const o of objs) { o.photoOp = 0; o.callout = null; }   // (a target that turned to the far side keeps none)
  const mains = vis.filter((o) => !o.crop);
  for (const o of [...mains, ...vis.filter((o) => o.crop)]) {
    if (!o.photoEl) continue;
    let nn = 1e9;
    for (const q of o.crop ? vis : mains) {
      if (q === o) continue;
      const keepOff = o.crop && !q.crop && q.photoOp > 0.4 ? q.photoSize / 2 : 0;   // a crop keeps clear of a main photo
      nn = Math.min(nn, Math.max(0, Math.hypot(q.s.x - o.s.x, q.s.y - o.s.y) - keepOff));
    }
    if (sunScreen.ok && V.D > 0.5 * R_G && o.kind !== "home") nn = Math.min(nn, Math.hypot(sunScreen.x - o.s.x, sunScreen.y - o.s.y) * 1.4);
    nn = Math.min(nn, (Math.min(W, H) * (EXPORT ? 0.3 : 0.26)));
    // (the wide-angle shot of our own galaxy sits on the Galactic Center at true scale: ring only there)
    const cap = o.anchor && V.t > 0.5 ? 0 : V.t < 0.5 ? (EXPORT ? 132 : 104) : EXPORT ? 150 : 118;
    let size = o.kind === "home" || o.kind === "solved" ? 0 : clamp(nn * 0.6, 0, cap);    // hidden ones: photo on hover only
    let op = layers.photos ? smooth((size - 40) / 30) * flightK : 0;
    const natural = op > 0.4 ? size : 0;
    const boost = o === hovered || o === selected || (o.revealAt && now - o.revealAt < 1700);
    if (boost) { size = Math.max(size, 124); op = 1; }
    o.photoSize = size;
    o.photoOp = op * (o.front ? 1 : 0);
    // too crowded for a photo of its own: the preview goes to the side, so it doesn't hide its neighbours
    // (a photo already shown in place just grows there)
    if ((o === hovered || o === selected) && o.kind !== "home" && !natural) o.callout = calloutFor(o, size, vis);
    o.sats = o.kids?.length && (o === hovered || o === selected) && V.t < 0.5 && !o.callout && o.photoOp > 0.4 ? satellites(o) : null;
  }

  // labels: most important first, skipped where they would overlap each other, the bars or the panel
  const placed = [[0, -1e4, W, SAFE.top], [0, SAFE.bottom, W, 1e4]];
  if (!$("#panel").hidden) { const r = $("#panel").getBoundingClientRect(); placed.push([r.left - 6, r.top, r.right, r.bottom]); }
  if (mapRect) placed.push(mapRect);
  for (const o of vis) {           // no label under someone else's photo (a target's own label sits clear of its photo)
    if (o.photoOp > 0.4 && !o.callout) {
      const R = o.sats ? o.sats.d + SAT_R : o.photoSize / 2;
      placed.push([o.s.x - R, o.s.y - R, o.s.x + R, o.s.y + R]);
    }
  }
  for (const fx of [sunFx, gcFx]) {              // the Sun's and the Galactic Center's own labels
    if (fx.alpha(V) < 0.3) continue;
    const s = project(fx.pos(V, tmp3), {});
    if (!s.ok) continue;
    const lab = fx.el.querySelector(".fx-label");
    if (!fx.labelW && fx.st.display === "") fx.labelW = lab.offsetWidth;
    const ox = fx === sunFx ? 10 : 16;
    placed.push([s.x - 12, s.y - 10, s.x + ox + (fx.labelW || 170), s.y + 10]);
  }
  const order = objs.filter((o) => o.onScreen).sort((a, b) => prio(b) - prio(a));
  for (const o of order) o.labelAt = null;
  for (const o of order) {
    const wants = o === hovered || o === selected || (layers.labels && o.front && (o.kind === "imaged" || o.kind === "wish" || o.kind === "lookup" || o.kind === "home"));
    // (the Sun's photos and, at true scale, the wide-angle Milky Way on the Galactic Center go without)
    if (!wants || ((o.kind === "home" || (o.anchor && V.t > 0.5)) && o !== hovered && o !== selected)) continue;
    if (!o.labelMeasured && o.st.display === "") {
      const lw = o.labelEl.offsetWidth;
      if (lw) { o.labelW = lw; o.labelMeasured = true; }
    }
    const w = o.labelW || o.name.length * 7 + 44, h = 16;
    if (o.callout) {                      // under the preview beside the ring, which nothing else may cover
      const R = o.photoSize / 2, cx = o.s.x + o.callout.dx, cy = o.s.y + o.callout.dy;
      const x0 = clamp(cx - w / 2, 6, W - 6 - w);
      o.labelAt = o.callout.dy + R + 6;
      o.labelDx = x0 - (o.s.x - w / 2);
      placed.push([cx - R - 4, cy - R - 4, cx + R + 4, cy + R + 4], [x0, o.s.y + o.labelAt, x0 + w, o.s.y + o.labelAt + h]);
      continue;
    }
    const photoR = o.sats ? o.sats.d + SAT_R + 2 : o.photoOp > 0.4 ? o.photoSize / 2 : 0;
    const off = Math.max(o.r * 1.45 + 5, photoR + 6);
    const x0 = clamp(o.s.x - w / 2, 6, W - 6 - w);          // keep it inside the window
    const rectAt = (dy) => [x0, o.s.y + dy, x0 + w, o.s.y + dy + h];
    const free = (r) => !placed.some((p) => r[0] < p[2] && r[2] > p[0] && r[1] < p[3] && r[3] > p[1]);
    // below, else above (above first when its line down to the disc runs below it, so the label leaves the
    // line in view); the hovered or selected target always gets a label, below if nothing fits
    const down = o.drop && project(footV.set(o.pos.x, 0, o.pos.z), {}).y > o.s.y + off;
    const dy = (down ? [-off - h, off] : [off, -off - h]).find((d) => free(rectAt(d))) ?? (o === hovered || o === selected ? off : null);
    if (dy != null) {
      placed.push(rectAt(dy));
      o.labelAt = dy;
      o.labelDx = x0 - (o.s.x - w / 2);
    }
  }

  // write the DOM
  for (const o of objs) {
    const show = o.alpha > 0.01 && o.onScreen;
    setStyle(o, "display", show ? "" : "none", (v) => { o.el.style.display = v; });
    if (!show) continue;
    setStyle(o, "tf", `translate3d(${px(o.s.x)}px,${px(o.s.y)}px,0)`, (v) => { o.el.style.transform = v; });
    setStyle(o, "op", Math.round(o.alpha * 100) / 100, (v) => { o.el.style.opacity = v; });
    // crops sit under the main targets, so where they overlap the pointer finds the main one
    setStyle(o, "z", o === hovered ? 30 : o === selected ? 25 : o.front ? (o.kind === "catalog" ? 1 : o.crop ? 8 : 10) : 0, (v) => { o.el.style.zIndex = v; });
    setStyle(o, "cls", `${o === selected ? " sel" : ""}${o === hovered ? " hover" : ""}`, () => {
      o.el.classList.toggle("sel", o === selected);
      o.el.classList.toggle("hover", o === hovered);
    });
    const ph = o.photoEl ? (o.photoOp ?? 0) : 0;
    if (o.photoEl) {
      setStyle(o, "ps", Math.round(o.photoSize), (v) => { o.photoEl.style.setProperty("--p", `${v}px`); });
      setStyle(o, "po", Math.round(ph * 100) / 100, (v) => { o.photoEl.style.opacity = v; });
      setStyle(o, "ro", ph > 0.6 && !o.callout ? 0 : 1, (v) => { o.ringEl.style.opacity = v; });
      const c = o.callout;
      setStyle(o, "co", c ? `${Math.round(c.dx)},${Math.round(c.dy)}` : "", (v) => {
        o.el.classList.toggle("callout", !!v);
        const [dx, dy] = v ? v.split(",").map(Number) : [0, 0];
        o.photoEl.style.setProperty("--ox", `${dx}px`);
        o.photoEl.style.setProperty("--oy", `${dy}px`);
        if (v) {           // a thin line from the ring to the preview
          const len = Math.hypot(dx, dy);
          o.leadEl.style.width = `${Math.max(0, len - o.photoSize / 2 - o.r - 3)}px`;
          o.leadEl.style.transform = `rotate(${Math.atan2(dy, dx)}rad) translateX(${o.r + 3}px)`;
        }
      });
    }
    if (o.kids?.length) {
      const s = o.sats;
      setStyle(o, "sats", s ? `${Math.round(s.d)},${Math.round(s.R)},` + s.items.map((it) => `${it.k.key}@${it.a.toFixed(2)}`).join("|") : "", () => {
        o.el.classList.toggle("has-sats", !!s);
        for (const k of o.kids) {
          const it = s?.items.find((x) => x.k === k);
          k.satEl.style.display = it ? "" : "none";
          if (!it) continue;
          k.satEl.lastElementChild.style.transform = `translate(${Math.cos(it.a) * s.d}px, ${Math.sin(it.a) * s.d}px) translate(-50%, -50%)`;
          const lead = k.satEl.firstElementChild;
          lead.style.width = `${Math.max(0, s.d - SAT_R - s.R - 4)}px`;
          lead.style.transform = `rotate(${it.a}rad) translateX(${s.R + 2}px)`;
        }
      });
    }
    // (with its crops around it, the target's own hover area covers them, so moving onto one keeps them open)
    const hit = Math.max(o.r * 2 + 10, ph > 0.4 && !o.callout ? o.photoSize : 0, o.sats ? 2 * (o.sats.d + SAT_R + 2) : 0, 18);
    setStyle(o, "hit", Math.round(hit), (v) => { o.hitEl.style.width = o.hitEl.style.height = `${v}px`; });
    const lab = o.labelAt;
    setStyle(o, "lab", lab == null ? "x" : `${Math.round(o.labelDx || 0)},${Math.round(lab)}`, (v) => {
      o.labelEl.style.opacity = v === "x" ? 0 : 1;
      if (v !== "x") { const [dx, dy] = v.split(","); o.labelEl.style.transform = `translate(calc(-50% + ${dx}px), ${dy}px)`; }
    });
    if (o.badgeEl) setStyle(o, "badge", Math.round(Math.max(o.r, ph > 0.4 && !o.callout ? o.photoSize / 2 : 0) * 0.72), (v) => { o.badgeEl.style.transform = `translate(${v - 4}px, ${-v - 4}px)`; });
  }

  for (const fx of fxs) {
    const a = fx.alpha(V);
    let s = null;
    if (a > 0.01) {
      const p = fx.pos(V, tmp3);
      s = project(p, {});
      if (s.ok && V.t < 0.5 && !V.inside && fx !== sunFx) {
        const k = tmp.copy(p).normalize().dot(camN) - ratio;
        if (k < -0.01 && (fx.el.classList.contains("const") || fx.el.classList.contains("grid"))) s.ok = false;   // far side
      }
    }
    fx.a = a;
    fx.s = a > 0.01 && s?.ok && s.x > -80 && s.x < W + 80 && s.y > -40 && s.y < H + 40 ? s : null;
  }
  // the arms' and rings' labels give way to everything placed above (targets' labels and photos, the Sun, the
  // Galactic Center, the bars), to the targets' rings, and the rings' to the arms'; they fade rather than pop
  const marks = vis.map((o) => [o.s.x - o.r - 3, o.s.y - o.r - 3, o.s.x + o.r + 3, o.s.y + o.r + 3]);
  const fade = 1 - Math.exp(-dtLast * 12);
  for (const fx of fxs.filter((f) => f.yields).sort((p, q) => p.yields - q.yields)) {
    let want = 0;
    if (fx.s) {
      if (!fx.labelW && fx.st.display === "") fx.labelW = fx.el.firstElementChild.offsetWidth;
      const w = fx.labelW || fx.el.textContent.length * 7 + 8, h = 14;
      // (with a margin: faint text right against a label reads as part of it)
      const rectAt = (s) => [s.x - w / 2 - 8, s.y - h / 2 - 4, s.x + w / 2 + 8, s.y + h / 2 + 4];
      const free = (r) => !placed.concat(marks).some((p) => r[0] < p[2] && r[2] > p[0] && r[1] < p[3] && r[3] > p[1]);
      // a label with other places to go (the pole's, further out along its line) tries them in turn
      const tries = [fx.s, ...(fx.alts?.() || []).map((p) => project(p, {})).filter((s) => s.ok && s.x > 0 && s.x < W && s.y > 0 && s.y < H)];
      const s = tries.find((t) => free(rectAt(t)));
      if (s) { want = 1; fx.s = s; placed.push(rectAt(s)); }
    }
    fx.k ??= want;
    fx.k += (want - fx.k) * fade;
    if (Math.abs(want - fx.k) < 0.01) fx.k = want;
    else markDirty(2);
  }
  for (const fx of fxs) {
    const s = fx.s, a = fx.a * (fx.yields ? fx.k : 1);
    const show = !!s && a > 0.01;
    setStyle(fx, "display", show ? "" : "none", (v) => { fx.el.style.display = v; });
    if (!show) continue;
    setStyle(fx, "tf", `translate3d(${px(s.x)}px,${px(s.y)}px,0)`, (v) => { fx.el.style.transform = v; });
    setStyle(fx, "op", Math.round(Math.min(1, a) * 100) / 100, (v) => { fx.el.style.opacity = v; });
  }

  updateEdgeChips();
}

/** Where a crowded target's enlarged preview goes: the side (of 8) where it covers the fewest other targets
 *  and stays on screen; null if it can grow in place without covering anything. */
function calloutFor(o, size, vis) {
  const R = size / 2;
  const others = vis.filter((q) => q !== o).map((q) => ({ x: q.s.x, y: q.s.y, r: Math.max(q.r + 4, q.photoOp > 0.4 && !q.callout ? q.photoSize / 2 : 0) }));
  const covers = (cx, cy) => others.reduce((n, q) => n + Math.max(0, R + q.r - Math.hypot(q.x - cx, q.y - cy)), 0);
  if (covers(o.s.x, o.s.y) < 1) return null;
  const panel = $("#panel").hidden ? null : $("#panel").getBoundingClientRect();
  const gap = o.r + 16 + R;
  let best = null;
  [0, 180, -45, -135, 45, 135, -90, 90].forEach((deg, i) => {      // sideways first, then the diagonals, up, down
    const dx = Math.cos(deg * D2R) * gap, dy = Math.sin(deg * D2R) * gap;
    const cx = o.s.x + dx, cy = o.s.y + dy;
    let score = covers(cx, cy) + i * 0.5 - (o.calloutDir === deg ? 15 : 0);     // and keep the side it had
    score += 4 * (Math.max(0, 8 + R - cx) + Math.max(0, cx + R + 8 - W) + Math.max(0, SAFE.top + 8 + R - cy) + Math.max(0, cy + R + 8 - SAFE.bottom));
    if (panel) score += 4 * Math.max(0, Math.min(cx + R, panel.right) - Math.max(cx - R, panel.left - 8)) * (cy + R > panel.top && cy - R < panel.bottom ? 1 : 0);
    if (!best || score < best.score) best = { deg, dx, dy, score };
  });
  o.calloutDir = best.deg;
  return { dx: best.dx, dy: best.dy };
}

const prio = (o) => (o === selected ? 1e6 : o === hovered ? 9e5 : o.kind === "imaged" ? (o.crop ? 4.5e5 : 5e5 + (o.agg?.seconds || 0)) : o.kind === "lookup" ? 4e5
  : o.kind === "wish" ? 3e5 : o.kind === "home" ? 2e5 : o.kind === "solved" ? 1.5e5 : 0) + (o.front ? 1e5 : 0);

// off-screen targets in the true-scale view get a chip on the edge pointing their way
const chipEls = new Map();
function updateEdgeChips() {
  const want = [];
  if (V.t > 0.95 && !EXPORT_HIDE_CHIPS) {
    for (const o of objs) {
      if (!(o.kind === "imaged" || o.kind === "wish" || o.kind === "lookup") || !o.dist || hiddenByReplay(o)) continue;
      if (o.kind === "wish" && !layers.wishlist) continue;
      if ((o.onScreen && o.s?.ok) || o.merged) continue;
      want.push(o);
    }
  }
  want.sort((a, b) => prio(b) - prio(a));
  // targets off the same edge in (nearly) the same direction share one chip, named after the most important
  // one: "NGC 6207 +2 · 52.2–439 Mly" for the galaxies behind M13
  const groups = [];
  for (const o of want) {
    tmp.copy(o.pos).applyMatrix4(camera.matrixWorldInverse);
    let dx = tmp.x, dy = -tmp.y;
    if (Math.hypot(dx, dy) < 1e-9) dx = 1;
    const a = Math.atan2(dy, dx);
    const g = groups.find((q) => Math.abs(((a - q.a + 3 * Math.PI) % (2 * Math.PI)) - Math.PI) < 0.12);
    if (g) g.all.push(o);
    else groups.push({ o, a, dx, dy, all: [o] });
  }
  const top = SAFE.top + 12, bottom = SAFE.bottom - 8, left = 16, right = W - 16;
  const cx = W / 2, cy = (top + bottom) / 2;
  const placed = [];
  const keep = new Set();
  for (const { o, dx, dy, all } of groups.slice(0, 14)) {
    const sx = dx > 0 ? (right - cx) / dx : (left - cx) / dx;
    const sy = dy > 0 ? (bottom - cy) / dy : (top - cy) / dy;
    const k = Math.min(Math.abs(sx), Math.abs(sy));
    let x = cx + dx * k, y = cy + dy * k;
    let el = chipEls.get(o.key);
    if (!el) {
      el = document.createElement("div");
      el.className = `edge-chip${o.kind === "imaged" ? "" : " wish"}`;
      el.dataset.key = o.key;
      el.style.setProperty("--c", o.color);
      el.innerHTML = `<i>➜</i><span></span>`;
      overlay.appendChild(el);
      chipEls.set(o.key, el);
    }
    const ds = all.map((q) => q.dist);
    const text = all.length === 1 ? `${o.name} · ${fmtDist(o.dist)}` : `${o.name} +${all.length - 1} · ${fmtRange(Math.min(...ds), Math.max(...ds))}`;
    if (el.dataset.text !== text) {
      el.dataset.text = text;
      el.lastChild.textContent = text;
      el.title = all.length === 1 ? "" : all.map((q) => `${q.name} · ${fmtDist(q.dist)}`).join("\n");
    }
    const w = el.offsetWidth || 120, h = 22;
    const vertical = Math.abs(sx) < Math.abs(sy);
    x = clamp(x, left + w / 2, right - w / 2);
    y = clamp(y, top + h / 2, bottom - h / 2);
    let tries = 0;
    const hits = () => placed.some((p) => Math.abs(p.x - x) < (p.w + w) / 2 + 4 && Math.abs(p.y - y) < h + 2)
      || (mapRect && x + w / 2 > mapRect[0] && y + h / 2 > mapRect[1]);       // the map in the bottom right corner
    while (hits() && tries < 10) {
      tries++;
      const step = (tries % 2 ? 1 : -1) * Math.ceil(tries / 2);
      if (vertical) y = clamp(y + step * (h + 3) * (tries % 2 ? 1 : 2), top + h / 2, bottom - h / 2);
      else x = clamp(x + step * (w / 2 + 8), left + w / 2, right - w / 2);
    }
    if (hits()) continue;
    placed.push({ x, y, w });
    keep.add(o.key);
    el.style.transform = `translate3d(${px(x)}px,${px(y)}px,0) translate(-50%,-50%)`;
    el.firstChild.style.transform = `rotate(${Math.atan2(dy, dx).toFixed(3)}rad)`;
    el.style.display = "";
  }
  for (const [key, el] of chipEls) if (!keep.has(key)) el.style.display = "none";
}
let EXPORT_HIDE_CHIPS = false;

// ---------- loop ----------
let dirty = 3, lastT = performance.now(), dtLast = 1 / 60;
const markDirty = (n = 3) => { dirty = Math.max(dirty, n); };

function step(now) {
  const dt = Math.min(0.25, (now - lastT) / 1000);
  lastT = now;
  dtLast = dt;
  let moving = false;

  if (pendingFly && view.z >= Z_TRUE - 0.03) { const o = pendingFly; pendingFly = null; startFlight(o); }
  if (pendingStop && view.z >= Z_TRUE - 0.02) { const s = pendingStop; pendingStop = null; trueLock = false; goStop(s); }
  if (trueLock && !focusObj && view.z >= Z_TRUE - 0.001 && goal.z >= Z_TRUE - 0.001) trueLock = false;

  if (flight) {
    const s = clamp((now - flight.t0) / flight.dur, 0, 1), e = easeInOut(s);
    focusPoint.lerpVectors(flight.from, flight.to, e);
    view.z = goal.z = lerp(flight.z0, flight.z1, e) + flight.hop * Math.sin(Math.PI * s);
    if (s >= 1) { focusObj = flight.obj; flight = null; }
    moving = true;
  } else {
    const k = 1 - Math.exp(-dt * 7.5);
    const dz = goal.z - view.z;
    if (Math.abs(dz) > 1e-4) { view.z += dz * k; moving = true; } else view.z = goal.z;
    let dy = ((goal.yaw - view.yaw + Math.PI) % (2 * Math.PI) + 2 * Math.PI) % (2 * Math.PI) - Math.PI;
    if (Math.abs(dy) > 1e-5) { view.yaw += dy * k; moving = true; } else view.yaw = goal.yaw;
    const dp = goal.pitch - view.pitch;
    if (Math.abs(dp) > 1e-5) { view.pitch += dp * k; moving = true; } else view.pitch = goal.pitch;
  }
  if (replay) { stepReplay(now); moving = true; }
  if (focusPoint.distanceToSquared(focusObj ? truePos(focusObj, tmp) : autoFocus(viewFromZ(view.z, !!(focusObj || trueLock)).D, tmp)) > 1e-6) moving = true;

  if (moving || dirty > 0) {
    updateScene(now);
    updateOverlay(now);
    updateLadderCursor();
    updateModeText();
    renderer.render(scene, camera);
    dirty = Math.max(0, dirty - 1);
    if (!moving && dirty === 0 && !EXPORT) saveView();
  }
  requestAnimationFrame(step);
}

let saveTimer = 0;
function saveView() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => store.set("view", { yaw: goal.yaw, pitch: goal.pitch, z: focusObj || trueLock ? Math.max(goal.z, Z_TRUE) : goal.z }), 300);
}

// the part of the window not covered by the top bar (or the export header) and the ladder
const SAFE = { top: 0, bottom: 1 };
function measureSafe() {
  SAFE.top = (EXPORT ? $("#exportHead") : $(".uv-top")).getBoundingClientRect().bottom + (EXPORT ? 10 : 4);
  SAFE.bottom = ONLY ? H - 40 : $("#bottom").getBoundingClientRect().top - 8;      // a card has no bottom bar
  if (SAFE.bottom - SAFE.top < 160) { SAFE.top = 0; SAFE.bottom = H; }
  const r = mapEl.getBoundingClientRect();            // (none where the window is too narrow for it)
  mapBox = r.width ? [r.left - 6, r.top - 6, r.right, r.bottom] : null;
}

function resize() {
  W = innerWidth; H = innerHeight;
  renderer.setSize(W, H, false);
  measureSafe();
  buildLadder();
  markDirty();
}
addEventListener("resize", resize);

// ---------- navigation ----------
function zLimits() { return focusObj ? [Z_FOCUS_MIN, Z_MAX] : [Z_MIN, Z_MAX]; }

function unfocus(keepTrue = true) {
  if (!focusObj && !flight) return;
  flight = null;
  if (keepTrue && view.z < Z_TRUE) { trueLock = true; goal.z = Math.max(goal.z, Z_TRUE); }
  focusObj = null;
}

function goStop(name) {
  stopReplayCamera();
  if ((focusObj || trueLock) && view.z < Z_TRUE - 0.02 && name !== "universe") {
    unfocus(true);
    pendingStop = name;
    return;
  }
  unfocus(true);
  pendingFly = null;
  goal.z = STOPS[name];
  if (name === "sky") goal.pitch = 0.06;
  if (name === "globe") goal.pitch = 0.42;
  if (name === "universe") goal.pitch = 0.62;
  markDirty();
}

function lookAt(o) {
  const u = o.dir;
  if (!u) return;
  if (hz.on) { hz.az = Math.atan2(u.dot(hz.E), u.dot(hz.N)); hz.alt = clamp(Math.asin(clamp(u.dot(hz.Z), -1, 1)), -0.6, 1.5); }
  if (view.z < 0.45) {
    goal.yaw = Math.atan2(-u.z, -u.x); goal.pitch = clamp(Math.asin(clamp(-u.y, -1, 1)), -1.45, 1.45);
    goal.z = Math.min(goal.z, -0.5);
  } else {
    goal.yaw = Math.atan2(u.z, u.x); goal.pitch = clamp(Math.asin(clamp(u.y, -1, 1)), -1.15, 1.15);
  }
  markDirty();
}

function flyTo(o) {
  if (!o) return;
  if (!o.dist && o.kind !== "home" && !o.anchor) { lookAt(o); return; }
  if (view.z < Z_TRUE - 0.03 && !focusObj && !trueLock) { pendingFly = o; goal.z = Math.max(goal.z, Z_TRUE); markDirty(); return; }
  startFlight(o);
}

/** Click on the Sun: from the globe step inside the sky; at true scale zoom in to its neighbourhood. */
function sunClicked() {
  if (!V.trueScale && V.t < 0.5) { goStop("sky"); return; }
  select(null);
  startFlight(SUN_FOCUS, zForHalfWidth(800));
}

function startFlight(o, zEnd = null) {
  const to = truePos(o, new THREE.Vector3());
  const dist = o === SUN_FOCUS || o.kind === "home" ? 60 : o.anchor ? GC_LY * 1.4 : o.dist;
  const z1 = clamp(zEnd ?? zOfD(clamp(dist * 0.28, 25, 9e7)), Z_FOCUS_MIN, Z_MAX);
  const from = focusPoint.clone();
  const sep = from.distanceTo(to);
  const zHop = zOfD(Math.max(sep * 1.2 / TAN_HALF, D_OUT));
  const hop = Math.max(0, zHop - Math.max(view.z, z1));
  flight = { t0: performance.now(), dur: 1300 + 260 * hop, from, to, z0: view.z, z1, hop, obj: o.kind === "home" ? SUN_FOCUS : o };
  trueLock = false;
  markDirty();
}

// ---------- input ----------
const pointers = new Map();
let drag = null, pinch = null, lastClick = { key: null, t: 0 };

function inside() { return V.D < 0.9 * R_G && !V.trueScale && V.t < 0.5; }

document.addEventListener("pointerdown", (e) => {
  const hit = e.target.closest?.(".mk-hit, .mk-sat, .edge-chip");
  if (e.target !== canvas && !hit) return;
  if (e.pointerType === "mouse" && e.button !== 0) return;
  pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
  if (pointers.size === 2) {
    const [a, b] = [...pointers.values()];
    pinch = { d: Math.hypot(a.x - b.x, a.y - b.y), z: goal.z };
    drag = null;
    return;
  }
  drag = { id: e.pointerId, x: e.clientX, y: e.clientY, x0: e.clientX, y0: e.clientY, moved: false, hit };
  try { e.target.setPointerCapture(e.pointerId); } catch { /* not capturable */ }
});
document.addEventListener("pointermove", (e) => {
  if (pointers.has(e.pointerId)) pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
  if (pinch && pointers.size === 2) {
    const [a, b] = [...pointers.values()];
    const d = Math.hypot(a.x - b.x, a.y - b.y);
    const [lo, hi] = zLimits();
    goal.z = clamp(pinch.z - Math.log2(d / pinch.d) * 0.9, lo, hi);
    markDirty();
    return;
  }
  if (!drag || e.pointerId !== drag.id) return;
  const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
  drag.x = e.clientX; drag.y = e.clientY;
  if (!drag.moved && Math.hypot(e.clientX - drag.x0, e.clientY - drag.y0) < 5) return;
  if (!drag.moved) { drag.moved = true; canvas.classList.add("dragging"); stopReplayCamera(); }
  if (flight) { focusObj = flight.obj; flight = null; }
  const grab = inside();
  const k = grab ? (camera.fov * D2R) / H : 0.0055;
  const sgn = grab ? -1 : 1;
  if (hzLive()) {
    hz.az -= dx * k;
    hz.alt = clamp(hz.alt + dy * k, -0.6, 1.5);
    markDirty();
    return;
  }
  view.yaw = goal.yaw = view.yaw + sgn * dx * k;
  view.pitch = goal.pitch = clamp(view.pitch + sgn * dy * k, -1.5, 1.5);
  markDirty();
});
function endPointer(e) {
  pointers.delete(e.pointerId);
  if (pointers.size < 2) pinch = null;
  if (!drag || e.pointerId !== drag.id) return;
  canvas.classList.remove("dragging");
  const d = drag;
  drag = null;
  if (d.moved || e.type === "pointercancel") return;
  if (d.hit) {
    const key = d.hit.dataset.key;
    const o = byKey.get(key);
    if (!o) return;
    if (d.hit.classList.contains("edge-chip")) { select(o); flyTo(o); return; }
    const now = performance.now();
    if (lastClick.key === key && now - lastClick.t < 380) { V.t > 0.5 || V.trueScale ? flyTo(o) : lookAt(o); lastClick = { key: null, t: 0 }; return; }
    lastClick = { key, t: now };
    select(o);
  } else if (e.target === canvas) {
    select(null);
  }
}
document.addEventListener("pointerup", endPointer);
document.addEventListener("pointercancel", endPointer);

// A crop's small photo around its main target counts as hovering the main target, so they stay open.
overlay.addEventListener("pointerover", (e) => {
  const h = e.target.closest?.(".mk-hit, .mk-sat");
  if (!h) return;
  hovered = byKey.get(h.closest(".mk").dataset.key) || null;
  markDirty();
});
overlay.addEventListener("pointerout", (e) => {
  const h = e.target.closest?.(".mk-hit, .mk-sat");
  if (!h) return;
  const mk = h.closest(".mk"), to = e.relatedTarget?.closest?.(".mk-hit, .mk-sat");
  if (to && mk.contains(to)) return;           // still on this target or one of its crops
  if (hovered && hovered.key === mk.dataset.key) { hovered = null; markDirty(); }
});

addEventListener("wheel", (e) => {
  if (e.target.closest?.(".panel, .q-results, .layers-menu, .hz-bar")) return;
  e.preventDefault();
  const [lo, hi] = zLimits();
  const delta = e.deltaMode === 1 ? e.deltaY * 33 : e.deltaY;
  goal.z = clamp(goal.z + delta * 0.0011, lo, hi);
  if (flight) { focusObj = flight.obj; flight = null; }
  pendingFly = null;
  markDirty();
}, { passive: false });

addEventListener("keydown", (e) => {
  if (solarOn) return;                       // the Solar tab shown: the keys are its own
  if (e.target.matches?.("input, textarea, select")) {
    if (e.key === "Escape") e.target.blur();
    return;
  }
  const [lo, hi] = zLimits();
  if (e.key === "Escape") {
    if (replay) stopReplay();
    else if (!$("#layersMenu").hidden) toggleLayers(false);
    else if (selected) select(null);
    else if (focusObj) { unfocus(true); markDirty(); }
  } else if (e.key === "+" || e.key === "=") goal.z = clamp(goal.z - 0.25, lo, hi);
  else if (e.key === "-" || e.key === "_") goal.z = clamp(goal.z + 0.25, lo, hi);
  else if (hzLive() && e.key.startsWith("Arrow")) {
    if (e.key === "ArrowLeft") hz.az -= 0.15;
    else if (e.key === "ArrowRight") hz.az += 0.15;
    else hz.alt = clamp(hz.alt + (e.key === "ArrowUp" ? 0.12 : -0.12), -0.6, 1.5);
  }
  else if (e.key === "ArrowLeft") goal.yaw -= 0.15;
  else if (e.key === "ArrowRight") goal.yaw += 0.15;
  else if (e.key === "ArrowUp") goal.pitch = clamp(goal.pitch + 0.12, -1.5, 1.5);
  else if (e.key === "ArrowDown") goal.pitch = clamp(goal.pitch - 0.12, -1.5, 1.5);
  else if (e.key === "1") goStop("sky");
  else if (e.key === "2") goStop("globe");
  else if (e.key === "3") goStop("universe");
  else if (e.key === "/") { e.preventDefault(); $("#q").focus(); }
  else return;
  markDirty();
});

// ---------- top bar ----------
for (const b of document.querySelectorAll("[data-stop]")) b.addEventListener("click", () => {
  if (b.dataset.stop === "solar") { showSolar(true); return; }
  if (solarOn) showSolar(false);
  goStop(b.dataset.stop);
});

// the Solar System as a 4th view: solar.html in a frame under the bar, with its own scene, panel and time bar; the
// Universe's own controls step aside meanwhile. No Solar tab where there is no Solar System page (the phone's share
// without an asteroid on its orbit).
const solarFrame = $("#solarFrame");
let solarOn = false;
function showSolar(on) {
  solarOn = on;
  document.body.classList.toggle("solar-on", on);
  solarFrame.hidden = !on;
  if (on) {
    if (replay) stopReplay();
    if (!solarFrame.getAttribute("src")) solarFrame.src = "solar.html?embed";
    placeSolar();
  }
  for (const b of document.querySelectorAll("[data-stop]")) b.classList.toggle("active", on && b.dataset.stop === "solar");
  markDirty();
}
function placeSolar() {
  const h = $(".uv-top").offsetHeight;
  solarFrame.style.top = `${h}px`;
  solarFrame.style.height = `calc(100% - ${h}px)`;
}
addEventListener("resize", () => { if (solarOn) placeSolar(); });
fetch("solar.html", { method: "HEAD" }).then((r) => r.ok).catch(() => false).then((ok) => { if (!ok) $('[data-stop="solar"]')?.remove(); });
$("#fsBtn").addEventListener("click", () => {
  if (document.fullscreenElement) document.exitFullscreen();
  else document.documentElement.requestFullscreen?.();
});

function renderLayers() {
  $("#layersMenu").innerHTML = LAYERS.map(([k, label, note]) =>
    `<label class="layer-row"><span>${label}<small>${note}</small></span><input type="checkbox" data-layer="${k}" ${layers[k] ? "checked" : ""}></label>`).join("");
}
function toggleLayers(open) {
  $("#layersMenu").hidden = !open;
  $("#layersBtn").setAttribute("aria-expanded", open);
  $("#layersBtn").classList.toggle("on", open);
}
$("#layersBtn").addEventListener("click", (e) => { e.stopPropagation(); toggleLayers($("#layersMenu").hidden); });
$("#layersMenu").addEventListener("change", (e) => {
  const k = e.target.dataset.layer;
  if (!k) return;
  layers[k] = e.target.checked;
  store.set("layers", layers);
  if (k === "solved" || k === "wishlist") { renderLegend(); buildLadder(); }
  markDirty();
});
document.addEventListener("click", (e) => {
  if (!$("#layersMenu").hidden && !e.target.closest("#layersMenu, #layersBtn")) toggleLayers(false);
  if (!e.target.closest(".uv-search")) closeResults();
});

function updateModeText() {
  const name = $("#modeName"), hint = $("#modeHint");
  const stop = V.trueScale || V.t > 0.5 ? "universe" : view.z < 0.45 ? "sky" : "globe";
  for (const b of document.querySelectorAll("[data-stop]")) b.classList.toggle("active", solarOn ? b.dataset.stop === "solar" : b.dataset.stop === stop);
  hzBar.hidden = EXPORT || stop !== "sky" || !!focusObj || !Object.keys(OBS.sites).length;
  let n, h;
  const tip = (s) => (EXPORT ? "" : s);
  if (focusObj && focusObj !== SUN_FOCUS) { n = focusObj.name; h = `true scale · view ${fmtDist(V.V * 2)} across${tip(" · Esc to return")}`; }
  else if (V.inside) { n = "Sky globe"; h = EXPORT ? "the sky around the Sun · directions only" : "you are at the Sun · drag to look around · scroll out to step outside"; }
  else if (V.t < 0.02) { n = "Sky globe"; h = EXPORT ? "where each target sits on the sky · directions only" : "directions only · scroll out and every target travels to its real distance"; }
  else if (V.t < 0.98) { n = "Unfolding"; h = "each target slides along its arrow to its true distance"; }
  else {
    const R = V.V * 2;
    // the Local Group by name only once Andromeda is in the picture: before that, the space around our galaxy
    const m31 = R >= 4e5 && R < 2e7 ? project(M31_POS, {}) : null;
    const lg = m31?.ok && m31.x > 0 && m31.x < W && m31.y > SAFE.top && m31.y < SAFE.bottom;
    n = focusObj === SUN_FOCUS || R < 6000 ? "Solar neighbourhood" : R < 4e5 ? "The Milky Way"
      : R < 2e7 ? (lg ? "The Local Group" : "Around the Milky Way") : "Deep sky";
    h = `true scale · view ${fmtDist(R)} across${tip(focusObj ? " · Esc to return" : " · scroll to zoom")}`;
  }
  if (name.textContent !== n) name.textContent = n;
  if (hint.textContent !== h) hint.textContent = h;
}

function renderLegend() {
  const n = (k) => objs.filter((o) => o.kind === k).length;
  $("#legend").innerHTML = `<span><i></i>${n("imaged") + n("home")} imaged</span><span><i class="w"></i>${n("wish")} wishlist</span>`
    + (layers.solved && n("solved") ? `<span><i class="s"></i>${n("solved")} plate-solved</span>` : "") + `<span><i class="c"></i>${n("catalog")} catalog</span>`;
}

// ---------- the distance ladder ----------
const LAD = { lo: 1, hi: 8.5, pad: 16 };     // hi grows with the farthest target (buildObjects)
const ladX = (lg, w) => LAD.pad + ((lg - LAD.lo) / (LAD.hi - LAD.lo)) * (w - 2 * LAD.pad);
function buildLadder() {
  const el = $("#ladder");
  const w = el.clientWidth, h = el.clientHeight;
  if (!w) return;
  const ty = 21;
  const narrow = w < 520;
  const ticks = [[1, "10 ly"], [2, "100 ly"], [3, "1,000 ly"], [4, "10 kly"], [5, "100 kly"], [6, "1 Mly"], [7, "10 Mly"], [8, "100 Mly"], [9, "1 Gly"], [10, "10 Gly"]]
    .filter(([lg]) => lg <= LAD.hi && (!narrow || lg % 2));
  const regions = narrow ? [] : [["Neighbourhood", 1, 3.6], ["Milky Way", 3.6, 5.15], ["Local Group", 5.15, 6.95], ["Deep sky", 6.95, LAD.hi]];
  const dots = objs.filter((o) => o.dist && (o.kind === "imaged" || o.kind === "wish" || o.kind === "lookup" || (o.kind === "solved" && layers.solved))
    && !(o.kind === "wish" && !layers.wishlist))
    .map((o) => ({ o, x: ladX(Math.log10(o.dist), w) })).sort((a, b) => a.x - b.x);
  const lanes = [];
  for (const d of dots) {
    let lane = 0;
    while (lanes[lane] != null && d.x - lanes[lane] < 10) lane++;
    lanes[lane] = d.x;
    d.y = ty + [0, -9, 9, -18, 18][lane % 5];
  }
  const regionMarks = (narrow ? [[0, 3.6], [0, 5.15], [0, 6.95]] : regions.slice(1)).map(([, a]) => `<line class="region-line" x1="${ladX(a, w)}" x2="${ladX(a, w)}" y1="3" y2="${h - 2}"/>`).join("");
  el.innerHTML = `<svg viewBox="0 0 ${w} ${h}" aria-hidden="true">
    <defs><linearGradient id="ladderGrad" x1="0" x2="1"><stop offset="0" stop-color="#34454d"/><stop offset="0.45" stop-color="#3a3752"/><stop offset="1" stop-color="#1f1b2c"/></linearGradient></defs>
    ${regionMarks}
    <rect class="track" x="${LAD.pad}" y="${ty - 6}" width="${w - 2 * LAD.pad}" height="12" rx="6"/>
    ${ticks.map(([lg, t]) => `<line class="tick" x1="${ladX(lg, w)}" x2="${ladX(lg, w)}" y1="${ty + 7}" y2="${ty + 11}"/>
      <text class="tick-l" x="${ladX(lg, w)}" y="${ty + 23}" text-anchor="middle">${t}</text>`).join("")}
    ${regions.map(([n, a, b]) => `<text class="region" x="${(ladX(a, w) + ladX(b, w)) / 2}" y="${h - 3}" text-anchor="middle">${n}</text>`).join("")}
    ${dots.map((d) => d.o.kind === "imaged"
      ? `<circle class="tdot" data-key="${esc(d.o.key)}" cx="${d.x}" cy="${d.y}" r="4.6" fill="${d.o.color}" stroke="#0b0f14" stroke-width="1.5"/>`
      : d.o.kind === "solved" ? `<circle class="tdot" data-key="${esc(d.o.key)}" cx="${d.x}" cy="${d.y}" r="3" fill="#0b0f14" stroke="${d.o.color}" stroke-width="1.3"/>`
      : `<circle class="tdot" data-key="${esc(d.o.key)}" cx="${d.x}" cy="${d.y}" r="4" fill="#0b0f14" stroke="${WISH_COLOR}" stroke-width="1.4" stroke-dasharray="2 1.6"/>`).join("")}
    <g id="ladCursor"><line class="cursor" x1="0" x2="0" y1="${ty - 13}" y2="${ty + 13}"/><path class="cursor-knob" d="M-5,${ty - 19} L5,${ty - 19} L0,${ty - 12} Z"/></g>
  </svg>`;
  el.dataset.w = w;
  ladderCursorX = null;
}
let ladderCursorX = null;
function updateLadderCursor() {
  const el = $("#ladder");
  const globeMode = !V.trueScale && V.t < 0.98;
  el.classList.toggle("globe", globeMode);
  if (globeMode) return;
  const x = ladX(clamp(Math.log10(V.V * 2), LAD.lo, LAD.hi), +el.dataset.w || el.clientWidth);
  if (ladderCursorX !== null && Math.abs(x - ladderCursorX) < 0.2) return;
  ladderCursorX = x;
  $("#ladCursor")?.setAttribute("transform", `translate(${x.toFixed(1)},0)`);
  el.setAttribute("aria-valuenow", Math.log10(V.V * 2).toFixed(2));
}
function ladderJump(clientX) {
  const el = $("#ladder"), r = el.getBoundingClientRect();
  const lg = LAD.lo + ((clientX - r.left - LAD.pad) / (r.width - 2 * LAD.pad)) * (LAD.hi - LAD.lo);
  const half = 10 ** clamp(lg, LAD.lo, LAD.hi) / 2;
  let z = zForHalfWidth(half);
  stopReplayCamera();
  if (focusObj && focusObj !== SUN_FOCUS) unfocus(true);
  if (z < Z_TRUE) { if (!focusObj) { flight = null; focusObj = SUN_FOCUS; } z = Math.max(z, Z_FOCUS_MIN); }
  else if (focusObj === SUN_FOCUS) { focusObj = null; trueLock = true; }
  goal.z = clamp(z, Z_FOCUS_MIN, Z_MAX);
  markDirty();
}
let ladderDrag = false;
$("#ladder").addEventListener("pointerdown", (e) => {
  const dot = e.target.closest(".tdot");
  if (dot) { const o = byKey.get(dot.dataset.key); if (o) { select(o); flyTo(o); } return; }
  ladderDrag = true;
  $("#ladder").setPointerCapture(e.pointerId);
  ladderJump(e.clientX);
});
$("#ladder").addEventListener("pointermove", (e) => {
  if (ladderDrag) { ladderJump(e.clientX); return; }
  const dot = e.target.closest(".tdot");
  const o = dot && byKey.get(dot.dataset.key);
  if (o) showTip(`<b>${esc(o.name)}</b><br><span class="m">${esc(o.id)} · ${fmtDist(o.dist)}${o.kind === "wish" ? " · wishlist" : o.crop ? ` · from ${esc(o.crop.parent_name)}` : ""}</span>`, e.clientX, e.clientY);
  else hideTip();
});
$("#ladder").addEventListener("pointerup", () => { ladderDrag = false; });
$("#ladder").addEventListener("pointerleave", hideTip);
$("#ladder").addEventListener("keydown", (e) => {
  if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
  e.stopPropagation();
  e.preventDefault();
  const [lo, hi] = zLimits();
  goal.z = clamp(goal.z + (e.key === "ArrowRight" ? 0.25 : -0.25), lo, hi);
  markDirty();
});

function showTip(html, x, y) {
  const tip = $("#tip");
  tip.innerHTML = html;
  tip.hidden = false;
  const r = tip.getBoundingClientRect();
  tip.style.left = `${clamp(x - r.width / 2, 8, innerWidth - r.width - 8)}px`;
  tip.style.top = `${y - r.height - 14}px`;
}
function hideTip() { $("#tip").hidden = true; }

// ---------- selection and the detail panel ----------
function select(o) {
  selected = o;
  if (o) renderPanel(o); else $("#panel").hidden = true;
  markDirty();
}

function renderPanel(o) {
  const t = o.target, a = o.agg;
  const imaged = o.kind === "imaged" || o.kind === "home" || o.kind === "solved";
  const onWish = !!o.wish;
  const canWish = !LOOK && !!(o.cat || o.kind === "lookup");
  const kicker = [o.category, o.id !== o.name ? o.id : null].filter(Boolean).join(" · ");
  const sub = [o.type && o.type !== o.category ? o.type : null, o.constellation ? `in ${o.constellation}` : null].filter(Boolean).join(" · ");
  const f = o.crop?.frame;
  // a crop: the cut-out, and on request the whole frame with the crop outlined
  const frameFig = f ? `<div class="p-frame" hidden><img src="${esc(f.card)}" alt="${esc(o.crop.parent_name)}, the whole frame">
      <svg viewBox="0 0 ${f.width} ${f.height}" preserveAspectRatio="xMidYMid meet" aria-hidden="true">
        <path class="fr-dim" fill-rule="evenodd" d="M0 0H${f.width}V${f.height}H0Z M${f.box[0]} ${f.box[1]}V${f.box[3]}H${f.box[2]}V${f.box[1]}Z"/>
        <rect class="fr-box" x="${f.box[0]}" y="${f.box[1]}" width="${f.box[2] - f.box[0]}" height="${f.box[3] - f.box[1]}"/></svg></div>
    <button class="p-frame-btn" type="button" data-act="frame" aria-pressed="false">Full frame</button>` : "";
  const hero = t?.hero
    ? `<a href="${esc(t.hero.large)}" data-act="photo" title="View it, and the target's other pictures"><img src="${esc(t.hero.card)}" alt="${esc(o.name)}"></a>${frameFig}`
    : `<div class="p-none"><div class="ring-demo"></div>${o.kind === "home" ? "No image yet" : onWish ? "On your wishlist" : "Not imaged yet"}</div>`;
  const facts = [];
  if (o.dist) facts.push(["Distance", fmtDist(o.dist)]);
  else if (o.kind !== "home" && !o.anchor) facts.push(["Distance", "unknown"]);
  if (o.l != null) facts.push(["Galactic l · b", `${o.l.toFixed(1)}° · ${o.b >= 0 ? "+" : "−"}${Math.abs(o.b).toFixed(1)}°`]);
  if (imaged && a) {
    facts.push([o.crop ? "Hours · its frame" : "Hours", hrs(a.seconds), true], ["Nights", nf0.format(a.nights.size)]);
    if (a.frames) facts.push(["Frames", nf0.format(a.frames)]);
    facts.push(["First imaged", fmtDay(a.first)]);
  }
  const c = o.cat;
  if (c?.magnitude != null) facts.push(["Magnitude", Number(c.magnitude).toFixed(1)]);
  if (c?.size) facts.push(["Size", `${String(c.size).replace(/x/g, "×")}′`]);
  const light = o.dist && o.kind !== "home"
    ? `<p class="p-light">${imaged ? "The light in your photo" : "Light reaching us tonight"} left ${esc(withArticle(o.name))} <b>${fmtYears(o.dist)} ago</b>.</p>`
    : o.anchor ? `<p class="p-light">A wide-angle shot of our own galaxy. In the true-scale view it sits on the <b>Galactic Center</b>.</p>` : "";
  const versions = t?.versions?.length ? `<div class="p-versions">${t.versions.slice(-6).map((v) =>
    `<a href="./#t=${encodeURIComponent(t.key)}" class="${v.kind === "final" ? "final" : ""}" title="${esc(v.kind === "final" ? "Processed" : "Onboard stack")} · ${fmtDay(v.date)}"><img src="${esc(v.card)}" alt=""></a>`).join("")}</div>` : "";
  const notes = [];
  if (o.crop) {
    notes.push(`Cut from the ${esc(o.crop.parent_name)} frame (${esc(o.crop.frame.file)}); its hours and nights are that frame's, counted once under ${esc(o.crop.parent_name)}.`);
    if (o.kind === "solved") notes.push("Hidden: it shows because “All plate-solved objects” is on. Give it a card of its own in the database's Plate solving section.");
  }
  if (t?.position_source === "pointing") notes.push("Position from the scope's own pointing (FITS RA/DEC): this target is not in data/objects.json.");
  if (o.kind === "lookup") notes.push(`Found online: ${esc(o.cat.source || "SIMBAD")}. Adding it to the wishlist also adds it to data/objects.json.`);
  else if (c?.source) notes.push(`Catalog entry: ${esc(c.source)}.`);
  const travel = V.t > 0.5 || V.trueScale ? "Fly here" : "Look here";
  const p = $("#panel");
  p.style.setProperty("--c", o.color);
  p.innerHTML = `
    <div class="p-hero${t?.hero ? "" : " empty"}">${hero}
      <button class="p-close" type="button" aria-label="Close" data-act="close"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M4 4l8 8M12 4l-8 8"/></svg></button></div>
    <div class="p-body">
      <div class="p-kicker">${esc(kicker)}</div>
      <h2 class="p-title">${esc(o.name)}</h2>
      ${sub ? `<div class="p-sub">${esc(sub)}</div>` : ""}
      ${light}
      <div class="p-facts">${facts.map(([k, v, hl]) => `<div><div class="k">${k}</div><div class="v${hl ? " hl" : ""}">${esc(v)}</div></div>`).join("")}</div>
      ${versions}
      ${skyTarget(o) && Object.keys(OBS.sites).length ? `<section class="p-sky" aria-label="Altitude"></section>` : ""}
      <div class="p-actions">
        ${o.dir || o.kind === "home" ? `<button class="p-btn" type="button" data-act="go"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5"><circle cx="8" cy="8" r="5.5"/><circle cx="8" cy="8" r="1.6" fill="currentColor"/></svg>${travel}</button>` : ""}
        ${canWish ? `<button class="p-btn wish${onWish ? " on" : ""}" type="button" data-act="wish">${onWish ? "★ On wishlist" : "☆ Add to wishlist"}</button>` : ""}
        ${t ? `<a class="p-btn" href="./#t=${encodeURIComponent(t.key)}">Open in ${LOOK ? "library" : "database"} ↗</a>` : ""}
      </div>
      ${onWish && LOOK ? (o.wish.note ? `<p class="p-note">${esc(o.wish.note)}</p>` : "")
        : onWish ? `<textarea class="p-note" data-act="note" placeholder="Notes for next time: filter, hours, framing…">${esc(o.wish.note || "")}</textarea>` : ""}
      ${!o.dist && o.kind !== "home" && !o.anchor && canWish ? `<div class="p-dist"><input type="text" inputmode="decimal" placeholder="Distance in light-years" data-act="dist-in"><button class="p-btn" type="button" data-act="dist">Save</button></div>` : ""}
      ${notes.length ? `<div class="p-small">${notes.join(" ")}</div>` : ""}
    </div>`;
  p.hidden = false;
  renderSky(o);
}

// ---------- the panel's altitude section (the curves come from nightsky.js) ----------
const skyView = { key: null, day: null, site: null, track: null, year: null, eff: 0, read: "", cap: "" };
const tonight = (site) => NS.nightOf(Date.now(), siteTz(site));
const shortDay = (iso) => { const [, m, d] = iso.split("-").map(Number); return `${d} ${MON[m - 1]}`; };
/** "19 → 20 Oct", "31 Oct → 1 Nov" */
const nightSpan = (iso) => {
  const next = NS.addDays(iso, 1);
  return iso.slice(5, 7) === next.slice(5, 7) ? `${+iso.slice(8)} → ${shortDay(next)}` : `${shortDay(iso)} → ${shortDay(next)}`;
};
/** "above 30°", or "above the horizon" for a target that never clears the site's limit */
const aboveWhat = (eff) => (eff > 0 ? `above ${nf0.format(eff)}°` : "above the horizon");
const h1 = (h) => (h >= 9.95 ? nf0.format(h) : nf1.format(h));

function skyTarget(o) {
  if (o.kind === "home") return null;
  const ra = o.target?.ra ?? o.cat?.ra, dec = o.target?.dec ?? o.cat?.dec;
  return ra != null && dec != null ? { ra, dec } : null;
}

/** The nights you shot the target (a crop: its frame's nights). */
function skySessions(o) {
  const key = o.crop ? o.crop.parent : o.target?.key;
  return key ? DATA.sessions.filter((s) => s.target === key) : [];
}

/** "Oct–Jan" for a set of nights, also when they run over the new year. */
function monthSpan(days) {
  const ms = [...new Set(days.map((d) => +d.day.slice(5, 7) - 1))].sort((a, b) => a - b);
  if (!ms.length) return "";
  if (ms.length === 12) return "all year";
  let gap = -1, at = 0;                                  // the span starts after the longest run of missing months
  for (let i = 0; i < ms.length; i++) {
    const g = (i + 1 < ms.length ? ms[i + 1] : ms[0] + 12) - ms[i];
    if (g > gap) { gap = g; at = i; }
  }
  const first = ms[(at + 1) % ms.length], last = ms[at];
  return first === last ? MON[first] : `${MON[first]}–${MON[last]}`;
}

function skyReadout(tr, site, tgt, eff) {
  const lim = site.min_alt, pk = tr.peak, where = tgt.dec < site.lat ? "south" : "north";
  if (tr.culmination < 0) return `Never rises from ${esc(site.name)}: it peaks <b>${nf0.format(-tr.culmination)}° below</b> the horizon.`;
  const good = NS.hours(tr, eff), free = NS.hours(tr, eff, true), moonUp = NS.moonDarkHours(tr);
  const moon = `Moon ${nf0.format(tr.illum * 100)}%${moonUp > 0 && tr.illum >= 0.25 ? `, up ${h1(moonUp)} h of the dark` : ""}`;
  const freeTxt = free < 0.05 ? ", none of them moon-free" : free < good - 0.05 ? `, ${h1(free)} h of them moon-free` : "";
  const first = tr.culmination < lim
    ? `Never above your ${nf0.format(lim)}° limit from ${esc(site.name)}: it peaks at <b>${nf0.format(tr.culmination)}°</b>, due ${where}.`
    : `Peaks <b>${nf0.format(pk.alt)}°</b> at ${NS.hhmm(pk.ms, tr.tz)}, looking ${NS.DIRS[Math.round(pk.az / 45) % 8]}.`;
  if (tr.darkFrom == null) return `${first}<br>No astronomical darkness this night · ${moon}.`;
  if (good === 0) return `${first}<br>Not ${aboveWhat(eff)} while it is dark this night · ${moon}.`;
  return `${first}<br><b>${h1(good)} h</b> dark and ${aboveWhat(eff)}${freeTxt} · ${moon}.`;
}

function renderSky(o) {
  const el = $("#panel .p-sky"), tgt = el && skyTarget(o);
  if (!tgt) return;
  const sessions = skySessions(o);
  if (skyView.key !== o.key) {
    const pref = store.get("skySite"), from = sessions.filter((s) => OBS.sites[s.site]).at(-1)?.site;
    const at = from || (OBS.sites[pref] ? pref : Object.keys(OBS.sites)[0]);
    Object.assign(skyView, { key: o.key, day: tonight(at), site: at });
  }
  const tz = siteTz(skyView.site), today = tonight(skyView.site);
  const site = OBS.sites[skyView.site], lim = site.min_alt;
  const tr = skyView.track = NS.night(tgt, site, skyView.day, tz);
  // a target that never clears the limit (M22 from Bavaria) is planned by the horizon instead
  const eff = skyView.eff = tr.culmination < lim && tr.culmination > 3 ? 0 : lim;
  const yr = skyView.year = NS.year(tgt, site, +skyView.day.slice(0, 4), tz, eff);
  const sess = sessions.find((s) => s.date === skyView.day);
  const subs = sess?.subs ? sess.subs.t.map((t, i) => ({ ms: NS.localMs(sess.date, t, siteTz(sess.site)), use: sess.subs.use[i] })) : [];
  const nightLabel = `${skyView.day === today ? "Tonight · " : ""}${nightSpan(skyView.day)}`;

  let shotLine = "";
  if (sess) {
    const n = (c) => [...(sess.subs?.use || "")].filter((x) => x === c).length;
    const span = subs.length ? ` · ${NS.hhmm(subs[0].ms, siteTz(sess.site))}–${NS.hhmm(subs.at(-1).ms, siteTz(sess.site))}` : "";
    const fromSite = sess.site && sess.site !== skyView.site ? ` · shot from ${esc(OBS.sites[sess.site]?.name || sess.site)}` : "";
    const use = sess.subs?.stack
      ? ` · in ${esc(sess.subs.stack)}: <span class="ps-u">${n("u")} used</span>${n("g") ? ` · <span class="ps-g">${n("g")} graded out</span>` : ""}${n("s") ? ` · <span class="ps-s">${n("s")} skipped</span>` : ""}`
      : subs.length ? " · not in a StackingWizard stack" : "";
    shotLine = `<div class="ps-shot">Your night: ${subs.length ? `${nf0.format(subs.length)} subs` : `${nf0.format(sess.frames)} frames`}${span}${use}${fromSite}</div>`;
  }
  const nights = [...new Set(sessions.map((s) => s.date))];
  const chips = nights.length ? `<div class="ps-nights"><span class="ps-k">Your nights</span>${nights.slice(-10).map((d) =>
    `<button type="button" class="ps-chip${d === skyView.day ? " on" : ""}" data-act="sky-night" data-day="${d}">${shortDay(d)}${d.slice(0, 4) !== today.slice(0, 4) ? ` ${d.slice(2, 4)}` : ""}</button>`).join("")}</div>` : "";

  skyView.read = skyReadout(tr, site, tgt, eff);
  skyView.cap = yr.best
    ? `Best night <b>${shortDay(yr.best.day)}</b> · ${h1(yr.best.free)} h moon-free ${aboveWhat(eff)} · season ${monthSpan(yr.season)}`
    : tr.culmination < 0 ? `Never rises from ${esc(site.name)}.` : `Never dark and ${aboveWhat(eff)} from ${esc(site.name)} in ${yr.year}.`;
  el.innerHTML = `
    <div class="ps-head"><span class="ps-k">Altitude</span><span class="ps-sp"></span>
      ${skyView.day !== today ? `<button type="button" class="ps-chip" data-act="sky-today">Tonight</button>` : ""}
      ${yr.best && yr.best.day !== skyView.day ? `<button type="button" class="ps-chip" data-act="sky-best">Best night</button>` : ""}
    </div>
    <div class="ps-nav">
      <button type="button" class="ps-step" data-act="sky-prev" aria-label="Previous night">‹</button>
      <label class="ps-date"><span>${nightLabel}</span><input type="date" data-act="sky-date" value="${skyView.day}" aria-label="Night of"></label>
      <button type="button" class="ps-step" data-act="sky-next" aria-label="Next night">›</button>
      <span class="ps-sp"></span>
      <select data-act="sky-site" aria-label="Observing site">${Object.entries(OBS.sites).map(([k, v]) =>
        `<option value="${esc(k)}"${k === skyView.site ? " selected" : ""}>${esc(v.name)}</option>`).join("")}</select>
    </div>
    ${NS.nightSvg(tr, { minAlt: lim, goodAlt: eff, subs, now: skyView.day === today ? Date.now() : null })}
    <div class="ps-read">${skyView.read}</div>
    ${shotLine}${chips}
    <div class="ps-k ps-yk">${yr.year} · dark hours ${aboveWhat(eff)}, night by night</div>
    ${NS.yearSvg(yr, { selected: skyView.day, today, shot: new Set(nights) })}
    <div class="ps-cap">${skyView.cap}</div>`;
}

function skyGo(o, day, site) {
  skyView.day = day;
  if (site && OBS.sites[site]) skyView.site = site;
  renderSky(o);
}

// hovering the night chart reads out that moment; hovering the year strip, that night
$("#panel").addEventListener("mousemove", (e) => {
  const tr = skyView.track, svg = e.target.closest?.(".ns-night, .ns-year");
  if (!svg || !selected) return;
  const r = svg.getBoundingClientRect(), fx = (e.clientX - r.left) / r.width;
  if (svg.classList.contains("ns-night")) {
    const x = tr && NS.sampleAt(tr, fx), line = svg.querySelector(".ns-hover"), read = $("#panel .ps-read");
    if (!x) { line.setAttribute("visibility", "hidden"); read.innerHTML = skyView.read; return; }
    line.setAttribute("x1", x.x); line.setAttribute("x2", x.x); line.setAttribute("visibility", "visible");
    const sky = x.sun > -0.833 ? "daylight" : x.sun > -6 ? "civil twilight" : x.sun > -12 ? "nautical twilight" : x.sun > NS.DARK ? "astronomical twilight" : "dark";
    read.innerHTML = `<b>${NS.hhmm(x.ms, tr.tz)}</b> · ${x.alt >= 0 ? `${nf0.format(x.alt)}° up` : `${nf0.format(-x.alt)}° below the horizon`}, `
      + `looking ${NS.DIRS[Math.round(x.az / 45) % 8]} (${nf0.format(x.az)}°)<br>${sky} · Moon ${x.moon > 0 ? `${nf0.format(x.moon)}° up` : "down"}`;
  } else if (skyView.year) {
    const d = NS.dayAt(skyView.year, fx);
    $("#panel .ps-cap").innerHTML = `<b>${shortDay(d.day)}</b> · ${d.usable ? `${h1(d.usable)} h dark ${aboveWhat(skyView.eff)}, ${h1(d.free)} h moon-free` : `never dark and ${aboveWhat(skyView.eff)}`}`;
  }
});
$("#panel").addEventListener("mouseout", (e) => {
  const svg = e.target.closest?.(".ns-night, .ns-year");
  if (!svg || svg.contains(e.relatedTarget)) return;
  if (svg.classList.contains("ns-night")) { svg.querySelector(".ns-hover")?.setAttribute("visibility", "hidden"); $("#panel .ps-read").innerHTML = skyView.read; }
  else $("#panel .ps-cap").innerHTML = skyView.cap;
});

/** The target's pictures in the viewer (lightbox.js, as on the database page), starting on the one the panel shows. */
function openPhotos(o) {
  const t = o.target;
  const kind = (v) => ({ final: "Processed", crop: "Crop", stack: `Onboard stack · ${nf0.format(v.frames || 0)} frames` }[v.kind] || "Photo");
  const items = (t.versions || []).filter((v) => v.large).map((v) => ({
    src: v.large, full: v.full, alt: `${o.name}, ${kind(v)}`,
    caption: `<b>${esc(o.name)}</b> · ${esc(kind(v))}${v.date ? ` · ${fmtDay(v.date)}` : ""}<br>${esc(v.kind === "crop" ? v.detail : v.file)}`,
  }));
  let i = items.findIndex((it) => it.src === t.hero.large);
  if (i < 0) { items.unshift({ src: t.hero.large, alt: o.name, caption: `<b>${esc(o.name)}</b>` }); i = 0; }
  Lightbox.open(items, i);
}

$("#panel").addEventListener("click", async (e) => {
  const act = e.target.closest("[data-act]")?.dataset.act;
  const o = selected;
  if (!act || !o) return;
  if (act === "close") select(null);
  else if (act === "sky-prev" || act === "sky-next") skyGo(o, NS.addDays(skyView.day, act === "sky-prev" ? -1 : 1));
  else if (act === "sky-today") skyGo(o, tonight(skyView.site));
  else if (act === "sky-best" && skyView.year?.best) skyGo(o, skyView.year.best.day);
  else if (act === "sky-night") {
    const day = e.target.closest("[data-day]").dataset.day;
    skyGo(o, day, skySessions(o).find((s) => s.date === day)?.site);
  }
  else if (act === "photo") { e.preventDefault(); openPhotos(o); }
  else if (act === "frame") {
    const fig = $("#panel .p-frame"), btn = e.target.closest("[data-act]");
    fig.hidden = !fig.hidden;
    btn.textContent = fig.hidden ? "Full frame" : "Crop";
    btn.setAttribute("aria-pressed", String(!fig.hidden));
  }
  else if (act === "go") { V.t > 0.5 || V.trueScale ? flyTo(o) : lookAt(o); }
  else if (act === "wish") await toggleWish(o);
  else if (act === "dist") {
    const v = parseFloat(String($("#panel [data-act=dist-in]").value).replace(/[, ]/g, ""));
    if (!(v > 0)) { toast("Enter the distance in light-years, e.g. 2400"); return; }
    if (o.kind === "lookup") { o.cat.distance_ly = v; o.dist = v; renderPanel(o); buildLadder(); markDirty(); return; }
    await api("api/catalog", { object: { id: o.cat.id, distance_ly: v } });
    await reloadUniverse(o.key);
  }
});
$("#panel").addEventListener("click", (e) => {             // the year strip: that night on the chart
  const svg = e.target.closest?.(".ns-year");
  if (!svg || !selected || !skyView.year) return;
  const r = svg.getBoundingClientRect();
  skyGo(selected, NS.dayAt(skyView.year, (e.clientX - r.left) / r.width).day);
});
$("#panel").addEventListener("change", async (e) => {
  const act = e.target.dataset.act;
  if (act === "sky-site") { store.set("skySite", e.target.value); skyGo(selected, skyView.day, e.target.value); return; }
  if (act === "sky-date") { if (/^\d{4}-\d\d-\d\d$/.test(e.target.value)) skyGo(selected, e.target.value); return; }
  if (act !== "note" || !selected?.wish) return;
  await api("api/wishlist", { id: selected.cat.id, on: true, note: e.target.value });
  selected.wish.note = e.target.value;
  toast("Note saved to config/wishlist.yaml");
});

async function api(url, body) {
  const r = await fetch(url, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
  const j = await r.json().catch(() => ({ ok: false, error: `HTTP ${r.status}` }));
  if (!j.ok) { toast(`Could not save: ${j.error || r.status}`); throw new Error(j.error); }
  return j;
}

async function toggleWish(o) {
  if (o.kind === "lookup") {
    const raw = o.raw;
    if (o.dist && !raw.distance_ly) raw.distance_ly = Math.round(o.dist);
    const j = await api("api/catalog", { object: raw });
    await api("api/wishlist", { id: j.object.id, on: true });
    lookupObj = null;
    await reloadUniverse("c:" + j.object.id);
    toast(`${j.object.name} added to data/objects.json and your wishlist`);
    return;
  }
  const on = !o.wish;
  await api("api/wishlist", { id: o.cat.id, on });
  await reloadUniverse(o.key);
  toast(on ? `${o.name} is on your wishlist` : `${o.name} removed from your wishlist`);
}

async function reloadUniverse(selectKey) {
  const u = await (await fetch("api/universe", { cache: "no-store" })).json();
  CAT = u.objects; WISH = u.wishlist; OBS = u.observing || OBS;
  buildObjects();
  const o = byKey.get(selectKey) || (selectKey?.startsWith("c:") ? objs.find((x) => x.cat && "c:" + x.cat.id === selectKey) : null);
  select(o || null);
}

let toastTimer = 0;
// the exported images open in the viewer, one after the other
$("#toast").addEventListener("click", (e) => {
  const a = e.target.closest("[data-shot]");
  if (!a) return;
  e.preventDefault();
  const links = [...$("#toast").querySelectorAll("[data-shot]")];
  Lightbox.open(links.map((l) => ({ src: l.getAttribute("href"), caption: `<b>${esc(l.dataset.name)}</b><br>output/universe/` })), links.indexOf(a));
});

function toast(html, ms = 3200) {
  const t = $("#toast");
  t.innerHTML = html;
  t.hidden = false;
  clearTimeout(toastTimer);
  if (ms) toastTimer = setTimeout(() => { t.hidden = true; }, ms);
}

// ---------- search ----------
const qIn = $("#q"), qRes = $("#qResults");
let qItems = [], qHi = 0;
function closeResults() { qRes.hidden = true; qIn.setAttribute("aria-expanded", "false"); }
function search(q) {
  const n = norm(q);
  if (!n) { closeResults(); return; }
  const rank = { imaged: 0, home: 0, wish: 1, lookup: 1, solved: 1.5, catalog: 2 };
  const hits = objs.filter((o) => [o.id, o.name, ...(o.cat?.aliases || o.target?.aliases || [])].some((s) => norm(s).includes(n)))
    .sort((a, b) => rank[a.kind] - rank[b.kind] || (norm(a.id) === n ? -1 : 0) || a.name.localeCompare(b.name)).slice(0, 8);
  qItems = [...hits.map((o) => ({ o })), ...(LOOK ? [] : [{ online: q.trim() }])];
  qHi = 0;
  qRes.innerHTML = qItems.map((it, i) => it.o
    ? `<button type="button" class="q-item${i === qHi ? " hl" : ""}" data-i="${i}" style="--c:${it.o.color}">
        <span class="dot${it.o.kind === "wish" ? " wish" : it.o.kind === "catalog" ? " cat" : ""}"></span>
        <span class="q-name">${esc(it.o.name)}<span class="q-sub">${esc(it.o.id)}${it.o.kind === "solved" ? " · plate-solved, hidden" : it.o.crop ? ` · from ${esc(it.o.crop.parent_name)}` : it.o.kind === "imaged" ? " · imaged" : it.o.kind === "wish" ? " · wishlist" : ""}</span></span>
        <span class="q-dist">${fmtDist(it.o.dist)}</span></button>`
    : `<button type="button" class="q-item online${i === qHi ? " hl" : ""}" data-i="${i}">
        <span></span><span class="q-name">Look up “${esc(it.online)}” online<span class="q-sub">SIMBAD · position and distance</span></span><span></span></button>`).join("")
    || `<div class="q-item"><span></span><span class="q-name">No target by that name<span class="q-sub">only your targets and the catalog here</span></span><span></span></div>`;
  qRes.hidden = false;
  qIn.setAttribute("aria-expanded", "true");
}
async function pick(i) {
  const it = qItems[i];
  if (!it) return;
  closeResults();
  qIn.blur();
  if (it.o) { select(it.o); V.t > 0.5 || V.trueScale ? flyTo(it.o) : lookAt(it.o); return; }
  toast(`Looking up “${esc(it.online)}”…`, 0);
  try {
    const j = await api(`api/lookup?q=${encodeURIComponent(it.online)}`);
    if (!j.object) { toast(`SIMBAD doesn't know “${esc(it.online)}”`); return; }
    const raw = j.object;
    const known = objs.find((o) => norm(o.id) === norm(raw.id) || (o.cat?.aliases || []).some((a) => norm(a) === norm(raw.id)));
    if (known) { toast(`${esc(known.name)} is already here`); select(known); V.t > 0.5 ? flyTo(known) : lookAt(known); return; }
    const [l, b] = eqToGal(raw.ra_deg, raw.dec_deg);
    lookupObj = {
      key: "lookup:" + raw.id, kind: "lookup", id: raw.id, name: raw.common_name || raw.id, type: raw.type,
      category: categoryOf(raw.type), constellation: raw.constellation, dir: dirLB(l, b), l, b, dist: raw.distance_ly,
      cat: { ...raw, id: raw.id, size: raw.size_arcmin, aliases: raw.aliases, source: raw.source }, raw,
    };
    buildObjects();
    const o = byKey.get(lookupObj.key);
    toast(`Found ${esc(o.name)}${o.dist ? ` · ${fmtDist(o.dist)}` : " · no distance on record"}`);
    select(o);
    V.t > 0.5 || V.trueScale ? flyTo(o) : lookAt(o);
  } catch (err) {
    toast(`Lookup failed: ${esc(err.message)}`);
  }
}
qIn.addEventListener("input", () => search(qIn.value));
qIn.addEventListener("focus", () => qIn.value && search(qIn.value));
qIn.addEventListener("keydown", (e) => {
  if (qRes.hidden) return;
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    qHi = (qHi + (e.key === "ArrowDown" ? 1 : -1) + qItems.length) % qItems.length;
    qRes.querySelectorAll(".q-item").forEach((b, i) => b.classList.toggle("hl", i === qHi));
  } else if (e.key === "Enter") { e.preventDefault(); pick(qHi); }
});
qRes.addEventListener("click", (e) => { const b = e.target.closest("[data-i]"); if (b) pick(+b.dataset.i); });

// ---------- replay ----------
function startReplay() {
  const order = objs.filter((o) => (o.kind === "imaged" || o.kind === "home") && o.agg)
    .sort((a, b) => (a.agg.firstStart < b.agg.firstStart ? -1 : a.agg.firstStart > b.agg.firstStart ? 1 : !!a.crop - !!b.crop));
  if (!order.length) return;
  select(null);
  hzStop();
  replay = { order, i: -1, next: performance.now() + 700, shown: new Set(), hours: 0, camera: true };
  $("#playBtn").classList.add("on");
  $("#playBtn").setAttribute("aria-label", "Stop the replay");
  markDirty();
}
function stopReplay() {
  replay = null;
  $("#replayCaption").hidden = true;
  $("#playBtn").classList.remove("on");
  $("#playBtn").setAttribute("aria-label", "Replay your journey");
  markDirty();
}
function stopReplayCamera() { if (replay) replay.camera = false; }
function stepReplay(now) {
  if (now < replay.next) return;
  replay.i++;
  if (replay.i >= replay.order.length) {
    const total = replay.order.reduce((n, o) => n + (o.crop ? 0 : o.agg.seconds), 0);
    const nights = new Set(replay.order.flatMap((o) => [...o.agg.nights])).size;
    $("#replayCaption").innerHTML = `<div class="rc-date">So far</div><div class="rc-name">${replay.order.length} targets</div>
      <div class="rc-sub">${hrs(total)} h · ${nights} nights</div>`;
    const done = replay;
    setTimeout(() => { if (replay === done) stopReplay(); }, 3200);
    replay.next = Infinity;
    return;
  }
  const o = replay.order[replay.i];
  replay.shown.add(o.key);
  if (!o.crop) replay.hours += o.agg.seconds;
  o.revealAt = now;
  o.el?.classList.remove("pop"); void o.el?.offsetWidth; o.el?.classList.add("pop");
  const n = replay.order.length;
  $("#replayCaption").innerHTML = `<div class="rc-date">${fmtDay(o.agg.first)}</div><div class="rc-name">${esc(o.name)}</div>
    <div class="rc-sub">${esc(o.category)}${o.dist ? ` · ${fmtDist(o.dist)}` : ""} · ${o.crop ? `in the ${esc(o.crop.parent_name)} frame`
      : `${o.agg.seconds ? `${hrs(o.agg.seconds)} h over ` : "photos on "}${o.agg.nights.size} night${o.agg.nights.size === 1 ? "" : "s"}`}</div>
    <div class="rc-bar"><i style="width:${(((replay.i + 1) / n) * 100).toFixed(1)}%"></i></div>`;
  $("#replayCaption").hidden = false;
  if (replay.camera && o.kind !== "home") {
    if (V.trueScale || V.t > 0.5) {
      const p = truePos(o, new THREE.Vector3());
      const need = zForHalfWidth(p.distanceTo(focusPoint) * 1.25);
      if (!focusObj && need > goal.z) goal.z = clamp(need, Z_TRUE, Z_MAX);
    } else lookAt(o);
  }
  replay.next = now + 1900;
}
$("#playBtn").addEventListener("click", () => (replay ? stopReplay() : startReplay()));

// ---------- export ----------
function stateHash() {
  const p = new URLSearchParams({
    z: goal.z.toFixed(3), yaw: goal.yaw.toFixed(4), pitch: goal.pitch.toFixed(4),
    focus: focusObj?.key || (trueLock ? "@true" : ""), sel: selected?.key || "",
    layers: LAYERS.map(([k]) => (layers[k] ? 1 : 0)).join(""),
  });
  return p.toString();
}
$("#exportBtn").addEventListener("click", async () => {
  const btn = $("#exportBtn");
  if (btn.classList.contains("busy")) return;
  btn.classList.add("busy");
  toast("Rendering 1080 × 1350 and a 2× version…", 0);
  try {
    const j = await api("api/export", { state: stateHash() });
    toast(`Saved ${j.files.map((f) => `<a href="${esc(f.url)}" data-shot data-name="${esc(f.name)}">${esc(f.name)}</a>`).join(" and ")} in output/universe/`, 9000);
  } catch (err) {
    toast(`Export failed: ${esc(err.message)}`, 9000);
  } finally {
    btn.classList.remove("busy");
  }
});

function applyState(hash) {
  const p = new URLSearchParams(hash);
  if (p.has("yaw")) view.yaw = goal.yaw = +p.get("yaw");
  if (p.has("pitch")) view.pitch = goal.pitch = +p.get("pitch");
  const f = p.get("focus");
  if (f === "@sun") focusObj = SUN_FOCUS;
  else if (f === "@true") trueLock = true;
  else if (f) focusObj = byKey.get(f) || null;
  if (p.has("z")) view.z = goal.z = clamp(+p.get("z"), focusObj ? Z_FOCUS_MIN : Z_MIN, Z_MAX);
  if (p.has("layers")) LAYERS.forEach(([k], i) => { layers[k] = (p.get("layers")[i] ?? (LAYERS_OFF.has(k) ? "0" : "1")) !== "0"; });
  const vz = viewFromZ(view.z, !!(focusObj || trueLock));
  focusObj ? truePos(focusObj, focusPoint) : autoFocus(vz.D, focusPoint);
  if (p.get("sel")) selected = byKey.get(p.get("sel")) || null;
}

/** The card of one target: standing at the Sun inside the sky, looking at it among the constellations. */
const SKY_CARD_Z = -0.2;           // a field of view of about 50°: a constellation and its neighbours
function aimCard() {
  const o = byKey.get(ONLY);
  if (!o?.dir) return;
  view.z = goal.z = SKY_CARD_Z;
  view.yaw = goal.yaw = Math.atan2(-o.dir.z, -o.dir.x);
  view.pitch = goal.pitch = clamp(Math.asin(clamp(-o.dir.y, -1, 1)), -1.45, 1.45);
  Object.assign(layers, { photos: true, arrows: false, wishlist: false, catalog: false, solved: true, labels: true,
    milkyway: true, constellations: true, grid: false });
  $("#exportHead").innerHTML = `<div class="eh-eyebrow">${esc(QS.get("eyebrow") || o.id)}</div>
    <div class="eh-title">${esc(QS.get("title") || o.name).replace(/\*(.+?)\*/g, "<em>$1</em>")}</div>
    <div class="eh-sub">${esc(QS.get("sub") || "")}</div>`;
  $("#exportHead").hidden = false;
}

function renderExportHead() {
  if (ONLY) { aimCard(); return; }
  const imaged = objs.filter((o) => o.kind === "imaged" && o.dist);
  const all = objs.filter((o) => (o.kind === "imaged" || o.kind === "home") && o.agg);
  const near = Math.min(...imaged.map((o) => o.dist)), far = Math.max(...imaged.map((o) => o.dist));
  const secs = all.reduce((n, o) => n + (o.crop ? 0 : o.agg.seconds), 0);
  const nights = new Set(DATA.sessions.map((s) => s.date)).size;
  $("#exportHead").innerHTML = `<div class="eh-eyebrow">My universe · ${esc(DATA.meta.eyebrow || "PhotonLog")}</div>
    <div class="eh-title">${all.length} targets, from <em>${fmtDistWords(near)}</em><br>to <em>${fmtDistWords(far)}</em> away</div>
    <div class="eh-sub">${hrs(secs)} h · ${nights} nights · ${esc(DATA.meta.subtitle || "")}</div>`;
  $("#exportHead").hidden = false;
}

// ---------- start ----------
async function main() {
  let u, sky, cosmicLoad;
  try {
    const [d, uu, s] = await Promise.all([
      fetch(`data.json?ts=${Date.now()}`, { cache: "no-store" }).then((r) => { if (!r.ok) throw new Error(`data.json: HTTP ${r.status}`); return r.json(); }),
      fetch("api/universe", { cache: "no-store" }).then((r) => { if (!r.ok) throw new Error(`api/universe: HTTP ${r.status}`); return r.json(); }),
      fetch("vendor/sky.json").then((r) => { if (!r.ok) throw new Error("vendor/sky.json is missing"); return r.json(); }),
    ]);
    DATA = d; u = uu; sky = s;
    // optional: the cosmic web is left out when the file isn't there
    cosmicLoad = fetch("vendor/cosmicweb.json").then((r) => (r.ok ? r.json() : null)).catch(() => null)
      .then((cw) => { if (cw?.l?.length) { makeCosmicWeb(cw); markDirty(); } });
  } catch (err) {
    fail(`Could not load the data (${esc(err.message)}).<br>Start the page with <code>python -m photonlog</code>.`);
    return;
  }
  CAT = u.objects; WISH = u.wishlist; SKY = sky; OBS = u.observing || OBS;
  makeStars(sky.stars);
  makeGlobe(sky);
  makeDisc();
  makeSlab();
  if (!EXPORT) makeMinimap();
  makeRings();
  makePole();
  buildObjects();
  makeFx(sky);
  makeHorizon();
  renderHzBar();
  renderLayers();
  resize();

  if (EXPORT) {
    document.body.classList.add("export");
    if (ONLY) document.body.classList.add("card");
    applyState(location.hash.slice(1));
    renderExportHead();
    measureSafe();
    for (let i = 0; i < 4; i++) { updateScene(performance.now()); updateOverlay(performance.now()); }
    await Promise.all([cosmicLoad, document.fonts?.ready, ...[...overlay.querySelectorAll("img")].map((im) => im.decode().catch(() => null))]);
    await new Promise((r) => setTimeout(r, 400));          // the Milky Way texture
    measureSafe();
    buildLadder();
    for (let i = 0; i < 3; i++) { updateScene(performance.now()); updateOverlay(performance.now()); }
    updateScene(performance.now()); updateOverlay(performance.now()); updateLadderCursor(); updateModeText();
    $("#exportCredit").hidden = !cosmic?.visible;            // the survey's credit goes on any image that shows it
    renderer.render(scene, camera);
    requestAnimationFrame(() => { renderer.render(scene, camera); window.__universeReady = true; });
    return;
  }

  const saved = store.get("view");
  if (location.hash.length > 1) { applyState(location.hash.slice(1)); if (selected) renderPanel(selected); }
  else if (saved && Number.isFinite(saved.z)) {
    view.yaw = goal.yaw = saved.yaw; view.pitch = goal.pitch = saved.pitch;
    view.z = goal.z = clamp(saved.z, Z_MIN, Z_MAX);
    if (view.z > 1.5) { view.z = 1.2; }                      // arrive by unfolding again
  } else {
    view.z = -0.35; goal.z = 1;                              // first visit: start at the Sun, step outside
    view.pitch = 0.05;
  }
  autoFocus(viewFromZ(view.z, false).D, focusPoint);
  document.fonts?.ready.then(() => { measureSafe(); buildLadder(); markDirty(); });
  window.__universeReady = true;
  window.__uv = { view, goal, goStop, state: stateHash, fly: (k) => flyTo(byKey.get(k)), select: (k) => select(byKey.get(k) || null), objs: () => objs };
  requestAnimationFrame(step);
}
main();
