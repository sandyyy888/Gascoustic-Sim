// Small building blocks of the window: elements, icons, tooltips, menus, splitters, dialogs.
export const $ = (id) => document.getElementById(id);
export const el = (tag, props = {}, ...kids) => { const e = document.createElement(tag); for (const [k, v] of Object.entries(props)) { if (v == null || v === false) continue; if (k in e && k !== 'list' && typeof v !== 'string') e[k] = v; else if (k === 'className' || k === 'textContent' || k === 'value' || k === 'htmlFor') e[k] = v; else e.setAttribute(k, v === true ? '' : v); } e.append(...kids.flat().filter((x) => x != null && x !== false)); return e; };
export const say = (node, t) => { if (node.last !== t) { node.last = t; node.textContent = t; } }; // cheapest way to change a number

const ICON = {
  new: 'M4 2h7l4 4v10H4zM11 2v4h4', open: 'M2 14.5V4h5l2 2h6v2M2 14.5L4.5 8H17l-2.5 6.5z', save: 'M3 3h10l2 2v10H3zM6 3v4h6V3M6 15v-5h6v5', undo: 'M6.5 3.5L3 7l3.5 3.5M3 7h7.5a4 4 0 010 8H7', redo: 'M11.5 3.5L15 7l-3.5 3.5M15 7H7.5a4 4 0 000 8H11',
  select: 'M4 2.5l9.5 7.2-4.2.7 2.3 4.4-2 1-2.2-4.5L4 14z', connect: 'M2 12.5h4.5a2 2 0 002-2v-3a2 2 0 012-2H16M2 9.5v6M16 2.5v6', probe: 'M9 11.5V16M9 3a4.2 4.2 0 100 8.5A4.2 4.2 0 009 3zM6.8 7.3h1.1l1-2 1 3.6.7-1.6h.8', note: 'M3 3.5h12v8.5H8.5L5 15v-3H3z', rotate: 'M14.5 9A5.5 5.5 0 1112.6 4.8M13 2v3.4H9.6', flip: 'M9 2v14M7 4.5L2.5 13H7zM11 4.5l4.5 8.5H11z',
  trash: 'M3.5 5h11M7 5V3h4v2M5 5l.8 10.5h6.4L13 5M7.7 7.5v5.5M10.3 7.5v5.5', plus: 'M9 4v10M4 9h10', minus: 'M4 9h10', fit: 'M3 6.5V3h3.5M11.5 3H15v3.5M15 11.5V15h-3.5M6.5 15H3v-3.5M7 7h4v4H7z', pause: 'M6 3.5v11M12 3.5v11', play: 'M5.5 3l9 6-9 6z', restart: 'M4.5 3.5v11M14 3.5L7 9l7 5.5z',
  sound: 'M2.5 7h3l4-3.2v10.4L5.5 11h-3zM12 6.6a3.4 3.4 0 010 4.8M14 4.4a6.6 6.6 0 010 9.2', mute: 'M2.5 7h3l4-3.2v10.4L5.5 11h-3zM12 7l4 4M16 7l-4 4', search: 'M8 3.2a4.8 4.8 0 100 9.6 4.8 4.8 0 000-9.6zM11.6 11.6L15.5 15.5', close: 'M5 5l8 8M13 5l-8 8', down: 'M5 7l4 4 4-4', right: 'M7 5l4 4-4 4', help: 'M9 2.5a6.5 6.5 0 100 13 6.5 6.5 0 000-13zM7 7.2C7 4.8 11 4.8 11 7.1c0 1.5-2 1.5-2 3M9 12.3v.6', reset: 'M4 9a5 5 0 105-5H5.5M7.5 2L5 4l2.5 2.2', lock: 'M5 8V6a4 4 0 018 0v2M4 8h10v7H4z', record: 'M9 4.5a4.5 4.5 0 100 9 4.5 4.5 0 000-9z', chart: 'M3 3v12h12M5.5 11.5l3-4 2.5 2 4-5.5',
};
export function icon(name, size = 18) { const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg'), p = document.createElementNS('http://www.w3.org/2000/svg', 'path'); s.setAttribute('viewBox', '0 0 18 18'); s.setAttribute('width', size); s.setAttribute('height', size); s.setAttribute('aria-hidden', 'true'); s.classList.add('icon'); p.setAttribute('d', ICON[name] || ''); s.append(p); return s; }
export function button(name, label, run, opt = {}) { const b = el('button', { type: 'button', className: `tool ${opt.className || ''}` }, icon(name), opt.text ? el('span', { textContent: opt.text }) : null); b.setAttribute('aria-label', label); tip(b, label, opt.help, opt.keys); b.onclick = run; return b; }

// --- tooltips --------------------------------------------------------------------------------------------
let bubble = null, wait = null;
export const tip = (node, title, text = '', keys = '') => { node.tipText = [title, text, keys]; return node; };
const hideTip = () => { clearTimeout(wait); if (bubble) bubble.hidden = true; };
export function showTip(node) {
  const [title, text, keys] = node.tipText || []; if (!title) return; bubble ||= document.body.appendChild(el('div', { id: 'bubble', role: 'tooltip' })); bubble.replaceChildren(el('b', {}, title, keys ? el('kbd', { textContent: keys }) : null), text ? el('p', { textContent: text }) : '');
  bubble.hidden = false; const r = node.getBoundingClientRect(), w = bubble.offsetWidth, h = bubble.offsetHeight, side = node.tipSide === 'right'; let x = side ? r.right + 8 : r.left + r.width / 2 - w / 2, y = side ? r.top : r.bottom + 7; if (y + h > innerHeight - 6) y = side ? innerHeight - h - 6 : r.top - h - 7; x = Math.max(6, Math.min(innerWidth - w - 6, x)); bubble.style.left = `${x}px`; bubble.style.top = `${Math.max(4, y)}px`;
}
document.addEventListener('pointerover', (e) => { let n = e.target; while (n && n !== document.body && !n.tipText) n = n.parentElement; if (!n?.tipText) { hideTip(); return; } if (n === hideTip.on && !bubble?.hidden) return; clearTimeout(wait); hideTip.on = n; wait = setTimeout(() => n.isConnected && showTip(n), 450); });
for (const k of ['pointerdown', 'keydown', 'wheel', 'blur']) window.addEventListener(k, hideTip, { capture: true, passive: true });

export function toast(t, sticky) { const e = $('toast'); e.hidden = !t; e.textContent = t ? t[0].toUpperCase() + t.slice(1) : ''; clearTimeout(e.timer); if (t && !sticky) e.timer = setTimeout(() => { e.hidden = true; }, Math.max(4500, t.length * 75)); }

// --- menus ---------------------------------------------------------------------------------------------------
// An entry: {label, keys, run, off, on (a tick), items (a submenu)} or '-' for a line. `off`, `on` may be functions.
const ask = (v) => (typeof v === 'function' ? v() : v);
let openMenus = [];
export function closeMenus(from = 0) { for (const m of openMenus.splice(from)) { m.remove(); m.owner?.setAttribute('aria-expanded', 'false'); } if (!from) bar.active = null; }
function popup(items, place, level, owner) {
  closeMenus(level); const box = el('div', { className: 'menu', role: 'menu' }); box.owner = owner; owner?.setAttribute('aria-expanded', 'true');
  for (const it of ask(items)) {
    if (it === '-') { box.append(el('hr')); continue; } if (!it) continue; if (it.title) { box.append(el('p', { textContent: it.title })); continue; }
    const b = el('button', { type: 'button', role: 'menuitem', tabIndex: -1 }, el('i', { textContent: ask(it.on) ? '✓' : '' }), el('span', { textContent: ask(it.label) }), it.items ? icon('right', 14) : el('kbd', { textContent: it.keys || '' })); if (ask(it.off)) b.disabled = true; if (it.help) tip(b, ask(it.label), it.help).tipSide = 'right';
    const open = () => { if (it.items && !b.disabled) { const r = b.getBoundingClientRect(); popup(it.items, { x: r.right - 3, y: r.top - 5, alt: r.left + 3 }, level + 1, b); } };
    b.onpointerenter = () => { b.focus({ preventScroll: true }); if (it.items) open(); else closeMenus(level + 1); }; b.onclick = () => { if (it.items) { open(); openMenus[level + 1]?.querySelector('button:not(:disabled)')?.focus(); return; } closeMenus(); it.run?.(); }; b.sub = it.items ? open : null; box.append(b);
  }
  document.body.append(box); const w = box.offsetWidth, h = box.offsetHeight; let { x, y } = place; if (x + w > innerWidth - 4) x = place.alt != null ? place.alt - w : innerWidth - w - 4; if (y + h > innerHeight - 4) y = Math.max(4, innerHeight - h - 4); box.style.left = `${Math.max(4, x)}px`; box.style.top = `${y}px`; openMenus[level] = box;
  box.onkeydown = (e) => {
    const L = [...box.querySelectorAll('button:not(:disabled)')], i = L.indexOf(document.activeElement), go = (n) => { L[(n + L.length) % L.length]?.focus(); }; e.stopPropagation();
    if (e.key === 'ArrowDown') go(i + 1); else if (e.key === 'ArrowUp') go(i < 0 ? L.length - 1 : i - 1); else if (e.key === 'Home') go(0); else if (e.key === 'End') go(L.length - 1); else if (e.key === 'ArrowRight') { if (L[i]?.sub) L[i].click(); else bar.step?.(1); } else if (e.key === 'ArrowLeft') { if (level) { closeMenus(level); owner?.focus(); } else bar.step?.(-1); }
    else if (e.key === 'Escape' || e.key === 'Tab') { const o = openMenus[0]?.owner; closeMenus(); (o || document.querySelector('#bench .top'))?.focus(); } else if (e.key.length === 1) { const f = L.find((b, j) => j > i && b.textContent.replace('✓', '').toLowerCase().startsWith(e.key.toLowerCase())) || L.find((b) => b.textContent.replace('✓', '').toLowerCase().startsWith(e.key.toLowerCase())); f?.focus(); } else return; e.preventDefault();
  };
  return box;
}
export function contextMenu(x, y, items) { popup(items, { x, y }, 0, null).querySelector('button:not(:disabled)')?.focus(); }
export function dropMenu(owner, items) { const r = owner.getBoundingClientRect(); popup(items, { x: r.left, y: r.bottom + 2 }, 0, owner).querySelector('button:not(:disabled)')?.focus(); }
document.addEventListener('pointerdown', (e) => { if (openMenus.length && !e.target.closest('.menu') && !e.target.closest('[aria-haspopup]')) closeMenus(); }, true); window.addEventListener('blur', () => closeMenus()); window.addEventListener('resize', () => closeMenus());

const bar = { active: null };
export function menuBar(root, menus) {
  const tops = menus.map(([title, items]) => { const b = el('button', { type: 'button', role: 'menuitem', textContent: title, tabIndex: -1 }); b.setAttribute('aria-haspopup', 'menu'); const open = (focus) => { const r = b.getBoundingClientRect(), m = popup(items, { x: r.left, y: r.bottom }, 0, b); bar.active = b; if (focus) m.querySelector('button:not(:disabled)')?.focus(); }; b.onpointerdown = (e) => { e.preventDefault(); bar.active === b ? closeMenus() : open(false); }; b.onpointerenter = () => { if (bar.active && bar.active !== b) open(false); }; b.onkeydown = (e) => { if (['ArrowDown', 'Enter', ' '].includes(e.key)) { e.preventDefault(); open(true); } else if (e.key === 'ArrowRight') step(1, b); else if (e.key === 'ArrowLeft') step(-1, b); }; b.open = open; return b; });
  const step = (d, from) => { const b = tops[(tops.indexOf(from || bar.active) + d + tops.length) % tops.length]; if (openMenus.length) b.open(true); else b.focus(); }; bar.step = (d) => step(d); tops[0].tabIndex = 0; root.setAttribute('role', 'menubar'); root.append(...tops); return tops;
}

// --- docks ---------------------------------------------------------------------------------------------------------
const memory = (() => { try { return JSON.parse(localStorage.getItem('gascoustic.window') || '{}'); } catch { return {}; } })();
export const recall = (k, v) => memory[k] ?? v; export const keep = (k, v) => { memory[k] = v; try { localStorage.setItem('gascoustic.window', JSON.stringify(memory)); } catch { /* private window: sizes are not remembered */ } };
export function splitter(node, name, axis, sign, lo, hi, first) { // drags change a CSS variable of the shell
  const shell = $('shell'), set = (v) => { const max = hi(); size = Math.max(lo, Math.min(max, v)); shell.style.setProperty(`--${name}`, `${size}px`); }; let size = recall(name, first); set(size); node.setAttribute('role', 'separator'); node.tabIndex = 0; node.setAttribute('aria-orientation', axis === 'x' ? 'vertical' : 'horizontal');
  node.onpointerdown = (e) => { node.setPointerCapture(e.pointerId); const s = axis === 'x' ? e.clientX : e.clientY, o = size; node.classList.add('on'); node.onpointermove = (q) => set(o + sign * ((axis === 'x' ? q.clientX : q.clientY) - s)); node.onpointerup = () => { node.onpointermove = node.onpointerup = null; node.classList.remove('on'); keep(name, size); }; };
  node.ondblclick = () => { set(first); keep(name, size); }; node.onkeydown = (e) => { const d = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[e.key]; if (d) { e.preventDefault(); set(size + d * sign * 20); keep(name, size); } }; window.addEventListener('resize', () => set(size)); return set;
}
export function tabs(head, pages, first, name, onOpen) { // pages: [[id, title, element]]
  const btn = {}, open = (id) => { for (const [k, , e] of pages) { e.hidden = k !== id; btn[k].setAttribute('aria-selected', String(k === id)); btn[k].tabIndex = k === id ? 0 : -1; } keep(name, id); onOpen?.(id); }; const box = el('div', { className: 'tabs', role: 'tablist' });
  for (const [k, title, e] of pages) { const b = (btn[k] = el('button', { type: 'button', role: 'tab', id: `tab-${k}` }, title)); e.setAttribute('role', 'tabpanel'); b.onclick = () => open(k); b.onkeydown = (q) => { const d = { ArrowRight: 1, ArrowLeft: -1 }[q.key]; if (!d) return; const i = pages.findIndex((p) => p[0] === k), n = pages[(i + d + pages.length) % pages.length][0]; open(n); btn[n].focus(); }; box.append(b); }
  head.prepend(box); open(pages.some(([k]) => k === recall(name, first)) ? recall(name, first) : first); return { open, btn };
}

// --- dialogs ---------------------------------------------------------------------------------------------------------
export function dialog(title, body, opt = {}) { // buttons: [[label, run(close), primary]]
  const d = el('dialog', { className: opt.className || '' }), x = el('button', { type: 'button', className: 'tool' }, icon('close')), foot = el('footer'); x.setAttribute('aria-label', 'Close'); const close = () => { d.close(); }; x.onclick = close; d.setAttribute('aria-label', title);
  for (const [label, run, main] of opt.buttons || []) { const b = el('button', { type: 'button', textContent: label, className: main ? 'primary' : '' }); b.onclick = () => run(close, b); foot.append(b); if (main) d.main = b; }
  d.append(el('header', {}, el('h2', { textContent: title }), x), el('div', { className: 'body' }, body), ...(foot.children.length ? [foot] : [])); d.addEventListener('close', () => { opt.onClose?.(); if (!opt.stay) d.remove(); }); d.addEventListener('pointerdown', (e) => { if (e.target === d) { const r = d.getBoundingClientRect(); if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) close(); } });
  d.addEventListener('keydown', (e) => { e.stopPropagation(); if (e.key === 'Enter' && d.main && !e.target.closest('textarea, button, select')) { e.preventDefault(); d.main.click(); } }); document.body.append(d); d.showModal(); return Object.assign(d, { shut: close });
}
export const ask2 = (title, text, yes, run, no = 'Cancel') => dialog(title, el('p', { textContent: text }), { className: 'small', buttons: [[no, (c) => c()], [yes, (c) => { c(); run(); }, true]] });
export function download(name, data, type = 'text/plain') { const u = URL.createObjectURL(data instanceof Blob ? data : new Blob([data], { type })), a = el('a', { href: u, download: name }); a.click(); setTimeout(() => URL.revokeObjectURL(u), 4000); }
