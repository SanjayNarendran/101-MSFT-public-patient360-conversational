// The app shell: the top bar over one stage, with the rail, the strip and the right panel floating on it.

import './shell.css';
import { h, s, on } from '../kit';
import { Topbar, type ViewId } from './topbar';
import { Rail } from './rail';
import { Panel } from './panel';
import { Strip } from './strip';
import { Help } from './help';
import type { ApiState } from '../api';

export interface ShellLayout {
  /** Show the rail (default true). */
  rail?: boolean;
  /** Show the strip (default true). */
  strip?: boolean;
}

/** The free part of the stage, in stage pixels: inside the rail, above the strip, left of an open panel. */
export interface Frame { x: number; y: number; w: number; h: number }

export class Shell {
  readonly root: HTMLElement;
  readonly topbar: Topbar;
  readonly stage: HTMLElement;
  /** Views draw here: the whole stage, behind the rail, strip and panel. */
  readonly host: HTMLElement;
  /** A box over the free part of the stage, for views that lay out DOM there. */
  readonly body: HTMLElement;
  /** An SVG over the whole stage for marks that sit above everything (leader lines, pointers). */
  readonly overlay: SVGSVGElement;
  readonly rail: Rail;
  readonly panel: Panel;
  readonly strip: Strip;
  readonly help: Help;
  private corner: HTMLElement;
  private layoutFns = new Set<(f: Frame) => void>();

  constructor(opts: { navigate: (route: string) => void; routeFor: (id: ViewId) => string; data: () => ApiState }) {
    this.topbar = new Topbar(opts.navigate, opts.routeFor);
    this.rail = new Rail();
    this.panel = new Panel();
    this.strip = new Strip();
    this.help = new Help(opts.data);
    this.host = h('div', { class: 'view-host' });
    this.body = h('div', { class: 'stage-body' });
    this.overlay = s('svg', { class: 'stage-overlay', style: 'position:absolute;inset:0;width:100%;height:100%;pointer-events:none;z-index:20;overflow:visible' });
    this.corner = h('div', { class: 'corner' });
    this.stage = h('main', { class: 'stage', 'data-rail': 'on', 'data-strip': 'on', 'data-panel': 'off' },
      this.host, this.body, this.rail.el, this.strip.el, this.panel.el, this.overlay, this.corner);
    this.root = h('div', { class: 'app' }, this.topbar.el, this.stage);
    document.body.append(this.root, this.help.el);
    this.panel.onChange((open) => {
      this.stage.dataset.panel = open ? 'on' : 'off';
      this.emitLayout();
    });
    on(window, 'resize', () => this.emitLayout());
  }

  /** Show or hide the rail and the strip for the current view. */
  layout(o: ShellLayout): void {
    this.stage.dataset.rail = o.rail === false ? 'off' : 'on';
    this.stage.dataset.strip = o.strip === false ? 'off' : 'on';
    this.emitLayout();
  }

  frame(): Frame {
    const st = this.stage.getBoundingClientRect(), b = this.body.getBoundingClientRect();
    let right = b.right;
    if (this.panel.isOpen) {
      // Where the panel ends up, not where it is mid-slide.
      const gut = parseFloat(getComputedStyle(this.panel.el).right) || 16;
      right = Math.min(right, st.right - gut - this.panel.el.offsetWidth - gut);
    }
    return { x: b.left - st.left, y: b.top - st.top, w: Math.max(0, right - b.left), h: b.height };
  }

  onLayout(fn: (f: Frame) => void): () => void { this.layoutFns.add(fn); return () => { this.layoutFns.delete(fn); }; }

  /** A quiet note in the bottom right corner of the stage. */
  setCorner(text: string): void { this.corner.textContent = text; }

  /** Clear everything a view put on the shell. */
  reset(): void {
    this.host.replaceChildren();
    this.body.replaceChildren();
    this.overlay.replaceChildren();
    this.rail.clear();
    this.panel.reset();
    this.strip.clear();
    this.layoutFns.clear();
    this.corner.textContent = '';
    this.layout({});
  }

  private emitLayout(): void {
    // After the panel's slide has started, so the frame reflects where things are going.
    requestAnimationFrame(() => { const f = this.frame(); for (const fn of this.layoutFns) fn(f); });
  }
}

export type { ViewId };
