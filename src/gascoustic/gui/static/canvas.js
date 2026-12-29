// The drawing board: shows the model, lets the user drag, dock and connect parts. Two layers lie on top of
// each other: `low` holds the gas in colour and everything that moves (at most 20 pictures per second), with
// the outlines `mid` over it, which are kept aside and drawn again only after a change; `top` holds the
// selection, handles, probes and whatever is being dragged.
import { FONT, PROBE_DARK, chipInk } from './palette.js';
import { box, corners as corners2, direction, nearestOnRoute, nearestOnStrip, onStrip, pointAt, ribbon, sizeOf, toLocal, toWorld, GRID } from './route.js';
import { DARK, context, paint } from './symbols.js';
import { boreAt, firstPipe, judge, makeRef, nameIn, parseRef } from './model.js';

const FIELD = DARK.field, INK = DARK.ink, EDGE = DARK.line, SOFT = DARK.soft, TAU = Math.PI * 2, BAD = '#ff8a7a', LIVE_MS = 50;
const near = (a, b, d) => Math.abs(a - b) < d, round = (v, g = GRID) => Math.round(v / g) * g;
export const drawnWidth = (d) => Math.max(5, Math.min(42, 70 * Math.sqrt(Math.max(d, 1e-5))));

export class Bench {
  constructor(root, doc, live, on) {
    Object.assign(this, { root, doc, live, on, view: { x: 0, y: 0, k: 1 }, sel: new Set(), hover: null, act: null, tool: 'select', probes: [], values: {}, notes: new Map(), names: 'auto', pointers: new Map(), clip: null, frozen: false, off: false, lastLive: 0, dirty: { low: true, mid: true, top: true } });
    [this.low, this.mid, this.top] = ['low', 'mid', 'top'].map((c) => { const e = document.createElement('canvas'); e.className = `layer ${c}`; if (c !== 'mid') root.append(e); return e; }); this.top.tabIndex = 0; this.top.setAttribute('aria-label', 'Drawing board. Tab walks through the parts, arrow keys move them, Delete removes them.');
    const t = this.top, h = (k, fn, o) => t.addEventListener(k, (e) => { if (!this.off) fn.call(this, e); }, o);
    h('pointerdown', this.down); h('pointermove', this.move); h('pointerup', this.up); h('pointercancel', () => this.escape()); h('pointerleave', () => { if (!this.act) { this.hover = null; this.redraw('top'); this.on.tip(null); } });
    h('wheel', this.wheel, { passive: false }); h('dblclick', this.double); h('contextmenu', (e) => { e.preventDefault(); }); h('keydown', this.key); h('keyup', (e) => { if (e.key === ' ') this.space = false; });
    new ResizeObserver(() => this.resize()).observe(root); this.resize();
    doc.on('change', () => this.prune()); doc.on('load', () => { this.sel.clear(); this.wantFit = true; this.on.select(); });
  }
  redraw(...l) { for (const k of l.length ? l : ['low', 'mid', 'top']) this.dirty[k] = true; }
  prune() { for (const id of [...this.sel]) if (!this.exists(id)) this.sel.delete(id); this.live.spots = null; this.redraw(); }
  exists(id) { const [k, n] = id.split(':'); return k === 'link' ? !!this.doc.model.links[n] : k === 'note' ? !!this.doc.model.comments[n] : !!this.doc.kind(id); }

  // --- view ---------------------------------------------------------------------------------------------
  resize() { this.w = Math.max(1, this.root.clientWidth); this.h = Math.max(1, this.root.clientHeight); this.d = Math.min(window.devicePixelRatio || 1, 2); for (const c of [this.low, this.mid, this.top]) { c.width = Math.round(this.w * this.d); c.height = Math.round(this.h * this.d); } if (this.fitted) this.fit(); this.redraw(); }
  fit(ids) {
    const b = this.doc.bounds(ids); this.fitted = !ids; const pad = { l: 40, r: 40, t: 62, b: 70 }; if (!b) { this.view = { k: 1, x: -this.w / 2, y: -this.h / 2 }; this.redraw(); this.on.view(); return; }
    const w = Math.max(b[2] - b[0], 60), h = Math.max(b[3] - b[1], 60), k = Math.max(0.12, Math.min(ids ? 2.2 : 1.35, (this.w - pad.l - pad.r) / w, (this.h - pad.t - pad.b) / h));
    this.view = { k, x: (b[0] + b[2]) / 2 - (this.w + pad.l - pad.r) / 2 / k, y: (b[1] + b[3]) / 2 - (this.h + pad.t - pad.b) / 2 / k }; this.redraw(); this.on.view();
  }
  zoom(f, sx = this.w / 2, sy = this.h / 2) { const v = this.view, k = Math.max(0.08, Math.min(8, v.k * f)); v.x += sx / v.k - sx / k; v.y += sy / v.k - sy / k; v.k = k; this.fitted = false; this.redraw(); this.on.view(); }
  pan(dx, dy) { this.view.x -= dx / this.view.k; this.view.y -= dy / this.view.k; this.fitted = false; this.redraw(); this.on.view(); }
  show(id) { const b = this.doc.bounds(new Set([id])); if (!b) return; const { x, y, k } = this.view, m = 40 / k; if (b[0] < x + m || b[1] < y + m || b[2] > x + this.w / k - m || b[3] > y + this.h / k - m) { this.view.x = (b[0] + b[2]) / 2 - this.w / 2 / k; this.view.y = (b[1] + b[3]) / 2 - this.h / 2 / k; this.fitted = false; } this.redraw(); this.on.view(); }
  world(e) { const r = this.top.getBoundingClientRect(); return [this.view.x + (e.clientX - r.left) / this.view.k, this.view.y + (e.clientY - r.top) / this.view.k]; }
  screen(x, y) { return [(x - this.view.x) * this.view.k, (y - this.view.y) * this.view.k]; }
  centre() { return [round(this.view.x + this.w / 2 / this.view.k), round(this.view.y + this.h / 2 / this.view.k)]; }
  select(ids, more = false) { if (!more) this.sel.clear(); for (const i of ids) more && this.sel.has(i) && ids.length === 1 ? this.sel.delete(i) : this.sel.add(i); this.redraw('top'); this.on.select(); }

  // --- one picture; called for every picture of the screen, works only when there is something to do -----------
  tick(now) {
    if (this.off) return; if ((this.act || this.dirty.mid) && now - (this.lastStep || 0) < 14) return; this.lastStep = now; // 60 steps per second are plenty for the board; the graphs come first
    this.catchUp(); if (this.wantFit && this.w > 40) { this.wantFit = false; this.fit(); }
    const D = this.dirty; if (D.mid) { D.mid = false; D.low = true; this.drawMid(); }
    if (D.low || (this.live.cap && !this.frozen && now - this.lastLive >= LIVE_MS)) { D.low = false; this.lastLive = now; this.live.step(); this.drawLow(); }
    if (D.top) { D.top = false; this.drawTop(); }
  }
  pen(c, clear) { const g = c.getContext('2d'), { x, y, k } = this.view, d = this.d; g.setTransform(1, 0, 0, 1, 0, 0); if (clear) g.clearRect(0, 0, c.width, c.height); else { g.fillStyle = FIELD; g.fillRect(0, 0, c.width, c.height); } g.setTransform(k * d, 0, 0, k * d, -x * k * d, -y * k * d); return g; }
  seen(b, m = 30) { const v = this.view; return b[2] > v.x - m && b[3] > v.y - m && b[0] < v.x + this.w / v.k + m && b[1] < v.y + this.h / v.k + m; }
  order() { return this.doc.memo('order', () => Object.keys(this.doc.model.parts).map((id) => { const [w, h] = sizeOf(this.doc.type(id), this.doc.model.parts[id]); return [id, w * h]; }).sort((a, b) => b[1] - a[1]).map(([id]) => id)); }
  floats(id) { return this.act?.float?.has(id); }

  width(id) { // drawn width along a pipe, as a function of the share of its length
    return this.doc.memo(`w|${id}`, () => {
      const q = this.doc.model.pipes[id], v = (k) => this.doc.value(id, k), m = Math.sqrt(Math.max(1, v('channels') || 1)), P = Array.isArray(q.profile) ? q.profile.map((r) => (Array.isArray(r) ? r : [r.x, r.d]).map(parseFloat)).filter((r) => r.every(isFinite)) : null;
      if (P?.length > 1) { const L = P.at(-1)[0] || 1; return (f) => { const x = f * L; let i = 1; while (i < P.length - 1 && P[i][0] < x) i++; const a = P[i - 1], b = P[i], t = Math.max(0, Math.min(1, (x - a[0]) / (b[0] - a[0] || 1))); return drawnWidth(((a[1] + (b[1] - a[1]) * t) / 1000) * m); }; }
      const a = drawnWidth((v('diameter') || 0.05) * m), b = v('diameter_end') ? drawnWidth(v('diameter_end') * m) : a; return a === b ? () => a : (f) => a + (b - a) * f;
    });
  }
  shell(id) { return this.doc.memo(`s|${id}`, () => { const r = this.doc.route(id), L = r.length, n = Math.max(2, Math.min(80, Math.round(L / 9))); return ribbon(r, this.width(id), Array.from({ length: n + 1 }, (_, i) => (i / n) * L)); }); }

  drawLow() { // the gas
    const g = this.pen(this.low), m = this.doc.model, k = this.view.k; this.grid(g);
    for (const id of Object.keys(m.pipes)) if (!this.floats(id)) this.gasOfPipe(g, id, this.live.pipe(id));
    for (const id of this.order()) if (!this.floats(id)) this.gasOfPart(g, id, true);
    g.setTransform(1, 0, 0, 1, 0, 0); g.drawImage(this.mid, 0, 0); if (k && this.on.legend) this.on.legend();
  }
  grid(g) {
    const { x, y, k } = this.view; let s = 10; while (s * k < 15) s *= s === 10 || s === 100 ? 5 : 2; g.fillStyle = '#33393c'; const r = 0.9 / k; const x1 = x + this.w / k, y1 = y + this.h / k; g.beginPath(); for (let u = Math.floor(x / s) * s; u < x1; u += s) for (let v = Math.floor(y / s) * s; v < y1; v += s) g.rect(u - r, v - r, 2 * r, 2 * r); g.fill();
  }
  gasOfPipe(g, id, b) {
    const S = this.shell(id), n = S.length, L = this.doc.route(id).length; if (!this.seen(this.reach(id))) return;
    if (!b) { g.fillStyle = DARK.gas; g.beginPath(); for (let i = 0; i < n; i++) g.lineTo(S[i][0], S[i][1]); for (let i = n - 1; i >= 0; i--) g.lineTo(S[i][2], S[i][3]); g.fill(); return; }
    const o = 0.7 / this.view.k;
    for (let i = 0; i < n - 1; i++) { const a = S[i], c = S[i + 1], col = this.live.pipeColour(b, (a[4] + c[4]) / 2 / L); if (!col) continue; const ux = c[0] - a[0] + c[2] - a[2], uy = c[1] - a[1] + c[3] - a[3], l = Math.hypot(ux, uy) || 1, ox = i < n - 2 ? (ux / l) * o : 0, oy = i < n - 2 ? (uy / l) * o : 0; g.fillStyle = col; g.beginPath(); g.moveTo(a[0], a[1]); g.lineTo(c[0] + ox, c[1] + oy); g.lineTo(c[2] + ox, c[3] + oy); g.lineTo(a[2], a[3]); g.fill(); }
  }
  reach(id) { return this.doc.memo(`b|${id}`, () => { const r = this.doc.route(id); return [Math.min(...r.x) - 20, Math.min(...r.y) - 20, Math.max(...r.x) + 20, Math.max(...r.y) + 20]; }); }
  into(g, p) { g.save(); g.translate(p.at[0], p.at[1]); g.rotate(((p.turn || 0) * Math.PI) / 180); if (p.flip) g.scale(-1, 1); }
  ctx(id, run) { const p = this.doc.model.parts[id], t = this.doc.type(id), c = context(t, p, DARK, run ? this.live.of(id, t) : null, (k) => this.doc.value(id, k)); if (run) Object.assign(c, this.live.motion(id)); if (c.lift == null && t.id === 'flap') c.lift = this.doc.value(id, 'open'); if (t.id === 'knob') { const lo = this.doc.value(id, 'lo'), hi = this.doc.value(id, 'hi'); c.level = (this.doc.value(id, 'value') - lo) / (hi - lo || 1); } c.used = (q) => q === 'in' || q === 'out' || this.doc.taken(id, q).length > 0; return c; }
  gasOfPart(g, id, run) {
    const p = this.doc.model.parts[id], t = this.doc.type(id); if (!this.seen(box(t, p))) return; const [w, h] = sizeOf(t, p); this.into(g, p);
    if (!this.mounted(id)) { g.fillStyle = FIELD; g.fillRect(-w / 2 + 0.5, -h / 2 + 0.5, w - 1, h - 1); } paint(g, p.type, this.ctx(id, run), 'gas'); g.restore();
  }

  drawMid() { // outlines
    const g = this.pen(this.mid, true), m = this.doc.model; g.lineJoin = 'round';
    m.links.forEach((l, i) => { if (!l.some((r) => this.floats(nameIn(r)))) this.wire(g, l, i); });
    for (const id of Object.keys(m.pipes)) if (!this.floats(id)) this.wallsOf(g, id);
    for (const id of this.order()) if (!this.floats(id)) this.artOf(g, id);
    for (const c of m.comments) this.comment(g, c); this.labels(g); this.badges(g);
  }
  mounted(id) { const s = this.doc.hostOf(id); return !!s && this.doc.port(id, s.port)?.kind === 'mount'; } // sits in a wall, which stays visible around it
  artOf(g, id) {
    const p = this.doc.model.parts[id], t = this.doc.type(id), b = box(t, p); if (!this.seen(b)) return; const [w, h] = sizeOf(t, p); this.into(g, p);
    if (!this.mounted(id)) { g.save(); g.globalCompositeOperation = 'destination-out'; g.fillRect(-w / 2 + 1.5, -h / 2 + 1.5, w - 3, h - 3); g.restore(); } paint(g, p.type, this.ctx(id, false), 'art');
    g.restore(); for (const q of t.ports) if (!q.strip && !this.doc.taken(id, q.id).length && this.view.k > 0.4 && t.id !== 'junction') this.port(g, p, t, q, 2.7, DARK.soft, FIELD);
  }
  port(g, p, t, q, r, line, fill) { // the shape tells the kind: ring gas, square shaft, triangle signal, diamond mount
    const [x, y] = toWorld(p, q.at[0], q.at[1]), [dx, dy] = direction(p, q.dir); g.lineWidth = Math.max(1.3, 1.2 / this.view.k); g.strokeStyle = line; g.fillStyle = fill; g.beginPath();
    if (q.kind === 'shaft') g.rect(x - r, y - r, 2 * r, 2 * r); else if (q.kind === 'mount') { g.moveTo(x, y - r * 1.3); g.lineTo(x + r * 1.3, y); g.lineTo(x, y + r * 1.3); g.lineTo(x - r * 1.3, y); g.closePath(); }
    else if (q.kind === 'signal') { const s = q.io === 'in' ? -1 : 1, a = r * 1.35; g.moveTo(x + dx * a * s, y + dy * a * s); g.lineTo(x - dx * a * 0.7 * s - dy * a, y - dy * a * 0.7 * s + dx * a); g.lineTo(x - dx * a * 0.7 * s + dy * a, y - dy * a * 0.7 * s - dx * a); g.closePath(); } else g.arc(x, y, r, 0, TAU); g.fill(); g.stroke();
  }
  wallsOf(g, id) {
    if (!this.seen(this.reach(id))) return; const S = this.shell(id), n = S.length, q = this.doc.model.pipes[id]; g.strokeStyle = EDGE; g.lineWidth = 1.5; g.beginPath(); S.forEach((s, i) => (i ? g.lineTo(s[0], s[1]) : g.moveTo(s[0], s[1]))); S.forEach((s, i) => (i ? g.lineTo(s[2], s[3]) : g.moveTo(s[2], s[3]))); g.stroke();
    g.lineWidth = 2.6; for (const [e, s, t] of [[q.from, S[0], S[1]], [q.to, S[n - 1], S[n - 2]]]) {
      const r = parseRef(e), l = Math.hypot(s[0] - s[2], s[1] - s[3]) || 1, ex = ((s[0] - s[2]) / l) * 3, ey = ((s[1] - s[3]) / l) * 3; if (!r.free) { if (this.doc.type(r.part)?.id !== 'junction') { g.beginPath(); g.moveTo(s[0] + ex, s[1] + ey); g.lineTo(s[2] - ex, s[3] - ey); g.stroke(); } continue; }
      const cx = (s[0] + s[2]) / 2, cy = (s[1] + s[3]) / 2, a = Math.atan2(cy - (t[1] + t[3]) / 2, cx - (t[0] + t[2]) / 2); g.lineWidth = 1.2; g.strokeStyle = SOFT; for (const R of [9, 15]) { g.beginPath(); g.arc(cx + Math.cos(a) * (l / 2 - 6), cy + Math.sin(a) * (l / 2 - 6), R, a - 0.7, a + 0.7); g.stroke(); } g.lineWidth = 2.6; g.strokeStyle = EDGE; // open to the air
    }
    if (q.packing || (this.doc.value(id, 'channels') || 1) > 3) { g.lineWidth = 0.9; g.strokeStyle = 'rgba(36,40,43,.6)'; for (const f of [0.25, 0.5, 0.75]) { g.beginPath(); S.forEach((s, i) => { const x = s[0] + (s[2] - s[0]) * f, y = s[1] + (s[3] - s[1]) * f; i ? g.lineTo(x, y) : g.moveTo(x, y); }); g.stroke(); } }
  }
  wireWay(l) { // corner points of a shaft or signal wire
    const a = this.doc.where(l[0], this.doc.rough(l[1])), b = this.doc.where(l[1], this.doc.rough(l[0])); if (!a || !b) return null; const h = (e) => Math.abs(e.dx) > Math.abs(e.dy);
    if (near(a.x, b.x, 0.6) || near(a.y, b.y, 0.6)) return [[a.x, a.y], [b.x, b.y]]; const o = 16, p = [a.x + a.dx * o, a.y + a.dy * o], q = [b.x + b.dx * o, b.y + b.dy * o];
    const mid = h(a) && h(b) ? [[(p[0] + q[0]) / 2, p[1]], [(p[0] + q[0]) / 2, q[1]]] : !h(a) && !h(b) ? [[p[0], (p[1] + q[1]) / 2], [q[0], (p[1] + q[1]) / 2]] : h(a) ? [[q[0], p[1]]] : [[p[0], q[1]]]; return [[a.x, a.y], p, ...mid, q, [b.x, b.y]];
  }
  apart(l) { // two gas ports joined directly although they do not touch on the drawing
    if (this.doc.portKind(l[0]) !== 'gas' || this.doc.portKind(l[1]) !== 'gas') return false; const a = this.doc.where(l[0], this.doc.rough(l[1])), b = this.doc.where(l[1], this.doc.rough(l[0])); return !!a && !!b && Math.hypot(a.x - b.x, a.y - b.y) > 14;
  }
  wire(g, l, i, lit) {
    const kind = this.doc.portKind(l[0]) === 'signal' || this.doc.portKind(l[1]) === 'signal' ? 'signal' : this.doc.portKind(l[0]) === 'shaft' ? 'shaft' : this.apart(l) ? 'gas' : null; if (!kind) return; const P = this.wireWay(l); if (!P) return;
    const path = () => { g.beginPath(); P.forEach((p, j) => (j ? g.lineTo(p[0], p[1]) : g.moveTo(p[0], p[1]))); g.stroke(); }; g.lineJoin = 'round';
    if (kind === 'gas') { g.strokeStyle = lit ? INK : DARK.metal2; g.lineWidth = 9; path(); g.strokeStyle = FIELD; g.lineWidth = 6; path(); g.strokeStyle = lit ? INK : DARK.metal2; g.lineWidth = 1.2; g.setLineDash([2, 5]); path(); g.setLineDash([]); } // joined without a pipe: no length, no volume
    else if (kind === 'shaft') { g.strokeStyle = lit ? INK : SOFT; g.lineWidth = 7; path(); g.strokeStyle = FIELD; g.lineWidth = 4.2; path(); g.strokeStyle = DARK.metal2; g.lineWidth = 1; path(); }
    else { g.strokeStyle = lit ? INK : DARK.light; g.lineWidth = lit ? 2.2 : 1.3; g.setLineDash([5, 3.5]); path(); g.setLineDash([]); }
  }
  labels(g) {
    const k = this.view.k; if (this.names === 'none' || k < 0.42) return; const f = Math.max(9.5, Math.min(15, 12.5 * Math.sqrt(k))) / k; g.font = `500 ${f}px ${FONT}`; g.textBaseline = 'top'; g.textAlign = 'center';
    for (const id of this.order()) {
      const p = this.doc.model.parts[id], t = this.doc.type(id), [w, h] = sizeOf(t, p), small = w * h < 3300 || t.id === 'junction'; if (!p.label && small && this.names !== 'all') continue; if (this.floats(id)) continue;
      const b = box(t, p); if (!this.seen(b)) continue; const s = p.label || id; let y = b[3] + 3 / k; if (t.id === 'volume' && h > 60) y = p.at[1] - f / 2; const u = g.measureText(s).width / 2 + 3 / k; if (t.id !== 'volume') { g.fillStyle = 'rgba(36,40,43,.78)'; g.fillRect((b[0] + b[2]) / 2 - u, y - 1 / k, 2 * u, f * 1.1); } g.fillStyle = p.label ? '#cdd5d7' : '#8f9a9e'; g.fillText(s, (b[0] + b[2]) / 2, y);
    }
    if (this.names === 'all') for (const id of Object.keys(this.doc.model.pipes)) { const r = this.doc.route(id), q = pointAt(r, r.length / 2), s = this.doc.name(id), u = g.measureText(s).width / 2 + 3 / k; g.fillStyle = 'rgba(36,40,43,.82)'; g.fillRect(q.x - u, q.y - f / 2, 2 * u, f * 1.05); g.fillStyle = '#a3adb0'; g.fillText(s, q.x, q.y - f / 2); }
  }
  badges(g) { // parts with a problem
    const k = this.view.k, r = 7.5 / k; for (const [id, lvl] of this.notes) { if (lvl === 'info' || !this.doc.kind(id)) continue; const b = this.doc.model.parts[id] ? box(this.doc.type(id), this.doc.model.parts[id]) : null; let x, y; if (b) { x = b[2]; y = b[1]; } else { const q = this.doc.route(id), p = pointAt(q, q.length / 2); x = p.x; y = p.y; } g.fillStyle = lvl === 'error' ? BAD : INK; g.strokeStyle = FIELD; g.lineWidth = 2 / k; g.beginPath(); if (lvl === 'error') g.arc(x, y, r, 0, TAU); else { g.moveTo(x, y - r * 1.15); g.lineTo(x + r * 1.15, y + r * 0.85); g.lineTo(x - r * 1.15, y + r * 0.85); g.closePath(); } g.stroke(); g.fill(); g.fillStyle = FIELD; g.font = `600 ${11 / k}px ${FONT}`; g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillText('!', x, y + (lvl === 'error' ? 0.6 : 1.4) / k); }
  }
  comment(g, c) { const lines = String(c.text || '').split('\n'); g.font = `400 14px ${FONT}`; const w = Math.max(40, ...lines.map((s) => g.measureText(s).width)) + 16, h = lines.length * 18 + 10; c.box = undefined; this.sizes ||= new WeakMap(); this.sizes.set(c, [w, h]); g.fillStyle = 'rgba(230,234,234,.09)'; g.strokeStyle = '#4a5459'; g.lineWidth = 1; g.beginPath(); g.roundRect(c.at[0], c.at[1], w, h, 3); g.fill(); g.stroke(); g.fillStyle = '#cdd5d7'; g.textAlign = 'left'; g.textBaseline = 'top'; lines.forEach((s, i) => g.fillText(s, c.at[0] + 8, c.at[1] + 7 + i * 18)); }

  drawTop() {
    const g = this.pen(this.top, true), k = this.view.k, a = this.act, m = this.doc.model; g.lineJoin = 'round';
    if (a?.float) { // whatever moves is drawn here, so that the other layers can rest
      m.links.forEach((l, i) => { if (l.some((r) => a.float.has(nameIn(r)))) this.wire(g, l, i); });
      for (const id of a.float) if (m.pipes[id]) { this.gasOfPipe(g, id, null); this.wallsOf(g, id); } for (const id of this.order()) if (a.float.has(id)) { this.gasOfPart(g, id, false); this.artOf(g, id); }
    }
    if (a?.line) for (const L of a.line) { g.strokeStyle = 'rgba(230,234,234,.45)'; g.lineWidth = 1 / k; g.setLineDash([4 / k, 4 / k]); g.beginPath(); g.moveTo(L[0], L[1]); g.lineTo(L[2], L[3]); g.stroke(); g.setLineDash([]); }
    for (const id of this.sel) this.outline(g, id, true); if (this.hover && !a && !this.sel.has(this.hover.id)) this.outline(g, this.hover.id, false);
    if (!a || a.type === 'connect') { const ids = new Set(a ? [] : this.tool === 'connect' ? Object.keys(m.parts) : [...this.sel, this.hover?.id].filter((i) => m.parts[i])); if (ids.size < 60 || this.tool === 'connect') for (const id of ids) this.handles(g, id, this.hover?.port && this.hover.id === id ? this.hover : null); }
    if (!a) for (const id of this.sel) if (m.pipes[id] && this.sel.size === 1) this.bends(g, id); if (a?.type === 'connect') this.drawConnect(g, a); if (a?.dock) this.drawDock(g, a);
    if (a?.type === 'marquee') { g.fillStyle = 'rgba(230,234,234,.08)'; g.strokeStyle = INK; g.lineWidth = 1 / k; const [x0, y0, x1, y1] = a.box; g.fillRect(x0, y0, x1 - x0, y1 - y0); g.strokeRect(x0, y0, x1 - x0, y1 - y0); }
    if (this.sel.size === 1 && !a) { const id = [...this.sel][0], p = m.parts[id]; if (p && this.doc.type(id).resizable) for (const [x, y] of this.corners(id)) { g.fillStyle = FIELD; g.strokeStyle = INK; g.lineWidth = 1.5 / k; const r = 4 / k; g.fillRect(x - r, y - r, 2 * r, 2 * r); g.strokeRect(x - r, y - r, 2 * r, 2 * r); } }
    if (this.tool === 'probe' && this.hover && !a) this.probeGhost(g); this.markers(g); if (a?.note) this.say(g, a.note, a.at[0], a.at[1], a.bad);
  }
  outline(g, id, strong) {
    const k = this.view.k, m = this.doc.model, [kind, n] = id.split(':'); g.strokeStyle = strong ? INK : 'rgba(230,234,234,.5)'; g.lineWidth = (strong ? 1.8 : 1.2) / k;
    if (m.parts[id]) { const b = box(this.doc.type(id), m.parts[id]), o = 4 / k; g.beginPath(); g.roundRect(b[0] - o, b[1] - o, b[2] - b[0] + 2 * o, b[3] - b[1] + 2 * o, 4 / k); if (strong) g.setLineDash([]); g.stroke(); }
    else if (m.pipes[id]) { const S = this.shell(id), o = 3.2 / k; g.beginPath(); for (const [i, j, s] of [[0, 1, 1], [2, 3, -1]]) S.forEach((p, q) => { const l = Math.hypot(p[0] - p[2], p[1] - p[3]) || 1, x = p[i] + ((p[0] - p[2]) / l) * o * s, y = p[j] + ((p[1] - p[3]) / l) * o * s; q ? g.lineTo(x, y) : g.moveTo(x, y); }); g.stroke(); }
    else if (kind === 'link' && m.links[n]) this.wire(g, m.links[n], +n, true); else if (kind === 'note' && m.comments[n]) { const c = m.comments[n], [w, h] = this.sizes?.get(c) || [100, 30]; g.strokeRect(c.at[0] - 3 / k, c.at[1] - 3 / k, w + 6 / k, h + 6 / k); }
  }
  handles(g, id, hot) {
    const p = this.doc.model.parts[id], t = this.doc.type(id), k = this.view.k; if (!this.seen(box(t, p))) return;
    for (const q of t.ports) {
      if (q.strip) { const on = hot?.port === q.id; g.strokeStyle = on ? INK : 'rgba(230,234,234,.38)'; g.lineWidth = (on ? 3 : 2) / k; if (q.strip === 'edge') { if (on) { const [x, y] = this.stripPoint(id, q, hot.t); this.dot(g, x, y); } continue; } const a = toWorld(p, q.strip[0], q.strip[1]), b = toWorld(p, q.strip[2], q.strip[3]); g.beginPath(); g.moveTo(...a); g.lineTo(...b); g.stroke(); if (on) { const [x, y] = this.stripPoint(id, q, hot.t); this.dot(g, x, y); } continue; }
      const on = hot?.port === q.id; this.port(g, p, t, q, (on ? 6 : 4.4) / k, INK, on ? INK : FIELD);
    }
  }
  stripPoint(id, q, t) { const p = this.doc.model.parts[id], l = onStrip(this.doc.type(id), p, q, t); return toWorld(p, l[0], l[1]); }
  dot(g, x, y, r = 6) { const k = this.view.k; g.fillStyle = INK; g.strokeStyle = FIELD; g.lineWidth = 1.5 / k; g.beginPath(); g.arc(x, y, r / k, 0, TAU); g.fill(); g.stroke(); }
  bends(g, id) { const k = this.view.k, q = this.doc.model.pipes[id]; for (const [x, y] of q.via || []) { g.fillStyle = FIELD; g.strokeStyle = INK; g.lineWidth = 1.6 / k; g.beginPath(); g.rect(x - 4.5 / k, y - 4.5 / k, 9 / k, 9 / k); g.fill(); g.stroke(); } for (const e of ['from', 'to']) { const w = this.endAt(id, e); g.fillStyle = Array.isArray(q[e]) ? FIELD : INK; g.strokeStyle = INK; g.lineWidth = 1.6 / k; g.beginPath(); g.arc(w[0], w[1], 5 / k, 0, TAU); g.fill(); g.stroke(); } }
  endAt(id, e) { const r = this.doc.route(id), i = e === 'from' ? 0 : r.x.length - 1; return [r.x[i], r.y[i]]; }
  corners(id) { const b = box(this.doc.type(id), this.doc.model.parts[id]); return [[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]]]; }
  say(g, text, x, y, bad) { // a line of explanation at the pointer
    const k = this.view.k; g.font = `500 ${13 / k}px ${FONT}`; const w = g.measureText(text).width + 16 / k, h = 23 / k; let X = x + 16 / k, Y = y + 18 / k; const right = this.view.x + this.w / k - 8 / k; if (X + w > right) X = Math.max(this.view.x + 4 / k, x - w - 10 / k); if (Y + h > this.view.y + this.h / k - 6 / k) Y = y - h - 12 / k;
    g.fillStyle = bad ? BAD : '#f8f9f8'; g.beginPath(); g.roundRect(X, Y, w, h, 3 / k); g.fill(); g.fillStyle = '#16191a'; g.textAlign = 'left'; g.textBaseline = 'middle'; g.fillText(text, X + 8 / k, Y + h / 2 + 0.5 / k);
  }
  markers(g) { // numbered probes with their value
    const k = this.view.k; this.marks = []; this.probes.forEach((p, i) => {
      const w = this.probePlace(p); if (!w) return; const c = i < 8 ? PROBE_DARK[i] : '#7d888c', v = this.readouts !== false && this.values[p.id]; g.font = `500 ${12.5 / k}px ${FONT}`; const tw = v ? g.measureText('0,000 kPa').width + 18 / k : 12 / k;
      let x = w.x + w.dx * (24 / k), y = w.y + w.dy * (24 / k); for (let n = 0; n < 8 && this.marks.some((o) => x - 12 / k < o.x + o.tw && x + tw > o.x - 12 / k && Math.abs(o.y - y) < 23 / k); n++) { y -= w.dy ? 24 / k : 0; if (!w.dy) y += 24 / k; } g.strokeStyle = c; g.lineWidth = 2 / k; g.beginPath(); g.moveTo(w.x, w.y); g.lineTo(x, y); g.stroke(); g.fillStyle = c; g.beginPath(); g.arc(w.x, w.y, 3.4 / k, 0, TAU); g.fill();
      if (v) { g.font = `500 ${12.5 / k}px ${FONT}`; g.fillStyle = 'rgba(36,40,43,.85)'; g.fillRect(x + 9 / k, y - 8 / k, g.measureText(v).width + 9 / k, 16 / k); g.fillStyle = INK; g.textAlign = 'left'; g.textBaseline = 'middle'; g.fillText(v, x + 14 / k, y + 0.6 / k); }
      g.fillStyle = FIELD; g.beginPath(); g.arc(x, y, 12 / k, 0, TAU); g.fill(); g.fillStyle = c; g.beginPath(); g.arc(x, y, 10 / k, 0, TAU); g.fill(); g.fillStyle = i < 8 ? chipInk(i) : '#fff'; g.font = `600 ${13 / k}px ${FONT}`; g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillText(String(i + 1), x, y + 0.6 / k); this.marks.push({ id: p.id, x, y, tw });
    });
  }
  probePlace(p) {
    if (p.pipe && this.doc.model.pipes[p.pipe]) { const r = this.doc.route(p.pipe), q = pointAt(r, Math.max(0, Math.min(1, p.share ?? (typeof p.x === 'number' ? p.x : 0) / (this.doc.lengthOf(p.pipe) || 1))) * r.length); return q && { x: q.x, y: q.y, dx: Math.abs(q.tx) > 0.7 ? 0 : 1, dy: Math.abs(q.tx) > 0.7 ? -1 : 0 }; }
    const id = p.part || p.node, d = id && this.doc.model.parts[id]; if (!d) return null; const [w, h] = sizeOf(this.doc.type(id), d), cyl = this.doc.type(id).category === 'engine'; const [x, y] = toWorld(d, cyl ? -w * 0.4 : 0, cyl ? -h * 0.3 : -h * 0.32); return { x, y, dx: cyl ? -1 : 0, dy: cyl ? 0 : -1 };
  }
  probeGhost(g) { const s = this.hover.spot; if (!s) return; this.dot(g, s.x, s.y, 5); this.say(g, s.text, s.x, s.y); }

  // --- what is under the pointer? --------------------------------------------------------------------------------
  hit(x, y) {
    const k = this.view.k, m = this.doc.model, mk = this.marks?.find((q) => Math.hypot(q.x - x, q.y - y) < 13 / k); if (mk) return { type: 'mark', id: mk.id };
    if (this.sel.size === 1) {
      const id = [...this.sel][0], q = m.pipes[id]; if (q) { const v = (q.via || []).findIndex((p) => Math.hypot(p[0] - x, p[1] - y) < 9 / k); if (v >= 0) return { type: 'bend', id, i: v }; for (const e of ['from', 'to']) { const w = this.endAt(id, e); if (Math.hypot(w[0] - x, w[1] - y) < 9 / k) return { type: 'end', id, end: e }; } }
      if (m.parts[id] && this.doc.type(id).resizable) { const i = this.corners(id).findIndex((p) => Math.hypot(p[0] - x, p[1] - y) < 9 / k); if (i >= 0) return { type: 'corner', id, i }; }
    }
    const all = [...this.order()].reverse(); let best = null;
    const cand = this.tool === 'connect' ? all : all.filter((id) => { const b = box(this.doc.type(id), m.parts[id]), o = 11 / k; return x > b[0] - o && x < b[2] + o && y > b[1] - o && y < b[3] + o; });
    for (const id of cand) for (const q of this.doc.type(id).ports) { if (q.strip) continue; const [px, py] = toWorld(m.parts[id], q.at[0], q.at[1]), d = Math.hypot(px - x, py - y), b = box(this.doc.type(id), m.parts[id]), inside = x > b[0] && x < b[2] && y > b[1] && y < b[3], lim = inside && this.tool !== 'connect' ? Math.min(9 / k, 0.28 * Math.min(b[2] - b[0], b[3] - b[1])) : 9 / k; if (d < lim && (!best || d < best.d)) best = { type: 'port', id, port: q.id, d, t: null, x: px, y: py }; }
    if (best) return best;
    for (const id of cand) { const p = m.parts[id], b = box(this.doc.type(id), p); if (x >= b[0] && x <= b[2] && y >= b[1] && y <= b[3]) { best = { type: 'part', id }; break; } }
    for (const id of cand) for (const q of this.doc.type(id).ports) { if (!q.strip || (best && best.id !== id)) continue; const t = nearestOnStrip(this.doc.type(id), m.parts[id], q, x, y), [px, py] = this.stripPoint(id, q, t), d = Math.hypot(px - x, py - y), lim = (best ? 4.5 : 10) / k; if (d < lim) return { type: 'port', id, port: q.id, t, x: px, y: py }; }
    if (best) return best;
    let pipe = null; for (const id of Object.keys(m.pipes)) { const b = this.reach(id); if (x < b[0] || x > b[2] || y < b[1] || y > b[3]) continue; const n = nearestOnRoute(this.doc.route(id), x, y), w = this.width(id)(n.s / this.doc.route(id).length) / 2; if (n.d < w + 5 / k && (!pipe || n.d < pipe.d)) pipe = { type: 'pipe', id, f: n.s / this.doc.route(id).length, d: n.d, x: n.x, y: n.y }; }
    if (pipe) return pipe;
    for (let i = m.links.length - 1; i >= 0; i--) { const l = m.links[i], kd = this.doc.portKind(l[0]); if (kd !== 'shaft' && kd !== 'signal' && !this.apart(l)) continue; const P = this.wireWay(l); if (!P) continue; for (let j = 1; j < P.length; j++) { const n = nearestOnRoute({ x: [P[j - 1][0], P[j][0]], y: [P[j - 1][1], P[j][1]], s: [0, 1] }, x, y); if (n.d < 6 / k) return { type: 'link', id: `link:${i}` }; } }
    for (let i = m.comments.length - 1; i >= 0; i--) { const c = m.comments[i], [w, h] = this.sizes?.get(c) || [100, 30]; if (x > c.at[0] && x < c.at[0] + w && y > c.at[1] && y < c.at[1] + h) return { type: 'note', id: `note:${i}`, i }; }
    return null;
  }

  // --- pointer ------------------------------------------------------------------------------------------------------
  down(e) {
    this.top.focus({ preventScroll: true }); this.top.setPointerCapture(e.pointerId); this.pointers.set(e.pointerId, [e.clientX, e.clientY]); this.on.tip(null); const [x, y] = this.world(e);
    if (this.pointers.size === 2) { this.escape(); const P = [...this.pointers.values()]; this.act = { type: 'pinch', d: Math.hypot(P[0][0] - P[1][0], P[0][1] - P[1][1]), m: [(P[0][0] + P[1][0]) / 2, (P[0][1] + P[1][1]) / 2] }; return; }
    if (e.button === 1 || this.space || this.tool === 'pan') { e.preventDefault(); this.act = { type: 'pan', x: e.clientX, y: e.clientY }; this.top.style.cursor = 'grabbing'; return; }
    const h = this.hit(x, y); if (e.button === 2) { if (h && h.type !== 'mark') { if (!this.sel.has(h.id)) this.select([h.id]); } else if (!h) this.select([]); this.on.menu(e.clientX, e.clientY, h, [x, y]); return; }
    if (this.tool === 'note') { this.addNote(x, y); return; } if (this.tool === 'probe') { if (this.hover?.spot) this.on.addProbe(this.hover.spot); return; }
    if (!h) { this.act = { type: 'marquee', x, y, box: [x, y, x, y], keep: e.shiftKey ? [...this.sel] : [] }; if (!e.shiftKey) this.select([]); return; }
    if (h.type === 'mark') { this.act = { type: 'probe', id: h.id, x, y }; return; } if (h.type === 'port' || (this.tool === 'connect' && h.type === 'part')) { const r = h.type === 'port' ? h : this.closestPort(h.id, x, y); if (r) { this.startConnect({ part: r.id, port: r.port, t: r.t }, x, y); return; } }
    if (h.type === 'end') { this.startConnect(null, x, y, { pipe: h.id, end: h.end }); return; } if (h.type === 'bend') { this.doc.begin(); this.act = { type: 'bend', id: h.id, i: h.i, float: new Set([h.id]) }; this.redraw(); return; }
    if (h.type === 'corner') { this.doc.begin(); this.act = { type: 'corner', id: h.id, i: h.i, keep: this.anchors(h.id), b: box(this.doc.type(h.id), this.doc.model.parts[h.id]) }; return; }
    const was = this.sel.has(h.id); if (e.shiftKey || e.ctrlKey || e.metaKey) { this.select([h.id], true); if (was) return; } else if (!was) this.select([h.id]);
    this.act = { type: 'press', h, x, y, was, more: e.shiftKey || e.ctrlKey };
  }
  move(e) { // while something is dragged, one step per picture is enough however often the mouse reports
    if (this.act && !['press', 'pinch'].includes(this.act.type)) { this.late = { clientX: e.clientX, clientY: e.clientY, pointerId: e.pointerId, shiftKey: e.shiftKey, ctrlKey: e.ctrlKey, altKey: e.altKey }; return; } this.moveNow(e);
  }
  catchUp() { const e = this.late; this.late = null; if (e && this.act) this.moveNow(e); }
  moveNow(e) {
    const [x, y] = this.world(e), a = this.act, k = this.view.k; if (this.pointers.has(e.pointerId)) this.pointers.set(e.pointerId, [e.clientX, e.clientY]); this.mouse = [x, y]; this.on.at(x, y);
    if (!a) { const h = this.hit(x, y); if (this.tool === 'probe') this.spotProbe(h, x, y); else if (h?.id !== this.hover?.id || h?.port !== this.hover?.port || h?.t !== this.hover?.t || h?.type !== this.hover?.type) { this.hover = h; this.redraw('top'); } this.cursor(h); this.on.tip(h, e); return; }
    if (a.type === 'pan') { this.pan(e.clientX - a.x, e.clientY - a.y); a.x = e.clientX; a.y = e.clientY; return; }
    if (a.type === 'pinch') { const P = [...this.pointers.values()]; if (P.length < 2) return; const d = Math.hypot(P[0][0] - P[1][0], P[0][1] - P[1][1]), c = [(P[0][0] + P[1][0]) / 2, (P[0][1] + P[1][1]) / 2], r = this.top.getBoundingClientRect(); this.pan(c[0] - a.m[0], c[1] - a.m[1]); this.zoom(d / Math.max(a.d, 1), c[0] - r.left, c[1] - r.top); a.d = d; a.m = c; return; }
    if (a.type === 'press') { if (Math.hypot(x - a.x, y - a.y) * k < 4) return; if (a.h.type === 'pipe') this.startBend(a, x, y); else if (a.h.type === 'link') { this.act = null; return; } else this.startMove(a.h.id, a.x, a.y); if (this.act && this.act.type !== 'press') this.moveNow(e); return; }
    if (a.type === 'move') this.moveTo(x, y, e); else if (a.type === 'connect') this.connectTo(x, y, e); else if (a.type === 'marquee') { a.box = [Math.min(a.x, x), Math.min(a.y, y), Math.max(a.x, x), Math.max(a.y, y)]; const S = this.inside(a.box); this.sel = new Set([...a.keep, ...S]); }
    else if (a.type === 'bend') { const q = this.doc.model.pipes[a.id], P = [round(x, e.ctrlKey ? 1 : GRID), round(y, e.ctrlKey ? 1 : GRID)]; q.via[a.i] = P; this.doc.touch(); } else if (a.type === 'corner') this.resizeTo(a, x, y);
    else if (a.type === 'probe') { const h = this.hit2(x, y); this.spotProbe(h, x, y); if (this.hover?.spot) { const s = this.hover.spot, p = this.probes.find((q) => q.id === a.id); Object.assign(p, { pipe: s.pipe || null, part: s.part || null, node: null, share: s.share, x: s.length || 0 }); a.spot = s; } }
    this.redraw('top');
  }
  hit2(x, y) { const m = this.marks; this.marks = []; const h = this.hit(x, y); this.marks = m; return h; }
  up(e) {
    this.catchUp(); if (this.act && !['press', 'pinch', 'pan'].includes(this.act.type)) this.moveNow(e); this.pointers.delete(e.pointerId); const a = this.act; if (!a) return; if (a.type === 'pinch') { if (this.pointers.size < 2) this.act = null; return; } this.act = null; this.top.style.cursor = '';
    if (a.type === 'press') { if (a.was && !a.more && this.sel.size > 1) this.select([a.h.id]); return; }
    if (a.type === 'marquee') this.on.select(); else if (a.type === 'move') this.endMove(a); else if (a.type === 'connect') this.endConnect(a, ...this.world(e)); else if (a.type === 'bend') { const q = this.doc.model.pipes[a.id]; this.cleanBends(q); this.doc.commit('Move bend'); } else if (a.type === 'corner') this.doc.commit('Change size');
    else if (a.type === 'probe') { this.hover = null; if (a.spot) this.on.moveProbe(a.id, a.spot); else this.on.pickProbe(a.id); } this.redraw();
  }
  escape() { this.late = null; const a = this.act; if (!a) { if (this.tool !== 'select') this.on.tool('select'); else if (this.sel.size) this.select([]); return; } this.act = null; if (['move', 'bend', 'corner'].includes(a.type)) this.doc.cancel(); if (a.insert) this.select([]); this.prune(); this.on.tip(null); this.on.select(); }
  cursor(h) { this.top.style.cursor = this.space || this.tool === 'pan' ? 'grab' : this.tool === 'probe' ? (this.hover?.spot ? 'crosshair' : 'not-allowed') : this.tool === 'note' ? 'text' : !h ? '' : h.type === 'port' || this.tool === 'connect' ? 'crosshair' : h.type === 'end' || h.type === 'mark' ? 'grab' : h.type === 'corner' ? (h.i % 2 ? 'nesw-resize' : 'nwse-resize') : 'pointer'; }
  inside(b) { const m = this.doc.model, out = []; for (const id of Object.keys(m.parts)) { const c = box(this.doc.type(id), m.parts[id]); if (c[0] < b[2] && c[2] > b[0] && c[1] < b[3] && c[3] > b[1]) out.push(id); } for (const id of Object.keys(m.pipes)) { const r = this.doc.route(id); if (r.x.every((v, i) => v > b[0] && v < b[2] && r.y[i] > b[1] && r.y[i] < b[3])) out.push(id); } m.comments.forEach((c, i) => { if (c.at[0] > b[0] && c.at[0] < b[2] && c.at[1] > b[1] && c.at[1] < b[3]) out.push(`note:${i}`); }); return out; }
  wheel(e) { e.preventDefault(); const r = this.top.getBoundingClientRect(), pad = !e.ctrlKey && e.deltaMode === 0 && (e.deltaX !== 0 || Math.abs(e.deltaY) < 45); if (pad) this.pan(-e.deltaX, -e.deltaY); else this.zoom(Math.exp(-(e.deltaMode ? e.deltaY * 33 : e.deltaY) * (e.ctrlKey ? 0.008 : 0.0016)), e.clientX - r.left, e.clientY - r.top); }
  double(e) { const [x, y] = this.world(e), h = this.hit(x, y); if (!h) { this.fit(); return; } if (h.type === 'note') this.editNote(h.i); else if (h.type === 'bend') this.doc.edit('Remove bend', (m) => { const q = m.pipes[h.id]; q.via.splice(h.i, 1); if (!q.via.length) delete q.via; }); else if (h.type === 'pipe') this.addBend(h.id, x, y); else this.on.open(h.id); }

  // --- moving and docking ------------------------------------------------------------------------------------------------
  startMove(id, x, y, insert) {
    const d = this.doc, m = d.model, ids = new Set([...this.sel].filter((i) => m.parts[i] || i.startsWith('note:'))); if (id && (m.parts[id] || id.startsWith('note:'))) ids.add(id); for (const i of [...ids]) if (m.parts[i]?.locked) ids.delete(i); if (!ids.size) { this.act = null; this.on.hint('This part is locked. Right-click it to unlock.'); return; } if (!insert) d.begin();
    const parts = new Set([...ids].filter((i) => m.parts[i])); for (const i of [...parts]) for (const c of d.ridingOn(i)) parts.add(c);
    for (const i of [...parts]) { const s = d.hostOf(i); if (s && !parts.has(s.host.part) && !(s.host.pipe && this.sel.has(s.host.pipe))) { m.links[s.link] = null; } } m.links = m.links.filter(Boolean); d.touch();
    const from = new Map([...parts].map((i) => [i, [...m.parts[i].at]])), notes = [...ids].filter((i) => i.startsWith('note:')).map((i) => { const c = m.comments[+i.slice(5)]; return [c, [...c.at]]; }), loose = [], float = new Set(parts);
    for (const [k, q] of Object.entries(m.pipes)) { const a = parts.has(nameIn(q.from)), b = parts.has(nameIn(q.to)), own = this.sel.has(k) || insert?.pipes?.has(k); if (a || b || own) float.add(k); const all = (a || Array.isArray(q.from)) && (b || Array.isArray(q.to)) && (own || (a && b)); if (all) { for (const e of ['from', 'to']) if (Array.isArray(q[e])) loose.push([q[e], [...q[e]]]); for (const v of q.via || []) loose.push([v, [...v]]); } }
    for (const s of d.seats()) if (s.host.pipe && float.has(s.host.pipe)) float.add(s.child);
    this.act = { type: 'move', id: m.parts[id] ? id : null, x, y, from, notes, loose, float, parts, turn: m.parts[id]?.turn, insert, others: null }; this.redraw(); this.top.style.cursor = 'grabbing';
  }
  moveTo(x, y, e) {
    const a = this.act, m = this.doc.model, d = this.doc, k = this.view.k; let dx = x - a.x, dy = y - a.y; a.line = []; a.dock = null; a.note = null; const lead = a.id && a.from.get(a.id), g = e.ctrlKey ? 1 : GRID;
    if (lead) { const p = m.parts[a.id]; if (a.turn) p.turn = a.turn; else delete p.turn; dx = round(lead[0] + dx, g) - lead[0]; dy = round(lead[1] + dy, g) - lead[1]; } else { dx = round(dx, g); dy = round(dy, g); }
    if (lead && !e.ctrlKey) { const s = this.straight(a, lead[0] + dx, lead[1] + dy, 6 / k); if (s.x != null) dx += s.x; if (s.y != null) dy += s.y; }
    const put = (u, v) => { for (const [id, at] of a.from) m.parts[id].at = [at[0] + u, at[1] + v]; for (const [r, o] of a.loose) { r[0] = o[0] + u; r[1] = o[1] + v; } for (const [c, o] of a.notes) c.at = [o[0] + u, o[1] + v]; }; put(dx, dy); d.touch();
    if (lead && !e.altKey && a.parts.size - d.ridingOn(a.id).size <= 1) { // near something it fits on?
      const p = m.parts[a.id]; p.at = [lead[0] + x - a.x, lead[1] + y - a.y]; const f = this.findDock(a); p.at = [lead[0] + dx, lead[1] + dy];
      if (f) { a.dock = f; if (f.how !== 'inline') { if (f.turn != null) { if (f.turn) p.turn = f.turn; else delete p.turn; } const port = d.port(a.id, f.port), [ox, oy] = toWorld({ ...p, at: [0, 0] }, ...port.at); put(f.x - ox - lead[0], f.y - oy - lead[1]); a.line = []; } else { p.at = [f.x, f.y]; if (f.turn) p.turn = f.turn; } d.touch(); if (a.parts.size > 1) d.settle(); a.note = f.text; a.at = [x, y]; }
    }
  }
  straight(a, x, y, tol) { // help lines: straight pipes first, then centres
    const d = this.doc, m = d.model, p = m.parts[a.id], out = {}; const old = p.at; p.at = [x, y];
    for (const k of d.pipesAt(a.id)) { const q = m.pipes[k]; if (q.via?.length) continue; const mine = nameIn(q.from) === a.id ? 'from' : 'to', other = mine === 'from' ? 'to' : 'from'; if (a.parts.has(nameIn(q[other]))) continue; const u = d.where(q[mine], d.rough(q[other])), w = d.where(q[other], { x, y }); if (!u || !w || d.port(a.id, parseRef(q[mine]).port)?.strip) continue; if (u.dx && near(u.y, w.y, tol) && out.y == null) { out.y = w.y - u.y; a.line.push([Math.min(u.x, w.x), w.y, Math.max(u.x, w.x), w.y]); } if (u.dy && near(u.x, w.x, tol) && out.x == null) { out.x = w.x - u.x; a.line.push([w.x, Math.min(u.y, w.y), w.x, Math.max(u.y, w.y)]); } }
    a.others ||= Object.entries(m.parts).filter(([i]) => !a.parts.has(i)).map(([, q]) => q.at); let bx = null, by = null; for (const q of a.others) { if (out.x == null && near(q[0], x, tol) && (!bx || Math.abs(q[1] - y) < Math.abs(bx[1] - y))) bx = q; if (out.y == null && near(q[1], y, tol) && (!by || Math.abs(q[0] - x) < Math.abs(by[0] - x))) by = q; }
    if (bx) { out.x = bx[0] - x; a.line.push([bx[0], Math.min(bx[1], y), bx[0], Math.max(bx[1], y)]); } if (by) { out.y = by[1] - y; a.line.push([Math.min(by[0], x), by[1], Math.max(by[0], x), by[1]]); } p.at = old; return out;
  }
  findDock(a) {
    const d = this.doc, m = d.model, p = m.parts[a.id], t = d.type(a.id), lim = Math.max(14, 14 / this.view.k); let best = null; const keep = (c) => { if (!best || c.d < best.d) best = c; };
    const all = t.ports.filter((q) => !q.strip && (q.kind === 'gas' || q.kind === 'mount') && !d.taken(a.id, q.id).length);
    for (const q of all) {
      const [x, y] = toWorld(p, q.at[0], q.at[1]), turnFor = (dx, dy) => d.facing(p, q, -dx, -dy);
      for (const [id, o] of Object.entries(m.parts)) {
        if (a.parts.has(id)) continue; const T = d.type(id), b = box(T, o); if (x < b[0] - lim || x > b[2] + lim || y < b[1] - lim || y > b[3] + lim) continue;
        for (const h of T.ports) { if (h.kind !== 'gas' && h.kind !== 'mount') continue; const v = judge(d, { part: a.id, port: q.id }, { part: id, port: h.id }); if (!v.ok) continue; if (q.kind === 'gas' && h.kind !== 'gas') continue;
          const s = h.strip ? nearestOnStrip(T, o, h, x, y) : null, l = h.strip ? onStrip(T, o, h, s) : [...h.at, ...h.dir], [hx, hy] = toWorld(o, l[0], l[1]), [nx, ny] = direction(o, [l[2], l[3]]), dist = Math.hypot(hx - x, hy - y); if (dist > lim) continue;
          const turn = turnFor(nx, ny), swing = (p.turn || 0) !== (turn ?? p.turn ?? 0); if (swing && t.category !== 'valves' && q.kind !== 'mount' && t.size[0] * t.size[1] > 3300) continue; keep({ d: dist + (swing ? 4 : 0), how: 'port', port: q.id, ref: makeRef(id, h.id, s), x: hx, y: hy, turn, text: `Sits on ${d.name(id)}. Hold Alt to keep apart` }); }
        if (q.kind === 'mount' && ['sensor', 'probe'].includes(p.type) && x > b[0] && x < b[2] && y > b[1] && y < b[3]) keep({ d: lim * 0.9, how: 'port', port: q.id, ref: id, ...(() => { const w = d.where(id); return { x: w.x, y: w.y }; })(), turn: 0, text: `Measures ${d.name(id)}` });
      }
      if (q.kind === 'mount') for (const id of Object.keys(m.pipes)) { if (a.float.has(id)) continue; const r = d.route(id), n = nearestOnRoute(r, x, y); if (n.d > lim + 6) continue; const w = pointAt(r, n.s), nx = w.ty, ny = -w.tx, s = Math.sign((p.at[0] - n.x) * nx + (p.at[1] - n.y) * ny) || 1; keep({ d: n.d, how: 'port', port: q.id, ref: `${id}@${+(n.s / r.length).toFixed(3)}`, x: n.x, y: n.y, turn: turnFor(nx * s, ny * s), text: `Sits on pipe ${d.name(id)}` }); }
    }
    if (!best) { const io = this.through(t); if (io && io.every((q) => !d.taken(a.id, q).length)) for (const id of Object.keys(m.pipes)) { if (a.float.has(id)) continue; const r = d.route(id), n = nearestOnRoute(r, ...p.at); if (n.d > lim) continue; const w = pointAt(r, n.s), turn = Math.abs(w.tx) > Math.abs(w.ty) ? (w.tx > 0 ? 0 : 180) : w.ty > 0 ? 90 : 270; keep({ d: n.d, how: 'inline', pipe: id, f: n.s / r.length, x: n.x, y: n.y, turn: p.flip ? (turn + 180) % 360 : turn, text: `Goes into pipe ${d.name(id)}` }); } if (best && best.turn === (p.turn || 0)) best.turn = p.turn || 0; }
    return best;
  }
  through(t) { const g = t.ports.filter((q) => q.kind === 'gas' && !q.strip); return g.length === 2 && g.some((q) => q.id === 'in') && g.some((q) => q.id === 'out') ? ['in', 'out'] : null; }
  drawDock(g, a) { const f = a.dock, k = this.view.k; if (f.how === 'inline') this.outline(g, f.pipe, true); else { g.strokeStyle = INK; g.lineWidth = 2 / k; g.beginPath(); g.arc(f.x, f.y, 9 / k, 0, TAU); g.stroke(); } }
  endMove(a) {
    const m = this.doc.model, f = a.dock, d = this.doc; if (f?.how === 'port') m.links.push([`${a.id}.${f.port}`, f.ref]); else if (f?.how === 'inline') this.splice(m, f.pipe, f.f, a.id); d.touch();
    const why = a.insert ? `Add ${a.insert.title}` : f ? `Dock ${d.name(a.id)}` : a.from.size > 1 ? `Move ${a.from.size} parts` : 'Move'; d.commit(why); if (a.insert) { this.on.inserted(a.id); this.on.select(); }
  }
  // Cut a pipe at a share of its length and put a part between the halves.
  splice(m, id, f, part, ports = ['in', 'out']) {
    const d = this.doc, q = m.pipes[id], b = structuredClone(q), r = d.route(id), next = d.freeId(id.replace(/\d*$/, '') || 'pipe'), cut = (v, s) => (typeof v === 'string' && v.trim().startsWith('=') ? `=(${v.trim().slice(1)})*${+s.toFixed(3)}` : v), L = d.lengthOf(id), mm = (x) => `${+(x * 1000).toPrecision(5)} mm`;
    const D = d.value(id, 'diameter'), E = d.value(id, 'diameter_end'), old = q.length; q.to = makeRef(part, ports[0]); b.from = makeRef(part, ports[1]); q.length = typeof old === 'string' && old.trim().startsWith('=') ? cut(old, f) : mm(L * f); b.length = typeof old === 'string' && old.trim().startsWith('=') ? cut(old, 1 - f) : mm(L * (1 - f)); if (E) { const c = mm(D + (E - D) * f); q.diameter_end = c; b.diameter = c; }
    const via = (q.via || []).map((v) => [v, nearestOnRoute(r, ...v).s / r.length]); q.via = via.filter(([, s]) => s < f).map(([v]) => v); b.via = via.filter(([, s]) => s >= f).map(([v]) => v); for (const p of [q, b]) if (!p.via.length) delete p.via; delete b.label; m.pipes[next] = b;
    m.links = m.links.map((l) => l.map((e) => { const p = parseRef(e); if (p.pipe !== id) return e; const s = d.share(id, p.place); return s < f ? `${id}@${+(s / f).toFixed(3)}` : `${next}@${+((s - f) / (1 - f)).toFixed(3)}`; }));
    for (const p of m.probes) if (p.pipe === id && typeof p.x === 'number' && p.x > L * f) { p.pipe = next; p.x -= L * f; } return next;
  }
  anchors(id) { const out = []; for (const u of this.doc.taken(id, 'port')) { const ref = u.pipe ? this.doc.model.pipes[u.pipe][u.end] : this.doc.model.links[u.link].find((r) => nameIn(r) === id), w = this.doc.where(ref); out.push({ u, x: w.x, y: w.y }); } return out; }
  resizeTo(a, x, y) {
    const p = this.doc.model.parts[a.id], b = [...a.b], g = GRID; if (a.i === 0 || a.i === 3) b[0] = Math.min(round(x, g), b[2] - 40); else b[2] = Math.max(round(x, g), b[0] + 40); if (a.i < 2) b[1] = Math.min(round(y, g), b[3] - 40); else b[3] = Math.max(round(y, g), b[1] + 40);
    p.at = [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]; const w = b[2] - b[0], h = b[3] - b[1]; p.size = (p.turn || 0) % 180 ? [h, w] : [w, h]; const type = this.doc.type(a.id), port = this.doc.port(a.id, 'port'); // connections stay where they were
    if (port?.strip) for (const s of a.keep) { const t = nearestOnStrip(type, p, port, s.x, s.y), ref = makeRef(a.id, 'port', t); if (s.u.pipe) this.doc.model.pipes[s.u.pipe][s.u.end] = ref; else { const l = this.doc.model.links[s.u.link]; l[l.findIndex((r) => nameIn(r) === a.id)] = ref; } } this.doc.touch(); this.doc.settle(); this.redraw();
  }
  startBend(a, x, y) { if (this.doc.kind(a.h.id) !== 'pipe') return; this.doc.begin(); const i = this.insertBend(a.h.id, a.x, a.y); this.act = { type: 'bend', id: a.h.id, i, float: new Set([a.h.id]) }; this.redraw(); }
  insertBend(id, x, y) { const q = this.doc.model.pipes[id], r = this.doc.route(id), s = nearestOnRoute(r, x, y).s, i = (q.via || []).filter((v) => nearestOnRoute(r, ...v).s < s).length; (q.via ||= []).splice(i, 0, [round(x), round(y)]); this.doc.touch(); return i; }
  addBend(id, x, y) { this.doc.edit('Add bend', () => { this.insertBend(id, x, y); }); }
  cleanBends(q) { if (q.via) q.via = q.via.filter((v, i) => !i || Math.hypot(v[0] - q.via[i - 1][0], v[1] - q.via[i - 1][1]) > 4); }

  // --- connecting -------------------------------------------------------------------------------------------------------------
  closestPort(id, x, y) { const p = this.doc.model.parts[id], t = this.doc.type(id); let best = null; for (const q of t.ports) { const s = q.strip ? nearestOnStrip(t, p, q, x, y) : null, [px, py] = q.strip ? this.stripPoint(id, q, s) : toWorld(p, ...q.at), d = Math.hypot(px - x, py - y) + (this.doc.taken(id, q.id).length && !q.many ? 60 : 0) + (q.strip ? 6 : 0); if (!best || d < best.d) best = { id, port: q.id, t: s, d }; } return best; }
  startConnect(from, x, y, moving) {
    const d = this.doc, m = d.model; if (from && !moving) { const P = d.port(from.part, from.port), used = d.taken(from.part, from.port); if (!P.many && used.length && P.kind === 'gas' && used[0].pipe) { moving = used[0]; from = null; } else if (!P.many && used.length && P.kind !== 'gas') { const l = m.links[used[0].link], other = l.find((r) => { const q = parseRef(r); return !(q.part === from.part && q.port === from.port); }); from = parseRef(other); moving = { link: used[0].link }; } }
    if (moving?.pipe) { const q = m.pipes[moving.pipe], o = q[moving.end === 'from' ? 'to' : 'from']; from = parseRef(o); if (from.free) from = { free: true, x: o[0], y: o[1] }; }
    from.moving = moving; this.act = { type: 'connect', from, moving, at: [x, y], target: null, ports: this.offers(from, moving), x, y }; this.connectTo(x, y, {}); this.redraw('top');
  }
  offers(from, moving) { // which ports of the whole drawing would accept this end?
    const d = this.doc, out = []; for (const id of Object.keys(d.model.parts)) for (const q of d.type(id).ports) { const v = from.free ? { ok: q.kind === 'gas' && (q.many || !d.taken(id, q.id).length) } : judge(d, from, { part: id, port: q.id }); if (v.ok) out.push([id, q]); } return out;
  }
  connectTo(x, y, e) { const a = this.act; a.at = [x, y]; a.direct = !!e.altKey; a.target = this.aim(a, x, y); a.note = a.target.text; a.bad = a.target.ok === false; this.redraw('top'); }
  aim(a, x, y) {
    const d = this.doc, m = d.model, k = this.view.k, from = a.from, kind = from.free ? 'gas' : from.pipe ? 'mount' : d.port(from.part, from.port).kind; let best = null;
    const say = (id, q) => `${d.name(id)}${q.label ? `: ${q.label}` : ''}`, test = (id, q, t) => (from.free ? { ok: q.kind === 'gas' && (q.many || !d.taken(id, q.id).length), why: 'This port already has a pipe.' } : judge(d, from, { part: id, port: q.id, t }));
    for (const id of Object.keys(m.parts)) for (const q of d.type(id).ports) { if (id === from.part && q.id === from.port) continue; const t = q.strip ? nearestOnStrip(d.type(id), m.parts[id], q, x, y) : null, [px, py] = q.strip ? this.stripPoint(id, q, t) : toWorld(m.parts[id], ...q.at), dist = Math.hypot(px - x, py - y); if (dist > (q.strip ? 12 : 16) / k) continue; const v = test(id, q, t), s = dist + (v.ok ? 0 : 40 / k); if (!best || s < best.s) best = { s, id, q, t, v }; }
    if (!best) { const h = this.hit2(x, y); // anywhere on a part: take its nearest port that fits
      if (h?.type === 'part' && h.id !== from.part) { const p = m.parts[h.id], T = d.type(h.id); for (const q of T.ports) { const t = q.strip ? nearestOnStrip(T, p, q, x, y) : null, [px, py] = q.strip ? this.stripPoint(h.id, q, t) : toWorld(p, ...q.at), v = test(h.id, q, t), s = Math.hypot(px - x, py - y) + (v.ok ? 0 : 1000); if (!best || s < best.s) best = { s, id: h.id, q, t, v }; } if (!best) return { ok: false, text: `${d.name(h.id)} has nothing to connect.` }; }
      else if (h?.type === 'pipe' && h.id !== a.moving?.pipe) { const v = from.free ? { ok: true, how: 'tee' } : judge(d, from, { pipe: h.id, place: h.f }); return v.ok ? { ok: true, how: v.how, pipe: h.id, f: h.f, x: h.x, y: h.y, text: v.how === 'tee' ? `Branch: adds a junction in ${d.name(h.id)}` : `On pipe ${d.name(h.id)}` } : { ok: false, text: v.why }; } }
    if (best) { if (!best.v.ok) return { ok: false, text: best.v.why }; const w = d.where({ part: best.id, port: best.q.id, t: best.t }); return { ok: true, how: best.v.how || 'pipe', ref: makeRef(best.id, best.q.id, best.t), ...w, text: `${a.direct && kind === 'gas' ? 'Joined directly to' : kind === 'gas' ? 'Pipe to' : 'Connect to'} ${say(best.id, best.q)}` }; }
    return kind === 'gas' ? { ok: true, how: 'open', x: round(x), y: round(y), dx: 0, dy: 0, text: a.direct ? 'Hold Alt over a port to join without a pipe' : 'Open end' } : { ok: null, text: kind === 'shaft' ? 'Drag to another shaft' : kind === 'signal' ? 'Drag to a signal port' : 'Drag to a cylinder head, pipe or volume', x, y };
  }
  drawConnect(g, a) {
    const d = this.doc, k = this.view.k, t = a.target, kind = a.from.free || a.from.pipe ? 'gas' : d.port(a.from.part, a.from.port).kind;
    for (const [id, q] of a.ports) { const p = d.model.parts[id], T = d.type(id); if (!this.seen(box(T, p))) continue; if (q.strip) { g.strokeStyle = 'rgba(230,234,234,.75)'; g.lineWidth = 2.6 / k; g.beginPath(); if (q.strip === 'edge') { const b = box(T, p); g.rect(b[0], b[1], b[2] - b[0], b[3] - b[1]); } else { g.moveTo(...toWorld(p, q.strip[0], q.strip[1])); g.lineTo(...toWorld(p, q.strip[2], q.strip[3])); } g.stroke(); } else this.port(g, p, T, q, 5 / k, INK, INK); }
    const A = a.from.free ? { x: a.from.x, y: a.from.y, dx: 0, dy: 0 } : d.where(a.from, { x: a.at[0], y: a.at[1] }), B = t && t.ok && t.x != null ? { x: t.x, y: t.y, dx: t.dx || 0, dy: t.dy || 0 } : { x: a.at[0], y: a.at[1], dx: 0, dy: 0 }; if (!A) return;
    const P = corners2(A, B); g.globalAlpha = t?.ok === false ? 0.35 : 0.85; g.strokeStyle = t?.ok === false ? BAD : INK; g.lineJoin = 'round'; g.lineWidth = kind === 'gas' && !a.direct ? 12 : 2 / k; if (kind === 'signal') g.setLineDash([5, 3.5]); g.beginPath(); P.forEach((p, i) => (i ? g.lineTo(...p) : g.moveTo(...p))); g.stroke(); if (kind === 'gas' && !a.direct) { g.strokeStyle = DARK.gas; g.lineWidth = 9; g.stroke(); } g.setLineDash([]); g.globalAlpha = 1; if (t?.ok && t.how !== 'open') this.dot(g, B.x, B.y, 7);
  }
  endConnect(a, x, y) {
    const t = a.target, d = this.doc, mv = a.moving; if (Math.hypot(x - a.x, y - a.y) * this.view.k < 5) { const id = a.moving?.pipe || a.from.part; if (id) this.select([id]); return; } if (!t || !t.ok) { if (t?.ok === false) this.on.hint(t.text); return; }
    const from = a.from.free ? [a.from.x, a.from.y] : a.from.pipe ? `${a.from.pipe}@${a.from.place}` : makeRef(a.from.part, a.from.port, a.from.t); let made = null;
    if (mv?.pipe) { // an existing pipe gets a new end
      d.edit('Reconnect pipe', (m) => { const q = m.pipes[mv.pipe]; let ref = t.ref || [t.x, t.y]; if (t.how === 'tee') { const j = d.add('junction', [Math.round(t.x), Math.round(t.y)]); this.splice(m, t.pipe, t.f, j, ['port', 'port']); ref = `${j}.port`; } q[mv.end] = ref; if (mv.end === 'to' && q.via?.length === 0) delete q.via; if (Array.isArray(q.from) && Array.isArray(q.to)) return undefined; return undefined; }); this.select([mv.pipe]); return;
    }
    if (t.how === 'open' || t.how === 'pipe' || t.how === 'tee') {
      if (a.direct && t.how === 'pipe') { d.edit('Join directly', (m) => { m.links.push([from, t.ref]); }); return; }
      d.edit('Add pipe', (m) => {
        let to = t.ref || [t.x, t.y], flip = false; if (t.how === 'tee') { const j = d.add('junction', [Math.round(t.x), Math.round(t.y)]); this.splice(m, t.pipe, t.f, j, ['port', 'port']); to = `${j}.port`; }
        const A = a.from.part && { part: a.from.part, port: a.from.port }, r = Array.isArray(to) ? null : parseRef(to), B = r && { part: r.part, port: r.port }, name = A && d.port(A.part, A.port), other = B && d.port(B.part, B.port);
        const inlet = (id, q) => /^(in\d?|port|cylinder)$/.test(q?.id || '') && d.model.parts[id]?.type !== 'junction', intake = (e) => e && d.model.parts[e.part]?.type === 'valve' && (d.model.parts[e.part].role || 'intake') === 'intake'; if (intake(A) || (name && /^in\d?$/.test(name.id)) || (other && /^out\d?$/.test(other.id) && !(name && /^out\d?$/.test(name.id)) && !inlet(A?.part, name))) flip = true; // pipes point the way the gas flows
        const drawn = Math.abs(t.x - a.x) + Math.abs(t.y - a.y), id = d.freeId(this.pipeName(A, B)), s = firstPipe(d, A, B, drawn); m.pipes[id] = flip ? { from: to, to: from, ...s } : { from, to, ...s }; made = id;
      }); if (made) this.select([made]); return;
    }
    d.edit(t.how === 'wire' ? 'Connect signal' : t.how === 'shaft' ? 'Connect shaft' : 'Mount', (m) => { if (mv?.link != null) m.links.splice(mv.link, 1); let p = [from, t.ref || `${t.pipe}@${+t.f.toFixed(3)}`]; if (t.how === 'wire' && d.port(parseRef(p[0]).part, parseRef(p[0]).port)?.io === 'in') p = [p[1], p[0]]; m.links.push(p); });
  }
  pipeName(A, B) { const t = [A, B].map((e) => e && this.doc.model.parts[e.part]); const v = t.find((p) => p?.type === 'valve'); if (v) return v.role === 'exhaust' ? 'primary' : v.role === 'free' ? 'pipe' : 'runner'; if (t.some((p) => ['absorber', 'chamber_muffler', 'box_muffler'].includes(p?.type)) && !B) return 'tail'; return 'pipe'; }

  // --- probes ---------------------------------------------------------------------------------------------------------------------
  spotProbe(h, x, y) {
    let s = null; if (h?.type === 'pipe') { const L = this.doc.lengthOf(h.id), v = h.f * L; s = { pipe: h.id, share: h.f, length: v, x: h.x, y: h.y, text: `${this.doc.name(h.id)}, ${v < 0.1 ? (v * 1000).toFixed(1) : Math.round(v * 1000)} mm from its start` }; }
    else if (h && this.doc.model.parts[h.id] && this.doc.type(h.id).signals?.length) s = { part: h.id, x, y, text: `In ${this.doc.name(h.id)}` };
    this.hover = h ? { ...h, spot: s } : null; this.redraw('top');
  }

  // --- adding from the library ----------------------------------------------------------------------------------------------------------
  insertStart(what, e) { // `what`: {type} or {piece, title}
    const [x, y] = this.world(e), d = this.doc; d.begin(); let id, pipes = null; this.sel.clear();
    if (what.type) id = d.add(what.type, [x, y], structuredClone(what.settings || {})); else { const b = pieceBox(d, what.piece), ids = d.insert(what.piece, x - (b[0] + b[2]) / 2, y - (b[1] + b[3]) / 2); pipes = new Set([...ids].filter((i) => d.model.pipes[i])); for (const i of ids) this.sel.add(i); id = [...ids].find((i) => d.model.parts[i]); }
    if (what.type) this.sel.add(id); d.touch(); this.startMove(id, x, y, { title: what.title, pipes }); this.pointers.set(e.pointerId, [e.clientX, e.clientY]);
  }
  insertAt(what, at) { // by keyboard or double click: a free place near the middle
    const d = this.doc; let ids; d.edit(`Add ${what.title}`, (m) => {
      if (!what.type) { const b = pieceBox(d, what.piece); let [x, y] = at || this.centre(); ids = d.insert(what.piece, round(x - (b[0] + b[2]) / 2), round(y - (b[1] + b[3]) / 2)); return; }
      const [w, h] = d.lib.types[what.type].size; let [x, y] = at || this.centre(); for (let i = 0; i < 60 && !at; i++) { const b = [x - w / 2 - 14, y - h / 2 - 14, x + w / 2 + 14, y + h / 2 + 14]; if (!Object.entries(m.parts).some(([k, p]) => { const c = box(d.type(k), p); return c[0] < b[2] && c[2] > b[0] && c[1] < b[3] && c[3] > b[1]; })) break; x += 60; if (i % 8 === 7) { x -= 480; y += 70; } } ids = new Set([d.add(what.type, [round(x), round(y)], structuredClone(what.settings || {}))]);
    }); this.select([...ids]); this.on.inserted([...ids][0]); this.show([...ids][0]);
  }

  // --- notes on the drawing -----------------------------------------------------------------------------------------------------------------
  addNote(x, y) { this.on.tool('select'); let i; this.doc.edit('Add note', (m) => { m.comments.push({ at: [round(x), round(y)], text: 'Note' }); i = m.comments.length - 1; }); this.drawMid(); this.select([`note:${i}`]); setTimeout(() => this.editNote(i), 0); } // after the click, which would take the focus back
  editNote(i) {
    const c = this.doc.model.comments[i], [x, y] = this.screen(...c.at), t = document.createElement('textarea'), k = this.view.k; t.className = 'note-edit'; t.value = c.text; t.style.left = `${x}px`; t.style.top = `${y}px`; t.style.fontSize = `${Math.max(12, 14 * k)}px`; t.rows = Math.max(2, c.text.split('\n').length); this.root.append(t); t.focus(); t.select();
    const done = (ok) => { if (!t.onblur) return; const v = t.value.trim(); t.onblur = null; t.remove(); if (ok && v !== c.text) this.doc.edit(v ? 'Edit note' : 'Remove note', (m) => { if (v) m.comments[i].text = v; else m.comments.splice(i, 1); }, { drawing: true }); this.top.focus(); }; t.onblur = () => done(true); t.onkeydown = (e) => { e.stopPropagation(); if (e.key === 'Escape') done(false); if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) done(true); };
  }

  // --- commands -----------------------------------------------------------------------------------------------------------------------------------
  picked() { return [...this.sel].filter((i) => this.doc.kind(i)); }
  parts() { return [...this.sel].filter((i) => this.doc.model.parts[i]); }
  remove() { if (!this.sel.size) return; const ids = this.picked(), links = [...this.sel].filter((i) => i.startsWith('link:')).map((i) => +i.slice(5)), notes = [...this.sel].filter((i) => i.startsWith('note:')).map((i) => +i.slice(5)); let n = 0; this.doc.edit(ids.length === 1 ? `Delete ${this.doc.name(ids[0])}` : 'Delete', (m) => { m.links = m.links.filter((_, i) => !links.includes(i)); m.comments = m.comments.filter((_, i) => !notes.includes(i)); n = this.doc.remove(ids).size; }); this.sel.clear(); if (n > ids.length) this.on.hint(`${n} parts removed, together with what was docked on them. Ctrl+Z brings them back.`); this.on.select(); this.redraw(); }
  turn(by = 90) { const P = this.parts(); if (!P.length) return; this.doc.edit('Rotate', (m) => { if (P.length === 1) { const p = m.parts[P[0]], t = ((p.turn || 0) + by + 360) % 360; if (t) p.turn = t; else delete p.turn; return; } const b = this.doc.bounds(new Set(P)), cx = round((b[0] + b[2]) / 2), cy = round((b[1] + b[3]) / 2); for (const id of P) { const p = m.parts[id], [x, y] = p.at; p.at = by > 0 ? [cx - (y - cy), cy + (x - cx)] : [cx + (y - cy), cy - (x - cx)]; const t = ((p.turn || 0) + by + 360) % 360; if (t) p.turn = t; else delete p.turn; } }); }
  mirror() { const P = this.parts(); if (!P.length) return; this.doc.edit('Mirror', (m) => { const b = this.doc.bounds(new Set(P)), cx = (b[0] + b[2]) / 2; for (const id of P) { const p = m.parts[id]; if (P.length > 1) p.at = [round(2 * cx - p.at[0], 1), p.at[1]]; const t = (p.turn || 0) % 180 ? (360 - p.turn) % 360 : p.turn || 0; if (p.flip) delete p.flip; else p.flip = true; if (t) p.turn = t; else delete p.turn; } }); }
  copy() { if (!this.picked().length) return false; this.clip = this.doc.extract(new Set(this.picked())); this.clipShift = 0; try { navigator.clipboard?.writeText(JSON.stringify({ gascoustic: this.clip }))?.catch(() => {}); } catch { /* the clipboard of the browser may be closed */ } return true; }
  cut() { if (this.copy()) this.remove(); }
  paste(piece = this.clip, at) { if (!piece || !Object.keys({ ...piece.parts, ...piece.pipes }).length) return; const b = pieceBox(this.doc, piece); this.clipShift = (this.clipShift || 0) + 30; const o = at ? [round(at[0] - (b[0] + b[2]) / 2), round(at[1] - (b[1] + b[3]) / 2)] : [this.clipShift, this.clipShift]; let ids; this.doc.edit('Paste', () => { ids = this.doc.insert(piece, ...o); }); this.select([...ids]); }
  duplicate() { const c = this.clip, s = this.clipShift; if (!this.copy()) return; const b = pieceBox(this.doc, this.clip), tall = Object.values(this.clip.parts).some((p) => p.type === 'cylinder'); let ids; this.doc.edit('Duplicate', () => { ids = this.doc.insert(this.clip, tall ? 0 : 40, tall ? round(b[3] - b[1] + 30) : 40); }); this.clip = c || this.clip; this.clipShift = s; this.select([...ids]); }
  all() { this.select([...Object.keys(this.doc.model.parts), ...Object.keys(this.doc.model.pipes)]); }
  nudge(dx, dy) { const P = this.parts().filter((i) => { const h = this.doc.hostOf(i); return !h || !this.sel.has(h.host.part); }), N = [...this.sel].filter((i) => i.startsWith('note:')); if (P.length + N.length === 0) return; this.doc.edit('Move', (m) => { for (const id of P) { const h = this.doc.hostOf(id); if (h) { this.slide(m, id, h, dx, dy); continue; } m.parts[id].at = [m.parts[id].at[0] + dx, m.parts[id].at[1] + dy]; } for (const n of N) { const c = m.comments[+n.slice(5)]; c.at = [c.at[0] + dx, c.at[1] + dy]; } }, { key: 'nudge' }); }
  slide(m, id, h, dx, dy) { const w = this.doc.where(h.host), l = m.links[h.link], i = l.findIndex((r) => nameIn(r) === (h.host.part || h.host.pipe)); if (h.host.pipe) { const r = this.doc.route(h.host.pipe), s = nearestOnRoute(r, w.x + dx, w.y + dy).s; l[i] = `${h.host.pipe}@${+(s / r.length).toFixed(3)}`; } else { const q = this.doc.port(h.host.part, h.host.port); if (q?.strip) l[i] = makeRef(h.host.part, h.host.port, nearestOnStrip(this.doc.type(h.host.part), m.parts[h.host.part], q, w.x + dx, w.y + dy)); } }
  align(how) {
    const P = this.parts().filter((i) => !this.doc.hostOf(i)); if (P.length < 2) return; const B = P.map((i) => [i, box(this.doc.type(i), this.doc.model.parts[i])]), all = this.doc.bounds(new Set(P));
    this.doc.edit(how.startsWith('space') ? 'Distribute' : 'Align', (m) => {
      if (how.startsWith('space')) { const v = how === 'spaceV' ? 1 : 0, S = B.sort((a, b) => a[1][v] - b[1][v]), sum = S.reduce((s, [, b]) => s + b[v + 2] - b[v], 0), gap = (all[v + 2] - all[v] - sum) / (S.length - 1); let at = all[v]; for (const [i, b] of S) { m.parts[i].at[v] += at - b[v]; at += b[v + 2] - b[v] + gap; } return; }
      for (const [i, b] of B) { const p = m.parts[i].at; if (how === 'left') p[0] += all[0] - b[0]; if (how === 'right') p[0] += all[2] - b[2]; if (how === 'middleX') p[0] += (all[0] + all[2] - b[0] - b[2]) / 2; if (how === 'top') p[1] += all[1] - b[1]; if (how === 'bottom') p[1] += all[3] - b[3]; if (how === 'middleY') p[1] += (all[1] + all[3] - b[1] - b[3]) / 2; }
    });
  }
  lock() { const P = this.parts(), on = !P.every((i) => this.doc.model.parts[i].locked); this.doc.edit(on ? 'Lock' : 'Unlock', (m) => { for (const i of P) if (on) m.parts[i].locked = true; else delete m.parts[i].locked; }, { drawing: true }); }
  detach() { const P = this.parts(); this.doc.edit('Disconnect', (m) => { for (const id of P) { for (const k of this.doc.pipesAt(id)) for (const e of ['from', 'to']) if (nameIn(m.pipes[k][e]) === id) { const w = this.doc.where(m.pipes[k][e], this.doc.rough(m.pipes[k][e === 'from' ? 'to' : 'from'])); m.pipes[k][e] = [Math.round(w.x + w.dx * 20), Math.round(w.y + w.dy * 20)]; } m.links = m.links.filter((l) => !l.some((r) => nameIn(r) === id)); } for (const [k, q] of Object.entries(m.pipes)) if (Array.isArray(q.from) && Array.isArray(q.to)) delete m.pipes[k]; }); }
  walk(back) { const all = [...Object.keys(this.doc.model.parts), ...Object.keys(this.doc.model.pipes)]; if (!all.length) return; const i = all.indexOf([...this.sel][0]); const n = all[(i + (back ? -1 : 1) + all.length) % all.length]; this.select([n]); this.show(n); }
  key(e) {
    const c = e.ctrlKey || e.metaKey, k = e.key; if (k === ' ' && !e.repeat) { this.space = true; this.spaceAt = performance.now(); this.cursor(null); e.preventDefault(); return; } const step = e.shiftKey ? 1 : GRID, arrow = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[k];
    if (arrow && !c && !e.altKey) { e.preventDefault(); e.stopPropagation(); if (this.sel.size) this.nudge(...arrow); else this.pan(-arrow[0] * 6, -arrow[1] * 6); } else if (k === 'Tab' && Object.keys(this.doc.model.parts).length && (this.sel.size || !e.shiftKey) && !(e.shiftKey === false && [...this.sel][0] === Object.keys({ ...this.doc.model.parts, ...this.doc.model.pipes }).at(-1))) { e.preventDefault(); this.walk(e.shiftKey); } else if (k === 'Enter' && this.sel.size) { e.preventDefault(); this.on.open([...this.sel][0]); } else if (k === 'Escape') { e.preventDefault(); this.escape(); }
  }
}
export const pieceBox = (doc, piece) => { let r = [Infinity, Infinity, -Infinity, -Infinity]; const add = (b) => { r = [Math.min(r[0], b[0]), Math.min(r[1], b[1]), Math.max(r[2], b[2]), Math.max(r[3], b[3])]; }; for (const p of Object.values(piece.parts || {})) add(box(doc.lib.types[p.type] || { size: [60, 60] }, p)); for (const q of Object.values(piece.pipes || {})) for (const e of [q.from, q.to]) if (Array.isArray(e)) add([e[0], e[1], e[0], e[1]]); return isFinite(r[0]) ? r : [0, 0, 0, 0]; };
export { boreAt };
