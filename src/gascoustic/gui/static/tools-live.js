// Window side of the live tools: choices, axes and read-outs. The pictures come from tools-live-worker.js.
import { FONT } from './palette.js';
import { INK, INK2, GRID, PAPER, SEQUENTIAL, el, show, ticksOf } from './tools-charts.js';

const PAD = { padL: 52, padR: 14, padT: 10, padB: 38 };
const logTicks = (a, b) => { const out = []; for (let e = -1; e < 5; e++) for (const m of [1, 2, 5]) { const v = m * 10 ** e; if (v >= a && v <= b) out.push(v); } return out; };

class Live { // two canvases: axes below, the moving picture above
  constructor(kind, v, api) {
    this.v = v; this.grid = el('canvas'); const c = el('canvas'); this.box = el('div', { className: 't-live' }, this.grid, c); this.rate = el('span', { className: 'quiet' }); this.w = new Worker('/static/tools-live-worker.js', { type: 'module' }); const o = c.transferControlToOffscreen(); this.w.postMessage({ start: kind, canvas: o }, [o]); this.w.onmessage = (e) => this.on(e.data); this.w.onerror = (e) => v.say(`The live picture stopped: ${e.message}`);
    this.offs = [api.on('stream', (buf) => this.w.postMessage(buf, [buf]))]; this.ro = new ResizeObserver(() => this.layout()); this.ro.observe(this.box); this.handlers = {};
  }
  layout() { const w = this.box.clientWidth, h = this.box.clientHeight; if (w < 80 || h < 80) return; this.size = [w, h]; this.w.postMessage({ layout: { w, h, dpr: Math.min(devicePixelRatio || 1, 2), ...PAD } }); this.draw?.(); }
  set(m) { this.w.postMessage(m); }
  on(m) { if (m.type === 'rate') { this.rate.textContent = `${Math.round(m.fps)} pictures per second`; this.rate.title = `${m.ms.toFixed(1)} ms of work each`; } else this.handlers[m.type]?.(m); }
  paper() { const [w, h] = this.size, d = Math.min(devicePixelRatio || 1, 2), c = this.grid; c.width = Math.round(w * d); c.height = Math.round(h * d); const g = c.getContext('2d'); g.setTransform(d, 0, 0, d, 0, 0); g.fillStyle = PAPER; g.fillRect(0, 0, w, h); g.font = `400 13px ${FONT}`; g.textBaseline = 'middle'; g.fillStyle = INK2; return [g, w, h]; }
  // axes: [[value, text], ...] and functions from value to pixels
  axes(xs, X, ys, Y, xname, yname, lines = true) { const [g, w, h] = this.paper(), B = h - PAD.padB; g.lineWidth = 1; g.textAlign = 'right'; for (const [v, t] of ys) { const y = Math.round(Y(v)) + 0.5; if (lines) { g.strokeStyle = GRID; g.beginPath(); g.moveTo(PAD.padL, y); g.lineTo(w - PAD.padR, y); g.stroke(); } g.fillText(t, PAD.padL - 7, y); } g.textAlign = 'center'; for (const [v, t] of xs) g.fillText(t, Math.max(PAD.padL, Math.min(w - PAD.padR - 8, X(v))), B + 12); g.fillText(xname, (PAD.padL + w - PAD.padR) / 2, h - 9); g.save(); g.translate(9, B / 2); g.rotate(-Math.PI / 2); g.fillText(yname, 0, 0); g.restore(); return [g, w, h]; }
  close() { this.offs.forEach((f) => f()); this.ro.disconnect(); this.w.postMessage({ end: true }); setTimeout(() => this.w.terminate(), 200); }
}

function pv(v, c, api, kit) {
  if (!c.engine) { v.build('This tool needs an engine.'); return null; }
  const L = new Live('pv', v, api), cyl = kit.pick(c.cylinders.map((q) => [q, q]), c.cylinders[0]), mode = kit.pick([['lin', 'pressure over volume'], ['log', 'the same, logarithmic'], ['angle', 'pressure over crank angle']], 'lin'), fade = kit.pick([['0', 'only the last one'], ['0.86', 'a few, fading'], ['0.985', 'many']], '0.86'), add = kit.button('Place a pressure probe there', () => api.send('probe_add', { node: cyl.value, quantity: 'pressure' }), 'primary'), none = el('p', { className: 't-note', textContent: 'There is no pressure probe in this cylinder yet.' }), dd = {}; let vol = null, probes = [];
  const F = el('dl', { className: 't-facts' }, ...[['net', 'Net indicated mean pressure'], ['gross', 'Power strokes only'], ['peak', 'Peak pressure, last cycle'], ['w', 'Work per cycle'], ['cov', 'Variation from cycle to cycle']].map(([k, t]) => el('div', {}, el('dt', { textContent: t }), (dd[k] = el('dd', { textContent: '\u2013' })))));
  v.build('The area inside the loop is the work of one cycle. The thick line is the cycle that is running right now.', kit.label('Cylinder', cyl), none, add, kit.label('Show', mode), kit.label('Earlier cycles', fade), F, L.rate); v.show(L.box);
  const choose = () => { const p = probes.find((q) => q.node === cyl.value && q.quantity === 'pressure'), C = vol?.cylinders.find((q) => q.id === cyl.value); none.hidden = add.hidden = !!p; if (C) L.set({ cylinder: C, first: vol.first_phase, probe: p?.id ?? null }); };
  cyl.onchange = choose; mode.onchange = () => L.set({ mode: mode.value }); fade.onchange = () => L.set({ keep: +fade.value });
  L.handlers.axis = (m) => { L.draw = () => { const [x0, x1, y0, y1] = m.box, log = m.mode === 'log', f = log ? Math.log : (q) => q, X = (q) => PAD.padL + ((f(q) - f(x0)) / (f(x1) - f(x0))) * (L.size[0] - PAD.padL - PAD.padR), Y = (q) => L.size[1] - PAD.padB - ((f(q) - f(y0)) / (f(y1) - f(y0))) * (L.size[1] - PAD.padT - PAD.padB), [tx, sx] = log ? [logTicks(x0, x1), 0] : m.mode === 'angle' ? [Array.from({ length: Math.round((x1 - x0) / 90) + 1 }, (_, i) => x0 + 90 * i), 90] : ticksOf(x0, x1, 6), [ty, sy] = log ? [logTicks(y0, y1), 0] : ticksOf(y0, y1, 6); L.axes(tx.map((q) => [q, show(q, sx)]), X, ty.map((q) => [q, show(q, sy)]), Y, m.mode === 'angle' ? 'Crank angle after firing dead centre, degrees' : 'Volume, cc', 'Pressure, bar'); }; if (L.size) L.draw(); };
  const txt = (k, t) => { if (dd[k].textContent !== t) dd[k].textContent = t; };
  L.handlers.work = (m) => { txt('net', `${(m.net / 1e5).toFixed(2)} bar`); txt('gross', `${(m.gross / 1e5).toFixed(2)} bar`); txt('peak', `${(m.peak / 1e5).toFixed(1)} bar`); txt('w', `${m.w.toFixed(0)} J`); txt('cov', m.n < 10 ? '\u2013' : `${m.cov.toFixed(1)} % (${m.n} cycles)`); };
  L.offs.push(api.on('probes', (m) => { probes = m.items; choose(); })); new kit.Task(api).run('volumes').then((r) => { vol = r; probes = r.probes; choose(); }, (e) => v.say(e.message)); return L;
}

function spectrogram(v, c, api, kit) {
  const L = new Live('spectrogram', v, api), project = api.project(), items = [...c.mics.map((m, i) => [`mic|${i}`, m.label])], src = kit.pick(items, `mic|${project?.listen?.[0] === 'mic' ? project.listen[1] : 0}`), across = kit.pick([['time', 'time'], ...(c.engine ? [['rpm', 'engine speed']] : [])], 'time'), f = kit.pick([['0', 'up to 10 kHz, logarithmic'], ['500', 'up to 500 Hz'], ['1000', 'up to 1 kHz'], ['2000', 'up to 2 kHz'], ['5000', 'up to 5 kHz']], c.engine ? '1000' : '0'), size = kit.pick([['2048', 'fast changes'], ['4096', 'balanced'], ['8192', 'fine tones'], ['16384', 'very fine tones']], '4096'), span = kit.pick([['4', '4 s'], ['8', '8 s'], ['20', '20 s'], ['60', '1 min']], '8'), sl = kit.label('Time shown', span), run = kit.button('Run up through all speeds', () => sweep(), 'primary'), rl = el('div', {}, run), at = el('output', { className: 'quiet' }), meta = project?.meta || {}; let ramp = 0, info = null;
  v.build('Dark lines are tones. In a run-up the orders of the engine fan out from the corner, and resonances of the pipes stay where they are.', kit.label('Listen at', src), kit.label('Across', across), kit.label('Frequencies', f), kit.label('Sharp for', size), sl, rl, at, L.rate); v.show(L.box);
  const range = [Math.max(800, c.idle * 0.9), c.redline]; L.set({ map: SEQUENTIAL, size: 4096, span: 8, fmax: +f.value, rpm: range });
  src.onchange = () => { const [k, i] = src.value.split('|'); api.send('listen', { kind: k, id: k === 'mic' ? +i : i }); }; across.onchange = () => { L.set({ mode: across.value }); sl.hidden = across.value !== 'time'; rl.hidden = across.value === 'time'; }; across.onchange(); f.onchange = () => L.set({ fmax: +f.value }); size.onchange = () => L.set({ size: +size.value }); span.onchange = () => L.set({ span: +span.value });
  const stop = () => { clearInterval(ramp); ramp = 0; run.textContent = 'Run up through all speeds'; };
  function sweep() { if (ramp) { stop(); return; } const back = c.rpm || range[0], t0 = performance.now(), T = 16000; L.set({ clear: true }); run.textContent = 'Stop'; api.send('mode', { value: 'dyno' }); ramp = setInterval(() => { const q = (performance.now() - t0) / T; if (q >= 1) { stop(); api.send('set', { name: 'rpm', value: Math.round(back) }); return; } api.send('set', { name: 'rpm', value: range[0] + (range[1] - range[0]) * q }); }, 40); }
  L.handlers.gram = (m) => { info = m; L.draw = () => { const [w, h] = L.size, W = w - PAD.padL - PAD.padR, H = h - PAD.padT - PAD.padB, q = m.log ? (z) => Math.log(z / m.f0) / Math.log(m.f1 / m.f0) : (z) => (z - m.f0) / (m.f1 - m.f0), [tf, sf] = m.log ? [[20, 50, 100, 200, 500, 1000, 2000, 5000, 10000].filter((z) => z <= m.f1), 0] : ticksOf(0, m.f1, 6), ft = tf.map((z) => [z, z >= 1000 && m.log ? `${z / 1000}k` : show(z, sf)]);
    if (m.mode === 'time') { const [tt, st] = ticksOf(-m.span, 0, 6); L.axes(tt.map((z) => [z, z === 0 ? 'now' : show(z, st)]), (z) => PAD.padL + (z / m.span + 1) * W, ft, (z) => PAD.padT + (1 - q(z)) * H, 'Time, s', 'Frequency, Hz', false); }
    else { const [r0, r1] = m.rpm, [tr, sr] = ticksOf(r0, r1, 7); L.axes(ft, (z) => PAD.padL + q(z) * W, tr.map((z) => [z, show(z, sr)]), (z) => PAD.padT + (1 - (z - r0) / (r1 - r0)) * H, 'Frequency, Hz', 'Engine speed, rpm', false); } }; if (L.size) L.draw(); };
  L.box.addEventListener('pointermove', (e) => { if (!info || !L.size) return; const r = L.box.getBoundingClientRect(), x = (e.clientX - r.left - PAD.padL) / (L.size[0] - PAD.padL - PAD.padR), y = 1 - (e.clientY - r.top - PAD.padT) / (L.size[1] - PAD.padT - PAD.padB); if (x < 0 || x > 1 || y < 0 || y > 1) { at.textContent = ''; return; } const hz = (z) => (info.log ? info.f0 * (info.f1 / info.f0) ** z : info.f0 + z * (info.f1 - info.f0)), F = hz(info.mode === 'time' ? y : x), rpm = info.mode === 'rpm' ? info.rpm[0] + y * (info.rpm[1] - info.rpm[0]) : 0; at.textContent = `${show(F)} Hz${rpm ? ` at ${show(Math.round(rpm))} rpm: order ${show(F / (rpm / 60))}` : ''}`; });
  L.stop = stop; void meta; return L;
}

export function open(kind, container, api, kit) {
  const v = new kit.View(container, api); let L = null; v.build('One moment');
  kit.context(api).then((c) => { if (!v.closed) L = (kind === 'pv' ? pv : spectrogram)(v, c, api, kit); }, (e) => { v.build('This tool cannot start.'); v.form.append(v.note); v.say(e.message); });
  return () => { L?.stop?.(); L?.close(); v.close(); };
}
void INK;
