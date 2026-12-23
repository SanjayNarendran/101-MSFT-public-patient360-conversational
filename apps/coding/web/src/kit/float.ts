// The tooltip and the popover: the only surfaces that float, and the only places that use var(--float).

import { h, append, type Child } from './dom';

const themeAt = (el: Element | null): string | undefined => (el?.closest('[data-theme]') as HTMLElement | null)?.dataset.theme;

// Tooltip ---------------------------------------------------------------------------------------------------------------

let tipEl: HTMLElement | null = null;
let tipHide = 0;

function tipNode(): HTMLElement {
  if (tipEl && tipEl.isConnected) return tipEl;
  tipEl = h('div', { class: 'tip', role: 'tooltip' });
  document.body.append(tipEl);
  return tipEl;
}

function place(el: HTMLElement, at: { x: number; y: number } | DOMRect, gap = 14) {
  const vw = innerWidth, vh = innerHeight, r = el.getBoundingClientRect();
  let x: number, y: number;
  if ('width' in at) {
    x = at.left + at.width / 2 - r.width / 2;
    y = at.top - r.height - 8;
    if (y < 8) y = at.bottom + 8;
  } else {
    x = at.x + gap;
    y = at.y + gap + 4;
    if (x + r.width > vw - 8) x = at.x - gap - r.width;
    if (y + r.height > vh - 8) y = at.y - gap - r.height;
  }
  x = Math.max(8, Math.min(vw - r.width - 8, x));
  y = Math.max(8, Math.min(vh - r.height - 8, y));
  el.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
}

export const tip = {
  /** Show content at a point (page coordinates) or over an element. */
  show(content: Child, at: { x: number; y: number } | Element, opts: { theme?: string } = {}) {
    clearTimeout(tipHide);
    const el = tipNode();
    el.replaceChildren();
    append(el, content);
    const theme = opts.theme ?? (at instanceof Element ? themeAt(at) : undefined);
    if (theme) el.dataset.theme = theme; else delete el.dataset.theme;
    place(el, at instanceof Element ? at.getBoundingClientRect() : at);
    el.classList.add('on');
  },
  move(x: number, y: number) { if (tipEl?.classList.contains('on')) place(tipEl, { x, y }); },
  hide(delay = 0) {
    clearTimeout(tipHide);
    tipHide = window.setTimeout(() => tipEl?.classList.remove('on'), delay);
  },
};

/** Elements with data-tip (and optionally data-tip-title) show it on hover and focus. */
export function bindTips(root: HTMLElement | Document = document): () => void {
  const find = (e: Event) => (e.target instanceof Element ? e.target.closest<HTMLElement>('[data-tip]') : null);
  const content = (t: HTMLElement): Child => [t.dataset.tipTitle ? h('span', { class: 'h' }, t.dataset.tipTitle) : null, t.dataset.tip ?? ''];
  const over = (e: Event) => { const t = find(e); if (t) tip.show(content(t), t); };
  const out = (e: Event) => { if (find(e)) tip.hide(60); };
  root.addEventListener('pointerover', over);
  root.addEventListener('pointerout', out);
  root.addEventListener('focusin', over);
  root.addEventListener('focusout', out);
  return () => {
    root.removeEventListener('pointerover', over);
    root.removeEventListener('pointerout', out);
    root.removeEventListener('focusin', over);
    root.removeEventListener('focusout', out);
  };
}

// Popover ---------------------------------------------------------------------------------------------------------------

export interface PopoverHandle { el: HTMLElement; open(): void; close(): void; toggle(): void; readonly isOpen: boolean; destroy(): void }
export interface PopoverOptions { align?: 'start' | 'end'; width?: string; className?: string; label?: string; onOpen?(): void; onClose?(): void }

const openPops = new Set<PopoverHandle>();

/** Close every open popover. True if one was open (Esc uses this before closing the panel). */
export function closePopovers(): boolean {
  const any = openPops.size > 0;
  for (const p of [...openPops]) p.close();
  return any;
}

/** A popover anchored under a button. build() runs each time it opens and gets the close function. */
export function popover(anchor: HTMLElement, build: (close: () => void) => Child, opts: PopoverOptions = {}): PopoverHandle {
  const el = h('div', { class: `pop ${opts.className ?? ''}`.trim(), role: 'dialog', 'aria-label': opts.label ?? '' });
  if (opts.width) el.style.width = opts.width;
  let isOpen = false;
  const position = () => {
    const a = anchor.getBoundingClientRect(), r = el.getBoundingClientRect();
    let x = opts.align === 'end' ? a.right - r.width : a.left;
    x = Math.max(8, Math.min(innerWidth - r.width - 8, x));
    const y = Math.min(a.bottom + 6, innerHeight - r.height - 8);
    el.style.left = `${Math.round(x)}px`;
    el.style.top = `${Math.round(y)}px`;
  };
  const outside = (e: PointerEvent) => {
    if (!el.contains(e.target as Node) && !anchor.contains(e.target as Node)) api.close();
  };
  const api: PopoverHandle = {
    el,
    get isOpen() { return isOpen; },
    open() {
      if (isOpen) return;
      closePopovers();
      isOpen = true;
      openPops.add(api);
      el.replaceChildren();
      append(el, build(() => api.close()));
      const t = themeAt(anchor);
      if (t) el.dataset.theme = t; else delete el.dataset.theme;
      document.body.append(el);
      position();
      anchor.setAttribute('aria-expanded', 'true');
      requestAnimationFrame(() => el.classList.add('on'));
      setTimeout(() => document.addEventListener('pointerdown', outside), 0);
      opts.onOpen?.();
    },
    close() {
      if (!isOpen) return;
      isOpen = false;
      openPops.delete(api);
      el.classList.remove('on');
      anchor.setAttribute('aria-expanded', 'false');
      document.removeEventListener('pointerdown', outside);
      setTimeout(() => { if (!isOpen) el.remove(); }, 260);
      opts.onClose?.();
    },
    toggle() { if (isOpen) api.close(); else api.open(); },
    destroy() { api.close(); el.remove(); },
  };
  anchor.setAttribute('aria-haspopup', 'dialog');
  anchor.setAttribute('aria-expanded', 'false');
  anchor.addEventListener('click', (e) => { e.stopPropagation(); api.toggle(); });
  return api;
}
