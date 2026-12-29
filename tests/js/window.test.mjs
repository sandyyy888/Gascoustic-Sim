// The document behind the drawing board, without a browser: units, connecting, docking, undo, copies.
import assert from 'node:assert/strict';
import test from 'node:test';
import { execFileSync } from 'node:child_process';
import { Doc, judge } from '../../src/gascoustic/gui/static/model.js';
import { evaluate, parse, setUnits, show, store } from '../../src/gascoustic/gui/static/units.js';
import { toLocal, toWorld } from '../../src/gascoustic/gui/static/route.js';

const root = new URL('../../src', import.meta.url).pathname, lib = JSON.parse(execFileSync(process.env.PYTHON || 'python3', ['-c', 'import json; from gascoustic.parts.library import export; print(json.dumps(export()))'], { env: { ...process.env, PYTHONPATH: root }, maxBuffer: 1 << 26 }));
setUnits(lib.units);
const fresh = () => { const d = new Doc(); d.lib = lib; return d; };

test('quantities are read and written like in the files', () => {
  assert.ok(Math.abs(parse('3.4 in', 'length', 'mm').si - 0.08636) < 1e-9); assert.equal(parse('90', 'length', 'mm').si, 0.09); assert.equal(parse('90 °C', 'temperature').si, 363.15); assert.equal(store(0.0862, 'length', 'mm'), '86.2 mm'); assert.equal(show(363.15, 'temperature', 'degC'), '90');
  assert.throws(() => parse('3 lb', 'length', 'mm'), /not a unit/); assert.equal(evaluate('a*2+max(1,3)**2', { a: 2 }), 13); assert.throws(() => evaluate('constructor(1)', {})); assert.throws(() => evaluate('toString', {}));
});
test('turning and mirroring is reversible', () => { for (const turn of [0, 90, 180, 270]) for (const flip of [false, true]) { const p = { at: [30, -20], turn, flip }, [x, y] = toLocal(p, ...toWorld(p, 7, 11)); assert.ok(Math.abs(x - 7) + Math.abs(y - 11) < 1e-9); } });
test('only ports of the same kind can be joined, and the reason is given', () => {
  const d = fresh(); d.edit('a', () => { d.add('crankshaft', [0, 0]); d.add('absorber', [300, 0]); d.add('dyno', [200, 100]); }); const no = judge(d, { part: 'crank1', port: 'out' }, { part: 'muffler1', port: 'in' }); assert.equal(no.ok, false); assert.match(no.why, /shaft cannot be joined to a gas port/); assert.equal(judge(d, { part: 'crank1', port: 'out' }, { part: 'dyno1', port: 'shaft' }).how, 'shaft');
});
test('a docked valve follows its cylinder, also when that is turned', () => {
  const d = fresh(); d.edit('a', (m) => { d.add('cylinder', [100, 100]); d.add('valve', [0, 0]); m.links.push(['iv1.seat', 'cyl1.head:0.2']); }); const on = () => { const a = d.where('iv1.seat'), b = d.where('cyl1.head:0.2'); return Math.hypot(a.x - b.x, a.y - b.y); }; assert.ok(on() < 0.02);
  d.edit('b', (m) => { m.parts.cyl1.at = [500, 40]; m.parts.cyl1.turn = 90; }); assert.ok(on() < 0.02); assert.equal(d.model.parts.iv1.turn, 90);
});
test('undo returns exactly, moving does not ask for a rebuild, a new length does', () => {
  const d = fresh(), seen = []; d.on('change', (c) => seen.push(c.drawing)); d.edit('a', (m) => { d.add('absorber', [0, 0]); m.pipes.p1 = { from: 'muffler1.out', to: [300, 0], length: '1 m', diameter: '50 mm' }; }); const was = JSON.stringify(d.model); d.edit('move', (m) => { m.parts.muffler1.at = [50, 0]; }); d.edit('length', (m) => { m.pipes.p1.length = '2 m'; }); assert.deepEqual(seen, [false, true, false]); d.undo(); d.undo(); assert.equal(JSON.stringify(d.model), was);
});
test('a copy gets new names, keeps its inner links and the crankshaft', () => {
  const d = fresh(); d.edit('a', (m) => { d.add('cylinder', [0, 0]); d.add('crankshaft', [0, 200]); d.add('valve', [0, 0]); m.links.push(['iv1.seat', 'cyl1.head:0.2'], ['cyl1.crank', 'crank1.pins:0.5']); }); let ids; d.edit('b', () => { ids = d.insert(d.extract(new Set(['cyl1'])), 0, 300); }); assert.deepEqual([...ids].sort(), ['cyl2', 'iv2']); assert.ok(d.model.links.some((l) => l[0] === 'iv2.seat' && l[1].startsWith('cyl2.head'))); assert.ok(d.model.links.some((l) => l[0] === 'cyl2.crank' && l[1].startsWith('crank1.pins')));
});
test('renaming reaches pipes, links and probes; deleting leaves an open pipe end', () => {
  const d = fresh(); d.edit('a', (m) => { d.add('absorber', [0, 0]); d.add('catalyst', [300, 0]); m.pipes.p1 = { from: 'muffler1.out', to: 'cat1.in' }; m.probes.push({ id: 'x', part: 'cat1', quantity: 'pressure' }); }); d.edit('b', () => d.rename('cat1', 'kat')); assert.equal(d.model.pipes.p1.to, 'kat.in'); assert.equal(d.model.probes[0].part, 'kat'); d.edit('c', () => { d.remove(['kat']); }); assert.ok(Array.isArray(d.model.pipes.p1.to)); assert.equal(d.model.probes.length, 0);
});
