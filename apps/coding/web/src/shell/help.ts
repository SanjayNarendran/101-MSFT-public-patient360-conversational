// The help sheet (?): the keys, the view's own keys, how the time strip moves, and where the data comes from.

import { append, h, keyHint, keyName, keys } from '../kit';
import type { ApiState } from '../api';

export class Help {
  readonly el: HTMLElement;
  private _open = false;

  constructor(private data: () => ApiState) {
    this.el = h('div', { class: 'help', role: 'dialog', 'aria-label': 'Keys and gestures', 'aria-hidden': 'true' });
  }

  get isOpen(): boolean { return this._open; }

  toggle(): void { if (this._open) this.close(); else this.open(); }

  open(): void {
    const { app, view } = keys.list();
    const rows = (list: typeof app) => h('dl', null, list.flatMap((b) => [h('dt', null, keyHint(keyName(b.key))), h('dd', null, b.label)]));
    const s = this.data();
    this.el.replaceChildren();
    append(this.el,
      h('h2', null, 'Keys and gestures'),
      rows(app),
      view.length ? [h('div', { class: 'eyebrow' }, 'This view'), rows(view)] : '',
      h('div', { class: 'eyebrow' }, 'The time strip'),
      h('p', null,
        'Drag along the dates to zoom to that stretch; when zoomed in, drag the chart to move it. The wheel or a pinch zooms around the pointer, ',
        'and shift with the wheel, or a sideways swipe, moves along. Double-click, or press the span between − and +, to see the whole range. ',
        'Drag the playhead, or click a moment, to move it; the arrow keys step it from mark to mark.'),
      h('div', { class: 'eyebrow' }, 'Data'),
      h('p', null, s.mode === 'fixture'
        ? `${s.detail || 'The app server is not reachable'}. Every view shows the built-in fixture data, marked Fixture data in the top bar.`
        : s.fixtureUsed ? 'Live from the app server; views the server has no route for yet show fixture data, marked in the top bar.' : 'Live from the app server on this computer.'),
    );
    this._open = true;
    this.el.classList.add('on');
    this.el.setAttribute('aria-hidden', 'false');
  }

  close(): boolean {
    if (!this._open) return false;
    this._open = false;
    this.el.classList.remove('on');
    this.el.setAttribute('aria-hidden', 'true');
    return true;
  }
}
