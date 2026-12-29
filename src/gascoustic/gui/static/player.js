// Audio thread. Sound arrives unevenly, and on a slow computer more slowly than it is played. It must never break:
// when little is left, the player goes back by whole engine cycles (or whole periods of a tone) and blends over at the
// matching point. Pitch and rhythm stay right; only changes, such as revving up, take longer.
const N = 48000 * 4, FADE = 480, LOW = FADE + 256, MUCH = 26400, SILENT = 24000;
class Player extends AudioWorkletProcessor {
  constructor() {
    super();
    this.buf = new Float32Array(N); this.r = 0; this.w = 0; this.base = 0; // reader, writer, oldest sound that belongs to the present
    this.next = -1;       // where the sound after a change begins, while the old one still plays
    this.old = 0; this.fade = 0; // second reader during a blend
    this.on = false; this.gain = 0; this.dry = 0; this.cycle = 0; this.loops = 0; this.breaks = 0;
    this.port.onmessage = (e) => this.take(e.data);
  }
  take(d) {
    if (d === 'flush') { if (this.on) this.next = this.w; else this.r = this.base = this.w; return; }
    if (d === 'hush') { this.on = false; return; }
    if (d === 'stats') { this.port.postMessage({ loops: this.loops, breaks: this.breaks }); return; }
    const x = d.x || d; this.cycle = d.cycle || 0; this.dry = 0;
    for (let i = 0; i < x.length; i++) this.buf[(this.w + i) % N] = x[i];
    this.w += x.length; this.base = Math.max(this.base, this.w - N + 9600);
  }
  ready() { return Math.max(5760, Math.min(1.2 * this.cycle * sampleRate + LOW, 24000)); } // 120 ms in hand, at idle one whole cycle
  end() { return this.next >= 0 ? this.next : this.w; }
  jump(to) { this.old = this.r; this.fade = FADE; this.r = to; }
  like(a, b, step) { // how well the sound at b continues the sound at a
    const B = this.buf; let ab = 0, bb = 1e-9; for (let i = 0; i < FADE; i += step) { const x = B[(a + i) % N], y = B[(b + i) % N]; ab += x * y; bb += y * y; } return ab / Math.sqrt(bb);
  }
  length(room, sign) { // best distance to jump, or 0
    let lo = 1920, hi = 4800; const c = this.cycle * sampleRate;
    if (c > 200) { const k = Math.max(1, Math.ceil(2400 / c)) + (Math.random() < 0.4 ? 1 : 0), m = k * c > room / 1.06 ? Math.floor(room / 1.06 / c) : k; if (m >= 1) { lo = m * c * 0.95; hi = m * c * 1.05; } } // several cycles are not all alike: do not always repeat the same one
    lo = Math.round(lo); hi = Math.min(Math.round(hi), room); if (hi <= lo) return 0;
    let best = 0, at = 0; const f = (L, s) => { const q = this.like(this.r, this.r + sign * L, s); if (q > best || !at) { best = q; at = L; } };
    for (let L = lo; L <= hi; L += 4) f(L, 4);
    const m = at; best = 0; at = 0; for (let L = Math.max(m - 4, lo); L <= Math.min(m + 4, hi); L++) f(L, 1); return at;
  }
  steer() {
    if (!this.on) { if (this.next >= 0) { this.r = this.base = this.next; this.next = -1; } if (this.w - this.r > this.ready() && this.gain < 1e-3) this.on = true; return; }
    if (this.fade > 0) return;
    if (this.next >= 0 && this.w - this.next > this.ready()) { this.base = this.next; this.next = -1; this.jump(this.base); return; }
    const left = this.end() - this.r;
    if (left < LOW) {
      if (this.dry > SILENT) { this.on = false; return; } // nothing comes any more
      const L = this.length(this.r - this.base, -1); if (L) { this.loops++; this.jump(this.r - L); } else if (left < FADE) { this.on = false; this.breaks++; }
    } else if (left > MUCH + this.ready()) { const L = this.length(left - LOW - FADE, 1); if (L) this.jump(this.r + L); }
  }
  process(_, out) {
    const a = out[0][0], B = this.buf; this.dry += a.length; this.steer();
    for (let i = 0; i < a.length; i++) {
      let v = this.r < this.w ? B[this.r % N] : 0; if (this.r < this.w && (this.on || this.gain > 1e-4)) this.r++;
      if (this.fade > 0) { const q = this.fade / FADE; v = v * (1 - q) + (this.old < this.w ? B[this.old % N] : 0) * q; this.old++; this.fade--; }
      this.gain += ((this.on ? 1 : 0) - this.gain) * 0.008; a[i] = v * this.gain;
    }
    for (let c = 1; c < out[0].length; c++) out[0][c].set(a);
    return true;
  }
}
registerProcessor('player', Player);
