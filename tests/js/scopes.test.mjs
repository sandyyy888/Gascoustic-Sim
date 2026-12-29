// The graph engine without a browser: levels, axes, cycles, reduction of long spans, even motion.
import assert from 'node:assert/strict';
import test from 'node:test';
import { ScopeEngine } from '../../src/gascoustic/gui/static/scope-engine.js';

globalThis.ImageData = class { constructor(w, h) { this.width = w; this.height = h; this.data = new Uint8ClampedArray(4 * w * h); } };
const canvas = () => ({ width: 1, height: 1, getContext: (kind) => (kind === '2d' ? { putImageData(img) { this.img = img; } } : null) });
const LAY = { w: 700, h: 200, dpr: 1, padL: 40, padR: 10, rows: [{ y: 0, h: 99 }, { y: 100, h: 99 }], sw: 400, sh: 300, specL: 30, specB: 20 };

function message(head, ...arrays) {
  let h = JSON.stringify({ na: 0, np: arrays.length - 1 - (head.angle ? 1 : 0), n: arrays[0].length, gen: 1, t: 0, ...head }); h += ' '.repeat((8 - ((h.length + 8) % 8)) % 8);
  const buf = new ArrayBuffer(8 + h.length + arrays.reduce((s, a) => s + 4 * a.length, 0)), v = new DataView(buf); v.setUint32(0, 5, true); v.setUint32(4, h.length, true);
  new Uint8Array(buf, 8, h.length).set(new TextEncoder().encode(h)); let o = 8 + h.length; for (const a of arrays) { new Float32Array(buf, o, a.length).set(a); o += 4 * a.length; } return buf;
}
function engine(strips) {
  const got = {}, all = [], e = new ScopeEngine(canvas(), canvas(), (m) => { got[m.type] = m; all.push(m); }); e.set({ strips }); e.layout(LAY); return { e, got, all };
}
const wave = (n, from, f) => Float32Array.from({ length: n }, (_, i) => f((from + i) / 24000));
const STRIPS = [{ id: 'a', quantity: 'pressure', colour: '#257de0' }, { id: 'b', quantity: 'velocity', colour: '#f47230' }];

test('a tone of 1 Pa reads 94 dB, in the level and in the spectrum', () => {
  const { e, got } = engine(STRIPS), f = (t) => Math.SQRT2 * Math.sin(2 * Math.PI * 1000 * t);
  for (let k = 0; k < 300; k++) { const y = wave(120, 120 * k, f); e.data(message({ rate: 24000, ids: ['a', 'b'] }, y, y, y)); e.frame(1000 + k * 5); }
  const [dba, dbz] = got.values.a; assert.ok(Math.abs(dba - 93.98) < 0.05, `A-weighted ${dba}`); assert.ok(Math.abs(dbz - 93.98) < 0.05, `unweighted ${dbz}`);
  assert.ok(Math.abs(Math.max(...e.db.filter((v) => v === v)) - 93.98) < 1.5, 'peak of the spectrum (a tone between two lines may read up to 1.4 dB low)');
});

test('the A-weighting lowers 100 Hz by 19.1 dB', () => {
  const { e, got } = engine(STRIPS), f = (t) => Math.SQRT2 * Math.sin(2 * Math.PI * 100 * t);
  for (let k = 0; k < 300; k++) { const y = wave(120, 120 * k, f); e.data(message({ rate: 24000, ids: ['a', 'b'] }, y, y, y)); e.frame(1000 + k * 5); }
  assert.ok(Math.abs(got.values.a[1] - got.values.a[0] - 19.1) < 0.15, `${got.values.a[1] - got.values.a[0]}`);
});

test('an engine graph shows exactly the newest cycle, and an absolute pressure never gets a negative axis', () => {
  const { e, got } = engine(STRIPS); let n = 0;
  for (let k = 0; k < 200; k++) { // 3000 rpm: 0.75 degrees per sample, 960 samples per cycle
    const ang = Float32Array.from({ length: 120 }, (_, i) => ((n + i) * 0.75) % 720), p = ang.map((a) => 1e5 + 8e6 * Math.exp(-(((a - 370) / 20) ** 2))), u = ang.map((a) => Math.sin(a / 57.3)); n += 120;
    e.data(message({ rate: 24000, ids: ['a', 'b'], angle: 1, period: 720, v: [] }, u, ang, p, u)); e.frame(1000 + k * 5);
  }
  assert.ok(Math.abs(e.shown.n - 960) <= 2, `samples shown: ${e.shown.n}`); const [a, b] = got.axes.rows; assert.equal(a.unit, 'bar'); assert.equal(a.a, 0); assert.ok(a.b >= 81 && a.b <= 100); assert.ok(b.a < -1 && b.b > 1);
  e.set({ hover: { x: 370 / 720 } }); e.frame(3000); assert.ok(Math.abs(got.values.a[4 + 4] - 81) < 0.5, 'value under the pointer'); assert.ok(a.ticks.length >= 2 && a.ticks.length <= 6);
});

test('a single sharp peak survives in a long time span', () => {
  const { e } = engine(STRIPS); e.set({ span: 1 });
  for (let k = 0; k < 500; k++) { const y = wave(120, 120 * k, (t) => (Math.round(t * 24000) === 47000 ? 5 : Math.sin(300 * t))); e.data(message({ rate: 24000, ids: ['a', 'b'] }, y, y, y)); }
  const far = e.rings[1].far, j = 2 * Math.floor(47000 / 16); assert.equal(Math.max(far.a[j & far.mask], far.a[(j + 1) & far.mask]), 5);
});

test('data in bursts still moves evenly', () => {
  const { e } = engine(STRIPS); let sent = 0; const pos = [], real = performance.now; let clock = 0; performance.now = () => clock;
  try {
    for (let k = 0; k < 600; k++) { // pictures at 144 Hz, data only every 25 ms in bursts of five blocks
      clock = k * 6.944; while (sent * 5 < Math.floor(clock / 25) * 25) { const y = wave(120, 120 * sent, (t) => Math.sin(900 * t)); e.data(message({ rate: 24000, ids: ['a', 'b'] }, y, y, y)); sent++; }
      e.frame(clock); if (k > 300) pos.push(e.pos);
    }
  } finally { performance.now = real; }
  const step = pos.slice(1).map((p, i) => p - pos[i]), mean = step.reduce((a, b) => a + b) / step.length; assert.ok(Math.abs(mean / 166.7 - 1) < 0.03, `mean ${mean}`); assert.ok(Math.max(...step) < 1.35 * mean && Math.min(...step) > 0.65 * mean, `${Math.min(...step)} to ${Math.max(...step)}`);
});

test('the curve is painted where the axis says', () => {
  const { e } = engine(STRIPS); for (let k = 0; k < 60; k++) { const y = new Float32Array(120).fill(3); e.data(message({ rate: 24000, ids: ['a', 'b'] }, y, y, y)); e.frame(1000 + 5 * k); }
  const s = e.rows[1].axis, row = LAY.rows[1], want = row.y + row.h - 6 - ((3 - s.a) / (s.b - s.a)) * (row.h - 12), x = 300; let sum = 0, at = 0;
  for (let y = row.y; y < row.y + row.h; y++) { const A = e.p.px[y * LAY.w + x] >>> 24; sum += A; at += A * (y + 0.5); } assert.ok(Math.abs(at / sum - want) < 0.05, `painted at ${at / sum}, axis says ${want}`); assert.ok(Math.abs(sum / 255 - 1.8) < 0.05, `line width ${sum / 255}`);
});

const feed = (e, blocks, f, g = f) => { for (let k = 0; k < blocks; k++) { e.n0 = (e.n0 || 0) + 1; const at = 120 * (e.n0 - 1); e.data(message({ rate: 24000, ids: ['a', 'b'] }, wave(120, at, f), wave(120, at, f), wave(120, at, g))); e.frame((e.clock = (e.clock || 1000) + 5)); } };

test('two probes in one graph share one scale', () => {
  const { e, got } = engine([{ ...STRIPS[1], id: 'a', row: 0 }, { ...STRIPS[1], row: 0 }]); feed(e, 60, () => 3, (t) => 9 + Math.sin(900 * t));
  assert.equal(got.axes.rows.length, 1); assert.ok(got.axes.rows[0].a <= 3 && got.axes.rows[0].b >= 10); assert.ok(Math.abs(got.values.a[4] - 3) < 1e-6 && Math.abs(got.values.a[4 + 7 + 1] - 10) < 0.02);
});

test('zoom and cursors read the right moment', () => { // a ramp: the value tells the time
  const { e, got } = engine(STRIPS); e.set({ span: 0.02, trigger: 5 }); feed(e, 100, (t) => t * 1000); e.set({ cursors: [0.25, 0.75] }); feed(e, 1, (t) => t * 1000); const at = 4 + 7, v = got.values.a;
  assert.ok(Math.abs(v[at + 6] - v[at + 5] - 10) < 0.06, `10 ms apart, measured ${v[at + 6] - v[at + 5]}`);
  e.set({ zoom: [0.5, 0.6], hover: { x: 0.5 } }); feed(e, 1, (t) => t * 1000); const w = got.values.a, lo = w[at], hi = w[at + 1]; assert.ok(Math.abs(hi - lo - 2) < 0.12, `2 ms wide, measured ${hi - lo}`); assert.ok(Math.abs(w[at + 4] - (lo + hi) / 2) < 0.06, 'pointer in the middle of the zoomed part'); assert.ok(Math.abs(got.xaxis.to - got.xaxis.from - 2) < 0.01);
});

test('zooming into a cycle shows and measures only these angles', () => {
  const { e, got } = engine(STRIPS); e.set({ zoom: [350 / 720, 400 / 720] }); let n = 0;
  for (let k = 0; k < 60; k++) { const ang = Float32Array.from({ length: 120 }, (_, i) => ((n + i) * 0.75) % 720); n += 120; e.data(message({ rate: 24000, ids: ['a', 'b'], angle: 1, period: 720, v: [] }, ang, ang, ang, ang)); e.frame(1000 + 5 * k); }
  assert.ok(Math.abs(got.values.a[4 + 7] - 350) < 1 && Math.abs(got.values.a[4 + 7 + 1] - 400) < 1, `${got.values.a[11]} to ${got.values.a[12]}`); const px = e.p.px, row = LAY.rows[1], cols = []; for (let x = 0; x < LAY.w; x++) for (let y = row.y; y < row.y + row.h; y++) if (px[y * LAY.w + x]) { cols.push(x); break; } assert.ok(cols[0] <= LAY.padL + 2 && cols.at(-1) >= LAY.w - LAY.padR - 3, `painted from ${cols[0]} to ${cols.at(-1)}`);
});

test('a held picture stands still while the figures go on', () => {
  const { e, got, all } = engine(STRIPS); feed(e, 60, (t) => Math.sin(900 * t)); e.set({ hold: true }); feed(e, 1, () => 0); const before = [...e.p.px].reduce((a, b) => (a * 31 + b) | 0, 7), n = all.length; feed(e, 40, () => 5);
  assert.equal([...e.p.px].reduce((a, b) => (a * 31 + b) | 0, 7), before); assert.ok(all.slice(n).filter((m) => m.type === 'values').length >= 40); e.set({ hold: false }); feed(e, 40, () => 5); assert.ok(Math.abs(got.values.a[4 + 7 + 3] - 5) < 1e-6);
});

test('the table holds what is seen', () => {
  const { e, got } = engine(STRIPS); feed(e, 80, () => 101325, (t) => 7 * t); e.set({ export: true }); const t = got.table; assert.deepEqual(t.units, ['kPa', 'm/s']); assert.ok(Math.abs(t.x.length - 480) <= 2, `${t.x.length} rows for 20 ms`); assert.ok(t.cols[0].every((v) => Math.abs(v - 101.325) < 1e-3)); assert.ok(Math.abs((t.cols[1].at(-1) - t.cols[1][0]) / (t.x.at(-1) - t.x[0]) - 0.007) < 1e-5);
});

test('the tuner finds the pitch, also of a tone whose fundamental is weak', () => {
  for (const [f, tones] of [[440, [1, 0.4, 0.2]], [146.83, [0.1, 1, 0.8, 0.5]], [1174.7, [1, 0.1]]]) {
    const { e, got } = engine(STRIPS), y = (t) => tones.reduce((s, a, k) => s + a * Math.sin(2 * Math.PI * f * (k + 1) * t + k), 0); feed(e, 120, y); assert.ok(Math.abs(1200 * Math.log2(got.pitch.f / f)) < 2, `${f} Hz read as ${got.pitch.f}`);
  }
  const { e, got } = engine(STRIPS); feed(e, 120, () => Math.random() - 0.5); assert.equal(got.pitch.f, null, 'noise has no pitch');
});
