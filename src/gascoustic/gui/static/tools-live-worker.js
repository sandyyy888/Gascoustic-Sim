// The thread of the live tools: pressure-volume diagram and spectrogram, drawn from the data stream at
// the full rate of the screen. The window only draws axes, when they change.
import { Fft, Ring, niceStep } from './scope-engine.js';

const INK = '#16191a', PAPER = '#f8f9f8', HZ0 = 20;
let tool, gone = false;
const post = (m, t) => self.postMessage(m, t || []);
function unpack(buf) {
  const v = new DataView(buf), hl = v.getUint32(4, true), h = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 8, hl))); let o = 8 + hl + 4 * h.na; const take = () => { const a = new Float32Array(buf, o, h.n); o += 4 * h.n; return a; };
  h.raw = take(); h.ang = h.angle ? take() : null; h.probes = Array.from({ length: h.np }, take); return h;
}

// --- work per cycle ----------------------------------------------------------------------------------------------
class PV {
  constructor(canvas) { this.c = canvas; this.g = canvas.getContext('2d'); this.back = new OffscreenCanvas(1, 1); this.b = this.back.getContext('2d'); this.mode = 'lin'; this.keep = 0.86; this.V = []; this.P = []; this.A = []; this.done = []; this.top = 0; this.queue = []; this.pos = 0; this.seen = 0; }
  set(m) { Object.assign(this, m); if (m.cylinder || m.probe !== undefined) this.reset(); if (m.mode || m.keep != null) this.clear(); }
  layout(l) { this.l = l; for (const c of [this.c, this.back]) { c.width = Math.round(l.w * l.dpr); c.height = Math.round(l.h * l.dpr); } this.clear(); }
  reset() { this.V = []; this.P = []; this.A = []; this.done = []; this.last = null; this.top = 0; this.clear(); }
  clear() { if (!this.l) return; this.b.clearRect(0, 0, this.back.width, this.back.height); this.axis(true); }
  data(h) {
    const k = h.ids.indexOf(this.probe), C = this.cylinder; if (k < 0 || !C || !h.ang) return; const p = h.probes[k], P = C.period, n = C.V.length, shift = this.first - C.phase;
    for (let i = 0; i < h.n; i++) {
      const a = (((h.ang[i] + shift + P / 2) % P) + P) % P, x = (a / P) * n, j = x | 0, f = x - j, V = C.V[j % n] * (1 - f) + C.V[(j + 1) % n] * f; if (!(p[i] === p[i])) continue;
      if (this.last != null && a < this.last - P / 2) this.finish(); this.last = a; this.V.push(V); this.P.push(p[i]); this.A.push(a - P / 2);
    }
    this.n = h.n; this.rate = h.rate;
  }
  finish() { // one cycle is complete: its work, its peak, and into the background
    const { V, P, A } = this, C = this.cylinder; if (A.length > 20 && A[0] < -C.period / 2 + 20) { let W = 0, G = 0, top = 0; for (let i = 0; i < V.length; i++) { const j = (i + 1) % V.length, w = 0.5 * (P[i] + P[j]) * (V[j] - V[i]); W += w; if (C.period !== 720 || (A[i] >= -180 && A[i] < 180)) G += w; if (P[i] > top) top = P[i]; } this.done.push([W / C.vdisp, G / C.vdisp, top]); if (this.done.length > 100) this.done.shift(); this.fresh = true;
      if (this.l) { if (top / 1e5 > this.top || top / 1e5 < 0.45 * this.top) { this.top = 0; } this.axis(); const b = this.b; b.globalCompositeOperation = 'destination-out'; b.fillStyle = `rgba(0,0,0,${1 - this.keep})`; b.fillRect(0, 0, this.back.width, this.back.height); b.globalCompositeOperation = 'source-over'; this.path(b, V, P, A, true, 'rgba(37,125,224,.55)', 1.1); } }
    this.V = []; this.P = []; this.A = [];
  }
  axis(force) {
    const C = this.cylinder; if (!C) return; if (!this.top) { const t = Math.max(...this.done.slice(-12).map((d) => d[2] / 1e5), 2), s = niceStep(t / 4); this.top = Math.ceil((t * 1.04) / s) * s; force = true; if (this.l) this.b.clearRect(0, 0, this.back.width, this.back.height); }
    if (!force) return; const v = C.V.map((q) => q * 1e6), lo = Math.min(...v), hi = Math.max(...v); this.box = this.mode === 'log' ? [lo * 0.95, hi * 1.05, 0.4, Math.max(this.top * 1.25, 5)] : this.mode === 'angle' ? [-C.period / 2, C.period / 2, 0, this.top] : [0, hi * 1.03, 0, this.top]; post({ type: 'axis', box: this.box, mode: this.mode });
  }
  path(g, V, P, A, close, colour, width) {
    const { padL, padR, padT, padB, w, h, dpr } = this.l, [x0, x1, y0, y1] = this.box, L = this.mode === 'log', f = L ? Math.log : (q) => q, X = this.mode === 'angle' ? A : V, k = this.mode === 'angle' ? 1 : 1e6, sx = (w - padL - padR) / (f(x1) - f(x0)), sy = (h - padT - padB) / (f(y1) - f(y0));
    g.save(); g.scale(dpr, dpr); g.beginPath(); g.rect(padL, padT, w - padL - padR, h - padT - padB); g.clip(); g.beginPath(); let x = 0, y = 0; for (let i = 0; i < X.length; i++) { x = padL + (f(X[i] * k) - f(x0)) * sx; y = h - padB - (f(Math.max(P[i] / 1e5, 1e-3)) - f(y0)) * sy; if (i) g.lineTo(x, y); else g.moveTo(x, y); } if (close && this.mode !== 'angle') g.closePath(); g.strokeStyle = colour; g.lineWidth = width; g.lineJoin = 'round'; g.stroke(); g.restore(); return [x, y];
  }
  frame() {
    const g = this.g; if (!this.l || !this.box) return; g.clearRect(0, 0, this.c.width, this.c.height); g.drawImage(this.back, 0, 0);
    if (this.V.length > 1) { const [x, y] = this.path(g, this.V, this.P, this.A, false, INK, 2), d = this.l.dpr; g.fillStyle = INK; g.beginPath(); g.arc(x * d, y * d, 4 * d, 0, 7); g.fill(); }
    if (this.fresh) { this.fresh = false; const D = this.done, last = D.slice(-50), n = last.length, mean = last.reduce((s, d) => s + d[0], 0) / n, sd = Math.sqrt(last.reduce((s, d) => s + (d[0] - mean) ** 2, 0) / Math.max(n - 1, 1)); post({ type: 'work', net: mean, gross: last.reduce((s, d) => s + d[1], 0) / n, peak: D.at(-1)[2], cov: (100 * sd) / Math.abs(mean || 1), n, w: mean * this.cylinder.vdisp }); }
  }
}

// --- spectrogram ------------------------------------------------------------------------------------------------------
class Gram {
  constructor(canvas) { this.c = canvas; this.g = canvas.getContext('2d'); this.ring = new Ring(1 << 17, false); this.count = this.next = 0; this.pos = 0; this.speed = 0; this.mode = 'time'; this.size = 4096; this.span = 8; this.fmax = 0; this.lim = [30, 100]; this.pic = new OffscreenCanvas(1, 1); this.p = this.pic.getContext('2d', { willReadFrequently: true }); this.peak = -99; this.gen = -1; }
  set(m) { Object.assign(this, m); if (m.size) this.fft = null; if (m.mode || m.size || m.span || m.fmax != null || m.rpm || m.clear) this.renew(); }
  layout(l) { this.l = l; this.c.width = Math.round(l.w * l.dpr); this.c.height = Math.round(l.h * l.dpr); this.renew(); }
  renew() {
    if (!this.l) return; const { w, h, dpr, padL, padR, padT, padB } = this.l; this.W = Math.max(16, Math.round((w - padL - padR) * dpr)); this.H = Math.max(16, Math.round((h - padT - padB) * dpr)); this.pic.width = this.W; this.pic.height = this.H; this.p.fillStyle = PAPER; this.p.fillRect(0, 0, this.W, this.H); this.next = this.count; this.col = null; this.row = null; this.axis();
  }
  axis() { const top = Math.min(10000, (this.rate || 24000) * 0.45); this.f1 = this.fmax || top; this.log = !this.fmax; post({ type: 'gram', mode: this.mode, span: this.span, f0: this.log ? HZ0 : 0, f1: this.f1, log: this.log, lim: this.lim, rpm: this.rpm }); }
  data(h) {
    if (h.gen !== this.gen || h.rate !== this.rate) { this.gen = h.gen; this.rate = h.rate; this.count = this.next = 0; this.pos = 0; this.speed = h.rate; this.renew(); }
    this.ring.put(h.raw, this.count); this.count += h.n; this.now = h.v?.[0]; const t = performance.now(); if (this.t0) this.speed += (h.n / Math.max((t - this.t0) / 1000, 1e-3) - this.speed) * 0.01; this.t0 = t;
  }
  line(end) { // one spectrum -> one line of colours
    this.fft ||= new Fft(this.size); const P = this.fft.run(this.ring, end), N = this.mode === 'time' ? this.H : this.W, out = (this.out = this.out?.length === 4 * N ? this.out : new Uint8ClampedArray(4 * N)), k = this.size / this.rate, [lo, hi] = this.lim, map = this.map; let top = -99;
    const at = (q) => (this.log ? HZ0 * (this.f1 / HZ0) ** q : this.f1 * q) * k;
    for (let i = 0; i < N; i++) { const a = at(i / N), b = at((i + 1) / N); let e = 0; if (b - a < 1) { const x = (a + b) / 2, j = x | 0, t = x - j; e = P[j] * (1 - t) + (P[j + 1] || 0) * t; } else for (let j = Math.ceil(a); j <= b; j++) if (P[j] > e) e = P[j]; const v = 10 * Math.log10(Math.max(e, 1e-22) / 4e-10); if (v > top) top = v; const c = 3 * Math.max(0, Math.min(255, Math.round(((v - lo) / (hi - lo)) * 255))), o = 4 * (this.mode === 'time' ? N - 1 - i : i); out[o] = map[c]; out[o + 1] = map[c + 1]; out[o + 2] = map[c + 2]; out[o + 3] = 255; }
    this.peak = Math.max(top, this.peak - 0.02); const want = Math.ceil((this.peak + 2) / 10) * 10; if (want > this.lim[1] || want < this.lim[1] - 14) { this.lim = [want - 65, want]; this.axis(); } return out;
  }
  frame(now) {
    if (!this.l || !this.map || this.count < this.size) return; const dt = Math.min((now - (this.last || now)) / 1000, 0.1); this.last = now; const g = this.g, { dpr, padL, padT } = this.l, L = Math.round(padL * dpr), T = Math.round(padT * dpr);
    if (this.mode === 'time') { // columns enter at the right; the picture glides with a clock of its own
      const per = (this.span * this.rate) / this.W; if (this.next < this.count - this.span * this.rate) this.next = this.count - this.size; let k = 0;
      while (this.next + per <= this.count && k++ < 40) { this.next += per; const x = (this.col = (this.col ?? -1) + 1) % this.W; if (this.next >= this.size) this.p.putImageData(new ImageData(this.line(Math.floor(this.next)), 1, this.H), x, 0); }
      const goal = this.count - this.speed * 0.03; this.pos = Math.abs(goal - this.pos) > 0.5 * this.speed ? goal : this.pos + dt * this.speed * (1 + Math.max(-0.5, Math.min(1, (4 * (goal - this.pos)) / this.speed)));
      const late = Math.max(0, Math.min(this.W, (this.next - this.pos) / per)), c = ((this.col ?? 0) + 1) % this.W; g.fillStyle = PAPER; g.fillRect(L, T, this.W, this.H); g.save(); g.beginPath(); g.rect(L, T, this.W, this.H); g.clip(); g.drawImage(this.pic, c, 0, this.W - c, this.H, L + late, T, this.W - c, this.H); if (c) g.drawImage(this.pic, 0, 0, c, this.H, L + late + this.W - c, T, c, this.H); g.restore();
    } else { // one row per engine speed: the newest spectrum at the present speed
      const [a, b] = this.rpm; if (this.now > 0) { const y = Math.round((1 - (this.now - a) / (b - a)) * (this.H - 1)); if (y >= 0 && y < this.H) { const im = new ImageData(this.line(this.count), this.W, 1), y0 = this.row != null && Math.abs(y - this.row) < 40 ? this.row : y; for (let q = Math.min(y0, y); q <= Math.max(y0, y); q++) this.p.putImageData(im, 0, q); this.row = y; } else this.row = null; }
      g.fillStyle = PAPER; g.fillRect(L, T, this.W, this.H); g.drawImage(this.pic, L, T); if (this.row != null) { g.fillStyle = INK; g.fillRect(L, T + this.row, this.W, Math.max(1, dpr)); }
    }
  }
}

let n = 0, t0 = 0, busy = 0;
function loop(now) { if (gone) return; requestAnimationFrame(loop); const a = performance.now(); tool.frame(now); busy += performance.now() - a; n++; if (now - t0 > 500) { post({ type: 'rate', fps: (n * 1000) / (now - t0), ms: busy / n }); n = busy = 0; t0 = now; } }
self.onmessage = (e) => {
  const m = e.data; if (m instanceof ArrayBuffer) { tool?.data(unpack(m)); return; }
  if (m.start) { tool = m.start === 'pv' ? new PV(m.canvas) : new Gram(m.canvas); requestAnimationFrame(loop); } else if (m.layout) tool.layout(m.layout); else if (m.end) { gone = true; self.close(); } else tool.set(m);
};
