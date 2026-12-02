/* Altitude of a target through one night, and through a year of nights, computed in the page.

   Low-precision formulas, good to a few arcminutes for the target (J2000 position precessed to the date)
   and the Sun, and to about a degree for the Moon: plenty for "when is it up, and how high". The cards
   compute the same curves with astropy (photonlog/core/ephem.py).

   Times are epoch milliseconds (UTC) throughout; local clock times only appear in labels, through the
   observing time zone of config/locations.yaml. */

const D2R = Math.PI / 180, R2D = 180 / Math.PI;
const sin = (d) => Math.sin(d * D2R), cos = (d) => Math.cos(d * D2R);
const wrap = (d) => ((d % 360) + 360) % 360;

export const DARK = -18;          // astronomical darkness: the Sun this far below the horizon
const SUNSET = -0.833;            // the Sun's upper limb on the horizon, with refraction
const STEP_MIN = 5;               // one night's chart
const YEAR_STEP_MIN = 10;         // the year strip
const MOON_FAINT = 0.25;          // a Moon less lit than this counts as no Moon in "moon-free" hours
export const DIRS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"];

const jd = (ms) => ms / 86400000 + 2440587.5;

// ---------- positions ----------
function sunEq(J) {
  const n = J - 2451545, L = 280.46 + 0.9856474 * n, g = 357.528 + 0.9856003 * n;
  const lam = L + 1.915 * sin(g) + 0.02 * sin(2 * g), eps = 23.439 - 4e-7 * n;
  return { ra: wrap(Math.atan2(cos(eps) * sin(lam), cos(lam)) * R2D), dec: Math.asin(sin(eps) * sin(lam)) * R2D, lam };
}

function moonEq(J) {
  const n = J - 2451545;
  const Lp = 218.316 + 13.176396 * n, D = 297.85 + 12.190749 * n, M = 357.529 + 0.98560028 * n;
  const Mp = 134.963 + 13.064993 * n, F = 93.272 + 13.22935 * n;
  const lam = Lp + 6.289 * sin(Mp) + 1.274 * sin(2 * D - Mp) + 0.658 * sin(2 * D) + 0.214 * sin(2 * Mp)
    - 0.186 * sin(M) - 0.114 * sin(2 * F);
  const bet = 5.128 * sin(F) + 0.281 * sin(Mp + F) + 0.278 * sin(Mp - F) + 0.173 * sin(2 * D - F);
  const eps = 23.439 - 4e-7 * n;
  const ra = Math.atan2(sin(lam) * cos(eps) - Math.tan(bet * D2R) * sin(eps), cos(lam)) * R2D;
  const dec = Math.asin(sin(bet) * cos(eps) + cos(bet) * sin(eps) * sin(lam)) * R2D;
  return { ra: wrap(ra), dec, lam, bet };
}

/** J2000 RA/Dec to the equinox of the date (first-order precession). */
function precess(ra, dec, J) {
  const yr = (J - 2451545) / 365.25;
  const dRa = (3.07496 + 1.33621 * sin(ra) * Math.tan(clampDec(dec) * D2R)) * yr * 15 / 3600;
  return { ra: wrap(ra + dRa), dec: dec + 20.0431 * cos(ra) * yr / 3600 };
}
const clampDec = (d) => Math.max(-89.5, Math.min(89.5, d));

/** Altitude and azimuth (from north, through east), degrees. */
function altAz(ra, dec, J, lat, lon) {
  const H = 280.46061837 + 360.98564736629 * (J - 2451545) + lon - ra;
  const alt = Math.asin(sin(dec) * sin(lat) + cos(dec) * cos(lat) * cos(H)) * R2D;
  const az = wrap(Math.atan2(sin(H), cos(H) * sin(lat) - Math.tan(dec * D2R) * cos(lat)) * R2D + 180);
  return [alt, az];
}

/** The sky over a site at one instant: local sidereal time (degrees), and the Sun's and Moon's altitude and lit fraction. */
export function conditionsAt(ms, site) {
  const s = sample(ms, { ra: 0, dec: 0 }, site);
  return { lst: wrap(280.46061837 + 360.98564736629 * (jd(ms) - 2451545) + site.lon), sun: s.sun, moon: s.moon, illum: s.illum };
}

/** Everything at one instant for one target and site. */
function sample(ms, tgt, site) {
  const J = jd(ms);
  const p = precess(tgt.ra, tgt.dec, J), s = sunEq(J), m = moonEq(J);
  const [alt, az] = altAz(p.ra, p.dec, J, site.lat, site.lon);
  const sun = altAz(s.ra, s.dec, J, site.lat, site.lon)[0];
  let moon = altAz(m.ra, m.dec, J, site.lat, site.lon)[0];
  moon -= 0.95 * cos(moon);                                   // topocentric: the Moon's parallax
  const illum = (1 - cos(m.bet) * cos(m.lam - s.lam)) / 2;
  return { ms, alt, az, sun, moon, illum };
}

// ---------- time zone ----------
const fmtCache = new Map();
function partsFmt(tz) {
  if (!fmtCache.has(tz)) {
    fmtCache.set(tz, new Intl.DateTimeFormat("en-US", { timeZone: tz, hourCycle: "h23", year: "numeric", month: "2-digit",
      day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" }));
  }
  return fmtCache.get(tz);
}

/** Minutes the zone is ahead of UTC at this instant. */
export function tzOffset(ms, tz) {
  const p = Object.fromEntries(partsFmt(tz).formatToParts(new Date(ms)).map((x) => [x.type, x.value]));
  const asUtc = Date.UTC(+p.year, +p.month - 1, +p.day, +p.hour % 24, +p.minute, +p.second);
  return Math.round((asUtc - Math.floor(ms / 1000) * 1000) / 60000);
}

/** The instant of a local clock time: `secs` seconds after local midnight of `day` ("YYYY-MM-DD"). */
export function localMs(day, secs, tz) {
  const [y, m, d] = day.split("-").map(Number);
  const guess = Date.UTC(y, m - 1, d) + secs * 1000;
  let ms = guess - tzOffset(guess, tz) * 60000;
  const again = guess - tzOffset(ms, tz) * 60000;          // across a DST change
  if (again !== ms) ms = again;
  return ms;
}

/** "HH:MM" local. */
export function hhmm(ms, tz) {
  const t = new Date(ms + tzOffset(ms, tz) * 60000);
  return `${String(t.getUTCHours()).padStart(2, "0")}:${String(t.getUTCMinutes()).padStart(2, "0")}`;
}

/** The night date ("YYYY-MM-DD", the evening's date) of an instant: before noon belongs to the night before. */
export function nightOf(ms, tz) {
  const t = new Date(ms + tzOffset(ms, tz) * 60000 - 12 * 3600000);
  return t.toISOString().slice(0, 10);
}

export function addDays(day, n) {
  const [y, m, d] = day.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d + n)).toISOString().slice(0, 10);
}

// ---------- one night ----------
/** The night of `day` from local noon to the next noon, trimmed to an hour around sunset … sunrise. */
export function night(tgt, site, day, tz) {
  const t0 = localMs(day, 12 * 3600, tz), t1 = localMs(addDays(day, 1), 12 * 3600, tz);
  const all = [];
  for (let ms = t0; ms <= t1; ms += STEP_MIN * 60000) all.push(sample(ms, tgt, site));
  const set = all.findIndex((s) => s.sun < SUNSET);
  const rise = all.length - 1 - [...all].reverse().findIndex((s) => s.sun < SUNSET);
  const HOUR = 3600000;
  const from = Math.floor((all[Math.max(0, set)].ms - 30 * 60000) / HOUR) * HOUR;
  const to = Math.ceil((all[Math.min(all.length - 1, rise)].ms + 30 * 60000) / HOUR) * HOUR;
  const s = all.filter((x) => x.ms >= from && x.ms <= to);
  const dark = s.filter((x) => x.sun < DARK);
  const peakOf = (xs) => xs.reduce((a, b) => (b.alt > a.alt ? b : a), xs[0]);
  const mid = s[Math.floor(s.length / 2)];
  return {
    day, tz, from, to, samples: s,
    peak: peakOf(dark.length ? dark : s),                 // the highest point while it is dark (else at all)
    culmination: Math.max(...all.map((x) => x.alt)),      // the highest it gets in these 24 h
    darkFrom: dark[0]?.ms ?? null, darkTo: dark.at(-1)?.ms ?? null,
    illum: mid.illum,
  };
}

/** Hours of the night that are dark (and, with `minAlt`, with the target above it; `moonFree`: and no bright Moon). */
export function hours(tr, minAlt = -90, moonFree = false) {
  const n = tr.samples.filter((x) => x.sun < DARK && x.alt > minAlt && (!moonFree || x.moon < 0 || x.illum < MOON_FAINT)).length;
  return n * STEP_MIN / 60;
}

export function moonDarkHours(tr) {
  return tr.samples.filter((x) => x.sun < DARK && x.moon > 0).length * STEP_MIN / 60;
}

// ---------- a year of nights ----------
const yearCache = new Map();
/** For every night of `year`: dark hours with the target above `minAlt` (`usable`), and those without a bright
    Moon (`free`). `best` is the night with the most moon-free hours; `season` the nights within 80 % of the
    year's most usable hours. */
export function year(tgt, site, yearNum, tz, minAlt) {
  const key = [tgt.ra, tgt.dec, site.lat, site.lon, yearNum, tz, minAlt].join("|");
  if (yearCache.has(key)) return yearCache.get(key);
  const days = [];
  for (let day = `${yearNum}-01-01`; day.startsWith(String(yearNum)); day = addDays(day, 1)) {
    const t0 = localMs(day, 12 * 3600, tz);
    let usable = 0, free = 0;
    for (let i = 0; i < 24 * 60 / YEAR_STEP_MIN; i++) {
      const ms = t0 + i * YEAR_STEP_MIN * 60000, J = jd(ms);
      const s = sunEq(J);
      if (altAz(s.ra, s.dec, J, site.lat, site.lon)[0] >= DARK) continue;
      const p = precess(tgt.ra, tgt.dec, J);
      if (altAz(p.ra, p.dec, J, site.lat, site.lon)[0] <= minAlt) continue;
      usable++;
      const m = moonEq(J);
      const moonAlt = altAz(m.ra, m.dec, J, site.lat, site.lon)[0];
      if (moonAlt < 0 || (1 - cos(m.bet) * cos(m.lam - s.lam)) / 2 < MOON_FAINT) free++;
    }
    days.push({ day, usable: usable * YEAR_STEP_MIN / 60, free: free * YEAR_STEP_MIN / 60 });
  }
  const most = Math.max(...days.map((d) => d.usable));
  let best = null;
  for (const d of days) if (d.usable > 0 && (!best || d.free > best.free || (d.free === best.free && d.usable > best.usable))) best = d;
  const out = { year: yearNum, days, most, best, season: most > 0 ? days.filter((d) => d.usable >= 0.8 * most) : [] };
  if (yearCache.size > 40) yearCache.clear();
  yearCache.set(key, out);
  return out;
}

// ---------- drawing ----------
const NW = 320, NH = 156, PX0 = 26, PX1 = 314, PY0 = 8, PY1 = 128;
const altY = (a) => PY1 - (Math.max(-12, Math.min(90, a)) / 90) * (PY1 - PY0 - 6);
const SUB_COLOR = { u: "var(--wish)", g: "var(--warm)", s: "var(--gold)", "-": "var(--fog)" };

/** The night chart: twilight, the limit, the Moon, the target (bold where it is dark and above the limit),
    compass points along its path, a "now" line and, for a night you shot, a tick per sub. */
export function nightSvg(tr, { minAlt, goodAlt = minAlt, subs = [], now = null }) {
  const X = (ms) => PX0 + ((ms - tr.from) / (tr.to - tr.from)) * (PX1 - PX0);
  const s = tr.samples, out = [];
  // twilight: the sky gets darker in four steps
  for (let i = 0; i < s.length - 1; i++) {
    const su = s[i].sun, o = su > SUNSET ? 0.13 : su > -6 ? 0.09 : su > -12 ? 0.055 : su > DARK ? 0.03 : 0;
    if (o) out.push(`<rect x="${X(s[i].ms).toFixed(1)}" y="${PY0}" width="${(X(s[i + 1].ms) - X(s[i].ms) + 0.4).toFixed(1)}" height="${PY1 - PY0}" fill="var(--star)" opacity="${o}"/>`);
  }
  for (const a of [0, 30, 60, 90]) {
    out.push(`<line x1="${PX0}" x2="${PX1}" y1="${altY(a)}" y2="${altY(a)}" class="ns-grid${a === 0 ? " h" : ""}"/>`,
      `<text x="${PX0 - 4}" y="${altY(a) + 3}" class="ns-ax" text-anchor="end">${a}°</text>`);
  }
  if (minAlt > 0) out.push(`<line x1="${PX0}" x2="${PX1}" y1="${altY(minAlt)}" y2="${altY(minAlt)}" class="ns-limit"/>`);
  const HOUR = 3600000, span = (tr.to - tr.from) / HOUR, every = span > 13 ? 3 : 2;
  for (let ms = tr.from; ms <= tr.to; ms += HOUR) {
    const h = +hhmm(ms, tr.tz).slice(0, 2);
    if (h % every) continue;
    out.push(`<line x1="${X(ms)}" x2="${X(ms)}" y1="${PY1}" y2="${PY1 + 3}" class="ns-grid"/>`,
      `<text x="${X(ms)}" y="${PY1 + 13}" class="ns-ax" text-anchor="middle">${String(h).padStart(2, "0")}h</text>`);
  }
  const path = (k, keep = () => true) => {
    let d = "", pen = false;
    for (const x of s) {
      if (!keep(x)) { pen = false; continue; }
      d += `${pen ? "L" : "M"}${X(x.ms).toFixed(1)} ${altY(x[k]).toFixed(1)}`;
      pen = true;
    }
    return d;
  };
  out.push(`<path d="${path("moon", (x) => x.moon > -12)}" class="ns-moon" opacity="${(0.3 + 0.6 * tr.illum).toFixed(2)}"/>`);
  out.push(`<path d="${path("alt")}" class="ns-obj"/>`);
  out.push(`<path d="${path("alt", (x) => x.sun < DARK && x.alt > goodAlt)}" class="ns-obj good"/>`);
  // compass points where the path crosses N, NE, E, …; near a high peak the azimuth sweeps fast, so the
  // meridian (S, N) goes first, then E and W, and a point too close to one already placed is left out
  const cross = [];
  for (let i = 1; i < s.length; i++) {
    const a = s[i - 1], b = s[i];
    if (b.alt < -2) continue;
    for (let k = 0; k < 8; k++) {
      const da = ((a.az - k * 45 + 540) % 360) - 180, db = ((b.az - k * 45 + 540) % 360) - 180;
      if (da * db <= 0 && da !== db && Math.abs(da - db) < 90) cross.push({ k, x: X(b.ms), y: altY(b.alt) });
    }
  }
  const rank = (k) => (k === 4 || k === 0 ? 0 : k % 2 === 0 ? 1 : 2);
  const placed = [];
  for (const c of cross.sort((p, q) => rank(p.k) - rank(q.k))) {
    if (placed.some((p) => Math.abs(p.x - c.x) < 15 && Math.abs(p.y - c.y) < 10)) continue;
    placed.push(c);
    out.push(`<circle cx="${c.x.toFixed(1)}" cy="${c.y.toFixed(1)}" r="2" class="ns-dot"/>`,
      `<text x="${c.x.toFixed(1)}" y="${(c.y - 6).toFixed(1)}" class="ns-dir" text-anchor="middle">${DIRS[c.k]}</text>`);
  }
  // the subs, under the curve
  const alt = (ms) => { const i = Math.round((ms - s[0].ms) / (STEP_MIN * 60000)); return s[Math.max(0, Math.min(s.length - 1, i))].alt; };
  for (const u of subs) {
    if (u.ms < tr.from || u.ms > tr.to) continue;
    const x = X(u.ms).toFixed(1), y = altY(alt(u.ms));
    out.push(`<line x1="${x}" x2="${x}" y1="${(y + 4).toFixed(1)}" y2="${(y + 11).toFixed(1)}" stroke="${SUB_COLOR[u.use] || SUB_COLOR["-"]}" class="ns-sub"/>`);
  }
  if (now != null && now > tr.from && now < tr.to) {
    out.push(`<line x1="${X(now)}" x2="${X(now)}" y1="${PY0}" y2="${PY1}" class="ns-now"/>`,
      `<text x="${X(now) + 3}" y="${PY0 + 9}" class="ns-ax now">now</text>`);
  }
  out.push(`<line class="ns-hover" x1="0" x2="0" y1="${PY0}" y2="${PY1}" visibility="hidden"/>`);
  return `<svg class="ns-night" viewBox="0 0 ${NW} ${NH}" role="img" aria-label="Altitude through the night">${out.join("")}</svg>`;
}

/** The sample under a horizontal position (0…1 across the svg), for the hover readout. */
export function sampleAt(tr, fx) {
  const x = fx * NW, ms = tr.from + ((x - PX0) / (PX1 - PX0)) * (tr.to - tr.from);
  if (ms < tr.from || ms > tr.to) return null;
  const i = Math.round((ms - tr.samples[0].ms) / (STEP_MIN * 60000));
  return { ...tr.samples[Math.max(0, Math.min(tr.samples.length - 1, i))], x };
}

const YW = 320, YH = 62, YX0 = 6, YX1 = 314, YB = 40;
const MONTHS = ["J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"];

/** The year strip: a bar per night (moon-free hours bright, moonlit hours dim), the season, the best night,
    the nights you shot, today and the night on the chart. */
export function yearSvg(yr, { selected, today, shot = new Set() }) {
  const n = yr.days.length, w = (YX1 - YX0) / n, scale = Math.max(10, yr.most), out = [];
  const X = (i) => YX0 + i * w, H = (h) => (h / scale) * (YB - 4);
  const idx = (day) => yr.days.findIndex((d) => d.day === day);
  for (const d of yr.season) out.push(`<rect x="${X(idx(d.day)).toFixed(2)}" y="${YB + 1}" width="${(w + 0.15).toFixed(2)}" height="2" class="ys-season"/>`);
  yr.days.forEach((d, i) => {
    if (d.usable > 0) out.push(`<rect x="${X(i).toFixed(2)}" y="${(YB - H(d.usable)).toFixed(1)}" width="${(w + 0.15).toFixed(2)}" height="${H(d.usable).toFixed(1)}" class="ys-lit"/>`);
    if (d.free > 0) out.push(`<rect x="${X(i).toFixed(2)}" y="${(YB - H(d.free)).toFixed(1)}" width="${(w + 0.15).toFixed(2)}" height="${H(d.free).toFixed(1)}" class="ys-free"/>`);
    if (shot.has(d.day)) out.push(`<circle cx="${(X(i) + w / 2).toFixed(1)}" cy="${YB + 7}" r="2.2" class="ys-shot"/>`);
  });
  out.push(`<line x1="${YX0}" x2="${YX1}" y1="${YB}" y2="${YB}" class="ns-grid h"/>`);
  MONTHS.forEach((m, k) => {
    const i = idx(`${yr.year}-${String(k + 1).padStart(2, "0")}-01`);
    out.push(`<text x="${(X(i) + 1).toFixed(1)}" y="${YH - 3}" class="ns-ax">${m}</text>`);
    if (k) out.push(`<line x1="${X(i).toFixed(1)}" x2="${X(i).toFixed(1)}" y1="${YB}" y2="${YB + 3}" class="ns-grid"/>`);
  });
  if (yr.best) {
    const i = idx(yr.best.day);
    out.push(`<path d="M${(X(i) + w / 2).toFixed(1)} ${(YB - H(yr.best.usable) - 2).toFixed(1)}l-3 -5h6z" class="ys-best"/>`);
  }
  const ti = idx(today);
  if (ti >= 0) out.push(`<line x1="${(X(ti) + w / 2).toFixed(1)}" x2="${(X(ti) + w / 2).toFixed(1)}" y1="${YB - 2}" y2="${YB + 4}" class="ys-today"/>`);
  const si = idx(selected);
  if (si >= 0) out.push(`<line x1="${(X(si) + w / 2).toFixed(1)}" x2="${(X(si) + w / 2).toFixed(1)}" y1="2" y2="${YB}" class="ys-sel"/>`);
  return `<svg class="ns-year" viewBox="0 0 ${YW} ${YH}" role="img" aria-label="Dark hours above your limit, night by night through ${yr.year}">${out.join("")}</svg>`;
}

/** The night under a horizontal position (0…1 across the year svg). */
export function dayAt(yr, fx) {
  const i = Math.floor(((fx * YW) - YX0) / ((YX1 - YX0) / yr.days.length));
  return yr.days[Math.max(0, Math.min(yr.days.length - 1, i))];
}
