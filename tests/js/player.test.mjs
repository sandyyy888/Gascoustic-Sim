// The loudspeaker must never fall silent or click, however slowly the simulation delivers.
import assert from 'node:assert'; import test from 'node:test'; import fs from 'node:fs'; import vm from 'node:vm';
const file = new URL('../../src/gascoustic/gui/static/player.js', import.meta.url);
function make() { let P; const g = { AudioWorkletProcessor: class { constructor() { this.port = {}; } }, registerProcessor: (_, c) => { P = c; }, sampleRate: 48000, Math, Float32Array }; vm.runInNewContext(fs.readFileSync(file, 'utf8'), g); return new P(); }
let noise = 1; const rnd = () => { noise = (noise * 16807) % 2147483647; return noise / 2147483647 - 0.5; };
let RPM = 5600, CYCLE = 120 / RPM; // a V8: eight pulses a cycle, no two alike, every cycle a little different
const engine = () => { let amp = []; return (t) => { const c = t / CYCLE, k = Math.floor(c * 8); amp[k] ??= 1 + 0.25 * Math.sin(k % 8) + 0.1 * rnd(); const x = (c * 8) % 1; return 0.3 * amp[k] * Math.exp(-6 * x) * Math.sin(2 * Math.PI * 3 * x); }; };
const flute = () => (t) => 0.3 * Math.sin(2 * Math.PI * 587 * t) + 0.05 * Math.sin(2 * Math.PI * 1174 * t);
function play(p, source, { speed, seconds, cycle = 0, jitter = 0, from = 0, events = {} }) {
  const out = []; let sent = from, due = 0; const block = 240;
  for (let n = 0; n < seconds * 48000; n += 128) {
    for (const [t, f] of Object.entries(events)) if (n / 48000 >= +t) { f(p); delete events[t]; }
    due += 128 * (typeof speed === 'function' ? speed(n / 48000) : speed); const lump = block * (jitter ? 1 + Math.round(Math.abs(rnd()) * jitter) : 1);
    while (due >= lump) { const x = new Float32Array(lump); for (let i = 0; i < lump; i++) x[i] = source((sent + i) / 48000); sent += lump; due -= lump; p.take({ x, cycle }); }
    const o = [[new Float32Array(128), new Float32Array(128)]]; p.process(null, o); out.push(...o[0][0]);
  }
  return out;
}
const rms = (x, a, n) => { let s = 0; for (let i = a; i < a + n; i++) s += x[i] * x[i]; return Math.sqrt(s / n); };
function check(x, name, from = 0.6, steepest) {
  const a = Math.round(from * 48000), all = rms(x, a, x.length - a), win = Math.round(CYCLE * 48000); let low = 9, step = 0;
  for (let i = a; i + win < x.length; i += win >> 1) low = Math.min(low, rms(x, i, win)); for (let i = a; i < x.length; i++) step = Math.max(step, Math.abs(x[i] - x[i - 1]));
  assert(low > 0.6 * all, `${name}: falls to ${(low / all).toFixed(2)} of its loudness`); assert(step < steepest, `${name}: clicks, step ${step.toFixed(3)}`);
}
const steep = (f) => { let m = 0; for (let i = 1; i < 48000; i++) m = Math.max(m, Math.abs(f(i / 48000) - f((i - 1) / 48000))); return 1.25 * m; };
for (const speed of [0.25, 0.42, 0.7, 0.95, 1, 1.05]) {
  test(`engine at ${speed} of real time`, () => { const p = make(), s = engine(); check(play(p, s, { speed, seconds: 8, cycle: CYCLE, jitter: 3 }), `engine ${speed}`, 0.6, steep(engine())); assert.equal(p.breaks, 0); });
  test(`flute at ${speed} of real time`, () => { const p = make(), s = flute(); check(play(p, s, { speed, seconds: 6, jitter: 3 }), `flute ${speed}`, 0.6, steep(s)); assert.equal(p.breaks, 0); });
}
test('the firing frequency stays right when the simulation is slow', () => {
  const x = play(make(), engine(), { speed: 0.42, seconds: 6, cycle: CYCLE }), f0 = (RPM / 120) * 8, at = (f) => { let c = 0, s = 0; for (let i = 48000; i < 48000 * 5; i++) { const w = 0.5 - 0.5 * Math.cos((2 * Math.PI * (i - 48000)) / (48000 * 4)); c += w * x[i] * Math.cos((2 * Math.PI * f * i) / 48000); s += w * x[i] * Math.sin((2 * Math.PI * f * i) / 48000); } return Math.hypot(c, s); };
  let best = 0, f = 0; for (let q = 0.4 * f0; q < 1.3 * f0; q += 0.5) if (at(q) > best) { best = at(q); f = q; } assert(Math.abs(f / f0 - 1) < 0.01, `${f} instead of ${f0}`);
});
test('a pause of the simulation of 0.3 s is bridged', () => { const x = play(make(), engine(), { speed: (t) => (t > 3 && t < 3.3 ? 0 : 1), seconds: 6, cycle: CYCLE }); check(x, 'bridge', 0.6, steep(engine())); });
test('an edit does not interrupt the sound', () => { const p = make(), x = play(p, engine(), { speed: 0.6, seconds: 6, cycle: CYCLE, events: { 2.5: (q) => q.take('flush'), 4: (q) => q.take('flush') } }); check(x, 'edit', 0.6, steep(engine())); assert.equal(p.next, -1); });
test('silent soon after the simulation stops, without a click', () => { const x = play(make(), engine(), { speed: (t) => (t < 2 ? 1 : 0), seconds: 4, cycle: CYCLE }); assert(rms(x, 48000 * 3, 48000) < 1e-3); let step = 0; for (let i = 48000; i < x.length; i++) step = Math.max(step, Math.abs(x[i] - x[i - 1])); assert(step < steep(engine())); });
test('after a pause it starts again', () => { const p = make(), x = play(p, engine(), { speed: (t) => (t > 2 && t < 3.5 ? 0 : 1), seconds: 6, cycle: CYCLE, events: { 2: (q) => q.take('hush') } }); assert(rms(x, 48000 * 2.5, 24000) < 1e-3); check(x.slice(48000 * 4), 'again', 0.1, steep(engine())); });
test('idling single at 800 rpm on a slow computer', () => {
  const keep = CYCLE; CYCLE = 0.15; const p = make(), s = engine(), x = play(p, s, { speed: 0.42, seconds: 10, cycle: CYCLE }); check(x, 'idle', 1.2, steep(engine())); assert.equal(p.breaks, 0); CYCLE = keep;
});
test('never far behind', () => { const p = make(); play(p, engine(), { speed: 1.2, seconds: 8, cycle: CYCLE }); assert(p.w - p.r < 48000 * 0.7); });
