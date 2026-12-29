// The thread of the fast graphs: receives the data stream, draws at the full rate of the screen.
import { ScopeEngine } from './scope-engine.js';

let engine;
self.onmessage = (e) => {
  const m = e.data;
  if (m instanceof ArrayBuffer) { engine?.data(m); return; }
  if (m.start) {
    engine = new ScopeEngine(m.traces, m.spectrum, (x) => self.postMessage(x), m.how);
    const loop = (now) => { requestAnimationFrame(loop); engine.frame(now); };
    requestAnimationFrame(loop);
  } else if (m.layout) engine.layout(m.layout);
  else engine.set(m);
};
