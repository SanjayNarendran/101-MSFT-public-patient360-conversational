// The time axis. One linear scale over a domain, seen through a zoom window {f0, f1} (fractions of the domain), drawn on
// Canvas 2D. It follows the hospital command center's i5 timeline (after Patient360's):
//   - the wheel or a pinch zooms around the pointer; shift + wheel or a sideways swipe pans;
//   - pressing and dragging along the dates brushes a stretch to zoom to; when zoomed in, dragging the chart moves it;
//   - double-click shows the whole range again; zooms from buttons glide over 450 ms;
//   - a playhead with a date pill, dragged or clicked, snaps to the events it is given;
//   - an optional minimap under the dates shows the window on the whole range; drag it to move.
// Views draw their marks through layers: functions that get the frame (scales, chart box, colours, hatches).

import { timeDay, timeHour, timeMonday, timeMonth, timeYear, type TimeInterval } from 'd3';
import { fitCanvas, roundRect, watchSize } from './canvas';
import { canvasHatches, type HatchColor } from './hatch';
import { clamp, ease, lerp, reducedMotion } from './motion';
import { fmtDate, fmtDay, fmtHour, fmtMonth, fmtSpan, fmtStamp, monthShort, toMs, wallNow, weekday, type TimeLike } from './format';
import { fonts, onTheme, palette, type Palette } from './theme';

export type Resolution = 'year' | 'quarter' | 'month' | 'week' | 'day' | 'hour';

export interface AxisFrame {
  g: CanvasRenderingContext2D;
  /** Time (ms) to x in CSS pixels. */
  x(t: number): number;
  /** x in CSS pixels to time (ms). */
  t(x: number): number;
  x0: number; x1: number; y0: number; y1: number; w: number; h: number;
  /** The visible stretch. */
  t0: number; t1: number;
  now: number | null; playhead: number | null;
  res: Resolution;
  colors: Palette;
  hatch: Record<HatchColor, CanvasPattern>;
  font: ReturnType<typeof fonts>;
  dpr: number;
}
export type AxisLayer = (f: AxisFrame) => void;

export interface AxisView { f0: number; f1: number; t0: number; t1: number; res: Resolution; span: string }

export interface TimeAxisOptions {
  domain: [TimeLike, TimeLike];
  /** The default is the system zone's wall clock now (wallNow()), the frame server times are in; null hides it. */
  now?: TimeLike | null;
  /** null hides the playhead; the default is now. */
  playhead?: TimeLike | null;
  /** 'forecast' hatches everything after now. */
  future?: 'forecast' | 'none';
  layers?: AxisLayer[];
  detents?: TimeLike[];
  minimap?: boolean;
  /** Year ticks (1 January, labelled where there's room) on the minimap. */
  miniYears?: boolean;
  margin?: { left?: number; right?: number };
  label?: string;
  onView?(v: AxisView): void;
  onPlayhead?(t: number): void;
  onBrush?(t0: number, t1: number): void;
}

const HOUR = 3600e3, DAY = 24 * HOUR;
const PILL_ROW = 24, AXIS_H = 22, MINI_H = 10, MINI_GAP = 8;

interface TickPlan { every: TimeInterval; minor: TimeInterval | null; res: Resolution; approx: number; min: number; label: (d: Date, first: boolean) => { text: string; strong: boolean } }

const plans: TickPlan[] = [
  { every: timeHour, minor: null, res: 'hour', approx: HOUR, min: 58, label: (d) => (d.getHours() === 0 ? { text: fmtDay(d), strong: true } : { text: fmtHour(d), strong: false }) },
  { every: timeHour.every(3)!, minor: timeHour, res: 'hour', approx: 3 * HOUR, min: 62, label: (d) => (d.getHours() === 0 ? { text: fmtDay(d), strong: true } : { text: fmtHour(d), strong: false }) },
  { every: timeHour.every(6)!, minor: timeHour.every(3)!, res: 'hour', approx: 6 * HOUR, min: 66, label: (d) => (d.getHours() === 0 ? { text: fmtDay(d), strong: true } : { text: fmtHour(d), strong: false }) },
  { every: timeHour.every(12)!, minor: timeHour.every(6)!, res: 'day', approx: 12 * HOUR, min: 70, label: (d) => (d.getHours() === 0 ? { text: fmtDay(d), strong: true } : { text: 'noon', strong: false }) },
  { every: timeDay, minor: timeHour.every(6)!, res: 'day', approx: DAY, min: 64, label: (d, first) => (d.getDate() === 1 || first ? { text: `${weekday(d)} ${d.getDate()} ${monthShort(d)}`, strong: true } : { text: `${weekday(d)} ${d.getDate()}`, strong: false }) },
  { every: timeMonday, minor: timeDay, res: 'week', approx: 7 * DAY, min: 62, label: (d, first) => (first || d.getDate() <= 7 ? { text: `${d.getDate()} ${monthShort(d)}`, strong: true } : { text: `${d.getDate()}`, strong: false }) },
  { every: timeMonth, minor: timeMonday, res: 'month', approx: 30.4 * DAY, min: 44, label: (d, first) => (d.getMonth() === 0 || first ? { text: fmtMonth(d), strong: true } : { text: monthShort(d), strong: false }) },
  { every: timeMonth.every(3)!, minor: timeMonth, res: 'quarter', approx: 91 * DAY, min: 70, label: (d) => ({ text: fmtMonth(d), strong: d.getMonth() === 0 }) },
  { every: timeYear, minor: timeMonth.every(3)!, res: 'year', approx: 365 * DAY, min: 48, label: (d) => ({ text: String(d.getFullYear()), strong: true }) },
];

export class TimeAxis {
  readonly el: HTMLCanvasElement;
  private o: TimeAxisOptions;
  private T0: number;
  private T1: number;
  private now: number | null;
  private play: number | null;
  private layers: AxisLayer[];
  private detents: number[];
  private v = { f0: 0, f1: 1 };
  private target = { f0: 0, f1: 1 };
  private anim: { t0: number; ms: number; from: { f0: number; f1: number }; to: { f0: number; f1: number }; res: () => void } | null = null;
  private dirty = true;
  private raf = 0;
  private w = 0;
  private h = 0;
  private dpr = 1;
  private g: CanvasRenderingContext2D;
  private C: Palette;
  private H: Record<HatchColor, CanvasPattern>;
  private brush: { a: number; b: number } | null = null;
  private drag: null | { mode: 'brush' | 'pan' | 'play' | 'mini'; x: number; f0: number; moved: boolean; grab?: number } = null;
  private pillBox: [number, number, number, number] | null = null;
  private wheelAcc = { zoom: 0, pan: 0, anchor: 0.5, raf: 0 };
  private offs: (() => void)[] = [];
  private lastView = '';

  constructor(host: HTMLElement, opts: TimeAxisOptions) {
    this.o = opts;
    this.T0 = toMs(opts.domain[0]);
    this.T1 = Math.max(this.T0 + HOUR, toMs(opts.domain[1]));
    this.now = opts.now === null ? null : toMs(opts.now ?? wallNow());
    this.play = opts.playhead === null ? null : opts.playhead != null ? toMs(opts.playhead) : this.now;
    this.layers = opts.layers ?? [];
    this.detents = (opts.detents ?? []).map(toMs).sort((a, b) => a - b);
    this.el = document.createElement('canvas');
    this.el.className = 'taxis';
    this.el.tabIndex = 0;
    this.el.setAttribute('role', 'slider');
    this.el.setAttribute('aria-label', opts.label ?? 'Time');
    this.el.style.cssText = 'display:block;width:100%;height:100%;touch-action:none;';
    host.append(this.el);
    const f = fitCanvas(this.el);
    this.g = f.g;
    this.w = f.w; this.h = f.h; this.dpr = f.dpr;
    this.C = palette(host);
    this.H = this.hatches();
    this.offs.push(watchSize(this.el, () => this.resize()));
    this.offs.push(onTheme(() => requestAnimationFrame(() => this.retheme())));
    this.bind();
    document.fonts?.ready.then(() => this.request());
    this.request();
  }

  // Public ---------------------------------------------------------------------------------------------------------------

  get view(): AxisView {
    const t0 = this.tOfF(this.v.f0), t1 = this.tOfF(this.v.f1);
    return { f0: this.v.f0, f1: this.v.f1, t0, t1, res: this.res(), span: this.spanLabel() };
  }
  get zoomed(): boolean { return this.target.f1 - this.target.f0 < 0.999; }
  get playhead(): number | null { return this.play; }
  get factor(): number { return 1 / (this.target.f1 - this.target.f0); }

  /** "14 months", "10 days", "9 hours": the stretch on screen. */
  spanLabel(): string { return fmtSpan(this.tOfF(this.target.f1) - this.tOfF(this.target.f0)); }

  setLayers(layers: AxisLayer[]): void { this.layers = layers; this.request(); }
  addLayer(layer: AxisLayer): () => void { this.layers.push(layer); this.request(); return () => { this.layers = this.layers.filter((l) => l !== layer); this.request(); }; }
  setDetents(ts: TimeLike[]): void { this.detents = ts.map(toMs).sort((a, b) => a - b); }
  setNow(t: TimeLike | null): void { this.now = t == null ? null : toMs(t); this.request(); }
  setDomain(domain: [TimeLike, TimeLike], keepView = false): void {
    const a = this.tOfF(this.target.f0), b = this.tOfF(this.target.f1);
    this.T0 = toMs(domain[0]);
    this.T1 = Math.max(this.T0 + HOUR, toMs(domain[1]));
    if (keepView) this.setWindow(this.fOfT(a), this.fOfT(b), 0); else this.setWindow(0, 1, 0);
  }
  redraw(): void { this.request(); }

  setPlayhead(t: TimeLike | null, opts: { animate?: boolean; emit?: boolean } = {}): Promise<void> {
    if (t == null) { this.play = null; this.request(); return Promise.resolve(); }
    const to = clamp(toMs(t), this.T0, this.T1);
    const from = this.play ?? to;
    const done = () => { if (opts.emit !== false) this.o.onPlayhead?.(this.play!); };
    if (!opts.animate || reducedMotion()) { this.play = to; this.request(); done(); return Promise.resolve(); }
    return new Promise((res) => {
      const t0 = performance.now(), ms = 900;
      const step = (n: number) => {
        const u = Math.min(1, (n - t0) / ms);
        this.play = lerp(from, to, ease.app(u));
        this.request();
        if (u < 1) requestAnimationFrame(step); else { done(); res(); }
      };
      requestAnimationFrame(step);
    });
  }

  /** Zoom by factor k around an anchor (0 left edge, 1 right edge of the visible window). */
  zoomTo(k: number, anchor = 0.5, ms = 450): Promise<void> {
    const maxK = (this.T1 - this.T0) / (2 * HOUR);
    k = clamp(k, 1, Math.max(1, maxK));
    if (k <= 1.001) return this.setWindow(0, 1, ms);
    const at = this.target.f0 + anchor * (this.target.f1 - this.target.f0), span = 1 / k;
    const a = clamp(at - anchor * span, 0, 1 - span);
    return this.setWindow(a, a + span, ms);
  }
  zoomIn(ms = 450): Promise<void> { return this.zoomTo(this.factor * 2, this.anchorForPlayhead(), ms); }
  zoomOut(ms = 450): Promise<void> { return this.zoomTo(this.factor / 2, this.anchorForPlayhead(), ms); }
  reset(ms = 450): Promise<void> { return this.setWindow(0, 1, ms); }
  /** Glide to show a stretch of time. */
  zoomRange(t0: TimeLike, t1: TimeLike, ms = 450): Promise<void> {
    const a = this.fOfT(toMs(t0)), b = this.fOfT(toMs(t1));
    return this.setWindow(Math.min(a, b), Math.max(a, b), ms);
  }
  /** Move the window so its left edge sits at fraction f of the domain. */
  panTo(f: number, ms = 0): Promise<void> {
    const span = this.target.f1 - this.target.f0;
    if (span >= 1) return Promise.resolve();
    const a = clamp(f, 0, 1 - span);
    return this.setWindow(a, a + span, ms);
  }

  destroy(): void {
    cancelAnimationFrame(this.raf);
    cancelAnimationFrame(this.wheelAcc.raf);
    this.offs.forEach((f) => f());
    this.el.remove();
  }

  // Scales ---------------------------------------------------------------------------------------------------------------

  private get x0(): number { return this.o.margin?.left ?? 14; }
  private get x1(): number { return this.w - (this.o.margin?.right ?? 14); }
  private fOfT(t: number): number { return (t - this.T0) / (this.T1 - this.T0); }
  private tOfF(f: number): number { return this.T0 + f * (this.T1 - this.T0); }
  private xOf = (t: number): number => this.x0 + ((this.fOfT(t) - this.v.f0) / (this.v.f1 - this.v.f0)) * (this.x1 - this.x0);
  private tOf = (x: number): number => this.tOfF(this.v.f0 + ((x - this.x0) / (this.x1 - this.x0)) * (this.v.f1 - this.v.f0));
  private anchorForPlayhead(): number {
    if (this.play == null) return 0.5;
    const f = (this.fOfT(this.play) - this.target.f0) / (this.target.f1 - this.target.f0);
    return f >= 0 && f <= 1 ? f : 0.5;
  }
  private plan(): TickPlan {
    const pxPerMs = (this.x1 - this.x0) / Math.max(1, this.tOfF(this.v.f1) - this.tOfF(this.v.f0));
    const s = fonts().scale;
    return plans.find((p) => p.approx * pxPerMs >= p.min * s) ?? plans[plans.length - 1]!;
  }
  private res(): Resolution { return this.plan().res; }

  private get geo() {
    const mini = this.o.minimap ? MINI_H + MINI_GAP : 0;
    const y1 = this.h - AXIS_H - mini;
    return { y0: PILL_ROW, y1, axisY: y1, miniY: this.h - MINI_H - 2 };
  }

  // Animation -----------------------------------------------------------------------------------------------------------

  private setWindow(f0: number, f1: number, ms: number): Promise<void> {
    const maxK = (this.T1 - this.T0) / (2 * HOUR);
    let a = clamp(f0, 0, 1), b = clamp(f1, 0, 1);
    if (b - a < 1 / maxK) { const c = (a + b) / 2; a = clamp(c - 0.5 / maxK, 0, 1 - 1 / maxK); b = a + 1 / maxK; }
    this.target = { f0: a, f1: b };
    this.anim?.res();
    if (ms <= 0 || reducedMotion()) {
      this.anim = null;
      this.v = { ...this.target };
      this.request();
      this.emitView();
      return Promise.resolve();
    }
    return new Promise((res) => {
      this.anim = { t0: performance.now(), ms, from: { ...this.v }, to: { ...this.target }, res };
      this.request();
    });
  }

  /** Glide in log space, so a deep zoom reads as one move. */
  private stepAnim(now: number): boolean {
    const A = this.anim;
    if (!A) return false;
    const u = Math.min(1, (now - A.t0) / A.ms), e = ease.inOut(u);
    const sa = A.from.f1 - A.from.f0, sb = A.to.f1 - A.to.f0;
    const span = Math.exp(lerp(Math.log(sa), Math.log(sb), e));
    const wgt = Math.abs(sb - sa) < 1e-9 ? e : (1 / span - 1 / sa) / (1 / sb - 1 / sa);
    const c = lerp((A.from.f0 + A.from.f1) / 2, (A.to.f0 + A.to.f1) / 2, wgt);
    this.v = { f0: c - span / 2, f1: c + span / 2 };
    if (u >= 1) {
      this.v = { ...A.to };
      this.anim = null;
      A.res();
      this.emitView();
    }
    return true;
  }

  private emitView(): void {
    const v = this.view;
    const k = `${v.f0.toFixed(6)}:${v.f1.toFixed(6)}`;
    if (k === this.lastView) return;
    this.lastView = k;
    this.o.onView?.(v);
  }

  private request(): void {
    this.dirty = true;
    if (this.raf) return;
    this.raf = requestAnimationFrame((n) => this.frame(n));
  }

  private frame(now: number): void {
    this.raf = 0;
    const moving = this.stepAnim(now);
    if (moving || this.dirty) {
      this.dirty = false;
      this.draw();
    }
    if (this.anim) this.request();
  }

  private resize(): void {
    const f = fitCanvas(this.el);
    this.g = f.g; this.w = f.w; this.h = f.h; this.dpr = f.dpr;
    this.H = this.hatches();
    // Resizing clears the canvas; draw before this frame paints, or a container that animates its size shows it blank
    if (this.w && this.h) { this.dirty = false; this.draw(); }
    this.request();
  }

  private retheme(): void {
    this.C = palette(this.el);
    this.H = this.hatches();
    this.request();
  }

  private hatches() {
    const C = this.C;
    return canvasHatches(this.g, { accent: C.accent, blue: C.blue, ink: C.text2, faint: C.faint, fail: C.fail, text: C.text }, this.dpr || undefined);
  }

  // Drawing --------------------------------------------------------------------------------------------------------------

  private draw(): void {
    const { g, C } = this;
    if (!this.w) { this.resize(); if (!this.w) return; }
    const F = fonts();
    const { y0, y1, axisY } = this.geo;
    const x0 = this.x0, x1 = this.x1;
    g.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    g.clearRect(0, 0, this.w, this.h);
    const plan = this.plan();
    const t0 = this.tOf(x0), t1 = this.tOf(x1);

    // The future, hatched as a forecast
    if (this.o.future === 'forecast' && this.now != null) {
      const xn = clamp(this.xOf(this.now), x0, x1);
      if (xn < x1) {
        g.save();
        g.globalAlpha = 0.55;
        g.fillStyle = this.H.faint;
        g.fillRect(xn, y0, x1 - xn, y1 - y0);
        g.restore();
      }
    }

    // Grid at the labelled ticks
    const majors = plan.every.range(new Date(t0 - 1), new Date(t1 + 1)).map((d) => d.getTime());
    g.strokeStyle = C.grid;
    g.lineWidth = 1;
    g.beginPath();
    for (const t of majors) { const x = Math.round(this.xOf(t)) + 0.5; if (x < x0 || x > x1) continue; g.moveTo(x, y0); g.lineTo(x, y1); }
    g.stroke();

    // The views' marks, clipped to the chart
    const frame: AxisFrame = {
      g, x: this.xOf, t: this.tOf, x0, x1, y0, y1, w: this.w, h: this.h, t0, t1, now: this.now, playhead: this.play,
      res: plan.res, colors: C, hatch: this.H, font: F, dpr: this.dpr,
    };
    for (const layer of this.layers) {
      g.save();
      g.beginPath();
      g.rect(x0 - 1, y0 - 2, x1 - x0 + 2, y1 - y0 + 2);
      g.clip();
      try { layer(frame); } catch (err) { console.error(err); }
      g.restore();
    }

    // The axis: a hairline, ticks, labels
    g.strokeStyle = C.borderStrong;
    g.beginPath();
    g.moveTo(x0, axisY + 0.5);
    g.lineTo(x1, axisY + 0.5);
    g.stroke();
    if (plan.minor) {
      g.strokeStyle = C.border;
      g.beginPath();
      for (const d of plan.minor.range(new Date(t0), new Date(t1))) {
        const x = Math.round(this.xOf(d.getTime())) + 0.5;
        g.moveTo(x, axisY); g.lineTo(x, axisY + 3);
      }
      g.stroke();
    }
    g.font = F.label;
    g.textBaseline = 'alphabetic';
    let lastRight = -Infinity, first = true;
    for (const t of majors) {
      const x = this.xOf(t);
      if (x < x0 - 0.5 || x > x1 + 0.5) continue;
      g.strokeStyle = C.borderStrong;
      g.beginPath();
      g.moveTo(Math.round(x) + 0.5, axisY);
      g.lineTo(Math.round(x) + 0.5, axisY + 5);
      g.stroke();
      const lab = plan.label(new Date(t), first);
      const tw = g.measureText(lab.text).width;
      const lx = Math.min(x + 4, x1 - tw);
      if (lx <= lastRight + 8) continue;
      g.fillStyle = lab.strong ? C.text2 : C.faint;
      g.fillText(lab.text, lx, axisY + 15);
      lastRight = lx + tw;
      first = false;
    }

    // Now
    if (this.now != null) {
      const xn = this.xOf(this.now);
      if (xn >= x0 - 0.5 && xn <= x1 + 0.5) {
        g.strokeStyle = C.text2;
        g.lineWidth = 1;
        g.beginPath();
        g.moveTo(Math.round(xn) + 0.5, y0 - 6);
        g.lineTo(Math.round(xn) + 0.5, axisY + 5);
        g.stroke();
        const nearPlay = this.play != null && Math.abs(this.xOf(this.play) - xn) < 120;
        if (!nearPlay) {
          g.font = F.label;
          g.fillStyle = C.text2;
          const tw = g.measureText('Now').width;
          g.fillText('Now', xn + 5 + tw > x1 ? xn - 5 - tw : xn + 5, y0 - 8);
        }
      }
    }

    // Playhead and its pill
    this.pillBox = null;
    if (this.play != null) {
      const x = this.xOf(this.play);
      if (x >= x0 - 1 && x <= x1 + 1) {
        g.strokeStyle = C.text;
        g.lineWidth = this.drag?.mode === 'play' ? 2.2 : 1.6;
        g.beginPath();
        g.moveTo(Math.round(x) + 0.5, y0 - 3);
        g.lineTo(Math.round(x) + 0.5, axisY);
        g.stroke();
        const lab = plan.res === 'hour' ? fmtStamp(this.play, this.now ?? wallNow()) : plan.res === 'day' || plan.res === 'week' ? fmtDay(this.play) : fmtDate(this.play);
        g.font = F.pill;
        const pw = g.measureText(lab).width + 14, ph = 18;
        const px = clamp(x - pw / 2, 2, this.w - pw - 2), py = y0 - ph - 4;
        g.fillStyle = C.text;
        roundRect(g, px, py, pw, ph, 3);
        g.fill();
        g.fillStyle = C.bg;
        g.fillText(lab, px + 7, py + 13);
        this.pillBox = [px, py, px + pw, py + ph];
      }
    }

    // Brush
    if (this.brush && Math.abs(this.brush.b - this.brush.a) > 2) {
      const a = Math.min(this.brush.a, this.brush.b), b = Math.max(this.brush.a, this.brush.b);
      g.save();
      g.globalAlpha = 0.09;
      g.fillStyle = C.text;
      g.fillRect(a, y0, b - a, axisY - y0 + AXIS_H - 4);
      g.restore();
      g.strokeStyle = C.text;
      g.lineWidth = 1;
      g.strokeRect(Math.round(a) + 0.5, y0 + 0.5, Math.round(b - a) - 1, axisY - y0 + AXIS_H - 5);
      const s = `${fmtDate(this.tOf(a))} to ${fmtDate(this.tOf(b))}`;
      g.font = F.pill;
      const tw = g.measureText(s).width;
      const lx = clamp(a + 6, x0, x1 - tw - 6);
      g.fillStyle = C.bg;
      g.fillRect(lx - 4, y0 + 3, tw + 8, 16);
      g.fillStyle = C.text;
      g.fillText(s, lx, y0 + 15);
    }

    if (this.o.minimap) this.drawMini();
  }

  private drawMini(): void {
    const { g, C } = this;
    const { miniY } = this.geo;
    const x0 = this.x0, x1 = this.x1, w = x1 - x0;
    g.fillStyle = C.surface2;
    g.fillRect(x0, miniY, w, MINI_H);
    if (this.o.miniYears) {
      // A tick at each 1 January; each year's number at the start of its stretch, where it fits.
      g.font = '400 11px "Fira Mono"';
      const starts = [this.T0];
      for (let y = new Date(this.T0).getFullYear() + 1; new Date(y, 0, 1).getTime() < this.T1; y++) starts.push(new Date(y, 0, 1).getTime());
      starts.forEach((t, i) => {
        const xt = Math.round(x0 + this.fOfT(t) * w);
        const xe = x0 + this.fOfT(starts[i + 1] ?? this.T1) * w;
        if (i > 0) { g.fillStyle = C.borderStrong; g.fillRect(xt, miniY, 1, MINI_H); }
        const label = String(new Date(t).getFullYear());
        if (xe - xt > g.measureText(label).width + 8) { g.fillStyle = C.faint; g.fillText(label, xt + 3, miniY + MINI_H - 1); }
      });
    }
    if (this.now != null) {
      const xn = x0 + this.fOfT(this.now) * w;
      g.fillStyle = C.text2;
      g.fillRect(Math.round(xn), miniY - 2, 1, MINI_H + 4);
    }
    const a = x0 + this.v.f0 * w, b = x0 + this.v.f1 * w;
    g.strokeStyle = this.zoomed ? C.text : C.borderStrong;
    g.lineWidth = this.zoomed ? 1.4 : 1;
    g.strokeRect(Math.round(a) + 0.5, miniY - 1.5, Math.max(3, Math.round(b - a) - 1), MINI_H + 3);
  }

  // Hands --------------------------------------------------------------------------------------------------------------------

  private pt(e: MouseEvent): [number, number] {
    const r = this.el.getBoundingClientRect();
    return [e.clientX - r.left, e.clientY - r.top];
  }
  private inAxis(y: number): boolean { const { axisY } = this.geo; return y >= axisY - 2 && y <= axisY + AXIS_H; }
  private inMini(y: number): boolean { return !!this.o.minimap && y >= this.geo.miniY - 4; }
  private nearPlay(x: number, y: number): boolean {
    if (this.play == null) return false;
    const p = this.pillBox;
    if (p && x >= p[0] - 3 && x <= p[2] + 3 && y >= p[1] - 3 && y <= p[3] + 3) return true;
    return Math.abs(this.xOf(this.play) - x) < 5 && y > this.geo.y0 - 6 && y < this.geo.axisY;
  }
  private snap(t: number): number {
    if (!this.detents.length) return t;
    let best = t, bd = Infinity;
    for (const d of this.detents) { const dx = Math.abs(this.xOf(d) - this.xOf(t)); if (dx < bd) { bd = dx; best = d; } }
    return bd <= 10 ? best : t;
  }
  private movePlay(x: number): void {
    const t = this.snap(clamp(this.tOf(clamp(x, this.x0, this.x1)), this.T0, this.T1));
    if (t === this.play) return;
    this.play = t;
    this.request();
    this.o.onPlayhead?.(t);
  }

  private bind(): void {
    const el = this.el;
    const down = (e: PointerEvent) => {
      if (e.button !== 0) return;
      const [x, y] = this.pt(e);
      el.focus({ preventScroll: true });
      el.setPointerCapture(e.pointerId);
      if (this.inMini(y)) {
        const f = clamp((x - this.x0) / (this.x1 - this.x0), 0, 1), span = this.target.f1 - this.target.f0;
        const inside = f >= this.target.f0 && f <= this.target.f1;
        this.drag = { mode: 'mini', x, f0: this.target.f0, moved: false, grab: inside ? f - this.target.f0 : span / 2 };
        if (!inside) void this.panTo(f - span / 2);
        return;
      }
      if (this.nearPlay(x, y)) { this.drag = { mode: 'play', x, f0: this.v.f0, moved: false }; this.request(); return; }
      if (this.inAxis(y)) { this.drag = { mode: 'brush', x, f0: this.v.f0, moved: false }; this.brush = { a: clamp(x, this.x0, this.x1), b: clamp(x, this.x0, this.x1) }; return; }
      this.drag = { mode: 'pan', x, f0: this.target.f0, moved: false };
    };
    const move = (e: PointerEvent) => {
      const [x, y] = this.pt(e);
      const d = this.drag;
      if (!d) {
        el.style.cursor = this.inMini(y) ? 'pointer' : this.nearPlay(x, y) ? 'ew-resize' : this.inAxis(y) ? 'col-resize' : this.zoomed ? 'grab' : 'pointer';
        return;
      }
      if (Math.abs(x - d.x) > 3) d.moved = true;
      if (d.mode === 'mini') { void this.panTo((x - this.x0) / (this.x1 - this.x0) - (d.grab ?? 0)); return; }
      if (d.mode === 'play') { this.movePlay(x); return; }
      if (d.mode === 'brush') { this.brush = { a: this.brush!.a, b: clamp(x, this.x0, this.x1) }; this.request(); return; }
      if (d.mode === 'pan' && d.moved && this.zoomed) {
        el.style.cursor = 'grabbing';
        const span = this.target.f1 - this.target.f0;
        void this.panTo(d.f0 - ((x - d.x) / (this.x1 - this.x0)) * span);
      }
    };
    const up = (e: PointerEvent) => {
      const [x] = this.pt(e);
      const d = this.drag;
      this.drag = null;
      el.style.cursor = '';
      if (!d) return;
      if (d.mode === 'brush') {
        const a = Math.min(this.brush!.a, this.brush!.b), b = Math.max(this.brush!.a, this.brush!.b);
        this.brush = null;
        this.request();
        if (b - a > 8) {
          const ta = this.tOf(a), tb = this.tOf(b);
          this.o.onBrush?.(ta, tb);
          void this.zoomRange(ta, tb, 450);
        }
        return;
      }
      if (d.mode === 'play') { this.request(); return; }
      if (d.mode === 'pan' && !d.moved) this.movePlay(x);
    };
    el.addEventListener('pointerdown', down);
    el.addEventListener('pointermove', move);
    el.addEventListener('pointerup', up);
    el.addEventListener('pointercancel', () => { this.drag = null; this.brush = null; this.request(); });
    el.addEventListener('dblclick', (e) => { e.preventDefault(); void this.reset(450); });
    el.addEventListener('wheel', (e) => this.wheel(e), { passive: false });
    el.addEventListener('keydown', (e) => this.key(e));
  }

  /** The wheel and a pinch zoom around the pointer; shift + wheel or a sideways swipe pans. Summed once a frame. */
  private wheel(e: WheelEvent): void {
    e.preventDefault();
    const [x] = this.pt(e);
    const unit = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? 400 : 1;
    const dx = e.deltaX * unit, dy = e.deltaY * unit;
    const A = this.wheelAcc;
    if ((e.shiftKey || Math.abs(dx) > Math.abs(dy)) && !e.ctrlKey) A.pan += Math.abs(dx) > Math.abs(dy) ? dx : dy;
    else A.zoom += dy * (e.ctrlKey ? 0.01 : 0.0025);
    A.anchor = clamp((x - this.x0) / (this.x1 - this.x0), 0, 1);
    if (A.raf) return;
    A.raf = requestAnimationFrame(() => {
      A.raf = 0;
      if (A.zoom) void this.zoomTo(this.factor * Math.exp(-A.zoom), A.anchor, 0);
      else if (A.pan && this.zoomed) void this.panTo(this.target.f0 + (A.pan / (this.x1 - this.x0)) * (this.target.f1 - this.target.f0));
      A.zoom = 0;
      A.pan = 0;
    });
  }

  private key(e: KeyboardEvent): void {
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    const step = (dir: number) => {
      if (this.play == null) return;
      const ds = this.detents;
      let t: number | undefined;
      if (ds.length) t = dir > 0 ? ds.find((d) => d > this.play! + 1) : [...ds].reverse().find((d) => d < this.play! - 1);
      if (t == null) {
        const plan = this.plan();
        const iv = plan.minor ?? plan.every;
        t = dir > 0 ? iv.offset(iv.floor(new Date(this.play)), 1).getTime() : iv.offset(iv.ceil(new Date(this.play)), -1).getTime();
      }
      void this.setPlayhead(clamp(t, this.T0, this.T1));
    };
    if (e.key === 'ArrowRight') { e.preventDefault(); step(1); }
    else if (e.key === 'ArrowLeft') { e.preventDefault(); step(-1); }
    else if (e.key === '+' || e.key === '=') { e.preventDefault(); void this.zoomIn(); }
    else if (e.key === '-' || e.key === '_') { e.preventDefault(); void this.zoomOut(); }
    else if (e.key === '0') { e.preventDefault(); void this.reset(); }
  }
}
