// The right panel: slides in from the right with the app's easing (cubic-bezier(.32,.72,0,1)); Esc or Close puts it away.

import { append, button, h, tagRow, type Child } from '../kit';

export interface PanelContent {
  eyebrow?: Child;
  title: Child;
  sub?: Child;
  tags?: (string | HTMLElement)[];
  body: Child;
  foot?: Child;
  /** CSS width, e.g. '44rem'. Defaults to --side-w (36rem). */
  width?: string;
}

export class Panel {
  readonly el: HTMLElement;
  private head: HTMLElement;
  private body: HTMLElement;
  private foot: HTMLElement;
  private closeFns = new Set<() => void>();
  private changeFns = new Set<(open: boolean) => void>();
  private _open = false;

  constructor() {
    this.head = h('div', { class: 'side-head' });
    this.body = h('div', { class: 'side-body' });
    this.foot = h('div', { class: 'side-foot' });
    this.el = h('aside', { class: 'side off', 'aria-hidden': 'true', 'aria-label': 'Detail' }, this.head, this.body, this.foot);
  }

  get isOpen(): boolean { return this._open; }

  open(c: PanelContent): void {
    const close = button('Close', { kind: 'ghost', key: 'Esc', onClick: () => this.close() });
    close.classList.add('side-close');
    this.head.replaceChildren(
      c.eyebrow ? h('div', { class: 'eyebrow' }, c.eyebrow) : '',
      h('h2', null, c.title),
      c.sub ? h('div', { class: 'sub' }, c.sub) : '',
      c.tags?.length ? tagRow(c.tags) : '',
      close);
    this.body.replaceChildren();
    append(this.body, c.body);
    this.foot.replaceChildren();
    if (c.foot) append(this.foot, c.foot);
    // The width lives on the stage, so the strip can make room for the panel.
    const stage = this.el.closest<HTMLElement>('.stage');
    if (c.width) stage?.style.setProperty('--side-w', c.width); else stage?.style.removeProperty('--side-w');
    this.body.scrollTop = 0;
    const was = this._open;
    this._open = true;
    this.el.classList.remove('off');
    this.el.setAttribute('aria-hidden', 'false');
    if (!was) for (const fn of this.changeFns) fn(true);
  }

  close(): void {
    if (!this._open) return;
    this._open = false;
    this.el.classList.add('off');
    this.el.setAttribute('aria-hidden', 'true');
    for (const fn of this.closeFns) fn();
    for (const fn of this.changeFns) fn(false);
  }

  onClose(fn: () => void): () => void { this.closeFns.add(fn); return () => { this.closeFns.delete(fn); }; }
  onChange(fn: (open: boolean) => void): () => void { this.changeFns.add(fn); return () => { this.changeFns.delete(fn); }; }

  /** Remove the view's close listeners and shut the panel without animation (between views). */
  reset(): void {
    this.closeFns.clear();
    this.close();
  }
}
