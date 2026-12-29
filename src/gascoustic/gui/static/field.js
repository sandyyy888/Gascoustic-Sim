// The 2D view: a picture of the gas, tools to measure, draw walls and launch pulses.
import { FONT, MAPS, PROBE_DARK, chipInk, fit, num } from './palette.js';

const FIELD = '#24282b', EDGE = '#a3adb0', INK = '#e6eaea', INK2 = '#a3adb0';
const MAP = { pressure: 'p', velocity: 'v', mach: 'v', vorticity: 'p', schlieren: 's', temperature: 'T', dye: 'y' };
const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
const rgb = (c) => (c[0] === '#' ? [1, 3, 5].map((k) => parseInt(c.slice(k, k + 2), 16)) : c.match(/\d+/g).map(Number));
const word = (c) => { const [r, g, b] = rgb(c); return (255 << 24) | (b << 16) | (g << 8) | r; };
const PULSES = [[100, '100 Pa, loud sound'], [2000, '2 kPa'], [20000, '0.2 bar'], [200000, '2 bar, a blast'], [-20000, '0.2 bar suction']];

export class FieldView {
  constructor(canvas, legend, tools, tip, send, pick) {
    Object.assign(this, { canvas, legend, tools, tip, send, pick, active: false, probes: [], tool: 'measure', brush: 3, pulse: 2000, pixels: document.createElement('canvas') });
    canvas.addEventListener('pointerdown', (e) => this.active && this.down(e));
    canvas.addEventListener('pointermove', (e) => this.active && this.move(e));
    canvas.addEventListener('pointerup', (e) => this.active && this.up(e));
    canvas.addEventListener('pointerleave', () => { if (this.active) { this.at = null; tip.hidden = true; this.dirty = true; } });
    for (const k of ['pointerdown', 'pointermove', 'pointerup']) canvas.addEventListener(k, () => { this.dirty = true; });
    window.addEventListener('resize', () => { this.dirty = true; });
  }

  open(p) {
    this.p = p.field; this.active = true; this.d = null; this.head = null; this.at = null; this.strokes = p.field.strokes;
    this.brush = Math.max(3 * p.field.cell, 0.02 * (p.field.y[1] - p.field.y[0]));
    this.dirty = true; this.build();
  }
  set probes(v) { this._probes = v; this.dirty = true; }
  get probes() { return this._probes; }
  close() { this.active = false; this.tools.replaceChildren(); this.canvas.style.cursor = ''; }

  // --- tools -----------------------------------------------------------------------------------
  build() {
    const seg = (label, items, now, on) => {
      const box = el('div', { className: 'seg' }); box.setAttribute('role', 'radiogroup'); box.setAttribute('aria-label', label);
      for (const [id, text, title] of items) {
        const b = el('button', { type: 'button', textContent: text, title: title || '' }); b.setAttribute('role', 'radio'); b.setAttribute('aria-checked', String(id === now));
        b.onclick = () => { for (const x of box.children) x.setAttribute('aria-checked', String(x === b)); on(id); }; box.append(b);
      }
      return box;
    };
    this.option = el('span', { className: 'option' });
    this.undo = el('button', { type: 'button', textContent: 'Undo drawing' }); this.undo.onclick = () => this.send('field', { op: 'undo' });
    this.tools.replaceChildren(
      seg('Colour shows', this.p.views.map((v) => [v.id, v.label, v.title]), this.p.view, (id) => { this.p.view = id; this.send('field', { op: 'view', value: id }); }),
      seg('Tool', [['measure', 'Measure', 'Click to place a probe, drag a probe to move it'], ['wall', 'Draw wall'], ['erase', 'Erase wall'], ['pulse', 'Pressure pulse', 'Click to release a small ball of compressed gas']], this.tool, (id) => { this.tool = id; this.options(); }),
      this.option, this.undo);
    this.options();
  }
  options() {
    this.option.replaceChildren(); this.pick(null);
    if (this.tool === 'wall' || this.tool === 'erase') {
      const r = el('input', { type: 'range', min: Math.log(this.p.cell), max: Math.log(0.3 * (this.p.y[1] - this.p.y[0])), step: 0.01, value: Math.log(this.brush) }), out = el('output');
      const show = () => { out.textContent = `${num(this.brush * 1000)} mm`; r.style.setProperty('--fill', `${(100 * (r.value - r.min)) / (r.max - r.min)}%`); };
      r.oninput = () => { this.brush = Math.exp(+r.value); show(); }; show(); this.option.append(el('label', { className: 'inline' }, 'Width ', r, out));
    } else if (this.tool === 'pulse') {
      const s = el('select', {}, ...PULSES.map(([v, t]) => new Option(t, v, false, v === this.pulse))); s.setAttribute('aria-label', 'Strength of the pulse'); s.onchange = () => { this.pulse = +s.value; }; this.option.append(s);
    }
    this.undo.hidden = !this.strokes; this.canvas.style.cursor = 'crosshair';
  }
  info(m) { if (m.strokes != null) { this.strokes = m.strokes; this.undo.hidden = !m.strokes; } if (m.sound != null) this.sound = m.sound; }

  // --- data --------------------------------------------------------------------------------------
  frame(h, buf, o) {
    this.head = h;
    const n = h.w * h.h, src = new Uint8Array(buf, o, n), key = MAP[h.view], map = MAPS[key];
    if (this.lutKey !== key) { // colour table; the last entry marks walls
      this.lut = new Uint32Array(256); for (let i = 0; i < 255; i++) this.lut[i] = word(map[Math.round((i / 254) * 255)]); this.lutKey = key;
    }
    const make = (lut) => {
      const img = new ImageData(h.w, h.h), px = new Uint32Array(img.data.buffer), wall = word(FIELD), edge = word(EDGE), W = h.w;
      for (let j = 0, k = 0; j < h.h; j++) for (let i = 0; i < W; i++, k++) {
        const v = src[k];
        if (v !== 255) px[k] = lut[v];
        else px[k] = (i > 0 && src[k - 1] !== 255) || (i < W - 1 && src[k + 1] !== 255) || (j > 0 && src[k - W] !== 255) || (j < h.h - 1 && src[k + W] !== 255) ? edge : wall;
      }
      return img;
    };
    const mirror = this.p.axisymmetric, c = this.pixels, H = mirror ? 2 * h.h : h.h;
    if (c.width !== h.w || c.height !== H) { c.width = h.w; c.height = H; }
    const g = c.getContext('2d'); g.putImageData(make(this.lut), 0, 0);
    if (mirror) { // the other half of the cross-section; rotation has the opposite sign there
      const m = h.view === 'vorticity' ? make(this.lut.map((v, i, a) => (i < 255 ? a[254 - i] : v))) : null;
      if (m) { const t = (this.tmp ||= document.createElement('canvas')); t.width = h.w; t.height = h.h; t.getContext('2d').putImageData(m, 0, 0); g.save(); g.scale(1, -1); g.drawImage(t, 0, -H); g.restore(); }
      else { g.save(); g.scale(1, -1); g.drawImage(c, 0, 0, h.w, h.h, 0, -H, h.w, h.h); g.restore(); }
    }
    this.data = src; this.dirty = true; this.drawLegend();
  }

  // --- geometry -------------------------------------------------------------------------------------
  layout(w, h) {
    const p = this.p, X = p.x[1] - p.x[0], Y = (p.y[1] - p.y[0]) * (p.axisymmetric ? 2 : 1), top = this.tools.offsetHeight + 24, bot = 66, side = 22;
    const s = Math.min((w - 2 * side) / X, (h - top - bot) / Y);
    this.v = { s, x: (w - s * X) / 2, y: top + (h - top - bot - s * Y) / 2, w: s * X, h: s * Y };
  }
  X(x) { return this.v.x + (x - this.p.x[0]) * this.v.s; }
  Y(y) { return this.v.y + (this.p.y[1] - y) * this.v.s; }
  spot(e) {
    const r = this.canvas.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top, v = this.v, p = this.p;
    if (!v) return null;
    let x = p.x[0] + (mx - v.x) / v.s, y = p.y[1] - (my - v.y) / v.s;
    const inside = mx >= v.x && mx <= v.x + v.w && my >= v.y && my <= v.y + v.h;
    if (p.axisymmetric) y = Math.abs(y);
    return { mx, my, x, y, inside, probe: this.probes.find((q) => Math.hypot(this.X(q.x) - mx, this.Y(q.y) - my) < 14) };
  }
  value(x, y) {
    const h = this.head, p = this.p; if (!h || !this.data) return null;
    const i = Math.floor(((x - p.x[0]) / (p.x[1] - p.x[0])) * h.w), j = Math.floor(((p.y[1] - y) / (p.y[1] - p.y[0])) * h.h);
    if (i < 0 || j < 0 || i >= h.w || j >= h.h) return null;
    const v = this.data[j * h.w + i];
    return v === 255 ? 'wall' : h.lo + (v / 254) * (h.hi - h.lo);
  }

  // --- pointer ----------------------------------------------------------------------------------------
  down(e) {
    const s = this.spot(e); if (!s?.inside) return;
    this.canvas.setPointerCapture(e.pointerId); this.pick(null);
    if (this.tool === 'measure') { this.drag = s.probe ? { id: s.probe.id, x: s.probe.x, y: s.probe.y } : null; this.press = s; }
    else if (this.tool === 'pulse') this.send('field', { op: 'pulse', x: s.x, y: s.y, overpressure: this.pulse });
    else { this.painting = [[s.x, s.y]]; this.begin = true; this.flush(); }
  }
  move(e) {
    const s = this.spot(e); this.at = s; if (!s) return;
    if (this.drag) { const q = this.probes.find((k) => k.id === this.drag.id); if (q && Math.hypot(s.mx - this.press.mx, s.my - this.press.my) > 3) { this.drag.moved = true; q.x = Math.min(Math.max(s.x, this.p.x[0]), this.p.x[1]); q.y = Math.min(Math.max(s.y, this.p.y[0]), this.p.y[1]); } }
    if (this.painting) this.painting.push([s.x, s.y]);
    this.showTip(s);
  }
  up(e) {
    const s = this.spot(e);
    if (this.painting) { this.flush(); this.painting = null; this.send('field', { op: 'wall_end' }); return; }
    if (this.drag) { const q = this.probes.find((k) => k.id === this.drag.id); if (this.drag.moved && q) this.send('probe_move', { id: q.id, x: q.x, y: q.y }); this.drag = null; return; }
    if (this.tool === 'measure' && this.press && s?.inside && Math.hypot(s.mx - this.press.mx, s.my - this.press.my) < 5) this.pick({ mx: s.mx, my: s.my, x: s.x, y: s.y, field: true, label: `${Math.round(s.x * 1000)}, ${Math.round(s.y * 1000)} mm` });
    this.press = null;
  }
  flush() { // sends the points drawn since the last picture
    if (!this.painting?.length) return;
    this.send('field', { op: 'wall', points: this.painting, width: this.brush, solid: this.tool === 'wall', begin: !!this.begin }); this.begin = false; this.painting = [];
  }
  showTip(s) {
    const t = this.tip;
    if (!s.inside || this.painting || !this.head) { t.hidden = true; return; }
    const v = this.value(s.x, s.y), h = this.head, [k, u] = this.unit(h);
    t.replaceChildren(el('b', { textContent: v === 'wall' ? 'Wall' : `${v <= h.lo && h.lo !== 0 ? 'below ' : v >= h.hi ? 'above ' : ''}${num(h.view === 'temperature' ? v - 273.15 : v * k)} ${u}`.replace('-', '−') }), el('br'), `${num(s.x * 1000)}, ${num(s.y * 1000)} mm`);
    t.hidden = false; const w = this.canvas.clientWidth; t.style.left = `${Math.min(s.mx + 14, w - t.offsetWidth - 6)}px`; t.style.top = `${Math.max(4, s.my - 46)}px`;
  }

  // --- drawing ------------------------------------------------------------------------------------------
  unit(h) {
    const m = Math.max(Math.abs(h.lo), Math.abs(h.hi));
    if (h.view === 'pressure') return m >= 1e5 ? [1e-5, 'bar'] : m >= 1000 ? [1e-3, 'kPa'] : [1, 'Pa'];
    if (h.view === 'temperature') return [1, '°C'];
    if (h.view === 'vorticity') return m >= 1e5 ? [1e-3, 'thousand 1/s'] : [1, '1/s'];
    if (h.view === 'dye') return [100, '%'];
    return [1, h.unit];
  }
  draw() { // only when there is something new: the processor is needed for the gas
    this.flush();
    if (!this.dirty) return false;
    this.dirty = false;
    const [g, w, h] = fit(this.canvas);
    g.fillStyle = FIELD; g.fillRect(0, 0, w, h);
    if (!this.head) return false;
    this.layout(w, h); const v = this.v, p = this.p;
    g.imageSmoothingEnabled = true; g.imageSmoothingQuality = 'low'; g.drawImage(this.pixels, v.x, v.y, v.w, v.h);
    g.strokeStyle = '#485055'; g.lineWidth = 1; g.strokeRect(Math.round(v.x) - 0.5, Math.round(v.y) - 0.5, Math.round(v.w) + 1, Math.round(v.h) + 1);
    if (p.axisymmetric) { g.strokeStyle = 'rgba(230,234,234,.4)'; g.setLineDash([14, 4, 2, 4]); g.beginPath(); g.moveTo(v.x, this.Y(0)); g.lineTo(v.x + v.w, this.Y(0)); g.stroke(); g.setLineDash([]); }
    this.scale(g, v);
    g.textAlign = 'center'; g.textBaseline = 'middle';
    this.probes.forEach((q, i) => {
      const x = this.X(q.x), y = this.Y(q.y), c = i < 8 ? PROBE_DARK[i] : '#a3adb0';
      g.fillStyle = FIELD; g.beginPath(); g.arc(x, y, 11.5, 0, 7); g.fill(); g.fillStyle = c; g.beginPath(); g.arc(x, y, 9.5, 0, 7); g.fill();
      g.fillStyle = i < 8 ? chipInk(i) : FIELD; g.font = `600 13px ${FONT}`; g.fillText(i + 1, x, y + 0.5);
    });
    if (this.at?.inside && (this.tool === 'wall' || this.tool === 'erase')) { g.strokeStyle = INK; g.lineWidth = 1.5; g.beginPath(); g.arc(this.at.mx, this.at.my, Math.max(2, (this.brush / 2) * v.s), 0, 7); g.stroke(); }
    g.textAlign = 'right'; g.textBaseline = 'alphabetic'; g.fillStyle = INK; g.font = `500 17px ${FONT}`; g.fillText(`${(this.head.t * 1000).toFixed(3)} ms`, w - 16, h - 36);
    g.fillStyle = INK2; g.font = `400 14px ${FONT}`; g.fillText(`${this.head.slow > 0 && this.head.slow < 1e9 ? `slowed ${num(+this.head.slow.toPrecision(2))} times, ` : ''}${p.nx} × ${p.ny} cells on the ${p.device}`, w - 16, h - 15);
    return true;
  }
  scale(g, v) { // a length to compare with
    const want = 90 / v.s, e = 10 ** Math.floor(Math.log10(want)), L = [5, 2, 1].map((k) => k * e).find((k) => k <= want), x1 = v.x + v.w - 12, y = v.y + v.h - 14;
    g.fillStyle = 'rgba(36,40,43,.72)'; g.fillRect(x1 - L * v.s - 8, y - 19, L * v.s + 16, 27);
    g.strokeStyle = INK; g.lineWidth = 1.5; g.beginPath(); g.moveTo(x1 - L * v.s, y - 4); g.lineTo(x1 - L * v.s, y + 1); g.lineTo(x1, y + 1); g.lineTo(x1, y - 4); g.stroke();
    g.fillStyle = INK; g.font = `400 13px ${FONT}`; g.textAlign = 'center'; g.textBaseline = 'alphabetic'; g.fillText(`${num(L * 1000)} mm`.replace('.0 ', ' ').replace('.00 ', ' '), x1 - (L * v.s) / 2, y - 6);
  }
  drawLegend() {
    const [g, w] = fit(this.legend), h = this.head, map = MAPS[MAP[h.view]], [k, u] = this.unit(h), T = h.view === 'temperature', f = (v) => (T ? num(v - 273.15) : num(v * k)).replace('-', '−'), div = h.lo < 0 && Math.abs(h.lo + h.hi) < 1e-6 * h.hi;
    g.clearRect(0, 0, w, 60); g.font = `400 13px ${FONT}`; g.fillStyle = INK2; g.textBaseline = 'alphabetic'; g.textAlign = 'left'; g.fillText(`${h.title}, ${u}`, 0, 11);
    for (let i = 0; i < 256; i++) { g.fillStyle = map[i]; g.fillRect((i / 256) * (w - 2), 17, (w - 2) / 256 + 0.8, 9); }
    g.fillStyle = INK2; g.fillText(f(h.lo), 0, 40); g.textAlign = 'right'; g.fillText((div ? '+' : '') + f(h.hi), w - 2, 40); if (div) { g.textAlign = 'center'; g.fillText('0', (w - 2) / 2, 40); }
  }
}
