// The fast graphs. They run in a thread of their own (scope-worker.js), so nothing the window does can
// slow them down. Every sample of every probe arrives in a stream, 200 blocks per second; each picture
// shows the newest data there is, as often as the screen can show a new picture.
import { scaleFor } from './palette.js';

const N = 1 << 17; // samples kept per signal: 5 s at 24 kHz
const STEP = 16; // long time spans are drawn from the two extremes of every 16 samples
const BINS = 480, F0 = 20, F1 = 16000, RANGE = 85; // spectrum: steps, Hz, Hz, dB from top to bottom
const P0 = 4e-10; // (20 micropascal) squared
const WINDOW_GAIN = 1.5; // a Hann window spreads one tone over neighbouring lines by this factor

const aWeight = (f) => {
  const q = f * f;
  return (12194 ** 2 * q * q) / ((q + 20.6 ** 2) * Math.sqrt((q + 107.7 ** 2) * (q + 737.9 ** 2)) * (q + 12194 ** 2)) * 1.2589;
};
const rgb = (h) => [1, 3, 5].map((k) => parseInt(h.slice(k, k + 2), 16) / 255);
const niceStep = (raw) => { const p = 10 ** Math.floor(Math.log10(raw)), q = raw / p; return (q > 5 ? 10 : q > 2 ? 5 : q > 1 ? 2 : 1) * p; };
const db = (e) => 10 * Math.log10(Math.max(e, 1e-22) / P0);

// Smallest range an axis shows, so that numerical dust is not blown up to a signal.
const FLOOR = { pressure: 2, sound: 0.02, total_pressure: 2, temperature: 0.5, density: 1e-4, velocity: 0.02, mass_flow: 1e-7, mach: 1e-4 };

// The last samples of one signal. Positions are running numbers; the memory is used in a circle.
class Ring {
  constructor(n = N, thin = true) {
    this.n = n; this.mask = n - 1; this.a = new Float32Array(n + 1);
    this.buf = null; this.up = 0; // copy on the graphics chip, complete up to this number
    this.far = thin ? new Ring((n / STEP) * 2, false) : null;
  }
  put(src, at) {
    const { a, n, mask } = this, i = at & mask, k = Math.min(src.length, n - i);
    a.set(k === src.length ? src : src.subarray(0, k), i);
    if (k < src.length) a.set(src.subarray(k), 0);
    if (i === 0 || k < src.length) a[n] = a[0]; // one sample twice, so that a line may cross the end
    if (this.far) this.thin(Math.floor(at / STEP), Math.floor((at + src.length) / STEP));
  }
  thin(from, to) {
    const { a, mask, far } = this;
    for (let j = from; j < to; j++) {
      let lo = Infinity, hi = -Infinity, il = 0, ih = 0;
      for (let i = j * STEP, e = i + STEP; i < e; i++) { const y = a[i & mask]; if (y < lo) { lo = y; il = i; } if (y > hi) { hi = y; ih = i; } }
      if (hi < lo) lo = hi = NaN;
      const k = (2 * j) & far.mask; far.a[k] = il <= ih ? lo : hi; far.a[k + 1] = il <= ih ? hi : lo;
      if (k === 0) far.a[far.n] = far.a[0];
    }
  }
}

// --- drawing with the graphics chip ----------------------------------------------------------------
const VERT = `#version 300 es
precision highp float;
in float y0, y1, a0, a1;
uniform vec2 res, mapX, mapY; uniform float half_, base, crank;
out float d;
void main() {
  float i = float(gl_InstanceID) + base;
  vec2 A = vec2(mix(i, a0, crank) * mapX.x + mapX.y, y0 * mapY.x + mapY.y);
  vec2 B = vec2(mix(i + 1.0, a1, crank) * mapX.x + mapX.y, y1 * mapY.x + mapY.y);
  bool bad = (crank > 0.5 && B.x < A.x - 1.0) || isnan(y0) || isnan(y1);
  vec2 t = B - A; float L = length(t); t = L > 1e-4 ? t / L : vec2(1.0, 0.0);
  float side = float(gl_VertexID & 1) * 2.0 - 1.0, end = float(gl_VertexID >> 1), w = half_ + 1.0;
  vec2 p = mix(A, B, end) + vec2(-t.y, t.x) * side * w + t * (end * 2.0 - 1.0) * half_ * 0.6;
  d = side * w;
  gl_Position = bad ? vec4(2.0, 2.0, 2.0, 1.0) : vec4(p / res * 2.0 - 1.0, 0.0, 1.0);
}`;
const FRAG = `#version 300 es
precision highp float;
in float d; uniform float half_; uniform vec4 colour; out vec4 o;
void main() { float a = clamp(half_ + 0.5 - abs(d), 0.0, 1.0) * colour.a; o = vec4(colour.rgb * a, a); }`;

class Chip {
  constructor(canvas, force) { // a chip that is only emulated is slower than plain drawing: it does not count
    const g = (this.g = canvas.getContext('webgl2', { alpha: true, antialias: false, powerPreference: 'low-power', failIfMajorPerformanceCaveat: !force }));
    if (!g) throw new Error('no graphics chip');
    this.canvas = canvas; this.key = null;
    this.setup();
    canvas.addEventListener?.('webglcontextlost', (e) => { e.preventDefault(); this.lost = true; });
    canvas.addEventListener?.('webglcontextrestored', () => { this.lost = false; this.renew = true; this.cache = null; this.setup(); });
  }
  setup() {
    const g = this.g, p = g.createProgram();
    for (const [type, src] of [[g.VERTEX_SHADER, VERT], [g.FRAGMENT_SHADER, FRAG]]) {
      const s = g.createShader(type); g.shaderSource(s, src); g.compileShader(s); g.attachShader(p, s);
      if (!g.getShaderParameter(s, g.COMPILE_STATUS) && !g.isContextLost()) throw new Error(g.getShaderInfoLog(s));
    }
    g.linkProgram(p); g.useProgram(p);
    this.at = ['y0', 'y1', 'a0', 'a1'].map((n) => g.getAttribLocation(p, n));
    this.un = Object.fromEntries(['res', 'mapX', 'mapY', 'half_', 'base', 'crank', 'colour'].map((n) => [n, g.getUniformLocation(p, n)]));
    for (const a of this.at) { g.enableVertexAttribArray(a); g.vertexAttribDivisor(a, 1); }
    g.enable(g.BLEND); g.blendFunc(g.ONE, g.ONE_MINUS_SRC_ALPHA);
  }
  clear() { const g = this.g; g.disable(g.SCISSOR_TEST); g.clearColor(0, 0, 0, 0); g.clear(g.COLOR_BUFFER_BIT); g.enable(g.SCISSOR_TEST); }
  // Start a picture. `draw` paints a background that only changes when `key` does.
  begin(key, draw) {
    const g = this.g, { width: W, height: H } = this.canvas;
    if (!draw) { this.clear(); return; }
    let c = this.cache;
    if (!c || c.W !== W || c.H !== H) {
      if (c) { g.deleteFramebuffer(c.fb); g.deleteTexture(c.tex); }
      c = this.cache = { W, H, tex: g.createTexture(), fb: g.createFramebuffer(), key: null };
      g.bindTexture(g.TEXTURE_2D, c.tex); g.texStorage2D(g.TEXTURE_2D, 1, g.RGBA8, W, H);
      g.bindFramebuffer(g.FRAMEBUFFER, c.fb); g.framebufferTexture2D(g.FRAMEBUFFER, g.COLOR_ATTACHMENT0, g.TEXTURE_2D, c.tex, 0);
    }
    if (c.key !== key) { g.bindFramebuffer(g.FRAMEBUFFER, c.fb); this.clear(); draw(); c.key = key; }
    g.bindFramebuffer(g.READ_FRAMEBUFFER, c.fb); g.bindFramebuffer(g.DRAW_FRAMEBUFFER, null); g.disable(g.SCISSOR_TEST);
    g.blitFramebuffer(0, 0, W, H, 0, 0, W, H, g.COLOR_BUFFER_BIT, g.NEAREST);
    g.bindFramebuffer(g.FRAMEBUFFER, null); g.enable(g.SCISSOR_TEST);
  }
  end() {}
  sync(r, count) { // send what is new since the last picture
    const g = this.g, { a, n } = r;
    if (!r.buf || this.renew) { r.buf = g.createBuffer(); g.bindBuffer(g.ARRAY_BUFFER, r.buf); g.bufferData(g.ARRAY_BUFFER, a, g.DYNAMIC_DRAW); r.up = count; return; }
    const fresh = count - r.up; if (fresh <= 0) return;
    g.bindBuffer(g.ARRAY_BUFFER, r.buf);
    if (fresh >= n) g.bufferSubData(g.ARRAY_BUFFER, 0, a);
    else {
      const i = r.up & r.mask, k = Math.min(fresh, n - i);
      g.bufferSubData(g.ARRAY_BUFFER, i * 4, a, i, k + 1); if (i === 0) g.bufferSubData(g.ARRAY_BUFFER, n * 4, a, n, 1);
      if (fresh > k) g.bufferSubData(g.ARRAY_BUFFER, 0, a, 0, fresh - k);
    }
    r.up = count;
  }
  region(x, y, w, h) { const g = this.g, H = this.canvas.height; g.viewport(x, H - y - h, w, h); g.scissor(x, H - y - h, w, h); g.uniform2f(this.un.res, w, h); }
  line(ring, ang, i0, n, mapX, mapY, colour, alpha, half) {
    const g = this.g, u = this.un, [Y0, Y1, A0, A1] = this.at, F = g.FLOAT;
    g.uniform2f(u.mapX, mapX[0], mapX[1]); g.uniform2f(u.mapY, mapY[0], mapY[1]); g.uniform1f(u.half_, half); g.uniform1f(u.crank, ang ? 1 : 0);
    g.uniform4f(u.colour, colour[0], colour[1], colour[2], alpha);
    for (let done = 0; done < n;) { // at most two pieces: up to the end of the ring, and from its start
      const s = (i0 + done) & ring.mask, k = Math.min(n - done, ring.n - s);
      g.bindBuffer(g.ARRAY_BUFFER, ring.buf); g.vertexAttribPointer(Y0, 1, F, false, 4, s * 4); g.vertexAttribPointer(Y1, 1, F, false, 4, s * 4 + 4);
      g.bindBuffer(g.ARRAY_BUFFER, (ang || ring).buf); g.vertexAttribPointer(A0, 1, F, false, 4, s * 4); g.vertexAttribPointer(A1, 1, F, false, 4, s * 4 + 4);
      g.uniform1f(u.base, done); g.drawArraysInstanced(g.TRIANGLE_STRIP, 0, 4, k); done += k;
    }
  }
}

// --- the same without a graphics chip: straight into the pixels ----------------------------------------
class Plain {
  constructor(canvas) { this.canvas = canvas; this.c = canvas.getContext('2d', { willReadFrequently: true }); this.lo = this.hi = new Float32Array(0); }
  begin(key, draw) {
    const { width: w, height: h } = this.canvas;
    if (!this.img || this.img.width !== w || this.img.height !== h) { this.img = new ImageData(w, h); this.show = this.px = new Uint32Array(this.img.data.buffer); this.cache = null; }
    if (!draw) { this.px.fill(0); return; }
    this.cache ||= { px: new Uint32Array(w * h), key: null };
    if (this.cache.key !== key) { this.px = this.cache.px; this.px.fill(0); draw(); this.px = this.show; this.cache.key = key; }
    this.px.set(this.cache.px);
  }
  end() { this.c.putImageData(this.img, 0, 0); }
  sync() {}
  region(x, y, w, h) { this.o = [x, y, w, h]; if (this.lo.length < w + 2) { this.lo = new Float32Array(w + 2); this.hi = new Float32Array(w + 2); } }
  line(ring, ang, i0, n, mapX, mapY, colour, alpha, half) {
    const [ox, oy, w, h] = this.o, { a: y, mask } = ring, a = ang?.a, { lo, hi, px } = this, W = this.canvas.width, H = this.canvas.height;
    lo.fill(1e9, 0, w + 2); hi.fill(-1e9, 0, w + 2);
    const kx = mapX[0], bx = mapX[1], ky = -mapY[0], by = h - mapY[1]; let X0 = NaN, Y0 = NaN;
    for (let k = 0; k <= n; k++) { // which heights does the curve touch in each column?
      const i = (i0 + k) & mask, X = (a ? a[i] : k) * kx + bx, Y = y[i] * ky + by;
      if (X >= X0 && X >= 0 && X0 <= w && Y === Y && Y0 === Y0) {
        const cut = X0 < 0, first = cut ? Y0 - ((Y - Y0) * X0) / (X - X0) : Y0; let c = cut ? 0 : X0 | 0; const e = Math.min(X | 0, w);
        if (c === e) { if (Y < first) { if (Y < lo[c]) lo[c] = Y; if (first > hi[c]) hi[c] = first; } else { if (first < lo[c]) lo[c] = first; if (Y > hi[c]) hi[c] = Y; } }
        else for (let s = (Y - Y0) / (X - X0), p = first; c <= e; c++) { const q = c === e ? Y : Y0 + s * (c + 1 - X0); if (p < lo[c]) lo[c] = p; if (q < lo[c]) lo[c] = q; if (p > hi[c]) hi[c] = p; if (q > hi[c]) hi[c] = q; p = q; }
      }
      X0 = X; Y0 = Y;
    }
    const col = ((colour[2] * 255) << 16) | ((colour[1] * 255) << 8) | (colour[0] * 255), top = Math.max(0, -oy), bottom = Math.min(h, H - oy) - 1;
    for (let c = 0; c < w; c++) {
      if (hi[c] < lo[c]) continue;
      const r = hi[c] - lo[c], soft = Math.min(r / 2, 0.5), p = lo[c] + soft, q = hi[c] - soft, steep = r > 1.5 ? Math.min(half - 0.4, 1) : 0;
      const y0 = Math.max(top, Math.ceil(p - half - 1)), y1 = Math.min(bottom, Math.floor(q + half));
      for (let v = y0, j = (oy + y0) * W + ox + c; v <= y1; v++, j += W) {
        const m = v + 0.5, d = m < p ? p - m : m > q ? m - q : 0, cov = d < half - 0.5 ? 1 : half + 0.5 - d;
        if (cov <= 0) continue;
        const A = (cov * alpha * 255) | 0; if (A > px[j] >>> 24) px[j] = ((A << 24) | col) >>> 0;
        if (steep > 0) { const B = (A * steep) | 0; if (c > 0 && B > px[j - 1] >>> 24) px[j - 1] = ((B << 24) | col) >>> 0; if (c < w - 1 && B > px[j + 1] >>> 24) px[j + 1] = ((B << 24) | col) >>> 0; }
      }
    }
  }
}
const painter = (canvas, how) => {
  if (how !== 'plain') try { return new Chip(canvas, how === 'chip'); } catch { /* no usable graphics chip */ }
  return new Plain(canvas);
};

// --- spectrum ------------------------------------------------------------------------------------------
class Fft { // of n real samples, by a complex transform of half the length
  constructor(n) {
    const h = n / 2, F = Float64Array; Object.assign(this, { n, h, re: new F(h), im: new F(h), power: new F(h), cs: new F(h), sn: new F(h), win: new F(n), rev: new Uint32Array(h), sum: 0 });
    for (let i = 0; i < h; i++) { this.cs[i] = Math.cos((2 * Math.PI * i) / n); this.sn[i] = -Math.sin((2 * Math.PI * i) / n); }
    for (let i = 0, b = Math.log2(h); i < h; i++) { let r = 0; for (let k = 0; k < b; k++) r |= ((i >> k) & 1) << (b - 1 - k); this.rev[i] = r; }
    for (let i = 0; i < n; i++) { this.win[i] = 0.5 - 0.5 * Math.cos((2 * Math.PI * i) / n); this.sum += this.win[i]; }
  }
  run(ring, end) { // mean square of the tone at each line, from the n samples that end at `end`
    const { n, h, re, im, cs, sn, rev, win, power } = this, { a, mask } = ring, s = end - n; let mean = 0;
    for (let i = 0; i < n; i++) mean += a[(s + i) & mask];
    mean /= n;
    for (let i = 0; i < h; i++) { const j = rev[i]; re[j] = (a[(s + 2 * i) & mask] - mean) * win[2 * i]; im[j] = (a[(s + 2 * i + 1) & mask] - mean) * win[2 * i + 1]; }
    for (let half = 1; half < h; half <<= 1) {
      const len = half * 2, step = n / len;
      for (let i = 0; i < h; i += len) for (let k = 0, j = i, t = 0; k < half; k++, j++, t += step) {
        const e = j + half, wr = cs[t], wi = sn[t], xr = re[e] * wr - im[e] * wi, xi = re[e] * wi + im[e] * wr;
        re[e] = re[j] - xr; im[e] = im[j] - xi; re[j] += xr; im[j] += xi;
      }
    }
    const g = 2 / (this.sum * this.sum);
    for (let k = 1; k < h; k++) {
      const j = h - k, er = 0.5 * (re[k] + re[j]), ei = 0.5 * (im[k] - im[j]), or = 0.5 * (im[k] + im[j]), oi = 0.5 * (re[j] - re[k]);
      const xr = er + or * cs[k] - oi * sn[k], xi = ei + oi * cs[k] + or * sn[k]; power[k] = (xr * xr + xi * xi) * g;
    }
    power[0] = 0; return power;
  }
}

// The pitch of a steady tone: the shift at which the signal looks like itself again (normalised, after McLeod).
function pitchOf(ring, end, rate) {
  const n = 1536, step = Math.max(1, Math.round(rate / 24000)), R = rate / step, top = Math.min(n - 256, Math.ceil(R / 45)), { a, mask } = ring, x = new Float32Array(n + top); let mean = 0, peak = 0;
  for (let i = 0; i < x.length; i++) { x[i] = a[(end - (x.length - i) * step) & mask]; mean += x[i]; } mean /= x.length; for (let i = 0; i < x.length; i++) { x[i] -= mean; peak = Math.max(peak, Math.abs(x[i])); } if (peak < 2e-4) return null;
  const s = new Float32Array(top + 1), low = Math.floor(R / 3000); let e0 = 0; for (let i = 0; i < n; i++) e0 += x[i] * x[i];
  let e1 = e0, sank = false, best = 0; for (let k = 1; k <= top; k++) { e1 += x[n + k - 1] ** 2 - x[k - 1] ** 2; let c = 0; for (let i = 0; i < n; i++) c += x[i] * x[i + k]; s[k] = (2 * c) / (e0 + e1); if (s[k] < 0.3) sank = true; if (sank && k >= low && s[k] > best) best = s[k]; }
  if (best < 0.8) return null; sank = false; for (let k = 1; k < top; k++) { if (s[k] < 0.3) sank = true; if (sank && k >= low && s[k] > 0.92 * best && s[k] >= s[k - 1] && s[k] >= s[k + 1]) { const d = s[k - 1] - 2 * s[k] + s[k + 1]; return R / (k + (d ? (0.5 * (s[k - 1] - s[k + 1])) / d : 0)); } } return null;
}

export class ScopeEngine {
  constructor(traces, spectrum, post, how) {
    Object.assign(this, { traces, spectrum, post, strips: [], rings: [], order: [], turns: [], arrive: [], ang: new Ring(N, false), raw: new Ring(N, false) });
    Object.assign(this, { count: 0, pos: 0, rate: 24000, speed: 24000, lag: 0.03, gen: -1, span: 0.02, history: 0, zoom: [0, 1], cursors: [null, null], hold: false, paused: false, hover: null, lay: null, v: null, frames: 0, busy: 0, edit: 0, dirty: true });
    this.p = painter(traces, how); this.q = painter(spectrum, how); this.chip = this.p instanceof Chip;
    this.bars = new Ring(512, false); this.tops = new Ring(512, false); this.db = new Float32Array(BINS).fill(-200); this.peak = new Float32Array(BINS).fill(-200);
    this.stat = performance.now(); this.out = new Float64Array(4 + 7 * 64); this.rows = [];
  }

  // --- from the window ------------------------------------------------------------------------------------
  set(m) {
    const held = this.hold; Object.assign(this, m); this.dirty = true;
    if (m.strips) { // several signals may share one graph: `row` says which; the scale belongs to the graph
      if (!m.regroup) this.gen = -2; this.strips = m.strips.map((s, i) => ({ row: i, ...s, rgb: rgb(s.colour) }));
      const n = Math.max(0, ...this.strips.map((s) => s.row + 1)); this.rows = Array.from({ length: n }, (_, i) => ({ axis: null, small: 0, fixed: m.fixed?.[i] || null })); this.edit++;
    }
    if (m.fixed && !m.strips) { this.rows.forEach((r, i) => { r.fixed = m.fixed[i] || null; r.axis = null; }); this.edit++; }
    if (m.zoom) this.force = true;
    if (m.export) this.table();
    if (held && this.hold === false) this.reset();
    if (m.clear) this.reset();
    if (m.source != null) this.quiet();
  }
  layout(l) {
    this.lay = l; this.force = this.dirty = true; this.edit++;
    for (const [c, w, h] of [[this.traces, l.w, l.h], [this.spectrum, l.sw, l.sh]]) { const W = Math.max(1, Math.round(w * l.dpr)), H = Math.max(1, Math.round(h * l.dpr)); if (c.width !== W || c.height !== H) { c.width = W; c.height = H; } }
  }
  quiet() { this.db.fill(-200); this.peak.fill(-200); this.la = this.lz = null; }
  reset() { this.count = this.pos = this.turns.length = this.arrive.length = 0; for (const r of [this.ang, this.raw, ...this.rings]) { r.up = 0; if (r.far) r.far.up = 0; } this.edit++; this.quiet(); }

  data(buf) {
    const v = new DataView(buf), hl = v.getUint32(4, true), h = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 8, hl)));
    let o = 8 + hl + 4 * h.na; const take = () => { const a = new Float32Array(buf, o, h.n); o += 4 * h.n; return a; };
    if (h.gen !== this.gen || h.rate !== this.rate) { this.gen = h.gen; this.rate = this.speed = h.rate; this.order = h.ids; this.reset(); }
    this.v = h.v; this.t = h.t; if (this.hold) { this.news = true; return; } // the picture is held; the figures go on
    this.crank = !!h.angle; this.period = h.period || 720; this.field = !!h.field;
    this.raw.put(take(), this.count);
    if (h.angle) {
      const a = take(); let last = this.count ? this.ang.a[(this.count - 1) & this.ang.mask] : 0; this.ang.put(a, this.count);
      for (let i = 0; i < a.length; i++) { if (a[i] < last - 1) this.turns.push(this.count + i); last = a[i]; } // a new cycle starts here
      if (this.turns.length > 64) this.turns.splice(0, this.turns.length - 40);
    }
    for (let k = 0; k < h.np; k++) (this.rings[k] ||= new Ring()).put(take(), this.count);
    this.count += h.n;
    const now = performance.now(), q = this.arrive; q.push([now, h.n]); while (q.length > 2 && now - q[0][0] > 1000) q.shift();
    if (q.length > 4) {
      let s = 0, gap = 0; for (let i = 1; i < q.length; i++) { s += q[i][1]; gap = Math.max(gap, q[i][0] - q[i - 1][0]); }
      const w = (now - q[0][0]) / 1000; if (w > 0.05) this.speed += (s / w - this.speed) * 0.1; this.lag += (Math.min(gap / 1000 + 0.006, 0.12) - this.lag) * 0.05;
    }
  }

  // --- one picture ----------------------------------------------------------------------------------------
  frame(now) {
    const t0 = performance.now(), dt = Math.min((now - (this.last || now)) / 1000, 0.1); this.last = now;
    const still = this.paused || this.hold;
    if (this.lay && this.count > 8 && (!still || this.dirty)) {
      this.dirty = false; this.frames++;
      if (!still) { // a clock of its own that glides after the data, so that bursts in the stream stay invisible
        const goal = this.count - Math.max(this.speed * this.lag, 4), err = goal - this.pos, sp = Math.max(this.speed, 1);
        this.pos = Math.abs(err) > 0.6 * sp ? goal : this.pos + dt * sp * (1 + Math.max(-0.6, Math.min(1.5, (4 * err) / sp)));
      }
      const end = Math.max(2, Math.min(Math.floor(this.pos), this.count - 1));
      this.drawTraces(end); this.drawSpectrum(end, still ? 0 : dt); this.report();
      if (!this.crank && !this.field && !still && now - (this.tuned || 0) > 120 && this.count > 8192) { this.tuned = now; this.post({ type: 'pitch', f: pitchOf(this.raw, end, this.rate) }); }
    } else if (this.news && !this.paused) { this.frames++; this.report(); }
    this.news = false;
    this.busy += performance.now() - t0;
    if (now - this.stat > 500) {
      const q = this.arrive, w = now - this.stat;
      this.post({ type: 'rate', chip: this.chip, idle: this.paused, fps: (this.frames * 1000) / w, ms: this.busy / Math.max(this.frames, 1), data: q.length > 2 && now - q[q.length - 1][0] < 400 ? ((q.length - 1) * 1000) / (now - q[0][0]) : 0 });
      this.frames = this.busy = 0; this.stat = now;
    }
  }

  window(end) { // which samples to show: number of the first one, how many
    const have = Math.min(this.count, N - 4096), R = this.rate;
    if (this.crank) { // back to the same angle one cycle ago
      const { a, mask } = this.ang, T = this.turns; let k = T.length - 1; while (k >= 0 && T[k] > end) k--;
      const longest = Math.min(have - 2, Math.round(1.2 * R));
      if (k < 0) return { i0: Math.max(0, end - longest), n: Math.min(end, longest), cycle: -1 };
      const now = a[end & mask]; let lo = k > 0 ? T[k - 1] : Math.max(0, T[k] - longest), hi = T[k]; while (lo < hi) { const m = (lo + hi) >> 1; if (a[m & mask] <= now) lo = m + 1; else hi = m; }
      const i0 = Math.max(lo - 1, end - longest, 0); return { i0, n: end - i0, cycle: k };
    }
    const w = Math.max(16, Math.min(Math.round(this.span * R), have - 2));
    if (this.field) { // a short experiment: the picture grows with it, then follows
      let s = 5e-5; for (let k = 0; s * R < end && k < 40; k++) s *= [2, 2.5, 2][k % 3];
      this.show = Math.min(s, this.span); const n = Math.min(w, end); return { i0: end - n, n };
    }
    // like an oscilloscope: start where the first signal rises through its middle, so that waves stand still
    let first = Math.max(end - w, 1); const r = this.rings[this.trigger || 0];
    if (r && this.count > 2.2 * w) {
      const { a, mask } = r; let lo = Infinity, hi = -Infinity; for (let i = end - w; i <= end; i++) { const y = a[i & mask]; if (y < lo) lo = y; if (y > hi) hi = y; }
      const mid = 0.5 * (lo + hi), low = mid - 0.12 * (hi - lo); let above = a[first & mask] > mid;
      if (hi > lo) for (let i = first, k = 0; k < w; i--, k++) {
        if (a[i & mask] > mid) above = true;
        else if (above) { let j = i; while (j > i - w && a[j & mask] > low && a[j & mask] <= mid) j--; if (a[j & mask] <= low) { first = i; break; } above = false; }
      }
    }
    return { i0: first, n: w };
  }

  axis(r, quantity, given, lo, hi, now, rows) { // limits in shown units; they move in steps, so that the grid stands still
    const S = scaleFor(quantity, lo, hi, given), min = (FLOOR[quantity] ?? Math.max(1e-6, 1e-3 * Math.abs(hi))) * S.k; let a = lo * S.k + S.o, b = hi * S.k + S.o; const x = r.axis;
    if (r.fixed) { if (x) return false; [a, b] = r.fixed; const st = niceStep((b - a) / rows), T = []; for (let k = Math.ceil(a / st - 1e-9); k * st <= b + 1e-9 * st; k++) T.push(k * st); r.axis = { a, b, ticks: T, ...S }; return true; }
    if (b - a < min) { const m = (a + b) / 2; a = m - min / 2; b = m + min / 2; }
    if (x && x.unit === S.unit && a >= x.a && b <= x.b) { if (b - a > 0.42 * (x.b - x.a)) r.small = now; if (now - r.small < 1500) return false; }
    const room = 0.05 * (b - a), st = niceStep((b - a + 2 * room) / rows), h = st / 2; let A = Math.floor((a - room) / h) * h; const B = Math.ceil((b + room) / h) * h;
    if (lo >= 0 && S.o === 0 && A < 0) A = 0; // what cannot be negative does not get a negative scale
    const T = []; for (let k = Math.ceil(A / st - 1e-9); k * st <= B + 1e-9 * st; k++) T.push(k * st);
    r.axis = { a: A, b: B, ticks: T, ...S }; r.small = now; return true;
  }

  drawTraces(end) {
    const l = this.lay, d = l.dpr, p = this.p, now = this.last, { i0, n, cycle } = this.window(end), crank = this.crank, W = Math.round((l.w - l.padL - l.padR) * d), [za, zb] = this.zoom, wide = zb - za;
    let changed = this.force; this.force = false; const len = this.field ? Math.max(this.show * this.rate, 1) : n; this.shown = { i0, n, len };
    if (n < 2) { p.begin(); p.end(); return; }
    // samples inside the zoomed part: by number when time runs along the axis, by angle in an engine
    const cut = crank ? 0 : Math.floor(za * len), j0 = i0 + cut, many = crank ? n : Math.max(2, Math.min(n - cut, Math.ceil(wide * len) + 1)), g0 = za * this.period, g1 = zb * this.period, part = crank && wide < 1;
    const far = !crank && many > 6 * W, ang = crank ? this.ang : null, A = this.ang.a, M = this.ang.mask; if (crank) p.sync(this.ang, this.count);
    const range = this.rows.map(() => [Infinity, -Infinity, null, null]);
    for (const s of this.strips) {
      const ring = this.rings[this.order.indexOf(s.id)]; s.now = null; s.ring = ring; if (!ring) continue;
      const { a, mask } = ring, R = range[s.row]; let lo = Infinity, hi = -Infinity, sum = 0, m = 0;
      for (let i = j0; i <= j0 + many && i < this.count; i++) { if (part) { const q = A[i & M]; if (q < g0 || q > g1) continue; } const y = a[i & mask]; if (y === y) { if (y < lo) lo = y; if (y > hi) hi = y; sum += y; m++; } }
      if (!m) continue;
      s.now = [lo, hi, sum / m, a[(i0 + n) & mask]]; if (lo < R[0]) R[0] = lo; if (hi > R[1]) R[1] = hi; R[2] ??= s.quantity; R[3] ??= s.unit;
    }
    this.rows.forEach((r, k) => { const [lo, hi, q, unit] = range[k]; if (q && l.rows[k] && this.axis(r, q, unit, lo, hi, now, l.rows[k].h > 72 ? 4 : 2)) { changed = true; this.edit++; } });
    const todo = [];
    for (const s of this.strips) {
      const row = l.rows[s.row], x = this.rows[s.row]?.axis; if (!s.now || !row || !x || row.y + row.h < 0 || row.y > l.h) continue; // no data, or scrolled out of sight
      const H = Math.round(row.h * d), edge = 6 * d, use = far ? s.ring.far : s.ring; p.sync(use, far ? 2 * Math.floor(this.count / STEP) : this.count);
      todo.push({ s, ring: use, box: [Math.round(l.padL * d), Math.round(row.y * d), W, H], mapY: [((H - 2 * edge) * x.k) / (x.b - x.a), edge + ((x.o - x.a) / (x.b - x.a)) * (H - 2 * edge)] });
    }
    const first = far ? 2 * Math.ceil(j0 / STEP) : j0, count = far ? 2 * Math.floor(many / STEP) - 2 : many, mapX = crank ? [W / (this.period * wide), (-za * W) / wide] : [(W * (far ? STEP / 2 : 1)) / (len * wide), (-(za * len - cut) * W) / (len * wide)];
    if (crank && this.history && cycle > 0) p.begin(`${this.gen} ${this.edit} ${this.history} ${za} ${zb} ${this.turns[cycle]}`, () => { // the cycles before this one change only once per cycle
      for (const t of todo) {
        p.region(...t.box);
        for (let c = this.history; c >= 1; c--) { const b = this.turns[cycle - c + 1], a = this.turns[cycle - c]; if (a != null && a > this.count - N + 4096) p.line(t.ring, ang, a, b - a - 1, mapX, t.mapY, t.s.rgb, 0.32 - (0.22 * c) / this.history, 0.6 * d); }
      }
    }); else p.begin();
    for (const t of todo) { p.region(...t.box); p.line(t.ring, ang, first, count, mapX, t.mapY, t.s.rgb, 1, 0.9 * d); }
    p.end(); p.renew = false;
    if (changed) this.post({ type: 'axes', rows: this.rows.map((r) => r.axis && { a: r.axis.a, b: r.axis.b, ticks: r.axis.ticks, unit: r.axis.unit }) });
    const ms = (len / this.rate) * 1000, t0 = this.field ? (i0 / this.rate) * 1000 : 0, tell = () => this.post({ type: 'xaxis', crank, period: this.period, span: crank ? this.period : ms, from: crank ? g0 : t0 + za * ms, to: crank ? g1 : t0 + zb * ms }), x = `${crank ? this.period : len} ${za} ${zb}`;
    if (x !== this.xaxis || changed) { this.xaxis = x; tell(); } else if (this.field && i0 > 0 && now - (this.xpost || 0) > 80) { this.xpost = now; tell(); }
  }

  drawSpectrum(end, dt) {
    const l = this.lay, d = l.dpr, q = this.q, n = this.field ? 4096 : this.rate > 34000 ? 16384 : 8192, H = l.sh - l.specB, w = l.sw - l.specL; q.begin();
    if (w < 20 || H < 20 || this.count < (this.field ? 512 : 2048)) { q.end(); return; }
    const h = n / 2;
    if (this.fft?.n !== n || this.fftRate !== this.rate) {
      this.fft = new Fft(n); this.fftRate = this.rate;
      this.weight = Float64Array.from({ length: h }, (_, k) => aWeight(Math.max((k * this.rate) / n, 1)) ** 2);
      this.edge = Float64Array.from({ length: BINS + 1 }, (_, i) => (F0 * (F1 / F0) ** (i / BINS) * n) / this.rate);
    }
    const P = this.fft.run(this.raw, end), W = this.weight, E = this.edge; let z = 0, aw = 0; for (let k = 1; k < h; k++) { z += P[k]; aw += P[k] * W[k]; }
    const g = 1 - Math.exp(-dt / 0.125); // sound level meters call this "fast"
    this.lz = this.lz == null ? z : this.lz + g * (z - this.lz); this.la = this.la == null ? aw : this.la + g * (aw - this.la);
    const f = 1 - Math.exp(-dt / 0.045), D = this.db, pk = this.peak; let top = -200;
    for (let i = 0; i < BINS; i++) { // the strongest line in each step; where lines are wider than steps, interpolate
      let e = 0; const a = E[i], b = E[i + 1]; if (b >= h) { D[i] = pk[i] = NaN; continue; }
      if (b - a < 1) { const x = (a + b) / 2, j = Math.floor(x), t = x - j; e = P[j] * (1 - t) + P[Math.min(j + 1, h - 1)] * t; } else for (let k = Math.ceil(a); k <= b; k++) if (P[k] > e) e = P[k];
      const v = db(e); D[i] = D[i] !== D[i] || D[i] < -150 ? v : D[i] + f * (v - D[i]); pk[i] = Math.max(D[i], (pk[i] !== pk[i] ? -200 : pk[i]) - 12 * dt); if (D[i] > top) top = D[i];
    }
    const want = Math.ceil((top + 3) / 10) * 10; if (this.top == null || want > this.top || want < this.top - 14) { this.top = want; this.seen = null; }
    if (this.seen !== l) { this.seen = l; this.post({ type: 'saxis', top: this.top, bottom: this.top - RANGE }); }
    const X = Math.round(w * d), Y = Math.round(H * d), mapX = [X / BINS, (0.5 * X) / BINS], mapY = [Y / RANGE, ((RANGE - this.top) * Y) / RANGE], c = rgb(this.specColour || '#16191a');
    q.region(Math.round(l.specL * d), 0, X, Y);
    for (const [r, src, alpha, half] of [[this.tops, pk, 0.28, 0.6], [this.bars, D, 1, 0.8]]) { r.a.set(src); r.up = 0; q.sync(r, r.n); q.line(r, null, 0, BINS - 1, mapX, mapY, c, alpha, half * d); }
    q.end(); q.renew = false;
  }

  sample(f) { // number of the sample at a share of the whole axis
    const { i0, n, len } = this.shown; if (f == null) return null; let at = null;
    if (this.crank) { const { a, mask } = this.ang, want = f * this.period; let best = Infinity; for (let i = i0; i <= i0 + n; i++) { const e = Math.abs(a[i & mask] - want); if (e < best) { best = e; at = i; } } } else at = i0 + Math.round(f * len);
    return at > this.count - 1 || at < 0 ? null : at;
  }
  report() { // the numbers of this picture, for the window
    if (!this.shown) return;
    const o = this.out, hv = this.hover, level = (e) => (e > 0 ? db(e / WINDOW_GAIN) : NaN), [za, zb] = this.zoom; let k = 0;
    o[k++] = level(this.la); o[k++] = level(this.lz); o[k++] = hv?.spec != null ? this.db[Math.max(0, Math.min(BINS - 1, Math.floor(hv.spec * BINS)))] : NaN; o[k++] = this.strips.length;
    const at = [hv?.x == null ? null : this.sample(za + hv.x * (zb - za)), this.sample(this.cursors[0]), this.sample(this.cursors[1])];
    for (const s of this.strips) {
      const x = s.now, S = this.rows[s.row]?.axis; if (!x || !S || k > o.length - 7) { o.fill(NaN, k, k + 7); k += 7; continue; }
      for (const v of x) o[k++] = v * S.k + S.o;
      for (const i of at) o[k++] = i == null ? NaN : s.ring.a[i & s.ring.mask] * S.k + S.o;
    }
    this.post({ type: 'values', a: o.slice(0, k), v: this.v, t: this.t });
  }
  table() { // what the graphs show, as columns of numbers
    if (!this.shown) return; const { i0, n, len } = this.shown, [za, zb] = this.zoom, I = [], X = [];
    for (let i = i0; i < Math.min(i0 + n, this.count); i++) { const x = this.crank ? this.ang.a[i & this.ang.mask] : ((i - i0) / this.rate) * 1000, f = this.crank ? x / this.period : (i - i0) / len; if (f >= za && f <= zb) { I.push(i); X.push(x + (this.field ? (i0 / this.rate) * 1000 : 0)); } }
    const S = [...I.keys()].sort((a, b) => X[a] - X[b]), S2 = (s) => this.rows[s.row]?.axis || { k: 1, o: 0, unit: '' };
    this.post({ type: 'table', crank: this.crank, x: S.map((j) => X[j]), ids: this.strips.map((s) => s.id), units: this.strips.map((s) => S2(s).unit), cols: this.strips.map((s) => (s.ring ? S.map((j) => s.ring.a[I[j] & s.ring.mask] * S2(s).k + S2(s).o) : [])), f: Array.from({ length: BINS }, (_, i) => F0 * (F1 / F0) ** ((i + 0.5) / BINS)), db: [...this.db] });
  }
}

export { Fft, Ring, niceStep }; // also used by the live tools
