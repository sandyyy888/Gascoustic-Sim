// Where things are on the drawing: ports of turned and mirrored parts, and the way a pipe takes between them.
export const GRID = 10;
const RAD = Math.PI / 180;

export function toWorld(p, x, y) { // from the symbol's own coordinates to the drawing
  const [ax, ay] = p.at, t = ((p.turn || 0) + 360) % 360, u = p.flip ? -x : x;
  return t === 0 ? [ax + u, ay + y] : t === 90 ? [ax - y, ay + u] : t === 180 ? [ax - u, ay - y] : [ax + y, ay - u];
}
export function toLocal(p, x, y) {
  const dx = x - p.at[0], dy = y - p.at[1], t = ((p.turn || 0) + 360) % 360;
  const [u, v] = t === 0 ? [dx, dy] : t === 90 ? [dy, -dx] : t === 180 ? [-dx, -dy] : [-dy, dx];
  return [p.flip ? -u : u, v];
}
export const direction = (p, d) => { const [x, y] = toWorld({ ...p, at: [0, 0] }, d[0], d[1]); return [x + 0, y + 0]; };
export const sizeOf = (type, p) => (type.resizable && p?.size) || type.size;
export function box(type, p) { // [x0, y0, x1, y1] on the drawing
  const [w, h] = sizeOf(type, p), turned = (p.turn || 0) % 180 !== 0, a = (turned ? h : w) / 2, b = (turned ? w : h) / 2;
  return [p.at[0] - a, p.at[1] - b, p.at[0] + a, p.at[1] + b];
}

// A point on a port that is a line. Returns own coordinates and the outward direction.
export function onStrip(type, p, port, t) {
  if (port.strip === 'edge') { // clockwise from the top left corner
    const [w, h] = sizeOf(type, p), P = 2 * (w + h); let s = (((t % 1) + 1) % 1) * P;
    if (s <= w) return [-w / 2 + s, -h / 2, 0, -1]; s -= w;
    if (s <= h) return [w / 2, -h / 2 + s, 1, 0]; s -= h;
    if (s <= w) return [w / 2 - s, h / 2, 0, 1]; s -= w;
    return [-w / 2, h / 2 - s, -1, 0];
  }
  const [x0, y0, x1, y1] = port.strip, f = Math.max(0, Math.min(1, t)); return [x0 + (x1 - x0) * f, y0 + (y1 - y0) * f, port.dir[0], port.dir[1]];
}
export function nearestOnStrip(type, p, port, x, y) { // drawing coordinates -> position 0..1
  const [u, v] = toLocal(p, x, y);
  if (port.strip === 'edge') {
    const [w, h] = sizeOf(type, p), P = 2 * (w + h), cu = Math.max(-w / 2, Math.min(w / 2, u)), cv = Math.max(-h / 2, Math.min(h / 2, v));
    const c = [[Math.abs(v + h / 2) + Math.abs(u - cu), cu + w / 2], [Math.abs(u - w / 2) + Math.abs(v - cv), w + cv + h / 2], [Math.abs(v - h / 2) + Math.abs(u - cu), w + h + (w / 2 - cu)], [Math.abs(u + w / 2) + Math.abs(v - cv), 2 * w + h + (h / 2 - cv)]];
    return c.reduce((a, b) => (b[0] < a[0] ? b : a))[1] / P;
  }
  const [x0, y0, x1, y1] = port.strip, dx = x1 - x0, dy = y1 - y0; return Math.max(0, Math.min(1, ((u - x0) * dx + (v - y0) * dy) / (dx * dx + dy * dy || 1)));
}

// --- the way of a pipe ---------------------------------------------------------------------------------
// a, b: {x, y, dx, dy}: ends with the direction in which they leave their part (0, 0: any direction).
export function corners(a, b, via = [], opt = {}) {
  const stub = opt.stub ?? 18, out = [[a.x, a.y]], ends = [{ ...a }, ...via.map(([x, y]) => ({ x, y, dx: 0, dy: 0 })), { ...b }];
  let from = ends[0];
  for (let i = 1; i < ends.length; i++) {
    const to = ends[i], path = leg(from, to, stub, i === 1 ? opt.shift : 0, i === 1 ? opt.from : null, i === ends.length - 1 ? opt.to : null); out.push(...path);
    const n = out.length, [px, py] = out[n - 2] || out[0], [qx, qy] = out[n - 1]; // leave a bend point the way the pipe arrived
    from = { x: to.x, y: to.y, dx: Math.sign(Math.round(qx - px)), dy: Math.sign(Math.round(qy - py)), soft: true };
  }
  return tidy(out);
}
// Orthogonal way between two ends, without the first point. `busy1`, `busy2`: directions in which other pipes leave the ends.
function leg(a, b, stub, shift = 0, busy1 = null, busy2 = null) {
  const taken = (L, x, y) => L?.some((d) => d[0] === x && d[1] === y);
  const s = (e) => (e.dx || e.dy ? (e.soft ? 0 : stub) : 0), p = [a.x + a.dx * s(a), a.y + a.dy * s(a)], q = [b.x + b.dx * s(b), b.y + b.dy * s(b)];
  const [px, py] = p, [qx, qy] = q, mx = (px + qx) / 2 + shift, my = (py + qy) / 2 + shift, tries = [];
  const add = (...mid) => tries.push([[a.x, a.y], p, ...mid, q, [b.x, b.y]]);
  if (Math.abs(px - qx) < 0.5 || Math.abs(py - qy) < 0.5) add();
  add([qx, py]); add([px, qy]); add([mx, py], [mx, qy]); add([px, my], [qx, my]);
  for (const o of [40, -40]) { const far = o > 0 ? Math.max(px, qx) + o : Math.min(px, qx) + o, farY = o > 0 ? Math.max(py, qy) + o : Math.min(py, qy) + o; add([far, py], [far, qy]); add([px, farY], [qx, farY]); }
  let best = null, cost = Infinity;
  for (const t of tries) {
    let c = 0, dir = a.dx || a.dy ? [a.dx, a.dy] : null, one = false;
    for (let i = 1; i < t.length; i++) {
      const dx = t[i][0] - t[i - 1][0], dy = t[i][1] - t[i - 1][1], L = Math.abs(dx) + Math.abs(dy); if (L < 0.01) continue;
      const u = [Math.sign(dx), Math.sign(dy)]; c += L; if (!one) { one = true; if (taken(busy1, u[0], u[1])) c += 420; } if (dx && dy) c += 5000;
      if (dir) { const dot = dir[0] * u[0] + dir[1] * u[1]; if (dot < -0.5) c += a.soft && i <= 2 ? 300 : 1200; else if (dot < 0.5) c += 26; }
      dir = u;
    }
    if (dir && taken(busy2, -dir[0] || 0, -dir[1] || 0)) c += 420;
    if (dir && (b.dx || b.dy)) { const dot = dir[0] * -b.dx + dir[1] * -b.dy; if (dot < -0.5) c += 1200; else if (dot < 0.5) c += 26; }
    if (c < cost - 0.01) { cost = c; best = t; }
  }
  return best.slice(1);
}
function tidy(P) { // drop repeated points and points in the middle of a straight line
  const out = [];
  for (const p of P) {
    const n = out.length; if (n && Math.hypot(p[0] - out[n - 1][0], p[1] - out[n - 1][1]) < 0.3) continue;
    if (n > 1) { const [a, b] = [out[n - 2], out[n - 1]], cross = (b[0] - a[0]) * (p[1] - b[1]) - (b[1] - a[1]) * (p[0] - b[0]), dot = (b[0] - a[0]) * (p[0] - b[0]) + (b[1] - a[1]) * (p[1] - b[1]); if (Math.abs(cross) < 0.5 && dot > 0) { out[n - 1] = p; continue; } }
    out.push(p);
  }
  if (out.length === 1) out.push([out[0][0] + 0.01, out[0][1]]);
  return out;
}

// Corner points -> a smooth centre line: arrays x, y, s (length so far) and unit normals.
export function smooth(P, radius = 22) {
  const X = [P[0][0]], Y = [P[0][1]];
  for (let i = 1; i < P.length - 1; i++) {
    const [ax, ay] = P[i - 1], [bx, by] = P[i], [cx, cy] = P[i + 1], la = Math.hypot(ax - bx, ay - by), lc = Math.hypot(cx - bx, cy - by), r = Math.min(radius, la / (i === 1 ? 1.02 : 2), lc / (i === P.length - 2 ? 1.02 : 2));
    const ux = (ax - bx) / la, uy = (ay - by) / la, vx = (cx - bx) / lc, vy = (cy - by) / lc; if (Math.abs(ux * vy - uy * vx) < 0.02) { X.push(bx); Y.push(by); continue; }
    for (let k = 0; k <= 8; k++) { const t = k / 8, a = (1 - t) ** 2, b = 2 * t * (1 - t) * 1.0, c = t * t; X.push(a * (bx + ux * r) + b * bx + c * (bx + vx * r)); Y.push(a * (by + uy * r) + b * by + c * (by + vy * r)); }
  }
  X.push(P[P.length - 1][0]); Y.push(P[P.length - 1][1]);
  const S = [0]; for (let i = 1; i < X.length; i++) S.push(S[i - 1] + Math.hypot(X[i] - X[i - 1], Y[i] - Y[i - 1]));
  return { x: X, y: Y, s: S, length: S[S.length - 1] || 1e-6, corners: P };
}
export function pointAt(r, s) { // place and direction at a length along the line
  const { s: S, x, y } = r; let a = 0, b = S.length - 1; while (b - a > 1) { const m = (a + b) >> 1; if (S[m] <= s) a = m; else b = m; }
  const L = S[b] - S[a] || 1, f = Math.max(0, Math.min(1, (s - S[a]) / L)), tx = (x[b] - x[a]) / L, ty = (y[b] - y[a]) / L; return { x: x[a] + (x[b] - x[a]) * f, y: y[a] + (y[b] - y[a]) * f, tx, ty };
}
export function nearestOnRoute(r, px, py) { // { s, d } of the closest point
  let best = { s: 0, d: Infinity };
  for (let i = 1; i < r.x.length; i++) {
    const ax = r.x[i - 1], ay = r.y[i - 1], dx = r.x[i] - ax, dy = r.y[i] - ay, L = dx * dx + dy * dy || 1e-9, f = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / L)), d = Math.hypot(ax + dx * f - px, ay + dy * f - py);
    if (d < best.d) best = { s: r.s[i - 1] + f * (r.s[i] - r.s[i - 1]), d, i, x: ax + dx * f, y: ay + dy * f };
  }
  return best;
}
// Outline of a pipe with changing width: pieces between the lengths `cuts`, each a closed polygon.
export function ribbon(r, width, cuts) {
  const all = [...new Set([...r.s, ...cuts])].sort((a, b) => a - b), L = [], n = all.length;
  for (let i = 0; i < n; i++) {
    const a = pointAt(r, Math.max(0, all[i] - 0.6)), b = pointAt(r, Math.min(r.length, all[i] + 0.6)), p = pointAt(r, all[i]); let tx = a.tx + b.tx, ty = a.ty + b.ty; const l = Math.hypot(tx, ty) || 1; tx /= l; ty /= l;
    const h = width(all[i] / r.length) / 2; L.push([p.x + ty * h, p.y - tx * h, p.x - ty * h, p.y + tx * h, all[i]]);
  }
  return L;
}
export { RAD };
