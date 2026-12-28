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
  assert.ok(Math.abs(e.shown.n - 960) <= 2, `samples shown: ${e.shown.n}`); const [a, b] = got.axes.strips; assert.equal(a.unit, 'bar'); assert.equal(a.a, 0); assert.ok(a.b >= 81 && a.b <= 100); assert.ok(b.a < -1 && b.b > 1);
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
  const s = e.strips[1], row = LAY.rows[1], want = row.y + row.h - 6 - ((3 - s.axis.a) / (s.axis.b - s.axis.a)) * (row.h - 12), x = 300; let sum = 0, at = 0;
  for (let y = row.y; y < row.y + row.h; y++) { const A = e.p.px[y * LAY.w + x] >>> 24; sum += A; at += A * (y + 0.5); } assert.ok(Math.abs(at / sum - want) < 0.05, `painted at ${at / sum}, axis says ${want}`); assert.ok(Math.abs(sum / 255 - 1.8) < 0.05, `line width ${sum / 255}`);
});
