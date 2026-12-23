// The change horizon: the kit's TimeAxis with a lane per publisher family. Each change is a brick piled at its effective
// date with a hairline stem back to the day it was published; proposals are hatched, expected events dashed, meetings
// hollow, and a change waiting for a person is orange. Comment deadlines are blue brackets. Changes of one lifecycle
// (proposal, proposed rule, final, correction) are joined. Undated detections fall as ticks along the foot of their lane.
// Zoomed in, bricks widen and show their readiness in four cells, and titles appear beside them.

import {
  clamp, ease, fmtDate, fonts, h, ringOnce, tip, TimeAxis, wallNow, type AxisFrame, type AxisView, type Palette,
} from '../../kit';
import type { SourceFamily } from '../../api';
import {
  chainOf, counts, DAY, HIGHLIGHTS, impactOf, KIND_LABEL, LANE_LABEL, LANES, lineItems, lineText, passes, readinessOf, READINESS, STATUS_LABEL,
  type Change, type Filters, type Highlight,
} from './model';

interface Hit { x: number; y: number; w: number; h: number; c: Change }
interface LaneGeo { id: SourceFamily; top: number; h: number; rows: number; base: number }
/** A brick (row >= 0) or a tick (row -1), where it was drawn. pile is the pile's index in its lane; wt its thickness in
 *  rows (heavier changes are thicker). */
interface Placed { c: Change; x: number; y: number; w: number; h: number; row: number; pile: number; wt: number }
type Rect = [number, number, number, number];

export interface HorizonOptions {
  domain: [number, number];
  now: number;
  onSelect(c: Change): void;
  onCallout(h: Highlight, line: number | null): void;
  onLane(id: SourceFamily): void;
  onView?(v: AxisView): void;
  onPlayhead?(t: number): void;
  /** How thick each change's brick is, in rows (1 to 3), from the encounters and dollars it touches; given every
   *  change, so it can scale them against each other. 1 means nothing counted: such bricks recede. Default 1. */
  weight?(all: Change[]): (c: Change) => number;
  /** A band drawn above the key dates (the deployment gap): its height at the reference size, how to draw it, its own
   *  hits and tips, and the name it shows in the lane-label column. */
  band?: HorizonBand;
}

export interface HorizonBand {
  height: number;
  label: HTMLElement;
  draw(f: AxisFrame, y: number, h: number): void;
  hitAt(x: number, y: number): unknown;
  tip(hit: unknown): HTMLElement;
  click(hit: unknown): void;
}

/** Labels per pile at the widest zooms; the rest give their names on hover. */
const PILE_LABELS = 3;
/** The exposure ridge under the lanes, at the reference size. */
const RIDGE = 58;

const S = () => fonts().scale;

export class Horizon {
  readonly el: HTMLElement;
  readonly axis: TimeAxis;
  private canvasHost: HTMLElement;
  private labels: HTMLElement;
  private callouts: HTMLElement;
  private o: HorizonOptions;
  private changes: Change[] = [];
  private byId = new Map<string, Change>();
  private filters: Filters | null = null;
  private selected: Change | null = null;
  private hovered: Change | null = null;
  private hits: Hit[] = [];
  private placed = new Map<string, Placed>();
  private lanes: LaneGeo[] = [];
  private laneRows = new Map<SourceFamily, number>();
  private rowsKey = '';
  private geoKey = '';
  private boxes: { el: HTMLElement; h: Highlight; w: number; hf: number; wc: number; hc: number }[] = [];
  /** The changes behind the key dates' callout lines. */
  private lit = new Set<string>();
  private pitchNow = new Map<SourceFamily, number>();
  private bandTop = 0;
  private weights = new Map<string, number>();
  private drops = new Map<string, number>();
  private down: { x: number; y: number } | null = null;
  private hotspot: HTMLElement | null = null;

  constructor(host: HTMLElement, o: HorizonOptions) {
    this.o = o;
    this.canvasHost = h('div', { class: 'cw-canvas' });
    this.labels = h('div', { class: 'cw-lanes', 'aria-label': 'Publisher families' });
    this.callouts = h('div', { class: 'cw-callouts' });
    this.el = h('div', { class: 'cw-horizon' }, this.canvasHost, this.labels, this.callouts);
    host.append(this.el);
    this.axis = new TimeAxis(this.canvasHost, {
      domain: o.domain, now: o.now, playhead: null, future: 'none', minimap: true, miniYears: true,
      margin: { left: Math.round(178 * S()), right: 16 }, label: 'Changes from six months back to twelve months ahead',
      layers: [(f) => this.draw(f)],
      onView: (v) => o.onView?.(v), onPlayhead: (t) => o.onPlayhead?.(t),
    });
    const c = this.axis.el;
    c.addEventListener('pointerdown', (e) => { this.down = { x: e.clientX, y: e.clientY }; });
    c.addEventListener('pointermove', (e) => this.hover(e));
    c.addEventListener('pointerleave', () => { this.setHover(null); tip.hide(60); });
    c.addEventListener('click', (e) => this.click(e));
  }

  setData(changes: Change[]): void {
    this.changes = changes;
    this.byId = new Map(changes.map((c) => [c.item_id, c]));
    const wf = this.o.weight?.(changes);
    this.weights = new Map(changes.map((c) => [c.item_id, clamp(wf?.(c) ?? 1, 1, 3)]));
    this.rowsKey = '';
    this.geoKey = '';
    this.buildCallouts();
    this.axis.setDetents(changes.filter((c) => c.at != null).map((c) => c.at!));
    this.axis.redraw();
  }

  setFilters(f: Filters): void { this.filters = f; this.renderLabels(); this.axis.redraw(); }
  select(c: Change | null): void { this.selected = c; this.axis.redraw(); }
  get(id: string): Change | undefined { return this.byId.get(id); }

  /** Page coordinates of a change's brick (or tick), if it's on screen. */
  rectOf(id: string): DOMRect | null {
    const p = this.placed.get(id);
    if (!p) return null;
    const r = this.axis.el.getBoundingClientRect();
    return new DOMRect(r.left + p.x, r.top + p.y, Math.max(p.w, 4), Math.max(p.h, 4));
  }

  /** A new change drops into its pile, then a ring goes out once around it. */
  ring(id: string, color: 'accent' | 'blue' | 'text' = 'accent'): void {
    this.drops.set(id, performance.now());
    this.axis.redraw();
    setTimeout(() => {
      const r = this.rectOf(id);
      if (r) void ringOnce({ x: r.left + r.width / 2, y: r.top + r.height / 2 }, { color, spread: 22, ms: 1200 });
    }, 640);
  }

  /** An invisible element over a change, for the demo's pointer to press. */
  spot(id: string): HTMLElement | null {
    const r = this.rectOf(id);
    if (!r) return null;
    this.hotspot?.remove();
    const host = this.el.getBoundingClientRect();
    const pad = 4;
    const el = h('button', { type: 'button', class: 'cw-spot', 'aria-label': this.byId.get(id)?.title ?? id,
      style: `left:${r.left - host.left - pad}px;top:${r.top - host.top - pad}px;width:${r.width + 2 * pad}px;height:${r.height + 2 * pad}px` });
    el.addEventListener('click', () => { const c = this.byId.get(id); if (c) this.o.onSelect(c); el.remove(); });
    this.el.append(el);
    this.hotspot = el;
    return el;
  }

  destroy(): void { this.hotspot?.remove(); this.axis.destroy(); this.el.remove(); }

  // Layout ------------------------------------------------------------------------------------------------------------

  /** The tallest pile each lane reaches at the widest view (piles only split when zooming in), in rows of weight. */
  private maxRows(chartW: number): Map<SourceFamily, number> {
    const pxDay = chartW / ((this.o.domain[1] - this.o.domain[0]) / DAY);
    const out = new Map<SourceFamily, number>();
    for (const lane of LANES) {
      const rows = this.stack(this.changes.filter((c) => c.family === lane.id && c.at != null), pxDay, this.brickW(pxDay));
      out.set(lane.id, rows.reduce((m, r) => Math.max(m, r.off + r.wt), 0));
    }
    return out;
  }

  private brickW(pxDay: number): number {
    return clamp(pxDay * 0.84, 9 * S(), 190 * S());
  }

  private wt(c: Change): number {
    return this.weights.get(c.item_id) ?? 1;
  }

  /** Piles: changes on the same day stack; piles closer than a brick's width share the stack. Settled changes sit at the
   *  bottom with the longest stems lowest, then proposals and meetings, then expected events on top. off is where a brick
   *  starts in its pile, in rows, so heavier (thicker) bricks push the ones above them up. */
  private stack(list: Change[], pxDay: number, bw: number): { c: Change; row: number; off: number; wt: number; pile: number }[] {
    const sorted = list.slice().sort((a, b) => a.at! - b.at! || a.certainty - b.certainty || (a.pub ?? 9e15) - (b.pub ?? 9e15) || a.item_id.localeCompare(b.item_id));
    const out: { c: Change; row: number; off: number; wt: number; pile: number }[] = [];
    const gapDays = (bw + 3) / pxDay;
    let clusterEnd = -Infinity, row = 0, off = 0, pile = -1;
    for (const c of sorted) {
      const d = (c.at! - this.o.domain[0]) / DAY;
      if (d - clusterEnd > gapDays) { row = 0; off = 0; pile++; }
      clusterEnd = d;
      const wt = this.wt(c);
      out.push({ c, row: row++, off, wt, pile });
      off += wt;
    }
    return out;
  }

  private layout(f: AxisFrame): { lanes: LaneGeo[]; pitch: number; bandTop: number } {
    const s = S();
    const chartW = f.x1 - f.x0;
    const rk = `${Math.round(chartW)}:${this.changes.length}`;
    if (rk !== this.rowsKey) { this.rowsKey = rk; this.laneRows = this.maxRows(chartW); }
    const band = this.o.band ? Math.round(this.o.band.height * s) : 0;
    const ridge = this.o.weight ? Math.round(RIDGE * s) : 0;
    const top = f.y0 + band + Math.round(112 * s), bottom = f.y1 - ridge;
    const avail = bottom - top;
    const base = Math.round(30 * s), minH = Math.round(44 * s);
    const rows = LANES.map((l) => this.laneRows.get(l.id) ?? 0);
    const need = (p: number) => rows.reduce((a, r) => a + Math.max(minH, base + r * p), 0);
    // The largest pitch (up to 14 px) at which every lane fits.
    let lo = 2, hi = 14 * s;
    if (need(hi) <= avail) lo = hi;
    else for (let i = 0; i < 18; i++) { const mid = (lo + hi) / 2; if (need(mid) <= avail) lo = mid; else hi = mid; }
    const pitch = lo;
    const heights = rows.map((r) => Math.max(minH, base + r * pitch));
    const sum = heights.reduce((a, b) => a + b, 0);
    const extra = Math.max(0, avail - sum);
    let y = top;
    const lanes: LaneGeo[] = LANES.map((l, i) => {
      const hh = heights[i]! + (extra * heights[i]!) / sum;
      const g = { id: l.id, top: y, h: hh, rows: rows[i]!, base: y + hh - Math.round(14 * s) };
      y += hh;
      return g;
    });
    return { lanes, pitch, bandTop: f.y0 };
  }

  // Drawing -----------------------------------------------------------------------------------------------------------

  private draw(f: AxisFrame): void {
    const { g, colors: C } = f;
    const s = S();
    const { lanes, pitch, bandTop } = this.layout(f);
    this.lanes = lanes;
    this.bandTop = bandTop;
    const key = `${f.w}x${f.h}:${lanes.map((l) => Math.round(l.top)).join(',')}`;
    if (key !== this.geoKey) { this.geoKey = key; this.renderLabels(); }
    this.hits = [];
    this.placed.clear();
    const pxDay = (f.x(f.t0 + DAY) - f.x(f.t0));
    const bw = this.brickW(pxDay);
    const F = f.font;
    const active = this.selected ?? this.hovered;
    const chain = new Set(active ? chainOf(active, this.changes).map((c) => c.item_id) : []);
    const now = f.now ?? wallNow().getTime();

    // The deployment gap band, above the key dates
    if (this.o.band) this.o.band.draw(f, bandTop, Math.round(this.o.band.height * s));

    // Lane rules and the band for the key dates
    g.strokeStyle = C.border;
    g.lineWidth = 1;
    g.beginPath();
    for (const l of lanes) { g.moveTo(f.x0, Math.round(l.top) + 0.5); g.lineTo(f.x1, Math.round(l.top) + 0.5); }
    g.stroke();

    this.drawKeyDates(f, lanes);

    // Place every brick and tick first, so the links can join them. Zoomed in, piles split and each lane's bricks grow
    // into the room that frees (eased over a few frames). A brick is as thick as its weight: heavier changes (more
    // encounters and dollars touched) are thicker.
    const visible = (c: Change) => !this.filters || passes(c, this.filters);
    let settling = false;
    for (const lane of lanes) {
      const list = this.changes.filter((c) => c.family === lane.id);
      const dated = this.stack(list.filter((c) => c.at != null), pxDay, bw);
      const inView = dated.filter((d) => { const x = f.x(d.c.at!); return x >= f.x0 - bw && x <= f.x1 + bw; });
      const units = inView.reduce((m, d) => Math.max(m, d.off + d.wt), 0);
      const room = lane.h - Math.round(30 * s);
      const target = units ? clamp(room / units, pitch, 19 * s) : pitch;
      const was = this.pitchNow.get(lane.id) ?? target;
      const lp = Math.abs(target - was) < 0.05 ? target : was + (target - was) * 0.22;
      if (lp !== target) settling = true;
      this.pitchNow.set(lane.id, lp);
      const gap = lp > 8 ? 3 : 1.5;
      for (const { c, row, off, wt, pile } of inView) {
        const x = f.x(c.at!);
        const bh = Math.max(2, wt * lp - gap);
        let y = lane.base - Math.round(8 * s) - (off + wt) * lp + gap;
        const d0 = this.drops.get(c.item_id);
        if (d0 != null) {
          const u = Math.min(1, (performance.now() - d0) / 620);
          y -= (1 - ease.app(u)) * (y - lane.top + 10 * s);
          if (u < 1) settling = true; else this.drops.delete(c.item_id);
        }
        this.placed.set(c.item_id, { c, x: x - bw / 2, y, w: bw, h: bh, row, pile, wt });
      }
      for (const c of list) {
        const outside = c.at != null && (c.at < this.o.domain[0] || c.at > this.o.domain[1]);
        if ((c.at != null && !outside) || c.pub == null) continue;
        const x = f.x(c.pub);
        if (x < f.x0 || x > f.x1) continue;
        const review = c.status === 'needs_review';
        const w = review ? Math.round(5 * s) : 2, hh = Math.round((review ? 10 : 8) * s);
        this.placed.set(c.item_id, { c, x: x - w / 2, y: lane.base - Math.round(3 * s) - (review ? 2 * s : 0), w, h: hh, row: -1, pile: -1, wt: 1 });
      }
      // A lane with nothing dated on screen says what it holds, so it doesn't read as empty.
      if (!inView.length) {
        const undated = list.filter((c) => c.at == null);
        if (undated.length) {
          const review = undated.filter((c) => c.status === 'needs_review').length;
          g.font = F.labelSans;
          g.fillStyle = C.faint;
          g.fillText(`${undated.length} undated${review ? ` · ${review} in review` : ''}`, f.x0 + 8, lane.top + 20 * s);
        }
      }
    }
    if (settling) requestAnimationFrame(() => this.axis.redraw());

    // Stems back to publication, under everything. In a crowded pile only the changes that matter keep their stems at
    // full strength (the one in hand, its lifecycle, a date to confirm, the heaviest); the rest recede, and
    // at the widest zooms keep only the tick where they were published.
    const pileN = new Map<string, number>();
    for (const p of this.placed.values()) if (p.row >= 0) { const k = `${p.c.family}:${p.pile}`; pileN.set(k, (pileN.get(k) ?? 0) + 1); }
    const wideView = (f.t1 - f.t0) / DAY > 240;
    for (const p of this.placed.values()) {
      if (p.row < 0 || p.c.pub == null) continue;
      const xp = f.x(p.c.pub);
      const on = chain.has(p.c.item_id);
      const crowd = wideView && (pileN.get(`${p.c.family}:${p.pile}`) ?? 0) > PILE_LABELS + 1;
      const keep = on || active?.item_id === p.c.item_id || p.c.status === 'needs_review' || p.wt >= 1.6;
      g.globalAlpha = visible(p.c) ? 1 : 0.15;
      g.strokeStyle = on ? C.blue : C.borderStrong;
      g.lineWidth = on ? 1.4 : 1;
      const ym = Math.round(p.y + Math.min(p.h, 8 * s) / 2) + 0.5;
      // A crowded pile's stem that only says "published before this stretch" is left out closer in, too
      if (!crowd || keep || (!wideView && xp >= f.x0)) {
        if (crowd && !keep) g.globalAlpha *= 0.3;
        g.beginPath();
        g.moveTo(xp, ym);
        g.lineTo(xp < p.x ? p.x : p.x + p.w, ym);
        g.stroke();
        g.globalAlpha = visible(p.c) ? 1 : 0.15;
      }
      g.fillStyle = on ? C.blue : p.c.at! < now ? C.faint : C.text2;
      g.fillRect(Math.round(xp) - 1, p.y, 2, Math.min(p.h, 8 * s));
    }
    g.globalAlpha = 1;

    // Lifecycle links: faint always, blue for the one in hand
    const chains = new Map<string, Placed[]>();
    for (const p of this.placed.values()) {
      if (p.row < 0 || !p.c.lifecycle_id) continue;
      const list = chains.get(p.c.lifecycle_id) ?? [];
      list.push(p);
      chains.set(p.c.lifecycle_id, list);
    }
    for (const [, list] of chains) {
      if (list.length < 2) continue;
      list.sort((a, b) => (a.c.pub ?? a.c.at ?? 0) - (b.c.pub ?? b.c.at ?? 0) || a.y - b.y);
      const on = chain.has(list[0]!.c.item_id);
      g.strokeStyle = on ? C.blue : C.border;
      g.lineWidth = on ? 1.5 : 1;
      g.globalAlpha = on ? 1 : 0.9;
      g.beginPath();
      for (let i = 1; i < list.length; i++) {
        const a = list[i - 1]!, b = list[i]!;
        const ax = a.x + a.w, ay = a.y + Math.min(a.h, 8 * s) / 2, bx = b.x, by = b.y + Math.min(b.h, 8 * s) / 2;
        if (Math.abs(bx - a.x) < a.w * 1.5) {
          const sx = Math.max(a.x + a.w, b.x + b.w) + 3;
          g.moveTo(sx, ay);
          g.bezierCurveTo(sx + 5, ay, sx + 5, by, sx, by);
        } else {
          const mx = (ax + bx) / 2;
          g.moveTo(ax, ay);
          g.bezierCurveTo(mx, ay, mx, by, bx, by);
        }
      }
      g.stroke();
    }
    g.globalAlpha = 1;

    // Bricks and ticks. Every mark is also an obstacle the labels keep clear of.
    const marks: Rect[] = [];
    const closings: { x: number; y: number; t: number; hot: boolean }[] = [];
    const pileTop = new Map<string, { x: number; y: number; n: number }>();
    for (const p of this.placed.values()) {
      const c = p.c;
      const vis = visible(c);
      g.globalAlpha = vis ? 1 : 0.16;
      const hot = active?.item_id === c.item_id;
      const inChain = chain.has(c.item_id);
      marks.push([p.x - 1, p.y - 1, p.x + p.w + 1, p.y + p.h + 1]);
      if (p.row < 0) {
        g.fillStyle = c.status === 'needs_review' ? C.accent : hot || inChain ? C.text : C.faint;
        g.fillRect(p.x, p.y, p.w, p.h);
        this.hits.push({ x: p.x - 2, y: p.y - 2, w: p.w + 4, h: p.h + 4, c });
        continue;
      }
      this.brick(g, C, f, p, { hot, inChain, past: c.at! < now - DAY, review: c.status === 'needs_review' });
      this.hits.push({ x: p.x - 1, y: p.y - 1, w: p.w + 2, h: p.h + 2, c });
      // Comment deadline: a blue bracket on the change's row
      if (c.close != null) {
        const xc = f.x(c.close);
        if (xc >= f.x0 && xc <= f.x1) {
          g.strokeStyle = C.blue;
          g.lineWidth = 1.6;
          const yt = p.y - 2, yb = p.y + Math.min(p.h, 8 * s) + 2;
          g.beginPath();
          g.moveTo(Math.round(xc) + 0.5, yb); g.lineTo(Math.round(xc) + 0.5, yt);
          g.moveTo(Math.round(xc) - 3, yt + 0.5); g.lineTo(Math.round(xc) + 4, yt + 0.5);
          g.stroke();
          marks.push([xc - 4, yt - 1, xc + 5, yb + 1]);
          if (vis && (pxDay > 5 || hot)) closings.push({ x: xc, y: yt, t: c.close, hot });
        }
      }
      const k = `${c.family}:${p.pile}`;
      const t = pileTop.get(k);
      if (!t || p.y < t.y) pileTop.set(k, { x: p.x + p.w / 2, y: p.y, n: (t?.n ?? 0) + 1 }); else t.n++;
    }
    g.globalAlpha = 1;

    // A date a reader proposed, waiting for a person: a dashed orange mark, joined to the change by a dotted line.
    for (const p of this.placed.values()) {
      const c = p.c;
      if (c.status !== 'needs_review' || c.propAt == null || c.propAt === c.at) continue;
      const xp = f.x(c.propAt);
      if (xp < f.x0 - 4 || xp > f.x1 + 4) continue;
      const ym = p.y + Math.min(p.h, 8 * s) / 2;
      g.strokeStyle = C.accent;
      g.lineWidth = 1;
      g.setLineDash([1.5, 3]);
      g.beginPath();
      g.moveTo(p.x + p.w / 2, ym);
      g.lineTo(xp, ym);
      g.stroke();
      g.setLineDash([3, 2]);
      const ww = Math.max(8 * s, Math.min(bw, 30 * s));
      g.strokeRect(Math.round(xp - ww / 2) + 0.5, Math.round(ym - 4 * s) + 0.5, Math.round(ww), Math.round(8 * s));
      g.setLineDash([]);
      marks.push([xp - ww / 2 - 1, ym - 5 * s, xp + ww / 2 + 1, ym + 5 * s]);
      this.hits.push({ x: xp - ww / 2 - 2, y: ym - 6 * s, w: ww + 4, h: 12 * s, c });
    }

    this.drawRidge(f, lanes, now);

    // Pile counts, then titles beside the bricks where there's room
    g.font = F.label;
    g.textAlign = 'center';
    g.fillStyle = C.text2;
    for (const t of pileTop.values()) {
      if (t.n < 4 || pxDay >= 30) continue;
      const txt = String(t.n);
      const tw = g.measureText(txt).width;
      g.fillText(txt, t.x, t.y - 4);
      marks.push([t.x - tw / 2 - 2, t.y - 4 - 10 * s, t.x + tw / 2 + 2, t.y - 2]);
    }
    g.textAlign = 'left';
    const taken = this.titles(f, marks, now);
    // Comment deadlines say so when there's room: clear of every brick, title and other label, the change in hand too.
    g.font = F.label;
    const blocked = [...marks, ...taken];
    for (const cl of closings.sort((a, b) => Number(b.hot) - Number(a.hot))) {
      const txt = `comments close ${fmtDate(cl.t).replace(/ \d{4}$/, '')}`;
      // Above its bracket, so the bracket's own mark doesn't count against it.
      const w = g.measureText(txt).width + 6, x = cl.x + 5, y = cl.y - 1 - 12 * s;
      const box: Rect = [x - 2, y, x + w, y + 12 * s];
      if (box[2] > f.x1 || blocked.some(([a, b, c2, d]) => box[0] < c2 && box[2] > a && box[1] < d && box[3] > b)) continue;
      blocked.push(box);
      g.fillStyle = C.panel;
      g.fillRect(x - 2, y, w, 12 * s);
      g.fillStyle = C.blue;
      g.fillText(txt, x, y + 9.5 * s);
    }
  }

  /** The exposure ridge under the lanes: for each effective date, how much the changes of that day touch here (the
   *  weights the bricks are drawn with, summed). Solid where the date has passed, hatched where it's a forecast. */
  /** The exposure ridge under the lanes: the dollars the changes of each effective date move here, solid for what is
   *  billed so far and hatched for what is projected (a change still ahead counts as projected), the tallest named. */
  private drawRidge(f: AxisFrame, lanes: LaneGeo[], now: number): void {
    if (!this.o.weight || !lanes.length) return;
    const { g, colors: C } = f;
    const s = S();
    const last = lanes[lanes.length - 1]!;
    const y0 = Math.round(last.top + last.h) + 4, y1 = Math.round(f.y1) - 3;
    if (y1 - y0 < 24 * s) return;
    // Several changes can restate one count (a payer's bulletin on the CPT 2027 maternity codes counts a part of the
    // same episodes), so on each date only the largest figure of each calculator counts, and the calculators add up.
    const best = new Map<string, { t: number; billed: number; ahead: number; c: Change }>();
    for (const c of this.changes) {
      if (c.at == null || c.family === 'internal' || !counts(c) || (this.filters && !passes(c, this.filters))) continue;
      const v = impactOf(c);
      if (v.status !== 'computed') continue;
      const split = v.posted != null || v.forecast != null;
      const one = Math.abs(v.dollars ?? 0);
      const billed = split ? Math.abs(v.posted ?? 0) : c.at < now ? one : 0;
      const ahead = split ? Math.abs(v.forecast ?? 0) : c.at < now ? 0 : one;
      if (!billed && !ahead) continue;
      const key = `${c.at}|${(c.impact as { calc?: string } | null)?.calc ?? c.item_id}`;
      const was = best.get(key);
      if (!was || billed + ahead > was.billed + was.ahead) best.set(key, { t: c.at, billed, ahead, c });
    }
    // Zoomed out, a bar per week, so each stays wide enough to see; closer in, a bar per day
    const pxDay0 = f.x(f.t0 + DAY) - f.x(f.t0);
    const binDays = pxDay0 < 4 ? 7 : 1;
    const binOf = (t: number) => (binDays === 1 ? t : this.o.domain[0] + Math.floor((t - this.o.domain[0]) / (7 * DAY)) * 7 * DAY + 3.5 * DAY);
    const byDay = new Map<number, { billed: number; ahead: number; top: Change | null; topD: number; days: Set<number> }>();
    for (const b of best.values()) {
      const k = binOf(b.t);
      const d = byDay.get(k) ?? { billed: 0, ahead: 0, top: null, topD: 0, days: new Set<number>() };
      d.billed += b.billed;
      d.ahead += b.ahead;
      d.days.add(b.t);
      if (b.billed + b.ahead > d.topD) { d.top = b.c; d.topD = b.billed + b.ahead; }
      byDay.set(k, d);
    }
    g.strokeStyle = C.border;
    g.lineWidth = 1;
    g.beginPath();
    g.moveTo(f.x0, y1 + 0.5);
    g.lineTo(f.x1, y1 + 0.5);
    g.stroke();
    const max = Math.max(...[...byDay.values()].map((d) => d.billed + d.ahead), 1);
    const bw = clamp(pxDay0 * binDays * 0.8, 3, 40 * s);
    const room = y1 - y0 - 14 * s;
    let peak: { x: number; y: number; t: number; d: number; c: Change | null; one: boolean } | null = null;
    for (const [t, d] of byDay) {
      const x = f.x(t);
      if (x < f.x0 - bw || x > f.x1 + bw) continue;
      const hb = d.billed ? Math.max(1.5, (d.billed / max) * room) : 0;
      const ha = d.ahead ? Math.max(1.5, (d.ahead / max) * room) : 0;
      if (hb) { g.fillStyle = C.text2; g.fillRect(x - bw / 2, y1 - hb, bw, hb); }
      if (ha) {
        g.fillStyle = f.hatch.ink;
        g.fillRect(x - bw / 2, y1 - hb - ha, bw, ha);
        g.strokeStyle = C.text2;
        g.strokeRect(Math.round(x - bw / 2) + 0.5, Math.round(y1 - hb - ha) + 0.5, Math.max(1, Math.round(bw) - 1), Math.max(1, Math.round(ha) - 1));
      }
      if (!peak || d.billed + d.ahead > peak.d) peak = { x, y: y1 - hb - ha, t: d.days.size === 1 ? [...d.days][0]! : t - 3.5 * DAY, d: d.billed + d.ahead, c: d.top, one: d.days.size === 1 };
    }
    g.font = f.font.label;
    const txt = 'Dollars moved, by effective date · solid billed so far, hatched projected · Simulated';
    const tw = g.measureText(txt).width;
    g.fillStyle = C.panel;
    g.fillRect(f.x0 + 4, y0 - 1, tw + 8, 12 * s);
    g.fillStyle = C.faint;
    g.fillText(txt, f.x0 + 8, y0 + 9 * s);
    // The tallest, named beside its bar
    if (peak && peak.d >= 1000) {
      const money = peak.d >= 1e6 ? `$${(peak.d / 1e6).toFixed(2)}M` : `$${Math.round(peak.d / 1000)}K`;
      const name = peak.c ? ` · ${peak.c.title.replace(/\s*\(.*\)$/, '').slice(0, 42)}` : '';
      const lab = `${money} ${peak.one ? 'on' : 'in the week of'} ${fmtDate(peak.t).replace(/ \d{4}$/, '')}${name}`;
      g.font = f.font.labelSans;
      const lw = g.measureText(lab).width;
      const lx = peak.x + bw / 2 + 6 + lw < f.x1 ? peak.x + bw / 2 + 6 : peak.x - bw / 2 - 6 - lw;
      const ly = Math.max(y0 + 22 * s, peak.y + 10 * s);
      if (lx > f.x0 + tw + 16 || ly > y0 + 14 * s) {
        g.fillStyle = C.panel;
        g.fillRect(lx - 3, ly - 10 * s, lw + 6, 14 * s);
        g.fillStyle = C.text;
        g.fillText(lab, lx, ly);
      }
    }
  }

  private brick(g: CanvasRenderingContext2D, C: Palette, f: AxisFrame, p: Placed, st: { hot: boolean; inChain: boolean; past: boolean; review: boolean }): void {
    const { x, y, w, h: hh, c } = p;
    // A change that touches nothing counted here recedes; the heavier ones carry the ink.
    const recede = !!this.o.weight && p.wt <= 1.001 && c.family !== 'internal';
    const ink = st.hot || (!st.past && p.wt >= 2) ? C.text : st.past || recede ? C.neutral : C.text2;
    const rx = Math.round(x) + 0.5, ry = Math.round(y) + 0.5, rw = Math.max(1, Math.round(w) - 1), rh = Math.max(1, Math.round(hh) - 1);
    if (c.certainty === 1) {
      g.fillStyle = f.hatch.blue;
      g.fillRect(x, y, w, hh);
      g.strokeStyle = st.review ? C.accent : C.blue;
      g.lineWidth = 1;
      g.strokeRect(rx, ry, rw, rh);
    } else if (c.certainty === 2) {
      g.strokeStyle = st.hot ? C.text : C.text2;
      g.lineWidth = 1;
      g.setLineDash([3, 2]);
      g.strokeRect(rx, ry, rw, rh);
      g.setLineDash([]);
    } else if (w >= 26 * S() && hh >= 6 && c.family !== 'internal' && !st.past) {
      // Wide enough to show readiness: four cells, filled when the step is done.
      const r = readinessOf(c);
      g.strokeStyle = st.review ? C.accent : ink;
      g.lineWidth = 1;
      g.strokeRect(rx, ry, rw, rh);
      const cw = (w - 3 - 3) / 4;
      READINESS.forEach(([k], i) => {
        if (!r[k]) return;
        g.fillStyle = st.review ? C.accent : ink;
        g.fillRect(x + 2 + i * (cw + 1), y + 2, cw, hh - 4);
      });
    } else {
      g.fillStyle = st.review ? C.accent : ink;
      g.fillRect(x, y, w, hh);
    }
    if (st.hot) {
      g.strokeStyle = C.text;
      g.lineWidth = 1.5;
      g.strokeRect(x - 2, y - 2, w + 4, hh + 4);
    } else if (st.inChain) {
      g.strokeStyle = C.blue;
      g.lineWidth = 1.2;
      g.strokeRect(x - 1.5, y - 1.5, w + 3, hh + 3);
    }
    if (c.fresh) {
      g.strokeStyle = C.accent;
      g.lineWidth = 1.5;
      g.strokeRect(x - 3, y - 3, w + 6, hh + 6);
    }
  }

  /** A title beside each brick, knocked out over the stems behind it. Its room ends at the first mark (brick, tick,
   *  bracket, count) whose height it shares, at the chart's edge, and, for a change already in effect, at Now: a past
   *  title never crosses into the future. Titles never touch each other. The ones that matter most are written first
   *  (the change in hand, its lifecycle, dates waiting for review, the key dates' changes, the heaviest, what's ahead);
   *  at the widest zooms a pile keeps three, and the rest give their names on hover. */
  private titles(f: AxisFrame, marks: Rect[], now: number): Rect[] {
    const { g, colors: C } = f;
    const drawn: Rect[] = [];
    const F = fonts();
    const s = S();
    const active = this.selected ?? this.hovered;
    const chain = new Set(active ? chainOf(active, this.changes).map((c) => c.item_id) : []);
    const xNow = f.x(now);
    const wide = (f.t1 - f.t0) / DAY > 240;
    // The box a line of 11 px text needs: ascenders above the baseline, descenders below.
    const asc = 8.6 * s, desc = 2.6 * s;
    type Cand = { p: Placed; text: string; x: number; y: number; tw: number; font: string; rank: number };
    const cands: Cand[] = [];
    for (const p of this.placed.values()) {
      if (p.row < 0 || p.h < 5 * s) continue;
      if (this.filters && !passes(p.c, this.filters)) continue;
      const font = p.h >= 9.5 * s ? F.labelSans : `400 ${(11 * s).toFixed(2)}px "Fira Sans"`;
      const x = p.x + p.w + 6, y = p.y + Math.min(p.h, 12 * s) / 2 + 4 * s;
      const top = y - asc, bot = y + desc;
      let limit = f.x1 - 4;
      if (p.c.at! < now && xNow > x) limit = Math.min(limit, xNow - 5);
      for (const m of marks) {
        if (m[1] >= bot || m[3] <= top || m[2] <= x - 3) continue;
        if (m[0] <= p.x + p.w + 1 && m[2] >= p.x - 1 && m[1] >= p.y - 2 && m[3] <= p.y + p.h + 2) continue; // its own brick
        limit = m[0] < x + 2 ? x : Math.min(limit, m[0] - 4);
      }
      const room = limit - x;
      if (room < 70 * s) continue;
      g.font = font;
      let t = p.c.title;
      if (g.measureText(t).width > room) {
        while (t.length > 4 && g.measureText(`${t}…`).width > room) t = t.slice(0, -1);
        // Cut at a word, not inside one, and not after a small word
        const cut = t.lastIndexOf(' ');
        if (cut >= 8 && cut < t.length - 1) t = t.slice(0, cut);
        t = t.replace(/[\s,;:(·–-]+$/, '');
        for (let k = 0; k < 4 && /\s((for|and|the|of|to|in|a|an|with|on|at|by|from)|\S{1,2})$/i.test(t); k++) t = t.replace(/\s+\S+$/, '');
        // A stub says too little: the brick keeps its name for hover instead.
        if (t.length < 10 || t.length < p.c.title.length * 0.4) continue;
        t = `${t}…`;
      }
      const id = p.c.item_id;
      const rank = active?.item_id === id ? 0 : chain.has(id) ? 1 : p.c.status === 'needs_review' ? 2 : this.lit.has(id) ? 3
        : p.wt >= 1.6 ? 4 : p.c.at! >= now - DAY ? 5 : 6;
      cands.push({ p, text: t, x, y, tw: g.measureText(t).width, font, rank });
    }
    cands.sort((a, b) => a.rank - b.rank || b.p.wt - a.p.wt || a.p.row - b.p.row || a.x - b.x);
    const perPile = new Map<string, number>();
    for (const c of cands) {
      const pk = `${c.p.c.family}:${c.p.pile}`;
      if (wide && c.rank > 1 && (perPile.get(pk) ?? 0) >= PILE_LABELS) continue;
      const box: Rect = [c.x - 3, c.y - asc, c.x + c.tw + 3, c.y + desc];
      if (drawn.some((b) => box[0] < b[2] && box[2] > b[0] && box[1] < b[3] && box[3] > b[1])) continue;
      perPile.set(pk, (perPile.get(pk) ?? 0) + 1);
      const hot = active?.item_id === c.p.c.item_id;
      g.font = c.font;
      g.fillStyle = C.panel;
      g.fillRect(box[0], box[1], box[2] - box[0], box[3] - box[1]);
      g.fillStyle = hot ? C.text : c.p.c.status === 'needs_review' ? C.accent : c.p.c.at! < now - DAY ? C.faint : C.text2;
      g.fillText(c.text, c.x, c.y);
      drawn.push(box);
      this.hits.push({ x: box[0], y: box[1], w: box[2] - box[0], h: box[3] - box[1], c: c.p.c });
    }
    return drawn;
  }

  /** The key dates: a dashed line through every lane, and a callout in the band above. The callouts keep the dates'
   *  order from left to right, and no leader crosses another key date's line. When room runs short, the secondary dates
   *  fold to pills (their date alone) first; 1 January keeps its lines longest. Callouts are opaque, so other dates'
   *  lines pass behind them. */
  private drawKeyDates(f: AxisFrame, lanes: LaneGeo[]): void {
    const { g, colors: C } = f;
    const s = S();
    const band = this.o.band ? Math.round(this.o.band.height * s) : 0;
    const yTop = f.y0 + band + 4, yBot = lanes.length ? lanes[lanes.length - 1]!.top + lanes[lanes.length - 1]!.h : f.y1;
    const bandH = (lanes[0]?.top ?? f.y1) - yTop - 6 * s;
    const items = this.boxes.map((b) => ({ b, ax: f.x(this.dateOf(b.h)), primary: !!b.h.count }));
    const shown = items.filter((it) => it.ax >= f.x0 && it.ax <= f.x1).sort((a, b) => a.ax - b.ax);
    for (const it of items) if (!shown.includes(it)) it.b.el.style.visibility = 'hidden';
    for (const it of shown) {
      g.strokeStyle = C.text2;
      g.globalAlpha = 0.7;
      g.lineWidth = 1;
      g.setLineDash([2, 4]);
      g.beginPath();
      g.moveTo(Math.round(it.ax) + 0.5, yTop + 9);
      g.lineTo(Math.round(it.ax) + 0.5, yBot);
      g.stroke();
      g.setLineDash([]);
      g.globalAlpha = 1;
    }
    type Spot = { i: number; x: number; y: number; w: number; h: number; compact: boolean; left: boolean; yc: number; lx0: number; lx1: number };
    const n = shown.length;
    const bandX0 = Math.round(14 * s), gap = 16 * s, rowGap = 6 * s;
    const value = (it: (typeof shown)[number], compact: boolean) => (compact ? 1 : it.primary ? 12 : 3);
    let best: { score: number; spots: Spot[] } | null = null;
    const cur: Spot[] = [];
    const place = (i: number, score: number, left: number): void => {
      if (best && score + shown.slice(i).reduce((a, it) => a + value(it, false), 0) <= best.score) return;
      if (i === n) { best = { score, spots: cur.slice() }; return; }
      const it = shown[i]!;
      for (const compact of [false, true]) {
        const w = compact ? it.b.wc : it.b.w, hh = compact ? it.b.hc : it.b.hf;
        const seen = new Set<number>();
        for (const want of [it.ax + 12 * s, it.ax - 12 * s - w, it.ax - w / 2, bandX0, f.x1 - w - 2]) {
          const x = Math.round(clamp(want, bandX0, f.x1 - w - 2));
          if (seen.has(x) || x < left) continue;  // keep the dates' order from left to right
          seen.add(x);
          const toLeft = x + w / 2 < it.ax;
          let y = 0;
          for (const p of cur) if (x < p.x + p.w + gap && x + w + gap > p.x) y = Math.max(y, p.y + p.h + rowGap);
          if (y + hh > bandH) continue;
          const yc = y + 11 * s, edge = toLeft ? x + w : x;
          const lx0 = Math.min(it.ax, edge), lx1 = Math.max(it.ax, edge);
          // No leader crosses another key date's line, and none passes behind another callout.
          if (shown.some((o, k) => k !== i && o.ax > lx0 + 2 && o.ax < lx1 - 2)) continue;
          const blocked = cur.some((p) => (lx1 > p.x - 2 && lx0 < p.x + p.w + 2 && yc > p.y - 2 && yc < p.y + p.h + 2)
            || (p.lx1 > x - 2 && p.lx0 < x + w + 2 && p.yc > y - 2 && p.yc < y + hh + 2));
          if (blocked) continue;
          cur.push({ i, x, y, w, h: hh, compact, left: toLeft, yc, lx0, lx1 });
          const over = x < it.ax - 2 && it.ax + 2 < x + w;
          place(i + 1, score + value(it, compact) + (toLeft ? 0 : 0.1) - (over ? 0.6 : 0) - Math.max(0, lx1 - lx0 - 12 * s) * 0.0015, x + 1);
          cur.pop();
        }
      }
      place(i + 1, score, left);
    };
    place(0, 0, -Infinity);
    const spots = (best as { spots: Spot[] } | null)?.spots ?? [];
    shown.forEach((it, i) => {
      const sp = spots.find((p) => p.i === i);
      it.b.el.style.visibility = sp ? 'visible' : 'hidden';
      it.b.el.classList.toggle('compact', !!sp?.compact);
      g.fillStyle = C.text;
      if (!sp) { g.fillRect(Math.round(it.ax) - 2, yTop + 7, 5, 5); return; }
      it.b.el.style.transform = `translate(${Math.round(sp.x)}px, ${Math.round(yTop + sp.y)}px)`;
      const yc = Math.round(yTop + sp.y + (sp.compact ? sp.h / 2 : 11 * s)) + 0.5;
      g.fillRect(Math.round(it.ax) - 2, yc - 2.5, 5, 5);
      const edge = sp.left ? sp.x + sp.w : sp.x;
      if (Math.abs(edge - it.ax) > 3) {
        g.strokeStyle = C.text2;
        g.beginPath();
        g.moveTo(it.ax, yc);
        g.lineTo(edge + (sp.left ? 2 : -2), yc);
        g.stroke();
      }
    });
  }

  private dateOf(hl: Highlight): number {
    const [y, m, d] = hl.date.split('-').map(Number) as [number, number, number];
    return new Date(y, m - 1, d).getTime();
  }

  private buildCallouts(): void {
    this.callouts.replaceChildren();
    this.lit.clear();
    const built: { el: HTMLElement; h: Highlight }[] = [];
    for (const hl of HIGHLIGHTS) {
      const t = this.dateOf(hl);
      const on = this.changes.filter((c) => c.at === t && counts(c) && !!c.effective_on);
      const rows = hl.lines
        .map((ln, i) => ({ ln, i, items: lineItems(ln, this.byId, this.changes, t) }))
        .filter((r) => r.items.length);
      for (const r of rows) for (const c of r.items) this.lit.add(c.item_id);
      if (!rows.length && !on.length) continue;
      const head = h('button', { type: 'button', class: 'cw-co-h', title: hl.title },
        h('span', { class: 'd' }, hl.title),
        h('span', { class: 's' }, hl.title.replace(/ (\w{3})\w* (\d{4})$/, ' $1 $2')),
        hl.count && on.length ? h('span', { class: 'n' }, `${on.length} changes`) : null);
      head.addEventListener('click', () => this.o.onCallout(hl, null));
      const el = h('div', { class: 'cw-co', 'data-date': hl.date }, head,
        rows.map((r) => {
          const b = h('button', { type: 'button', class: `cw-co-l${r.items.some((c) => c.certainty === 1) ? ' prop' : ''}`, 'data-line': String(r.i) }, lineText(r.ln, r.items));
          b.addEventListener('click', () => this.o.onCallout(hl, r.i));
          b.addEventListener('pointerenter', () => { this.hovered = r.items[0] ?? null; this.axis.redraw(); });
          b.addEventListener('pointerleave', () => { this.hovered = null; this.axis.redraw(); });
          return b;
        }));
      this.callouts.append(el);
      built.push({ el, h: hl });
    }
    const measure = () => {
      this.boxes = built.map((b) => {
        b.el.classList.remove('compact');
        const w = b.el.offsetWidth || 240, hf = b.el.offsetHeight || 100;
        b.el.classList.add('compact');
        const wc = b.el.offsetWidth || 200, hc = b.el.offsetHeight || 24;
        b.el.classList.remove('compact');
        return { ...b, w, hf, wc, hc };
      });
      this.axis.redraw();
    };
    measure();
    void document.fonts?.ready.then(measure);
  }

  private renderLabels(): void {
    const s = S();
    const band = this.o.band;
    if (band) {
      band.label.classList.add('cw-lane', 'cw-band-lab');
      band.label.setAttribute('style', `top:${Math.round(this.bandTop + 2 * s)}px;height:${Math.round(band.height * s - 4 * s)}px`);
    }
    this.labels.replaceChildren(...(band ? [band.label] : []), ...this.lanes.map((l) => {
      const list = this.changes.filter((c) => c.family === l.id);
      const ahead = list.filter((c) => c.at != null && c.at >= wallNow().getTime() - DAY).length;
      const off = !!this.filters && this.filters.lanes.size > 0 && !this.filters.lanes.has(l.id);
      const b = h('button', { type: 'button', class: `cw-lane${off ? ' off' : ''}`, 'data-lane': l.id, title: `Show only ${LANE_LABEL[l.id].toLowerCase()}; press again for every lane`,
        style: `top:${Math.round(l.top + 6 * s)}px;height:${Math.max(0, Math.round(l.h - 8 * s))}px` },
        h('span', { class: 'nm' }, LANE_LABEL[l.id]),
        h('span', { class: 'ct' }, list.length ? `${list.length}${ahead ? ` · ${ahead} ahead` : ''}` : l.id === 'internal' ? 'rules registry' : 'none yet'));
      b.addEventListener('click', () => this.o.onLane(l.id));
      return b;
    }));
  }

  // Hands ----------------------------------------------------------------------------------------------------------------

  private hitAt(e: MouseEvent): Change | null {
    const r = this.axis.el.getBoundingClientRect();
    const x = e.clientX - r.left, y = e.clientY - r.top;
    let best: Hit | null = null;
    for (let i = this.hits.length - 1; i >= 0; i--) {
      const hh = this.hits[i]!;
      if (x >= hh.x - 2 && x <= hh.x + hh.w + 2 && y >= hh.y - 1 && y <= hh.y + hh.h + 1) { best = hh; break; }
    }
    if (best && this.filters && !passes(best.c, this.filters)) return null;
    return best?.c ?? null;
  }

  private setHover(c: Change | null): void {
    if (c?.item_id === this.hovered?.item_id) return;
    this.hovered = c;
    this.axis.redraw();
  }

  private bandHit(e: MouseEvent): unknown {
    if (!this.o.band) return null;
    const r = this.axis.el.getBoundingClientRect();
    return this.o.band.hitAt(e.clientX - r.left, e.clientY - r.top);
  }

  private hover(e: PointerEvent): void {
    if (e.buttons) return;
    const bh = this.bandHit(e);
    if (bh) {
      this.setHover(null);
      this.axis.el.style.cursor = 'pointer';
      tip.show(this.o.band!.tip(bh), { x: e.clientX, y: e.clientY });
      return;
    }
    const c = this.hitAt(e);
    this.setHover(c);
    if (!c) { tip.hide(80); return; }
    this.axis.el.style.cursor = 'pointer';
    tip.show(tipBody(c), { x: e.clientX, y: e.clientY });
  }

  private click(e: MouseEvent): void {
    const d = this.down;
    this.down = null;
    if (d && Math.hypot(e.clientX - d.x, e.clientY - d.y) > 4) return;
    const bh = this.bandHit(e);
    if (bh) { tip.hide(); this.o.band!.click(bh); return; }
    const c = this.hitAt(e);
    if (c) { tip.hide(); this.o.onSelect(c); }
  }
}

function tipBody(c: Change): HTMLElement {
  const dates: string[] = [];
  if (c.published_on) dates.push(`Published ${fmtDate(c.published_on)}`);
  if (c.effective_on) dates.push(`takes effect ${fmtDate(c.effective_on)}`);
  if (c.comment_close_on) dates.push(`comments close ${fmtDate(c.comment_close_on)}`);
  const r = readinessOf(c);
  const done = Object.values(r).filter(Boolean).length;
  return h('div', null,
    h('span', { class: 'h' }, c.title),
    h('div', null, `${LANE_LABEL[c.family]} · ${c.source_name ?? c.source_id}`),
    h('div', null, dates.join(', ') || 'No date yet'),
    h('div', null, `${KIND_LABEL[c.kind] ?? c.kind} · ${STATUS_LABEL[c.status] ?? c.status}${c.family !== 'internal' && c.at ? ` · ${done} of 4 steps ready` : ''}`));
}
