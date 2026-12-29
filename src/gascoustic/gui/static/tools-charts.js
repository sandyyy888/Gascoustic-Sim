// Charts for the tools: lines, maps with contour lines, bars and tables, all with values under the pointer.
import { FONT, PROBE_LIGHT, num } from './palette.js';

export const SERIES = PROBE_LIGHT, INK = '#16191a', INK2 = '#545c5e', GRID = '#dfe3e2', PAPER = '#f8f9f8', GREY = '#aeb6b6';
export const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids.filter((k) => k != null)); return e; };
const hex = (h) => [1, 3, 5].map((k) => parseInt(h.slice(k, k + 2), 16));
const ramp = (stops) => { const out = new Uint8Array(768); for (let i = 0; i < 256; i++) { const t = (i / 255) * (stops.length - 1), k = Math.min(t | 0, stops.length - 2), a = hex(stops[k]), b = hex(stops[k + 1]); for (let j = 0; j < 3; j++) out[3 * i + j] = a[j] + (b[j] - a[j]) * (t - k); } return out; };
export const DIVERGING = ramp(['#d9eafd', '#84b9f3', '#338ced', '#2a5f98', '#4c5357', '#8a4441', '#d8494a', '#f59a90', '#ffe3dc']);
export const SEQUENTIAL = ramp(['#f8f9f8', '#cfe0f2', '#8fb8e4', '#4a8ad0', '#1f5fa6', '#123a68', '#0a1f38']);

const step125 = (raw) => { const p = 10 ** Math.floor(Math.log10(raw)), q = raw / p; return (q > 5 ? 10 : q > 2 ? 5 : q > 1 ? 2 : 1) * p; };
export function ticksOf(lo, hi, n) { const s = step125((hi - lo || 1) / n), out = []; for (let k = Math.ceil(lo / s - 1e-9); k * s <= hi + 1e-9 * s; k++) out.push(k * s); return [out, s]; }
function logTicks(lo, hi) { let out = []; for (let e = Math.floor(Math.log10(lo)); e <= Math.ceil(Math.log10(hi)); e++) for (const m of [1, 2, 5]) out.push(m * 10 ** e); out = out.filter((v) => v >= lo * 0.999 && v <= hi * 1.001); return out.length > 9 ? out.filter((v) => Math.abs(Math.log10(v) - Math.round(Math.log10(v))) < 1e-9) : out; }
export function show(v, step) {
  if (v == null || v !== v) return 'n/a';
  if (step === 0) return String(+v.toPrecision(3)).replace('-', '\u2212');
  const d = step ? Math.max(0, Math.min(6, -Math.floor(Math.log10(Math.abs(step)) + 1e-9))) : null, s = d == null ? num(v) : Math.abs(v) < (step || 1) * 1e-9 ? '0' : v.toFixed(d);
  return s.replace('-', '\u2212').replace(/\B(?=(\d{3})+(?!\d)(?=\.|$))/g, Math.abs(v) >= 1000 && !s.includes(',') ? ',' : '');
}

export function decode(m) { // tables arrive as lists, large ones packed into 16 bits
  if (Array.isArray(m)) { const rows = m.length, cols = m[0]?.length || 0, d = new Float32Array(rows * cols); m.forEach((r, i) => r.forEach((v, j) => { d[i * cols + j] = v ?? NaN; })); return { rows, cols, d }; }
  const raw = atob(m.b64), q = new Uint8Array(raw.length); for (let i = 0; i < raw.length; i++) q[i] = raw.charCodeAt(i);
  const u = new Uint16Array(q.buffer), d = new Float32Array(u.length), k = (m.hi - m.lo) / 65534; for (let i = 0; i < u.length; i++) d[i] = u[i] === 65535 ? NaN : m.lo + k * u[i];
  return { rows: m.shape[0], cols: m.shape[1], d };
}

export class Chart {
  // spec: {title, unit, x: 'label', series: [{x, y, name, colour, width, dash, marks, points}], xlog, ylog, zero, xmarks: [[x, text]], yrange}
  //   or: {title, unit, x: 'label', y: 'label', map: {rows, cols, d}, xs, ys, middle, limits, bands: [{from, to, name}], contours: [[level, lines]], xlog, cross: fn}
  constructor(height = 240, onpick = null) {
    this.height = height; this.onpick = onpick; this.base = el('canvas'); this.over = el('canvas'); this.tip = el('div', { className: 't-tip', hidden: true }); this.legend = el('div', { className: 't-legend' });
    this.head = el('div', { className: 't-head' }, el('b'), el('span')); this.box = el('div', { className: 't-plot' }, this.base, this.over, this.tip); this.box.style.height = `${height}px`;
    this.root = el('figure', { className: 't-chart' }, this.head, this.legend, this.box, el('figcaption'));
    new ResizeObserver(() => this.draw()).observe(this.box);
    this.box.addEventListener('pointermove', (e) => { const r = this.box.getBoundingClientRect(); this.mouse = [e.clientX - r.left, e.clientY - r.top]; this.hover(); });
    this.box.addEventListener('pointerleave', () => { this.mouse = null; this.hover(); });
    this.box.addEventListener('click', () => { if (this.onpick && this.at) this.onpick(this.at); });
  }
  set(spec) {
    this.spec = spec; this.image = null; this.head.firstChild.textContent = spec.title || ''; this.head.lastChild.textContent = spec.unit || ''; this.root.lastChild.textContent = spec.caption || ''; this.root.lastChild.hidden = !spec.caption;
    const named = (spec.series || []).filter((s) => s.name); this.legend.replaceChildren(...(named.length > 1 ? named.map((s) => { const i = el('i'); i.style.borderTop = `3px ${s.dash ? 'dashed' : 'solid'} ${this.colour(s)}`; return el('span', {}, i, s.name); }) : [])); this.legend.hidden = named.length < 2;
    this.box.setAttribute('role', 'img'); this.box.setAttribute('aria-label', spec.title || 'Chart'); this.draw(); return this;
  }
  colour(s) { const all = this.spec.series; return s.colour || (all.length === 1 ? INK : SERIES[all.indexOf(s) % 8]); }
  fit(c) { const d = Math.min(window.devicePixelRatio || 1, 2.5), w = this.box.clientWidth, h = this.height, W = Math.round(w * d), H = Math.round(h * d); if (c.width !== W || c.height !== H) { c.width = W; c.height = H; } const g = c.getContext('2d'); g.setTransform(d, 0, 0, d, 0, 0); g.clearRect(0, 0, w, h); return [g, w, h]; }

  draw() {
    const s = this.spec; if (!s || !this.box.clientWidth) return;
    const [g, w, h] = this.fit(this.base); g.font = `400 12.5px ${FONT}`; g.textBaseline = 'middle'; g.lineJoin = 'round';
    if (s.map) this.scaleMap(s); else if (!this.scaleLines(s)) { g.fillStyle = INK2; g.fillText('Nothing to show yet', 14, 20); this.X = null; return; }
    const [x0, x1, y0, y1] = this.range, fx = s.xlog ? Math.log10 : (v) => v, fy = s.ylog ? Math.log10 : (v) => v;
    const [ty, sy] = s.ylog ? [logTicks(y0, y1), 0] : ticksOf(y0, y1, Math.max(2, Math.round(h / 52))), L = Math.max(...ty.map((v) => g.measureText(show(v, sy)).width), 12) + 14 + (s.map ? 16 : 0), R = s.map ? 76 : 16, T = s.bands ? 20 : 8, B = s.x ? 36 : 22;
    this.X = (v) => L + ((fx(v) - fx(x0)) / (fx(x1) - fx(x0))) * (w - L - R); this.Y = (v) => h - B - ((fy(v) - fy(y0)) / (fy(y1) - fy(y0))) * (h - T - B); this.pad = [L, R, T, B, w, h];
    this.IX = (p) => { const t = (p - L) / (w - L - R), v = fx(x0) + t * (fx(x1) - fx(x0)); return s.xlog ? 10 ** v : v; }; this.IY = (p) => { const v = fy(y0) + ((h - B - p) / (h - T - B)) * (fy(y1) - fy(y0)); return s.ylog ? 10 ** v : v; };
    if (s.map) this.paintMap(g, s, L, T, w - L - R, h - T - B, w);
    g.lineWidth = 1; g.fillStyle = INK2; g.textAlign = 'right';
    for (const v of ty) { const y = Math.round(this.Y(v)) + 0.5; if (!s.map) { g.strokeStyle = GRID; g.beginPath(); g.moveTo(L, y); g.lineTo(w - R, y); g.stroke(); } g.fillText(show(v, sy), L - 7, y); }
    const [tx, sx] = s.xlog ? [logTicks(x0, x1), 0] : ticksOf(x0, x1, Math.max(2, Math.round((w - L - R) / 80))); g.textAlign = 'center'; let edge = -99;
    for (const v of tx) { const t = s.xlog && v >= 1000 ? `${v / 1000}k` : show(v, sx), p = this.X(v), k = g.measureText(t).width / 2; if (p - k < edge + 8) continue; edge = p + k; g.fillText(t, p, h - B + 12); }
    if (s.x) g.fillText(s.x, (L + w - R) / 2, h - 8);
    if (s.map && s.y) { g.save(); g.translate(9, (T + h - B) / 2); g.rotate(-Math.PI / 2); g.fillText(s.y, 0, 0); g.restore(); }
    for (const [v, t] of s.xmarks || []) if (v >= x0 && v <= x1) { const p = this.X(v); g.strokeStyle = INK2; g.setLineDash([4, 3]); g.beginPath(); g.moveTo(p, T); g.lineTo(p, h - B); g.stroke(); g.setLineDash([]); g.textAlign = 'left'; g.fillText(t, p + 4, T + 8); }
    if (!s.map) for (const q of s.series) this.paintLine(g, q);
    this.hover();
  }
  scaleLines(s) {
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity, any = false;
    for (const q of s.series || []) for (let i = 0; i < q.x.length; i++) { const x = q.x[i], y = q.y[i]; if (x == null || y == null || x !== x || y !== y || (s.xlog && x <= 0) || (s.ylog && y <= 0)) continue; any = true; if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
    if (!any) return false;
    if (s.zero) { y0 = Math.min(y0, 0); y1 = Math.max(y1, 0); } if (x1 <= x0) { x0 -= 0.5; x1 += 0.5; }
    if (s.ylog) { y0 /= 1.15; y1 *= 1.15; } else { const r = y1 - y0 || Math.abs(y1) || 1; if (!(s.zero && y0 === 0)) y0 -= 0.07 * r; y1 += 0.08 * r; }
    this.range = [...(s.xrange || [x0, x1]), ...(s.yrange || [y0, y1])]; return true;
  }
  paintLine(g, q) {
    const c = this.colour(q), [L, R, T, B, w, h] = this.pad; g.save(); g.beginPath(); g.rect(L - 6, T - 6, w - L - R + 12, h - T - B + 12); g.clip();
    if (!q.points) { g.strokeStyle = c; g.lineWidth = q.width || 2; g.setLineDash(q.dash ? [6, 4] : []); g.beginPath(); let pen = false; for (let i = 0; i < q.x.length; i++) { const y = q.y[i]; if (y == null || y !== y || q.x[i] == null) { pen = false; continue; } const a = this.X(q.x[i]), b = this.Y(y); if (pen) g.lineTo(a, b); else g.moveTo(a, b); pen = true; } g.stroke(); g.setLineDash([]); }
    if (q.points || (q.marks ?? q.x.length < 26)) for (let i = 0; i < q.x.length; i++) { const y = q.y[i]; if (y == null || y !== y) continue; const a = this.X(q.x[i]), b = this.Y(y); g.fillStyle = PAPER; g.beginPath(); g.arc(a, b, 5, 0, 7); g.fill(); g.fillStyle = c; g.beginPath(); g.arc(a, b, q.points ? 3.6 : 3.2, 0, 7); g.fill(); }
    g.restore();
  }
  scaleMap(s) {
    const { d } = s.map; let lo = Infinity, hi = -Infinity; if (s.limits) [lo, hi] = s.limits; else for (const v of d) if (v === v) { if (v < lo) lo = v; if (v > hi) hi = v; }
    if (s.middle != null) { const r = Math.max(hi - s.middle, s.middle - lo, 1e-9); lo = s.middle - r; hi = s.middle + r; } this.lim = [lo, hi]; this.range = [s.xs[0], s.xs.at(-1), s.ys[0], s.ys.at(-1)];
  }
  value(x, y) { // bilinear between the points of the table
    const s = this.spec, { rows, cols, d } = s.map, at = (a, v) => { if (v < a[0] || v > a.at(-1)) return null; let i = 0, j = a.length - 1; while (j - i > 1) { const m = (i + j) >> 1; if (a[m] <= v) i = m; else j = m; } return [i, a.length > 1 ? (v - a[i]) / (a[i + 1] - a[i]) : 0]; }, p = at(s.xs, x), q = at(s.ys, y);
    if (!p || !q) return NaN; const [i, f] = p, [j, k] = q, i1 = Math.min(i + 1, cols - 1), j1 = Math.min(j + 1, rows - 1), v = (r, c, n) => (n < 1e-6 ? 0 : d[r * cols + c] * n); return v(j, i, (1 - f) * (1 - k)) + v(j, i1, f * (1 - k)) + v(j1, i, (1 - f) * k) + v(j1, i1, f * k);
  }
  paintMap(g, s, L, T, W, H, w) {
    const [lo, hi] = this.lim, map = s.middle != null ? DIVERGING : SEQUENTIAL, nx = Math.max(2, Math.round(W)), ny = Math.max(2, Math.round(H));
    if (!this.image || this.image.width !== nx || this.image.height !== ny) {
      const im = new ImageData(nx, ny); for (let j = 0; j < ny; j++) { const y = this.IY(T + ((j + 0.5) / ny) * H); for (let i = 0; i < nx; i++) { const v = this.value(this.IX(L + ((i + 0.5) / nx) * W), y), o = 4 * (j * nx + i); if (v !== v) { im.data[o] = 226; im.data[o + 1] = im.data[o + 2] = 229; } else { const c = 3 * Math.max(0, Math.min(255, Math.round(((v - lo) / (hi - lo || 1)) * 255))); im.data[o] = map[c]; im.data[o + 1] = map[c + 1]; im.data[o + 2] = map[c + 2]; } im.data[o + 3] = 255; } }
      this.image = el('canvas', { width: nx, height: ny }); this.image.getContext('2d').putImageData(im, 0, 0);
    }
    g.drawImage(this.image, L, T, W, H); g.save(); g.beginPath(); g.rect(L, T, W, H); g.clip(); g.strokeStyle = INK; g.lineWidth = 1.1; const labels = [];
    for (const [lv, lines] of s.contours || []) { for (const p of lines) { if (p.length < 3) continue; g.beginPath(); p.forEach(([a, b], i) => (i ? g.lineTo(this.X(a), this.Y(b)) : g.moveTo(this.X(a), this.Y(b)))); g.stroke(); } const p = [...lines].sort((a, b) => b.length - a.length)[0]; if (p?.length > 3) labels.push([lv, ...p[p.length >> 1]]); }
    if (s.region) { // the map ends at the full-load curve
      const { x, top, bottom } = s.region; g.fillStyle = '#e2e5e5'; for (const [edge, y] of [[top, T], [bottom, T + H]]) { g.beginPath(); g.moveTo(L, y); x.forEach((r, i) => g.lineTo(this.X(r), this.Y(edge[i]))); g.lineTo(L + W, y); g.closePath(); g.fill(); } g.strokeStyle = INK; g.lineWidth = 2; g.beginPath(); x.forEach((r, i) => (i ? g.lineTo(this.X(r), this.Y(top[i])) : g.moveTo(this.X(r), this.Y(top[i])))); g.stroke();
      const inside = (a, b) => { let i = 1; while (i < x.length - 1 && x[i] < a) i++; const t = (a - x[i - 1]) / (x[i] - x[i - 1] || 1), at = (e) => e[i - 1] + t * (e[i] - e[i - 1]); return b < at(top) && b > at(bottom); }; for (let i = labels.length - 1; i >= 0; i--) { const best = s.contours.find((q) => q[0] === labels[i][0])[1].flat().filter(([a, b]) => inside(a, b)); if (best.length) labels[i] = [labels[i][0], ...best[best.length >> 1]]; else labels.splice(i, 1); }
    }
    g.textAlign = 'center'; for (const [lv, a, b] of labels) { const t = show(lv), k = g.measureText(t).width / 2 + 4, x = this.X(a), y = this.Y(b); g.fillStyle = 'rgba(248,249,248,.88)'; g.fillRect(x - k, y - 8, 2 * k, 16); g.fillStyle = INK; g.fillText(t, x, y); } g.restore();
    for (const b of s.bands || []) { const a = this.X(b.from), c = this.X(b.to); g.strokeStyle = 'rgba(248,249,248,.6)'; g.beginPath(); g.moveTo(c, T); g.lineTo(c, T + H); g.stroke(); if (g.measureText(b.name).width < c - a - 4) { g.fillStyle = INK2; g.textAlign = 'center'; g.fillText(b.name, (a + c) / 2, 9); } }
    for (let i = 0; i < H; i++) { const c = 3 * Math.round((1 - i / H) * 255); g.fillStyle = `rgb(${map[c]},${map[c + 1]},${map[c + 2]})`; g.fillRect(w - 62, T + i, 11, 1.5); } const [tv, ts] = ticksOf(lo, hi, 4); g.fillStyle = INK2; g.textAlign = 'left'; for (const v of tv) g.fillText(show(v, ts), w - 47, T + H - ((v - lo) / (hi - lo || 1)) * H);
  }
  hover() {
    const [g] = this.fit(this.over), s = this.spec, m = this.mouse; this.at = null; if (!m || !s || !this.X) { this.tip.hidden = true; return; }
    const [L, R, T, B, w, h] = this.pad; if (m[0] < L - 4 || m[0] > w - R + 4 || m[1] < T || m[1] > h - B) { this.tip.hidden = true; return; }
    const lines = [], x = this.IX(m[0]); g.strokeStyle = INK; g.lineWidth = 1;
    if (s.map) { const y = this.IY(m[1]), v = this.value(x, y); this.at = [x, y, v]; g.beginPath(); g.moveTo(m[0], T); g.lineTo(m[0], h - B); g.moveTo(L, m[1]); g.lineTo(w - R, m[1]); g.stroke(); lines.push(el('b', { textContent: `${show(v)} ${s.unit || ''}` }), el('span', { textContent: `${s.x.split(',')[0]} ${show(x)}` }), el('span', { textContent: `${s.y.split(',')[0]} ${show(y)}` })); }
    else {
      let best = Infinity, bx = null; for (const q of s.series) for (let i = 0; i < q.x.length; i++) if (q.y[i] != null && q.y[i] === q.y[i]) { const e = s.closed ? Math.hypot(this.X(q.x[i]) - m[0], this.Y(q.y[i]) - m[1]) : Math.abs(this.X(q.x[i]) - m[0]); if (e < best) { best = e; bx = q.x[i]; this.near = [q, i]; } }
      if (bx == null) { this.tip.hidden = true; return; } this.at = [bx]; const p = this.X(bx); g.beginPath(); g.moveTo(p, T); g.lineTo(p, h - B); g.stroke(); lines.push(el('b', { textContent: `${show(bx)} ${(s.x || '').split(', ')[1] || ''}` }));
      for (const q of s.closed ? [this.near[0]] : s.series) { let i = s.closed ? this.near[1] : -1; if (!s.closed) { let e = Infinity; for (let k = 0; k < q.x.length; k++) { const d = Math.abs(q.x[k] - bx); if (d < e && q.y[k] != null && q.y[k] === q.y[k]) { e = d; i = k; } } } if (i < 0) continue; g.fillStyle = this.colour(q); g.beginPath(); g.arc(this.X(q.x[i]), this.Y(q.y[i]), 4, 0, 7); g.fill(); const dot = el('i'); dot.style.background = this.colour(q); lines.push(el('span', {}, dot, `${q.name ? `${q.name}: ` : ''}${show(q.y[i])} ${s.unit || ''}`)); }
    }
    this.tip.replaceChildren(...lines); this.tip.hidden = false; const tw = this.tip.offsetWidth, th = this.tip.offsetHeight; this.tip.style.transform = `translate(${m[0] + 14 + tw > w ? m[0] - tw - 12 : m[0] + 14}px, ${Math.max(2, Math.min(h - th - 2, m[1] - th - 8))}px)`;
  }
}

export function bars(items, unit) { // [[name, value], ...] around a common zero
  const v = items.map((i) => i[1] ?? 0), lo = Math.min(0, ...v), hi = Math.max(0, ...v), k = 100 / (hi - lo || 1), root = el('div', { className: 't-bars' });
  for (const [n, q] of items) { const b = el('i', { className: q < 0 ? 'neg' : '' }); b.style.left = `${((Math.min(q ?? 0, 0) - lo) * k).toFixed(2)}%`; b.style.width = `${Math.max(Math.abs(q ?? 0) * k, 0.4).toFixed(2)}%`; root.append(el('span', { textContent: n }), el('div', {}, b), el('output', { textContent: `${show(q)} ${unit}` })); } return root;
}
export function table(head, rows, limit = 600) {
  const cell = (v) => el('td', { textContent: v == null ? '' : typeof v === 'number' ? show(v) : v, className: typeof v === 'number' || v == null ? '' : 'text' });
  return el('div', { className: 't-table' }, el('table', {}, el('thead', {}, el('tr', {}, ...head.map((h) => el('th', { textContent: h })))), el('tbody', {}, ...rows.slice(0, limit).map((r) => el('tr', {}, ...r.map(cell))))), rows.length > limit ? el('p', { className: 'quiet', textContent: `${rows.length - limit} more rows are in the file.` }) : null);
}
export function save(name, head, rows) { // download as a table every spreadsheet can read
  const q = (v) => (v == null || v !== v ? '' : typeof v === 'number' ? String(+v.toPrecision(7)) : /[",\n]/.test(v) ? `"${String(v).replace(/"/g, '""')}"` : v), b = el('button', { type: 'button', textContent: 'Save as CSV' });
  b.onclick = () => { const r = typeof rows === 'function' ? rows() : rows, a = el('a', { href: URL.createObjectURL(new Blob([`\ufeff${[head, ...r].map((l) => l.map(q).join(',')).join('\r\n')}\r\n`], { type: 'text/csv' })), download: name }); a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 5000); }; return b;
}
