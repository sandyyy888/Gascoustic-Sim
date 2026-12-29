// Probe identity colours: fixed order, checked for colour-blind separation, light and dark steps.
export const PROBE_LIGHT = ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2', '#ec4647'];
export const PROBE_DARK = ['#338ced', '#e76624', '#00a888', '#d28e05', '#e24d8b', '#0aac23', '#9887ef', '#eb6263'];
export const chipInk = (i) => (i === 3 ? '#0b0b0b' : '#ffffff');

const hex = (h) => [1, 3, 5].map((k) => parseInt(h.slice(k, k + 2), 16));
function ramp(stops, n = 256) {
  const out = [];
  for (let i = 0; i < n; i++) {
    const t = (i / (n - 1)) * (stops.length - 1), k = Math.min(Math.floor(t), stops.length - 2), f = t - k;
    const a = hex(stops[k]), b = hex(stops[k + 1]);
    out.push(`rgb(${a.map((v, j) => Math.round(v + (b[j] - v) * f)).join(',')})`);
  }
  return out;
}
const REST = '#4c5357'; // a pipe at rest: neutral steel, only a little lighter than the field
export const MAPS = {
  // diverging: below ambient blue, above ambient red, nothing in the middle
  p: ramp(['#d9eafd', '#84b9f3', '#338ced', '#2a5f98', REST, '#8a4441', '#d8494a', '#f59a90', '#ffe3dc']),
  u: ramp(['#d9eafd', '#84b9f3', '#338ced', '#2a5f98', REST, '#8a4441', '#d8494a', '#f59a90', '#ffe3dc']),
  // sequential heat: cold steel to white hot
  T: ramp([REST, '#7c4a2c', '#c0561d', '#ec7a35', '#ffb27d', '#fff0df']),
  y: ramp([REST, '#5f5a86', '#8172cf', '#a99bf2', '#dcd6ff']),
  // only in 2D: speed without direction, and density edges in black and white like the photographs
  v: ramp([REST, '#2f6f66', '#239b85', '#7fd2be', '#e4f8f2']),
  s: ramp([REST, '#6d777c', '#9aa5a9', '#cdd5d7', '#ffffff']),
};

export function scaleFor(kind, lo, hi, given = '') { // `given`: the unit the server names, for quantities without a rule here
  const m = Math.max(Math.abs(lo), Math.abs(hi));
  switch (kind) {
    case 'pressure': case 'total_pressure': return m >= 6e5 ? { k: 1e-5, o: 0, unit: 'bar' } : { k: 1e-3, o: 0, unit: 'kPa' };
    case 'sound': case 'dynamic_pressure': return m >= 2000 ? { k: 1e-3, o: 0, unit: 'kPa' } : { k: 1, o: 0, unit: 'Pa' };
    case 'temperature': return { k: 1, o: -273.15, unit: '°C' };
    case 'density': return { k: 1, o: 0, unit: 'kg/m³' };
    case 'velocity': case 'velocity_x': case 'velocity_y': case 'sound_speed': return { k: 1, o: 0, unit: 'm/s' };
    case 'mass_flow': return { k: 1e3, o: 0, unit: 'g/s' };
    case 'gas1': case 'gas2': return { k: 100, o: 0, unit: '%' };
    case 'reynolds': return m >= 1e4 ? { k: 1e-3, o: 0, unit: 'thousand' } : { k: 1, o: 0, unit: '' };
    default: return given === 'Pa' ? scaleFor('sound', lo, hi) : given === 'K' ? scaleFor('temperature', lo, hi) : given === 'W' ? (m >= 1000 ? { k: 1e-3, o: 0, unit: 'kW' } : { k: 1, o: 0, unit: 'W' }) : given === 'm' ? { k: 1e3, o: 0, unit: 'mm' } : given === 'm2' || given === 'm²' ? { k: 1e6, o: 0, unit: 'mm²' } : given === 'm3' || given === 'm³' ? { k: 1e6, o: 0, unit: 'cm³' } : given === 'kg/s' ? { k: 1e3, o: 0, unit: 'g/s' } : { k: 1, o: 0, unit: given || '' };
  }
}
export const QUANTITY = {
  pressure: 'Pressure', sound: 'Sound pressure', temperature: 'Temperature', density: 'Density', velocity: 'Velocity', mach: 'Mach number',
  mass_flow: 'Mass flow', total_pressure: 'Total pressure', sound_speed: 'Speed of sound', gas1: 'Gas 1 share', gas2: 'Gas 2 share',
  dynamic_pressure: 'Dynamic pressure', reynolds: 'Reynolds number', velocity_x: 'Velocity, left to right', velocity_y: 'Velocity, upwards',
};
export function num(v) {
  if (v == null || !isFinite(v)) return 'n/a';
  const a = Math.abs(v), d = a >= 1000 ? 0 : a >= 100 ? 0 : a >= 10 ? 1 : a >= 1 ? 2 : a === 0 ? 0 : 3;
  const s = v.toFixed(d);
  return a >= 1000 ? s.replace(/\B(?=(\d{3})+(?!\d))/g, ',') : s;
}
export function ticks(lo, hi, n = 4) {
  const span = hi - lo || 1, raw = span / n, p = 10 ** Math.floor(Math.log10(raw)), q = raw / p;
  const s = (q >= 5 ? 5 : q >= 2 ? 2 : 1) * p, out = [];
  for (let v = Math.ceil(lo / s - 1e-9) * s; v <= hi + s * 1e-9; v += s) out.push(Math.abs(v) < s * 1e-9 ? 0 : v);
  return out;
}
export function tickText(t, all) { // same number of decimals along the whole axis
  const step = all.length > 1 ? Math.abs(all[1] - all[0]) : Math.abs(t) || 1, d = Math.max(0, Math.min(6, -Math.floor(Math.log10(step) + 1e-9)));
  return t.toFixed(d).replace(/\B(?=(\d{3})+(?!\d)(?=\.|$))/g, Math.abs(t) >= 1000 ? ',' : '');
}
export function fit(canvas) { // match the backing store to the displayed size
  const r = canvas.getBoundingClientRect(), d = Math.min(window.devicePixelRatio || 1, 2.5);
  const w = Math.max(1, Math.round(r.width * d)), h = Math.max(1, Math.round(r.height * d));
  if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
  const c = canvas.getContext('2d');
  c.setTransform(d, 0, 0, d, 0, 0);
  return [c, r.width, r.height];
}
export const FONT = '"Barlow SC", "Arial Narrow", sans-serif';
