// Motion with meaning: one easing for everything (the CSS cubic-bezier(.32,.72,0,1)), numbers that count to their new
// value, and a ring that goes out once. Nothing loops.

import { fmtNum, type NumberFormat } from './format';
import { s } from './dom';

/** A cubic Bézier easing like CSS's, solved for x with Newton's method and bisection. */
export function bezier(x1: number, y1: number, x2: number, y2: number): (t: number) => number {
  const cx = 3 * x1, bx = 3 * (x2 - x1) - cx, ax = 1 - cx - bx;
  const cy = 3 * y1, by = 3 * (y2 - y1) - cy, ay = 1 - cy - by;
  const X = (t: number) => ((ax * t + bx) * t + cx) * t;
  const Y = (t: number) => ((ay * t + by) * t + cy) * t;
  const dX = (t: number) => (3 * ax * t + 2 * bx) * t + cx;
  return (x: number) => {
    if (x <= 0) return 0;
    if (x >= 1) return 1;
    let t = x;
    for (let i = 0; i < 6; i++) {
      const e = X(t) - x, d = dX(t);
      if (Math.abs(e) < 1e-6) return Y(t);
      if (Math.abs(d) < 1e-6) break;
      t -= e / d;
    }
    let lo = 0, hi = 1;
    t = x;
    for (let i = 0; i < 30; i++) {
      const v = X(t);
      if (Math.abs(v - x) < 1e-6) break;
      if (v < x) lo = t; else hi = t;
      t = (lo + hi) / 2;
    }
    return Y(t);
  };
}

export const ease = {
  /** The app's easing, cubic-bezier(.32,.72,0,1). */
  app: bezier(0.32, 0.72, 0, 1),
  inOut: (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2),
  out: (t: number) => 1 - Math.pow(1 - t, 3),
  linear: (t: number) => t,
};
export const EASE_CSS = 'cubic-bezier(.32, .72, 0, 1)';

export const reducedMotion = (): boolean => matchMedia('(prefers-reduced-motion: reduce)').matches;
export const wait = (ms: number): Promise<void> => new Promise((r) => setTimeout(r, ms));
export const clamp = (v: number, a: number, b: number): number => Math.max(a, Math.min(b, v));
export const lerp = (a: number, b: number, t: number): number => a + (b - a) * t;

export interface Tween { done: Promise<void>; cancel(): void }

let running = 0;
/** Tweens on screen now (count-ups, rings, camera moves); tools/record.py waits until there are none before a still. */
export const tweensRunning = (): number => running;

/** Run fn(eased t) from 0 to 1 over ms on animation frames. */
export function tween(ms: number, fn: (t: number) => void, easing: (t: number) => number = ease.app): Tween {
  let raf = 0, cancelled = false, resolve!: () => void;
  const done = new Promise<void>((r) => { resolve = r; });
  if (ms <= 0 || reducedMotion()) {
    fn(1);
    resolve();
    return { done, cancel() {} };
  }
  let live = true;
  const end = () => { if (live) { live = false; running--; } resolve(); };
  running++;
  const t0 = performance.now();
  const step = (now: number) => {
    if (cancelled) return;
    const u = Math.min(1, (now - t0) / ms);
    try { fn(easing(u)); } catch (err) { end(); throw err; }
    if (u < 1) raf = requestAnimationFrame(step);
    else end();
  };
  raf = requestAnimationFrame(step);
  return { done, cancel() { cancelled = true; cancelAnimationFrame(raf); end(); } };
}

// Count-up ------------------------------------------------------------------------------------------------------------

const counting = new WeakMap<Element, { value: number; tw?: Tween }>();

export interface CountOptions { from?: number; ms?: number; format?: NumberFormat; render?: (v: number) => string }

/** Count the number in el to `to`, from its last value (or `from`), keeping the element's width steady. */
export function countUp(el: HTMLElement, to: number, opts: CountOptions = {}): Promise<void> {
  const fmt = opts.render ?? ((v: number) => fmtNum(v, opts.format ?? 'int'));
  const prev = counting.get(el);
  prev?.tw?.cancel();
  const from = opts.from ?? prev?.value ?? 0;
  el.textContent = fmt(to);
  el.style.minWidth = '';
  const w = el.getBoundingClientRect().width;
  if (w > 0) el.style.minWidth = `${Math.ceil(w)}px`;
  const state: { value: number; tw?: Tween } = { value: to };
  counting.set(el, state);
  if (from === to) { el.textContent = fmt(to); return Promise.resolve(); }
  // Whole numbers count in whole steps; money and decimals land exactly on the formatted target.
  const tw = tween(opts.ms ?? 1100, (t) => { el.textContent = t >= 1 ? fmt(to) : fmt(from + (to - from) * t); });
  state.tw = tw;
  return tw.done;
}

/** The value last counted to. */
export const counted = (el: Element): number | undefined => counting.get(el)?.value;

// Ring once -----------------------------------------------------------------------------------------------------------

let layer: SVGSVGElement | null = null;
function ringLayer(): SVGSVGElement {
  if (layer && layer.isConnected) return layer;
  layer = s('svg', { class: 'ring-layer', 'aria-hidden': 'true' });
  document.body.appendChild(layer);
  return layer;
}

export interface RingOptions { color?: 'accent' | 'blue' | 'text' | 'fail'; ms?: number; spread?: number; shape?: 'auto' | 'circle' | 'rect' }

/** A ring that goes out once around an element or a point in page coordinates, then disappears. */
export function ringOnce(target: Element | { x: number; y: number }, opts: RingOptions = {}): Promise<void> {
  const svg = ringLayer();
  const color = `var(--${opts.color === 'blue' ? 'blue' : opts.color === 'text' ? 'text' : opts.color === 'fail' ? 'st-fail' : 'accent'})`;
  const ms = opts.ms ?? 1000, spread = opts.spread ?? 16;
  let el: SVGElement;
  let update: (t: number) => void;
  if (target instanceof Element) {
    const r = target.getBoundingClientRect();
    const round = opts.shape === 'circle' || (opts.shape !== 'rect' && r.width < 28 && r.height < 28);
    if (round) {
      const c = s('circle', { cx: r.left + r.width / 2, cy: r.top + r.height / 2, r: Math.max(r.width, r.height) / 2, fill: 'none' });
      const r0 = Math.max(r.width, r.height) / 2;
      update = (t) => { c.setAttribute('r', String(r0 + 4 + spread * 1.6 * t)); c.setAttribute('stroke-opacity', String(0.95 * (1 - t))); };
      el = c;
    } else {
      const rect = s('rect', { rx: 4, fill: 'none' });
      update = (t) => {
        const g = 3 + spread * t;
        rect.setAttribute('x', String(r.left - g)); rect.setAttribute('y', String(r.top - g));
        rect.setAttribute('width', String(r.width + 2 * g)); rect.setAttribute('height', String(r.height + 2 * g));
        rect.setAttribute('stroke-opacity', String(0.95 * (1 - t)));
      };
      el = rect;
    }
  } else {
    const c = s('circle', { cx: target.x, cy: target.y, fill: 'none' });
    update = (t) => { c.setAttribute('r', String(5 + spread * 1.8 * t)); c.setAttribute('stroke-opacity', String(0.95 * (1 - t))); };
    el = c;
  }
  el.setAttribute('style', `stroke: ${color}; stroke-width: 2`);
  update(0);
  svg.appendChild(el);
  const tw = tween(ms, update, ease.out);
  return tw.done.then(() => el.remove());
}
