// The hospital spine: a hairline strip over the river, one segment for each hospital, as wide as what is at stake there in
// the river's measure, largest first. The five largest carry their names; the rest say theirs when pointed at. Pointing
// at a hospital eases the river to that hospital's leaks; a click keeps it there (and the scene filters the strips to it),
// and a second click, or Esc, goes back to the whole system.

import { clamp, fitCanvas, fmtNum, h, palette, rem, watchSize, type Palette } from '../../kit';
import type { Measure } from './model';

export interface SpineItem { id: string; name: string; v: number }
export interface SpineEvents {
  hover?(id: string | null): void;
  pick?(id: string | null): void;
}

interface Seg { id: string; name: string; v: number; x0: number; x1: number }

const fmtFor = (m: Measure, v: number) => (m === 'dollars' ? fmtNum(v, 'usd_compact') : fmtNum(v));

export class HospitalSpine {
  readonly el: HTMLElement;
  private canvas: HTMLCanvasElement;
  private tag: HTMLElement;
  private g: CanvasRenderingContext2D;
  private C: Palette;
  private W = 0;
  private H = 0;
  private dpr = 1;
  private items: SpineItem[] = [];
  private segs: Seg[] = [];
  private measure: Measure = 'dollars';
  private hovered: string | null = null;
  private picked: string | null = null;
  private lit: string | null = null;
  private offs: (() => void)[] = [];

  constructor(host: HTMLElement, private ev: SpineEvents = {}) {
    this.canvas = h('canvas', { class: 'sc-spine-c', 'aria-hidden': 'true' });
    this.tag = h('div', { class: 'sc-spine-tag', 'aria-live': 'polite' });
    this.el = h('div', { class: 'sc-spine', role: 'group', 'aria-label': 'Hospitals, by what is at stake' }, this.canvas, this.tag);
    host.append(this.el);
    const f = fitCanvas(this.canvas);
    this.g = f.g; this.W = f.w; this.H = f.h; this.dpr = f.dpr;
    this.C = palette(this.el);
    this.offs.push(watchSize(this.el, () => { const r = fitCanvas(this.canvas); this.g = r.g; this.W = r.w; this.H = r.h; this.dpr = r.dpr; this.layout(); this.draw(); }));
    this.canvas.addEventListener('pointermove', (e) => this.point(this.at(e.clientX)));
    this.canvas.addEventListener('pointerleave', () => this.point(null));
    this.canvas.addEventListener('click', (e) => {
      const id = this.at(e.clientX);
      this.setPicked(id && id !== this.picked ? id : null, true);
    });
  }

  get pickedId(): string | null { return this.picked; }

  retheme(): void { this.C = palette(this.el); this.draw(); }

  set(items: SpineItem[], m: Measure): void {
    this.items = items.filter((x) => x.v > 0).sort((a, b) => b.v - a.v);
    this.measure = m;
    this.layout();
    this.draw();
  }

  /** Keep a hospital (null: the whole system). emit: tell the scene (a click), not when the scene set it. */
  setPicked(id: string | null, emit = false): void {
    if (id === this.picked) return;
    this.picked = id;
    this.draw();
    if (emit) this.ev.pick?.(id);
  }

  /** Light a hospital from elsewhere (a strip pointed at). */
  light(id: string | null): void {
    if (id === this.lit) return;
    this.lit = id;
    this.draw();
  }

  destroy(): void { this.offs.forEach((f) => f()); this.el.remove(); }

  private at(clientX: number): string | null {
    const r = this.canvas.getBoundingClientRect();
    const x = clientX - r.left;
    return this.segs.find((s) => x >= s.x0 && x < s.x1)?.id ?? null;
  }

  private point(id: string | null): void {
    if (id === this.hovered) return;
    this.hovered = id;
    this.canvas.style.cursor = id ? 'pointer' : '';
    this.draw();
    this.ev.hover?.(id);
  }

  private layout(): void {
    const total = this.items.reduce((a, x) => a + x.v, 0);
    const s = rem(1) / 15;
    const min = 3 * s, W = this.W;
    // Each at least a few pixels wide; the rest of the width in proportion.
    const room = Math.max(0, W - min * this.items.length);
    let x = 0;
    this.segs = this.items.map((it) => {
      const w = min + (total ? (it.v / total) * room : 0);
      const seg = { ...it, x0: x, x1: x + w };
      x += w;
      return seg;
    });
  }

  private draw(): void {
    const g = this.g, C = this.C, W = this.W, H = this.H;
    if (!W || !H) return;
    const s = rem(1) / 15;
    g.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    g.clearRect(0, 0, W, H);
    const yb = H - 6 * s;
    const focus = this.hovered ?? this.lit ?? this.picked;
    const max = Math.max(1, ...this.segs.map((x) => x.v));
    // The hairline, a tick at each hospital's start (taller for more at stake) and a bar along each segment.
    g.strokeStyle = C.border;
    g.lineWidth = 1;
    g.beginPath();
    g.moveTo(0, Math.round(yb) + 0.5);
    g.lineTo(W, Math.round(yb) + 0.5);
    g.stroke();
    this.segs.forEach((sg) => {
      const on = sg.id === focus || sg.id === this.picked;
      const th = (4 + 8 * Math.sqrt(sg.v / max)) * s;
      g.fillStyle = on ? C.text : C.text2;
      g.globalAlpha = focus && !on ? 0.45 : 1;
      g.fillRect(Math.round(sg.x0), yb - th, 1, th + 3 * s);
      g.fillRect(sg.x0 + 2, yb - (on ? 2.5 : 1.5) * s, Math.max(1, sg.x1 - sg.x0 - 3), (on ? 3 : 1.5) * s);
      g.globalAlpha = 1;
    });
    // Names: the five largest inside their segments when they fit; the one pointed at or kept, always.
    g.font = `500 ${(11.5 * s).toFixed(1)}px "Fira Sans Condensed"`;
    g.textBaseline = 'alphabetic';
    const named = new Set(this.segs.slice(0, 5).map((x) => x.id));
    if (focus) named.add(focus);
    for (const sg of this.segs) {
      if (!named.has(sg.id)) continue;
      const on = sg.id === focus || sg.id === this.picked;
      const text = `${sg.name} ${fmtFor(this.measure, sg.v)}`;
      const tw = g.measureText(text).width;
      const fits = tw + 8 * s <= sg.x1 - sg.x0;
      if (!fits && !on) continue;
      const x = fits ? sg.x0 + 5 * s : clamp(sg.x0 + 5 * s, 2, W - tw - 4);
      if (!fits) {
        g.fillStyle = C.panel;
        g.fillRect(x - 3 * s, 1, tw + 6 * s, yb - 3 * s);
      }
      g.fillStyle = on ? C.text : C.text2;
      g.fillText(text, x, yb - 5 * s);
    }
    this.tag.textContent = focus ? `${this.segs.find((x) => x.id === focus)?.name ?? ''}` : '';
  }
}
