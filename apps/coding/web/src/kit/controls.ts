// Segmented controls, buttons and key hints. Buttons say what they do: "Approve 3 corrections".

import { h, type Child } from './dom';

export interface SegItem<T extends string> { value: T; label: Child; title?: string; tone?: 'blue' }
export interface SegHandle<T extends string> {
  el: HTMLElement;
  readonly value: T;
  set(v: T, emit?: boolean): void;
  disable(v: T, disabled: boolean): void;
}

export function seg<T extends string>(items: SegItem<T>[], value: T, onChange?: (v: T) => void, opts: { label?: string; small?: boolean } = {}): SegHandle<T> {
  let cur = value;
  const btns = new Map<T, HTMLButtonElement>();
  const el = h('div', { class: `seg${opts.small ? ' small' : ''}`, role: 'group', 'aria-label': opts.label ?? '' });
  for (const it of items) {
    const b = h('button', { type: 'button', title: it.title, 'aria-pressed': String(it.value === cur), class: it.tone ?? '' }, it.label);
    b.addEventListener('click', () => api.set(it.value, true));
    btns.set(it.value, b);
    el.append(b);
  }
  const api: SegHandle<T> = {
    el,
    get value() { return cur; },
    set(v, emit = false) {
      const changed = v !== cur;
      cur = v;
      for (const [k, b] of btns) b.setAttribute('aria-pressed', String(k === v));
      if (emit && changed) onChange?.(v);
    },
    disable(v, disabled) { const b = btns.get(v); if (b) b.disabled = disabled; },
  };
  return api;
}

export type ButtonKind = 'outline' | 'primary' | 'hot' | 'ghost';

export function button(label: Child, opts: { kind?: ButtonKind; key?: string; title?: string; onClick?: (e: MouseEvent) => void; disabled?: boolean } = {}): HTMLButtonElement {
  const b = h('button', { type: 'button', class: `btn${opts.kind && opts.kind !== 'outline' ? ` ${opts.kind}` : ''}`, title: opts.title, disabled: opts.disabled }, label, opts.key ? keyHint(opts.key) : null);
  if (opts.onClick) b.addEventListener('click', opts.onClick);
  return b;
}

export function keyHint(k: string): HTMLElement {
  return h('span', { class: 'key', 'aria-hidden': 'true' }, k);
}
