// Window side of the fast graphs: rows, axes, read-outs, cursors. The curves themselves are drawn by
// scope-engine.js in a thread of its own; this file only redraws grids when an axis changes.
import { FONT, PROBE_LIGHT, QUANTITY, chipInk, fit, num, scaleFor, tickText, ticks } from './palette.js';

const INK = '#16191a', INK2 = '#545c5e', GRID = '#dfe3e2', PAPER = '#f8f9f8';
const WHO = 250, PAD_L = 48, PAD_R = 14, AXIS = 24, SPEC_L = 34, SPEC_B = 20, PER = 7; // PER: numbers per probe in a message
const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
const put = (node, text) => { if (node.last !== text) { node.last = text; node.firstChild.data = text; } }; // cheapest way to change a number
const cell = (cls) => { const e = el('span', { className: cls }); e.append(document.createTextNode('')); return e; };
const signed = (v) => (v > 0 ? `+${num(v)}` : num(v)).replace('-', '−');

export class Scopes {
  constructor(root, figure, on) {
    Object.assign(this, { root, figure, on, rows: [], graphs: [], axes: [], items: [], with: {}, paused: false, zoom: [0, 1], cursors: [null, null], measuring: false, held: false, span: 0.02, history: 0, mode: 'time' });
    const gl = el('canvas', { className: 'curves' }); this.grid = el('canvas'); this.cross = el('i', { className: 'cross', hidden: true }); this.marks = ['A', 'B'].map((t) => el('i', { className: 'cursor', hidden: true }, el('b', { textContent: t }))); this.stage = el('div', { className: 'scope-stage' }, this.grid, gl, this.cross, ...this.marks);
    this.axis = el('canvas'); this.opt = el('span', { className: 'opt' }); this.diff = cell('diff'); this.axisRow = el('div', { className: 'strip-axis' }, this.opt, this.axis, this.diff); this.list = el('div', { className: 'scope-rows' });
    this.sgrid = figure.querySelector('canvas'); const sgl = el('canvas', { className: 'curves' }); this.fire = el('i', { className: 'fire', hidden: true }, el('b')); this.box = el('div', { className: 'spec-box' }); this.sgrid.replaceWith(this.box); this.box.append(this.sgrid, sgl, this.fire);
    this.read = figure.querySelector('output');
    this.start(gl, sgl);
    root.addEventListener('scroll', () => this.layout(), { passive: true });
    new ResizeObserver(() => this.layout()).observe(root); new ResizeObserver(() => this.layout()).observe(this.box);
    root.addEventListener('pointermove', (e) => this.point(e)); root.addEventListener('pointerleave', () => this.point(null)); root.addEventListener('pointerdown', (e) => this.press(e)); root.addEventListener('pointerup', () => { this.drag = null; on.scrub?.(null, false); });
    root.addEventListener('wheel', (e) => { const f = e.target.closest('.track') && this.share(e); if (f == null || e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) return; e.preventDefault(); this.zoomAt(f, Math.exp((e.deltaMode ? e.deltaY * 33 : e.deltaY) * 0.0016)); }, { passive: false }); root.addEventListener('dblclick', (e) => { if (e.target.closest('.track')) this.setZoom([0, 1]); });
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

  name(q) { return (q === 'gas1' || q === 'gas2') && this.gases ? `Share of ${this.gases[q === 'gas1' ? 1 : 2] || 'gas'}` : QUANTITY[q] || q; }

  // --- rows: one graph each, or several probes in one graph --------------------------------------------------
  family(p) { return scaleFor(p.quantity, 0, 1, p.unit).unit || p.quantity; } // only what has the same unit may share an axis
  setProbes(items, quantities, listen, regroup) {
    this.items = items; this.quantities = quantities; const lead = (id) => { const w = this.with[id], a = items.find((p) => p.id === id), b = items.find((p) => p.id === w); return b && w !== id && !this.with[w] && this.family(a) === this.family(b) ? w : id; };
    this.graphs = items.filter((p) => lead(p.id) === p.id).map((p) => items.filter((q) => lead(q.id) === p.id));
    if (!items.length) this.list.replaceChildren(el('p', { className: 'empty', textContent: 'No probes yet. Choose the Probe tool above and click a pipe, a cylinder or a box to measure there.' }));
    this.rows = []; const strips = this.graphs.map((G, row) => {
      const track = el('div', { className: 'track' }), who = el('div', { className: 'who' }); track.setAttribute('role', 'img'); track.setAttribute('aria-label', `${G.map((p) => `${this.name(p.quantity)} at ${p.label}`).join(', ')}, live`);
      G.forEach((p, j) => {
        const i = items.indexOf(p), colour = i < 8 ? PROBE_LIGHT[i] : INK2, chip = el('span', { className: 'chip', textContent: i + 1 }); chip.style.background = colour; chip.style.color = i < 8 ? chipInk(i) : '#fff';
        const sel = el('select', { title: 'What this probe measures' }); sel.setAttribute('aria-label', `Quantity of ${p.label}`); const names = p.choices ? new Map(p.choices) : new Map(quantities.map((q) => [q, this.name(q)])); if (!names.has(p.quantity)) names.set(p.quantity, this.name(p.quantity)); for (const [q, t] of names) sel.append(el('option', { value: q, textContent: t, selected: q === p.quantity })); sel.onchange = () => this.on.quantity(p.id, sel.value);
        const ear = el('button', { textContent: 'Listen', title: 'Hear this signal' }), more = el('button', { textContent: '⋯', className: 'x', title: 'More' }); more.setAttribute('aria-label', `More for ${p.label}`); more.setAttribute('aria-haspopup', 'menu'); ear.onclick = () => this.on.listen(p.id); more.onclick = () => this.on.more(more, p, this.others(p));
        const n = [cell('n'), cell('n'), cell('n')], unit = cell('u'), at = cell('at'); at.style.top = `${4 + 18 * j}px`; if (G.length > 1) at.style.color = colour; track.append(at);
        who.append(el('div', { className: 'one' }, el('div', { className: 'name' }, chip, el('span', { textContent: p.label })), el('div', { className: 'pick' }, sel, el('span', { className: 'tools' }, ear, more)), el('div', { className: 'nums' }, el('small', { textContent: 'min' }), n[0], el('small', { textContent: 'mean' }), n[1], el('small', { textContent: 'max' }), n[2], unit)));
        this.rows[i] = { p, colour, ear, n, unit, at, graph: row };
      }); return el('div', { className: 'strip' }, who, track);
    });
    if (items.length) this.list.replaceChildren(...strips); this.strips = strips;
    this.root.replaceChildren(this.stage, this.list, ...(items.length ? [this.axisRow] : [])); this.axes = []; this.setListen(listen);
    this.tell({ regroup: !!regroup, strips: items.map((p, i) => ({ id: p.id, quantity: p.quantity, unit: p.unit, colour: this.rows[i].colour, row: this.rows[i].graph })) }); this.layout();
  }
  others(p) { const g = this.rows[this.items.indexOf(p)].graph; return { alone: this.graphs[g].length < 2, list: this.graphs.filter((G, i) => i !== g && this.family(G[0]) === this.family(p)).map((G) => ({ id: G[0].id, label: `${G.map((q) => this.items.indexOf(q) + 1).join(', ')}: ${G[0].label}` })) }; }
  join(id, other) { for (const k of Object.keys(this.with)) if (this.with[k] === id) delete this.with[k]; if (other) this.with[id] = other; else { delete this.with[id]; } this.setProbes(this.items, this.quantities, this.listen, true); }
  setListen(l) { this.listen = l; for (const r of this.rows) r.ear.setAttribute('aria-pressed', String(l?.[0] === 'probe' && l[1] === r.p.id)); const i = this.items.findIndex((q) => q.id === l?.[1]); this.tell({ source: `${l}`, trigger: Math.max(i, 0), specColour: l?.[0] === 'probe' && i >= 0 ? PROBE_LIGHT[i] || INK2 : INK }); }
  clear() { this.axes = []; this.rows.forEach((r) => { r.n.forEach((c) => put(c, '')); put(r.unit, ''); }); this.fire.hidden = true; this.tell({ clear: true }); this.drawGrid(); }
  pause(v) { this.paused = v; this.tell({ paused: v }); }

  // --- what is shown -------------------------------------------------------------------------------------------
  setMode(mode) { // what the horizontal axis shows, and the one choice that goes with it
    this.mode = mode; const pick = (label, items, now, act) => { const s = el('select', { title: label }); s.setAttribute('aria-label', label); for (const [v, t] of items) s.append(new Option(t, v, false, v === now)); s.onchange = () => act(+s.value); return s; };
    if (mode === 'crank') this.opt.replaceChildren(pick('Earlier cycles', [[0, 'Newest cycle'], [4, 'and 4 before it'], [16, 'and 16 before it']], this.history, (v) => { this.history = v; this.tell({ history: v }); }));
    else if (mode === 'time') this.opt.replaceChildren(pick('Time shown', [2, 5, 10, 20, 50, 100, 200, 500, 1000].map((v) => [v / 1000, `${v} ms`]), this.span, (v) => { this.span = v; this.tell({ span: v }); }));
    else this.opt.replaceChildren('Simulated time');
    this.setZoom([0, 1]); this.measure(false); this.tell({ span: mode === 'field' ? 0.025 : this.span, history: this.history });
  }
  setZoom([a, b]) { this.zoom = [a, b]; this.tell({ zoom: this.zoom }); this.placeMarks(); this.on.zoomed?.(b - a < 0.999); }
  zoomAt(f, k) { const [a, b] = this.zoom, w = Math.max(0.004, Math.min(1, (b - a) * k)), c = a + f * (b - a); let x = c - f * w; x = Math.max(0, Math.min(1 - w, x)); this.setZoom([x, x + w]); }
  hold(v) { this.held = v; this.tell({ hold: v }); }
  measure(v) { this.measuring = v; const [a, b] = this.zoom; this.cursors = v ? [a + 0.3 * (b - a), a + 0.7 * (b - a)] : [null, null]; this.tell({ cursors: this.cursors }); this.placeMarks(); if (!v) { put(this.diff, ''); this.rows.forEach((r) => { r.two = false; }); } this.root.classList.toggle('measuring', v); }
  export() { this.tell({ export: true }); }

  // --- layout: only when something changed its size ---------------------------------------------------------------
  layout() {
    const w = Math.max(this.root.clientWidth - WHO, 60), h = Math.max(this.root.clientHeight - (this.items.length ? AXIS : 0), 20), top = this.root.scrollTop, dpr = Math.min(window.devicePixelRatio || 1, 2);
    for (const c of this.stage.querySelectorAll('canvas')) { c.style.width = `${w}px`; c.style.height = `${h}px`; }
    this.where = (this.items.length ? this.strips : []).map((r) => ({ y: r.offsetTop - this.list.offsetTop - top, h: r.offsetHeight - 1 })); const sw = this.box.clientWidth, sh = this.box.clientHeight;
    this.lay({ w, h, dpr, padL: PAD_L, padR: PAD_R, rows: this.where, sw, sh, specL: SPEC_L, specB: SPEC_B }); this.w = w; this.tall = h; this.placeMarks(); this.drawGrid(); this.drawX(); this.drawSpecGrid();
  }

  message(m) {
    if (m.type === 'values') this.values(m);
    else if (m.type === 'axes') { this.axes = m.rows; this.drawGrid(); }
    else if (m.type === 'xaxis') { this.x = m; this.drawX(); }
    else if (m.type === 'saxis') { this.s = m; this.drawSpecGrid(); }
    else if (m.type === 'rate') this.on.rate?.(m); else if (m.type === 'table') this.on.table?.(m, this.items); else if (m.type === 'pitch') this.on.pitch?.(m.f);
  }

  values({ a, v, t }) { // arrives with every picture
    this.level = [a[0], a[1]]; const spec = a[2], cnt = a[3], hover = this.hover?.x != null, two = this.measuring; let k = 4;
    for (let i = 0; i < cnt && i < this.rows.length; i++, k += PER) {
      const r = this.rows[i], x = this.axes[r.graph]; if (!x) continue; put(r.n[0], num(a[k])); put(r.n[1], num(a[k + 2])); put(r.n[2], num(a[k + 1])); put(r.unit, x.unit); r.value = a[k + 3]; r.mean = a[k + 2];
      const h = a[k + 4], A = a[k + 5], B = a[k + 6]; put(r.at, two ? (A === A && B === B ? `A ${num(A)}   B ${num(B)}   B−A ${signed(B - A)} ${x.unit}` : '') : h === h && hover ? `${num(h)} ${x.unit}` : '');
    }
    const s = this.shover != null ? `${num(20 * 800 ** this.shover)} Hz, ${spec === spec ? Math.round(spec) : '–'} dB` : 'dB against Hz'; if (this.read.textContent !== s) this.read.textContent = s;
    this.on.values?.(v, this.level, t);
  }
  firing(f) { const ok = f > 20 && f < 16000; if (this.fire.hidden === ok) this.fire.hidden = !ok; if (!ok) return; const x = SPEC_L + (Math.log(f / 20) / Math.log(800)) * (this.box.clientWidth - SPEC_L), b = this.fire.firstChild; this.fire.style.transform = `translateX(${x.toFixed(1)}px)`; if (!b.firstChild) b.append(document.createTextNode('')); put(b, `firing ${Math.round(f)} Hz`); }

  // --- pointer -------------------------------------------------------------------------------------------------------
  share(e) { const r = this.root.getBoundingClientRect(), x = (e.clientX - r.left - WHO - PAD_L) / (this.w - PAD_L - PAD_R); return x >= 0 && x <= 1 && this.items.length ? x : null; }
  full(x) { return this.zoom[0] + x * (this.zoom[1] - this.zoom[0]); }
  press(e) {
    if (!e.target.closest('.track') || e.button) return; const x = this.share(e); if (x == null) return; this.root.setPointerCapture(e.pointerId);
    if (this.measuring) { const f = this.full(x), i = Math.abs(f - this.cursors[0]) <= Math.abs(f - this.cursors[1]) ? 0 : 1; this.drag = { cursor: i }; } else this.drag = e.shiftKey ? { pan: x, zoom: [...this.zoom] } : { scrub: true }; this.point(e);
  }
  point(e) {
    const x = e ? this.share(e) : null, on = x != null, d = this.drag;
    if (d && e && !d.scrub) { const r = this.root.getBoundingClientRect(), q = Math.max(0, Math.min(1, (e.clientX - r.left - WHO - PAD_L) / (this.w - PAD_L - PAD_R))); if (d.cursor != null) { this.cursors[d.cursor] = this.full(q); this.tell({ cursors: this.cursors }); this.placeMarks(); } else { const w = d.zoom[1] - d.zoom[0], a = Math.max(0, Math.min(1 - w, d.zoom[0] - (q - d.pan) * w)); this.setZoom([a, a + w]); } return; }
    this.hover = on ? { x } : { x: null }; this.cross.hidden = !on || this.measuring; if (on) { const px = PAD_L + x * (this.w - PAD_L - PAD_R); this.cross.style.transform = `translateX(${WHO + px}px)`; this.cross.style.height = `${this.tall}px`; this.list.style.setProperty('--x', `${px}px`); this.list.classList.toggle('late', px > this.w - 130); }
    this.tell({ hover: { ...this.hover, spec: this.shover } }); if (d?.scrub && on) this.on.scrub?.(this.full(x), true);
  }
  placeMarks() {
    const [a, b] = this.zoom, W = this.w - PAD_L - PAD_R; this.marks.forEach((m, i) => { const f = this.cursors[i], s = f == null ? -1 : (f - a) / (b - a); m.hidden = s < 0 || s > 1; if (!m.hidden) { m.style.transform = `translateX(${WHO + PAD_L + s * W}px)`; m.style.height = `${this.tall}px`; } });
    if (this.measuring && this.x) { const [p, q] = this.cursors, u = Math.abs(q - p) * this.x.span; put(this.diff, this.x.crank ? `A ${num(p * this.x.span)}°   B ${num(q * this.x.span)}°   ${num(u)}° apart` : `A to B: ${num(u)} ms, ${num(1000 / u)} Hz`); }
  }

  // --- grids ---------------------------------------------------------------------------------------
  drawGrid() {
    if (!this.where || !this.grid.isConnected) return;
    const [g, w, h] = fit(this.grid); g.fillStyle = PAPER; g.fillRect(0, 0, w, h); g.font = `400 12.5px ${FONT}`; g.textAlign = 'right'; g.textBaseline = 'middle'; g.lineWidth = 1;
    this.where.forEach((r, i) => { const x = this.axes[i]; if (!x || r.y > h || r.y + r.h < 0) return; g.strokeStyle = GRID; g.fillStyle = INK2; for (const t of x.ticks) { const y = Math.round(r.y + r.h - 6 - ((t - x.a) / (x.b - x.a)) * (r.h - 12)) + 0.5; g.beginPath(); g.moveTo(PAD_L, y); g.lineTo(w - PAD_R, y); g.stroke(); g.fillText(tickText(t, x.ticks), PAD_L - 6, y); } });
  }
  drawX() {
    if (!this.axis.isConnected || !this.x) return;
    const [g, w] = fit(this.axis), { crank, from, to } = this.x, W = w - PAD_L - PAD_R, unit = crank ? '° crank' : ' ms', X = (v) => PAD_L + ((v - from) / (to - from)) * W; g.clearRect(0, 0, w, AXIS); g.font = `400 12.5px ${FONT}`; g.fillStyle = INK2; g.textBaseline = 'middle';
    let T; if (crank) { const st = [90, 45, 30, 15, 10, 5, 2, 1, 0.5].find((s) => (to - from) / s >= 5) || 0.2, step = to - from > 720 ? 180 : st; T = []; for (let v = Math.ceil(from / step - 1e-6) * step; v <= to + 1e-6; v += step) T.push(v); } else T = ticks(from, to, 8);
    g.textAlign = 'right'; const tail = unit.trim(), end = w - PAD_R - g.measureText(tail).width - 8; let edge = -1; for (const t of T) { const s = `${tickText(t, T)}${crank ? '°' : ''}`, half = g.measureText(s).width / 2, at = Math.max(X(t), half + 2); if (at - half > edge + 9 && at + half < end) { g.textAlign = 'center'; g.fillText(s, at, 11); edge = at + half; } } g.textAlign = 'right'; g.fillText(tail, w - PAD_R, 11);
  }
  drawSpecGrid() {
    if (!this.box.clientWidth) return;
    const [g, w, h] = fit(this.sgrid), s = this.s || { top: 120, bottom: 35 }, H = h - SPEC_B, X = (f) => SPEC_L + (Math.log(f / 20) / Math.log(800)) * (w - SPEC_L);
    g.fillStyle = PAPER; g.fillRect(0, 0, w, h); g.font = `400 12.5px ${FONT}`; g.lineWidth = 1; g.textBaseline = 'middle'; for (const t of ticks(s.bottom, s.top, H > 150 ? 4 : 2)) { const y = Math.round(((s.top - t) / (s.top - s.bottom)) * H) + 0.5; g.strokeStyle = GRID; g.beginPath(); g.moveTo(SPEC_L, y); g.lineTo(w, y); g.stroke(); g.fillStyle = INK2; g.textAlign = 'right'; g.fillText(String(Math.round(t)), SPEC_L - 5, Math.max(y, 7)); }
    let edge = -1; for (const f of [20, 100, 1000, 10000, 50, 200, 500, 2000, 5000].sort((a, b) => a - b)) { g.fillStyle = INK2; const t = f >= 1000 ? `${f / 1000}k` : String(f), half = g.measureText(t).width / 2, x = f === 20 ? SPEC_L + half : X(f); if (x - half < edge + 5) continue; g.textAlign = 'center'; g.fillText(t, x, h - SPEC_B / 2 + 2); edge = x + half; }
  }
}
