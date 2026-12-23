// Hatching marks what isn't solid yet: forecasts (ink), proposals (blue), failures (orange) and missing data (faint).
// SVG uses shared <pattern> defs whose strokes read the theme's CSS variables, so they follow Light and Dark by
// themselves; Canvas gets a CanvasPattern drawn at device pixels.

import { s, SVGNS } from './dom';

export type HatchColor = 'accent' | 'blue' | 'ink' | 'faint' | 'fail' | 'text';
export type HatchKind = 'forecast' | 'proposed' | 'failed' | 'missing';

/** What each kind of hatching means, and the colour it is drawn in. */
export const HATCH: Record<HatchKind, HatchColor> = { forecast: 'ink', proposed: 'blue', failed: 'accent', missing: 'faint' };

const VAR: Record<HatchColor, string> = {
  accent: 'var(--accent)', blue: 'var(--blue)', ink: 'var(--text-2)', faint: 'var(--faint)', fail: 'var(--st-fail)', text: 'var(--text)',
};
const SPEC: Record<HatchColor, { gap: number; width: number }> = {
  accent: { gap: 5, width: 1.3 }, blue: { gap: 5, width: 1.3 }, ink: { gap: 5, width: 1 }, faint: { gap: 7, width: 0.9 },
  fail: { gap: 5, width: 1.3 }, text: { gap: 5, width: 1 },
};

const id = (c: HatchColor) => `ccc-hatch-${c}`;

/** url(#…) for an SVG fill: hatchFill('proposed') or hatchFill('accent'). */
export function hatchFill(kindOrColor: HatchKind | HatchColor): string {
  const c = (kindOrColor in HATCH ? HATCH[kindOrColor as HatchKind] : kindOrColor) as HatchColor;
  return `url(#${id(c)})`;
}

/** Add the shared pattern defs to the document once. */
export function installHatchDefs(): SVGSVGElement {
  const existing = document.getElementById('ccc-defs') as SVGSVGElement | null;
  if (existing) return existing;
  // Kept in the layout at zero size: patterns inside display:none can fail to paint.
  const svg = s('svg', { id: 'ccc-defs', width: 0, height: 0, 'aria-hidden': 'true', focusable: 'false', style: 'position:absolute;width:0;height:0;overflow:hidden' });
  const defs = document.createElementNS(SVGNS, 'defs');
  for (const c of Object.keys(VAR) as HatchColor[]) {
    const { gap, width } = SPEC[c];
    const p = s('pattern', { id: id(c), width: gap, height: gap, patternUnits: 'userSpaceOnUse', patternTransform: 'rotate(45)' });
    p.appendChild(s('line', { x1: 0.5, y1: 0, x2: 0.5, y2: gap, style: `stroke: ${VAR[c]}; stroke-width: ${width}` }));
    defs.appendChild(p);
  }
  svg.appendChild(defs);
  document.body.prepend(svg);
  return svg;
}

export interface CanvasHatchOptions { gap?: number; width?: number; bg?: string | null; dpr?: number }

/** A 45-degree hatch for canvas fills in CSS pixels, drawn at device resolution so the lines stay crisp. */
export function canvasHatch(g: CanvasRenderingContext2D, color: string, opts: CanvasHatchOptions = {}): CanvasPattern {
  const dpr = opts.dpr ?? Math.min(2, window.devicePixelRatio || 1);
  const gap = (opts.gap ?? 5) * dpr, width = (opts.width ?? 1.2) * dpr;
  // Lines 45 degrees apart by `gap` measured across them, as in the SVG pattern; the tile holds two of them.
  const n = Math.max(4, Math.round(2 * gap * Math.SQRT2));
  const step = n / 2;
  const c = document.createElement('canvas');
  c.width = c.height = n;
  const x = c.getContext('2d')!;
  if (opts.bg) { x.fillStyle = opts.bg; x.fillRect(0, 0, n, n); }
  x.strokeStyle = color;
  x.lineWidth = width;
  x.lineCap = 'square';
  x.beginPath();
  for (let i = -n; i <= n * 2; i += step) { x.moveTo(i, n); x.lineTo(i + n, 0); }
  x.stroke();
  const p = g.createPattern(c, 'repeat')!;
  if (dpr !== 1) p.setTransform(new DOMMatrix().scale(1 / dpr, 1 / dpr));
  return p;
}

/** The canvas counterparts of the SVG defs, for a palette: canvasHatches(g, { accent: '#F26419', … }). */
export function canvasHatches(g: CanvasRenderingContext2D, colors: Record<HatchColor, string>, dpr?: number): Record<HatchColor, CanvasPattern> {
  const out = {} as Record<HatchColor, CanvasPattern>;
  for (const c of Object.keys(SPEC) as HatchColor[]) out[c] = canvasHatch(g, colors[c], { ...SPEC[c], dpr });
  return out;
}
