// Probe recordings of the captured cycle: one strip per probe, one shared time axis and playhead.
import { FONT, PROBE_LIGHT, QUANTITY, chipInk, fit, num, scaleFor, tickText, ticks } from './palette.js';

const INK = '#16191a', INK2 = '#545c5e', GRID = '#dfe3e2', PAPER = '#f8f9f8';
const PAD_L = 46, PAD_R = 14;
const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };

export class Strips {
  constructor(root, on) { Object.assign(this, { root, on, rows: [], cap: null, phase: 0, hover: null }); }

  setProbes(items, quantities, listen) {
    this.items = items;
    this.root.replaceChildren();
    if (!items.length) {
      this.root.append(el('p', { className: 'empty', textContent: 'No probes yet. Click any pipe, cylinder or chamber in the machine above to measure there.' }));
      this.rows = []; return;
    }
    this.rows = items.map((p, i) => {
      const chip = el('span', { className: 'chip', textContent: i + 1 });
      chip.style.background = i < 8 ? PROBE_LIGHT[i] : INK2; chip.style.color = i < 8 ? chipInk(i) : '#fff';
      const sel = el('select', { title: 'What this probe measures' });
      sel.setAttribute('aria-label', `Quantity of ${p.label}`);
      for (const q of quantities) sel.append(el('option', { value: q, textContent: this.name(q), selected: q === p.quantity }));
      sel.onchange = () => this.on.quantity(p.id, sel.value);
      const ear = el('button', { textContent: 'Listen', title: 'Hear this signal' }), rm = el('button', { textContent: 'Remove' });
      ear.setAttribute('aria-pressed', String(listen?.[0] === 'probe' && listen[1] === p.id));
      ear.onclick = () => this.on.listen(p.id); rm.onclick = () => this.on.remove(p.id);
      const canvas = el('canvas'), row = el('div', { className: 'strip' }, el('div', { className: 'who' }, el('div', { className: 'name' }, chip, el('span', { textContent: p.label })), sel, el('div', { className: 'tools' }, ear, rm)), canvas);
      canvas.setAttribute('role', 'img'); canvas.setAttribute('aria-label', `${this.name(p.quantity)} at ${p.label} over one captured cycle`);
      const at = (e) => { const r = canvas.getBoundingClientRect(); return Math.max(0, Math.min(0.9999, (e.clientX - r.left - PAD_L) / (r.width - PAD_L - PAD_R))); };
      canvas.onpointerdown = (e) => { canvas.setPointerCapture(e.pointerId); this.scrub = true; this.on.scrub(at(e), true); };
      canvas.onpointermove = (e) => { this.hover = at(e); if (this.scrub) this.on.scrub(this.hover, true); };
      canvas.onpointerup = () => { this.scrub = false; this.on.scrub(null, false); };
      canvas.onpointerleave = () => { this.hover = null; };
      this.root.append(row);
      return { p, canvas, ear, colour: i < 8 ? PROBE_LIGHT[i] : INK2, y: null };
    });
    this.axis = el('canvas');
    this.root.append(el('div', { className: 'strip-axis' }, el('span'), this.axis));
  }

  name(q) { return (q === 'gas1' || q === 'gas2') && this.gases ? `Share of ${this.gases[q === 'gas1' ? 1 : 2]}` : QUANTITY[q]; }
  setListen(l) { for (const r of this.rows) r.ear.setAttribute('aria-pressed', String(l[0] === 'probe' && l[1] === r.p.id)); }
  setCapture(c) { this.cap = c; }

  span() { // x axis of the capture: crank degrees or milliseconds
    const c = this.cap;
    return c.span || (c.engine ? [0, this.period || 720] : [0, (c.frames / c.rate) * 1000]);
  }

  draw(phase) {
    const c = this.cap;
    if (!c) return;
    const byId = Object.fromEntries(c.probes.map((p, i) => [p.id, i]));
    // engines start the cycle at firing TDC of cylinder 1, so the picture stands still
    let shift = 0;
    if (c.engine && c.crank.length) { const per = this.period || 720; shift = ((((c.crank[0] - (this.phase0 || 0)) % per) + per) % per) / per; }
    this.shift = shift;
    const f0 = this.hover ?? (phase + shift) % 1;
    for (const r of this.rows) {
      const k = byId[r.p.id];
      if (k == null) continue;
      const [g, w, h] = fit(r.canvas), y = c.traces[k], info = c.probes[k], S = scaleFor(r.p.quantity, info.min, info.max), n = y.length;
      let lo = info.min, hi = info.max;
      const floor = { pressure: 2, sound: 0.02, total_pressure: 2, temperature: 0.5, density: 1e-4, velocity: 0.02, mass_flow: 1e-7, mach: 1e-4 }[r.p.quantity] ?? 1e-6;
      if (hi - lo < floor) { const m = (hi + lo) / 2; lo = m - floor / 2; hi = m + floor / 2; }
      const pad = (hi - lo) * 0.1; lo -= pad; hi += pad;
      if (!r.y) r.y = [lo, hi]; // axis limits glide instead of jumping with every capture
      r.y[0] += (lo - r.y[0]) * (lo < r.y[0] ? 1 : 0.06); r.y[1] += (hi - r.y[1]) * (hi > r.y[1] ? 1 : 0.06);
      const [a, b] = r.y, X = (f) => PAD_L + f * (w - PAD_L - PAD_R), Y = (v) => h - 6 - ((v - a) / (b - a)) * (h - 14);
      g.fillStyle = PAPER; g.fillRect(0, 0, w, h);
      g.font = `400 12.5px ${FONT}`; g.textAlign = 'right'; g.textBaseline = 'middle'; g.lineWidth = 1;
      const T = ticks(a * S.k + S.o, b * S.k + S.o, 3);
      for (const t of T) {
        const yy = Math.round(Y((t - S.o) / S.k)) + 0.5;
        g.strokeStyle = GRID; g.beginPath(); g.moveTo(PAD_L, yy); g.lineTo(w - PAD_R, yy); g.stroke();
        g.fillStyle = INK2; g.fillText(tickText(t, T), PAD_L - 6, yy);
      }
      g.strokeStyle = r.colour; g.lineWidth = 1.8; g.lineJoin = 'round'; g.beginPath();
      const i0 = c.engine ? Math.round((1 - shift) * n) % n : 0;
      let pen = false; // a probe placed later has no values at the start
      for (let i = 0; i < n; i++) { const v = y[(i + i0) % n]; if (v !== v) { pen = false; continue; } const x = X(i / n), yy = Y(v); pen ? g.lineTo(x, yy) : g.moveTo(x, yy); pen = true; }
      g.stroke();
      const j = (Math.floor(f0 * n) + i0) % n, px = X(f0), v = y[j];
      if (v !== v) continue;
      g.strokeStyle = INK; g.lineWidth = 1; g.beginPath(); g.moveTo(px, 0); g.lineTo(px, h); g.stroke();
      g.fillStyle = PAPER; g.beginPath(); g.arc(px, Y(v), 5.5, 0, 7); g.fill(); g.fillStyle = r.colour; g.beginPath(); g.arc(px, Y(v), 3.6, 0, 7); g.fill();
      const txt = `${num(v * S.k + S.o)} ${S.unit}`.trim(); g.font = `500 14px ${FONT}`; const tw = g.measureText(txt).width, left = px + tw + 22 > w;
      const ty = Math.max(12, Math.min(h - 12, Y(v) - 12));
      g.fillStyle = 'rgba(248,249,248,.88)'; g.fillRect(left ? px - tw - 14 : px + 7, ty - 9, tw + 6, 18);
      g.fillStyle = INK; g.textAlign = left ? 'right' : 'left'; g.fillText(txt, left ? px - 11 : px + 10, ty);
    }
    if (this.axis) {
      const [g, w] = fit(this.axis), [a, b] = this.span();
      g.clearRect(0, 0, w, 24); g.font = `400 12.5px ${FONT}`; g.fillStyle = INK2; g.textBaseline = 'middle';
      const T = c.engine ? Array.from({ length: Math.floor(b / 90) + 1 }, (_, i) => i * 90) : ticks(a, b, 8);
      let edge = 0; // right end of the last label, so that labels never touch
      for (const t of T) {
        const x = PAD_L + ((t - a) / (b - a)) * (w - PAD_L - PAD_R), end = t >= b * 0.999;
        if (c.engine) { g.textAlign = t === a ? 'left' : end ? 'right' : 'center'; if (x < w - 84 || end) g.fillText(end ? `${b}° crank` : `${t}°`, x, 11); }
        else {
          const s = tickText(t, T), half = g.measureText(s).width / 2, at = Math.max(x, half + 2);
          if (at - half > edge + 10 && x < w - 46) { g.textAlign = 'center'; g.fillText(s, at, 11); edge = at + half; }
        }
      }
      if (!c.engine) { g.textAlign = 'right'; g.fillText('ms', w - PAD_R, 11); }
    }
  }
}

export class Spectrum {
  constructor(canvas, read) {
    Object.assign(this, { canvas, read, d: null, colour: INK });
    canvas.onpointermove = (e) => { const r = canvas.getBoundingClientRect(); this.hx = e.clientX - r.left; this.draw(); };
    canvas.onpointerleave = () => { this.hx = null; this.draw(); };
  }
  set(d, firing) { this.d = d; this.firing = firing; this.draw(); }
  clear() { this.d = null; this.top = null; this.read.textContent = ''; const [g, w, h] = fit(this.canvas); g.clearRect(0, 0, w, h); }
  draw() {
    const d = this.d;
    if (!d || !this.canvas.offsetParent) return;
    const [g, w, h] = fit(this.canvas), L = 34, B = 20, lf0 = Math.log(d.f0), lf1 = Math.log(d.f1), X = (f) => L + ((Math.log(f) - lf0) / (lf1 - lf0)) * (w - L - 4);
    let m = -200; for (const v of d.db) m = Math.max(m, v);
    const want = Math.ceil(m / 10) * 10 + 5; this.top = this.top == null ? want : want > this.top ? want : this.top + (want - this.top) * 0.05;
    const top = this.top, bot = top - 85, Y = (v) => 4 + ((top - v) / (top - bot)) * (h - B - 6);
    g.fillStyle = PAPER; g.fillRect(0, 0, w, h); g.font = `400 12.5px ${FONT}`; g.lineWidth = 1; g.textBaseline = 'middle';
    for (const t of ticks(bot, top, 4)) { const y = Math.round(Y(t)) + 0.5; g.strokeStyle = GRID; g.beginPath(); g.moveTo(L, y); g.lineTo(w, y); g.stroke(); g.fillStyle = INK2; g.textAlign = 'right'; g.fillText(String(Math.round(t)), L - 5, y); }
    for (const f of [20, 50, 100, 200, 500, 1000, 2000, 5000, 10000]) { const x = X(f); g.fillStyle = INK2; g.textAlign = f === 20 ? 'left' : 'center'; g.fillText(f >= 1000 ? `${f / 1000}k` : String(f), x, h - B / 2 + 2); }
    if (this.firing > d.f0 && this.firing < d.f1) { const x = X(this.firing); g.strokeStyle = INK2; g.setLineDash([6, 4]); g.lineWidth = 1.5; g.beginPath(); g.moveTo(x, 4); g.lineTo(x, h - B); g.stroke(); g.setLineDash([]); g.textAlign = x > w - 120 ? 'right' : 'left'; g.fillText(`firing ${Math.round(this.firing)} Hz`, x + (x > w - 120 ? -5 : 5), 11); }
    g.save(); g.beginPath(); g.rect(L, 0, w - L, h - B); g.clip(); g.strokeStyle = this.colour; g.lineWidth = 1.7; g.lineJoin = 'round'; g.beginPath();
    const n = d.db.length; let started = false;
    for (let i = 0; i < n; i++) { if (d.db[i] < -150) break; const f = Math.exp(lf0 + ((i + 0.5) / n) * (lf1 - lf0)), y = Y(Math.max(d.db[i], bot - 5)); started ? g.lineTo(X(f), y) : g.moveTo(X(f), y); started = true; }
    g.stroke(); g.restore();
    if (this.hx != null && this.hx > L) { const u = (this.hx - L) / (w - L - 4), i = Math.max(0, Math.min(n - 1, Math.floor(u * n))), f = Math.exp(lf0 + u * (lf1 - lf0)); g.strokeStyle = INK; g.lineWidth = 1; g.beginPath(); g.moveTo(this.hx, 0); g.lineTo(this.hx, h - B); g.stroke(); this.read.textContent = `${num(f)} Hz, ${Math.round(d.db[i])} dB`; } else this.read.textContent = 'dB against Hz';
  }
}

export function drawSweep(canvas, runs, hover) { // torque above power; the previous run stays in grey
  const [g, w, h] = fit(canvas), L = 48, R = 14, all = runs.flat();
  g.fillStyle = PAPER; g.fillRect(0, 0, w, h);
  if (!all.length) return;
  const x0 = Math.min(...all.map((p) => p.rpm)), x1 = Math.max(...all.map((p) => p.rpm), x0 + 1), X = (r) => L + ((r - x0) / (x1 - x0)) * (w - L - R), H = (h - 26) / 2;
  g.font = `400 13px ${FONT}`; g.textBaseline = 'middle';
  [['torque', 1, 'Torque, Nm'], ['power', 1e-3, 'Power, kW']].forEach(([key, k, label], c) => {
    const y0 = c * H + 24, y1 = (c + 1) * H - 4, v = all.map((p) => p[key] * k), hi = Math.max(...v, 1) * 1.08, lo = Math.min(0, ...v), Y = (q) => y1 - ((q - lo) / (hi - lo)) * (y1 - y0);
    g.fillStyle = INK; g.textAlign = 'left'; g.font = `500 14px ${FONT}`; g.fillText(label, L, c * H + 11); g.font = `400 13px ${FONT}`;
    const T = ticks(lo, hi, 4); for (const t of T) { const y = Math.round(Y(t)) + 0.5; g.strokeStyle = GRID; g.lineWidth = 1; g.beginPath(); g.moveTo(L, y); g.lineTo(w - R, y); g.stroke(); g.fillStyle = INK2; g.textAlign = 'right'; g.fillText(tickText(t, T), L - 6, y); }
    runs.forEach((run, i) => {
      if (!run.length) return;
      const now = i === runs.length - 1, s = [...run].sort((a, b) => a.rpm - b.rpm);
      g.strokeStyle = now ? INK : '#aeb6b6'; g.lineWidth = 2; g.lineJoin = 'round'; g.beginPath(); s.forEach((p, j) => (j ? g.lineTo(X(p.rpm), Y(p[key] * k)) : g.moveTo(X(p.rpm), Y(p[key] * k)))); g.stroke();
      if (now) {
        for (const p of s) { g.fillStyle = PAPER; g.beginPath(); g.arc(X(p.rpm), Y(p[key] * k), 5, 0, 7); g.fill(); g.fillStyle = INK; g.beginPath(); g.arc(X(p.rpm), Y(p[key] * k), 3.2, 0, 7); g.fill(); }
        const b = s.reduce((a, p) => (p[key] > a[key] ? p : a), s[0]); g.textAlign = X(b.rpm) > w - 130 ? 'right' : 'left'; g.font = `500 14px ${FONT}`; g.fillStyle = INK; g.fillText(`${num(b[key] * k)} at ${num(b.rpm)}`, X(b.rpm) + (X(b.rpm) > w - 130 ? -9 : 9), Math.max(y0 - 4, Y(b[key] * k) - 11)); g.font = `400 13px ${FONT}`;
      }
    });
  });
  g.fillStyle = INK2; const T = ticks(x0, x1, 7); for (const t of T) { g.textAlign = 'center'; g.fillText(tickText(t, T), X(t), h - 10); }
  if (runs.length > 1 && runs[0].length) { g.textAlign = 'right'; g.fillText('grey: previous run', w - R, 11); }
}
