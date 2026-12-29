import { FONT, PROBE_LIGHT, QUANTITY, num } from './palette.js';
import { FieldView } from './field.js';
import { Stage } from './stage.js';
import { Scopes } from './scopes.js';
import { drawSweep } from './strips.js';

const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
const state = { project: null, listen: ['mic', 0], paused: false, frozen: false, sound: false, controls: {}, sweeps: [], presets: [] };
let ws, retry = 0;
const send = (cmd, args = {}) => { if (ws?.readyState === 1) ws.send(JSON.stringify({ cmd, ...args })); };

// --- for the tools (tools.js) ------------------------------------------------------------------
const taps = new Map(); // message type -> listeners; 'stream' gets a copy of every block of live data
const api = { send, on: (type, f) => { if (!taps.has(type)) taps.set(type, new Set()); taps.get(type).add(f); return () => taps.get(type).delete(f); }, model: () => null, project: () => state.project, selection: () => [] };

// --- views ------------------------------------------------------------------------------------
const stage = new Stage($('stage'), $('legend'), $('tip'), {
  pick: (h) => probeMenu(h),
  moveProbe: (id, pipe, x) => send('probe_move', { id, pipe, x }),
  toggleHole: (c) => { const v = (state.controls[c] ?? 0) > 0.5 ? 0 : 1; setControl(c, v); },
});
const scopes = new Scopes($('strips'), document.querySelector('.spectrum'), {
  quantity: (id, quantity) => send('probe_quantity', { id, quantity }),
  listen: (id) => send('listen', state.listen[0] === 'probe' && state.listen[1] === id ? { kind: 'mic', id: 0 } : { kind: 'probe', id }),
  remove: (id) => send('probe_remove', { id }),
  scrub: (f, on) => { state.scrub = on; if (f != null) stage.phase = (((f - (state.shift || 0)) % 1) + 1) % 1; },
  rate: showRate,
  values: (v, level) => { showLevel(level); if (v) showFigures(v); },
});
let field = null; // the 2D view, made when first needed

// --- connection -------------------------------------------------------------------------------
function connect() {
  ws = new WebSocket(`ws://${location.host}/ws`);
  ws.binaryType = 'arraybuffer';
  ws.onopen = () => { retry = 0; toast(null); };
  ws.onmessage = (e) => (typeof e.data === 'string' ? onJson(JSON.parse(e.data)) : onBinary(e.data));
  ws.onclose = () => { toast('The simulation has stopped. Start it again in the terminal with "gascoustic gui"; this page reconnects by itself.', true); setTimeout(connect, Math.min(1000 * 2 ** retry++, 8000)); };
}

function onBinary(buf) {
  const v = new DataView(buf), type = v.getUint32(0, true), hl = v.getUint32(4, true), head = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 8, hl)));
  let o = 8 + hl;
  if (type === 5) { // the stream: sound for the loudspeaker, everything else for the graphs
    for (const f of taps.get('stream') || []) f(buf.slice(0));
    if (state.player && state.sound && head.na) { const x = new Float32Array(buf, o, head.na).slice(); state.player.port.postMessage(x, [x.buffer]); }
    scopes.data(buf);
  } else if (type === 1) { if (state.player) { const x = new Float32Array(buf, o, head.n).slice(); state.player.port.postMessage(x, [x.buffer]); } }
  else if (type === 2) {
    const n = head.snaps * 4 * head.cells; head.data = new Uint16Array(buf, o, n); o += 2 * n; o += (n % 4 ? 4 - (n % 4) : 0) * 2;
    head.nodeData = new Float32Array(buf, o, head.snaps * 4 * head.nodes);
    if (!stage.project) return;
    stage.setCapture(head); touched = true; const m = state.project.meta, per = m.period || 720; state.shift = head.engine ? ((((head.crank[0] - (m.phases?.[0] || 0)) % per) + per) % per) / per : 0;
  } else if (type === 4 && field?.active) field.frame(head, buf, o);
}

function onJson(m) {
  const f = {
    presets: () => { state.presets = m.items; },
    busy: () => { $('busy').hidden = false; $('busy').textContent = m.text; },
    ready: () => { $('busy').hidden = true; toast(null); $('dlg-library').close(); if (state.applying) { state.applying = false; $('dlg-edit').close(); } state.player?.port.postMessage('flush'); },
    project: () => openProject(m),
    text: () => { state.project.text = m.text; $('yaml').value = m.text; },
    hint: () => toast(m.text),
    probes: () => { stage.probes = m.items; if (field) field.probes = m.items; scopes.gases = state.project.gases; scopes.setProbes(m.items, state.project.quantities, state.listen); fillListen(); },
    controls: () => showControls(m),
    listen: () => { state.listen = [m.kind, m.id]; scopes.setListen(state.listen); fillListen(); state.player?.port.postMessage('flush'); },
    paused: () => { state.paused = m.value; scopes.pause(m.value); $('btn-pause').setAttribute('aria-pressed', m.value); $('btn-pause').textContent = m.value ? 'Continue' : 'Pause'; $('speed').textContent = m.value ? 'paused' : ''; },
    status: () => showStatus(m),
    error: () => { $('busy').hidden = true; if (state.applying) { $('edit-error').textContent = m.text; state.applying = false; } else toast(m.text); },
    job: () => showJob(m),
    sweep: () => { if (m.reset) { state.sweeps = [...state.sweeps.slice(-1), []]; } else state.sweeps.at(-1).push(m.point); showSweep(); },
    field: () => field?.info(m),
  }[m.type];
  f?.(); for (const t of taps.get(m.type) || []) t(m);
}

// --- project ------------------------------------------------------------------------------------
function openProject(p) {
  const fresh = state.project?.name !== p.name || state.project?.kind !== p.kind;
  state.project = p; state.listen = p.listen || ['mic', 0];
  document.title = `${p.name} – Gascoustic`; $('project-name').textContent = p.name;
  $('yaml').value = p.text; $('edit-about').textContent = p.description || 'Everything about this simulation is described here.'; $('edit-error').textContent = '';
  const isField = p.kind === 'field', engine = p.kind === 'engine';
  document.body.dataset.kind = p.kind;
  for (const id of ['colour-by', 'strobe-box', 'btn-freeze', 'stage-hint']) $(id).hidden = isField;
  $('field-tools').hidden = !isField; $('level').replaceChildren(); $('speed').textContent = ''; scopes.clear(); scopes.setMode(isField ? 'field' : engine ? 'crank' : 'time');
  if (isField) { field ||= new FieldView($('stage'), $('legend'), $('field-tools'), $('tip'), send, probeMenu); stage.project = null; stage.cap = null; field.open(p); }
  else { field?.close(); stage.setProject(p); stage.colourReady = false; }
  if (fresh) { state.sweeps = []; $('sweep-table').replaceChildren(); }
  const d = $('detail'); d.replaceChildren(new Option(`Auto (${p.rate / 1000} kHz)`, 'auto'), ...[16, 24, 32, 48, 64, 96].map((k) => new Option(`${k} kHz grid`, k * 1000))); d.value = p.detail; d.parentElement.hidden = isField;
  showNotes(p); showActions(p); fillListen();
  $('figures').hidden = !engine; figs = null;
  if (engine) { $('rec-a').value = Math.max(1000, p.meta.idle); $('rec-b').value = p.meta.redline; $('sw-a').value = Math.max(1000, Math.ceil(p.meta.idle / 500) * 500); $('sw-b').value = p.meta.redline; $('sw-s').value = p.meta.redline > 9000 ? 1000 : 500; }
  for (const e of document.querySelectorAll('.engine-only')) e.hidden = !engine;
}

function fillListen() {
  const s = $('listen'), p = state.project;
  if (!p) return;
  const mics = el('optgroup', { label: 'Microphones' }), prs = el('optgroup', { label: 'Inside, at a probe' });
  (p.mics || []).forEach((m, i) => mics.append(new Option(m.label, `mic|${i}`)));
  (stage.probes || []).forEach((q, i) => prs.append(new Option(`${i + 1}: ${q.label}`, `probe|${q.id}`)));
  s.replaceChildren(...[mics, prs].filter((g) => g.children.length));
  s.value = `${state.listen[0]}|${state.listen[1]}`;
  if (!s.value && s.options.length) s.selectedIndex = 0;
  const i = (stage.probes || []).findIndex((q) => q.id === state.listen[1]);
  $('spec-title').textContent = state.listen[0] === 'probe' ? `Spectrum at probe ${i + 1}` : 'Spectrum at the microphone';
}

// --- controls -------------------------------------------------------------------------------------
function setControl(name, value, from) {
  state.controls[name] = value; stage.controls = state.controls; stage.cams = state.controls;
  send('set', { name, value });
  const w = widgets[name];
  if (w && w !== from) w.show(value);
}
const widgets = {};

function showControls(m) {
  const box = $('controls'); box.replaceChildren(); for (const k of Object.keys(widgets)) delete widgets[k];
  const engine = state.project?.kind === 'engine', free = m.mode === 'free', more = el('div');
  state.controls = { ...Object.fromEntries(m.items.map((c) => [c.name, c.value])), __rpm: state.controls.__rpm }; stage.controls = state.controls; stage.cams = state.controls;
  if (engine) {
    const mk = (v, t) => { const b = el('button', { textContent: t }); b.setAttribute('aria-pressed', String((v === 'free') === free)); b.onclick = () => send('mode', { value: v }); return b; };
    box.append(el('div', { className: 'mode' }, mk('dyno', 'Hold speed'), mk('free', 'Rev freely')));
    if (free) {
      const pedal = el('button', { id: 'pedal', textContent: 'Press and hold: accelerator' }), go = (v) => (e) => { e.preventDefault(); pedal.classList.toggle('down', !!v); setControl('throttle', v); };
      pedal.onpointerdown = (e) => { pedal.setPointerCapture(e.pointerId); go(1)(e); }; pedal.onpointerup = go(0); pedal.onpointercancel = go(0); box.append(pedal);
    }
  }
  const switches = el('div', { className: 'switches' }), moreSwitches = el('div', { className: 'switches' });
  for (const c of m.items) {
    if (c.name === 'rpm' && free) continue;
    if (c.name === 'load' && !free) continue;
    if (c.unit === 'switch') {
      const b = el('button', { textContent: c.label }); const show = (v) => b.setAttribute('aria-pressed', String(v > 0.5)); show(c.value);
      b.onclick = () => { const v = state.controls[c.name] > 0.5 ? 0 : 1; show(v); setControl(c.name, v, widgets[c.name]); }; widgets[c.name] = { show };
      (c.group === 'more' ? moreSwitches : switches).append(b); continue;
    }
    const pct = c.unit === '%', id = `c-${c.name}`, k = pct ? 100 : c.scale || 1;
    const r = el('input', { type: 'range', id, min: c.lo, max: c.hi, step: c.step }), n = el('input', { type: 'number', step: c.step * k, min: c.lo * k, max: c.hi * k });
    n.setAttribute('aria-label', `${c.label}, exact value`);
    const show = (v) => { r.value = v; if (document.activeElement !== n) n.value = +(v * k).toFixed(c.step * k < 0.05 ? 2 : c.step * k < 0.5 ? 1 : 0); r.style.setProperty('--fill', `${(100 * (v - c.lo)) / (c.hi - c.lo)}%`); };
    show(c.value); widgets[c.name] = { show };
    r.oninput = () => { show(+r.value); setControl(c.name, +r.value, widgets[c.name]); };
    n.onchange = () => { const v = Math.max(c.lo, Math.min(c.hi, +n.value / k)); show(v); setControl(c.name, v, widgets[c.name]); };
    const u = c.unit && c.unit !== '%' ? ` in ${c.unit}` : pct ? ' in %' : '';
    (c.group === 'more' ? more : box).append(el('div', { className: 'ctl' }, el('label', { htmlFor: id, textContent: c.label + u }), n, r));
  }
  if (switches.children.length) box.append(switches);
  if (moreSwitches.children.length) more.append(moreSwitches);
  if (more.children.length) box.append(el('details', {}, el('summary', { textContent: 'Mixture, ignition and cams' }), more));
}

// --- notes -----------------------------------------------------------------------------------------
let tune = null;
function showNotes(p) {
  const box = $('notes'); box.replaceChildren(); box.hidden = !p.notes?.length; clearTimeout(tune); tune = null;
  if (box.hidden) return;
  const keys = el('div', { className: 'keys' }), btn = {};
  const play = (n) => { for (const b of Object.values(btn)) b.classList.remove('on'); btn[n]?.classList.add('on'); send('note', { name: n }); };
  const stop = () => { for (const b of Object.values(btn)) b.classList.remove('on'); send('note', { name: null }); };
  p.notes.forEach((n) => { const b = el('button', { textContent: n }); b.onclick = () => { clearTimeout(tune); tune = null; b.classList.contains('on') ? stop() : play(n); }; btn[n] = b; keys.append(b); });
  const row = el('div', { className: 'row' });
  if (p.score?.length) {
    const t = el('button', { textContent: 'Play the tune' });
    t.onclick = () => { let i = 0; const next = () => { if (i >= p.score.length) { stop(); tune = null; return; } const [n, d] = p.score[i++]; play(String(n)); tune = setTimeout(next, d * 1000); }; clearTimeout(tune); next(); };
    row.append(t);
  }
  const s = el('button', { textContent: 'Stop blowing' }); s.onclick = () => { clearTimeout(tune); tune = null; stop(); }; row.append(s);
  box.append(keys, row);
}

// --- how smooth is it? ---------------------------------------------------------------------------------
const screenRate = { n: 0, t: 0, hz: 60 };
function showRate(m) { // pictures per second of the graphs, against what the screen can show
  const now = performance.now(), hz = (screenRate.n * 1000) / Math.max(now - screenRate.t, 1), box = $('fps'); if (screenRate.t && now - screenRate.t < 2000) screenRate.hz = hz; screenRate.n = 0; screenRate.t = now;
  if (m.idle) { say(box, 'paused'); return; }
  say(box, `graphs ${Math.round(m.fps)} per s`); box.classList.toggle('slow', m.fps < 45);
  box.title = `${Math.round(m.fps)} new pictures of the graphs per second, ${m.ms.toFixed(1)} ms of work each, from ${Math.round(m.data)} sets of fresh data per second. No window can show more pictures than the screen: yours takes about ${Math.round(Math.max(screenRate.hz, m.fps))} per second.${m.chip ? '' : ' Drawn without a graphics chip.'}`;
}

// --- figures ----------------------------------------------------------------------------------------
function showStatus(m) {
  $('speed').textContent = state.paused ? 'paused' : state.project?.kind === 'field' ? '' : m.speed >= 1 ? `${m.speed.toFixed(1)}× real time` : `${Math.round(m.speed * 100)} % of real time`;
  if (figs) say(figs.vacuum, m.floors > 0 ? 'Some cells came close to a vacuum and were limited.' : '');
}
// The figures are written with every picture, so the text nodes stay and only their content changes.
let figs = null;
const say = (node, t) => { if (node.last !== t) { node.last = t; node.textContent = t; } };
function buildFigures() {
  const row = (label, u) => { const n = el('span'), d = el('div', {}, el('dt', { textContent: label }), el('dd', {}, n, u ? ' ' : '', el('small', { textContent: u }))); return [n, d]; }, warn = (c) => el('p', { className: c });
  const r = [row('Engine speed', 'rpm'), row('Torque', 'Nm'), row('Power', 'kW'), row('Volumetric efficiency', '%'), row('Peak pressure', 'bar'), row('Mean effective pressure', 'bar'), row('Ignition', '° before TDC'), row('Fuel per kWh', 'g')];
  figs = { n: r.map((x) => x[0]), misfire: warn('warn'), knock: warn('warn'), vacuum: warn('quiet') };
  $('figures').replaceChildren(el('dl', { className: 'figs' }, ...r.map((x) => x[1])), figs.misfire, figs.knock, figs.vacuum);
}
function showFigures(v) {
  if (!figs) buildFigures();
  const [rpm, torque, power, ve, pmax, bmep, spark, bsfc, misfires, knock] = v, n = figs.n, m = state.project?.meta; state.controls.__rpm = rpm;
  say(n[0], num(Math.round(rpm))); say(n[1], num(torque)); say(n[2], num(power / 1000)); say(n[3], num(ve * 100)); say(n[4], num(pmax / 1e5)); say(n[5], num(bmep / 1e5)); say(n[6], num(spark)); say(n[7], bsfc == null ? 'n/a' : num(Math.round(bsfc)));
  say(figs.misfire, misfires ? `${misfires} cylinder${misfires > 1 ? 's' : ''} misfiring` : ''); say(figs.knock, knock >= 1 ? 'Knocking: the end gas ignites by itself' : '');
  if (m?.cylinders) scopes.firing((rpm / 60) * (m.rotors ? m.rotors : (m.cylinders * 360) / (m.period || 720)));
}
let levelText = null;
function showLevel([dba, spl]) {
  const mic = state.listen[0] === 'mic', v = mic ? dba : spl, box = $('level');
  if (v !== v) return;
  if (!box.firstChild) { levelText = el('span'); box.replaceChildren(levelText, el('small')); }
  say(levelText, `${v.toFixed(1)} dB${mic ? '(A)' : ''}`); say(box.lastChild, mic ? 'at the microphone' : state.project?.kind === 'field' ? 'at the probe' : 'inside the pipe');
}
function showActions(p) {
  const box = $('actions'), isField = p.kind === 'field', rec = el('button', { textContent: isField ? 'Save recordings' : 'Record' }); box.replaceChildren(rec);
  rec.onclick = () => { $('rec-files').replaceChildren(); $('rec-status').textContent = isField ? 'What the probes have recorded since the start:' : ''; $('dlg-record').showModal(); if (isField) send('field', { op: 'save' }); };
  $('rec-title').textContent = rec.textContent;
  for (const e of document.querySelectorAll('.not-field')) e.hidden = isField;
  if (p.kind === 'engine') { const s = el('button', { textContent: 'Power curve' }); s.onclick = () => { $('dlg-sweep').showModal(); showSweep(); }; box.append(s); }
}

// --- probe menu ---------------------------------------------------------------------------------------
function probeMenu(h) {
  const m = $('probe-menu');
  if (!h) { m.hidden = true; return; }
  const p = state.project, where = h.field ? h.label : h.pipe ? `${h.pipe}, ${Math.round(h.x * 1000)} mm` : h.node, s = el('select');
  s.setAttribute('aria-label', 'Quantity');
  const skip = h.pipe || h.field ? [] : ['velocity', 'mach', 'mass_flow', 'total_pressure', 'dynamic_pressure', 'reynolds'];
  for (const q of p.quantities) if (!skip.includes(q)) s.append(new Option(scopes.name(q), q));
  const add = el('button', { className: 'primary', textContent: 'Add probe' }), no = el('button', { type: 'button', textContent: 'Cancel' });
  no.onclick = () => { m.hidden = true; };
  m.onsubmit = (e) => { e.preventDefault(); send('probe_add', h.field ? { x: h.x, y: h.y, quantity: s.value } : h.pipe ? { pipe: h.pipe, x: h.x, quantity: s.value } : { node: h.node, quantity: s.value }); m.hidden = true; };
  m.replaceChildren(el('b', { textContent: where }), s, el('div', { className: 'row' }, add, no));
  m.hidden = false; const v = $('stage').getBoundingClientRect();
  m.style.left = `${Math.min(h.mx + 10, v.width - 226)}px`; m.style.top = `${Math.max(8, Math.min(h.my + 10, v.height - 126))}px`; s.focus();
}

// --- jobs ---------------------------------------------------------------------------------------------
function showJob(m) {
  const run = m.state === 'running', bar = $('rec-progress'); bar.hidden = !run; if (run) bar.value = m.progress;
  for (const b of document.querySelectorAll('.job-cancel')) b.hidden = !run;
  $('rec-start').disabled = $('sw-start').disabled = run;
  const text = run ? m.text : m.state === 'done' ? (m.what === 'render' ? 'Finished.' : 'Finished.') : m.state === 'failed' ? `Stopped: ${m.text}` : 'Stopped.';
  if (state.project?.kind !== 'field') { $('rec-status').textContent = text; $('sw-status').textContent = text; }
  if (m.files) $('rec-files').replaceChildren(...m.files.map((f) => { const a = el('a', { href: `${f.url}?download`, textContent: 'Save', download: f.name }), d = el('div', {}, el('span', { textContent: f.label + (f.dba ? `, ${f.dba} dB(A)` : '') }), a); if (f.name.endsWith('.wav')) d.append(el('audio', { controls: true, src: f.url })); return d; }));
}
function showSweep() {
  drawSweep($('sweep'), state.sweeps);
  const run = [...(state.sweeps.at(-1) || [])].sort((a, b) => a.rpm - b.rpm);
  if (!run.length) return;
  const t = el('table', {}, el('thead', {}, el('tr', {}, ...['Speed, rpm', 'Torque, Nm', 'Power, kW', 'Vol. efficiency, %', 'Noise, dB(A)'].map((h) => el('th', { textContent: h, scope: 'col' })))), el('tbody', {}, ...run.map((p) => el('tr', {}, ...[num(p.rpm), num(p.torque), num(p.power / 1000), num(p.ve * 100), num(p.dba)].map((v) => el('td', { textContent: v }))))));
  $('sweep-table').replaceChildren(t);
}

// --- sound ----------------------------------------------------------------------------------------------
async function toggleSound() {
  const b = $('btn-listen');
  if (state.sound) { state.sound = false; await state.ctx.suspend(); }
  else {
    try {
      if (!state.ctx) {
        state.ctx = new AudioContext({ sampleRate: 48000, latencyHint: 'interactive' });
        await state.ctx.audioWorklet.addModule('/static/player.js');
        state.player = new AudioWorkletNode(state.ctx, 'player', { outputChannelCount: [2] });
        state.vol = new GainNode(state.ctx, { gain: volume() }); state.player.connect(state.vol).connect(state.ctx.destination);
      }
      state.player.port.postMessage('flush'); await state.ctx.resume(); state.sound = true;
    } catch (e) { toast(`Sound could not be started: ${e.message}`); }
  }
  b.setAttribute('aria-pressed', state.sound); b.textContent = state.sound ? 'Turn sound off' : 'Turn sound on';
}
const volume = () => (+$('volume').value / 100) ** 2;

function toast(t, sticky) { const e = $('toast'); e.hidden = !t; e.textContent = t ? t[0].toUpperCase() + t.slice(1) : ''; clearTimeout(e.timer); if (t && !sticky) e.timer = setTimeout(() => { e.hidden = true; }, 9000); }

// --- wiring -----------------------------------------------------------------------------------------------
$('btn-listen').onclick = toggleSound;
$('volume').oninput = () => { $('volume').style.setProperty('--fill', `${$('volume').value}%`); if (state.vol) state.vol.gain.setTargetAtTime(volume(), state.ctx.currentTime, 0.02); };
$('volume').style.setProperty('--fill', '70%');
$('listen').onchange = (e) => { const [k, i] = e.target.value.split('|'); send('listen', { kind: k, id: k === 'mic' ? +i : i }); };
$('btn-pause').onclick = () => send('pause', { value: !state.paused });
$('btn-restart').onclick = () => send('restart');
$('detail').onchange = (e) => send('detail', { rate: e.target.value });
$('btn-freeze').onclick = (e) => { state.frozen = !state.frozen; e.target.setAttribute('aria-pressed', state.frozen); };
$('colour-by').onclick = (e) => { const b = e.target.closest('button'); if (!b) return; for (const x of $('colour-by').children) x.setAttribute('aria-checked', String(x === b)); stage.by = b.dataset.q; if (stage.cap) stage.drawLegend(); };
$('colour-by').onkeydown = (e) => { const k = { ArrowRight: 1, ArrowLeft: -1 }[e.key]; if (!k) return; const b = [...$('colour-by').children], i = (b.indexOf(document.activeElement) + k + b.length) % b.length; b[i].focus(); b[i].click(); };
$('toast').onclick = () => toast(null);
$('btn-library').onclick = () => {
  const box = $('library'); box.replaceChildren();
  for (const [kind, title] of [['engine', 'Engines'], ['other', 'Instruments and gas experiments'], ['field', 'Two-dimensional flow']]) {
    const items = state.presets.filter((p) => p.kind === kind); if (!items.length) continue;
    box.append(el('h3', { textContent: title }), el('ul', {}, ...items.map((p) => { const b = el('button', { type: 'button', textContent: p.name }); b.onclick = () => send('load', { source: p.id }); return el('li', {}, b); })));
  }
  $('dlg-library').showModal();
};
$('btn-edit').onclick = () => $('dlg-edit').showModal();
$('edit-apply').onclick = () => { $('edit-error').textContent = ''; state.applying = true; send('apply', { text: $('yaml').value }); };
$('edit-save').onclick = () => { const a = el('a', { href: URL.createObjectURL(new Blob([$('yaml').value], { type: 'text/yaml' })), download: `${(state.project?.name || 'gascoustic').replace(/[^\w.-]+/g, '_').toLowerCase()}.yaml` }); a.click(); URL.revokeObjectURL(a.href); };
$('yaml').onkeydown = (e) => { if (e.key === 'Tab' && !e.shiftKey) { e.preventDefault(); const t = e.target; t.setRangeText('  ', t.selectionStart, t.selectionEnd, 'end'); } };
$('rec-start').onclick = () => { $('rec-files').replaceChildren(); send('render', { seconds: +$('rec-seconds').value, rate: +$('rec-rate').value, rpm_from: $('rec-a').value || null, rpm_to: $('rec-b').value || null }); };
$('sw-start').onclick = () => send('sweep', { start: +$('sw-a').value, stop: +$('sw-b').value, step: +$('sw-s').value });
for (const b of document.querySelectorAll('.job-cancel')) b.onclick = () => send('cancel');
for (const d of document.querySelectorAll('dialog')) d.addEventListener('close', () => { if (state.paused && state.project?.kind !== 'field' && !$('rec-start').disabled && ['dlg-record', 'dlg-sweep'].includes(d.id)) send('pause', { value: false }); });
document.addEventListener('keydown', (e) => {
  if (e.target.closest('input, textarea, select, dialog')) return;
  if (e.key === ' ' && e.target.tagName !== 'BUTTON') { e.preventDefault(); $('btn-pause').click(); }
  if (e.key === 'ArrowUp' && $('pedal') && !e.repeat) { e.preventDefault(); $('pedal').classList.add('down'); setControl('throttle', 1); }
  if (e.key === 'Escape') $('probe-menu').hidden = true;
});
document.addEventListener('keyup', (e) => { if (e.key === 'ArrowUp' && $('pedal')) { $('pedal').classList.remove('down'); setControl('throttle', 0); } });

// slow motion: the slider runs from "one cycle in 30 s" to "one cycle in 0.5 s"
const cycleTime = () => 30 * (0.5 / 30) ** (+$('strobe').value / 100);
if (matchMedia('(prefers-reduced-motion: reduce)').matches) { state.frozen = true; $('btn-freeze').setAttribute('aria-pressed', 'true'); }
let last = performance.now(), touched = true, drawn = 0;
for (const k of ['pointermove', 'pointerdown', 'pointerup', 'wheel', 'keydown', 'resize']) window.addEventListener(k, () => { touched = true; }, { passive: true, capture: true });
function frame(now) {
  requestAnimationFrame(frame); screenRate.n++;
  const dt = Math.min((now - last) / 1000, 0.1); last = now;
  if (field?.active) { field.draw(); return; }
  const c = stage.cap; if (!stage.project || !$('stage').clientWidth) return; // hidden behind a tool
  if (c && !state.frozen && !state.scrub && !$('dlg-edit').open) stage.phase = (stage.phase + dt / cycleTime()) % 1;
  // The machine view only shows colours and may be slow; the graphs have a thread of their own.
  if (!touched && !state.scrub && now - drawn < (state.frozen ? 500 : 60)) return;
  stage.draw(); touched = false; drawn = now;
  if (c) { const r = cycleTime() / (c.frames / c.rate); say($('strobe-out'), `1 : ${r >= 10 ? Math.round(r) : num(r)}`); $('strobe').style.setProperty('--fill', `${$('strobe').value}%`); }
}
document.fonts.load(`500 14px ${FONT}`).finally(() => requestAnimationFrame(frame));
window.addEventListener('resize', () => { if (stage.cap) stage.drawLegend(); showSweep(); });
import('./tools-mount.js').then((m) => m.mountTools($('btn-tools'), api));
connect();
export { QUANTITY };
