// Shows the tools in a dialog of the window: a menu first, then the chosen tool.
import { el } from './tools-charts.js';

export async function mountTools(opener, api) {
  const { TOOLS } = await import('./tools.js'); if (!document.querySelector('link[href$="tools.css"]')) document.head.append(el('link', { rel: 'stylesheet', href: '/static/tools.css' }));
  const title = el('h2'), back = el('button', { type: 'button', textContent: 'All tools' }), shut = el('button', { type: 'button', textContent: 'Close' }), body = el('div'); body.style.minHeight = '0'; body.style.height = '100%';
  const dlg = el('dialog', { id: 'dlg-tools' }, el('div', { className: 't-shell' }, el('header', {}, title, back, shut), body)); document.body.append(dlg); let end = null;
  const leave = () => { end?.(); end = null; };
  const show = (t) => { leave(); title.textContent = t.title; back.hidden = false; const box = el('div'); box.style.height = '100%'; body.replaceChildren(box); end = t.open(box, api); };
  const menu = () => { leave(); title.textContent = 'Tools'; back.hidden = true; const groups = [...new Set(TOOLS.map((t) => t.group))]; body.replaceChildren(el('div', { className: 't-menu' }, ...groups.map((g) => el('section', {}, el('h3', { textContent: g }), ...TOOLS.filter((t) => t.group === g).map((t) => { const b = el('button', { type: 'button' }, el('b', { textContent: t.title }), el('span', { textContent: t.summary })); b.onclick = () => show(t); return b; }))))); };
  back.onclick = menu; shut.onclick = () => dlg.close(); dlg.addEventListener('close', leave); opener.addEventListener('click', () => { menu(); dlg.showModal(); });
  return { show: (id) => { if (!dlg.open) dlg.showModal(); show(TOOLS.find((t) => t.id === id)); } };
}
