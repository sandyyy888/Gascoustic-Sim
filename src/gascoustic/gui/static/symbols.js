// A drawing for every part, in the style of an engineering drawing. Two layers: `gas` holds what lives
// (coloured gas, moving metal), `art` the outlines that stay. Origin in the middle, y points down.
import { MAPS } from './palette.js';

export const DARK = { line: '#b6c0c4', soft: '#7d888c', metal: '#596368', metal2: '#3b4347', light: '#98a3a7', ink: '#e6eaea', gas: '#4c5357', field: '#24282b' };
export const LIGHT = { line: '#343b3e', soft: '#80898c', metal: '#aab3b4', metal2: '#d5dbda', light: '#eef1f0', ink: '#16191a', gas: '#c3cbca', field: '#e2e5e5' };
const TAU = Math.PI * 2, RAD = Math.PI / 180;

const line = (g, ...p) => { g.beginPath(); g.moveTo(p[0], p[1]); for (let i = 2; i < p.length; i += 2) g.lineTo(p[i], p[i + 1]); g.stroke(); };
const shape = (g, ...p) => { g.beginPath(); g.moveTo(p[0], p[1]); for (let i = 2; i < p.length; i += 2) g.lineTo(p[i], p[i + 1]); g.closePath(); };
const both = (g) => { g.fill(); g.stroke(); };
const rect = (g, x, y, w, h, r = 0) => { g.beginPath(); r ? g.roundRect(x, y, w, h, r) : g.rect(x, y, w, h); };
const ring = (g, x, y, r) => { g.beginPath(); g.arc(x, y, r, 0, TAU); };
const thin = (g, c) => { g.lineWidth = 1.1; g.strokeStyle = c.pen.soft; }, bold = (g, c) => { g.lineWidth = 1.7; g.strokeStyle = c.pen.line; };
const zigzag = (g, x0, x1, y0, y1, n) => { g.beginPath(); for (let i = 0; i <= n; i++) g.lineTo(i % 2 ? x1 : x0, y0 + ((y1 - y0) * i) / n); g.stroke(); };
const tooth = (g, x, y, r, n, d, a = 0) => { g.beginPath(); for (let i = 0; i <= n * 4; i++) { const q = i % 4 < 2 ? r : r - d, b = a + ((i + 0.5) / (n * 4)) * TAU; g.lineTo(x + q * Math.cos(b), y + q * Math.sin(b)); } g.closePath(); };

// pipes that run into a symbol: walls above and below the gas
const duct = (c, g, x0, x1, y, h, role) => c.strip(g, role, x0, y, x1, y, h);
const walls = (g, x0, x1, y, h) => { line(g, x0, y - h, x1, y - h); line(g, x0, y + h, x1, y + h); };
const block = (g, c) => { const { w, h } = c; g.fillStyle = c.pen.metal2; bold(g, c); rect(g, -w / 2 + 1, -h / 2 + 1, w - 2, h - 2, 3); both(g); };
const plug = (g, c, x, y) => { g.fillStyle = c.pen.metal; bold(g, c); rect(g, x - 3, y - 3, 6, 6, 1); both(g); };

export const S = {};
S.cylinder = {
  gas(g, c) {
    const crown = -53 + 39 * (c.piston ?? 0.32), th = (c.angle ?? 62) * RAD, px = Math.sin(th) * 9, py = 62 - Math.cos(th) * 9;
    g.fillStyle = c.pen.metal2; g.fillRect(-36, -58, 72, 100); g.fillStyle = c.gas(); g.fillRect(-36, -59, 72, crown + 59);
    g.fillStyle = c.pen.metal; ring(g, 0, 62, 12); g.fill(); g.strokeStyle = c.pen.light; g.lineWidth = 6; g.lineCap = 'round'; line(g, 0, crown + 15, px, py); g.lineCap = 'butt';
    g.fillStyle = c.pen.field; ring(g, px, py, 2.6); g.fill(); g.fillStyle = c.pen.light; g.strokeStyle = c.pen.metal2; g.lineWidth = 1; rect(g, -35, crown, 70, 25, 2); g.fill(); line(g, -35, crown + 5, 35, crown + 5); line(g, -35, crown + 9.5, 35, crown + 9.5);
    g.fillStyle = c.pen.field; ring(g, 0, crown + 16, 2.4); g.fill();
  },
  art(g, c) { bold(g, c); line(g, -37, 42, -37, -60); line(g, 37, 42, 37, -60); thin(g, c); line(g, -41.5, 24, -41.5, -56); line(g, 41.5, 24, 41.5, -56); line(g, 37, 41, 45, 41); line(g, 37, 49, 45, 49); g.lineWidth = 4; g.strokeStyle = c.pen.line; line(g, -43, -61, 43, -61); },
};
S.opposed_cylinder = {
  gas(g, c) {
    const x = c.piston ?? 0.25, y = c.piston2 ?? x, a = 6 + 40 * x, b = -6 - 40 * y, th = (c.angle ?? 40) * RAD;
    g.fillStyle = c.pen.metal2; g.fillRect(-35, -86, 70, 172); g.fillStyle = c.gas(); g.fillRect(-35, b, 70, a - b);
    for (const [s, crown] of [[1, a], [-1, b]]) { g.fillStyle = c.pen.metal; ring(g, 0, s * 102, 12); g.fill(); g.strokeStyle = c.pen.light; g.lineWidth = 6; line(g, 0, crown + s * 15, Math.sin(th) * 9, s * (102 - Math.cos(th) * 9)); g.fillStyle = c.pen.light; rect(g, -34, s > 0 ? crown : crown - 26, 68, 26, 2); g.fill(); g.strokeStyle = c.pen.metal2; g.lineWidth = 1; line(g, -34, crown + s * 5, 34, crown + s * 5); line(g, -34, crown + s * 9.5, 34, crown + s * 9.5); }
  },
  art(g, c) { bold(g, c); line(g, -36, -86, -36, 86); line(g, 36, -86, 36, 86); thin(g, c); line(g, -41, -60, -41, 60); line(g, 41, -60, 41, 60); },
};
S.rotor = {
  gas(g, c) {
    const R = 46, e = 6.4, th = c.angle ?? 40, H = (b) => [R * Math.cos(b) + e * Math.cos(3 * b), R * Math.sin(b) + e * Math.sin(3 * b)], mid = (-90 + th / 3) * RAD, ex = e * Math.cos((-90 + th) * RAD), ey = e * Math.sin((-90 + th) * RAD);
    for (let f = 0; f < 3; f++) { const m = mid - 120 * f * RAD; g.fillStyle = c.gas(f); g.beginPath(); for (let j = 0; j <= 20; j++) g.lineTo(...H(m + (-60 + 6 * j) * RAD)); g.lineTo(ex, ey); g.fill(); }
    g.fillStyle = c.pen.light; g.beginPath(); for (let j = 0; j < 3; j++) { const b = mid + (60 + 120 * j) * RAD, n = b + 120 * RAD; if (!j) g.moveTo(ex + R * Math.cos(b), ey + R * Math.sin(b)); g.quadraticCurveTo(ex + 0.92 * R * Math.cos(b + 60 * RAD), ey + 0.92 * R * Math.sin(b + 60 * RAD), ex + R * Math.cos(n), ey + R * Math.sin(n)); } g.fill();
    g.fillStyle = c.pen.metal; ring(g, ex, ey, 14); g.fill(); g.fillStyle = c.pen.field; ring(g, 0, 0, 5.5); g.fill();
  },
  art(g, c) { g.lineWidth = 2.4; g.strokeStyle = c.pen.line; g.beginPath(); for (let j = 0; j <= 80; j++) { const b = (j / 80) * TAU; g.lineTo(46 * Math.cos(b) + 6.4 * Math.cos(3 * b), 46 * Math.sin(b) + 6.4 * Math.sin(3 * b)); } g.closePath(); g.stroke(); bold(g, c); walls(g, -60, -46, 20, 6); walls(g, 46, 60, 20, 6); thin(g, c); line(g, 0, 46, 0, 55); },
};
S.crankshaft = {
  gas(g, c) { const a = (c.angle ?? 0) * RAD; for (let i = 0; i < 4; i++) { const x = -34 + 23 * i, y = Math.cos(a + (i === 1 || i === 2 ? Math.PI : 0)) * -9; g.fillStyle = c.pen.metal; rect(g, x - 6, Math.min(-7, y - 6), 3, Math.max(14, Math.abs(y) + 12), 1); g.fill(); rect(g, x + 4, Math.min(-7, y - 6), 3, Math.max(14, Math.abs(y) + 12), 1); g.fill(); g.fillStyle = c.pen.light; g.fillRect(x - 3, y - 4, 7, 8); } },
  art(g, c) { g.fillStyle = c.pen.metal; bold(g, c); for (const x of [-54, -28, -5, 18, 42]) { rect(g, x, -5, x === -54 ? 14 : 13, 10, 1); both(g); } rect(g, 50, -19, 7, 38, 1); both(g); thin(g, c); g.setLineDash([9, 3, 2, 3]); line(g, -60, 0, 60, 0); g.setLineDash([]); },
};
S.camshaft = { art(g, c) { g.fillStyle = c.pen.metal; bold(g, c); tooth(g, -40, 0, 14, 12, 3); both(g); rect(g, -26, -4, 78, 8); both(g); g.fillStyle = c.pen.light; [-14, 6, 24, 42].forEach((x, i) => { const s = i % 2 ? -1 : 1; g.beginPath(); g.moveTo(x - 4, 0); g.quadraticCurveTo(x - 5, s * 9, x, s * 16); g.quadraticCurveTo(x + 5, s * 9, x + 4, 0); g.closePath(); both(g); }); } };
S.spark_plug = { gas(g, c) { if (c.spark) { g.fillStyle = c.pen.ink; ring(g, 0, 19, 4); g.fill(); } }, art(g, c) { g.lineWidth = 1.3; g.strokeStyle = c.pen.line; g.fillStyle = c.pen.light; rect(g, -3, -18, 6, 15, 1.5); both(g); g.lineWidth = 0.8; line(g, -3, -13, 3, -13); line(g, -3, -9, 3, -9); g.lineWidth = 1.3; rect(g, -1.5, -20, 3, 3); both(g); g.fillStyle = c.pen.metal; rect(g, -6.5, -3, 13, 7, 1); both(g); rect(g, -4, 4, 8, 11); both(g); g.lineWidth = 0.8; for (const y of [7, 10, 13]) line(g, -4, y, 4, y - 1); g.lineWidth = 1.3; line(g, 0, 15, 0, 18); line(g, 4, 15, 4, 20, 0, 20); } };
S.injector = { gas(g, c) { if (c.pen === DARK) { g.strokeStyle = c.pen.soft; g.lineWidth = 0.9; for (const x of [-5, 0, 5]) line(g, 0, 21, x, 30); } }, art(g, c) { g.lineWidth = 1.3; g.strokeStyle = c.pen.line; g.fillStyle = c.pen.metal; rect(g, -5, -17, 10, 20, 1.5); both(g); rect(g, 5, -14, 5, 7, 1); both(g); g.fillStyle = c.pen.light; rect(g, -3, 3, 6, 11); both(g); shape(g, -2, 14, 2, 14, 1, 21, -1, 21); both(g); line(g, -4, -20, 4, -20); line(g, 0, -20, 0, -17); } };
S.carburettor = {
  gas(g, c) { g.fillStyle = c.gas(null, 'in'); g.beginPath(); g.moveTo(-30, -11); g.lineTo(-14, -11); g.quadraticCurveTo(0, -4, 14, -11); g.lineTo(30, -11); g.lineTo(30, 11); g.lineTo(14, 11); g.quadraticCurveTo(0, 4, -14, 11); g.lineTo(-30, 11); g.fill(); const a = (1 - (c.lift ?? 0.7)) * 80 * RAD; g.strokeStyle = c.pen.ink; g.lineWidth = 2.4; line(g, 20 - 9 * Math.cos(a), -9 * Math.sin(a), 20 + 9 * Math.cos(a), 9 * Math.sin(a)); },
  art(g, c) { bold(g, c); for (const s of [1, -1]) { g.beginPath(); g.moveTo(-30, s * 12); g.lineTo(-14, s * 12); g.quadraticCurveTo(0, s * 5, 14, s * 12); g.lineTo(30, s * 12); g.stroke(); } g.fillStyle = c.pen.metal2; rect(g, -15, 13, 30, 15, 2); both(g); thin(g, c); line(g, -15, 19, 15, 19); line(g, 0, 13, 0, 3); },
};
S.ecu = { art(g, c) { block(g, c); thin(g, c); for (let i = 0; i < 9; i++) rect(g, -40 + i * 9, 24, 5, 5), g.stroke(); g.lineWidth = 1.5; g.strokeStyle = c.pen.line; line(g, -40, -4, -26, -4, -26, -18, -14, -18, -14, -4, -2, -4); c.text(g, 'ECU', 20, -5, 17); } };

const poppet = (g, c, y) => { g.strokeStyle = c.pen.ink; g.lineWidth = 2; line(g, 0, -20 + y, 0, 20 + y); g.fillStyle = c.pen.ink; shape(g, -12, 22 + y, 12, 22 + y, 3, 17 + y, -3, 17 + y); g.fill(); };
S.valve = {
  gas(g, c) { g.fillStyle = c.gas(null, 'port'); g.beginPath(); g.moveTo(-20, -14); g.lineTo(-6, -14); g.quadraticCurveTo(12, -14, 12, 6); g.lineTo(12, 22); g.lineTo(-12, 22); g.lineTo(-12, 8); g.quadraticCurveTo(-12, -2, -20, -2); g.fill(); poppet(g, c, 7 * (c.lift ?? 0)); },
  art(g, c) { bold(g, c); g.beginPath(); g.moveTo(-20, -15); g.lineTo(-6, -15); g.quadraticCurveTo(13, -15, 13, 6); g.lineTo(13, 21); g.stroke(); g.beginPath(); g.moveTo(-20, -1); g.quadraticCurveTo(-13, -1, -13, 9); g.lineTo(-13, 21); g.stroke(); g.lineWidth = 1.1; zigzag(g, -5, 5, -24, -16, 5); },
};
S.piston_port = { gas(g, c) { g.fillStyle = c.gas(null, 'port'); g.fillRect(-20, -9, 34, 18); const f = c.lift ?? 0.6; g.fillStyle = c.pen.light; g.fillRect(14, -9, 5, 18 * (1 - f)); }, art(g, c) { bold(g, c); walls(g, -20, 13, 0, 10); g.fillStyle = c.pen.metal; rect(g, 13, -21, 7, 11); both(g); rect(g, 13, 10, 7, 11); both(g); thin(g, c); line(g, 13, -3, 20, -3); line(g, 13, 3, 20, 3); } };
S.rotary_valve = { gas(g, c) { duct(c, g, -25, 25, 0, 8, 'in'); const a = (c.angle ?? 25) * RAD; g.fillStyle = c.pen.light; g.beginPath(); g.arc(0, 0, 16, a + 0.5, a + 5.2); g.arc(0, 0, 6, a + 5.2, a + 0.5, true); g.fill(); }, art(g, c) { bold(g, c); walls(g, -25, -16, 0, 9); walls(g, 16, 25, 0, 9); ring(g, 0, 0, 18); g.stroke(); ring(g, 0, 0, 3); g.stroke(); thin(g, c); line(g, 0, 18, 0, 25); } };
S.reed_valve = { gas(g, c) { duct(c, g, -25, 25, 0, 13, 'in'); const o = 9 * (c.lift ?? 0.4); g.strokeStyle = c.pen.ink; g.lineWidth = 2; for (const s of [1, -1]) { g.beginPath(); g.moveTo(-9, s * 12); g.quadraticCurveTo(2, s * (8 + o * 0.2), 11, s * (2 + o)); g.stroke(); } }, art(g, c) { bold(g, c); walls(g, -25, 25, 0, 14); thin(g, c); line(g, -9, -14, 9, -3); line(g, -9, 14, 9, 3); } };
S.throttle = { gas(g, c) { duct(c, g, -25, 25, 0, 13, 'in'); const a = (1 - (c.lift ?? 0.75)) * 82 * RAD, r = 13; g.strokeStyle = c.pen.ink; g.lineWidth = 2.8; line(g, -r * Math.cos(a), -r * Math.sin(a), r * Math.cos(a), r * Math.sin(a)); g.fillStyle = c.pen.field; ring(g, 0, 0, 2.6); g.fill(); g.lineWidth = 1.2; g.stroke(); }, art(g, c) { bold(g, c); walls(g, -25, 25, 0, 14); line(g, -20, -18, -20, -10); line(g, -20, 18, -20, 10); line(g, 20, -18, 20, -10); line(g, 20, 18, 20, 10); thin(g, c); line(g, 0, -25, 0, -14); } };
S.flap = { gas(g, c) { duct(c, g, -25, 25, 4, 11, 'in'); const a = (1 - (c.lift ?? 1)) * 78 * RAD; g.strokeStyle = c.pen.ink; g.lineWidth = 2.8; line(g, -12, -6, -12 + 23 * Math.cos(a), -6 + 21 * Math.sin(a)); }, art(g, c) { bold(g, c); walls(g, -25, 25, 4, 12); g.fillStyle = c.pen.metal; rect(g, -9, -23, 18, 13, 2); both(g); thin(g, c); line(g, 0, -10, 0, -8); } };
S.relief_valve = { gas(g, c) { duct(c, g, -25, 25, 8, 9, 'in'); const y = 8 * (c.lift ?? 0); g.strokeStyle = c.pen.ink; g.lineWidth = 2; line(g, 0, -10 - y, 0, 6 - y); g.fillStyle = c.pen.ink; shape(g, -9, 8 - y, 9, 8 - y, 5, 4 - y, -5, 4 - y); g.fill(); }, art(g, c) { bold(g, c); walls(g, -25, -10, 8, 10); walls(g, 10, 25, 8, 10); line(g, -10, 18, -10, 10, 10, 10, 10, -2); line(g, -10, -2, 10, -2); g.fillStyle = c.pen.metal2; rect(g, -15, -25, 30, 12, 5); both(g); thin(g, c); line(g, -13, -19, 13, -19); zigzag(g, -4, 4, -13, -3, 5); } };

S.junction = { gas(g, c) { g.fillStyle = c.gas(); ring(g, 0, 0, 10); g.fill(); }, art(g, c) { bold(g, c); ring(g, 0, 0, 10); g.stroke(); g.fillStyle = c.pen.line; ring(g, 0, 0, 2.2); g.fill(); } };
S.collector = { gas(g, c) { g.fillStyle = c.gas(); g.beginPath(); g.moveTo(-25, -37); g.bezierCurveTo(-4, -34, 2, -10, 25, -10); g.lineTo(25, 10); g.bezierCurveTo(2, 10, -4, 34, -25, 37); g.fill(); }, art(g, c) { bold(g, c); for (const s of [1, -1]) { g.beginPath(); g.moveTo(-25, s * 38); g.bezierCurveTo(-4, s * 35, 2, s * 11, 25, s * 11); g.stroke(); } line(g, -25, -38, -25, 38); thin(g, c); for (const y of [-19, 0, 19]) { g.beginPath(); g.moveTo(-25, y); g.quadraticCurveTo(-8, y * 0.8, 4, y * 0.2); g.stroke(); } } };
S.x_pipe = { gas(g, c) { g.strokeStyle = c.gas(null, 'in1'); g.lineWidth = 17; for (const s of [1, -1]) { g.beginPath(); g.moveTo(-35, 25 * s); g.bezierCurveTo(-12, 25 * s, -14, 6 * s, 0, 6 * s); g.bezierCurveTo(14, 6 * s, 12, 25 * s, 35, 25 * s); g.stroke(); } }, art(g, c) { bold(g, c); for (const s of [1, -1]) { g.beginPath(); g.moveTo(-35, 34 * s); g.bezierCurveTo(-8, 34 * s, -14, 15 * s, 0, 15 * s); g.bezierCurveTo(14, 15 * s, 8, 34 * s, 35, 34 * s); g.stroke(); g.beginPath(); g.moveTo(-35, 16 * s); g.quadraticCurveTo(-20, 16 * s, -17, 0); g.stroke(); g.beginPath(); g.moveTo(35, 16 * s); g.quadraticCurveTo(20, 16 * s, 17, 0); g.stroke(); } } };
S.volume = { gas(g, c) { const { w, h } = c; g.fillStyle = c.gas(); rect(g, -w / 2 + 1, -h / 2 + 1, w - 2, h - 2, Math.min(w, h) * 0.12); g.fill(); }, art(g, c) { const { w, h } = c, r = Math.min(w, h) * 0.12; bold(g, c); rect(g, -w / 2 + 0.5, -h / 2 + 0.5, w - 1, h - 1, r); g.stroke(); thin(g, c); rect(g, -w / 2 + 4, -h / 2 + 4, w - 8, h - 8, Math.max(r - 3, 1)); g.stroke(); } };
S.orifice = { gas(g, c) { g.fillStyle = c.gas(null, 'in'); g.fillRect(-20, -12, 40, 24); }, art(g, c) { bold(g, c); walls(g, -20, 20, 0, 13); g.fillStyle = c.pen.light; for (const s of [1, -1]) { shape(g, -4, s * 13, -2, s * 4, 5, s * 13); both(g); } } };
S.cap = { gas(g, c) { g.fillStyle = c.gas(null, 'port'); g.fillRect(-12, -9, 14, 18); }, art(g, c) { bold(g, c); walls(g, -12, 3, 0, 10); g.fillStyle = c.pen.metal; rect(g, 2, -14, 6, 28, 1.5); both(g); } };

const cones = (g, c, w, y, n) => { g.beginPath(); g.moveTo(-w, -n); g.lineTo(-w * 0.62, -y); g.lineTo(w * 0.62, -y); g.lineTo(w, -n); g.lineTo(w, n); g.lineTo(w * 0.62, y); g.lineTo(-w * 0.62, y); g.lineTo(-w, n); };
const brick = { gas(g, c) { cones(g, c, 50, 27, 9); g.save(); g.clip(); c.strip(g, 'in', -50, 0, -30, 0, 27); c.strip(g, 'out', 30, 0, 50, 0, 27); c.strip(g, 'core', -31, 0, 31, 0, 27); g.restore(); } };
S.catalyst = { ...brick, art(g, c) { bold(g, c); cones(g, c, 50, 28, 10); g.stroke(); thin(g, c); g.lineWidth = 0.9; for (let y = -22; y <= 22; y += 5.5) line(g, -29, y, 29, y); line(g, -29, -28, -29, 28); line(g, 29, -28, 29, 28); } };
S.filter_dpf = { ...brick, art(g, c) { bold(g, c); cones(g, c, 50, 28, 10); g.stroke(); thin(g, c); g.fillStyle = c.pen.light; let i = 0; for (let y = -28; y < 28; y += 8, i++) { line(g, -29, y, 29, y); g.fillRect(i % 2 ? -29 : 22, y + 1, 7, 6); } line(g, -29, -28, -29, 28); line(g, 29, -28, 29, 28); } };
S.absorber = {
  gas(g, c) { g.save(); rect(g, -62, -27, 124, 54, 8); g.clip(); c.strip(g, 'shell', -62, 0, 62, 0, 28, 0.55); g.restore(); c.strip(g, 'core', -80, 0, 80, 0, 9); },
  art(g, c) { bold(g, c); line(g, -80, -10, -62, -10, -62, -20); line(g, -80, 10, -62, 10, -62, 20); line(g, 80, -10, 62, -10, 62, -20); line(g, 80, 10, 62, 10, 62, 20); rect(g, -62, -28, 124, 56, 8); g.stroke(); g.lineWidth = 1.4; g.setLineDash([3.5, 3]); walls(g, -62, 62, 0, 10); g.setLineDash([]); thin(g, c); g.globalAlpha *= 0.8; for (const s of [1, -1]) for (let x = -54; x < 56; x += 13) { g.beginPath(); g.arc(x, s * 19, 4.6, s > 0 ? 3.4 : 0.3, s > 0 ? 6 : 2.9); g.stroke(); } },
};
S.chamber_muffler = {
  gas(g, c) { g.save(); rect(g, -64, -38, 128, 76, 6); g.clip(); const n = Math.max(1, Math.min(8, Math.round(c.v('chambers') || 1))); for (let i = 0; i < n; i++) c.strip(g, `chamber${i + 1}`, -64 + (128 * i) / n, 0, -64 + (128 * (i + 1)) / n, 0, 39); g.restore(); duct(c, g, -80, -64, 0, 8, 'in'); duct(c, g, 64, 80, 0, 8, 'out'); },
  art(g, c) { const n = Math.max(1, Math.min(8, Math.round(c.v('chambers') || 1))), L = c.v('length') || 0.4, a = Math.min(100 / n, (128 * (c.v('extend_in') || 0)) / L), b = Math.min(100 / n, (128 * (c.v('extend_out') || 0)) / L); bold(g, c); rect(g, -64, -39, 128, 78, 6); g.stroke(); walls(g, -80, -64 + a, 0, 9); walls(g, 64 - b, 80, 0, 9); for (let i = 1; i < n; i++) { const x = -64 + (128 * i) / n; line(g, x, -39, x, -8); line(g, x, 39, x, 8); walls(g, x - 6, x + 6, 0, 8); } },
};
S.box_muffler = {
  gas(g, c) { g.fillStyle = c.gas('shell', 'in'); rect(g, -68, -46, 136, 92, 10); g.fill(); for (const [x, y, id] of [[-1, -20, 'in'], [-1, 25, 'in2'], [1, 20, 'out'], [1, -25, 'out2']]) if (c.used?.(id) ?? id.length < 4) { g.fillStyle = c.gas('shell', id); g.fillRect(x < 0 ? -85 : 68, y - 8, 17, 16); } },
  art(g, c) { bold(g, c); rect(g, -68, -47, 136, 94, 10); g.stroke(); const dep = (k) => Math.min(110, (136 * (c.v(k) || 0)) / (c.v('length') || 0.4)); for (const [x, y, id] of [[-1, -20, 'in'], [-1, 25, 'in2'], [1, 20, 'out'], [1, -25, 'out2']]) if (c.used?.(id) ?? id.length < 4) x < 0 ? walls(g, -85, -68 + (id === 'in' ? dep('in_depth') : 0), y, 9) : walls(g, 68 - (id === 'out' ? dep('out_depth') : 0), 85, y, 9); const n = Math.round(c.v('baffles') || 0); for (let i = 1; i <= n; i++) { const x = -68 + (136 * i) / (n + 1); line(g, x, i % 2 ? -47 : -22, x, i % 2 ? 22 : 47); } thin(g, c); g.globalAlpha *= 0.6; for (let x = -51; x < 68; x += 17) line(g, x, -46, x, 46); for (let y = -29.5; y < 47; y += 17) line(g, -68, y, 68, y); },
};
S.resonator = { gas(g, c) { duct(c, g, -40, 40, 35, 9, 'in'); g.fillStyle = c.gas(null, 'in'); g.fillRect(-7, 6, 14, 21); ring(g, 0, -16, 26); g.fill(); }, art(g, c) { bold(g, c); line(g, -40, 45, 40, 45); line(g, -40, 25, -8, 25, -8, 9); line(g, 40, 25, 8, 25, 8, 9); g.beginPath(); g.arc(0, -16, 27, Math.PI / 2 + 0.3, Math.PI / 2 - 0.3); g.stroke(); } };
S.quarter_wave = { gas(g, c) { duct(c, g, -45, 45, 25, 9, 'in'); c.strip(g, 'tube', -14, 16, -14, -20, 8); c.strip(g, 'tube', -14, -20, 38, -20, 8); }, art(g, c) { bold(g, c); line(g, -45, 35, 45, 35); line(g, -45, 15, -23, 15); line(g, -5, 15, 45, 15); g.beginPath(); g.moveTo(-23, 15); g.lineTo(-23, -18); g.quadraticCurveTo(-23, -29, -12, -29); g.lineTo(39, -29); g.lineTo(39, -11); g.lineTo(-5, -11); g.lineTo(-5, 15); g.stroke(); } };

const wheel = (g, c, r, n, a, s) => { g.strokeStyle = c.pen.light; g.lineWidth = 2; for (let i = 0; i < n; i++) { const b = a + (i / n) * TAU; g.beginPath(); g.moveTo(5 * Math.cos(b), 5 * Math.sin(b)); g.quadraticCurveTo(r * 0.7 * Math.cos(b + 0.25 * s), r * 0.7 * Math.sin(b + 0.25 * s), r * Math.cos(b + 0.6 * s), r * Math.sin(b + 0.6 * s)); g.stroke(); } g.fillStyle = c.pen.light; ring(g, 0, 0, 5.5); g.fill(); };
S.compressor = {
  gas(g, c) { g.fillStyle = c.gas(null, 'out'); g.beginPath(); g.moveTo(-9, -40); g.lineTo(9, -40); g.lineTo(11, -30); g.bezierCurveTo(44, -20, 40, 34, 0, 34); g.bezierCurveTo(-34, 34, -38, -8, -20, -22); g.quadraticCurveTo(-10, -30, -9, -40); g.fill(); g.fillStyle = c.gas(null, 'in'); ring(g, 0, 2, 22); g.fill(); g.fillRect(-40, -8, 22, 16); g.save(); g.translate(0, 2); wheel(g, c, 20, 8, (c.angle ?? 0) * RAD, 1); g.restore(); },
  art(g, c) { bold(g, c); g.beginPath(); g.moveTo(-10, -40); g.quadraticCurveTo(-11, -30, -21, -22); g.bezierCurveTo(-40, -8, -36, 35, 0, 35); g.bezierCurveTo(42, 35, 46, -21, 11, -31); g.lineTo(10, -40); g.stroke(); ring(g, 0, 2, 22.5); g.stroke(); walls(g, -40, -23, 0, 9); g.fillStyle = c.pen.metal; rect(g, 33, -4, 7, 8, 1); both(g); },
};
S.turbine = {
  gas(g, c) { g.fillStyle = c.gas(null, 'in'); g.beginPath(); g.moveTo(-9, -40); g.lineTo(9, -40); g.quadraticCurveTo(10, -30, 20, -22); g.bezierCurveTo(38, -8, 34, 34, 0, 34); g.bezierCurveTo(-40, 34, -44, -20, -11, -30); g.fill(); g.fillStyle = c.gas(null, 'out'); ring(g, 0, 2, 22); g.fill(); g.fillRect(18, -9, 22, 18); g.save(); g.translate(0, 2); wheel(g, c, 20, 10, (c.angle ?? 10) * RAD, -1); g.restore(); },
  art(g, c) { bold(g, c); g.beginPath(); g.moveTo(10, -40); g.quadraticCurveTo(11, -30, 21, -22); g.bezierCurveTo(40, -8, 36, 35, 0, 35); g.bezierCurveTo(-42, 35, -46, -21, -11, -31); g.lineTo(-10, -40); g.stroke(); ring(g, 0, 2, 22.5); g.stroke(); walls(g, 23, 40, 0, 10); g.fillStyle = c.pen.metal; rect(g, -40, -4, 7, 8, 1); both(g); },
};
S.blower = {
  gas(g, c) { for (const [q, y] of [['in', -24], ['out', 0]]) { g.save(); rect(g, -45, y, 90, 24); g.clip(); g.fillStyle = c.gas(null, q); g.fillRect(-24, -24, 48, 48); ring(g, -17, 0, 23.5); g.fill(); ring(g, 17, 0, 23.5); g.fill(); g.restore(); } g.fillStyle = c.gas(null, 'in'); g.fillRect(-13, -35, 26, 12); g.fillStyle = c.gas(null, 'out'); g.fillRect(-13, 23, 26, 12); const a = (c.angle ?? 20) * RAD; g.fillStyle = c.pen.light; g.strokeStyle = c.pen.metal2; g.lineWidth = 1; for (const [x, s] of [[-16, 1], [16, -1]]) { g.beginPath(); for (let i = 0; i <= 60; i++) { const b = (i / 60) * TAU, r = 14 + 6.5 * Math.cos(3 * (b - s * a + (s > 0 ? 0 : 0.52))); g.lineTo(x + r * Math.cos(b), r * Math.sin(b)); } g.closePath(); both(g); g.fillStyle = c.pen.field; ring(g, x, 0, 2.5); g.fill(); g.fillStyle = c.pen.light; } },
  art(g, c) { bold(g, c); g.beginPath(); g.moveTo(-13, -35); g.lineTo(-13, -24); g.lineTo(-24, -24); g.arc(-17, 0, 24, -1.87, 1.87, true); g.lineTo(-13, 24); g.lineTo(-13, 35); g.moveTo(13, 35); g.lineTo(13, 24); g.lineTo(24, 24); g.arc(17, 0, 24, 1.27, -1.27, true); g.lineTo(13, -24); g.lineTo(13, -35); g.stroke(); plug(g, c, -42, 0); },
};
S.cooler = { gas(g, c) { for (const [x, r] of [[-60, 'in'], [40, 'out']]) { g.fillStyle = c.gas(r, r); rect(g, x, r === 'in' ? -36 : -36, 20, 72, 5); g.fill(); } g.save(); rect(g, -40, -36, 80, 72); g.clip(); c.strip(g, 'core', -40, 0, 40, 0, 37); g.restore(); }, art(g, c) { bold(g, c); rect(g, -60, -37, 20, 74, 5); g.stroke(); rect(g, 40, -37, 20, 74, 5); g.stroke(); line(g, -40, -36, 40, -36); line(g, -40, 36, 40, 36); thin(g, c); for (let i = 0; i < 6; i++) { const y = -30 + i * 12; line(g, -40, y, 40, y); g.lineWidth = 0.8; g.beginPath(); for (let k = 0; k <= 16; k++) g.lineTo(-40 + k * 5, y + (k % 2 ? 10 : 2)); if (i < 5) g.stroke(); g.lineWidth = 1.1; } } };
S.air_filter = { gas(g, c) { g.fillStyle = c.gas(null, 'in'); rect(g, -44, -39, 88, 78, 6); g.fill(); }, art(g, c) { bold(g, c); rect(g, -44, -39, 88, 78, 6); g.stroke(); g.lineWidth = 1.3; g.beginPath(); for (let i = 0; i <= 14; i++) g.lineTo(i % 2 ? 9 : -9, -35 + i * 5); g.stroke(); thin(g, c); line(g, -13, -38, -13, 38); line(g, 13, -38, 13, 38); } };

S.dyno = { gas(g, c) { const a = (c.angle ?? 30) * RAD; g.fillStyle = c.pen.metal; ring(g, 6, 0, 24); g.fill(); g.strokeStyle = c.pen.light; g.lineWidth = 2; for (let i = 0; i < 6; i++) { const b = a + (i / 6) * TAU; line(g, 6 + 8 * Math.cos(b), 8 * Math.sin(b), 6 + 21 * Math.cos(b), 21 * Math.sin(b)); } }, art(g, c) { g.fillStyle = c.pen.metal; bold(g, c); rect(g, -40, -4, 24, 8, 1); both(g); ring(g, 6, 0, 27); g.stroke(); line(g, -14, 34, 26, 34); line(g, -6, 24, -12, 34); line(g, 18, 24, 24, 34); line(g, 33, 0, 39, 0, 39, 20); thin(g, c); ring(g, 39, 24, 3); g.stroke(); } };
S.load = { gas(g, c) { const a = (c.angle ?? 15) * RAD; g.fillStyle = c.pen.light; for (let i = 0; i < 3; i++) { g.save(); g.translate(8, 0); g.rotate(a + (i / 3) * TAU); g.beginPath(); g.moveTo(3, -3); g.bezierCurveTo(12, -14, 26, -10, 26, -2); g.bezierCurveTo(20, 4, 10, 3, 3, 3); g.fill(); g.restore(); } g.fillStyle = c.pen.metal; ring(g, 8, 0, 5); g.fill(); }, art(g, c) { g.fillStyle = c.pen.metal; bold(g, c); rect(g, -35, -4, 34, 8, 1); both(g); thin(g, c); ring(g, 8, 0, 27); g.stroke(); } };
S.flywheel = { art(g, c) { g.fillStyle = c.pen.metal; bold(g, c); rect(g, -30, -4, 60, 8, 1); both(g); g.fillStyle = c.pen.light; rect(g, -8, -33, 16, 66, 2); both(g); thin(g, c); line(g, -8, -22, 8, -22); line(g, -8, 22, 8, 22); for (let y = -30; y < 33; y += 5) line(g, 8, y, 11, y); } };
S.gear = { gas(g, c) { const a = (c.angle ?? 0) * RAD; g.fillStyle = c.pen.metal; g.strokeStyle = c.pen.light; g.lineWidth = 1.2; tooth(g, -10, -20, 17, 14, 3, a); both(g); tooth(g, 10, 17, 21, 18, 3, -a * 0.8 + 0.1); both(g); }, art(g, c) { bold(g, c); g.fillStyle = c.pen.light; ring(g, -10, -20, 4); both(g); ring(g, 10, 17, 4); both(g); line(g, -30, -20, -14, -20); line(g, 14, 20, 30, 20); } };
S.clutch = { gas(g, c) { const o = 5 * (1 - (c.lift ?? 1)); g.fillStyle = c.pen.light; rect(g, -7 - o, -24, 6, 48, 1); g.fill(); rect(g, 1 + o, -24, 6, 48, 1); g.fill(); }, art(g, c) { bold(g, c); g.fillStyle = c.pen.metal; rect(g, -25, -4, 13, 8, 1); both(g); rect(g, 12, -4, 13, 8, 1); both(g); thin(g, c); line(g, 0, -30, 0, -26); rect(g, -13, -26, 26, 52, 3); g.stroke(); } };
S.vehicle = { gas(g, c) { const a = (c.angle ?? 0) * 0.1 * RAD; g.fillStyle = c.pen.light; for (const x of [-24, 34]) { ring(g, x, 21, 10); g.fill(); g.strokeStyle = c.pen.metal2; g.lineWidth = 1.5; for (let i = 0; i < 3; i++) { const b = a + (i / 3) * Math.PI; line(g, x - 6 * Math.cos(b), 21 - 6 * Math.sin(b), x + 6 * Math.cos(b), 21 + 6 * Math.sin(b)); } } }, art(g, c) { g.fillStyle = c.pen.metal2; bold(g, c); g.beginPath(); g.moveTo(-50, 20); g.lineTo(-50, 4); g.quadraticCurveTo(-46, -4, -26, -6); g.quadraticCurveTo(-10, -26, 8, -26); g.quadraticCurveTo(30, -26, 40, -5); g.quadraticCurveTo(58, -3, 57, 9); g.lineTo(56, 20); g.lineTo(46, 20); g.arc(34, 21, 12, -0.1, Math.PI + 0.1, true); g.lineTo(-12, 20); g.arc(-24, 21, 12, -0.1, Math.PI + 0.1, true); g.closePath(); both(g); thin(g, c); line(g, -18, -7, 5, -7, 5, -21); line(g, 10, -21, 10, -7, 32, -7); line(g, -60, 0, -50, 0); } };
S.motor = { art(g, c) { g.fillStyle = c.pen.metal2; bold(g, c); rect(g, -20, -29, 52, 56, 5); both(g); g.fillStyle = c.pen.metal; rect(g, -35, -4, 15, 8, 1); both(g); thin(g, c); for (let y = -22; y <= 20; y += 7) line(g, -13, y, 25, y); rect(g, -12, 27, 36, 5); g.stroke(); } };

S.knob = { gas(g, c) { const a = (-225 + 270 * Math.max(0, Math.min(1, c.level ?? 0.5))) * RAD; g.strokeStyle = c.pen.ink; g.lineWidth = 2.4; line(g, -6 + 3 * Math.cos(a), 3 * Math.sin(a), -6 + 13 * Math.cos(a), 13 * Math.sin(a)); }, art(g, c) { bold(g, c); ring(g, -6, 0, 16); g.stroke(); thin(g, c); for (let i = 0; i <= 6; i++) { const a = (-225 + 45 * i) * RAD; line(g, -6 + 18 * Math.cos(a), 18 * Math.sin(a), -6 + 20 * Math.cos(a), 20 * Math.sin(a)); } line(g, 10, 0, 30, 0); } };
S.sensor = { art(g, c) { g.fillStyle = c.pen.metal2; bold(g, c); ring(g, 0, -4, 13); both(g); g.lineWidth = 1.4; line(g, 0, 9, 0, 20); line(g, -3, 13, 3, 13); g.beginPath(); g.moveTo(-8, -4); g.bezierCurveTo(-4, -14, 0, 6, 8, -6); g.stroke(); thin(g, c); line(g, 13, 0, 20, 0); } };
const graph = (g, c, ...p) => { block(g, c); thin(g, c); const { w, h } = c, x = -w / 2 + 13, y = h / 2 - 12; line(g, x, -h / 2 + 9, x, y, w / 2 - 9, y); g.lineWidth = 1.7; g.strokeStyle = c.pen.ink; g.beginPath(); for (let i = 0; i < p.length; i += 2) g.lineTo(x + p[i] * (w - 24), y - p[i + 1] * (h - 24)); g.stroke(); };
S.pid = { art(g, c) { graph(g, c, 0, 0, 0.1, 0, 0.22, 0.75, 0.34, 1, 0.46, 0.84, 0.6, 0.66, 0.75, 0.74, 1, 0.72); } };
S.lookup = { art(g, c) { graph(g, c, 0, 0.1, 0.2, 0.18, 0.42, 0.55, 0.65, 0.85, 1, 0.92); } };
S.math = { art(g, c) { block(g, c); c.text(g, 'f(a, b)', 0, 0, 17); } };
S.relay = { art(g, c) { block(g, c); g.lineWidth = 1.7; g.strokeStyle = c.pen.ink; line(g, -20, 10, 8, 10, 8, -10, 20, -10); line(g, -8, 10, -8, -10, 8, -10); } };
S.generator = { art(g, c) { block(g, c); g.lineWidth = 1.7; g.strokeStyle = c.pen.ink; g.beginPath(); for (let i = 0; i <= 40; i++) g.lineTo(-24 + i * 1.2, -11 * Math.sin((i / 40) * TAU)); g.stroke(); } };
S.delay = { art(g, c) { graph(g, c, 0, 0, 0.2, 0, 0.3, 0.45, 0.45, 0.75, 0.7, 0.93, 1, 0.98); } };

S.mouth_hole = { gas(g, c) { g.fillStyle = c.gas(null, 'bore'); g.fillRect(-10, 6, 20, 19); g.strokeStyle = c.pen.ink; g.globalAlpha *= 0.35 + 0.65 * Math.min(1, c.v('blow') ?? 1); g.lineWidth = 3; line(g, -28, -20, 9, 3); }, art(g, c) { bold(g, c); line(g, -30, 6, -10, 6, -10, 25); g.fillStyle = c.pen.light; shape(g, 10, 5, 30, 0, 30, 12, 10, 25); both(g); } };
S.reed_mouth = { gas(g, c) { g.fillStyle = c.gas(null, 'bore'); shape(g, -26, 4, 6, -9, 35, -9, 35, 9, -26, 9); g.fill(); }, art(g, c) { bold(g, c); line(g, 35, -10, 6, -10, -30, 5); line(g, 35, 10, -4, 10); g.lineWidth = 3; g.strokeStyle = c.pen.light; line(g, -30, 9, 2, 13); thin(g, c); line(g, -2, 10, -2, 17); line(g, 6, 10, 6, 17); } };
S.lips = { gas(g, c) { g.fillStyle = c.gas(null, 'bore'); g.beginPath(); g.moveTo(-18, -15); g.quadraticCurveTo(6, -14, 12, -4); g.lineTo(35, -5); g.lineTo(35, 5); g.lineTo(12, 4); g.quadraticCurveTo(6, 14, -18, 15); g.fill(); }, art(g, c) { bold(g, c); for (const s of [1, -1]) { g.beginPath(); g.moveTo(-18, s * 20); g.lineTo(-18, s * 15); g.quadraticCurveTo(6, s * 14, 12, s * 4); g.lineTo(35, s * 6); g.stroke(); g.fillStyle = c.pen.light; g.beginPath(); g.ellipse(-25, s * 7, 7, 5.5, 0, 0, TAU); both(g); } } };
S.tone_hole = { gas(g, c) { const o = c.v('open') ?? 1; g.fillStyle = c.gas(null, 'bore'); g.fillRect(-7, -4, 14, 21); if (o < 0.5) { g.fillStyle = c.pen.light; g.beginPath(); g.ellipse(0, -7, 11, 5, 0, 0, TAU); g.fill(); } }, art(g, c) { bold(g, c); line(g, -8, 17, -8, -4); line(g, 8, 17, 8, -4); g.beginPath(); g.ellipse(0, -5, 8, 3, 0, 0, TAU); g.stroke(); } };

S.open_air = { art(g, c) { bold(g, c); walls(g, -25, -14, 0, 9); thin(g, c); g.lineWidth = 1.5; for (const r of [12, 22, 32]) { g.beginPath(); g.arc(-12, 0, r, -0.85, 0.85); g.stroke(); } } };
S.supply = { gas(g, c) { g.fillStyle = c.gas(null, 'port'); g.beginPath(); g.roundRect(-22, -21, 34, 46, 14); g.fill(); g.fillRect(8, -6, 22, 12); }, art(g, c) { bold(g, c); g.beginPath(); g.roundRect(-23, -22, 36, 48, 14); g.stroke(); walls(g, 13, 30, 0, 7); g.lineWidth = 2; line(g, -12, 2, 4, 2); line(g, -1, -4, 5, 2, -1, 8); thin(g, c); line(g, 0, -30, 0, -22); } };
S.speaker = { gas(g, c) { g.fillStyle = c.gas(null, 'port'); shape(g, -2, -11, 14, -25, 14, 25, -2, 11); g.fill(); g.fillRect(14, -8, 16, 16); }, art(g, c) { bold(g, c); g.fillStyle = c.pen.metal; rect(g, -24, -13, 14, 26, 1); both(g); g.fillStyle = c.pen.metal2; rect(g, -10, -8, 8, 16); both(g); line(g, -2, -11, 14, -26, 14, -9, 30, -9); line(g, -2, 11, 14, 26, 14, 9, 30, 9); } };
S.microphone = { art(g, c) { bold(g, c); g.fillStyle = c.pen.metal; rect(g, -6, -18, 12, 21, 6); both(g); thin(g, c); line(g, -6, -11, 6, -11); line(g, -6, -6, 6, -6); g.lineWidth = 1.5; g.strokeStyle = c.pen.line; g.beginPath(); g.arc(0, -3, 11, 0.1, Math.PI - 0.1); g.stroke(); line(g, 0, 8, 0, 16); line(g, -7, 17, 7, 17); } };
S.probe = { art(g, c) { bold(g, c); g.fillStyle = c.pen.metal2; ring(g, 0, -4, 10); both(g); line(g, 0, 6, 0, 15); g.fillStyle = c.pen.ink; ring(g, 0, 14, 1.8); g.fill(); g.lineWidth = 1.5; g.beginPath(); g.moveTo(-6, -4); g.lineTo(-2, -4); g.lineTo(0, -9); g.lineTo(2, 0); g.lineTo(4, -4); g.lineTo(6, -4); g.stroke(); } };
S.pipe = { gas(g, c) { g.strokeStyle = c.pen.gas; g.lineWidth = 13; g.beginPath(); g.moveTo(-40, 14); g.lineTo(-12, 14); g.quadraticCurveTo(2, 14, 2, 0); g.quadraticCurveTo(2, -14, 16, -14); g.lineTo(40, -14); g.stroke(); }, art(g, c) { bold(g, c); for (const d of [7, -7]) { g.beginPath(); g.moveTo(-40, 14 + d); g.lineTo(-12, 14 + d); g.quadraticCurveTo(2 + d, 14 + d, 2 + d, 0); g.quadraticCurveTo(2 + d, -14 + d, 16 + d * 0.6, -14 + d); g.lineTo(40, -14 + d); g.stroke(); } } };
const UNKNOWN = { art(g, c) { block(g, c); c.text(g, '?', 0, 0, 24); } };
export const symbol = (id) => S[id] || UNKNOWN;

// What a symbol may ask for while it is drawn. `live` answers with colours of the running gas.
export function context(type, p, pen, live, values) {
  const [w, h] = (type.resizable && p?.size) || type.size;
  return {
    w, h, pen, live, turn: p?.turn || 0, flip: !!p?.flip,
    v: (k) => (values ? values(k) : type.params?.find((q) => q.id === k)?.default),
    gas: (role, port) => live?.colour?.(role, port) || pen.gas,
    strip(g, role, x0, y0, x1, y1, half, alpha = 1) { // gas along a line, one colour per cell
      const n = live?.cells?.(role) || 0, L = Math.hypot(x1 - x0, y1 - y0), m = n ? Math.max(1, Math.min(n, Math.round(L / 5))) : 1, ux = (x1 - x0) / L, uy = (y1 - y0) / L, old = g.globalAlpha; g.globalAlpha = old * alpha;
      for (let i = 0; i < m; i++) { const a = (i / m) * L, b = ((i + 1) / m) * L + (i < m - 1 ? 0.6 : 0); g.fillStyle = n ? live.cell(role, (i + 0.5) / m) : live?.colour?.(role, null) || pen.gas; shape(g, x0 + ux * a - uy * half, y0 + uy * a + ux * half, x0 + ux * b - uy * half, y0 + uy * b + ux * half, x0 + ux * b + uy * half, y0 + uy * b - ux * half, x0 + ux * a + uy * half, y0 + uy * a - ux * half); g.fill(); } g.globalAlpha = old;
    },
    text(g, t, x, y, size) { g.save(); g.translate(x, y); if (this.flip) g.scale(-1, 1); g.rotate((-this.turn * RAD) * 1); g.fillStyle = pen.line; g.font = `600 ${size}px "Barlow SC", "Arial Narrow", sans-serif`; g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillText(t, 0, 1); g.restore(); },
  };
}
export function paint(g, id, c, layer) { // layer: 'gas', 'art' or both
  const s = symbol(id); g.lineJoin = 'round'; g.lineCap = 'butt';
  if (layer !== 'art' && s.gas) { g.save(); s.gas(g, c); g.restore(); } if (layer !== 'gas' && s.art) { g.save(); s.art(g, c); g.restore(); }
}
// Small picture for lists, on a light ground.
export function icon(canvas, type, w, h, pen = LIGHT) {
  const d = Math.min(window.devicePixelRatio || 1, 2.5); canvas.width = w * d; canvas.height = h * d; canvas.style.width = `${w}px`; canvas.style.height = `${h}px`;
  const g = canvas.getContext('2d'), [a, b] = type.id === 'pipe' ? [92, 50] : type.size, k = Math.min((w - 4) / a, (h - 4) / b, 0.8); g.setTransform(d, 0, 0, d, 0, 0); g.clearRect(0, 0, w, h); g.translate(w / 2, h / 2); g.scale(k, k); const c = context(type, null, pen, null); paint(g, type.id, c); return canvas;
}
export { MAPS };
