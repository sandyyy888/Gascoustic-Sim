// The left dock: all parts to drag onto the drawing board, and the list of what is in the model.
import { el, icon as sign, keep, recall, say, tip, toast } from './ui.js';
import { icon } from './symbols.js';
import { nameIn } from './model.js';

const PIPE = { type: null, title: 'Pipe', piece: { pipes: { pipe1: { from: [-70, 0], to: [70, 0], length: '500 mm', diameter: '50 mm' } } } };
const own = () => { try { return JSON.parse(localStorage.getItem('gascoustic.parts') || '[]'); } catch { return []; } };
const store = (list) => { try { localStorage.setItem('gascoustic.parts', JSON.stringify(list)); } catch { toast('This browser does not let me remember your own parts.'); } };

export class Library {
  constructor(root, doc, bench) {
    Object.assign(this, { root, doc, bench }); this.find = el('input', { type: 'search', placeholder: 'Find a part', id: 'find-part', spellcheck: false }); this.find.setAttribute('aria-label', 'Find a part'); this.list = el('div', { className: 'shelf' });
    this.find.oninput = () => this.filter(); this.find.onkeydown = (e) => { e.stopPropagation(); if (e.key === 'Escape') { this.find.value = ''; this.filter(); this.bench.top.focus(); } if (e.key === 'Enter' || e.key === 'ArrowDown') { e.preventDefault(); const T = this.tiles.filter((t) => !t.hidden).sort((a, b) => b.rank - a.rank)[0]; T?.[e.key === 'Enter' ? 'add' : 'focus'](); } };
    root.append(el('div', { className: 'search' }, sign('search', 16), this.find), this.list);
  }
  build() {
    const lib = this.doc.lib, tiles = (this.tiles = []); this.list.replaceChildren(); const group = (id, title, items) => {
      if (!items.length) return; const box = el('div', { className: 'tiles' }, items), d = el('details', { open: recall(`cat.${id}`, true) }, el('summary', { textContent: title }), box); d.dataset.id = id; d.addEventListener('toggle', () => { if (!this.find.value) keep(`cat.${id}`, d.open); }); this.list.append(d); };
    const tile = (type, what, more) => { const b = el('button', { type: 'button', className: 'tile' }, icon(document.createElement('canvas'), type, 74, 46), el('span', { textContent: what.title })); b.words = [what.title, more.keywords || '', more.summary || ''].map((s) => s.toLowerCase()); tip(b, what.title, more.summary, '').tipSide = 'right'; b.add = () => this.bench.insertAt(what); b.ondblclick = b.add; b.onkeydown = (e) => { const L = tiles.filter((t) => t.offsetParent), i = L.indexOf(b), d = { ArrowRight: 1, ArrowLeft: -1, ArrowDown: 2, ArrowUp: -2 }[e.key]; if (d) { e.preventDefault(); e.stopPropagation(); (L[i + d] || (d < 0 ? this.find : b)).focus(); } if (e.key === 'Enter') { e.preventDefault(); b.add(); } }; this.drag(b, what); if (more.menu) b.oncontextmenu = more.menu; tiles.push(b); return b; };
    for (const c of lib.categories) group(c.id, c.title, [...(c.id === 'pipes' ? [tile(lib.pipe, PIPE, lib.pipe)] : []), ...c.types.map((k) => { const t = lib.types[k]; return tile(t, { type: k, title: t.title }, t); }), ...(lib.assemblies || []).filter((a) => a.category === c.id).map((a) => tile(this.face(a.model), { title: a.title, piece: a.model }, a))]);
    const rest = (lib.assemblies || []).filter((a) => !lib.categories.some((c) => c.id === a.category)); group('ready', 'Ready-made groups', rest.map((a) => tile(this.face(a.model), { title: a.title, piece: a.model }, a)));
    group('own', 'My own parts', own().map((a, i) => tile(this.face(a.model), { title: a.title, piece: a.model }, { summary: `${a.summary || 'Saved by you.'} Right-click to delete it.`, menu: (e) => { e.preventDefault(); if (confirm(`Delete “${a.title}” from your own parts?`)) { const L = own(); L.splice(i, 1); store(L); this.build(); } } }))); this.filter();
  }
  face(m) { const P = Object.values(m.parts || {}); return this.doc.lib.types[P[0]?.type] || this.doc.lib.pipe; }
  save(title, summary) { const piece = this.bench.doc.extract(new Set(this.bench.picked())); if (!Object.keys(piece.parts).length) return; delete piece.outer; const V = this.doc.model.variables, used = JSON.stringify(piece); piece.variables = Object.fromEntries(Object.entries(V).filter(([k]) => new RegExp(`=[^"]*\\b${k}\\b`).test(used))); store([...own().filter((a) => a.title !== title), { title, summary, model: piece }]); this.build(); keep('cat.own', true); this.list.querySelector('details[data-id="own"]')?.scrollIntoView({ block: 'nearest' }); }
  filter() {
    const w = this.find.value.toLowerCase().split(/\s+/).filter(Boolean); let n = 0; // names count more than descriptions: “spark” is the plug, not every part that needs one
    const rank = (t) => { const [a, b, c] = t.words; return !w.length || w.every((x) => a.includes(x)) ? 3 : w.every((x) => `${a} ${b}`.includes(x)) ? 2 : w.every((x) => `${a} ${b} ${c}`.includes(x)) ? 1 : 0; }, R = (this.tiles || []).map(rank), floor = R.some((r) => r > 1) ? 2 : 1; (this.tiles || []).forEach((t, i) => { t.rank = R[i]; t.hidden = R[i] < floor; n += !t.hidden; });
    for (const d of this.list.querySelectorAll('details')) { const any = [...d.querySelectorAll('.tile')].some((t) => !t.hidden); d.hidden = !any; d.open = w.length ? any : recall(`cat.${d.dataset.id}`, true); } this.none ||= this.list.parentElement.appendChild(el('p', { className: 'quiet none' })); this.none.hidden = n > 0; say(this.none, n ? '' : `Nothing here is called “${this.find.value}”. Try another word, for example “turbo”, “silencer” or “reed”.`);
  }
  drag(b, what) { // follows the pointer from the shelf onto the board
    b.onpointerdown = (e) => {
      if (e.button) return; const x = e.clientX, y = e.clientY; let ghost = null, on = false; b.setPointerCapture(e.pointerId); const bench = this.bench;
      const over = (q) => { const r = bench.top.getBoundingClientRect(); return !bench.off && q.clientX > r.left && q.clientX < r.right && q.clientY > r.top && q.clientY < r.bottom; };
      const esc = (q) => { if (q.key === 'Escape') { q.preventDefault(); q.stopPropagation(); end(null); } }, end = (q) => { document.removeEventListener('keydown', esc, true); b.onpointermove = b.onpointerup = b.onpointercancel = null; ghost?.remove(); if (on) { if (q) bench.up(q); else bench.escape(); bench.pointers.clear(); } if (ghost && on && q) bench.top.focus({ preventScroll: true }); };
      b.onpointermove = (q) => {
        if (!ghost) { if (Math.hypot(q.clientX - x, q.clientY - y) < 6) return; ghost = document.body.appendChild(el('div', { className: 'ghost' }, icon(document.createElement('canvas'), what.type ? this.doc.lib.types[what.type] : this.face(what.piece), 84, 56))); document.addEventListener('keydown', esc, true); }
        const o = over(q); if (o && !on) { on = true; bench.insertStart(what, q); } else if (!o && on) { on = false; bench.escape(); } ghost.hidden = on; ghost.style.transform = `translate(${q.clientX - 42}px, ${q.clientY - 28}px)`; if (on) bench.move(q);
      }; b.onpointerup = end; b.onpointercancel = () => end(null);
    };
  }
}

export class Tree { // everything in the model, for finding and selecting
  constructor(root, doc, bench) { Object.assign(this, { root, doc, bench }); this.find = el('input', { type: 'search', placeholder: 'Find in the model', spellcheck: false }); this.find.setAttribute('aria-label', 'Find in the model'); this.find.oninput = () => this.show(); this.find.onkeydown = (e) => { e.stopPropagation(); if (e.key === 'Enter') { e.preventDefault(); this.list.querySelector('.leaf')?.click(); } }; this.list = el('div', { className: 'tree', role: 'tree' }); root.append(el('div', { className: 'search' }, sign('search', 16), this.find), this.list); }
  update() { clearTimeout(this.timer); this.timer = setTimeout(() => this.show(), 60); }
  show() {
    if (this.root.hidden) { this.stale = true; return; } this.stale = false; const d = this.doc, m = d.model, w = this.find.value.toLowerCase(), rows = [], done = new Set(); this.rows = new Map();
    const row = (id, deep, kind) => { const text = `${d.name(id)} ${id} ${kind}`.toLowerCase(); if (w && !text.includes(w)) return null; const b = el('button', { type: 'button', className: 'leaf', role: 'treeitem' }, el('b', { textContent: d.name(id) }), el('span', { textContent: kind })); b.style.paddingLeft = `${12 + deep * 16}px`; b.onclick = (e) => { this.bench.select([id], e.ctrlKey || e.shiftKey || e.metaKey); this.bench.show(id); }; b.ondblclick = () => this.bench.on.open(id); this.rows.set(id, b); return b; };
    const add = (id, deep) => { if (done.has(id)) return; done.add(id); const r = row(id, deep, d.type(id).title); if (r) rows.push(r); for (const s of d.seats()) if (s.host.part === id && m.parts[s.child]) add(s.child, deep + 1); };
    for (const c of d.lib.categories) { const ids = Object.keys(m.parts).filter((i) => c.types.includes(m.parts[i].type) && !(d.hostOf(i)?.host.part)); const at = rows.length; for (const i of ids) add(i, 0); if (rows.length > at) rows.splice(at, 0, el('h4', { textContent: c.title })); }
    const at = rows.length; for (const id of Object.keys(m.pipes)) { const q = m.pipes[id], e = (r) => nameIn(r) || 'open air', r = row(id, 0, `${e(q.from)} to ${e(q.to)}`); if (r) rows.push(r); } if (rows.length > at) rows.splice(at, 0, el('h4', { textContent: 'Pipes' }));
    this.list.replaceChildren(...(rows.length ? rows : [el('p', { className: 'quiet none', textContent: w ? 'Nothing in the model has this name.' : 'The model is empty. Drag parts from the Parts tab onto the board.' })])); this.mark();
  }
  mark() { for (const [id, b] of this.rows || []) b.setAttribute('aria-selected', String(this.bench.sel.has(id))); if (this.bench.sel.size === 1) this.rows?.get([...this.bench.sel][0])?.scrollIntoView({ block: 'nearest' }); }
}
