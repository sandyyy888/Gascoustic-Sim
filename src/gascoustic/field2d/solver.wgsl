// 2D compressible Navier-Stokes, the same split PPM + HLLC scheme as cpu.py, in 32-bit floats.
// All fields are deviations from ambient, so rounding errors scale with the sound, not with 1 atm.
struct Params {
  nx: i32, ny: i32, dir: i32, flags: u32,          // flags: 1 axisymmetric, 2 slip walls, 4 damp after this pass
  gam: f32, r0: f32, p0: f32, k: f32,              // k = dt/dx
  dx: f32, y0: f32, mu: f32, kap: f32,             // mu and kappa divided by dx
  dt: f32, step: u32, nprobe: u32, nsrc: u32,
};
@group(0) @binding(0) var<uniform> q: Params;
@group(0) @binding(1) var<storage, read_write> U: array<f32>;      // rho', mx, my, e', dye
@group(0) @binding(2) var<storage, read_write> F: array<f32>;      // 5 fluxes + face pressure
@group(0) @binding(3) var<storage, read> M: array<u32>;            // cell type and distance to walls
@group(0) @binding(4) var<storage, read> S: array<f32>;            // source states for every step
@group(0) @binding(5) var<storage, read> D: array<f32>;            // damping rate of the sponge
@group(0) @binding(6) var<storage, read> probes: array<u32>;
@group(0) @binding(7) var<storage, read_write> outp: array<f32>;
@group(0) @binding(8) var<storage, read_write> fastest: atomic<u32>;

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
  let d = q.r0 + U[c];
  let ir = 1.0 / d;
  let v = vec2f(U[c + n], U[c + 2 * n]) * ir;
  w.a = vec4f(U[c], select(v.yx, v, q.dir == 0), (q.gam - 1.0) * (U[c + 3 * n] - 0.5 * d * dot(v, v)));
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
fn sound(a: vec4f) -> f32 { return sqrt(q.gam * (q.p0 + a.w) / (q.r0 + a.x)); }

// Time-centred state of gas cell p at its face on `side`, plus its sound speed in .c
struct T { a: vec4f, y: f32, c: f32 };
fn trace(p: vec2i, side: f32) -> T {
  let w0 = cell(p); let m1 = near(p, -1); let m2 = near(p, -2); let p1 = near(p, 1); let p2 = near(p, 2);
  let d1 = p1.a.w - m1.a.w;
  var flat = 1.0;
  if (abs(d1) > 0.33 * (q.p0 + min(p1.a.w, m1.a.w)) && m1.a.y > p1.a.y) {
    flat = 1.0 - clamp(10.0 * (abs(d1) / (abs(p2.a.w - m2.a.w) + 1e-3) - 0.75), 0.0, 1.0);
  }
  let e = limit(m2.a, m1.a, w0.a, p1.a, p2.a, flat);
  let ey = limit(vec4f(m2.y), vec4f(m1.y), vec4f(w0.y), vec4f(p1.y), vec4f(p2.y), flat);
  let rh = q.r0 + w0.a.x; let u = w0.a.y; let c = sound(w0.a); let c2 = c * c; let rc = rh * c;
  let s = max(side * u + c, 0.0) * q.k; let s0 = max(side * u, 0.0) * q.k; let sm = max(side * u - c, 0.0) * q.k;
  let x = avg(w0.a, e, s, side); let x0 = avg(w0.a, e, s0, side);
  var we = 0.0; var wm = 0.0;
  if (side * u > 0.0) { we = (x.x - x0.x) - (x.w - x0.w) / c2; }
  if (side * u > c) { let xm = avg(w0.a, e, sm, side); wm = 0.5 * ((x.w - xm.w) - side * rc * (x.y - xm.y)) / c2; }
  var g = 0.0;
  if ((q.flags & 1u) != 0u && q.dir == 1) { g = 0.5 * q.k * q.dx / (q.y0 + (f32(p.y) + 0.5) * q.dx) * u * rh; }
  var r: T;
  r.a = vec4f(x.x - wm - we - g, x.y + side * c / rh * wm, x0.z, x.w - c2 * (wm + g));
  if (q.r0 + r.a.x < 0.1 * rh || q.p0 + r.a.w < 0.1 * (q.p0 + w0.a.w)) { r.a = vec4f(w0.a.x, u, r.a.z, w0.a.w); }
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
  if (!gl && !gr) { for (var v = 0; v < 6; v++) { F[f + v * N] = 0.0; } return; }
  var L: T; var R: T;
  if (gl) { L = trace(pl, 1.0); }
  if (gr) { R = trace(pr, -1.0); }
  if (openl) { let w = cell(pr); L = T(w.a, w.y, sound(w.a)); }
  if (openr) { let w = cell(pl); R = T(w.a, w.y, sound(w.a)); }
  let wall = !(gl || openl) || !(gr || openr);
  if (!(gl || openl)) { L = R; L.a.y = -R.a.y; }
  if (!(gr || openr)) { R = L; R.a.y = -L.a.y; }
  // HLLC in deviation form
  let rl = q.r0 + L.a.x; let rr = q.r0 + R.a.x; let ul = L.a.y; let ur = R.a.y; let pl_ = L.a.w; let pr_ = R.a.w;
  let pm = 0.5 * (pl_ + pr_) - 0.125 * (ur - ul) * (rl + rr) * (L.c + R.c);
  let g2 = 0.5 * (q.gam + 1.0) / q.gam;
  let sl = ul - L.c * sqrt(1.0 + g2 * max(pm - pl_, 0.0) / (q.p0 + pl_));
  let sr = ur + R.c * sqrt(1.0 + g2 * max(pm - pr_, 0.0) / (q.p0 + pr_));
  let ml = rl * (sl - ul); let mr = rr * (sr - ur);
  var ss = (pr_ - pl_ + ml * ul - mr * ur) / (ml - mr);
  let ps = 0.5 * (pl_ + pr_ + ml * (ss - ul) + mr * (ss - ur));
  var out: array<f32, 6>;
  if (wall) {
    out = array<f32, 6>(0.0, ps, 0.0, 0.0, 0.0, ps);
    let axis = n == 0 && (q.flags & 8u) != 0u && q.dir == 1;
    if ((q.flags & 2u) == 0u && !axis) {
      if (gr) { out[2] = -2.0 * q.mu * cell(pr).a.z; } else { out[2] = 2.0 * q.mu * cell(pl).a.z; }
    }
  } else {
    let left = ss >= 0.0;
    let a = select(R.a, L.a, left); let y = select(R.y, L.y, left); let s = select(sr, sl, left);
    let d = q.r0 + a.x; let u = a.y; let ig = 1.0 / (q.gam - 1.0); let H0 = q.p0 * q.gam * ig;
    let en = a.w * ig + 0.5 * d * (u * u + a.z * a.z);
    if (select(s <= 0.0, s >= 0.0, left)) {
      let fm = d * u;
      out = array<f32, 6>(fm, fm * u + a.w, fm * a.z, (H0 + en + a.w) * u, fm * y, a.w);
    } else {
      let b = 1.0 / (s - ss); let fm = d * (s - u) * b * ss;
      let es = (H0 * (ss - u) + (s - u) * en + ps * ss - a.w * u) * b;
      out = array<f32, 6>(fm, fm * ss + ps, fm * a.z, (H0 + es + ps) * ss, fm * y, ps);
    }
    if ((q.mu > 0.0 || q.kap > 0.0) && gl && gr) {
      let a0 = cell(pl).a; let a1 = cell(pr).a;
      let tn = (4.0 / 3.0) * q.mu * (a1.y - a0.y); let tt = q.mu * (a1.z - a0.z);
      let t1 = (a1.w * q.r0 - q.p0 * a1.x) / (q.r0 * (q.r0 + a1.x)); let t0 = (a0.w * q.r0 - q.p0 * a0.x) / (q.r0 * (q.r0 + a0.x));
      out[1] -= tn; out[2] -= tt;
      out[3] -= tn * 0.5 * (a0.y + a1.y) + tt * 0.5 * (a0.z + a1.z) + q.kap * (t1 - t0);
    }
  }
  for (var v = 0; v < 6; v++) { F[f + v * N] = out[v]; }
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
    let b = (q.step * q.nsrc + t - 2u) * 5u; let d = q.r0 + S[b];
    U[c] = S[b]; U[c + n] = d * S[b + 1u]; U[c + 2 * n] = d * S[b + 2u];
    U[c + 3 * n] = S[b + 3u] / (q.gam - 1.0) + 0.5 * d * (S[b + 1u] * S[b + 1u] + S[b + 2u] * S[b + 2u]);
    U[c + 4 * n] = d * S[b + 4u];
    return;
  }
  let f = fid(i, j); let g = select(fid(i, j + 1), fid(i + 1, j), q.dir == 0);
  var ka = q.k; var kb = q.k; var src = 0.0;
  if ((q.flags & 1u) != 0u && q.dir == 1) {
    let ra = q.y0 + f32(j) * q.dx; let rb = ra + q.dx; let z = 1.0 / (0.5 * (ra + rb));
    ka = q.k * ra * z; kb = q.k * rb * z;
    src = q.k * q.dx * z * 0.5 * (F[f + 5 * N] + F[g + 5 * N]);
  }
  var fade = 1.0;
  if ((q.flags & 4u) != 0u) { fade = exp(-D[c] * q.dt); }
  for (var v = 0; v < 5; v++) {
    var w = v;
    if (q.dir == 1 && v == 1) { w = 2; } else if (q.dir == 1 && v == 2) { w = 1; }
    var x = U[c + w * n] - (kb * F[g + v * N] - ka * F[f + v * N]);
    if (v == 1) { x += src; }
    U[c + w * n] = x * fade;
  }
}

@compute @workgroup_size(16)
fn sample(@builtin(global_invocation_id) id: vec3u) {
  if (id.x >= q.nprobe) { return; }
  let c = i32(probes[id.x]); let n = q.nx * q.ny;
  for (var v = 0; v < 5; v++) { outp[(q.step * q.nprobe + id.x) * 5u + u32(v)] = U[c + v * n]; }
}
