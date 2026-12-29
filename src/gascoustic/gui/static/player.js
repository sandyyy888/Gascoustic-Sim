// Audio thread: a ring buffer that smooths out the uneven arrival of simulated sound.
class Player extends AudioWorkletProcessor {
  constructor() {
    super();
    this.buf = new Float32Array(48000 * 3); this.r = 0; this.w = 0; this.on = false; this.gain = 0;
    this.port.onmessage = (e) => {
      if (e.data === 'flush') { this.r = this.w; this.on = false; return; }
      const x = e.data, n = this.buf.length;
      for (let i = 0; i < x.length; i++) this.buf[(this.w + i) % n] = x[i];
      this.w += x.length;
      if (this.w - this.r > n - 4800) this.r = this.w - 12000; // far behind: jump forward
    };
  }
  process(_, out) {
    const a = out[0][0], n = this.buf.length;
    if (!this.on && this.w - this.r > 5760) this.on = true;   // start with 120 ms in hand
    for (let i = 0; i < a.length; i++) {
      const have = this.on && this.r < this.w;
      if (this.on && !have) this.on = false;
      this.gain += ((have ? 1 : 0) - this.gain) * 0.01;       // no clicks when data runs dry
      a[i] = have ? this.buf[this.r++ % n] * this.gain : 0;
    }
    for (let c = 1; c < out[0].length; c++) out[0][c].set(a);
    return true;
  }
}
registerProcessor('player', Player);
