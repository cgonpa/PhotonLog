// The 3-D view of a solved photo (Plate solving's "Look in 3D"): the photo's own stars, each at its own distance
// from Gaia, in a scene you turn by hand, the photo less those stars behind them at the target's
// (photonlog/library/stars3d.py makes it). From the front it is your photo exactly; turning shows the depth, and
// "Back to the photo" flies back to the front.
//
// The geometry: the camera at the origin looking down −z, the photo 1 unit wide at depth 1 (the target), a star at
// depth u where its pixel is, so from the origin it sits on its own pixel. Its sprite is drawn the size it has in the
// photo at that depth, growing slower than true as you come close (to the SIZE_POWER, as the fly-in video does) so a
// point stays a point, never smaller on the screen than in the photo, and its light added over the photo behind (the photo is the starless copy plus the stars'
// light, so adding them back from the front gives the photo exactly).

const THREE = await import("./vendor/three.module.min.js").catch(() => null);

const SIZE_POWER = 0.6, GAIN_CAP = 6.0, FADE_FROM = 14.0, FADE_TO = 40.0;   // as video/fly.py
const BACK_MS = 900;                     // "Back to the photo"
const R_MIN = 0.04, R_MAX = 15;          // how close and how far the camera may go, × the distance from the front to the middle
const SCALE_MS = 1400;                   // "Galaxies to scale": the stars and galaxies sliding to their places
const HOLES = 16;                        // at most this many galaxies cut out of the photo to set at their own distances
const RING = 16;                         // points on the ring round a hole that make up the photo inside it

let open = null;                         // the view showing, to close

/** Show the 3-D view over everything: `getUrl()` gives its scene folder (a promise of a url ending in /; the first
 *  time the server cuts the stars out meanwhile), `title` names it. `pick`, when the colour row has a choice on:
 *  {keep: a Set of indexes into the star distances' list, label} — only those stars, as on the photo. */
export async function show(getUrl, title, pick = null) {
  close();
  const root = document.createElement("div");
  root.className = "s3d";
  root.innerHTML = `<div class="s3d-bar">
      <div class="s3d-title"><span class="sv-faint-title">3D · Gaia</span><b>${esc(title)}</b></div>
      ${pick ? `<span class="s3d-pick">${esc(pick.label)}</span>` : ""}
      <span class="s3d-hint">Drag to turn · scroll or pinch to come closer · double-click for the photo</span>
      <span class="s3d-btns"><button type="button" class="ghost-btn" data-s3d="front" disabled>Back to the photo</button>
      <button type="button" class="sv-x s3d-x" data-s3d="close" aria-label="Close the 3D view" title="Close (Esc)">×</button></span></div>
    <div class="s3d-stage"><p class="s3d-msg">Cutting the stars out of the photo…</p></div>
    <p class="s3d-note"></p>`;
  document.body.appendChild(root);
  const view = { root, dead: false, cleanup: [] };
  open = view;
  const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } };
  document.addEventListener("keydown", onKey, true);
  view.cleanup.push(() => document.removeEventListener("keydown", onKey, true));
  root.addEventListener("click", (e) => {
    const a = e.target.closest("[data-s3d]")?.dataset.s3d;
    if (a === "close") close();
    else if (a === "front") view.front?.();
  });
  const msg = (t) => { const p = root.querySelector(".s3d-msg"); if (p) p.textContent = t; };
  if (!THREE) { msg("The 3-D engine isn't there yet: start PhotonLog once while online, it downloads three.js."); return; }
  try {
    const url = await getUrl();
    if (view.dead) return;
    const scene = await fetch(`${url}scene.json`).then((r) => { if (!r.ok) throw new Error(`scene.json: ${r.status}`); return r.json(); });
    const [atlas, back] = await Promise.all([texture(`${url}atlas.png`, false), texture(`${url}back.jpg`, true)]);
    if (view.dead) { atlas.dispose(); back.dispose(); return; }
    build(view, scene, atlas, back, pick);
  } catch (err) {
    msg(`Couldn't open the 3D view: ${err.message}`);
  }
}

export function close() {
  if (!open) return;
  open.dead = true;
  open.cleanup.forEach((f) => f());
  open.root.remove();
  open = null;
}

/** A texture as it is; `mips` for the photo (seen small from far off), not for the atlas, whose sprites would bleed
 *  into their neighbours at the smaller levels. */
function texture(src, mips) {
  return new Promise((resolve, reject) => new THREE.TextureLoader().load(src, (t) => {
    t.flipY = false;                      // row 0 at the top, as the atlas's coordinates count
    t.colorSpace = THREE.NoColorSpace;    // the photo's own values, added as they are
    t.generateMipmaps = mips;
    t.minFilter = mips ? THREE.LinearMipmapLinearFilter : THREE.LinearFilter;
    resolve(t);
  }, undefined, () => reject(new Error(`${src.split("/").pop()} didn't load`))));
}

function build(view, sc, atlas, back, pick) {
  const stage = view.root.querySelector(".s3d-stage");
  stage.innerHTML = "";
  const W = sc.width, H = sc.height, n = sc.stars.length;
  const renderer = new THREE.WebGLRenderer({ antialias: true });
  renderer.outputColorSpace = THREE.LinearSRGBColorSpace;      // no conversion: the photo's values on the screen
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  stage.appendChild(renderer.domElement);
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x000000);

  // the other galaxies of the photo, with their distances (library/stars3d.py): each cut out of the photo behind as a
  // soft disc and drawn on its own, at depth 1 like the photo (so from the front nothing changes) until "Galaxies to
  // scale" sends it to its own distance. holes: their discs on the photo, in photo widths (x, y down, r).
  const D = sc.distance_ly || 0;
  const gals = D ? (sc.galaxies || []).slice(0, HOLES) : [];
  const holes = Array.from({ length: HOLES }, (_, i) => (gals[i] ? new THREE.Vector3(gals[i][2] / W, gals[i][3] / W, gals[i][4] / W) : new THREE.Vector3()));
  // the target, when it is a galaxy: to scale the photo is cut down to its disc as the others are (soft edge, the
  // grid and edge with it), so it floats at its distance without the grey sheet round it. cut: 0 the whole photo … 1
  const mg = gals.length && sc.main_galaxy ? sc.main_galaxy : null;
  const mainDisc = mg ? new THREE.Vector3(mg[0] / W, mg[1] / W, mg[2] / W) : new THREE.Vector3();

  // the photo less its stars, 1 wide at depth 1. As the view turns (turn: 0 from the front … 1) its sky is taken off,
  // so the nebula or galaxy floats there instead of a grey sheet, and a light grid says where the photo is; "Photo"
  // off (show 0) leaves only the grid. From the front it is the photo exactly.
  const backMat = new THREE.ShaderMaterial({
    uniforms: { map: { value: back }, sky: { value: new THREE.Vector3(...(sc.sky || [0, 0, 0])) }, turn: { value: 0 },
      show: { value: 1 }, aspect: { value: H / W }, holes: { value: holes }, nHoles: { value: gals.length },
      mainDisc: { value: mainDisc }, cut: { value: 0 }, fill: { value: 0 } },
    depthTest: false, depthWrite: false, side: THREE.DoubleSide, transparent: true, blending: THREE.AdditiveBlending,
    vertexShader: `varying vec2 vUv; void main() { vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
    fragmentShader: `uniform sampler2D map; uniform vec3 sky; uniform float turn, show, aspect; varying vec2 vUv;
      uniform vec3 holes[${HOLES}]; uniform int nHoles; uniform vec3 mainDisc; uniform float cut, fill;
      // the photo where a galaxy was cut out, made up from a ring just outside its hole: each point on the ring
      // weighted by how near it is, so the sky (or the target's glow) runs smoothly across
      vec3 patchOf(vec2 q, vec3 h) {
        vec3 sum = vec3(0.0); float wsum = 0.0;
        for (int k = 0; k < ${RING}; k++) {
          float a = 6.2831853 * (float(k) + 0.5) / ${RING}.0;
          vec2 r = h.xy + vec2(cos(a), sin(a)) * h.z * 1.35;
          float d = distance(q, r), w = 1.0 / (d * d + h.z * h.z * 0.01);
          sum += texture2D(map, vec2(r.x, 1.0 - r.y / aspect)).rgb * w;
          wsum += w;
        }
        return sum / wsum;
      }
      void main() {
        vec3 c = texture2D(map, vec2(vUv.x, 1.0 - vUv.y)).rgb;
        vec2 q = vec2(vUv.x, (1.0 - vUv.y) * aspect);                 // photo px over its width, down from the top
        for (int i = 0; i < ${HOLES}; i++) {                          // the other galaxies: drawn on their own
          if (i >= nHoles) break;
          float m = smoothstep(holes[i].z, holes[i].z * ${1.25}, distance(q, holes[i].xy));
          // from the front the hole stays empty (the galaxy drawn on its own fills it exactly); as it leaves for
          // its own distance (fill 0 … 1) the made-up patch takes its place, so no black disc is left behind
          if (m < 1.0) c = c * m + (fill > 0.0 ? patchOf(q, holes[i]) * (1.0 - m) * fill : vec3(0.0));
        }
        c = max(c - sky * turn, 0.0) * show;
        float keep = mix(1.0, 1.0 - smoothstep(mainDisc.z, mainDisc.z * 1.25, distance(q, mainDisc.xy)), cut);
        c *= keep;
        vec2 p = vec2(vUv.x, vUv.y * aspect) * 6.0;                    // square cells, six across
        vec2 g = abs(fract(p - 0.5) - 0.5) / fwidth(p);
        vec2 e = min(vUv, 1.0 - vUv) / fwidth(vUv);                    // its edge
        float grid = 1.0 - min(min(g.x, g.y), 1.0), edge = 1.0 - min(min(e.x, e.y), 1.0);
        gl_FragColor = vec4(c + vec3(0.55, 0.6, 0.65) * turn * max(grid * 0.12, edge * 0.35) * (1.0 - cut), 1.0);
      }`,
  });
  const plane = new THREE.Mesh(new THREE.PlaneGeometry(1, H / W), backMat);
  plane.position.z = -1;
  plane.renderOrder = 0;
  scene.add(plane);

  // the stars: one quad each, drawn from the atlas, facing the camera
  const geo = new THREE.InstancedBufferGeometry();
  geo.setAttribute("position", new THREE.Float32BufferAttribute([0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0], 3));
  geo.setIndex([0, 1, 2, 0, 2, 3]);
  const dir = new Float32Array(n * 2), dep = new Float32Array(n * 2), rect = new Float32Array(n * 4), cen = new Float32Array(n * 2), on = new Float32Array(n);
  let shown = 0;
  sc.stars.forEach(([x, y, u, ax, ay, w, h, cx, cy, ly, di], i) => {
    on[i] = !pick || pick.keep.has(di) ? 1 : 0;       // a star the list doesn't know is in no colour
    shown += on[i];
    dir.set([(x - W / 2) / W, -(y - H / 2) / W], i * 2);   // where it is at depth 1, the photo's middle at 0
    dep.set([u, D ? ly / D : u], i * 2);
    rect.set([ax, ay, w, h], i * 4);
    cen.set([cx, cy], i * 2);
  });
  geo.setAttribute("aDir", new THREE.InstancedBufferAttribute(dir, 2));
  geo.setAttribute("aDep", new THREE.InstancedBufferAttribute(dep, 2));
  geo.setAttribute("aRect", new THREE.InstancedBufferAttribute(rect, 4));
  geo.setAttribute("aCen", new THREE.InstancedBufferAttribute(cen, 2));
  geo.setAttribute("aOn", new THREE.InstancedBufferAttribute(on, 1));
  geo.instanceCount = n;
  const starMat = new THREE.ShaderMaterial({
    uniforms: { map: { value: atlas }, atlasSize: { value: new THREE.Vector2(sc.atlas[0], sc.atlas[1]) }, photoW: { value: W }, uS: { value: 0 } },
    depthTest: false, depthWrite: false, transparent: true, blending: THREE.AdditiveBlending,
    side: THREE.DoubleSide,               // the quad is flipped upside down (rows run down), so it faces away
    vertexShader: `
      attribute vec2 aDir; attribute vec2 aDep; attribute vec4 aRect; attribute vec2 aCen; attribute float aOn;
      uniform vec2 atlasSize; uniform float photoW, uS;
      varying vec2 vUv; varying float vGain;
      void main() {
        float u = exp(mix(log(aDep.x), log(aDep.y), uS));   // its depth: as on the photo's scale, or to scale (uS 1)
        vec4 mv = modelViewMatrix * vec4(aDir * u, -u, 1.0);
        float depth = -mv.z;
        if (depth <= 1e-12 || aOn < 0.5) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); vGain = 0.0; return; }   // behind the camera, or not picked
        float m = u / depth;                              // how much nearer than from the front
        // world units a photo pixel: nearer, growing slower than true; farther, as big on the screen as in the photo
        // (else the near stars, a sliver of a cone from the side, would shrink to nothing)
        float px = u / photoW * (m >= 1.0 ? pow(m, ${(SIZE_POWER - 1).toFixed(2)}) : 1.0 / m);
        mv.xy += vec2(position.x * aRect.z - aCen.x, -(position.y * aRect.w - aCen.y)) * px;
        gl_Position = projectionMatrix * mv;
        vUv = (aRect.xy + position.xy * aRect.zw) / atlasSize;
        vGain = pow(clamp(m, 1.0, ${GAIN_CAP.toFixed(1)}), 0.25) * (1.0 - smoothstep(${FADE_FROM.toFixed(1)}, ${FADE_TO.toFixed(1)}, m));
      }`,
    fragmentShader: `uniform sampler2D map; varying vec2 vUv; varying float vGain;
      void main() { gl_FragColor = vec4(texture2D(map, vUv).rgb * vGain, 1.0); }`,
  });
  const stars = new THREE.Mesh(geo, starMat);
  stars.frustumCulled = false;
  stars.renderOrder = 1;
  scene.add(stars);

  // the other galaxies: a disc of the photo behind each (its sky off as the view turns, as the photo's), at depth 1 or,
  // to scale, at its own distance over the target's; sized as a star is, so from the front it is the photo exactly
  const galGeo = new THREE.InstancedBufferGeometry();
  galGeo.setAttribute("position", new THREE.Float32BufferAttribute([0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0], 3));
  galGeo.setIndex([0, 1, 2, 0, 2, 3]);
  galGeo.setAttribute("aGal", new THREE.InstancedBufferAttribute(new Float32Array(gals.flatMap(([, ly, x, y, r]) => [x, y, r, ly / D])), 4));
  galGeo.instanceCount = gals.length;
  const galMat = new THREE.ShaderMaterial({
    uniforms: { map: { value: back }, photo: { value: new THREE.Vector2(W, H) }, sky: backMat.uniforms.sky, turn: backMat.uniforms.turn,
      show: backMat.uniforms.show, uS: starMat.uniforms.uS },
    depthTest: false, depthWrite: false, transparent: true, blending: THREE.AdditiveBlending, side: THREE.DoubleSide,
    vertexShader: `
      attribute vec4 aGal; uniform vec2 photo; uniform float uS; varying vec2 vTex; varying vec2 vOff;
      void main() {
        float u = exp(mix(0.0, log(aGal.w), uS));
        vec4 mv = modelViewMatrix * vec4((aGal.x - photo.x / 2.0) / photo.x * u, -(aGal.y - photo.y / 2.0) / photo.x * u, -u, 1.0);
        float depth = -mv.z;
        if (depth <= 1e-12) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); return; }
        float m = u / depth, R = aGal.z * 1.25;
        float px = u / photo.x * (m >= 1.0 ? pow(m, ${(SIZE_POWER - 1).toFixed(2)}) : 1.0 / m);
        vOff = (position.xy * 2.0 - 1.0) * R;                     // photo px from its middle
        mv.xy += vec2(vOff.x, -vOff.y) * px;
        gl_Position = projectionMatrix * mv;
        vTex = (aGal.xy + vOff) / photo;
        vOff /= aGal.z;                                           // in its radius
      }`,
    fragmentShader: `uniform sampler2D map; uniform vec3 sky; uniform float turn, show; varying vec2 vTex; varying vec2 vOff;
      void main() {
        float a = 1.0 - smoothstep(1.0, 1.25, length(vOff));     // the photo's hole, the other way round
        gl_FragColor = vec4(max(texture2D(map, vTex).rgb - sky * turn, 0.0) * show * a, 1.0);
      }`,
  });
  const galaxies = new THREE.Mesh(galGeo, galMat);
  galaxies.frustumCulled = false;
  galaxies.renderOrder = 1;
  if (gals.length) scene.add(galaxies);

  // the ruler: along the bottom edge of the photo's field, from the Earth (where the edges meet) to the photo and past
  // it to the farthest mark, a short tick down at each round distance (library/stars3d.py's marks, at the stars' own
  // depths), the words under it. Out of the stars' way; from the front it is a point, so it comes in as the view
  // turns. "Ruler" turns it off.
  const nf = new Intl.NumberFormat("en");
  const lyWords = (ly) => (ly >= 1e6 ? `${nf.format(Math.round(ly / 1e5) / 10)} million ly` : `${nf.format(ly)} ly`);
  const low = -H / W / 2;                         // the bottom edge: y = low · depth
  const rulerGeo = new THREE.BufferGeometry();
  const rulerMat = new THREE.LineBasicMaterial({ color: 0xb8c0c6, transparent: true, opacity: 0, depthTest: false, depthWrite: false });
  const ruler = new THREE.LineSegments(rulerGeo, rulerMat);
  ruler.renderOrder = 2;
  ruler.frustumCulled = false;
  scene.add(ruler);
  const labelBox = document.createElement("div");
  labelBox.className = "s3d-labels";
  stage.appendChild(labelBox);
  let labels = [];
  /** The words under the view, for either scale. */
  function setNote(toScale) {
    const far = Math.max(...gals.map(([, ly]) => ly));
    view.root.querySelector(".s3d-note").textContent = toScale
      ? `Galaxies to scale: ${sc.target || "the target"} at ${lyWords(D)}, the other galaxies out to ${lyWords(far)}. The ${nf.format(shown)} stars of our Milky Way, at most tens of thousands of light-years off, shrink into a dot at the Earth.`
      : `${nf.format(shown)} stars at their distances from ESA's Gaia`
        + (sc.compressed ? `; ${sc.target || "the galaxy"} is far beyond every one of them, so their depths are squeezed (on a log scale) to fit in front of it.`
          : `, ${sc.target || "the target"} behind them at ${D ? `${nf.format(D)} light-years` : "its distance"}; to scale.`)
        + (sc.left_out ? ` ${nf.format(sc.left_out)} faint ones stay in the photo.` : "")
        + " Turned, the photo's sky fades away: its nebula or galaxy stays, flat, with a light grid where the photo is.";
  }
  /** The ruler's line, ticks and words for one scale: the stars' (the scene's own marks) or, to scale, round
   *  distances out to the farthest galaxy, each galaxy named where it is. */
  function buildRuler(toScale) {
    let marks = sc.ruler || [];
    if (toScale) {
      const far = Math.max(D, ...gals.map(([, ly]) => ly)), raw = far / 5, p = 10 ** Math.floor(Math.log10(raw));
      const step = [1, 2, 5, 10].map((k) => k * p).reduce((a, b) => (Math.abs(b - raw) < Math.abs(a - raw) ? b : a));
      marks = [];
      for (let t = step; t <= far * 1.001; t += step) marks.push([t, t / D]);
    }
    const reach = Math.max(1, ...marks.map(([, u]) => u)), tick = toScale ? 0.008 * reach : 0;
    const segs = [0, 0, 0, 0, low * reach, -reach];
    for (const [, u] of marks) segs.push(0, low * u, -u, 0, low * u - 0.008 - 0.006 * u - tick, -u);
    rulerGeo.setAttribute("position", new THREE.Float32BufferAttribute(segs, 3));
    rulerGeo.computeBoundingSphere();
    labelBox.innerHTML = "";
    const words = [[0, "Earth", "end"], [1, `${sc.target || "The target"}${D ? ` · ${lyWords(D)}` : ""}${sc.compressed && !toScale ? " (far beyond: not to scale)" : ""}`, "end"],
      ...marks.map(([ly, u]) => [u, lyWords(ly), ""])];
    labels = words.map(([u, text, cls]) => {
      const span = document.createElement("span");
      span.className = `s3d-label ${cls}`;
      span.textContent = text;
      labelBox.appendChild(span);
      return { span, at: new THREE.Vector3(0, low * u, -u) };
    });
    // to scale, each galaxy named over itself
    if (toScale) for (const [name, ly, x, y] of gals) {
      const span = document.createElement("span");
      span.className = "s3d-label gal";
      span.textContent = `${name} · ${lyWords(ly)}`;
      labelBox.appendChild(span);
      const u = ly / D;
      labels.splice(2, 0, { span, at: new THREE.Vector3(((x - W / 2) / W) * u, (-(y - H / 2) / W) * u, -u), above: true });
    }
  }
  const tmp = new THREE.Vector3();
  const opts = { photo: true, ruler: true };
  try { Object.assign(opts, JSON.parse(localStorage.getItem("s3d.opts") || "{}")); } catch { /* none kept */ }
  opts.scale = false;                             // always opens as on the photo's scale
  buildRuler(false);
  let scaleS = 0, scaleAnim = null;               // 0: the photo's scale … 1: galaxies to scale
  function placeRuler(k) {
    rulerMat.opacity = 0.4 * k;
    ruler.visible = k > 0;
    labelBox.style.opacity = k;
    labelBox.style.visibility = k > 0 ? "visible" : "hidden";
    if (!k) return;
    const w = stage.clientWidth, h = stage.clientHeight, kept = [];
    // the Earth and the target first, then the galaxies, then the marks: a word that would run into one already set
    // is left out
    for (const l of labels) {
      tmp.copy(l.at).project(cam);
      const bw = l.span.offsetWidth || 60, bh = l.span.offsetHeight || 14;
      const x = Math.min(Math.max(((tmp.x + 1) / 2) * w - bw / 2, 4), w - bw - 4), y = ((1 - tmp.y) / 2) * h + (l.above ? -bh - 12 : 10);
      const box = [x - 4, y - 2, x + bw + 4, y + bh + 2];
      const off = tmp.z > 1 || Math.abs(tmp.x) > 1.2 || Math.abs(tmp.y) > 1.2
        || kept.some((b) => box[0] < b[2] && b[0] < box[2] && box[1] < b[3] && b[1] < box[3]);
      l.span.style.visibility = off ? "hidden" : "";
      if (off) continue;
      kept.push(box);
      l.span.style.transform = `translate(${x}px, ${y}px)`;
    }
  }
  /** Each frame: how far the view has turned from the front (0 … 1) sets the photo's sky, the grid and the ruler. */
  function dress() {
    const k = Math.min(Math.max((Math.hypot(st.yaw, st.pitch) - 0.04) / 0.3, 0), 1);
    backMat.uniforms.turn.value = k;
    backMat.uniforms.show.value = opts.photo ? 1 : 0;
    starMat.uniforms.uS.value = scaleS;
    backMat.uniforms.cut.value = mg ? scaleS : 0;
    backMat.uniforms.fill.value = scaleS;
    placeRuler(opts.ruler && !scaleAnim ? k : 0);   // the ruler waits while the stars slide
  }
  // what the view shows: two switches in the bottom right corner, out of the way of the stars
  const panel = document.createElement("div");
  panel.className = "s3d-panel";
  panel.innerHTML = [["photo", "Nebula or galaxy", "the photo behind the stars"], ["ruler", "Light-year ruler", "from the Earth, when turned"],
    ...(gals.length ? [["scale", "Galaxies to scale", `${gals.length === 1 ? "the other galaxy" : `the ${gals.length} other galaxies`} at their distances`]] : [])]
    .map(([k, name, what]) => `<label class="s3d-switch"><input type="checkbox" data-s3d-opt="${k}"${opts[k] ? " checked" : ""}>
      <i aria-hidden="true"></i><span>${name}<small>${what}</small></span></label>`).join("");
  stage.appendChild(panel);
  panel.addEventListener("change", (e) => {
    const o = e.target.dataset.s3dOpt;
    if (!o) return;
    opts[o] = e.target.checked;
    if (o === "scale") {                          // slide there; the ruler changes scale once they are
      scaleAnim = { t0: performance.now(), from: scaleS, to: opts.scale ? 1 : 0 };
      draw();
      return;
    }
    try { localStorage.setItem("s3d.opts", JSON.stringify({ photo: opts.photo, ruler: opts.ruler })); } catch { /* kept for this time only */ }
    draw();
  });

  // the camera turns round the middle of the scene; from the front it is at the origin, the photo filling the view
  // (to scale, the middle moves out halfway to the farthest galaxy; st.r is the camera's distance in units of the
  // middle's, so from the front, r 1, it stays at the Earth)
  const pivot0 = sc.compressed ? 0.6 : 0.55, pivot1 = Math.max(pivot0, Math.max(1, ...gals.map(([, ly]) => ly / D)) / 2);
  let pivotZ = pivot0;
  const cam = new THREE.PerspectiveCamera(50, 1, 1e-9, 1e7);
  const st = { yaw: 0, pitch: 0, r: 1, anim: null };
  const FRONT = { yaw: 0, pitch: 0, r: 1 };
  const frontBtn = view.root.querySelector('[data-s3d="front"]');

  function fit() {
    const w = stage.clientWidth, h = stage.clientHeight;
    renderer.setSize(w, h, false);
    cam.aspect = w / h;
    // the whole photo in view from the front, as the stage's own photo: its height, or its width when that is tighter
    const half = Math.max(H / W / 2, 0.5 / cam.aspect);
    cam.fov = (2 * Math.atan(half) * 180) / Math.PI;
    cam.updateProjectionMatrix();
    draw();
  }
  let queued = false;
  function draw() {
    if (queued || view.dead) return;
    queued = true;
    requestAnimationFrame((now) => {
      queued = false;
      if (st.anim) {
        const a = st.anim, k = Math.min((now - a.t0) / BACK_MS, 1), e = k * k * (3 - 2 * k);
        for (const key of ["yaw", "pitch", "r"]) st[key] = a.from[key] + (FRONT[key] - a.from[key]) * e;
        if (k >= 1) st.anim = null; else draw();
      }
      if (scaleAnim) {
        const k = Math.min((now - scaleAnim.t0) / SCALE_MS, 1), e = k * k * (3 - 2 * k);
        scaleS = scaleAnim.from + (scaleAnim.to - scaleAnim.from) * e;
        if (k >= 1) { scaleAnim = null; buildRuler(scaleS > 0.5); setNote(scaleS > 0.5); } else draw();
      }
      pivotZ = Math.exp(Math.log(pivot0) + (Math.log(pivot1) - Math.log(pivot0)) * scaleS);
      const R = st.r * pivotZ, cp = Math.cos(st.pitch);
      cam.position.set(R * cp * Math.sin(st.yaw), R * Math.sin(st.pitch), -pivotZ + R * cp * Math.cos(st.yaw));
      cam.lookAt(0, 0, -pivotZ);
      cam.updateMatrixWorld();
      dress();
      renderer.render(scene, cam);
      const away = Math.abs(st.yaw) + Math.abs(st.pitch) + Math.abs(st.r - 1) > 1e-3;
      if (frontBtn.disabled === away) frontBtn.disabled = !away;
    });
  }
  view.front = () => { st.anim = { t0: performance.now(), from: { yaw: st.yaw, pitch: st.pitch, r: st.r } }; draw(); };

  // turning: drag (one finger too); coming closer: the wheel, or two fingers apart
  const el = renderer.domElement, pts = new Map();
  let pinch = 0;
  el.addEventListener("pointerdown", (e) => { try { el.setPointerCapture(e.pointerId); } catch { /* a pointer gone already */ } pts.set(e.pointerId, [e.clientX, e.clientY]); st.anim = null; pinch = 0; });
  el.addEventListener("pointermove", (e) => {
    const p = pts.get(e.pointerId);
    if (!p) return;
    if (pts.size === 1) {
      st.yaw -= (e.clientX - p[0]) * 0.006;
      st.pitch = Math.min(Math.max(st.pitch + (e.clientY - p[1]) * 0.006, -1.5), 1.5);
    }
    pts.set(e.pointerId, [e.clientX, e.clientY]);
    if (pts.size === 2) {
      const [a, b] = [...pts.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]);
      if (pinch) st.r = Math.min(Math.max(st.r * (pinch / d), R_MIN), R_MAX);
      pinch = d;
    }
    draw();
  });
  const up = (e) => { pts.delete(e.pointerId); pinch = 0; };
  el.addEventListener("pointerup", up);
  el.addEventListener("pointercancel", up);
  el.addEventListener("wheel", (e) => {
    e.preventDefault();
    st.anim = null;
    st.r = Math.min(Math.max(st.r * Math.exp(e.deltaY * 0.0012), R_MIN), R_MAX);
    draw();
  }, { passive: false });
  el.addEventListener("dblclick", () => view.front());

  const ro = new ResizeObserver(fit);
  ro.observe(stage);
  view.cleanup.push(() => { ro.disconnect(); renderer.dispose(); geo.dispose(); starMat.dispose(); backMat.dispose(); atlas.dispose(); back.dispose(); rulerGeo.dispose(); rulerMat.dispose(); galGeo.dispose(); galMat.dispose(); });
  setNote(false);
  fit();
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
}
