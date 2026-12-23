// Canvas helpers: a 2D context sized to its element at device pixels, kept in step with the element's size.

export interface Fitted { g: CanvasRenderingContext2D; w: number; h: number; dpr: number }

/** Size the canvas to its CSS box at device pixels (capped at 2) and scale the context to CSS pixels. */
export function fitCanvas(c: HTMLCanvasElement): Fitted {
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  const r = c.getBoundingClientRect();
  const w = Math.max(1, Math.round(r.width)), h = Math.max(1, Math.round(r.height));
  if (c.width !== Math.round(w * dpr) || c.height !== Math.round(h * dpr)) {
    c.width = Math.round(w * dpr);
    c.height = Math.round(h * dpr);
  }
  const g = c.getContext('2d')!;
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  return { g, w, h, dpr };
}

/** Call fn whenever el's box changes size (and once now). Returns the function that stops watching. */
export function watchSize(el: Element, fn: (w: number, h: number) => void): () => void {
  let last = '';
  const ro = new ResizeObserver((entries) => {
    const r = entries[entries.length - 1]!.contentRect;
    const k = `${Math.round(r.width)}x${Math.round(r.height)}`;
    if (k === last) return;
    last = k;
    fn(r.width, r.height);
  });
  ro.observe(el);
  return () => ro.disconnect();
}

/** Text with a background knocked out behind it, so labels stay readable over marks. */
export function knockText(g: CanvasRenderingContext2D, text: string, x: number, y: number, color: string, bg: string, font: string, align: CanvasTextAlign = 'left'): number {
  g.font = font;
  const w = g.measureText(text).width;
  const x0 = align === 'center' ? x - w / 2 : align === 'right' ? x - w : x;
  g.fillStyle = bg;
  g.fillRect(x0 - 3, y - 10, w + 6, 14);
  g.fillStyle = color;
  g.textAlign = 'left';
  g.fillText(text, x0, y);
  return w;
}

/** A rounded rectangle path (radius 3 by default, as everywhere in the app). */
export function roundRect(g: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r = 3): void {
  g.beginPath();
  g.roundRect(x, y, w, h, Math.min(r, w / 2, h / 2));
}
