// The running gas behind the drawing: one captured cycle, replayed in slow motion, as colours.
import { FONT, MAPS, fit, num } from './palette.js';
import { parseRef } from './model.js';

const Q = { p: 0, T: 1, u: 2, y: 3, k: 4 };
export const VIEWS = [['p', 'Pressure'], ['T', 'Temperature'], ['u', 'Velocity'], ['y', 'Gas'], ['k', 'Turbulence']];

export class LiveData {
  constructor(doc) { Object.assign(this, { doc, cap: null, bound: null, by: 'p', phase: 0, range: {}, ambient: { p: 101325, T: 298.15 }, gases: [], shown: true }); }
  bind(b) {
    this.bound = b; this.cap = null; this.spots = null; let top = 0; // a pipe with branches lies in several stretches, in order along the pipe
    for (const q of Object.values(b.pipes || {})) { q.index = (q.cells?.length ? q.cells : [[q.start, q.n]]).flatMap(([s, n]) => Array.from({ length: n }, (_, i) => s + i)); q.n = q.index.length; for (const i of q.index) if (i >= top) top = i + 1; }
    this.needed = top;
  }
  clear() { this.cap = null; this.bound = null; this.range = {}; }

  capture(h, buf, o) { // binary message 2, see gui/live.py
    const nq = h.fields?.length || 4, nn = h.node_fields?.length || 4, n = h.snaps * nq * h.cells;
    h.nq = nq; h.nn = nn; h.data = new Uint16Array(buf, o, n); o += 2 * n; o += (n % 4 ? 4 - (n % 4) : 0) * 2;
    const f = (k) => { const a = new Float32Array(buf, o, k); o += a.byteLength; return a; };
    h.nodeData = f(h.snaps * nn * h.nodes); h.lifts = h.valves ? f(h.snaps * h.valves) : null; h.angles = h.rotors ? f(h.snaps * h.rotors) : null;
    if (this.bound && h.cells < this.needed) return; // belongs to the model before the last change
    this.cap = h; this.adapt(); return h;
  }

  adapt() { // ranges of the colours glide, so that they do not flicker
    const c = this.cap, p0 = this.ambient.p, P = [], T = [], U = [], K = [];
    for (const b of Object.values(this.bound?.pipes || {})) for (let j = 0; j < b.n; j += 3) for (let k = 0; k < c.snaps; k += 7) { const i = b.index[j]; P.push(Math.abs(this.raw(0, i, k) - p0)); T.push(this.raw(1, i, k)); U.push(Math.abs(this.raw(2, i, k))); if (c.nq > 4) K.push(this.raw(4, i, k)); }
    const pct = (a, f, none) => (a.length ? a.sort((x, y) => x - y)[Math.floor(f * (a.length - 1))] : none); let swing = 0; for (let k = 0; k < c.snaps; k += 3) for (let n = 0; n < c.nodes; n++) swing = Math.max(swing, Math.min(Math.abs(c.nodeData[k * c.nn * c.nodes + n] - p0), 3e5));
    const mix = (o, n) => (o == null ? n : o + (n - o) * 0.35), R = this.range, lo = Math.min(this.ambient.T, 293);
    this.range = { p: mix(R.p, Math.max(P.length ? pct(P, 0.97) * 1.15 : swing, 0.02)), u: mix(R.u, Math.max(pct(U, 0.97, 0) * 1.1, 0.01)), T: [lo, mix(R.T?.[1], Math.max(pct(T, 0.98, 0), this.ambient.T + 25))], k: mix(R.k, Math.max(pct(K, 0.97, 0) * 1.1, 0.01)) };
  }
  raw(q, i, k) { const c = this.cap; return c.lo[q] + (c.data[k * c.nq * c.cells + q * c.cells + i] / 65535) * (c.hi[q] - c.lo[q]); }

  // --- the moment that is shown ------------------------------------------------------------------------------
  step() { const c = this.cap; if (!c) { this.now = null; return; } const x = this.phase * c.snaps, a = Math.floor(x) % c.snaps; this.now = [a, c.engine ? (a + 1) % c.snaps : Math.min(a + 1, c.snaps - 1), x - Math.floor(x)]; }
  cell(q, i) { const [a, b, f] = this.now, c = this.cap, s = c.nq * c.cells, o = q * c.cells + i, v = c.data[a * s + o] * (1 - f) + c.data[b * s + o] * f; return c.lo[q] + (v / 65535) * (c.hi[q] - c.lo[q]); }
  node(q, n) { const [a, b, f] = this.now, c = this.cap, s = c.nn * c.nodes, o = q * c.nodes + n; return c.nodeData[a * s + o] * (1 - f) + c.nodeData[b * s + o] * f; }
  angle(rotor = 0) { const c = this.cap; if (!this.now) return null; const at = (k) => (c.angles ? c.angles[k * c.rotors + rotor] : c.crank?.[k] ?? 0), [a, b, f] = this.now; let d = at(b) - at(a); if (d < -1000) d += 2160; else if (d < -180) d += 360; else if (d < 0) d = 0; return at(a) + d * f; }
  lift(v) { const c = this.cap; if (!this.now || !c.lifts || v == null) return null; const [a, b, f] = this.now; return c.lifts[a * c.valves + v] * (1 - f) + c.lifts[b * c.valves + v] * f; }

  colour(v, chamber = false, by = this.by) {
    const R = this.range; let t;
    if (by === 'p') { const p0 = this.ambient.p; t = chamber && v > p0 ? 0.5 + 0.5 * Math.min(Math.log(v / p0) / Math.log(70), 1) : 0.5 + (0.5 * (v - p0)) / R.p; }
    else if (by === 'u') t = 0.5 + (0.5 * v) / R.u; else if (by === 'T') t = (v - R.T[0]) / ((chamber ? 2700 : R.T[1]) - R.T[0]); else if (by === 'k') t = v / R.k; else t = v;
    return MAPS[by === 'k' ? 'v' : by][Math.max(0, Math.min(255, Math.round(t * 255)))];
  }
  get ready() { return !!(this.now && this.bound && this.shown); }
  pipe(id) { return this.ready ? this.bound.pipes?.[id] || null : null; }
  pipeColour(b, f) { const q = Q[this.by]; if (q >= this.cap.nq) return null; const u = f * b.n - 0.5, i = Math.max(0, Math.min(b.n - 1, Math.floor(u))), j = Math.min(b.n - 1, i + 1), t = Math.max(0, Math.min(1, u - i)); const at = (k) => (b.index ? b.index[k] : b.start + k); return this.colour(this.cell(q, at(i)) * (1 - t) + this.cell(q, at(j)) * t); }
  nodeColour(n, chamber) { const by = this.by; if (by === 'u' || by === 'k') return null; /* a chamber has no speed along a pipe: it stays plain */ const q = { p: 0, T: 1, y: 2 }[by]; return n == null || n >= this.cap.nodes ? null : this.colour(this.node(q, n), chamber, by); }

  // The view of one part, as `context()` in symbols.js wants it.
  of(id, type) {
    if (!this.ready) return null; const b = this.bound.parts?.[id]; if (!b) return null; const chamber = b.period != null, me = this;
    const roles = {}; for (const [s, n, r] of b.cells || []) (roles[r] ||= []).push([s, n]);
    return {
      cells: (r) => roles[r]?.reduce((a, [, n]) => a + n, 0) || 0,
      cell(r, f) { let k = f * this.cells(r); for (const [s, n] of roles[r]) { if (k < n) return me.pipeColour({ start: s, n }, k / n); k -= n; } return null; },
      colour(role, port) {
        if (role != null && typeof role !== 'number' && roles[role]) return this.cell(role, 0.5);
        if (typeof role === 'number' && b.nodes) return me.nodeColour(b.nodes[role], true);
        if (b.node != null) return me.nodeColour(b.node, chamber);
        if (port) { const c = me.beside(id, port); if (c) return c; } const any = Object.keys(roles)[0]; return any ? this.cell(any, 0.5) : null;
      },
    };
  }
  beside(id, port) { // colour of the gas in the pipe that is connected here
    this.spots ||= new Map(); const key = `${id}.${port}`; let s = this.spots.get(key);
    if (s === undefined) { s = null; for (const [k, q] of Object.entries(this.doc.model.pipes)) for (const [e, f] of [['from', 0.02], ['to', 0.98]]) { const r = parseRef(q[e]); if (r.part === id && r.port === port) s = [k, f]; } this.spots.set(key, s); }
    const b = s && this.bound.pipes?.[s[0]]; return b ? this.pipeColour(b, s[1]) : null;
  }
  motion(id) { // moving metal: positions for the symbols
    const b = this.ready ? this.bound.parts?.[id] : null; if (!b) return {}; const out = {};
    if (b.rotor != null) { const a = this.angle(b.rotor); if (a != null) out.angle = (a * (b.ratio || 1)) % 2160; }
    if (b.period != null && this.cap.engine) { const th = (((this.angle(b.rotor || 0) - (b.phase || 0)) % b.period) + b.period) % b.period; out.angle = th; if (b.r) { const a = (th * Math.PI) / 180, r = b.r, l = b.l; out.piston = (r + l - r * Math.cos(a) - Math.sqrt(Math.max(l * l - (r * Math.sin(a)) ** 2, 0))) / (2 * r); } }
    const v = this.lift(b.valve); if (v != null) out.lift = Math.max(0, Math.min(1, v / (b.area || 1))); return out; // captures hold the open area
  }

  // --- numbers under the pointer ---------------------------------------------------------------------------------
  read(id, f) { // f: share of the length for pipes
    if (!this.ready) return null; const b = this.bound.pipes?.[id], n = this.bound.parts?.[id]?.node;
    if (b?.n) { const i = b.index[Math.max(0, Math.min(b.n - 1, Math.floor(f * b.n)))]; return { p: this.cell(0, i), T: this.cell(1, i), u: this.cell(2, i) }; }
    return n != null && n < this.cap.nodes ? { p: this.node(0, n), T: this.node(1, n), V: this.node(3, n) } : null;
  }
  legend(canvas) {
    const [g, w] = fit(canvas), by = this.by, map = MAPS[by === 'k' ? 'v' : by], R = this.range; g.clearRect(0, 0, w, 60); if (!this.cap || R.p == null) return;
    let title, lo, mid = '', hi; g.font = `400 13px ${FONT}`; g.fillStyle = '#a3adb0'; g.textBaseline = 'alphabetic';
    if (by === 'p') { const k = R.p >= 1000; title = `Pressure against ambient, ${k ? 'kPa' : 'Pa'}`; hi = num(R.p / (k ? 1000 : 1)); lo = `−${hi}`; hi = `+${hi}`; mid = '0'; }
    if (by === 'u') { title = 'Velocity along the pipe, m/s'; hi = `+${num(R.u)}`; lo = `−${num(R.u)}`; mid = '0'; }
    if (by === 'T') { title = 'Temperature, °C'; lo = num(R.T[0] - 273.15); hi = num(R.T[1] - 273.15); }
    if (by === 'y') { title = `Share of ${this.gases[1] === 'burned' ? 'burned gas' : this.gases[1] || 'the second gas'}, %`; lo = '0'; hi = '100'; }
    if (by === 'k') { title = 'Turbulence (fluctuating speed), m/s'; lo = '0'; hi = num(R.k); }
    g.textAlign = 'left'; g.fillText(title, 0, 11); for (let i = 0; i < 128; i++) { g.fillStyle = map[i * 2]; g.fillRect((i / 128) * (w - 2), 17, (w - 2) / 128 + 0.8, 9); }
    g.fillStyle = '#a3adb0'; g.fillText(lo, 0, 40); g.textAlign = 'center'; g.fillText(mid, (w - 2) / 2, 40); g.textAlign = 'right'; g.fillText(hi, w - 2, 40);
  }
}
