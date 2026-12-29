// Running the simulation: sound, controls, notes and the figures of the engine.
import { num } from './palette.js';
import { $, button, el, icon, keep, recall, say, tip, toast } from './ui.js';

export class Sound {
  constructor(root, on) {
    this.on = false; this.vol = recall('volume', 70); this.b = button('mute', 'Sound on or off', () => this.toggle(), { text: 'Sound', keys: 'M', help: 'What you hear is calculated live, nothing is recorded.' }); this.b.id = 'btn-sound'; this.b.setAttribute('aria-pressed', 'false');
    const r = el('input', { type: 'range', min: 0, max: 100, id: 'volume' }); r.value = this.vol; r.setAttribute('aria-label', 'Volume'); tip(r, 'Volume'); const show = () => r.style.setProperty('--fill', `${r.value}%`); show(); r.oninput = () => { this.vol = +r.value; keep('volume', this.vol); show(); if (this.gain) this.gain.gain.setTargetAtTime(this.level(), this.ctx.currentTime, 0.02); };
    this.out = el('output', { id: 'level' }); tip(this.out, 'Loudness at the place you listen to', 'True decibels, whatever the volume of your loudspeaker.'); root.append(this.b, r, this.out); void on;
  }
  level() { return (this.vol / 100) ** 2; }
  async toggle() {
    if (this.on) { this.on = false; await this.ctx.suspend(); }
    else try {
      if (!this.ctx) { this.ctx = new AudioContext({ sampleRate: 48000, latencyHint: 'interactive' }); await this.ctx.audioWorklet.addModule('/static/player.js'); this.player = new AudioWorkletNode(this.ctx, 'player', { outputChannelCount: [2] }); this.gain = new GainNode(this.ctx, { gain: this.level() }); this.player.connect(this.gain).connect(this.ctx.destination); }
      this.flush(); await this.ctx.resume(); this.on = true;
    } catch (e) { toast(`Sound could not be started: ${e.message}`); }
    this.b.setAttribute('aria-pressed', String(this.on)); this.b.firstChild.replaceWith(icon(this.on ? 'sound' : 'mute'));
  }
  play(buf, o, n, cycle = 0) { if (!this.on || !n) return; const x = new Float32Array(buf, o, n).slice(); this.player.port.postMessage({ x, cycle }, [x.buffer]); } // cycle: seconds per engine cycle
  hush() { this.player?.port.postMessage('hush'); }
  flush() { this.player?.port.postMessage('flush'); }
}

export class Controls { // the sliders and switches of the right dock
  constructor(root, send) { Object.assign(this, { root, send, values: {}, widgets: {}, free: false }); this.listen = el('select', { id: 'listen' }); this.listen.onchange = () => { const [k, i] = this.listen.value.split('|'); send('listen', { kind: k, id: k === 'mic' ? +i : i }); }; this.box = el('div', { id: 'controls' }); this.notes = el('section', { id: 'notes', hidden: true }); root.append(el('section', {}, el('label', { className: 'field' }, 'Listen to', this.listen)), this.notes, this.box); }
  set(name, value, from) { this.values[name] = value; this.send('set', { name, value }); const w = this.widgets[name]; if (w && w !== from) w.show(value); }
  sources(mics, probes, now) {
    const group = (label, items) => (items.length ? el('optgroup', { label }, items) : null); this.listen.replaceChildren(...[group('Microphones', mics.map((m, i) => el('option', { value: `mic|${i}`, textContent: m.label }))), group('Inside, at a probe', probes.map((q, i) => el('option', { value: `probe|${q.id}`, textContent: `${i + 1}: ${q.label}` })))].filter(Boolean));
    this.listen.value = `${now[0]}|${now[1]}`; if (this.listen.selectedIndex < 0 && this.listen.options.length) this.listen.selectedIndex = 0; this.listen.disabled = !this.listen.options.length;
  }
  show(m, engine) {
    const box = this.box, W = (this.widgets = {}), free = (this.free = m.mode === 'free'), groups = new Map(); box.replaceChildren(); this.values = Object.fromEntries(m.items.map((c) => [c.name, c.value])); this.pedal = null;
    if (engine) {
      const mk = (v, t, h) => { const b = el('button', { type: 'button', textContent: t }); tip(b, t, h); b.setAttribute('aria-pressed', String((v === 'free') === free)); b.onclick = () => this.send('mode', { value: v }); return b; };
      box.append(el('section', {}, el('div', { className: 'mode' }, mk('dyno', 'Hold speed', 'A dynamometer keeps the speed you set and measures the torque.'), mk('free', 'Rev freely', 'The engine speeds up and slows down by itself. Hold the accelerator.'))));
      if (free) { const p = (this.pedal = el('button', { type: 'button', id: 'pedal', textContent: 'Press and hold: accelerator' })), go = (v) => (e) => { e?.preventDefault(); this.press(v); }; tip(p, 'Accelerator', 'Hold it with the mouse, or hold the W key.', 'W'); p.onpointerdown = (e) => { p.setPointerCapture(e.pointerId); go(1)(e); }; p.onpointerup = go(0); p.onpointercancel = go(0); box.lastChild.append(p); }
    }
    const at = (g) => { if (!groups.has(g)) { const s = el('div', { className: 'ctls' }), sw = el('div', { className: 'switches' }), outer = g === 'main' ? el('section', {}, s, sw) : el('details', { open: recall(`ctl.${g}`, false) }, el('summary', { textContent: g === 'more' ? 'Mixture, ignition and cams' : g }), s, sw); outer.addEventListener('toggle', () => keep(`ctl.${g}`, outer.open)); box.append(outer); groups.set(g, [s, sw]); } return groups.get(g); };
    for (const c of m.items) {
      if ((c.name === 'rpm' && free) || (c.name === 'load' && !free && engine)) continue; const [s, sw] = at(c.group || 'main');
      if (c.unit === 'switch') { const b = el('button', { type: 'button', textContent: c.label }), show = (v) => b.setAttribute('aria-pressed', String(v > 0.5)); show(c.value); b.onclick = () => { const v = this.values[c.name] > 0.5 ? 0 : 1; show(v); this.set(c.name, v, W[c.name]); }; W[c.name] = { show }; sw.append(b); continue; }
      const pct = c.unit === '%', id = `c-${c.name}`, k = pct ? 100 : c.scale || 1, r = el('input', { type: 'range', id, min: c.lo, max: c.hi, step: c.step }), n = el('input', { type: 'number', step: +(c.step * k).toPrecision(6), min: c.lo * k, max: c.hi * k }); n.setAttribute('aria-label', `${c.label}, exact value`); n.onkeydown = (e) => { e.stopPropagation(); if (e.key === 'Enter') n.onchange(); };
      const show = (v) => { r.value = v; if (document.activeElement !== n) n.value = +(v * k).toFixed(c.step * k < 0.05 ? 2 : c.step * k < 0.5 ? 1 : 0); r.style.setProperty('--fill', `${(100 * (v - c.lo)) / (c.hi - c.lo)}%`); }; show(c.value); W[c.name] = { show };
      r.oninput = () => { show(+r.value); this.set(c.name, +r.value, W[c.name]); }; n.onchange = () => { const v = Math.max(c.lo, Math.min(c.hi, +n.value / k)); show(v); this.set(c.name, v, W[c.name]); };
      s.append(el('div', { className: 'ctl' }, el('label', { htmlFor: id, textContent: c.label }), el('span', {}, n, el('small', { textContent: c.unit || '' })), r));
    }
    for (const [s, sw] of groups.values()) { if (!sw.children.length) sw.remove(); if (!s.children.length) s.remove(); } if (!m.items.length) box.append(el('p', { className: 'quiet', textContent: 'Nothing to control yet. Knobs, throttles, supplies and other parts put their controls here.' }));
  }
  press(v) { if (!this.free) return; this.pedal?.classList.toggle('down', !!v); this.set('throttle', v); }
  showNotes(p) {
    const box = this.notes; box.replaceChildren(); box.hidden = !p.notes?.length; clearTimeout(this.tune); if (box.hidden) return; const keys = el('div', { className: 'keys' }), btn = {}, play = (n) => { for (const b of Object.values(btn)) b.classList.remove('on'); btn[n]?.classList.add('on'); this.send('note', { name: n }); }, stop = () => { for (const b of Object.values(btn)) b.classList.remove('on'); this.send('note', { name: null }); };
    p.notes.forEach((n) => { const b = el('button', { type: 'button', textContent: n }); b.onclick = () => { clearTimeout(this.tune); b.classList.contains('on') ? stop() : play(n); }; btn[n] = b; keys.append(b); }); const row = el('div', { className: 'row' });
    if (p.score?.length) { const t = el('button', { type: 'button', textContent: 'Play the tune' }); t.onclick = () => { let i = 0; const next = () => { if (i >= p.score.length) { stop(); return; } const [n, d] = p.score[i++]; n == null ? stop() : play(String(n)); this.tune = setTimeout(next, d * 1000); }; clearTimeout(this.tune); next(); }; row.append(t); }
    const s = el('button', { type: 'button', textContent: 'Stop blowing' }); s.onclick = () => { clearTimeout(this.tune); stop(); }; row.append(s); box.append(el('h3', { textContent: 'Notes' }), keys, row);
  }
}

// The figures sit in one line above the graphs and are written with every picture.
const NOTES = ['C', 'C♯', 'D', 'D♯', 'E', 'F', 'F♯', 'G', 'G♯', 'A', 'A♯', 'B'];
export class Figures {
  constructor(root) {
    const F = [['Speed', 'rpm', 'Engine speed'], ['Torque', 'Nm', 'Torque at the crankshaft, averaged over a cycle'], ['Power', 'kW', 'Power at the crankshaft'], ['Filling', '%', 'Volumetric efficiency: air trapped, compared with a cylinder full of outside air'], ['Peak pressure', 'bar', 'Highest pressure in a cylinder during the last cycle'], ['BMEP', 'bar', 'Brake mean effective pressure: torque per displacement, for comparing engines of any size'], ['Ignition', '°', 'Ignition before top dead centre'], ['Fuel', 'g/kWh', 'Fuel burned per kilowatt-hour of work']];
    this.n = F.map(([label, unit, help]) => { const n = el('b'), d = el('div', {}, el('span', {}, n, el('small', { textContent: unit })), el('i', { textContent: label })); tip(d, help); root.append(d); return n; }); this.warn = el('div', { className: 'alarm', hidden: true }); this.tone = ['', ''].map(() => el('b')); this.tuner = el('div', { hidden: true, className: 'tuner' }, el('span', {}, this.tone[0], this.tone[1]), el('i', { textContent: 'Pitch' })); tip(this.tuner, 'Pitch of what you hear', 'The nearest note, and how far away it is: 100 cents are a semitone. A4 is 440 Hz.'); root.append(this.warn, this.tuner); this.root = root; this.us = recall('imperial', false); this.units();
  }
  show(v) {
    const [rpm, torque, power, ve, pmax, bmep, spark, bsfc, misfires, knock] = v, n = this.n, U = this.us, P = U ? 6894.757 : 1e5, f = (x) => (x == null ? '–' : num(x)); if (!this.shown) this.reveal(true);
    say(n[0], num(Math.round(rpm))); say(n[1], torque == null ? '–' : num(torque * (U ? 0.737562 : 1))); say(n[2], power == null ? '–' : num(power / (U ? 745.69987 : 1000))); say(n[3], ve == null ? '–' : num(ve * 100)); say(n[4], pmax == null ? '–' : num(pmax / P)); say(n[5], bmep == null ? '–' : num(bmep / P)); say(n[6], f(spark)); say(n[7], bsfc == null || bsfc > 3000 ? '–' : U ? num(bsfc / 608.2774) : num(Math.round(bsfc)));
    const w = misfires ? (ve != null && ve < 0.12 && bmep < 0 ? 'Coasting: too little air to burn' : `${misfires} cylinder${misfires > 1 ? 's' : ''} misfiring`) : knock >= 1.15 ? 'Knocking' : ''; if (this.warn.hidden !== !w) this.warn.hidden = !w; say(this.warn, w);
  }
  hide() { this.reveal(false); }
  reveal(on) { this.shown = on; for (const n of this.n) n.closest('div').hidden = !on; if (!on) this.warn.hidden = true; if (on) this.tuner.hidden = true; }
  units() { const L = this.us ? [null, 'lb-ft', 'hp', null, 'psi', 'psi', null, 'lb/hp h'] : [null, 'Nm', 'kW', null, 'bar', 'bar', null, 'g/kWh']; L.forEach((u, i) => { if (u) say(this.n[i].nextSibling, u); }); this.reveal(!!this.shown); }
  imperial(v) { this.us = v; keep('imperial', v); this.units(); }
  pitch(f) { if (this.shown) return; this.tuner.hidden = false; if (!f) { say(this.tone[0], '–'); say(this.tone[1], ''); return; } const m = 69 + 12 * Math.log2(f / 440), k = Math.round(m), c = Math.round((m - k) * 100); say(this.tone[0], `${NOTES[((k % 12) + 12) % 12]}${Math.floor(k / 12) - 1}`); say(this.tone[1], ` ${c > 0 ? '+' : c < 0 ? '−' : ''}${Math.abs(c)} cents, ${f.toFixed(1)} Hz`); }
}
export { $ };
