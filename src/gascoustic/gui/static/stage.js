// The machine view: a stroboscope. It replays the latest captured cycle in slow motion.
import { MAPS, PROBE_DARK, QUANTITY, FONT, chipInk, fit, num } from './palette.js';

const FIELD = '#24282b', EDGE = '#8b9599', METAL = '#5c6569', METAL2 = '#3a4044', INK = '#e6eaea', INK2 = '#a3adb0';
const TAU = Math.PI * 2, RAD = Math.PI / 180, CYL = 0.075; // half width of a cylinder in the schematic

export class Stage {
  constructor(canvas, legend, tip, on) {
    Object.assign(this, { canvas, legend, tip, on, by: 'p', phase: 0, probes: [], cap: null, view: null, range: {}, drag: null });
    canvas.addEventListener('pointerdown', (e) => this.down(e));
    canvas.addEventListener('pointermove', (e) => this.move(e));
    canvas.addEventListener('pointerup', (e) => this.up(e));
    canvas.addEventListener('pointerleave', () => { this.hover = null; tip.hidden = true; });
    canvas.addEventListener('wheel', (e) => this.wheel(e), { passive: false });
    canvas.addEventListener('dblclick', () => this.reset());
  }

  // --- project -------------------------------------------------------------------------------
  setProject(p) {
    this.project = p; this.cap = null; this.range = {};
    this.engine = p.kind === 'engine';
    this.dscale = this.engine ? 1.4 : 1;
    this.half = p.meta?.rotors ? 0.16 : CYL; // this much around x = 0 keeps its shape when pipes are stretched
    this.nodeIndex = Object.fromEntries(p.nodes.map((n, i) => [n.id, i]));
    this.nodeById = Object.fromEntries(p.nodes.map((n) => [n.id, n]));
    this.pipes = p.pipes.filter((q) => q.path && q.path.length > 1).map((q) => this.shape(q));
    this.pipes.sort((a, b) => (b.outline || 0) - (a.outline || 0)); // shells below their cores
    this.pipeById = Object.fromEntries(this.pipes.map((q) => [q.id, q]));
    this.reset();
  }

  shape(q) { // stations along the path, with normals and half widths, in drawing units
    const P = q.path, cum = [0];
    for (let i = 1; i < P.length; i++) cum.push(cum[i - 1] + Math.hypot(P[i][0] - P[i - 1][0], P[i][1] - P[i - 1][1]));
    const L = cum[cum.length - 1] || 1, sub = q.n < 60 ? 2 : 1, m = q.n * sub, st = [];
    for (let j = 0; j <= m; j++) {
      const s = (j / m) * L;
      let k = 1;
      while (k < P.length - 1 && cum[k] < s) k++;
      const seg = cum[k] - cum[k - 1] || 1, f = (s - cum[k - 1]) / seg, a = P[k - 1], b = P[k];
      const x = a[0] + (b[0] - a[0]) * f, y = a[1] + (b[1] - a[1]) * f;
      const d = q.d, u = (j / m) * (d.length - 1), i = Math.min(Math.floor(u), d.length - 2);
      const w = q.outline || (q.channels > 1 ? Math.sqrt(q.channels) * d[0] : d[i] + (d[i + 1] - d[i]) * (u - i));
      st.push({ x, y, tx: (b[0] - a[0]) / seg, ty: (b[1] - a[1]) / seg, h: (w * this.dscale) / 2 });
    }
    for (let j = 1; j < m; j++) { // smooth the direction so bends have no kinks
      const a = st[j - 1], b = st[j + 1], l = Math.hypot(b.x - a.x, b.y - a.y) || 1;
      st[j].tx = (b.x - a.x) / l; st[j].ty = (b.y - a.y) / l;
    }
    return { ...q, st, sub, m, drawn: L };
  }

  bounds() {
    let a = Infinity, b = Infinity, c = -Infinity, d = -Infinity;
    const add = (x, y, r = 0) => { a = Math.min(a, x - r); b = Math.min(b, y - r); c = Math.max(c, x + r); d = Math.max(d, y + r); };
    for (const q of this.pipes) for (const s of q.st) add(s.x, s.y, s.h);
    for (const n of this.project.nodes) {
      if (!n.pos) continue;
      if (n.cyl) { add(n.pos[0], n.pos[1] - 0.06, 0.07); add(n.pos[0], n.pos[1] + (n.rotor ? 0.13 : 0.2), 0.05); if (n.rotor) add(n.pos[0], n.pos[1] - 0.13, 0.05); }
      else if (n.size) { add(n.pos[0] - n.size[0] / 2, n.pos[1] - n.size[1] / 2); add(n.pos[0] + n.size[0] / 2, n.pos[1] + n.size[1] / 2); }
    }
    for (const k of this.project.necks) { const n = this.nodeById[k.a]; if (n?.pos && n.size) add(n.pos[0], n.pos[1] - n.size[1] * 0.75); }
    return isFinite(a) ? [a, b, c, d] : [0, 0, 1, 1];
  }

  reset() { this.view = null; }

  layout(w, h) {
    if (this.view && this.view.w === w && this.view.h === h) return;
    const [a, b, c, d] = this.bounds(), top = 84, bot = 66, side = 34, W = w - 2 * side, H = h - top - bot;
    let s = Math.min(W / Math.max(c - a, 1e-6), H / Math.max(d - b, 1e-6)), k = 1;
    // an engine drawing is a schematic: spare width stretches the pipes, never the cylinders
    if (this.engine) k = Math.max(1, Math.min(1.9, (W / s - 2 * this.half) / Math.max(c - a - 2 * this.half, 1e-6)));
    this.view = { w, h, s, k, ox: 0, oy: top + H / 2 - (s * (b + d)) / 2 };
    this.view.ox = w / 2 - (this.X(a) + this.X(c)) / 2;
  }

  X(x) {
    const v = this.view, a = Math.abs(x);
    return v.ox + v.s * (a <= this.half || v.k === 1 ? x : Math.sign(x) * (this.half + (a - this.half) * v.k));
  }
  Y(y) { return this.view.oy + y * this.view.s; }

  // --- data ----------------------------------------------------------------------------------
  setCapture(c) {
    this.cap = c;
    const p0 = this.project.ambient.p, { data, cells, snaps, lo, hi } = c, abs = [], u = [], T = [];
    for (const q of this.pipes) for (let i = q.start; i < q.start + q.n; i += 2) for (let k = 0; k < snaps; k += 5) {
      const o = k * 4 * cells + i;
      abs.push(Math.abs(lo[0] + (data[o] / 65535) * (hi[0] - lo[0]) - p0));
      T.push(lo[1] + (data[o + cells] / 65535) * (hi[1] - lo[1]));
      u.push(Math.abs(lo[2] + (data[o + 2 * cells] / 65535) * (hi[2] - lo[2])));
    }
    const pct = (a, f) => (a.length ? a.sort((x, y) => x - y)[Math.floor(f * (a.length - 1))] : 1);
    const nodeSwing = () => { let m = 0; for (let k = 0; k < snaps; k++) for (let n = 0; n < c.nodes; n++) { const v = Math.abs(c.nodeData[k * 4 * c.nodes + n] - p0); if (!this.project.nodes[n].cyl) m = Math.max(m, v); } return m; };
    const want = { p: Math.max(abs.length ? pct(abs, 0.97) * 1.15 : nodeSwing(), 0.02), u: Math.max(pct(u, 0.97) * 1.1, 0.01), T: [Math.min(this.project.ambient.T, 293), Math.max(pct(T, 0.98), this.project.ambient.T + 25)] };
    const mix = (o, n) => (o == null ? n : o + (n - o) * 0.35); // glide, so colours do not flicker
    this.range = { p: mix(this.range.p, want.p), u: mix(this.range.u, want.u), T: [want.T[0], mix(this.range.T?.[1], want.T[1])] };
    this.drawLegend();
  }

  at(k) { // fractional snapshot index -> [k0, k1, f]
    const n = this.cap.snaps, x = this.phase * n, a = Math.floor(x) % n;
    return [a, this.cap.engine ? (a + 1) % n : Math.min(a + 1, n - 1), x - Math.floor(x)];
  }

  cell(q, i, [a, b, f]) {
    const c = this.cap, o = q * c.cells + i, s = 4 * c.cells;
    const v = c.data[a * s + o] * (1 - f) + c.data[b * s + o] * f;
    return c.lo[q] + (v / 65535) * (c.hi[q] - c.lo[q]);
  }

  node(q, n, [a, b, f]) {
    const c = this.cap, o = q * c.nodes + n, s = 4 * c.nodes;
    return c.nodeData[a * s + o] * (1 - f) + c.nodeData[b * s + o] * f;
  }

  colour(q, v, chamber = false) { // q: p, T, u, y
    const R = this.range;
    let t;
    if (q === 'p') {
      const p0 = this.project.ambient.p;
      t = chamber && v > p0 ? 0.5 + 0.5 * Math.min(Math.log(v / p0) / Math.log(70), 1) : 0.5 + (0.5 * (v - p0)) / R.p;
    } else if (q === 'u') t = 0.5 + (0.5 * v) / R.u;
    else if (q === 'T') t = (v - R.T[0]) / ((chamber ? 2700 : R.T[1]) - R.T[0]);
    else t = v;
    return MAPS[q][Math.max(0, Math.min(255, Math.round(t * 255)))];
  }

  crank() {
    if (!this.cap?.engine) return 0;
    const [a, b, f] = this.at(), c = this.cap.crank;
    let d = c[b] - c[a];
    if (d < -1000) d += 2160; else if (d < 0) d = 0;
    return c[a] + d * f;
  }

  // --- drawing -------------------------------------------------------------------------------
  draw() {
    const [g, w, h] = fit(this.canvas);
    g.fillStyle = FIELD; g.fillRect(0, 0, w, h);
    if (!this.project) return;
    this.layout(w, h);
    const k = this.cap ? this.at() : null, qi = { p: 0, T: 1, u: 2, y: 3 }[this.by];
    g.lineJoin = 'round';
    for (const n of this.project.nodes) if (n.kind === 1 && !n.cyl && n.size && n.pos) this.drawVolume(g, n, k);
    for (const q of this.pipes) this.drawPipe(g, q, k, qi);
    for (const n of this.project.nodes) if (n.cyl && !n.rotor) this.drawCylinder(g, n, k);
    const rotors = {};
    for (const n of this.project.nodes) if (n.rotor) (rotors[n.rotor] ||= []).push(n);
    for (const r of Object.values(rotors)) this.drawRotor(g, r, k);
    this.drawHoles(g);
    this.drawProbes(g);
    if (this.hover?.pipe) { // where a new probe would go
      const s = this.station(this.hover.pipe, this.hover.x);
      g.strokeStyle = INK; g.lineWidth = 1.5; g.beginPath();
      g.moveTo(this.X(s.x - s.ty * s.h) + s.ty * -5, this.Y(s.y + s.tx * s.h) + s.tx * 5); g.lineTo(this.X(s.x + s.ty * s.h) + s.ty * 5, this.Y(s.y - s.tx * s.h) - s.tx * 5); g.stroke();
    }
  }

  drawPipe(g, q, k, qi) {
    const st = q.st, s = this.view.s, P = st.map((a) => {
      const h = Math.max(a.h * s, 2.2), x = this.X(a.x), y = this.Y(a.y);
      return [x + a.ty * h, y - a.tx * h, x - a.ty * h, y + a.tx * h, a.tx, a.ty];
    });
    for (let j = 0; j < q.m; j++) {
      const a = P[j], b = P[j + 1], o = j === q.m - 1 ? 0 : 0.7;
      let col = MAPS.p[128];
      if (k) {
        const u = (j + 0.5) / q.sub - 0.5, i = Math.max(0, Math.min(q.n - 1, Math.floor(u))), i2 = Math.min(q.n - 1, Math.max(0, i + 1)), f = Math.max(0, Math.min(1, u - i));
        const v = this.cell(qi, q.start + i, k) * (1 - f) + this.cell(qi, q.start + i2, k) * f;
        col = this.colour(this.by, v);
      }
      g.fillStyle = col; g.beginPath();
      g.moveTo(a[0], a[1]); g.lineTo(b[0] + b[4] * o, b[1] + b[5] * o); g.lineTo(b[2] + b[4] * o, b[3] + b[5] * o); g.lineTo(a[2], a[3]); g.fill();
    }
    if (q.channels > 1) { // honeycomb: hint at the channels
      g.strokeStyle = 'rgba(36,40,43,.55)'; g.lineWidth = 1;
      for (let c = 1; c < 5; c++) { g.beginPath(); P.forEach((a, j) => { const x = a[0] + (a[2] - a[0]) * (c / 5), y = a[1] + (a[3] - a[1]) * (c / 5); j ? g.lineTo(x, y) : g.moveTo(x, y); }); g.stroke(); }
    }
    g.strokeStyle = EDGE; g.lineWidth = 1.3;
    if (q.id.endsWith('_core')) g.setLineDash([3, 3]); // perforated tube
    for (const e of [0, 2]) { g.beginPath(); P.forEach((a, j) => (j ? g.lineTo(a[e], a[e + 1]) : g.moveTo(a[e], a[e + 1]))); g.stroke(); }
    g.setLineDash([]);
    for (const [nid, a] of [[q.a, P[0]], [q.b, P[P.length - 1]]]) if (this.nodeById[nid]?.kind === 0) { // closed end
      g.lineWidth = 3; g.beginPath(); g.moveTo(a[0], a[1]); g.lineTo(a[2], a[3]); g.stroke();
    }
  }

  drawVolume(g, n, k) {
    const s = this.view.s, x = this.X(n.pos[0] - n.size[0] / 2), w = this.X(n.pos[0] + n.size[0] / 2) - x, h = n.size[1] * s, y = this.Y(n.pos[1]) - h / 2;
    const q = this.by === 'u' ? 'p' : this.by, i = this.nodeIndex[n.id];
    g.fillStyle = k && this.by !== 'u' ? this.colour(q, this.node({ p: 0, T: 1, y: 2 }[q], i, k)) : MAPS.p[128];
    g.beginPath(); g.roundRect(x, y, w, h, Math.min(w, h) * 0.12); g.fill();
    g.strokeStyle = EDGE; g.lineWidth = 1.3; g.stroke();
  }

  drawCylinder(g, n, k) {
    const s = this.view.s, m = this.project.meta, i = n.cyl - 1, X = this.X(n.pos[0]), Y = this.Y(n.pos[1]);
    const per = m.period || 720, ang = (((this.crank() - m.phases[i]) % per) + per) % per, a = ang * RAD;
    const r = m.stroke / 2, l = m.rod, pos = (r + l - r * Math.cos(a) - Math.sqrt(l * l - (r * Math.sin(a)) ** 2)) / m.stroke;
    const z = m.row ? m.row / 0.3 : 1, W = 2 * CYL * s, head = Y - 0.055 * s, travel = 0.095 * s * z, crown = head + 0.018 * s + pos * travel, skirt = 0.048 * s, base = head + (0.075 + 0.1 * z) * s;
    const q = this.by === 'u' ? 'p' : this.by, ni = this.nodeIndex[n.id];
    g.fillStyle = METAL2; g.fillRect(X - W / 2, head, W, base - head);
    g.fillStyle = k ? this.colour(q, this.node({ p: 0, T: 1, y: 2 }[q], ni, k), true) : MAPS.p[128];
    g.fillRect(X - W / 2, head, W, crown - head);
    // rod, crank, piston
    const cy = base + 0.022 * s, cr = 0.022 * s, px = X + Math.sin(a) * cr, py = cy - Math.cos(a) * cr;
    g.strokeStyle = METAL; g.lineWidth = Math.max(2, 0.011 * s); g.lineCap = 'round';
    g.beginPath(); g.moveTo(X, crown + skirt * 0.6); g.lineTo(px, py); g.stroke();
    g.fillStyle = METAL; g.beginPath(); g.arc(X, cy, cr * 1.35, 0, TAU); g.fill();
    g.fillStyle = INK2; g.beginPath(); g.arc(px, py, cr * 0.42, 0, TAU); g.fill();
    g.fillStyle = '#9aa4a8'; g.fillRect(X - W / 2 + 1.5, crown, W - 3, skirt);
    g.strokeStyle = METAL2; g.lineWidth = 1; for (const f of [0.22, 0.4]) { g.beginPath(); g.moveTo(X - W / 2 + 1.5, crown + skirt * f); g.lineTo(X + W / 2 - 1.5, crown + skirt * f); g.stroke(); }
    g.strokeStyle = EDGE; g.lineWidth = 1.6; g.beginPath(); g.moveTo(X - W / 2, base); g.lineTo(X - W / 2, head); g.lineTo(X + W / 2, head); g.lineTo(X + W / 2, base); g.stroke();
    // valves follow their timing
    if (m.timing?.ivo != null) {
      const lift = (o, c) => { let u = ang; if (c > per && u < c - per) u += per; const t = (u - o) / (c - o); return t > 0 && t < 1 ? Math.sin(Math.PI * t) ** 1.6 : 0; };
      const cam = this.cams || {};
      for (const [side, L] of [[-1, lift(m.timing.ivo + (cam.intake_cam || 0), m.timing.ivc + (cam.intake_cam || 0))], [1, lift(m.timing.evo + (cam.exhaust_cam || 0), m.timing.evc + (cam.exhaust_cam || 0))]]) {
        const x = X + side * W * 0.24, y = head + 2 + L * 0.02 * s;
        g.strokeStyle = INK; g.lineWidth = 1.6; g.lineCap = 'butt'; g.beginPath(); g.moveTo(x, head - 0.03 * s + L * 0.02 * s); g.lineTo(x, y); g.moveTo(x - W * 0.17, y); g.lineTo(x + W * 0.17, y); g.stroke();
      }
    }
    g.fillStyle = INK2; g.font = `500 ${Math.max(11, Math.min(15, 0.05 * s))}px ${FONT}`; g.textAlign = 'center'; g.textBaseline = 'alphabetic';
    if (m.cylinders > 1) { g.textAlign = 'right'; g.fillText(String(n.cyl), X - W / 2 - 5, head - 0.012 * s); }
  }

  drawRotor(g, faces, k) {
    const m = this.project.meta, s = this.view.s, n0 = faces[0], X = this.X(n0.pos[0]), Y = this.Y(n0.pos[1]), R = 0.145 * s, e = (m.eccentricity / m.radius) * R;
    const th = this.crank() - m.phases[n0.rotor - 1], housing = (b) => [X + R * Math.cos(b) + e * Math.cos(3 * b), Y + R * Math.sin(b) + e * Math.sin(3 * b)];
    // chamber centre: firing at the bottom, breathing at the top, turning anticlockwise on screen
    const centre = (90 - th / 3) * RAD, ex = X + e * Math.cos((90 - th) * RAD), ey = Y + e * Math.sin((90 - th) * RAD);
    const apex = (j) => { const b = centre + (60 + 120 * j) * RAD; return [ex + R * Math.cos(b), ey + R * Math.sin(b), b]; };
    const q = this.by === 'u' ? 'p' : this.by;
    for (const f of faces) {
      const mid = centre + (120 * f.face) * RAD, a0 = mid - 60 * RAD, a1 = mid + 60 * RAD; // face k lags by 360 deg = 120 deg of rotor
      g.fillStyle = k ? this.colour(q, this.node({ p: 0, T: 1, y: 2 }[q], this.nodeIndex[f.id], k), true) : MAPS.p[128];
      g.beginPath();
      for (let j = 0; j <= 24; j++) { const [x, y] = housing(a0 + ((a1 - a0) * j) / 24); j ? g.lineTo(x, y) : g.moveTo(x, y); }
      g.lineTo(ex, ey); g.fill();
    }
    g.fillStyle = '#8d979b'; g.beginPath();
    for (let j = 0; j < 3; j++) {
      const [x0, y0] = apex(j), [x1, y1, b1] = apex(j + 1), mb = b1 - 60 * RAD;
      j ? g.lineTo(x0, y0) : g.moveTo(x0, y0);
      g.quadraticCurveTo(ex + 0.92 * R * Math.cos(mb), ey + 0.92 * R * Math.sin(mb), x1, y1);
    }
    g.fill(); g.strokeStyle = METAL2; g.lineWidth = 1; g.stroke();
    g.fillStyle = METAL; g.beginPath(); g.arc(ex, ey, R * 0.3, 0, TAU); g.fill();
    g.fillStyle = FIELD; g.beginPath(); g.arc(X, Y, R * 0.12, 0, TAU); g.fill();
    g.strokeStyle = EDGE; g.lineWidth = 2; g.beginPath();
    for (let j = 0; j <= 90; j++) { const [x, y] = housing((j / 90) * TAU); j ? g.lineTo(x, y) : g.moveTo(x, y); }
    g.closePath(); g.stroke();
  }

  holes() { // tone holes, mouth holes and bottle necks, where they sit on the drawing
    return this.project.necks.filter((k) => this.nodeById[k.a]?.pos || this.nodeById[k.b]?.pos).map((k) => {
      const n = this.nodeById[k.a]?.pos ? this.nodeById[k.a] : this.nodeById[k.b], r = Math.sqrt(k.area / Math.PI);
      const pipe = this.pipes.find((q) => q.a === n.id || q.b === n.id), hw = n.size ? n.size[1] / 2 : pipe ? (pipe.a === n.id ? pipe.st[0].h : pipe.st[pipe.m].h) : r;
      return { ...k, x: n.pos[0], y: n.pos[1] - hw, r, volume: !!n.size };
    });
  }

  drawHoles(g) {
    const s = this.view.s;
    for (const k of this.holes()) {
      const x = this.X(k.x), y = this.Y(k.y), r = Math.max(k.r * s, 6), open = !k.control || (this.controls?.[k.control] ?? 1) > 0.5;
      g.strokeStyle = INK; g.lineWidth = 1.6;
      if (k.volume) { g.fillStyle = MAPS.p[128]; g.fillRect(x - r, y - r * 3.2, 2 * r, r * 3.2 + 1); g.beginPath(); g.moveTo(x - r, y); g.lineTo(x - r, y - r * 3.2); g.moveTo(x + r, y); g.lineTo(x + r, y - r * 3.2); g.strokeStyle = EDGE; g.stroke(); if (k.kind === 'jet') this.drawJet(g, x, y - r * 3.4, r); continue; }
      if (k.kind === 'jet') { g.fillStyle = FIELD; g.fillRect(x - r, y - 2, 2 * r, 4); this.drawJet(g, x, y - 5, r); continue; }
      if (!k.control) { g.fillStyle = FIELD; g.fillRect(x - r, y - 2, 2 * r, 4); continue; }
      g.fillStyle = open ? FIELD : INK2; g.beginPath(); g.ellipse(x, y - r * 0.9 - 3, r, r * 0.8, 0, 0, TAU); g.fill(); g.stroke();
    }
  }

  drawJet(g, x, y, r) { // the player's breath
    const blow = this.controls?.blow ?? 0;
    g.strokeStyle = INK; g.globalAlpha = Math.min(1, 0.25 + blow); g.lineWidth = 2; g.beginPath(); g.moveTo(x - r * 3.2, y - r * 1.6); g.lineTo(x + r * 0.7, y); g.stroke();
    g.beginPath(); g.moveTo(x + r * 0.7, y); g.lineTo(x + r * 0.05, y - r * 0.75); g.moveTo(x + r * 0.7, y); g.lineTo(x - r * 0.25, y + r * 0.1); g.stroke(); g.globalAlpha = 1;
  }

  station(id, x) {
    const q = this.pipeById[id];
    if (!q) return null;
    const u = (x / q.length) * q.m, i = Math.max(0, Math.min(q.m - 1, Math.floor(u))), f = u - i, a = q.st[i], b = q.st[i + 1];
    return { x: a.x + (b.x - a.x) * f, y: a.y + (b.y - a.y) * f, tx: a.tx, ty: a.ty, h: a.h + (b.h - a.h) * f };
  }

  marker(p) { // where the numbered probe marker sits
    if (p.pipe) { const s = this.station(p.pipe, p.x); return s && { ax: this.X(s.x), ay: this.Y(s.y), x: this.X(s.x), y: this.Y(s.y - s.h) - 21 }; }
    const n = this.nodeById[p.node];
    if (!n?.pos) return null;
    const dx = n.cyl ? -0.085 : 0, dy = n.cyl ? -0.035 : 0;
    if (!n.cyl && !n.size) { // a joint: sit on the wall of whatever pipe starts here
      const q = this.pipes.find((r) => r.a === n.id || r.b === n.id), h = q ? (q.a === n.id ? q.st[0] : q.st[q.m]).h : 0;
      return { ax: this.X(n.pos[0]), ay: this.Y(n.pos[1]), x: this.X(n.pos[0]), y: this.Y(n.pos[1] - h) - 21 };
    }
    return { ax: this.X(n.pos[0] + dx * 0.5), ay: this.Y(n.pos[1] + dy), x: this.X(n.pos[0] + dx), y: this.Y(n.pos[1] - (n.size ? n.size[1] / 2 : 0.05)) - 17 };
  }

  drawProbes(g) {
    this.marks = [];
    this.probes.forEach((p, i) => {
      const m = this.marker(p);
      if (!m) return;
      for (const o of this.marks) if (Math.hypot(o.x - m.x, o.y - m.y) < 22) m.y -= 23;
      const c = i < 8 ? PROBE_DARK[i] : METAL;
      g.strokeStyle = c; g.lineWidth = 2; g.beginPath(); g.moveTo(m.x, m.y); g.lineTo(m.ax, m.ay); g.stroke();
      g.fillStyle = c; g.beginPath(); g.arc(m.ax, m.ay, 3.5, 0, TAU); g.fill();
      g.beginPath(); g.arc(m.x, m.y, 12, 0, TAU); g.fillStyle = FIELD; g.fill();
      g.beginPath(); g.arc(m.x, m.y, 10, 0, TAU); g.fillStyle = c; g.fill();
      g.fillStyle = i < 8 ? chipInk(i) : '#fff'; g.font = `600 13px ${FONT}`; g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillText(String(i + 1), m.x, m.y + 0.5);
      this.marks.push({ ...m, id: p.id });
    });
  }

  drawLegend() {
    const [g, w] = fit(this.legend), map = MAPS[this.by], R = this.range, gases = this.project.gases;
    g.clearRect(0, 0, w, 60); g.font = `400 13px ${FONT}`; g.fillStyle = INK2; g.textBaseline = 'alphabetic';
    let title, lo, mid = '', hi;
    if (this.by === 'p') { const k = R.p >= 1000; title = `Pressure against ambient, ${k ? 'kPa' : 'Pa'}`; hi = '+' + num(R.p / (k ? 1000 : 1)); lo = '−' + num(R.p / (k ? 1000 : 1)); mid = '0'; }
    if (this.by === 'u') { title = 'Velocity along the pipe, m/s'; hi = '+' + num(R.u); lo = '−' + num(R.u); mid = '0'; }
    if (this.by === 'T') { title = 'Temperature, °C'; lo = num(R.T[0] - 273.15); hi = num(R.T[1] - 273.15); }
    if (this.by === 'y') { const nm = this.engine ? 'Burned gas' : gases[1] && gases[1] !== gases[0] ? `Share of ${gases[1]}` : 'Only one gas here'; title = `${nm}, %`; lo = '0'; hi = '100'; }
    g.textAlign = 'left'; g.fillText(title, 0, 11);
    for (let i = 0; i < 256; i++) { g.fillStyle = map[i]; g.fillRect((i / 256) * (w - 2), 17, (w - 2) / 256 + 0.8, 9); }
    g.fillStyle = INK2; g.fillText(lo, 0, 40); g.textAlign = 'center'; g.fillText(mid, (w - 2) / 2, 40); g.textAlign = 'right'; g.fillText(hi, w - 2, 40);
  }

  // --- pointer -------------------------------------------------------------------------------
  pick(e) {
    const r = this.canvas.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
    const mk = (this.marks || []).find((m) => Math.hypot(m.x - mx, m.y - my) < 14);
    const hole = this.view && this.holes().find((k) => k.control && Math.hypot(this.X(k.x) - mx, this.Y(k.y) - 9 - my) < Math.max(k.r * this.view.s, 6) + 9);
    let best = null;
    for (const q of this.pipes || []) for (let j = 0; j < q.m; j++) {
      const a = q.st[j], b = q.st[j + 1], ax = this.X(a.x), ay = this.Y(a.y), dx = this.X(b.x) - ax, dy = this.Y(b.y) - ay, L = dx * dx + dy * dy || 1;
      const f = Math.max(0, Math.min(1, ((mx - ax) * dx + (my - ay) * dy) / L)), d = Math.hypot(ax + dx * f - mx, ay + dy * f - my) - (a.h * this.view.s + 5);
      if (d < 0 && (!best || (q.outline || q.d[0]) < best.w)) best = { pipe: q.id, x: ((j + f) / q.m) * q.length, w: q.outline || q.d[0] };
    }
    let node = null;
    for (const n of this.project?.nodes || []) {
      if (!n.pos) continue;
      const w = n.rotor ? 0.3 : n.cyl ? 2 * CYL : n.size?.[0], h = n.rotor ? 0.26 : n.cyl ? 0.2 : n.size?.[1], cy = n.cyl && !n.rotor ? n.pos[1] + 0.05 : n.pos[1];
      if (w && mx > this.X(n.pos[0] - w / 2) && mx < this.X(n.pos[0] + w / 2) && Math.abs(this.Y(cy) - my) < (h / 2) * this.view.s) node = n.id;
    }
    return { mx, my, mark: mk?.id, hole, pipe: best?.pipe, x: best?.x, node };
  }

  down(e) {
    if (!this.project || !this.view) return;
    const h = this.pick(e);
    this.canvas.setPointerCapture(e.pointerId);
    this.drag = { ...h, sx: h.mx, sy: h.my, ox: this.view.ox, oy: this.view.oy, moved: false };
  }

  move(e) {
    if (!this.project || !this.view) return;
    const h = this.pick(e), d = this.drag;
    if (d) {
      if (Math.hypot(h.mx - d.sx, h.my - d.sy) > 4) d.moved = true;
      if (d.mark && d.moved) { if (h.pipe) { const p = this.probes.find((q) => q.id === d.mark); if (p) { p.pipe = h.pipe; p.x = h.x; p.node = null; d.to = h; } } this.tip.hidden = true; return; }
      if (d.moved) { this.view.ox = d.ox + h.mx - d.sx; this.view.oy = d.oy + h.my - d.sy; }
    }
    this.hover = d ? null : h.mark || h.hole ? null : h;
    this.canvas.style.cursor = h.mark ? 'grab' : h.pipe || h.node || h.hole ? 'pointer' : 'default';
    this.showTip(h, d);
  }

  up() {
    const d = this.drag;
    this.drag = null;
    if (!d) return;
    if (d.mark && d.moved) { if (d.to) this.on.moveProbe(d.mark, d.to.pipe, d.to.x); return; }
    if (d.moved) return;
    if (d.hole) this.on.toggleHole(d.hole.control);
    else if (d.pipe || d.node) this.on.pick(d);
    else this.on.pick(null);
  }

  wheel(e) {
    if (!this.view) return;
    e.preventDefault();
    const r = this.canvas.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top, f = Math.exp(-e.deltaY * 0.0014), v = this.view;
    const s = Math.max(10, Math.min(60000, v.s * f)), q = s / v.s;
    v.ox = x - (x - v.ox) * q; v.oy = y - (y - v.oy) * q; v.s = s;
  }

  showTip(h, d) {
    const t = this.tip;
    if (d || !this.cap || (!h.pipe && !h.node && !h.mark) || h.mark) { t.hidden = true; return; }
    const k = this.at(), rows = [];
    if (h.pipe) {
      const q = this.pipeById[h.pipe], i = q.start + Math.max(0, Math.min(q.n - 1, Math.floor((h.x / q.length) * q.n)));
      rows.push([`${q.id}, ${Math.round(h.x * 1000)} mm`], ['Pressure', `${num(this.cell(0, i, k) / 1000)} kPa`], ['Temperature', `${num(this.cell(1, i, k) - 273.15)} °C`], ['Velocity', `${num(this.cell(2, i, k))} m/s`]);
    } else {
      const i = this.nodeIndex[h.node], p = this.node(0, i, k);
      rows.push([h.node], ['Pressure', p > 6e5 ? `${num(p / 1e5)} bar` : `${num(p / 1000)} kPa`], ['Temperature', `${num(this.node(1, i, k) - 273.15)} °C`], ['Volume', `${num(this.node(3, i, k) * 1e6)} cc`]);
    }
    t.replaceChildren(...rows.map((r) => { const e = document.createElement('div'); if (r.length === 1) e.textContent = r[0]; else { const b = document.createElement('b'); b.textContent = r[1]; e.append(b, ' ', r[0].toLowerCase()); } return e; }));
    t.hidden = false;
    const w = t.offsetWidth, hh = t.offsetHeight;
    t.style.left = `${Math.min(h.mx + 16, this.view.w - w - 8)}px`; t.style.top = `${Math.max(8, Math.min(h.my + 16, this.view.h - hh - 8))}px`;
  }
}
export { QUANTITY };
