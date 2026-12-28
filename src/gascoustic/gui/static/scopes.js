// Window side of the fast graphs: rows, axes, read-outs. The curves themselves are drawn by
// scope-engine.js in a thread of its own; this file only redraws grids when an axis changes.
import { FONT, PROBE_LIGHT, QUANTITY, chipInk, fit, num, tickText, ticks } from './palette.js';

const INK = '#16191a', INK2 = '#545c5e', GRID = '#dfe3e2', PAPER = '#f8f9f8';
const WHO = 250, PAD_L = 48, PAD_R = 14, AXIS = 24, SPEC_L = 34, SPEC_B = 20;
const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
const put = (node, text) => { if (node.last !== text) { node.last = text; node.firstChild.data = text; } }; // cheapest way to change a number
const cell = (cls) => { const e = el('span', { className: cls }); e.append(document.createTextNode('')); return e; };

export class Scopes {
  constructor(root, figure, on) {
    Object.assign(this, { root, figure, on, rows: [], axes: [], items: [], mode: 'crank', paused: false });
    const gl = el('canvas', { className: 'curves' }); this.grid = el('canvas'); this.cross = el('i', { className: 'cross', hidden: true }); this.stage = el('div', { className: 'scope-stage' }, this.grid, gl, this.cross);
    this.axis = el('canvas'); this.opt = el('span', { className: 'opt' }); this.axisRow = el('div', { className: 'strip-axis' }, this.opt, this.axis); this.list = el('div', { className: 'scope-rows' });
    this.sgrid = figure.querySelector('canvas'); const sgl = el('canvas', { className: 'curves' }); this.fire = el('i', { className: 'fire', hidden: true }, el('b')); this.box = el('div', { className: 'spec-box' }); this.sgrid.replaceWith(this.box); this.box.append(this.sgrid, sgl, this.fire);
    this.read = figure.querySelector('output');
    this.start(gl, sgl);
    root.addEventListener('scroll', () => this.layout(), { passive: true });
    new ResizeObserver(() => this.layout()).observe(root); new ResizeObserver(() => this.layout()).observe(this.box);
    root.addEventListener('pointermove', (e) => this.point(e)); root.addEventListener('pointerleave', () => this.point(null));
    root.addEventListener('pointerdown', (e) => { if (!e.target.closest('.track')) return; root.setPointerCapture(e.pointerId); this.drag = true; this.point(e); }); root.addEventListener('pointerup', () => { this.drag = false; on.scrub?.(null, false); });
    this.box.addEventListener('pointermove', (e) => { const r = this.box.getBoundingClientRect(), f = (e.clientX - r.left - SPEC_L) / (r.width - SPEC_L); this.shover = f >= 0 && f <= 1 ? f : null; this.tell({ hover: { ...this.hover, spec: this.shover } }); });
    this.box.addEventListener('pointerleave', () => { this.shover = null; this.tell({ hover: { ...this.hover, spec: null } }); });
    if (document.fonts) document.fonts.ready.then(() => { this.drawGrid(); this.drawX(); this.drawSpecGrid(); });
  }

  start(gl, sgl) { // a thread with its own access to the screen where the browser allows it, else here
    const got = (m) => this.message(m), ask = new URLSearchParams(location.search), how = ask.get('draw'); // ?draw=chip or ?draw=plain forces one way of drawing, ?nothread draws in the page
    try {
      if (ask.has('nothread')) throw new Error('switched off');
      const w = new Worker('/static/scope-worker.js', { type: 'module' }), a = gl.transferControlToOffscreen(), b = sgl.transferControlToOffscreen();
      w.onmessage = (e) => got(e.data); w.onerror = (e) => console.error('graph thread:', e.message);
      w.postMessage({ start: true, traces: a, spectrum: b, how }, [a, b]); this.tell = (m) => w.postMessage(m); this.data = (buf) => w.postMessage(buf, [buf]); this.lay = (l) => w.postMessage({ layout: l });
    } catch {
      let e; const wait = []; this.tell = (m) => (e ? e.set(m) : wait.push(m)); this.data = (b) => e?.data(b); this.lay = (l) => { this.l = l; e?.layout(l); };
      import('./scope-engine.js').then(({ ScopeEngine }) => { e = new ScopeEngine(gl, sgl, got, how); wait.forEach((m) => e.set(m)); if (this.l) e.layout(this.l); const loop = (t) => { requestAnimationFrame(loop); e.frame(t); }; requestAnimationFrame(loop); });
    }
  }

  name(q) { return (q === 'gas1' || q === 'gas2') && this.gases ? `Share of ${this.gases[q === 'gas1' ? 1 : 2]}` : QUANTITY[q] || q; }

  setProbes(items, quantities, listen) {
    this.items = items;
    if (!items.length) this.list.replaceChildren(el('p', { className: 'empty', textContent: 'No probes yet. Click any pipe, cylinder or chamber in the machine above to measure there.' }));
    this.rows = items.map((p, i) => {
      const colour = i < 8 ? PROBE_LIGHT[i] : INK2, chip = el('span', { className: 'chip', textContent: i + 1 }); chip.style.background = colour; chip.style.color = i < 8 ? chipInk(i) : '#fff';
      const sel = el('select', { title: 'What this probe measures' }); sel.setAttribute('aria-label', `Quantity of ${p.label}`); for (const q of quantities) sel.append(el('option', { value: q, textContent: this.name(q), selected: q === p.quantity })); sel.onchange = () => this.on.quantity(p.id, sel.value);
      const ear = el('button', { textContent: 'Listen', title: 'Hear this signal' }), rm = el('button', { textContent: '×', title: 'Remove this probe', className: 'x' }); rm.setAttribute('aria-label', `Remove ${p.label}`); ear.onclick = () => this.on.listen(p.id); rm.onclick = () => this.on.remove(p.id);
      const n = [cell('n'), cell('n'), cell('n')], unit = cell('u'), at = cell('at'), track = el('div', { className: 'track' }, at); track.setAttribute('role', 'img'); track.setAttribute('aria-label', `${this.name(p.quantity)} at ${p.label}, live`);
      const row = el('div', { className: 'strip' }, el('div', { className: 'who' }, el('div', { className: 'name' }, chip, el('span', { textContent: p.label })), el('div', { className: 'pick' }, sel, el('span', { className: 'tools' }, ear, rm)), el('div', { className: 'nums' }, el('small', { textContent: 'min' }), n[0], el('small', { textContent: 'mean' }), n[1], el('small', { textContent: 'max' }), n[2], unit)), track);
      return { p, colour, row, ear, n, unit, at };
    });
    if (items.length) this.list.replaceChildren(...this.rows.map((r) => r.row));
    this.root.replaceChildren(this.stage, this.list, ...(items.length ? [this.axisRow] : [])); this.axes = []; this.setListen(listen);
    this.tell({ strips: items.map((p, i) => ({ id: p.id, quantity: p.quantity, colour: i < 8 ? PROBE_LIGHT[i] : INK2 })) }); this.layout();
  }
  setListen(l) { this.listen = l; for (const r of this.rows) r.ear.setAttribute('aria-pressed', String(l?.[0] === 'probe' && l[1] === r.p.id)); const i = this.items.findIndex((q) => q.id === l?.[1]); this.tell({ source: `${l}`, trigger: Math.max(i, 0), specColour: l?.[0] === 'probe' && i >= 0 ? PROBE_LIGHT[i] || INK2 : INK }); }
  clear() { this.axes = []; this.rows.forEach((r) => { r.n.forEach((c) => put(c, '')); put(r.unit, ''); }); this.fire.hidden = true; this.tell({ clear: true }); this.drawGrid(); }
  setMode(mode) { // what the horizontal axis shows, and the one choice that goes with it
    const pick = (label, items, now, act) => { const s = el('select', { title: label }); s.setAttribute('aria-label', label); for (const [v, t] of items) s.append(new Option(t, v, false, v === now)); s.onchange = () => act(+s.value); return s; };
    this.span ??= 0.02; this.history ??= 0;
    if (mode === 'crank') this.opt.replaceChildren(pick('Earlier cycles', [[0, 'Newest cycle'], [4, 'and 4 before it'], [16, 'and 16 before it']], this.history, (v) => { this.history = v; this.options({ history: v }); }));
    else if (mode === 'time') this.opt.replaceChildren(pick('Time shown', [5, 10, 20, 50, 100, 500, 1000].map((v) => [v / 1000, `${v} ms`]), this.span, (v) => { this.span = v; this.options({ span: v }); }));
    else this.opt.replaceChildren('Simulated time');
    this.options({ span: mode === 'field' ? 0.025 : this.span, history: this.history });
  }
  pause(v) { this.paused = v; this.tell({ paused: v }); }
  options(o) { this.tell(o); } // {span: seconds, history: cycles}

  layout() {
    const w = Math.max(this.root.clientWidth - WHO, 60), h = Math.max(this.root.clientHeight - (this.items.length ? AXIS : 0), 20), top = this.root.scrollTop, dpr = Math.min(window.devicePixelRatio || 1, 2);
    for (const c of this.stage.querySelectorAll('canvas')) { c.style.width = `${w}px`; c.style.height = `${h}px`; }
    this.where = this.rows.map((r) => ({ y: r.row.offsetTop - this.list.offsetTop - top, h: r.row.offsetHeight - 1 })); const sw = this.box.clientWidth, sh = this.box.clientHeight;
    this.lay({ w, h, dpr, padL: PAD_L, padR: PAD_R, rows: this.where, sw, sh, specL: SPEC_L, specB: SPEC_B }); this.w = w; this.drawGrid(); this.drawX(); this.drawSpecGrid();
  }

  message(m) {
    if (m.type === 'values') this.values(m);
    else if (m.type === 'axes') { this.axes = m.strips; this.drawGrid(); }
    else if (m.type === 'xaxis') { this.x = m; this.drawX(); }
    else if (m.type === 'saxis') { this.s = m; this.drawSpecGrid(); }
    else if (m.type === 'rate') this.on.rate?.(m);
  }

  values({ a, v }) { // arrives with every picture
    this.level = [a[0], a[1]]; const spec = a[2], cnt = a[3]; let k = 4;
    for (let i = 0; i < cnt && i < this.rows.length; i++, k += 5) { const r = this.rows[i], x = this.axes[i]; if (!x) continue; put(r.n[0], num(a[k])); put(r.n[1], num(a[k + 2])); put(r.n[2], num(a[k + 1])); put(r.unit, x.unit); const h = a[k + 4]; put(r.at, h === h && this.hover?.x != null ? `${num(h)} ${x.unit}` : ''); }
    const t = this.shover != null ? `${num(20 * 800 ** this.shover)} Hz, ${spec === spec ? Math.round(spec) : '–'} dB` : 'dB against Hz'; if (this.read.textContent !== t) this.read.textContent = t;
    this.on.values?.(v, this.level);
  }
  firing(f) { const ok = f > 20 && f < 16000; if (this.fire.hidden === ok) this.fire.hidden = !ok; if (!ok) return; const x = SPEC_L + (Math.log(f / 20) / Math.log(800)) * (this.box.clientWidth - SPEC_L); this.fire.style.transform = `translateX(${x.toFixed(1)}px)`; put(this.fire.firstChild.firstChild ? this.fire.firstChild : (this.fire.firstChild.append(document.createTextNode('')), this.fire.firstChild), `firing ${Math.round(f)} Hz`); }

  point(e) {
    const r = this.root.getBoundingClientRect(), x = e ? (e.clientX - r.left - WHO - PAD_L) / (this.w - PAD_L - PAD_R) : -1, on = x >= 0 && x <= 1 && !!this.items.length;
    this.hover = on ? { x } : { x: null }; this.cross.hidden = !on; if (on) { const px = PAD_L + x * (this.w - PAD_L - PAD_R); this.cross.style.transform = `translateX(${WHO + px}px)`; this.cross.style.height = `${this.root.clientHeight - AXIS}px`; this.list.style.setProperty('--x', `${px}px`); this.list.classList.toggle('late', px > this.w - 110); }
    this.tell({ hover: { ...this.hover, spec: this.shover } }); if (this.drag && on) this.on.scrub?.(x, true);
  }

  // --- grids ---------------------------------------------------------------------------------------
  drawGrid() {
    if (!this.where || !this.grid.isConnected) return;
    const [g, w, h] = fit(this.grid); g.fillStyle = PAPER; g.fillRect(0, 0, w, h); g.font = `400 12.5px ${FONT}`; g.textAlign = 'right'; g.textBaseline = 'middle'; g.lineWidth = 1;
    this.where.forEach((r, i) => { const x = this.axes[i]; if (!x || r.y > h || r.y + r.h < 0) return; g.strokeStyle = GRID; g.fillStyle = INK2; for (const t of x.ticks) { const y = Math.round(r.y + r.h - 6 - ((t - x.a) / (x.b - x.a)) * (r.h - 12)) + 0.5; g.beginPath(); g.moveTo(PAD_L, y); g.lineTo(w - PAD_R, y); g.stroke(); g.fillText(tickText(t, x.ticks), PAD_L - 6, y); } });
  }
  drawX() {
    if (!this.axis.isConnected || !this.x) return;
    const [g, w] = fit(this.axis), x = this.x, W = w - PAD_L - PAD_R; g.clearRect(0, 0, w, AXIS); g.font = `400 12.5px ${FONT}`; g.fillStyle = INK2; g.textBaseline = 'middle';
    if (x.crank) { for (let a = 0; a <= x.period; a += x.period > 720 ? 180 : 90) { const end = a >= x.period, X = PAD_L + (a / x.period) * W; if (!end && X > w - 84) continue; g.textAlign = a === 0 ? 'left' : end ? 'right' : 'center'; g.fillText(end ? `${a}° crank` : `${a}°`, X, 11); } return; }
    const T = ticks(x.t0, x.t0 + x.ms, 8); let edge = 0; for (const t of T) { const X = PAD_L + ((t - x.t0) / x.ms) * W, s = tickText(t, T), half = g.measureText(s).width / 2, at = Math.max(X, half + 2); if (at - half > edge + 10 && X < w - 46) { g.textAlign = 'center'; g.fillText(s, at, 11); edge = at + half; } } g.textAlign = 'right'; g.fillText('ms', w - PAD_R, 11);
  }
  drawSpecGrid() {
    if (!this.box.clientWidth) return;
    const [g, w, h] = fit(this.sgrid), s = this.s || { top: 120, bottom: 35 }, H = h - SPEC_B, X = (f) => SPEC_L + (Math.log(f / 20) / Math.log(800)) * (w - SPEC_L);
    g.fillStyle = PAPER; g.fillRect(0, 0, w, h); g.font = `400 12.5px ${FONT}`; g.lineWidth = 1; g.textBaseline = 'middle'; for (const t of ticks(s.bottom, s.top, 4)) { const y = Math.round(((s.top - t) / (s.top - s.bottom)) * H) + 0.5; g.strokeStyle = GRID; g.beginPath(); g.moveTo(SPEC_L, y); g.lineTo(w, y); g.stroke(); g.fillStyle = INK2; g.textAlign = 'right'; g.fillText(String(Math.round(t)), SPEC_L - 5, Math.max(y, 7)); }
    for (const f of [20, 50, 100, 200, 500, 1000, 2000, 5000, 10000]) { g.fillStyle = INK2; g.textAlign = f === 20 ? 'left' : 'center'; g.fillText(f >= 1000 ? `${f / 1000}k` : String(f), X(f), h - SPEC_B / 2 + 2); }
  }
}
