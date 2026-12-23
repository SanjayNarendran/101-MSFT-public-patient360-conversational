// The strip: the bottom panel with the time axis, its playhead and the legend. Its head shows the playhead's date, the
// tags that apply, the zoom buttons (− · the span on screen · +) and the legend.

import { append, fmtDate, fmtDay, fmtStamp, h, legend, tagRow, TimeAxis, type AxisView, type Child, type LegendItem, type TimeAxisOptions } from '../kit';

export interface StripContent {
  /** A fixed title; by default the title is the playhead's date. */
  title?: Child;
  note?: Child;
  tags?: (string | HTMLElement)[];
  legend?: LegendItem[];
  axis?: TimeAxisOptions | null;
}

export class Strip {
  readonly el: HTMLElement;
  private head: HTMLElement;
  private body: HTMLElement;
  private title: HTMLElement;
  private spanBtn: HTMLButtonElement;
  private zoom: HTMLElement;
  private _axis: TimeAxis | null = null;
  private fixedTitle = false;

  constructor() {
    this.title = h('span', { class: 't' });
    this.spanBtn = h('button', { type: 'button', class: 'span', title: 'The stretch on screen; press to see the whole range' });
    const zin = h('button', { type: 'button', title: 'Zoom in' }, '+'), zout = h('button', { type: 'button', title: 'Zoom out' }, '−');
    zin.addEventListener('click', () => void this._axis?.zoomIn());
    zout.addEventListener('click', () => void this._axis?.zoomOut());
    this.spanBtn.addEventListener('click', () => void this._axis?.reset());
    this.zoom = h('div', { class: 'seg zoom', role: 'group', 'aria-label': 'Zoom' }, zout, this.spanBtn, zin);
    this.head = h('div', { class: 'strip-head' });
    this.body = h('div', { class: 'strip-axis' });
    this.el = h('section', { class: 'strip', 'aria-label': 'Time' }, this.head, this.body);
  }

  get axis(): TimeAxis | null { return this._axis; }

  set(c: StripContent): TimeAxis | null {
    this._axis?.destroy();
    this._axis = null;
    this.fixedTitle = c.title != null;
    this.title.replaceChildren();
    if (c.title != null) append(this.title, c.title);
    this.head.replaceChildren(
      this.title,
      c.tags?.length ? tagRow(c.tags) : '',
      c.note ? h('span', { class: 'note' }, c.note) : '',
      h('span', { class: 'spacer' }),
      c.legend?.length ? legend(c.legend) : '',
      c.axis ? this.zoom : '');
    if (c.axis) {
      const user = c.axis;
      this._axis = new TimeAxis(this.body, {
        ...user,
        onView: (v) => { this.onView(v); user.onView?.(v); },
        onPlayhead: (t) => { this.onPlay(t); user.onPlayhead?.(t); },
      });
      this.onView(this._axis.view);
      this.onPlay(this._axis.playhead);
    } else if (!this.fixedTitle) {
      this.title.textContent = '';
    }
    return this._axis;
  }

  clear(): void { this.set({}); }

  private onView(v: AxisView): void {
    this.spanBtn.textContent = v.span;
    this.spanBtn.disabled = !this._axis?.zoomed;
    this.spanBtn.title = this.spanBtn.disabled ? 'The stretch on screen' : 'The stretch on screen; press to see the whole range';
    if (this._axis?.playhead != null) this.onPlay(this._axis.playhead);
  }

  private onPlay(t: number | null): void {
    if (this.fixedTitle) return;
    if (t == null) { this.title.textContent = ''; return; }
    const res = this._axis?.view.res;
    this.title.textContent = res === 'hour' ? fmtStamp(t) : res === 'day' || res === 'week' ? `${fmtDay(t)} ${new Date(t).getFullYear()}` : fmtDate(t);
  }
}
