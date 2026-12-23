// Legends: a swatch and a few words per mark. Swatches are tiny SVGs, so hatching uses the same pattern defs as the stage.

import { h, s, type Child } from './dom';
import { hatchFill, type HatchColor, type HatchKind } from './hatch';

export type SwatchKind = 'solid' | 'hatch' | 'line' | 'dash' | 'dot' | 'outline' | 'ring' | 'tick';
export type ColorName = 'accent' | 'blue' | 'ink' | 'text' | 'faint' | 'neutral' | 'ok' | 'warn' | 'fail' | 'info' | 'idle';

const COLOR: Record<ColorName, string> = {
  accent: 'var(--accent)', blue: 'var(--blue)', ink: 'var(--text-2)', text: 'var(--text)', faint: 'var(--faint)', neutral: 'var(--neutral)',
  ok: 'var(--st-ok)', warn: 'var(--st-warn)', fail: 'var(--st-fail)', info: 'var(--st-info)', idle: 'var(--st-idle)',
};
export const colorVar = (c: ColorName): string => COLOR[c];

export interface LegendItem { label: Child; swatch: SwatchKind; color?: ColorName; hatch?: HatchKind | HatchColor; title?: string }

export function swatch(kind: SwatchKind, color: ColorName = 'text', hatch?: HatchKind | HatchColor): SVGSVGElement {
  const W = 16, H = 10, c = COLOR[color];
  const svg = s('svg', { class: 'sw', width: W, height: H, viewBox: `0 0 ${W} ${H}`, 'aria-hidden': 'true' });
  switch (kind) {
    case 'solid': svg.append(s('rect', { x: 0, y: 1, width: W, height: H - 2, rx: 1, style: `fill: ${c}` })); break;
    case 'hatch':
      svg.append(s('rect', { x: 0.5, y: 1.5, width: W - 1, height: H - 3, rx: 1, fill: hatchFill(hatch ?? 'forecast'), style: `stroke: ${c}; stroke-width: 1` }));
      break;
    case 'line': svg.append(s('line', { x1: 0, y1: H / 2, x2: W, y2: H / 2, style: `stroke: ${c}; stroke-width: 2` })); break;
    case 'dash': svg.append(s('line', { x1: 0, y1: H / 2, x2: W, y2: H / 2, style: `stroke: ${c}; stroke-width: 1.6; stroke-dasharray: 3 2.5` })); break;
    case 'dot': svg.append(s('circle', { cx: W / 2, cy: H / 2, r: 3.6, style: `fill: ${c}` })); break;
    case 'ring': svg.append(s('circle', { cx: W / 2, cy: H / 2, r: 3.6, style: `fill: none; stroke: ${c}; stroke-width: 1.5` })); break;
    case 'outline': svg.append(s('rect', { x: 0.5, y: 1.5, width: W - 1, height: H - 3, rx: 1, style: `fill: none; stroke: ${c}; stroke-width: 1` })); break;
    case 'tick': svg.append(s('rect', { x: W / 2 - 1, y: 0, width: 2, height: H, style: `fill: ${c}` })); break;
  }
  return svg;
}

export function legend(items: LegendItem[], opts: { title?: string; tail?: Child } = {}): HTMLElement {
  return h('div', { class: 'legend' },
    opts.title ? h('span', { class: 'lt' }, opts.title) : null,
    items.map((it) => h('span', { class: 'li', title: it.title }, swatch(it.swatch, it.color, it.hatch), it.label)),
    opts.tail ?? null);
}
