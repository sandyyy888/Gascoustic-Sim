// The professional tools: studies, optimiser, comparison, calibration, analysis, silencers, reports.
// The window shows them wherever it likes: TOOLS = [{id, title, group, summary, open(container, api)}].
//   api = {send(cmd, args), on(type, handler) -> off, model(), project(), selection()}
// open() returns a function that must be called when the tool is closed. The calculations run in
// gui/jobs_tools.py and answer with messages of type "tool".
import { Chart, GREY, INK, SERIES, bars, decode, el, save, show, table } from './tools-charts.js';

// --- talking to the calculation -----------------------------------------------------------------------------
class Task { // one calculation of one tool, with its progress
  constructor(api) { this.api = api; this.offs = []; }
  run(tool, args = {}, watch = () => {}) {
    this.stop(); this.tool = tool; let id = null;
    return new Promise((ok, no) => {
      const done = (f, v) => { this.stop(); f(v); };
      this.offs = [this.api.on('tool', (m) => {
        if (m.tool !== tool) return; id ??= m.state === 'running' ? m.run : null; if (m.run !== id) return;
        if (m.state === 'running') watch(m); else if (m.state === 'done') done(ok, m.result); else done(no, new Error(m.state === 'cancelled' ? 'Stopped.' : m.text || 'This did not work.'));
      }), this.api.on('error', (m) => { if (id == null) done(no, new Error(m.text)); })];
      this.api.send('tool', { tool, args });
    });
  }
  stop() { this.offs.forEach((f) => f()); this.offs = []; }
  cancel() { if (this.offs.length) this.api.send('tool', { tool: 'cancel', args: {} }); }
}

// --- pieces of a form ------------------------------------------------------------------------------------------
let serial = 0;
const label = (text, input, hint) => el('label', { className: 't-field' }, el('span', { textContent: text }), input, hint ? el('small', { textContent: hint }) : null);
const input = (value, props = {}) => el('input', { type: 'text', value: value ?? '', spellcheck: false, autocomplete: 'off', ...props });
const pick = (items, now) => { const s = el('select'); for (const [v, t] of items) s.append(new Option(t, v, false, v === now)); return s; };
const button = (text, onclick, cls = '') => el('button', { type: 'button', textContent: text, onclick, className: cls });
const nice = (v) => +v.toPrecision(3);

class View { // left the questions, right the answers
  constructor(container, api) {
    this.api = api; this.task = new Task(api); this.form = el('form', { className: 't-form', noValidate: true }); this.out = el('div', { className: 't-out' }); this.root = el('div', { className: 't-tool' }, this.form, this.out); container.replaceChildren(this.root);
    this.form.onsubmit = (e) => { e.preventDefault(); this.go?.(); };
    this.bar = el('progress', { max: 1, value: 0 }); this.text = el('span'); this.stopper = button('Stop', () => this.task.cancel()); this.state = el('div', { className: 't-state', hidden: true }, this.bar, this.text, this.stopper); this.note = el('p', { className: 't-note', hidden: true }); this.note.setAttribute('role', 'alert');
  }
  build(intro, ...parts) { this.form.replaceChildren(el('p', { textContent: intro }), ...parts); return this; }
  actions(text, go, ...more) { this.go = go; this.start = el('button', { textContent: text, className: 'primary' }); this.form.append(el('div', { className: 't-row' }, this.start, ...more), this.state, this.note); }
  show(...kids) { this.out.replaceChildren(...kids.filter((k) => k != null)); }
  say(text, bad = true) { this.note.textContent = text || ''; this.note.hidden = !text; this.note.classList.toggle('bad', bad); }
  async run(tool, args, partial) {
    this.say(''); this.state.hidden = false; this.start.disabled = true; this.bar.value = 0; this.text.textContent = 'Starting'; const t0 = performance.now();
    try { return await this.task.run(tool, args, (m) => { this.bar.value = m.progress ?? 0; const left = m.progress > 0.08 ? ((performance.now() - t0) / 1000) * (1 / m.progress - 1) : 0; this.text.textContent = `${m.text || 'Working'}${left > 4 ? `, about ${left > 90 ? `${Math.round(left / 60)} min` : `${Math.round(left)} s`} left` : ''}`; if (m.partial) partial?.(m.partial); }); }
    catch (e) { this.say(e.message, e.message !== 'Stopped.'); return null; } finally { this.state.hidden = true; this.start.disabled = false; }
  }
  close() { this.closed = true; this.task.cancel(); this.task.stop(); }
}

const contexts = new Map();
async function context(api) { // what can be chosen, asked once per version of the model
  const key = api.project?.()?.text || '', old = contexts.get(key); if (old) return old;
  const p = new Task(api).run('context'); contexts.clear(); contexts.set(key, p); try { return await p; } catch (e) { contexts.delete(key); throw e; }
}
function open(build) { // every tool: load what can be chosen, then show the form
  return (container, api) => {
    const v = new View(container, api); v.build('One moment');
    context(api).then((c) => { if (!v.closed) build(v, c, api); }, (e) => { v.build('This tool cannot start.'); v.form.append(v.note); v.say(e.message); });
    return () => { v.close(); v.end?.(); };
  };
}

function settingInput(c, value = '') { // any number of the description or live control, with suggestions
  const id = `t-list-${serial++}`, list = el('datalist', { id }), i = input(value, { placeholder: 'Type to search a setting' }); i.setAttribute('list', id); i.setAttribute('aria-label', 'Setting');
  for (const n of c.numbers) list.append(new Option(`now ${n.value}`, n.path)); for (const n of ['rpm', ...c.controls]) if (c.engine || n !== 'rpm') list.append(new Option('live control', n));
  return [i, list];
}
class Factors { // rows of "setting, from, to, step"
  constructor(c, first, { steps = true, add = 'Add a setting' } = {}) { this.c = c; this.steps = steps; this.rows = el('div', { className: 't-factors' }); this.root = el('div', {}, this.rows, button(add, () => this.add().querySelector('input').focus())); for (const f of first) this.add(...f); }
  add(name = '', from = '', to = '', step = '', unit = '') {
    const [i, list] = settingInput(this.c, name), a = input(from), b = input(to), s = input(step, { placeholder: 'step' }), u = el('span', { textContent: unit }), row = el('div', { className: this.steps ? 't-factor' : 't-factor no-step' }, i, list, a, b, this.steps ? s : null, u, button('\u00d7', () => row.remove(), 'x'));
    a.setAttribute('aria-label', 'From'); b.setAttribute('aria-label', 'To'); s.setAttribute('aria-label', 'Step'); a.placeholder = 'from'; b.placeholder = 'to'; row.lastChild.setAttribute('aria-label', 'Remove this setting'); row.read = () => [i.value.trim(), a.value.trim(), b.value.trim(), s.value.trim(), u.textContent];
    i.onchange = () => { const n = this.c.numbers.find((q) => q.path === i.value.trim()); u.textContent = n ? n.unit : i.value.trim() === 'rpm' ? 'rpm' : ''; if (n && !a.value && !b.value) { const d = Math.abs(n.number) * 0.15 || 1; a.value = nice(n.number - d); b.value = nice(n.number + d); s.value = nice(d / 2); } if (i.value.trim() === 'rpm' && !a.value) { a.value = 2000; b.value = Math.round(this.c.redline / 500) * 500; s.value = 1000; } if (i.value.trim() === 'throttle' && !a.value) { a.value = 0.2; b.value = 1; s.value = 0.2; } };
    this.rows.append(row); if (name && !from) i.onchange(); return row;
  }
  read(steps = this.steps) { return [...this.rows.children].map((r) => r.read()).filter((r) => r[0]).map(([n, a, b, s, u]) => (a === '' || b === '' ? n : `${n}=${a}:${b}${steps && s ? `:${s}` : ''}${u && u !== 'rpm' ? ` ${u}` : ''}`)); }
}
function results(c, on, single = false) { // which numbers to read
  const box = el('div', { className: 't-chips' }); for (const o of c.outputs) { const i = el('input', { type: single ? 'radio' : 'checkbox', value: o.id, checked: on.includes(o.id) }); if (single) i.name = `t-r-${serial}`; box.append(el('label', {}, i, el('span', { textContent: o.unit ? `${o.label}, ${o.unit}` : o.label }))); } serial++;
  const more = input('', { placeholder: 'also: order2, exhaust1:30mm:temperature:max' }); more.setAttribute('aria-label', 'Further results'); box.read = () => [...[...box.querySelectorAll('input:checked')].map((i) => i.value), ...(single ? [] : more.value.split(/[,\s]+/).filter(Boolean))]; if (!single) box.append(more); return box;
}
const speeds = (c, step) => { const a = Math.max(1000, Math.ceil(c.redline / 7 / 500) * 500), b = Math.floor(c.redline / 250) * 250; return `${a}:${b}:${step || Math.max(250, Math.round((b - a) / 10 / 250) * 250)}`; };
const midSpeed = (c) => Math.round((c.rpm > 500 ? c.rpm : c.redline * 0.5) / 100) * 100;
function drop(text, accept, many, onfiles) { // files by dragging or choosing; text files as text, others packed
  const i = el('input', { type: 'file', accept, multiple: many, hidden: true }), z = el('div', { className: 't-drop', tabIndex: 0 }, el('span', { textContent: text }), i); z.setAttribute('role', 'button');
  const take = async (list) => { const out = []; for (const f of list) { if (f.size > 2.6e6) { onfiles(null, `${f.name} is too large (more than 2.5 MB). Use the command line for such files.`); return; } if (/\.(csv|txt|tsv|dat|obj)$/i.test(f.name)) out.push({ name: f.name, text: await f.text() }); else { const b = new Uint8Array(await f.arrayBuffer()); let s = ''; for (let k = 0; k < b.length; k += 32768) s += String.fromCharCode(...b.subarray(k, k + 32768)); out.push({ name: f.name, b64: btoa(s) }); } } onfiles(out); };
  z.onclick = () => i.click(); z.onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); i.click(); } }; i.onclick = (e) => e.stopPropagation(); i.onchange = () => { take(i.files); i.value = ''; }; z.ondragover = (e) => { e.preventDefault(); z.classList.add('over'); }; z.ondragleave = () => z.classList.remove('over'); z.ondrop = (e) => { e.preventDefault(); e.stopPropagation(); z.classList.remove('over'); take(e.dataTransfer.files); }; return z;
}
const use = (v, text, what = 'Use these settings') => button(what, (e) => { v.api.send('apply', { text }); e.target.textContent = 'Now in the model'; e.target.disabled = true; }, 'primary');
const grid = (...k) => el('div', { className: 't-grid' }, ...k);
const h3 = (t) => el('h3', { textContent: t });
const facts = (rows) => el('dl', { className: 't-facts' }, ...rows.map(([a, b]) => el('div', {}, el('dt', { textContent: a }), el('dd', { textContent: b }))));

// --- design ---------------------------------------------------------------------------------------------------
const study = open((v, c) => {
  const f = new Factors(c, c.engine ? [['rpm']] : [['']]), r = results(c, c.engine ? ['torque', 'dba'] : ['dba']), plan = pick([['grid', 'every combination'], ['one', 'one setting at a time'], ['random', 'evenly spread random points']], 'grid'), n = input(40, { type: 'number', min: 4, max: 2000 }), nl = label('Number of points', n); nl.hidden = true; plan.onchange = () => { nl.hidden = plan.value !== 'random'; };
  v.build('Change settings step by step and see what they do to the results. The present throttle, mixture and ignition are kept.', el('div', {}, h3('Change'), f.root), label('Combine', plan), nl, el('div', {}, h3('Read'), r));
  const draw = (head, rows) => {
    const F = head.factors, num = F.map((q, i) => (q.values.every((x) => typeof x === 'number') ? i : -1)).filter((i) => i >= 0), out = []; if (!rows.length) return;
    if (plan.value === 'grid' && F.length <= 2 && num.length) {
      const xi = num.sort((a, b) => F[b].values.length - F[a].values.length)[0], si = F.length === 2 ? 1 - xi : -1, groups = si < 0 ? [null] : F[si].values.slice(0, 8);
      head.outputs.forEach((o, k) => out.push(new Chart(220).set({ title: o.label, unit: o.unit, x: `${F[xi].name}${F[xi].unit ? `, ${F[xi].unit}` : F[xi].name === 'rpm' ? ', rpm' : ''}`, series: groups.map((g, i) => { const q = rows.filter((z) => z && !z.error && (si < 0 || z.x[si] === g)).sort((a, b) => a.x[xi] - b.x[xi]); return { x: q.map((z) => z.x[xi]), y: q.map((z) => z.y[k]), name: g == null ? '' : `${F[si].name.split('.').pop()} ${typeof g === 'number' ? show(g) : g} ${F[si].unit}`, colour: groups.length > 1 ? SERIES[i] : INK }; }) }).root));
    } return grid(...out);
  };
  const tab = (head, rows) => [head.factors.map((q) => (q.unit ? `${q.name}, ${q.unit}` : q.name)).concat(head.outputs.map((o) => (o.unit ? `${o.label}, ${o.unit}` : o.label))), rows.filter(Boolean).map((z) => [...z.x, ...(z.error ? head.outputs.map((_, i) => (i ? '' : z.error)) : z.y)])];
  v.actions('Calculate', async () => {
    let head = null, last = 0; const rows = []; const fresh = (force) => { if (!force && performance.now() - last < 250) return; last = performance.now(); const g = draw(head, rows); v.show(...(g ? [g] : []), table(...tab(head, rows))); };
    const res = await v.run('study', { factors: f.read(plan.value !== 'random'), outputs: r.read(), plan: plan.value, points: +n.value }, (p) => { if (p.head) head = p.head; if (p.row) { rows.push(p.row); fresh(); } });
    if (!res) { if (head && rows.length) fresh(true); return; }
    const e = Object.entries(res.effects || {}).filter(() => res.factors.length > 1), kids = [], names = Object.fromEntries(res.outputs.map((o) => [o.id, o])), g = draw(res, res.rows); if (g) kids.push(g);
    if (e.length) kids.push(h3('What matters most'), el('p', { className: 'quiet', textContent: 'Change of the result when a setting goes from its lowest to its highest value, as a straight-line estimate.' }), grid(...e.map(([k, q]) => el('div', {}, el('b', { textContent: names[k].label }), bars(q.effects.map(([a, b]) => [a, b]), names[k].unit), el('p', { className: 'quiet', textContent: q.fit > 0.8 ? '' : `The effects are not simply additive here (a straight line explains only ${Math.round(Math.max(q.fit, 0) * 100)} %).` })))));
    const [hd, rw] = tab(res, res.rows); v.show(...kids, el('div', { className: 't-row' }, save('study.csv', hd, rw)), table(hd, rw));
  });
});

const optimise = open((v, c) => {
  const guess = c.numbers.filter((n) => /primary\.length|runner\.length/.test(n.path)).slice(0, 2), f = new Factors(c, guess.length ? guess.map((n) => [n.path, nice(n.number * 0.5), nice(n.number * 1.8), '', n.unit]) : [['']], { steps: false }), goals = el('div', { className: 't-goals' }), out = c.outputs.map((o) => [o.id, o.unit ? `${o.label}, ${o.unit}` : o.label]);
  const goal = (kind, what, value = '', at = '') => { const k = pick([['max', 'highest'], ['min', 'lowest'], ['<=', 'at most'], ['>=', 'at least'], ['~', 'as close as possible to']], kind), o = pick(out, what), val = input(value, { placeholder: 'value' }), a = input(at, { placeholder: c.engine ? 'e.g. 3000:6000:1000' : '' }), row = el('div', { className: 't-goal' }, k, o, val, c.engine ? el('span', { textContent: 'at rpm' }) : null, c.engine ? a : null, button('\u00d7', () => row.remove(), 'x')); row.lastChild.setAttribute('aria-label', 'Remove this goal'); val.setAttribute('aria-label', 'Value'); a.setAttribute('aria-label', 'Engine speeds'); const f1 = () => { val.hidden = k.value === 'max' || k.value === 'min'; }; k.onchange = f1; f1(); row.read = () => { const s = c.engine && a.value.trim() ? ` at rpm=${a.value.trim()}` : ''; return (k.value === 'max' || k.value === 'min' ? `${k.value} ${o.value}` : `${o.value} ${k.value} ${val.value.trim()}`) + s; }; goals.append(row); return row; };
  if (c.engine) { goal('max', 'torque', '', speeds(c, 1500)); goal('<=', 'knock', '1', speeds(c, 1500)); } else goal('max', 'dba');
  const n = input(80, { type: 'number', min: 10, max: 5000, step: 10 });
  v.build('Let the computer search the best settings. It tries many designs, learns from each and finishes with a fine search.', el('div', {}, h3('May be changed, within'), f.root), el('div', {}, h3('Goals and limits'), goals, button('Add a goal or limit', () => goal('<=', c.engine ? 'dba' : out[0][0]).querySelector('select').focus())), label('Designs to try', n, 'More settings need more designs: about 40 for one, 80 for two, 150 for four.'));
  const draw = (h, trials) => { const ok = trials.map((t, i) => [i + 1, t]).filter(([, t]) => t.score != null), g = h.goals.map((q, k) => { let best = null; const line = ok.map(([i, t]) => { if (!best || (t.broken ?? 9) < (best.broken ?? 9) - 1e-9 || (Math.abs((t.broken ?? 9) - (best.broken ?? 9)) < 1e-9 && t.score < best.score)) best = t; return [i, best.results[k]]; }); return new Chart(190).set({ title: q.text, unit: q.unit, x: 'Design number', series: [{ x: ok.map((t) => t[0]), y: ok.map(([, t]) => t.results[k]), points: true, colour: GREY, name: 'tried' }, { x: line.map((p) => p[0]), y: line.map((p) => p[1]), colour: INK, marks: false, name: 'best so far' }] }).root; }); return grid(...g); };
  v.actions('Search', async () => {
    let h = null, last = 0; const trials = []; const res = await v.run('optimise', { factors: f.read(false), goals: [...goals.children].map((g) => g.read()), budget: +n.value }, (p) => { if (p.head) h = p.head; if (p.trials) trials.push(...p.trials); if (h && trials.length && performance.now() - last > 400) { last = performance.now(); v.show(draw(h, trials)); } });
    if (!res) return; const { before: a, after: b } = res, rows = res.factors.map((q, i) => [q.name, a.values[i], b.values[i], q.unit, res.edge[i] ? 'at the edge of its range' : '']).concat(res.goals.map((q, i) => [q.text, a.results[i], b.results[i], q.unit, '']));
    v.show(b.broken > 1e-9 ? el('p', { className: 't-note bad', textContent: 'No design inside these ranges keeps all limits. This one comes closest.' }) : null, table(['', 'before', 'after', '', ''], rows), el('div', { className: 't-row' }, use(v, res.text), save('designs.csv', [...res.factors.map((q) => q.name), ...res.goals.map((q) => q.text), 'limits missed by'], res.trials.map((t) => [...t.values, ...t.results, t.broken]))), draw(res, res.trials));
  });
});

const kept = []; // versions put aside for comparing, newest first
const compare = open((v, c, api) => {
  const names = () => [...kept.map((k, i) => [`k${i}`, k.name]), ['file', 'a file on this computer'], ...(c.presets || []).map((p) => [p, p])], other = input('', { placeholder: 'name of a built-in example, e.g. i4_2.0' }), which = pick(names(), kept.length ? 'k0' : 'file'), z = drop('Drop a description (.yaml) here or click', '.yaml,.yml,.txt', false, (fs) => { if (!fs) return; const t = fs[0].text ?? new TextDecoder().decode(Uint8Array.from(atob(fs[0].b64), (q) => q.charCodeAt(0))); kept.unshift({ name: fs[0].name, text: t }); again(); }), r = results(c, c.engine ? ['torque', 'bsfc', 'dba'] : ['dba']), s = input(speeds(c, 1000)); let zl;
  const again = () => { which.replaceChildren(...names().map(([a, t]) => new Option(t, a))); which.onchange(); }; which.onchange = () => { zl.hidden = which.value !== 'file'; };
  zl = el('div', {}, z, label('or a built-in example', other)); which.onchange();
  v.build('Put this version aside, change the model, come back and see what the change did.', el('div', { className: 't-row' }, button('Keep the present version', () => { const t = new Date(); kept.unshift({ name: `${c.name}, ${t.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })}`, text: api.project().text }); again(); })), label('Compare the open model with', which), zl, c.engine ? label('Engine speeds, rpm', s, 'from:to:step, or a list') : null, el('div', {}, h3('Read'), r));
  v.actions('Compare', async () => {
    const k = which.value.startsWith('k') ? kept[+which.value.slice(1)] : null; if (!k && !other.value.trim()) { v.say('Choose something to compare with first.'); return; }
    const q = await v.run('compare', { ...(k ? { other_text: k.text } : { other: other.value.trim() }), speeds: s.value, outputs: r.read() }); if (!q) return; const A = k ? k.name : q.names[0], B = 'open model';
    v.show(grid(...q.outputs.map((o) => new Chart(220).set({ title: o.label, unit: o.unit, x: 'Engine speed, rpm', series: [{ x: q.rpm, y: o.a, name: A, colour: GREY }, { x: q.rpm, y: o.b, name: B, colour: INK }] }).root)), h3('Different settings'), q.different.length ? table(['Setting', A, B], q.different) : el('p', { className: 'quiet', textContent: 'The two descriptions have the same numbers.' }), h3('Numbers'), table(['rpm', ...q.outputs.flatMap((o) => [`${o.label}, ${A}`, B, 'difference'])], q.rpm.map((x, i) => [x, ...q.outputs.flatMap((o) => [o.a[i], o.b[i], o.b[i] == null || o.a[i] == null ? null : o.b[i] - o.a[i]])])));
  });
});

// --- measurements ---------------------------------------------------------------------------------------------------
const calibrate = open((v, c) => {
  let files = []; const list = el('div', { className: 't-files' }), f = new Factors(c, [], { steps: false, add: 'Add a setting' }), u = input(2, { type: 'number', min: 0.1, max: 50, step: 0.5 });
  const look = async () => { try { const r = await new Task(v.api).run('read_data', { files }); list.replaceChildren(...r.files.map((q, i) => { const s = files[i], x = input(s.rpm || '', { placeholder: 'rpm', type: 'number' }), pl = input(s.place || '', { placeholder: 'cylinder, probe or microphone' }); x.onchange = () => { s.rpm = +x.value || null; }; pl.onchange = () => { s.place = pl.value.trim(); }; return el('div', {}, el('b', { textContent: q.name }), button('\u00d7', () => { files.splice(i, 1); look(); }, 'x'), el('p', { className: q.problem ? 't-note bad' : 'quiet', textContent: q.problem || `${{ curve: 'over engine speed', cycle: 'over crank angle', time: 'over time', sound: 'sound recording' }[q.kind]}: ${q.found.map((o) => o.label).join(', ')}` }), q.kind && q.kind !== 'curve' ? el('div', { className: 't-row' }, label('at rpm', x), label('measured at', pl)) : null); })); } catch (e) { v.say(e.message); } };
  v.build('Compare with your own measurements, and let uncertain settings be adjusted until the simulation agrees with them.', drop('Drop measured data here or click: CSV with engine speed and torque, power..., or crank angle and pressure, or a WAV recording', '.csv,.txt,.tsv,.dat,.wav', true, (fs, bad) => { if (bad) v.say(bad); else { files.push(...fs); look(); } }), list, el('div', {}, h3('Adjust, within'), f.root, el('p', { className: 'quiet', textContent: 'Without a setting here the data are only compared. Good candidates are those nobody knows exactly: valve flow (cd), friction, combustion efficiency.' })), label('Uncertainty of the readings in %', u));
  const charts = (m, before) => grid(...m.map((q, i) => new Chart(230).set({ title: q.label, unit: q.unit, x: { curve: 'Engine speed, rpm', cycle: 'Crank angle, degrees', time: 'Time, s', sound: 'Engine order' }[q.kind], series: [{ x: q.x, y: q.measured, name: 'measured', points: q.x.length < 60, colour: SERIES[1], width: 1.6 }, ...(before ? [{ x: before[i].x, y: before[i].simulated, name: 'before', colour: GREY, marks: false }] : []), { x: q.x, y: q.simulated, name: before ? 'fitted' : 'simulated', colour: INK, marks: false }], caption: `mean error ${show(q.bias)} ${q.unit}, typical error ${show(q.rms)} ${q.unit}${q.unit.startsWith('dB') ? '' : ` (${show(q.percent)} %)`}` }).root));
  v.actions('Compare and fit', async () => {
    if (!files.length) { v.say('Drop at least one file with measurements first.'); return; } const cost = []; const r = await v.run('calibrate', { files, fit: f.read(false), uncertainty: +u.value }); if (!r) return; void cost;
    const all = () => r.matches.flatMap((q) => q.x.map((x, i) => [q.name, q.label, x, q.measured[i], q.simulated[i]])), csv = save('comparison.csv', ['measurement', 'quantity', 'x', 'measured', 'simulated'], all);
    if (!r.factors) { v.show(charts(r.matches), el('div', { className: 't-row' }, csv)); return; }
    v.show(...r.warnings.map((w) => el('p', { className: 't-note', textContent: `${w[0].toUpperCase()}${w.slice(1)}.` })), table(['Setting', 'before', 'fitted', 'certain to within', ''], r.factors.map((q) => [q.name, q.start, q.value, q.interval == null ? 'not determined' : q.interval, q.unit])), el('div', { className: 't-row' }, use(v, r.text), csv), charts(r.matches, r.before));
  });
});

const importPipe = open((v, c) => {
  let file = null; const unit = pick([['mm', 'millimetres'], ['cm', 'centimetres'], ['m', 'metres'], ['in', 'inches']], 'mm'), name = el('b'), where = pick([['', 'only show it'], ...pipesIn(c).map((p) => [p, p])], '');
  v.build('Read the length and the diameters of a pipe from a CAD drawing. Export the inside of one pipe as STL or OBJ, with square-cut or open ends; a table with distance and diameter works too.', drop('Drop an STL, OBJ or CSV file here or click', '.stl,.obj,.csv,.txt', false, (fs, bad) => { if (bad) { v.say(bad); return; } [file] = fs; name.textContent = file.name; v.go(); }), name, label('The drawing is in', unit), label('Use it for', where, 'Replaces length and diameter of that pipe'));
  v.actions('Read', async () => {
    if (!file) { v.say('Drop a file first.'); return; } const p = await v.run('import_pipe', { file, unit: unit.value }); if (!p) return; const mm = (a) => a.map((q) => q * 1000), t = el('textarea', { readOnly: true, value: p.yaml, rows: 4 }), kids = [];
    if (where.value) { const b = button(`Use it for ${where.value}`, async () => { try { const r = await new Task(v.api).run('use_pipe', { path: where.value, profile: p.profile }); v.api.send('apply', { text: r.text }); b.textContent = 'Now in the model'; b.disabled = true; } catch (e) { v.say(e.message); } }, 'primary'); kids.push(b); }
    v.show(p.note ? el('p', { className: 't-note', textContent: p.note }) : null, facts([['Length along the centre line', `${show(p.length * 1000)} mm`], ['Volume', `${show(p.volume * 1e6)} cc`], ['Bends in total', `${Math.round(p.bend)}\u00b0`]]), new Chart(230).set({ title: 'Diameter along the pipe', unit: 'mm', x: 'Distance, mm', series: [{ x: mm(p.s), y: mm(p.diameter), marks: false }, { x: p.profile.map((q) => q[0] * 1000), y: p.profile.map((q) => q[1] * 1000), points: true, name: '', colour: SERIES[0] }] }).root, el('div', { className: 't-row' }, ...kids, button('Copy the text', () => { navigator.clipboard?.writeText(p.yaml); }), save('pipe.csv', ['distance mm', 'diameter mm', 'x mm', 'y mm', 'z mm'], p.s.map((s, i) => [s * 1000, p.diameter[i] * 1000, ...mm(p.centre[i])]))), t);
  });
});
const pipesIn = (c) => [...new Set(c.numbers.filter((n) => /\.length$/.test(n.path)).map((n) => n.path.replace(/\.length$/, '')))].filter((p) => c.numbers.some((n) => n.path.startsWith(`${p}.diameter`)) || /pipe|runner|primary|secondary|duct|snorkel/.test(p));

// --- engine ------------------------------------------------------------------------------------------------------------
const analyse = open((v, c) => {
  if (!c.engine) { v.build('This tool needs an engine.'); return; }
  let trace = null; const rpm = input(midSpeed(c), { type: 'number', step: 100 }), cyl = pick(c.cylinders.map((q) => [q, q]), c.cylinders[0]), tn = el('b');
  v.build('Work, burn rate, energy balance and exhaust gas of one cylinder, worked out from its pressure.', label('Engine speed, rpm', rpm), label('Cylinder', cyl), drop('Optional: drop a measured pressure trace (CSV: crank angle, pressure) to analyse it instead', '.csv,.txt,.dat,.tsv', false, (fs) => { if (fs) { [trace] = fs; tn.textContent = `measured: ${trace.name}`; } }), tn);
  v.actions('Analyse', async () => {
    const a = await v.run('analyse', { rpm: +rpm.value, cylinder: cyl.value, trace }); if (!a) return; const i = a.indicator, V = i.V.map((q) => q * 1e6), P = i.p.map((q) => q / 1e5), b = a.burn, x = 'Crank angle after firing dead centre, degrees', wrap = (q) => [...q, q[0]], kids = [], win = (lo, hi) => (q, j) => i.theta[j] >= lo && i.theta[j] <= hi;
    kids.push(facts([['Net indicated mean pressure', `${show(a.imep.net / 1e5)} bar`], ['Gas exchange', `${show(a.imep.pumping / 1e5)} bar`], ['Friction', `${show(a.figures.fmep / 1e5)} bar`], ...(b ? [['10 / 50 / 90 % burned', `${b.ca10.toFixed(1)} / ${b.ca50.toFixed(1)} / ${b.ca90.toFixed(1)}\u00b0`.replace(/-/g, '\u2212')], ['Ignition', `${show(a.figures.spark)}\u00b0 before dead centre`], ['Polytropic exponents', `${show(b.n_compression)} and ${show(b.n_expansion)}`]] : []), ['Trapped mass', `${show(a.mass * 1e6)} mg`], ['Residual gas', `${show(100 * a.figures.residual)} %`]]));
    if (a.note) kids.push(el('p', { className: 't-note', textContent: a.note }));
    const charts = [new Chart(260).set({ title: 'Pressure and volume', unit: 'bar', x: 'Volume, cc', series: [{ x: wrap(V), y: wrap(P), marks: false }], zero: true, closed: true }).root, new Chart(260).set({ title: 'The same on logarithmic scales', unit: 'bar', x: 'Volume, cc', series: [{ x: wrap(V), y: wrap(P), marks: false }], xlog: true, ylog: true, closed: true }).root, new Chart(230).set({ title: 'Pressure', unit: 'bar', x, series: [{ x: i.theta.filter(win(-90, 130)), y: P.filter(win(-90, 130)), name: a.indicator.simulated_p ? 'measured' : '', marks: false }, ...(a.indicator.simulated_p ? [{ x: i.theta.filter(win(-90, 130)), y: i.simulated_p.map((q) => q / 1e5).filter(win(-90, 130)), name: 'simulated', colour: SERIES[0], marks: false }] : [])], zero: true }).root];
    if (b) charts.push(new Chart(230).set({ title: 'Heat released by the flame', unit: 'J per degree', x, series: [{ x: b.theta.filter((q) => q > -60 && q < 100), y: b.rate.filter((_, j) => b.theta[j] > -60 && b.theta[j] < 100), marks: false }], zero: true, xmarks: [[b.ca50, '50 %']] }).root); kids.push(grid(...charts));
    if (a.balance) { const e = a.balance, g = a.gas, gas = g ? [['Carbon dioxide', `${show(g.CO2)} %`, `${show(g.CO2_g_kWh)} g/kWh`], ...(g.CO != null ? [['Carbon monoxide', `${show(g.CO)} %`, `${show(g.CO_g_kWh)} g/kWh`]] : []), ['Oxygen', `${show(g.O2)} %`, ''], ...(g.NO_ppm != null ? [['Nitrogen oxides, within a factor of 1.5', `${show(g.NO_ppm)} ppm`, `${show(g.NO_g_kWh)} g/kWh`], ['Hydrocarbons, rough', `${show(g.HC_ppmC)} ppm C`, `${show(g.HC_g_kWh)} g/kWh`]] : [])] : []; kids.push(grid(el('div', {}, h3('Where the energy of the fuel goes'), bars([['Shaft', 100 * e.work], ['Friction', 100 * e.friction], ['Coolant', 100 * e.coolant], ['Hot exhaust', 100 * e.exhaust], ['Unburned', 100 * e.unburned]], '%')), gas.length ? el('div', {}, h3('Exhaust gas before the catalyst, dry (estimate)'), table(['', 'share', 'per work'], gas)) : null)); }
    kids.push(el('div', { className: 't-row' }, save('cylinder.csv', ['crank angle deg', 'pressure bar', 'volume cc', 'temperature K', ...(b ? ['share burned', 'heat release J/deg'] : [])], () => i.theta.map((q, j) => { const k = b ? b.theta.indexOf(q) : -1; return [q, P[j], V[j], i.T[j], ...(b ? [k < 0 ? null : b.burned[k], k < 0 ? null : b.rate[k]] : [])]; })))); v.show(...kids);
  });
});

const map = open((v, c) => {
  if (!c.engine) { v.build('This tool needs an engine.'); return; }
  const s = input(speeds(c, 750)), t = input('0.15,0.25,0.35,0.5,0.7,1'), o = pick(c.outputs.map((q) => [q.id, q.unit ? `${q.label}, ${q.unit}` : q.label]), 'bsfc');
  v.build('Any result over engine speed and load, with contour lines: where does the engine drink least, where is it loudest?', label('Show', o), label('Engine speeds, rpm', s, 'from:to:step, or a list'), label('Throttle positions', t, '0 to 1'));
  v.actions('Calculate', async () => { const m = await v.run('map', { speeds: s.value, loads: t.value, output: o.value }); if (!m) return; const g = decode(m.grid), q = { rows: g.cols, cols: g.rows, d: new Float32Array(g.d.length) }; for (let i = 0; i < g.rows; i++) for (let j = 0; j < g.cols; j++) q.d[j * g.rows + i] = g.d[i * g.cols + j]; const rows = m.rpm.flatMap((r, i) => m.throttle.map((h, j) => [r, h, m.points.bmep[i][j], m.points.power[i][j], m.points.value[i][j]])), head = ['Speed, rpm', 'Throttle', 'Mean effective pressure, bar', 'Power, kW', `${m.label}, ${m.unit}`];
    v.show(new Chart(420).set({ title: m.label, unit: m.unit, x: 'Engine speed, rpm', y: 'Mean effective pressure, bar', map: q, xs: m.rpm, ys: m.bmep, limits: [m.lo, m.hi], contours: m.contours, region: m.region }).root, el('div', { className: 't-row' }, save('map.csv', head, rows)), table(head, rows)); });
});

// --- waves and noise ---------------------------------------------------------------------------------------------------------
const waves = open((v, c) => {
  const rpm = input(midSpeed(c), { type: 'number', step: 100 }), from = pick([...c.cylinders, ...c.pipes].map((q) => [q, q]), c.cylinders[0] || c.pipes[0]), q = pick([['p', 'pressure'], ['u', 'gas velocity'], ['T', 'temperature'], ['burned', 'share of burned gas']], 'p');
  v.build('Pressure waves along the way out, over one engine cycle. Stripes that lean to the right travel outwards, those that lean to the left are echoes on their way back.', c.engine ? label('Engine speed, rpm', rpm) : null, label('Start at', from), label('Show', q));
  v.actions('Draw', async () => { const w = await v.run('waves', { rpm: c.engine ? +rpm.value : null, start: from.value, quantity: q.value }); if (!w) return; const m = decode(w.z), k = q.value === 'p' ? 1e-3 : 1, o = q.value === 'p' ? w.ambient : 0; for (let i = 0; i < m.d.length; i++) m.d[i] = (m.d[i] - o) * k;
    v.show(new Chart(460).set({ title: { p: 'Pressure against the surroundings', u: 'Gas velocity', T: 'Gas temperature', burned: 'Share of burned gas' }[q.value], unit: q.value === 'p' ? 'kPa' : w.unit, x: 'Distance, m', y: c.engine ? 'Crank angle, degrees' : 'Time, ms', map: m, xs: w.x, ys: w.t, middle: 'pu'.includes(q.value) ? 0 : null, bands: w.pipes.map((p) => ({ from: p.from, to: p.to, name: p.pipe })) }).root, el('p', { className: 'quiet', textContent: `Way out: ${w.way.join(', ')}` })); });
});

const noise = open((v, c) => {
  if (!c.engine) { v.build('This tool needs an engine. The spectrum of an instrument is shown live below the machine.'); return; }
  const s = input(speeds(c, 250)), mic = pick(c.mics.map((m) => [m.id, m.label]), c.mics[0]?.id);
  v.build('Level, spectrum and engine orders at every speed. Lines that lean to the right are orders of the engine, upright ones are resonances of the pipes.', label('Engine speeds, rpm', s, 'from:to:step, or a list'), label('Microphone', mic));
  v.actions('Calculate', async () => {
    const live = new Chart(200), pts = []; v.show(live.root); const n = await v.run('noise', { speeds: s.value, mic: mic.value }, (p) => { if (!p.point) return; pts.push(p.point); pts.sort((a, b) => a.rpm - b.rpm); live.set({ title: 'Level', unit: 'dB(A)', x: 'Engine speed, rpm', series: [{ x: pts.map((q) => q.rpm), y: pts.map((q) => q.dba) }] }); }); if (!n) return;
    const top = n.order.map((o, i) => [Math.max(...n.orders.map((r) => r[i] ?? -99)), i]).sort((a, b) => b[0] - a[0]).slice(0, 5).map((q) => q[1]).sort((a, b) => a - b), m = decode(n.spectrum); let hi = -999; for (const q of m.d) if (q > hi) hi = q;
    const third = new Chart(230), at = (rpm) => { const i = n.rpm.reduce((a, r, k) => (Math.abs(r - rpm) < Math.abs(n.rpm[a] - rpm) ? k : a), 0); third.set({ title: `Third octaves at ${show(n.rpm[i])} rpm`, unit: 'dB', x: 'Frequency, Hz', xlog: true, series: [{ x: n.bands, y: n.thirds[i], marks: true }], caption: 'Click a speed in the picture above to see another one.' }); };
    v.show(new Chart(330, (p) => at(p[1])).set({ title: 'Spectrum over engine speed', unit: 'dB', x: 'Frequency, Hz', y: 'Engine speed, rpm', xlog: true, map: m, xs: n.f, ys: n.rpm, limits: [hi - 60, hi] }).root, grid(new Chart(250).set({ title: 'Level and strongest orders', unit: 'dB', x: 'Engine speed, rpm', series: [{ x: n.rpm, y: n.dba, name: 'total, dB(A)', colour: INK, width: 2.6, marks: false }, ...top.map((i, k) => ({ x: n.rpm, y: n.orders.map((r) => r[i]), name: `order ${n.order[i]}`, colour: SERIES[k], marks: false }))] }).root, third.root, new Chart(200).set({ title: 'Loudness', unit: 'sone', x: 'Engine speed, rpm', series: [{ x: n.rpm, y: n.sone }] }).root), el('div', { className: 't-row' }, save('noise.csv', ['rpm', 'dB(A)', 'dB', 'sone', ...n.order.map((o) => `order ${o} dB`), ...n.bands.map((b) => `${b} Hz dB`)], n.rpm.map((r, i) => [r, n.dba[i], n.spl[i], n.sone[i], ...n.orders[i], ...n.thirds[i]])))); at(n.rpm[n.dba.indexOf(Math.max(...n.dba))]);
  });
});

const muffler = open((v, c) => {
  const a = pick(c.pipes.map((p) => [p, p]), c.ends[0]), b = pick(c.pipes.map((p) => [p, p]), c.ends[1]), rpm = input('', { type: 'number', step: 100, placeholder: 'at rest' }), e = pick([['', 'do not run the engine'], ...[...new Set(c.elements)].filter((q) => q !== 'pipe').map((q) => [q, q])], ''), s = input(speeds(c, 1000)), tl = new Chart(300), more = el('div'), sl = label('at engine speeds, rpm', s); sl.hidden = true; e.onchange = () => { sl.hidden = !e.value; };
  v.build('Transmission loss: the part of the sound power that a silencer keeps back, whatever stands in front of it and behind it.', label('Pipe in front of the silencer', a), label('Pipe behind it', b), c.engine ? label('Gas as hot and fast as at rpm', rpm, 'Leave empty for the temperatures in the description') : null, c.engine && c.elements.length ? label('Also: difference at the microphone with plain pipe in place of', e) : null, sl);
  v.actions('Calculate', async () => {
    const t = await v.run('transmission', { inlet: a.value, outlet: b.value, rpm: +rpm.value || null }); if (!t) return; const k = t.f.map((_, i) => i).filter((i) => t.f[i] <= t.limit); more.replaceChildren(); v.show(tl.set({ title: 'Transmission loss', unit: 'dB', x: 'Frequency, Hz', xlog: true, zero: true, series: [{ x: k.map((i) => t.f[i]), y: k.map((i) => t.tl[i]), marks: false }], caption: `From the end of ${t.inlet} to the start of ${t.outlet}. Shown up to ${show(Math.round(t.limit))} Hz; beyond that sound no longer travels as a plane wave.` }).root, el('div', { className: 't-row' }, save('transmission_loss.csv', ['frequency Hz', 'transmission loss dB'], t.f.map((f, i) => [f, t.tl[i]]))), more); if (!e.value) return;
    const q = await v.run('insertion', { element: e.value, speeds: s.value }); if (!q) return; const mean = q.bands.map((_, i) => q.rpm.reduce((z, _r, j) => z + q.thirds.without[j][i] - q.thirds.with[j][i], 0) / q.rpm.length);
    more.replaceChildren(h3(`With and without ${e.value}`), grid(new Chart(230).set({ title: 'Level at the microphone', unit: 'dB(A)', x: 'Engine speed, rpm', series: [{ x: q.rpm, y: q.dba.without, name: 'plain pipe', colour: GREY }, { x: q.rpm, y: q.dba.with, name: `with ${e.value}`, colour: INK }] }).root, new Chart(230).set({ title: 'Torque', unit: 'Nm', x: 'Engine speed, rpm', series: [{ x: q.rpm, y: q.torque.without, name: 'plain pipe', colour: GREY }, { x: q.rpm, y: q.torque.with, name: `with ${e.value}`, colour: INK }] }).root, new Chart(230).set({ title: 'Difference, mean of all speeds', unit: 'dB', x: 'Frequency, Hz', xlog: true, zero: true, series: [{ x: q.bands, y: mean, marks: true }] }).root));
  });
});

const report = open((v, c) => {
  const rpm = input('', { type: 'number', step: 100, placeholder: 'highest torque' }), notes = el('textarea', { rows: 3, placeholder: 'What is this version about?' });
  v.build('Everything about this model in one printable file: curves, pressure, waves, noise, dimensions and a plausibility check. It opens in any browser; print it from there for a PDF.', c.engine ? label('Speed for the detailed part, rpm', rpm) : null, label('Remark for the first page', notes));
  v.actions('Write the report', async () => { const r = await v.run('report', { rpm: +rpm.value || null, notes: notes.value }); if (!r) return; v.show(el('div', { className: 't-row' }, el('a', { href: r.url, target: '_blank', textContent: 'Open the report', className: 't-link primary' }), el('a', { href: `${r.url}?download`, textContent: 'Save it', className: 't-link' })), el('iframe', { src: r.url, title: 'Report', className: 't-report' })); });
});

const live = (kind) => (container, api) => { let end = null, gone = false; import('./tools-live.js').then((m) => { if (!gone) end = m.open(kind, container, api, { View, Task, context, label, input, pick, button, facts }); }); return () => { gone = true; end?.(); }; };

export const TOOLS = [
  { id: 'study', title: 'Parameter study', group: 'Design', summary: 'Change settings step by step and see what they do.', open: study },
  { id: 'optimise', title: 'Optimiser', group: 'Design', summary: 'Let the computer find the best settings for your goal.', open: optimise },
  { id: 'compare', title: 'Compare versions', group: 'Design', summary: 'Two versions side by side: settings and results.', open: compare },
  { id: 'calibrate', title: 'Fit to measurements', group: 'Measurements', summary: 'Load dyno, pressure or sound data, compare and adjust.', open: calibrate },
  { id: 'import_pipe', title: 'Pipe from CAD', group: 'Measurements', summary: 'Length and diameters from an STL, OBJ or CSV file.', open: importPipe },
  { id: 'pv', title: 'Live pressure-volume diagram', group: 'Engine', summary: 'The work of every cycle while the engine runs.', open: live('pv') },
  { id: 'analyse', title: 'Cylinder analysis', group: 'Engine', summary: 'Burn rate, energy balance and exhaust gas.', open: analyse },
  { id: 'map', title: 'Load map', group: 'Engine', summary: 'Consumption or any result over speed and load.', open: map },
  { id: 'spectrogram', title: 'Live spectrogram', group: 'Waves and noise', summary: 'Tones and engine orders as they happen.', open: live('spectrogram') },
  { id: 'noise', title: 'Noise over speed', group: 'Waves and noise', summary: 'Levels, orders, third octaves and loudness.', open: noise },
  { id: 'waves', title: 'Wave diagram', group: 'Waves and noise', summary: 'How pressure waves travel and return.', open: waves },
  { id: 'muffler', title: 'Silencer', group: 'Waves and noise', summary: 'Transmission loss, and what it does on the engine.', open: muffler },
  { id: 'report', title: 'Report', group: 'Documents', summary: 'One printable file with everything.', open: report },
];
