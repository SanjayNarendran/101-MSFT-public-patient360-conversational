// The director plays a view's demo script: steps that wait, go to a route, highlight an element (the demo pointer glides
// to it, presses it if asked, and a ring goes out once) or move the view's camera. ?autoplay=1 plays the current view's
// script after it mounts and sets window.__demoDone when it ends; Space starts it by hand. window.__demoMark names the
// current beat, which tools/record.py prints beside each still.

import { h, s } from './dom';
import { ringOnce, wait, type RingOptions } from './motion';

export type Target = string | Element | (() => Element | null | undefined);

export type Step =
  | { kind: 'wait'; ms: number; mark?: string }
  | { kind: 'goto'; route: string; mark?: string }
  | { kind: 'highlight'; target: Target; click?: boolean; ring?: RingOptions['color'] | false; hold?: number; mark?: string }
  | { kind: 'camera'; to: unknown; ms: number; mark?: string }
  | { kind: 'do'; run: () => void | Promise<unknown>; mark?: string };

/** Step builders: script([step.wait(800), step.highlight('.rail .hl'), step.camera({ k: 2 }, 900), ...]) */
export const step = {
  wait: (ms: number, mark?: string): Step => ({ kind: 'wait', ms, mark }),
  goto: (route: string, mark?: string): Step => ({ kind: 'goto', route, mark }),
  highlight: (target: Target, o: { click?: boolean; ring?: RingOptions['color'] | false; hold?: number; mark?: string } = {}): Step => ({ kind: 'highlight', target, ...o }),
  camera: (to: unknown, ms = 900, mark?: string): Step => ({ kind: 'camera', to, ms, mark }),
  act: (run: () => void | Promise<unknown>, mark?: string): Step => ({ kind: 'do', run, mark }),
};

export type CameraFn = (to: unknown, ms: number) => void | Promise<unknown>;

declare global {
  interface Window { __demoDone?: boolean; __demoMark?: string; __demoStep?: number; __appReady?: boolean }
}

export class Director {
  private script: Step[] = [];
  private cam: CameraFn | null = null;
  private running = false;
  private token = 0;
  private driving = false;
  private cursor: HTMLElement | null = null;
  private nav: (route: string) => Promise<void>;

  constructor(nav: (route: string) => Promise<void>) { this.nav = nav; }

  /** The current view's script and the function that moves its camera. */
  load(steps: Step[], camera?: CameraFn): void {
    if (!this.driving) this.script = steps;
    this.cam = camera ?? null;
  }
  /** Called by the router between views. A script that is changing the route itself keeps running. */
  clear(): void {
    this.cam = null;
    if (this.driving) return;
    this.stop();
    this.script = [];
  }
  get playing(): boolean { return this.running; }
  get hasScript(): boolean { return this.script.length > 0; }
  /** True while a script is changing the route. */
  get navigating(): boolean { return this.driving; }

  async play(): Promise<void> {
    if (this.running) return;
    const steps = this.script.slice();
    const my = ++this.token;
    this.running = true;
    window.__demoDone = false;
    window.__demoStep = 0;
    try {
      for (const [i, st] of steps.entries()) {
        if (my !== this.token) return;
        window.__demoStep = i;
        if (st.mark) window.__demoMark = st.mark;
        await this.run(st, my);
      }
    } catch (err) {
      console.error(err);
    } finally {
      if (my === this.token) {
        this.running = false;
        this.pointer(false);
        window.__demoDone = true;
      }
    }
  }

  stop(): void {
    if (!this.running) return;
    this.token++;
    this.running = false;
    this.driving = false;
    this.pointer(false);
  }

  private async run(st: Step, my: number): Promise<void> {
    switch (st.kind) {
      case 'wait': await wait(st.ms); return;
      case 'goto':
        this.driving = true;
        try { await this.nav(st.route); } finally { this.driving = false; }
        return;
      case 'camera':
        if (this.cam) await this.cam(st.to, st.ms); else await wait(st.ms);
        return;
      case 'do': await st.run(); return;
      case 'highlight': {
        const el = await this.find(st.target);
        if (!el || my !== this.token) return;
        el.scrollIntoView?.({ block: 'nearest', inline: 'nearest' });
        const r = el.getBoundingClientRect();
        this.pointer(true, r.left + Math.min(r.width * 0.5, 40), r.top + r.height * 0.6);
        await wait(950);
        if (my !== this.token) return;
        if (st.click) {
          this.cursor?.classList.add('down');
          await wait(140);
          this.cursor?.classList.remove('down');
          (el as HTMLElement).click();
        }
        if (st.ring !== false) void ringOnce(el, { color: st.ring ?? 'accent' });
        await wait(st.hold ?? 700);
        return;
      }
    }
  }

  private async find(t: Target): Promise<Element | null> {
    for (let i = 0; i < 40; i++) {
      const el = typeof t === 'string' ? document.querySelector(t) : t instanceof Element ? t : t() ?? null;
      if (el && el.isConnected) return el;
      await wait(50);
    }
    return null;
  }

  /** The demo's pointer: shown while a script plays, gliding with the app's easing. */
  private pointer(on: boolean, x?: number, y?: number): void {
    if (!this.cursor) {
      const svg = s('svg', { viewBox: '0 0 20 24', width: 22, height: 26 }, s('path', { d: 'M2 2 L2 19 L6.5 15 L9.6 22 L12.6 20.7 L9.6 14 L15.5 14 Z' }));
      this.cursor = h('div', { class: 'demo-cursor', 'aria-hidden': 'true' }, svg);
      this.cursor.style.transform = `translate(${Math.round(innerWidth * 0.62)}px, ${Math.round(innerHeight * 0.7)}px)`;
      document.body.append(this.cursor);
    }
    if (on && x != null && y != null) this.cursor.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
    this.cursor.classList.toggle('on', on);
  }
}
