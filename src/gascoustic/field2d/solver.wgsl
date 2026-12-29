// 2D compressible Navier-Stokes, the same split PPM + HLLC scheme as cpu.py (without cut cells: fields
// with slanted walls run on the processor). Unknowns are deviations from ambient: rho', mx, my, p', rho Y.
struct Params {
  nx: i32, ny: i32, dir: i32, flags: u32,          // flags: 1 axisymmetric, 4 damp after this pass, 8 axis below, 16 two gases, 32 turbulence
  k: f32, dx: f32, y0: f32, dt: f32,               // k = dt/dx
  step: u32, nprobe: u32, nsrc: u32, borders: u32, // borders: 4 x 2 bits; 1 sliding wall or axis, 2 wall that holds the gas (left, right, bottom, top)
  wind: vec2f, s: f32, cs: f32,                    // s = time of a diffusion step / dx^2, cs = strength of the turbulence model
  gas: array<vec4f, 7>,                            // the table of gases.py
};
@group(0) @binding(0) var<uniform> q: Params;
@group(0) @binding(1) var<storage, read_write> U: array<f32>;      // rho', mx, my, p', rho Y
@group(0) @binding(2) var<storage, read_write> F: array<f32>;      // 7 fluxes; between steps the scratch space of the diffusion
@group(0) @binding(3) var<storage, read> M: array<u32>;            // cell type and distance to walls
@group(0) @binding(4) var<storage, read> S: array<f32>;            // source states for every step
@group(0) @binding(5) var<storage, read> D: array<f32>;            // damping rate of the sponge
@group(0) @binding(6) var<storage, read> probes: array<u32>;
@group(0) @binding(7) var<storage, read_write> outp: array<f32>;
@group(0) @binding(8) var<storage, read_write> fastest: atomic<u32>;

fn g(i: u32) -> f32 { return q.gas[i / 4u][i % 4u]; }
fn two() -> bool { return (q.flags & 16u) != 0u; }
fn poly(z: f32, k: u32) -> f32 { return g(k) + z * (g(k + 1u) + z * (g(k + 2u) + z * (g(k + 3u) + z * (g(k + 4u) + z * g(k + 5u))))); }
// gamma - 1 from th = p / rho and the share of the second gas
fn gm1(th: f32, y: f32) -> f32 {
  if (two()) {
    let rm = g(3u) + y * g(4u); let t = th / rm; let x1 = t * g(5u); let x2 = t * g(12u);
    let c1 = poly(x1 / (1.0 + x1), 6u);
    return rm / (c1 + (poly(x2 / (1.0 + x2), 13u) - c1) * y);
  }
  let x = th * g(5u) / g(3u);
  return g(3u) / poly(x / (1.0 + x), 6u);
}

struct W { a: vec4f, y: f32 };  // rho', normal velocity, tangential velocity, p'  and dye

fn cid(i: i32, j: i32) -> i32 { return j * q.nx + i; }
fn fid(i: i32, j: i32) -> i32 { return j * (q.nx + 1) + i; }
fn shift(i: i32, j: i32, o: i32) -> vec2i { return select(vec2i(i, j + o), vec2i(i + o, j), q.dir == 0); }

fn cell(p: vec2i) -> W {
  let c = cid(p.x, p.y);
  let t = M[c] & 255u;
  var w: W;
  if (t >= 2u) {
    let b = (q.step * q.nsrc + t - 2u) * 5u;
    let v = vec2f(S[b + 1u], S[b + 2u]);
    w.a = vec4f(S[b], select(v.yx, v, q.dir == 0), S[b + 3u]);
    w.y = S[b + 4u];
    return w;
  }
  let n = q.nx * q.ny;
  let d = g(1u) + U[c];
  let ir = 1.0 / d;
  let v = vec2f(U[c + n], U[c + 2 * n]) * ir;
  w.a = vec4f(U[c], select(v.yx, v, q.dir == 0), U[c + 3 * n]);
  w.y = U[c + 4 * n] * ir;
  return w;
}

// Neighbour at offset o along the sweep, seen from gas cell p: mirror images behind walls,
// copies of the border cell beyond an open border. Codes: 0 free, 1/2 wall, 3/4 open at distance 1/2.
fn near(p: vec2i, o: i32) -> W {
  if (o == 0) { return cell(p); }
  let bits = M[cid(p.x, p.y)] >> select(14u, 8u, q.dir == 0);
  let neg = o < 0;
  let code = select((bits >> 3u) & 7u, bits & 7u, neg);
  let a = abs(o);
  let s = select(1, -1, neg);
  if (code == 0u) { return cell(shift(p.x, p.y, o)); }
  let d = select(2, 1, code == 1u || code == 3u);
  if (a < d) { return cell(shift(p.x, p.y, o)); }
  if (code >= 3u) { return cell(shift(p.x, p.y, s * (d - 1))); }
  var m = -s * (a - 2 * d + 1);
  let other = select(bits & 7u, (bits >> 3u) & 7u, neg);
  if (m * s < 0 && (other == 1u || (other == 2u && abs(m) > 1))) { m = 0; }
  var w = cell(shift(p.x, p.y, m));
  w.a.y = -w.a.y;
  return w;
}

struct E { r: vec4f, l: vec4f };
fn limit(am2: vec4f, am1: vec4f, a0: vec4f, ap1: vec4f, ap2: vec4f, flat: f32) -> E {
  let dr = (7.0 / 12.0) * (ap1 - a0) - (1.0 / 12.0) * ((am1 - a0) + (ap2 - a0));
  let dl = -((7.0 / 12.0) * (am1 - a0) - (1.0 / 12.0) * ((am2 - a0) + (ap1 - a0)));
  let d2 = 6.0 * (dr - dl);
  let dc = (am1 - a0) + (ap1 - a0);
  let dL = (am2 - am1) + (a0 - am1);
  let dR = (a0 - ap1) + (ap2 - ap1);
  let s = select(vec4f(-1.0), vec4f(1.0), d2 > vec4f(0.0));
  let mn = max(min(min(1.25 * s * dL, 1.25 * s * dR), min(1.25 * s * dc, s * d2)), vec4f(0.0));
  let sc = mn / (abs(d2) + vec4f(1e-30));
  let ext = (dr * dl <= vec4f(0.0)) | ((ap1 - a0) * (a0 - am1) <= vec4f(0.0));
  let r1 = select(dr, 2.0 * dl, abs(dr) > 2.0 * abs(dl));
  let l1 = select(dl, 2.0 * dr, abs(dl) > 2.0 * abs(dr));
  return E(flat * select(r1, dr * sc, ext), flat * select(l1, dl * sc, ext));
}
fn avg(a: vec4f, e: E, s: f32, side: f32) -> vec4f {
  let edge = select(a - e.l, a + e.r, side > 0.0);
  return edge - side * 0.5 * s * ((e.r + e.l) - side * (1.0 - (2.0 / 3.0) * s) * 3.0 * (e.l - e.r));
}
fn sound(a: vec4f, y: f32) -> f32 { let th = (g(0u) + a.w) / (g(1u) + a.x); return sqrt((1.0 + gm1(th, y)) * th); }

// Time-centred state of gas cell p at its face on `side`, plus its sound speed in .c
struct T { a: vec4f, y: f32, c: f32 };
fn trace(p: vec2i, side: f32) -> T {
  let w0 = cell(p); let m1 = near(p, -1); let m2 = near(p, -2); let p1 = near(p, 1); let p2 = near(p, 2);
  let d1 = p1.a.w - m1.a.w;
  var flat = 1.0;
  if (abs(d1) > 0.33 * (g(0u) + min(p1.a.w, m1.a.w)) && m1.a.y > p1.a.y) {
    flat = 1.0 - clamp(10.0 * (abs(d1) / (abs(p2.a.w - m2.a.w) + 1e-3) - 0.75), 0.0, 1.0);
  }
  let e = limit(m2.a, m1.a, w0.a, p1.a, p2.a, flat);
  let ey = limit(vec4f(m2.y), vec4f(m1.y), vec4f(w0.y), vec4f(p1.y), vec4f(p2.y), flat);
  let rh = g(1u) + w0.a.x; let u = w0.a.y; let c = sound(w0.a, w0.y); let c2 = c * c; let rc = rh * c;
  let s = max(side * u + c, 0.0) * q.k; let s0 = max(side * u, 0.0) * q.k; let sm = max(side * u - c, 0.0) * q.k;
  let x = avg(w0.a, e, s, side); let x0 = avg(w0.a, e, s0, side);
  var we = 0.0; var wm = 0.0;
  if (side * u > 0.0) { we = (x.x - x0.x) - (x.w - x0.w) / c2; }
  if (side * u > c) { let xm = avg(w0.a, e, sm, side); wm = 0.5 * ((x.w - xm.w) - side * rc * (x.y - xm.y)) / c2; }
  var ring = 0.0;
  if ((q.flags & 1u) != 0u && q.dir == 1) { ring = 0.5 * q.k * q.dx / (q.y0 + (f32(p.y) + 0.5) * q.dx) * u * rh; }
  var r: T;
  r.a = vec4f(x.x - wm - we - ring, x.y + side * c / rh * wm, x0.z, x.w - c2 * (wm + ring));
  if (g(1u) + r.a.x < 0.1 * rh || g(0u) + r.a.w < 0.1 * (g(0u) + w0.a.w)) { r.a = vec4f(w0.a.x, u, r.a.z, w0.a.w); }
  r.y = avg(vec4f(w0.y), ey, s0, side).x;
  r.c = c;
  return r;
}

@compute @workgroup_size(8, 8)
fn flux(@builtin(global_invocation_id) id: vec3u) {
  let i = i32(id.x); let j = i32(id.y);
  let along = select(q.ny, q.nx, q.dir == 0); let across = select(q.nx, q.ny, q.dir == 0);
  let n = select(j, i, q.dir == 0); let m = select(i, j, q.dir == 0);
  if (n > along || m >= across) { return; }
  let f = fid(i, j); let N = (q.nx + 1) * (q.ny + 1);
  let pr = vec2i(i, j); let pl = shift(i, j, -1);
  var gl = false; var gr = false; var openl = false; var openr = false;  // gas or open border on either side?
  if (n > 0) { gl = (M[cid(pl.x, pl.y)] & 255u) != 1u; }
  if (n < along) { gr = (M[cid(pr.x, pr.y)] & 255u) != 1u; }
  let sh = select(14u, 8u, q.dir == 0);
  if (n == 0 && gr) { openl = ((M[cid(pr.x, pr.y)] >> sh) & 7u) == 3u; }
  if (n == along && gl) { openr = ((M[cid(pl.x, pl.y)] >> (sh + 3u)) & 7u) == 3u; }
  if (!gl && !gr) { for (var v = 0; v < 7; v++) { F[f + v * N] = 0.0; } return; }
  var L: T; var R: T;
  if (gl) { L = trace(pl, 1.0); }
  if (gr) { R = trace(pr, -1.0); }
  if (openl) { let w = cell(pr); L = T(w.a, w.y, sound(w.a, w.y)); }
  if (openr) { let w = cell(pl); R = T(w.a, w.y, sound(w.a, w.y)); }
  let wall = !(gl || openl) || !(gr || openr);
  if (!(gl || openl)) { L = R; L.a.y = -R.a.y; }
  if (!(gr || openr)) { R = L; R.a.y = -L.a.y; }
  // HLLC in deviation form
  let rl = g(1u) + L.a.x; let rr = g(1u) + R.a.x; let ul = L.a.y; let ur = R.a.y; let pl_ = L.a.w; let pr_ = R.a.w;
  let pm = 0.5 * (pl_ + pr_) - 0.125 * (ur - ul) * (rl + rr) * (L.c + R.c);
  let g2 = g(25u);
  let sl = ul - L.c * sqrt(1.0 + g2 * max(pm - pl_, 0.0) / (g(0u) + pl_));
  let sr = ur + R.c * sqrt(1.0 + g2 * max(pm - pr_, 0.0) / (g(0u) + pr_));
  let ml = rl * (sl - ul); let mr = rr * (sr - ur);
  var ss = (pr_ - pl_ + ml * ul - mr * ur) / (ml - mr);
  let ps = 0.5 * (pl_ + pr_ + ml * (ss - ul) + mr * (ss - ur));
  // mass, normal and tangential momentum, second gas, face pressure, the two halves of the energy flux
  var out: array<f32, 7>;
  if (wall) {
    out = array<f32, 7>(0.0, ps, 0.0, 0.0, ps, 0.0, 0.0);
  } else {
    let left = ss >= 0.0;
    let a = select(R.a, L.a, left); let y = select(R.y, L.y, left); let s = select(sr, sl, left);
    let d = g(1u) + a.x; let u = a.y; let ke = 0.5 * d * (u * u + a.z * a.z);
    let past = select(s <= 0.0, s >= 0.0, left);  // the whole wave fan has passed the face
    let b = 1.0 / (s - ss); let un = select(ss, u, past); let pf = select(ps, a.w, past); let h = select((s - u) * b, 1.0, past);
    let fv = un * h; let fm = d * fv;
    out = array<f32, 7>(fm, fm * un + pf, fm * a.z, fm * y, pf, fv * (g(0u) + a.w),
                        un * (h * (ke + g(0u) + pf) + select((pf - a.w) * u * b, 0.0, past)));
  }
  for (var v = 0; v < 7; v++) { F[f + v * N] = out[v]; }
  if (gr) {
    let w = cell(pr).a; let sp = bitcast<u32>(abs(w.y) + R.c);
    if (sp > atomicLoad(&fastest)) { atomicMax(&fastest, sp); }
  }
}

@compute @workgroup_size(8, 8)
fn update(@builtin(global_invocation_id) id: vec3u) {
  let i = i32(id.x); let j = i32(id.y);
  if (i >= q.nx || j >= q.ny) { return; }
  let c = cid(i, j); let n = q.nx * q.ny; let N = (q.nx + 1) * (q.ny + 1); let t = M[c] & 255u;
  if (t == 1u) { return; }
  if (t >= 2u) {
    let b = (q.step * q.nsrc + t - 2u) * 5u; let d = g(1u) + S[b];
    U[c] = S[b]; U[c + n] = d * S[b + 1u]; U[c + 2 * n] = d * S[b + 2u]; U[c + 3 * n] = S[b + 3u]; U[c + 4 * n] = d * S[b + 4u];
    return;
  }
  let f = fid(i, j); let e = select(fid(i, j + 1), fid(i + 1, j), q.dir == 0);
  var ka = q.k; var kb = q.k; var src = 0.0;
  if ((q.flags & 1u) != 0u && q.dir == 1) {
    let ra = q.y0 + f32(j) * q.dx; let rb = ra + q.dx; let z = 1.0 / (0.5 * (ra + rb));
    ka = q.k * ra * z; kb = q.k * rb * z;
    src = q.k * q.dx * z * 0.5 * (F[f + 4 * N] + F[e + 4 * N]);
  }
  let in_x = q.dir == 0;
  let m1 = c + select(2, 1, in_x) * n; let m2 = c + select(1, 2, in_x) * n;
  let ro = g(1u) + U[c]; let po = U[c + 3 * n]; let ko = 0.5 * (U[m1] * U[m1] + U[m2] * U[m2]) / ro; let yo = U[c + 4 * n] / ro;
  U[c] -= kb * F[e] - ka * F[f];
  U[m1] -= kb * F[e + N] - ka * F[f + N] - src;
  U[m2] -= kb * F[e + 2 * N] - ka * F[f + 2 * N];
  U[c + 4 * n] -= kb * F[e + 3 * N] - ka * F[f + 3 * N];
  let rn = g(1u) + U[c];
  let x = 0.5 * (U[m1] * U[m1] + U[m2] * U[m2]) / rn - ko + kb * F[e + 6 * N] - ka * F[f + 6 * N];
  let pa = po - (kb * F[e + 5 * N] - ka * F[f + 5 * N]);
  let g0 = gm1((g(0u) + po) / ro, yo);
  let g1 = gm1(max(g(0u) + pa - g0 * x, 0.1 * g(0u)) / rn, U[c + 4 * n] / rn);
  U[c + 3 * n] = pa - 0.5 * (g0 + g1) * x;
  if ((q.flags & 4u) != 0u) {
    let fade = exp(-D[c] * q.dt); let w = g(1u) * q.wind;
    U[c] *= fade; U[c + 3 * n] *= fade; U[c + 4 * n] *= fade;
    U[c + n] = w.x + (U[c + n] - w.x) * fade; U[c + 2 * n] = w.y + (U[c + 2 * n] - w.y) * fade;
  }
}

// --- friction, heat conduction and mixing: three passes every few steps -------------------------------
// F holds, cell by cell: u, v, T, Y, viscosity, conductivity, turbulent part of the viscosity
fn solid(i: i32, j: i32) -> bool { return (M[cid(i, j)] & 255u) == 1u; }

@compute @workgroup_size(8, 8)
fn prepare(@builtin(global_invocation_id) id: vec3u) {
  let i = i32(id.x); let j = i32(id.y);
  if (i >= q.nx || j >= q.ny) { return; }
  let c = cid(i, j); let n = q.nx * q.ny; let ir = 1.0 / (g(1u) + U[c]); let y = U[c + 4 * n] * ir; let gas = select(1.0, 0.0, solid(i, j));
  F[c] = gas * U[c + n] * ir; F[c + n] = gas * U[c + 2 * n] * ir; F[c + 2 * n] = (g(0u) + U[c + 3 * n]) * ir / (g(3u) + y * g(4u)); F[c + 3 * n] = y;
}

// Quantity v (0 u, 1 v, others) of a cell, also one beyond the border: turned round behind walls
fn at(i: i32, j: i32, v: i32) -> f32 {
  let a = clamp(i, 0, q.nx - 1); let b = clamp(j, 0, q.ny - 1); var x = F[cid(a, b) + v * q.nx * q.ny];
  if (v < 2) {
    if (a != i) { let w = (q.borders >> select(2u, 0u, i < 0)) & 3u; if (w == 2u || (w == 1u && v == 0)) { x = -x; } }
    if (b != j) { let w = (q.borders >> select(6u, 4u, j < 0)) & 3u; if (w == 2u || (w == 1u && v == 1)) { x = -x; } }
  }
  return x;
}
fn suth(x: f32, m: f32, s: f32) -> f32 { return m * x * sqrt(x) * (1.0 + s) / (x + s); }

@compute @workgroup_size(8, 8)
fn viscosity(@builtin(global_invocation_id) id: vec3u) {
  let i = i32(id.x); let j = i32(id.y);
  if (i >= q.nx || j >= q.ny) { return; }
  let c = cid(i, j); let n = q.nx * q.ny; let T = F[c + 2 * n]; var y = 0.0; if (two()) { y = F[c + 3 * n]; }
  let x = T / g(19u); var mu = suth(x, g(20u), g(21u)); if (two()) { mu += y * (suth(x, g(22u), g(23u)) - mu); }
  let rm = g(3u) + y * g(4u); let cp = rm * (1.0 + 1.0 / gm1(rm * T, y)); var mt = 0.0;
  if ((q.flags & 32u) != 0u) {  // Vreman's model
    let ux = 0.5 * (at(i + 1, j, 0) - at(i - 1, j, 0)); let uy = 0.5 * (at(i, j + 1, 0) - at(i, j - 1, 0));
    let vx = 0.5 * (at(i + 1, j, 1) - at(i - 1, j, 1)); let vy = 0.5 * (at(i, j + 1, 1) - at(i, j - 1, 1));
    var w = 0.0; if ((q.flags & 1u) != 0u) { w = F[c + n] * q.dx / (q.y0 + (f32(j) + 0.5) * q.dx); }
    let b1 = ux * ux + uy * uy; let b2 = vx * vx + vy * vy; let b3 = w * w; let bx = ux * vx + uy * vy;
    mt = q.cs * q.dx * (g(1u) + U[c]) * sqrt(max(b1 * b2 - bx * bx + (b1 + b2) * b3, 0.0) / (b1 + b2 + b3 + 1e-30));
  }
  F[c + 4 * n] = mu + mt; F[c + 5 * n] = cp * (mu / g(24u) + mt / 0.85); F[c + 6 * n] = mt;
}

// Flux through the face towards the neighbour o = (+-1, 0) or (0, +-1): (du, dv, energy, second gas)
fn pull(i: i32, j: i32, o: vec2i) -> vec4f {
  let a = i + o.x; let b = j + o.y;
  if (a < 0 || b < 0 || a >= q.nx || b >= q.ny) { return vec4f(0.0); }
  if (solid(a, b)) { return vec4f(0.0); }
  let n = q.nx * q.ny; let c = cid(i, j); let e = cid(a, b); let m = 0.5 * (F[c + 4 * n] + F[e + 4 * n]); let sg = f32(o.x + o.y);
  let along = vec2i(abs(o.y), abs(o.x)); let v0 = vec2f(F[c], F[c + n]); let v1 = vec2f(F[e], F[e + n]); let d = v1 - v0;
  let t = sg * 0.25 * vec2f(at(i + along.x, j + along.y, 0) + at(a + along.x, b + along.y, 0) - at(i - along.x, j - along.y, 0) - at(a - along.x, b - along.y, 0),
                            at(i + along.x, j + along.y, 1) + at(a + along.x, b + along.y, 1) - at(i - along.x, j - along.y, 1) - at(a - along.x, b - along.y, 1));
  var s: vec2f;
  if (o.x != 0) { s = m * vec2f(2.0 * d.x - (2.0 / 3.0) * (d.x + t.y), d.y + t.x); } else { s = m * vec2f(d.x + t.y, 2.0 * d.y - (2.0 / 3.0) * (d.y + t.x)); }
  return vec4f(s, 0.5 * dot(s, v0 + v1) + 0.5 * (F[c + 5 * n] + F[e + 5 * n]) * (F[e + 2 * n] - F[c + 2 * n]), m / g(26u) * (F[e + 3 * n] - F[c + 3 * n]));
}

@compute @workgroup_size(8, 8)
fn spread(@builtin(global_invocation_id) id: vec3u) {
  let i = i32(id.x); let j = i32(id.y);
  if (i >= q.nx || j >= q.ny) { return; }
  if (solid(i, j)) { return; }
  let c = cid(i, j); let n = q.nx * q.ny; let r = g(1u) + U[c]; var ab = 1.0; var at_ = 1.0; var hoop = 0.0;
  if ((q.flags & 1u) != 0u) { let rc = q.y0 / q.dx + f32(j) + 0.5; ab = (rc - 0.5) / rc; at_ = (rc + 0.5) / rc; hoop = 2.0 * q.s / (rc * rc); }
  let f = q.s * (pull(i, j, vec2i(-1, 0)) + pull(i, j, vec2i(1, 0)) + ab * pull(i, j, vec2i(0, -1)) + at_ * pull(i, j, vec2i(0, 1)));
  var hold = vec2f(0.0);  // no-slip walls beside this cell: those below and above slow u, those left and right v
  if ((q.borders & 256u) != 0u) {
    if (i > 0) { if (solid(i - 1, j)) { hold.y += 2.0; } } if (i < q.nx - 1) { if (solid(i + 1, j)) { hold.y += 2.0; } }
    if (j > 0) { if (solid(i, j - 1)) { hold.x += 2.0; } } if (j < q.ny - 1) { if (solid(i, j + 1)) { hold.x += 2.0; } }
    if (i == 0 && (q.borders & 3u) == 2u) { hold.y += 2.0; } if (i == q.nx - 1 && ((q.borders >> 2u) & 3u) == 2u) { hold.y += 2.0; }
    if (j == 0 && ((q.borders >> 4u) & 3u) == 2u) { hold.x += 2.0; } if (j == q.ny - 1 && ((q.borders >> 6u) & 3u) == 2u) { hold.x += 2.0; }
  }
  var m = F[c + 4 * n] - F[c + 6 * n];
  if ((q.flags & 32u) != 0u) { let re = r * length(vec2f(F[c], F[c + n])) * q.dx / m; m *= max(1.0, 0.02435 * sqrt(re) * sqrt(sqrt(re))); }
  let old = vec2f(U[c + n], U[c + 2 * n]); var v = old + f.xy;
  v /= vec2f(1.0) + (q.s * m * hold + vec2f(0.0, hoop * F[c + 4 * n])) / r;
  var y = 0.0; if (two()) { y = F[c + 3 * n]; }
  let gm = gm1((g(3u) + y * g(4u)) * F[c + 2 * n], y);
  U[c + n] = v.x; U[c + 2 * n] = v.y; U[c + 4 * n] += f.w;
  U[c + 3 * n] += gm * (f.z + 0.5 * (dot(old, old) - dot(v, v)) / r) + (1.0 + gm) * F[c + 2 * n] * g(4u) * f.w;
}

@compute @workgroup_size(16)
fn sample(@builtin(global_invocation_id) id: vec3u) {
  if (id.x >= q.nprobe) { return; }
  let c = i32(probes[id.x]); let n = q.nx * q.ny;
  for (var v = 0; v < 5; v++) { outp[(q.step * q.nprobe + id.x) * 5u + u32(v)] = U[c + v * n]; }
}
