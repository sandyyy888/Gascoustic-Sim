// The document: parts, pipes and links, with undo. Every change goes through edit().
import { box, corners, direction, nearestOnStrip, onStrip, pointAt, sizeOf, smooth, toWorld } from './route.js';
import { evaluate, parse, valueOf, variableValues } from './units.js';

export const blank = () => ({ name: 'Untitled', description: '', fuel: 'gasoline', variables: {}, parts: {}, pipes: {}, links: [], probes: [], comments: [] });
const SHORT = { cylinder: 'cyl', opposed_cylinder: 'cyl', spark_plug: 'plug', injector: 'inj', crankshaft: 'crank', camshaft: 'cam', junction: 'joint', collector: 'collector', volume: 'volume', catalyst: 'cat', filter_dpf: 'dpf', absorber: 'muffler', chamber_muffler: 'muffler', box_muffler: 'muffler', compressor: 'comp', turbine: 'turb', open_air: 'air', microphone: 'mic', carburettor: 'carb', relief_valve: 'relief', reed_valve: 'reed', rotary_valve: 'disc', piston_port: 'port', air_filter: 'filter', quarter_wave: 'branch', mouth_hole: 'mouth', reed_mouth: 'reed', tone_hole: 'hole', generator: 'signal' };
const DRAWING = new Set(['at', 'turn', 'flip', 'size', 'label', 'via', 'locked']); // settings without a meaning for the physics
const PLACE = /^([^.@:\s]+)@(.+)$/, PORT = /^([^.@:\s]+)(?:\.([^.@:\s]+))?(?::([-\d.eE]+))?$/;

export function parseRef(r) {
  if (Array.isArray(r)) return { free: true, x: +r[0], y: +r[1] };
  let m = PLACE.exec(r || ''); if (m) return { pipe: m[1], place: m[2].trim() };
  m = PORT.exec(r || ''); return m ? { part: m[1], port: m[2] || null, t: m[3] == null ? null : +m[3] } : { broken: true };
}
export const makeRef = (part, port, t) => `${part}${port ? `.${port}` : ''}${t == null ? '' : `:${+t.toFixed(4)}`}`;
const nameIn = (r) => (typeof r === 'string' ? r.split(/[.@:]/)[0] : null);
const swapName = (r, a, b) => (typeof r === 'string' && nameIn(r) === a ? b + r.slice(a.length) : r);

export class Doc {
  constructor() { Object.assign(this, { lib: null, model: blank(), undoStack: [], redoStack: [], version: 0, saved: null, source: null, handlers: {}, cache: new Map() }); this.clean = JSON.stringify(this.model); }
  on(type, fn) { (this.handlers[type] ||= []).push(fn); }
  emit(type, d) { for (const f of this.handlers[type] || []) f(d); }

  // --- whole model ------------------------------------------------------------------------------------
  load(model, info = {}) {
    const same = JSON.stringify(this.tidy(model)) === JSON.stringify(this.model); // the answer to a save, not a new model
    this.source = info.source ?? this.source; if ('saved' in info) this.saved = info.saved;
    if (same) { if (info.saved) this.clean = JSON.stringify(this.model); this.emit('state'); return false; }
    if (info.edit) { this.edit(info.edit, (m) => { for (const k of Object.keys(m)) delete m[k]; Object.assign(m, this.tidy(model)); }, { silent: true }); return true; }
    this.model = this.tidy(model); this.undoStack = []; this.redoStack = []; this.clean = JSON.stringify(this.model); this.touch(); this.emit('load'); this.emit('change', { why: 'open', remote: true }); return true;
  }
  tidy(m) { const b = blank(), out = { ...b, ...structuredClone(m) }; for (const k of ['parts', 'pipes', 'variables']) out[k] ||= {}; for (const k of ['links', 'probes', 'comments']) out[k] ||= []; for (const p of Object.values(out.parts)) p.at = [+(p.at?.[0] ?? 0), +(p.at?.[1] ?? 0)]; return out; }
  get modified() { return JSON.stringify(this.model) !== this.clean; }
  markSaved(name) { this.saved = name; this.clean = JSON.stringify(this.model); this.emit('state'); }
  touch() { this.version++; this.cache.clear(); }

  // One step for "Undo". `key` joins quick repetitions (typing, arrow keys) into one step.
  edit(why, fn, opt = {}) {
    const before = JSON.stringify(this.model), now = performance.now();
    let r; try { r = fn(this.model); } catch (e) { this.model = JSON.parse(before); this.touch(); throw e; }
    if (r === false) { this.model = JSON.parse(before); this.touch(); return false; }
    this.touch(); this.settle(); const after = JSON.stringify(this.model); if (after === before) return r;
    const last = this.undoStack.at(-1); if (!(opt.key && last?.key === opt.key && now - last.t < 900 && !this.redoStack.length)) this.undoStack.push({ why, before, key: opt.key, t: now }); else last.t = now;
    this.redoStack.length = 0; this.emit('change', { why, drawing: opt.drawing ?? this.onlyDrawing(before), ...opt }); return r ?? true;
  }
  // While something is dragged the model follows without a step; commit() turns the whole movement into one.
  begin() { this.held = JSON.stringify(this.model); }
  commit(why, opt = {}) {
    const before = this.held; this.held = null; this.touch(); this.settle(); if (!before || before === JSON.stringify(this.model)) return false;
    this.undoStack.push({ why, before, t: 0 }); this.redoStack.length = 0; this.emit('change', { why, drawing: opt.drawing ?? this.onlyDrawing(before), ...opt }); return true;
  }
  cancel() { if (this.held) { this.model = JSON.parse(this.held); this.held = null; this.touch(); } }
  undo() { this.travel(this.undoStack, this.redoStack, 'Undo'); }
  redo() { this.travel(this.redoStack, this.undoStack, 'Redo'); }
  travel(from, to, word) {
    const s = from.pop(); if (!s) return; const now = JSON.stringify(this.model); to.push({ why: s.why, before: now, t: 0 });
    this.model = JSON.parse(s.before); this.touch(); this.emit('change', { why: `${word}: ${s.why}`, drawing: this.onlyDrawing(now), travel: true });
  }
  onlyDrawing(before) { return this.physics(JSON.parse(before)) === this.physics(this.model); }
  physics(m) { // the description without everything that only concerns the drawing
    const cut = (o) => Object.fromEntries(Object.entries(o).filter(([k]) => !DRAWING.has(k))), end = (r) => (Array.isArray(r) ? 'open' : String(r).replace(/^([^@]+\.[^:]+):.*$/, '$1')), angles = {};
    for (const [id, p] of Object.entries(m.parts)) if (p.type === 'junction' && (p.angles || 'drawn') === 'drawn') angles[id] = p.at; // these do have one
    return JSON.stringify([m.fuel, m.gas, m.octane, m.ambient, m.variables, m.run, m.microphones, Object.entries(m.parts).map(([k, p]) => [k, cut(p)]), Object.entries(m.pipes).map(([k, p]) => [k, { ...cut(p), from: end(p.from), to: end(p.to) }]), m.links.map((l) => l.map(end)), Object.keys(angles).length ? [angles, Object.values(m.pipes).filter((p) => [p.from, p.to].some((r) => angles[nameIn(r)])).map((p) => [p.via, p.from, p.to])] : 0]);
  }

  // --- looking things up ----------------------------------------------------------------------------------
  get vars() { return this.memo('vars', () => variableValues(this.model.variables)); }
  memo(k, fn) { let v = this.cache.get(k); if (v === undefined) { v = fn(); this.cache.set(k, v); } return v; }
  kind(id) { return this.model.parts[id] ? 'part' : this.model.pipes[id] ? 'pipe' : null; }
  item(id) { return this.model.parts[id] || this.model.pipes[id]; }
  type(id) { const p = this.model.parts[id]; return p ? this.lib.types[p.type] || UNKNOWN : this.model.pipes[id] ? this.lib.pipe : null; }
  port(id, name) { return this.type(id)?.ports.find((p) => p.id === name) || null; }
  param(id, key) { return this.type(id)?.params.find((p) => p.id === key); }
  value(id, key) { const q = this.param(id, key), it = this.item(id); return q ? valueOf(it?.[key], q.dim, this.vars, q.default ?? null) : it?.[key]; }
  name(id) { const it = this.item(id); return it?.label || id; }
  freeId(base, model = this.model, taken) { let k = 1; while (model.parts[`${base}${k}`] || model.pipes[`${base}${k}`] || taken?.has(`${base}${k}`)) k++; return `${base}${k}`; }
  baseName(type, p) { return type === 'valve' ? (p?.role === 'exhaust' ? 'ev' : p?.role === 'free' ? 'valve' : 'iv') : SHORT[type] || type; }
  pipesAt(id) { return Object.entries(this.model.pipes).filter(([, q]) => nameIn(q.from) === id || nameIn(q.to) === id).map(([k]) => k); }
  linksAt(id) { return this.model.links.map((l, i) => [l, i]).filter(([l]) => l.some((r) => nameIn(r) === id)).map(([, i]) => i); }
  taken(id, port) { // connections that use this port
    const hit = (r) => { const q = parseRef(r); return q.part === id && q.port === port; };
    return [...Object.entries(this.model.pipes).flatMap(([k, q]) => [hit(q.from) && { pipe: k, end: 'from' }, hit(q.to) && { pipe: k, end: 'to' }]), ...this.model.links.map((l, i) => l.some(hit) && { link: i })].filter(Boolean);
  }

  // --- geometry ---------------------------------------------------------------------------------------------
  // place of a reference on the drawing: {x, y, dx, dy}; `toward` helps ports that are a line without a position
  where(ref, toward) {
    const r = typeof ref === 'object' && !Array.isArray(ref) ? ref : parseRef(ref);
    if (r.free) return { x: r.x, y: r.y, dx: 0, dy: 0, free: true };
    if (r.pipe) { const q = this.model.pipes[r.pipe]; if (!q) return null; const g = this.route(r.pipe), s = this.share(r.pipe, r.place) * g.length, p = pointAt(g, s); return { x: p.x, y: p.y, dx: p.ty, dy: -p.tx, tx: p.tx, ty: p.ty, pipe: r.pipe }; }
    const p = this.model.parts[r.part]; if (!p) return null; const type = this.type(r.part), port = r.port ? type.ports.find((q) => q.id === r.port) : null;
    if (!port) { const [w, h] = sizeOf(type, p); return { x: p.at[0], y: p.at[1] - h / 2, dx: 0, dy: -1, part: r.part, body: true, w }; }
    let l = [...port.at, ...port.dir];
    if (port.strip) { const t = r.t ?? (toward ? nearestOnStrip(type, p, port, toward.x, toward.y) : port.strip === 'edge' ? 0.25 : 0.5); l = onStrip(type, p, port, t); }
    const [x, y] = toWorld(p, l[0], l[1]), [dx, dy] = direction(p, [l[2], l[3]]); return { x, y, dx, dy, part: r.part, port };
  }
  share(pipe, place) { // "0.35" or "120 mm" -> 0..1
    const v = String(place).trim(); if (/^[\d.eE+-]+$/.test(v)) return Math.max(0, Math.min(1, +v));
    const L = this.lengthOf(pipe); try { return Math.max(0, Math.min(1, parse(v, 'length').si / L)); } catch { return 0.5; }
  }
  lengthOf(pipe) { const q = this.model.pipes[pipe], prof = q?.profile; if (Array.isArray(prof) && prof.length > 1) { const x = +prof.at(-1)[0] ?? +prof.at(-1).x; if (x > 0) return x / 1000; } return this.value(pipe, 'length') || 0.5; }
  route(id) {
    return this.memo(`r|${id}`, () => {
      const q = this.model.pipes[id], via = q.via || []; let a = this.where(q.from, this.rough(q.to)), b = this.where(q.to, this.rough(q.from));
      a ||= { x: b?.x - 60 || 0, y: b?.y || 0, dx: 0, dy: 0 }; b ||= { x: a.x + 60, y: a.y, dx: 0, dy: 0 };
      if (via.length) { const f = this.where(q.from, { x: via[0][0], y: via[0][1] }), t = this.where(q.to, { x: via.at(-1)[0], y: via.at(-1)[1] }); a = f || a; b = t || b; }
      return smooth(corners(a, b, via, { shift: via.length ? 0 : this.shift(id, a, b), from: this.busy(id, q.from), to: this.busy(id, q.to) }));
    });
  }
  busy(id, ref) { // at a junction: the directions other pipes already leave in, so that pipes do not lie on each other
    const r = parseRef(ref), p = r.part && this.model.parts[r.part]; if (p?.type !== 'junction') return null; const out = [];
    for (const [k, q] of Object.entries(this.model.pipes)) { if (k === id) break; const e = nameIn(q.from) === r.part ? 'to' : nameIn(q.to) === r.part ? 'from' : null; if (!e) continue; const v = q.via?.length ? (e === 'to' ? q.via[0] : q.via.at(-1)) : null, w = v ? { x: v[0], y: v[1] } : this.rough(q[e]); if (!w) continue; const dx = w.x - p.at[0], dy = w.y - p.at[1]; out.push(Math.abs(dx) >= Math.abs(dy) ? [Math.sign(dx), 0] : [0, Math.sign(dy)]); } return out;
  }
  rough(ref) { const r = parseRef(ref); if (r.free) return { x: r.x, y: r.y }; const p = this.model.parts[r.part]; return p ? { x: p.at[0], y: p.at[1] } : null; }
  shift(id, a, b) { // pipes that run side by side into the same part do not lie on top of each other
    const q = this.model.pipes[id], fan = (ref, near, far) => {
      const r = parseRef(ref), port = r.part && this.port(r.part, r.port); if (!port?.strip || port.strip === 'edge') return null;
      const all = Object.entries(this.model.pipes).filter(([, p]) => !p.via?.length && [p.from, p.to].some((e) => { const s = parseRef(e); return s.part === r.part && s.port === r.port; })).map(([k, p]) => { const other = parseRef(p.from).part === r.part && parseRef(p.from).port === r.port ? p.to : p.from, o = this.where(other, this.rough(ref)); return [k, o ? (near.dx ? o.y - near.y : o.x - near.x) : 0]; });
      const side = all.filter(([, d]) => Math.sign(d) === Math.sign(all.find(([k]) => k === id)?.[1] ?? 0)).sort((m, n) => Math.abs(m[1]) - Math.abs(n[1])), i = side.findIndex(([k]) => k === id); if (i < 0 || side.length < 2) return 0;
      const span = near.dx ? near.x - far.x : near.y - far.y, step = Math.min(26, Math.abs(span) / (side.length + 2)); return Math.sign(span) * step * (i - (side.length - 1) / 2);
    };
    return fan(q.to, b, a) ?? fan(q.from, a, b) ?? 0;
  }
  bounds(ids) {
    let r = [Infinity, Infinity, -Infinity, -Infinity]; const add = (a) => { r = [Math.min(r[0], a[0]), Math.min(r[1], a[1]), Math.max(r[2], a[2]), Math.max(r[3], a[3])]; };
    for (const [k, p] of Object.entries(this.model.parts)) if (!ids || ids.has(k)) add(box(this.type(k), p));
    for (const k of Object.keys(this.model.pipes)) if (!ids || ids.has(k)) { const g = this.route(k); for (let i = 0; i < g.x.length; i++) add([g.x[i], g.y[i], g.x[i], g.y[i]]); }
    if (!ids) for (const c of this.model.comments) add([c.at[0], c.at[1], c.at[0] + 160, c.at[1] + 40]);
    return isFinite(r[0]) ? r : null;
  }

  // --- parts that sit on each other -----------------------------------------------------------------------------
  // For a direct gas or mount link: which side sits on the other? {child, port, host} or null for shafts and wires.
  seat(link) {
    const [a, b] = link.map(parseRef), kind = (r) => (r.pipe ? 'pipe' : r.part && !r.port ? 'body' : this.port(r.part, r.port)?.kind), ka = kind(a), kb = kind(b);
    if (!ka || !kb || ka === 'shaft' || ka === 'signal' || kb === 'shaft' || kb === 'signal') return null;
    const line = (r, k) => k === 'pipe' || k === 'body' || !!this.port(r.part, r.port)?.strip, area = (r) => { const p = this.model.parts[r.part]; if (!p) return 0; const [w, h] = sizeOf(this.type(r.part), p); return w * h; };
    if (ka === 'mount' && kb !== 'mount') return { child: a.part, port: a.port, host: b, ref: link[1] }; if (kb === 'mount' && ka !== 'mount') return { child: b.part, port: b.port, host: a, ref: link[0] };
    if (line(b, kb) && !line(a, ka)) return { child: a.part, port: a.port, host: b, ref: link[1] }; if (line(a, ka) && !line(b, kb)) return { child: b.part, port: b.port, host: a, ref: link[0] };
    return area(a) <= area(b) ? { child: a.part, port: a.port, host: b, ref: link[1] } : { child: b.part, port: b.port, host: a, ref: link[0] };
  }
  seats() { return this.memo('seats', () => this.model.links.map((l, i) => { const s = this.seat(l); return s && { ...s, link: i }; }).filter(Boolean)); }
  hostOf(id) { return this.seats().find((s) => s.child === id) || null; }
  ridingOn(id, out = new Set()) { for (const s of this.seats()) if ((s.host.part === id || s.host.pipe === id) && !out.has(s.child)) { out.add(s.child); this.ridingOn(s.child, out); for (const k of this.pipesAt(s.child)) if (this.seats().some((t) => t.host.pipe === k)) { /* parts on pipes follow in settle() */ } } return out; }
  settle() { // docked parts follow their host
    const done = new Set();
    for (let pass = 0; pass < 4; pass++) {
      let moved = false;
      for (const s of this.seats()) {
        const p = this.model.parts[s.child], h = this.where(s.host), port = p && this.port(s.child, s.port); if (!p || !h || !port) continue;
        if (done.has(`${s.child}|${s.link}`) && pass === 0) continue; const first = this.seats().find((t) => t.child === s.child); if (first !== s) continue; // one seat decides
        if (s.host.pipe && !done.has(s.child)) { const side = Math.sign((p.at[0] - h.x) * h.dx + (p.at[1] - h.y) * h.dy) || 1; h.dx *= side; h.dy *= side; }
        const turn = this.facing(p, port, -h.dx, -h.dy); if (turn != null && (p.turn || 0) !== turn) { if (turn) p.turn = turn; else delete p.turn; }
        const [ox, oy] = toWorld({ ...p, at: [0, 0] }, port.at[0], port.at[1]), x = +(h.x - ox).toFixed(2), y = +(h.y - oy).toFixed(2);
        if (Math.abs(x - p.at[0]) > 0.01 || Math.abs(y - p.at[1]) > 0.01) { p.at = [x, y]; moved = true; } done.add(s.child);
      }
      if (!moved) break; const keep = this.cache.get('vars'); this.cache.clear(); if (keep) this.cache.set('vars', keep);
    }
  }
  facing(p, port, dx, dy) { // the turn that makes a port look into (dx, dy), or null if it need not look anywhere
    if (!(port.dir[0] || port.dir[1]) || !(Math.round(dx) || Math.round(dy))) return null;
    for (const t of [p.turn || 0, 0, 90, 180, 270]) { const [x, y] = direction({ ...p, turn: t }, port.dir); if (x * dx + y * dy > 0.7) return t; } return null;
  }

  // --- changing things (called inside edit) ------------------------------------------------------------------------
  add(type, at, more = {}) { const id = more.id || this.freeId(this.baseName(type, more)), p = { type, at: [...at], ...more }; delete p.id; this.model.parts[id] = p; return id; }
  remove(ids) {
    const m = this.model, gone = new Set(ids); for (const id of ids) if (m.parts[id]) for (const c of this.ridingOn(id)) if (['mount'].includes(this.port(c, this.hostOf(c)?.port)?.kind) || this.type(c)?.category === 'valves') gone.add(c);
    const at = new Map(); for (const [k, q] of Object.entries(m.pipes)) for (const e of ['from', 'to']) if (gone.has(nameIn(q[e]))) { const w = this.where(q[e], this.rough(q[e === 'from' ? 'to' : 'from'])); at.set(`${k}|${e}`, w ? [Math.round(w.x), Math.round(w.y)] : [0, 0]); }
    for (const [k, xy] of at) { const [id, e] = k.split('|'); m.pipes[id][e] = xy; }
    for (const [k, q] of Object.entries(m.pipes)) if (gone.has(k) || (Array.isArray(q.from) && Array.isArray(q.to) && (at.has(`${k}|from`) || at.has(`${k}|to`)))) { gone.add(k); delete m.pipes[k]; }
    for (const s of this.seats()) if (s.host.pipe && gone.has(s.host.pipe)) gone.add(s.child);
    for (const id of gone) delete m.parts[id];
    m.links = m.links.filter((l) => !l.some((r) => gone.has(nameIn(r)))); m.probes = m.probes.filter((p) => !gone.has(p.pipe) && !gone.has(p.part)); return gone;
  }
  others(id) { // kinds of parts that could take this place without losing a connection
    const p = this.model.parts[id], used = new Set([...this.pipesAt(id).flatMap((k) => [this.model.pipes[k].from, this.model.pipes[k].to]), ...this.linksAt(id).flatMap((i) => this.model.links[i])].map(parseRef).filter((r) => r.part === id && r.port).map((r) => r.port)), t = this.type(id); if (!used.size && t.ports.length) for (const q of t.ports) if (q.kind === 'gas') used.add(q.id);
    return Object.values(this.lib.types).filter((o) => o.id !== p.type && used.size && [...used].every((u) => { const a = t.ports.find((q) => q.id === u), b = o.ports.find((q) => q.id === u); return a && b && a.kind === b.kind && a.io === b.io && !!a.strip === !!b.strip; }) && (o.category === t.category || used.size > 1));
  }
  replace(id, type) { const p = this.model.parts[id], keep = new Set(this.lib.types[type].params.map((q) => q.id)); for (const k of Object.keys(p)) if (!DRAWING.has(k) && k !== 'type' && (!keep.has(k) || this.param(id, k)?.dim !== this.lib.types[type].params.find((q) => q.id === k)?.dim)) delete p[k]; p.type = type; if (!this.lib.types[type].resizable) delete p.size; }
  rename(a, b) {
    const m = this.model, re = (o) => Object.fromEntries(Object.entries(o).map(([k, v]) => [k === a ? b : k, v]));
    if (m.parts[a]) m.parts = re(m.parts); if (m.pipes[a]) m.pipes = re(m.pipes);
    for (const q of Object.values(m.pipes)) { q.from = swapName(q.from, a, b); q.to = swapName(q.to, a, b); }
    m.links = m.links.map((l) => l.map((r) => swapName(r, a, b))); for (const p of m.probes) { if (p.pipe === a) p.pipe = b; if (p.part === a) p.part = b; } for (const p of Object.values(m.parts)) if (p.near === a) p.near = b;
  }
  // A selection as a small model of its own; docked parts and everything between the parts come along.
  extract(ids) {
    const m = this.model, all = new Set([...ids].filter((i) => m.parts[i])); for (const id of [...all]) for (const c of this.ridingOn(id)) all.add(c);
    const pipes = {}; for (const [k, q] of Object.entries(m.pipes)) { const ends = [q.from, q.to].map(nameIn); if (ends.every((e) => !e || all.has(e)) && (ends.some(Boolean) || ids.has(k))) pipes[k] = q; }
    for (const s of this.seats()) if (s.host.pipe && pipes[s.host.pipe]) all.add(s.child);
    const names = new Set([...all, ...Object.keys(pipes)]), outer = m.links.filter((l) => { const n = l.map(nameIn); return names.has(n[0]) !== names.has(n[1]) && this.portKind(l[0]) === 'shaft'; });
    return structuredClone({ parts: Object.fromEntries([...all].map((i) => [i, m.parts[i]])), pipes, links: m.links.filter((l) => l.every((r) => names.has(nameIn(r)))), outer });
  }
  portKind(ref) { const r = parseRef(ref); return r.pipe ? 'pipe' : this.port(r.part, r.port)?.kind; }
  insert(piece, dx, dy) { // with new names; returns them
    const m = this.model, map = new Map(), taken = new Set(), fresh = (k) => { const base = k.replace(/\d+$/, '') || k, id = this.freeId(base, m, taken); taken.add(id); map.set(k, id); return id; }, ref = (r) => (Array.isArray(r) ? [r[0] + dx, r[1] + dy] : map.has(nameIn(r)) ? map.get(nameIn(r)) + r.slice(nameIn(r).length) : null);
    for (const k of [...Object.keys(piece.parts || {}), ...Object.keys(piece.pipes || {})]) fresh(k);
    for (const [k, p] of Object.entries(piece.parts || {})) m.parts[map.get(k)] = { ...structuredClone(p), at: [p.at[0] + dx, p.at[1] + dy] };
    for (const [k, q] of Object.entries(piece.pipes || {})) { const c = structuredClone(q); c.from = ref(q.from) ?? [0, 0]; c.to = ref(q.to) ?? [0, 0]; if (c.via) c.via = c.via.map(([x, y]) => [x + dx, y + dy]); m.pipes[map.get(k)] = c; }
    for (const l of piece.links || []) { const n = l.map(ref); if (n.every(Boolean)) m.links.push(n); }
    for (const l of piece.outer || []) { const n = l.map((r) => ref(r) || r); if (n.every((r) => m.parts[nameIn(r)])) m.links.push(n); } // a copied cylinder stays on its crankshaft
    for (const [k, v] of Object.entries(piece.variables || {})) m.variables[k] ??= v;
    return new Set(map.values());
  }
}
const UNKNOWN = { id: 'unknown', title: 'Unknown part', category: 'pipes', summary: 'This program does not know this part.', size: [70, 50], ports: [], params: [], signals: [] };

// --- which ports may be joined? -------------------------------------------------------------------------------------
const KIND = { gas: 'a gas port', shaft: 'a shaft', signal: 'a signal', mount: 'a mounting point' };
export function judge(doc, a, b) { // a, b: {part, port, t} | {pipe, place}; -> {ok, how, why}
  const no = (why) => ({ ok: false, why }), A = a.pipe ? null : doc.port(a.part, a.port), B = b.pipe ? null : b.port ? doc.port(b.part, b.port) : null;
  if (a.part && a.part === b.part && a.port === b.port) return no('That is the same port.');
  if (A?.kind === 'mount' && b.pipe) return { ok: true, how: 'mount' };
  if (b.pipe) return A.kind === 'gas' ? { ok: true, how: 'tee' } : no(`${cap(KIND[A.kind])} cannot be joined to a pipe.`);
  if (A.kind === 'mount' && !B) return ['sensor', 'probe'].includes(doc.model.parts[a.part]?.type) ? { ok: true, how: 'mount' } : no('This part has no place to mount it.');
  if (!B) return no('There is nothing to connect here.');
  if (A.kind === 'mount' || B.kind === 'mount') {
    const [m, h] = A.kind === 'mount' && (B.kind !== 'mount' || !A.strip) ? [A, B] : [B, A];
    if (m.strip) return no('Only plugs, injectors and sensors fit here.'); return h.kind === 'mount' || h.kind === 'gas' ? { ok: true, how: 'mount' } : no(`${cap(KIND[m.kind])} needs a wall: a cylinder head, a pipe or a volume.`);
  }
  if (A.kind !== B.kind) return no(`${cap(KIND[A.kind])} cannot be joined to ${KIND[B.kind]}.`);
  if (A.kind === 'signal') { if (A.io === B.io) return no(A.io === 'in' ? 'Two inputs: a wire needs an output at one end.' : 'Two outputs: a wire needs an input at one end.'); const inp = A.io === 'in' ? a : b; if (!doc.port(inp.part, inp.port).many && doc.taken(inp.part, inp.port).some((u) => !(a.moving?.link != null && u.link === a.moving.link))) return no('This input already has a wire.'); return { ok: true, how: 'wire' }; }
  const own = (u) => a.moving && ((a.moving.pipe && u.pipe === a.moving.pipe) || (a.moving.link != null && u.link === a.moving.link)); // the connection that is being moved
  for (const [r, P] of [[a, A], [b, B]]) if (!P.many && doc.taken(r.part, r.port).some((u) => !own(u))) return no(A.kind === 'gas' ? 'This port already has a pipe. Drop on the pipe itself to branch it.' : 'This shaft end is already connected.');
  return { ok: true, how: A.kind === 'shaft' ? 'shaft' : 'pipe' };
}
const cap = (s) => s[0].toUpperCase() + s.slice(1);

// A sensible first diameter for a pipe at this port, in metres.
export function boreAt(doc, id, port) {
  const p = doc.model.parts[id]; if (!p) return null; const v = (k) => doc.value(id, k);
  switch (p.type) {
    case 'valve': return v('port_diameter') || Math.sqrt(v('count') || 1) * (v('diameter') || 0.033) * 0.86;
    case 'throttle': case 'flap': case 'relief_valve': case 'carburettor': case 'x_pipe': case 'quarter_wave': return port === 'sense' ? 0.006 : p.type === 'quarter_wave' ? null : v('diameter');
    case 'absorber': return v('core'); case 'chamber_muffler': return v('tube'); case 'compressor': return port === 'in' ? v('inducer') * 1.15 : v('wheel') * 0.8; case 'turbine': return port === 'in' ? 0.042 : v('wheel') * 1.15;
    case 'piston_port': case 'rotary_valve': case 'reed_valve': return p.type === 'piston_port' ? (v('width') || 0.045) * 0.8 : Math.sqrt((4 * (v('area') || 9e-4)) / Math.PI); case 'rotor': return Math.sqrt((4 * v(`${port}_area`)) / Math.PI);
    case 'orifice': return v('diameter') * 1.6; case 'mouth_hole': case 'reed_mouth': return 0.015; case 'lips': return 0.0117; case 'tone_hole': return null; default: return null;
  }
}
export function firstPipe(doc, a, b, drawn) { // settings of a pipe that has just been drawn
  const near = (id) => { for (const k of doc.pipesAt(id)) { const d = doc.value(k, 'diameter'); if (d) return d; } return null; }, ends = [a, b].filter((e) => e?.part);
  const d = ends.map((e) => boreAt(doc, e.part, e.port)).find(Boolean) ?? ends.map((e) => near(e.part)).find(Boolean) ?? 0.05;
  const valve = ends.map((e) => doc.model.parts[e.part]).find((p) => p?.type === 'valve'), L = valve ? (valve.role === 'exhaust' ? 0.38 : 0.3) : Math.max(0.03, Math.min(3, Math.round(drawn * 0.2) / 100));
  return { length: `${Math.round(L * 1000)} mm`, diameter: `${+(d * 1000).toFixed(d < 0.02 ? 1 : 0)} mm` };
}
export { evaluate, nameIn };
