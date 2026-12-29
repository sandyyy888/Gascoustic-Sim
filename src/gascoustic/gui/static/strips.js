// The power curve: torque above power; the previous run stays in grey.
import { FONT, fit, num, tickText, ticks } from './palette.js';

const INK = '#16191a', INK2 = '#545c5e', GRID = '#dfe3e2', PAPER = '#f8f9f8';

export function drawSweep(canvas, runs, hover) { // torque above power; the previous run stays in grey
  const [g, w, h] = fit(canvas), L = 48, R = 14, all = runs.flat();
  g.fillStyle = PAPER; g.fillRect(0, 0, w, h);
  if (!all.length) return;
  const x0 = Math.min(...all.map((p) => p.rpm)), x1 = Math.max(...all.map((p) => p.rpm), x0 + 1), X = (r) => L + ((r - x0) / (x1 - x0)) * (w - L - R), H = (h - 26) / 2;
  g.font = `400 13px ${FONT}`; g.textBaseline = 'middle';
  [['torque', 1, 'Torque, Nm'], ['power', 1e-3, 'Power, kW']].forEach(([key, k, label], c) => {
    const y0 = c * H + 24, y1 = (c + 1) * H - 4, v = all.map((p) => p[key] * k), hi = Math.max(...v, 1) * 1.08, lo = Math.min(0, ...v), Y = (q) => y1 - ((q - lo) / (hi - lo)) * (y1 - y0);
    g.fillStyle = INK; g.textAlign = 'left'; g.font = `500 14px ${FONT}`; g.fillText(label, L, c * H + 11); g.font = `400 13px ${FONT}`;
    const T = ticks(lo, hi, 4); for (const t of T) { const y = Math.round(Y(t)) + 0.5; g.strokeStyle = GRID; g.lineWidth = 1; g.beginPath(); g.moveTo(L, y); g.lineTo(w - R, y); g.stroke(); g.fillStyle = INK2; g.textAlign = 'right'; g.fillText(tickText(t, T), L - 6, y); }
    runs.forEach((run, i) => {
      if (!run.length) return;
      const now = i === runs.length - 1, s = [...run].sort((a, b) => a.rpm - b.rpm);
      g.strokeStyle = now ? INK : '#aeb6b6'; g.lineWidth = 2; g.lineJoin = 'round'; g.beginPath(); s.forEach((p, j) => (j ? g.lineTo(X(p.rpm), Y(p[key] * k)) : g.moveTo(X(p.rpm), Y(p[key] * k)))); g.stroke();
      if (now) {
        for (const p of s) { g.fillStyle = PAPER; g.beginPath(); g.arc(X(p.rpm), Y(p[key] * k), 5, 0, 7); g.fill(); g.fillStyle = INK; g.beginPath(); g.arc(X(p.rpm), Y(p[key] * k), 3.2, 0, 7); g.fill(); }
        const b = s.reduce((a, p) => (p[key] > a[key] ? p : a), s[0]); g.textAlign = X(b.rpm) > w - 130 ? 'right' : 'left'; g.font = `500 14px ${FONT}`; g.fillStyle = INK; g.fillText(`${num(b[key] * k)} at ${num(b.rpm)}`, X(b.rpm) + (X(b.rpm) > w - 130 ? -9 : 9), Math.max(y0 - 4, Y(b[key] * k) - 11)); g.font = `400 13px ${FONT}`;
      }
    });
  });
  g.fillStyle = INK2; const T = ticks(x0, x1, 7); for (const t of T) { g.textAlign = 'center'; g.fillText(tickText(t, T), X(t), h - 10); }
  if (runs.length > 1 && runs[0].length) { g.textAlign = 'right'; g.fillText('grey: previous run', w - R, 11); }
}
