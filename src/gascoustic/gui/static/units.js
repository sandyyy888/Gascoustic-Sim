// Quantities as people type them: "86 mm", "3.4 in", "=primary*1.1". The same rules as units.py.
let UNITS = {};
export const setUnits = (u) => { UNITS = u; };

const clean = (u) => u.trim().toLowerCase().replace(/²/g, '2').replace(/³/g, '3').replace(/µ/g, 'u').replace(/·/g, '').replace(/\^/g, '');
const PRETTY = { deg: '°', degC: '°C', degc: '°C', um: 'µm', mm2: 'mm²', cm2: 'cm²', m2: 'm²', in2: 'in²', ft2: 'ft²', cm3: 'cm³', m3: 'm³', kgm2: 'kg m²', gcm2: 'g cm²', 'Pa.s/m2': 'Pa s/m²', cuin: 'in³' };
export const pretty = (u) => PRETTY[u] || PRETTY[(u || '').toLowerCase()] || u || '';

const entry = (dim, unit) => { const t = UNITS[dim]; if (!unit || !t) return null; const f = t[clean(unit)]; return f == null ? null : Array.isArray(f) ? f : [f, 0]; };
export const factor = (dim, unit) => entry(dim, unit) || [1, 0];
export const unitsOf = (dim) => Object.keys(UNITS[dim] || {});

const NUMBER = /^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*(.*?)\s*$/;
const WHAT = { length: 'a length', area: 'an area', volume: 'a volume', pressure: 'a pressure', temperature: 'a temperature', angle: 'an angle', time: 'a time', rpm: 'a speed', mass: 'a mass', number: 'a number', count: 'a whole number' };

// text -> { si, unit }; throws an Error whose message can be shown as it is
export function parse(text, dim, shown = '') {
  if (typeof text === 'number') return { si: text, unit: '' };
  const m = NUMBER.exec(String(text).replace(/(\d),(\d{3})(?!\d)/g, '$1$2').replace(/(\d),(\d)/g, '$1.$2').replace(/−/g, '-'));
  if (!m) throw new Error(`This is not ${WHAT[dim] || 'a number'}. Try something like ${example(dim, shown)}.`);
  const x = +m[1], u = m[2];
  if (dim === 'count') { if (u || !Number.isInteger(x)) throw new Error('A whole number is needed here.'); return { si: x, unit: '' }; }
  if (!u) { const [k, o] = factor(dim, shown); return { si: x * k + o, unit: shown }; }
  const f = entry(dim, u);
  if (!f) { if (clean(u) === clean(shown)) return { si: x, unit: shown }; const known = unitsOf(dim).slice(0, 7).map(pretty); throw new Error(known.length ? `“${u}” is not a unit for ${WHAT[dim] || 'this'}. Known: ${known.join(', ')}.` : `“${u}” does not belong here, only a number.`); }
  return { si: x * f[0] + f[1], unit: u };
}
const example = (dim, shown) => (dim === 'length' ? '86 mm or 3.4 in' : dim === 'temperature' ? '90 °C' : dim === 'pressure' ? '1.2 bar' : `12 ${pretty(shown)}`.trim());

export const digits = (x, n = 5) => { if (!isFinite(x)) return '–'; const s = String(+x.toPrecision(n)); return s.includes('e') ? s : s.replace('-', '−'); };
export function show(si, dim, unit, n = 5) { const [k, o] = factor(dim, unit); return digits((si - o) / k, n); }
export const plain = (s) => String(s).replace('−', '-');
export const withUnit = (si, dim, unit, n) => `${show(si, dim, unit, n)}${unit ? (unit === 'deg' ? '' : ' ') + pretty(unit) : ''}`;
export function store(si, dim, unit) { // how a value is written into the model
  if (dim === 'count' || !unit || !entry(dim, unit)) return +si.toPrecision(9);
  const [k, o] = factor(dim, unit); return `${+((si - o) / k).toPrecision(7)} ${unit}`;
}

// any quantity, whatever its dimension ("380 mm" in the list of variables)
export function parseAny(text) {
  if (typeof text === 'number') return text;
  const m = NUMBER.exec(String(text)); if (!m) throw new Error('Write a number with a unit, for example 380 mm.');
  if (!m[2]) return +m[1];
  for (const dim of ['length', ...Object.keys(UNITS)]) { const f = entry(dim, m[2]); if (f) return +m[1] * f[0] + f[1]; }
  throw new Error(`“${m[2]}” is not a unit I know.`);
}

// --- expressions: + - * / ** ( ), a few functions, names of variables -------------------------------------
const FUN = { min: Math.min, max: Math.max, abs: Math.abs, sqrt: Math.sqrt, sin: Math.sin, cos: Math.cos, tan: Math.tan, exp: Math.exp, log: Math.log, clip: (x, a, b) => Math.min(Math.max(x, a), b), step: (x) => (x >= 0 ? 1 : 0), round: Math.round };
export function evaluate(text, vars = {}) {
  const tok = String(text).match(/\d+\.?\d*(?:[eE][-+]?\d+)?|\.\d+|[A-Za-z_]\w*|\*\*|[-+*/(),]|\S/g) || []; let i = 0;
  const fail = (m) => { throw new Error(m); }, next = (t) => (tok[i] === t ? (i++, true) : false);
  const value = () => {
    const t = tok[i++]; if (t == null) fail('The formula ends too early.');
    if (/^[\d.]/.test(t)) return +t;
    if (t === '(') { const v = sum(); if (!next(')')) fail('A closing bracket is missing.'); return v; }
    if (t === '-') return -power(); if (t === '+') return power();
    if (/^[A-Za-z_]/.test(t)) {
      if (tok[i] === '(') { i++; const a = []; if (!next(')')) { do a.push(sum()); while (next(',')); if (!next(')')) fail('A closing bracket is missing.'); } if (!Object.hasOwn(FUN, t)) fail(`There is no function “${t}”.`); return FUN[t](...a); }
      if (t === 'pi') return Math.PI; if (!Object.hasOwn(vars, t)) fail(`There is no variable “${t}”.`); return vars[t];
    }
    return fail(`“${t}” is not understood here.`);
  };
  const power = () => { const a = value(); return next('**') ? a ** power() : a; };
  const product = () => { let a = power(); for (;;) { if (next('*')) a *= power(); else if (next('/')) a /= power(); else return a; } };
  const sum = () => { let a = product(); for (;;) { if (next('+')) a += product(); else if (next('-')) a -= product(); else return a; } };
  const v = sum(); if (i < tok.length) fail(`“${tok[i]}” is not understood here.`); return v;
}
export function variableValues(list) { // name -> SI number; formulas may use the variables above them
  const out = {}; for (const [k, v] of Object.entries(list || {})) { try { out[k] = typeof v === 'string' && v.trim().startsWith('=') ? evaluate(v.trim().slice(1), out) : parseAny(v); } catch { /* shown in the editor of the variables */ } } return out;
}

// SI value of a stored setting, or null when it is empty or wrong
export function valueOf(v, dim, vars, fallback = null) {
  if (v == null || v === '') return fallback;
  try { if (typeof v === 'string' && v.trim().startsWith('=')) return evaluate(v.trim().slice(1), vars); return dim === 'text' || dim === 'choice' ? v : parse(v, dim).si; } catch { return fallback; }
}
