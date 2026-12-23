// The history: code sets and rules on the kit's TimeAxis, FY2024 to FY2028. Each version is a bar along valid time (when
// it applies); under it a thin line is its record (from when it was recorded to when it was superseded), with marks for
// published (P), approved (A) and deployed here (D). Superseded versions are hatched; proposals the change watch found
// are hatched blue, expected ones dashed. The DRG weights lane opens into the FY2027 correction: the final rule and its
// correction stacked, the eight days this system priced on the August table in orange, and the claims of each day.

import { clamp, ease, fmtDate, fmtNum, fonts, h, lerp, ringOnce, tip, tween, TimeAxis, wallNow, type AxisFrame, type AxisView, type Palette } from '../../kit';
import { approvedOn, DAY, dateOf, deployedOn, FOLDS, LANES, pack, predecessor, type Bar, type Correction, type Lane, type StoryDates } from './model';
import type { HorizonBand } from '../changes/horizon';
import { plain } from '../changes/model';

/** Table 5 of the final rule and of the correction: every DRG's weight under both (weights.json, from CMS's files). */
export interface Weights {
  counts: { drgs: number; changed: number; up: number; down: number };
  drgs: [string, string, string, number, number][];
  titles: Record<string, string>;
  sources: { id: string; label: string; published: string; url: string }[];
}

interface LaneGeo { lane: Lane; top: number; h: number; rows: number }
interface Hit { x: number; y: number; w: number; h: number; bar?: Bar; story?: string; day?: string }

export interface HistoryOptions {
  domain: [number, number];
  now: number;
  weights: Weights;
  story: StoryDates;
  /** The correction's accounts from the app server; null while it loads. */
  correction: Correction | null;
  onSelect(b: Bar): void;
  onLane(id: string): void;
  /** Open a folded group (from its summary lane) or fold it again (from its group's name). */
  onFold(key: string, open: boolean): void;
  onStory(key: string): void;
  onView?(v: AxisView): void;
  /** The deployment gap band above the fiscal years. */
  band?: HorizonBand;
}

const S = () => fonts().scale;
const ts = (iso: string) => dateOf(iso)!;
const signedUsd = (x: number) => `${x < 0 ? '−' : '+'}$${Math.abs(x).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

export class History {
  readonly el: HTMLElement;
  readonly axis: TimeAxis;
  private labels: HTMLElement;
  private o: HistoryOptions;
  private bars: Bar[] = [];
  private rows = new Map<string, number>();
  private lanes: LaneGeo[] = [];
  private hits: Hit[] = [];
  private selected: Bar | null = null;
  private hovered: Bar | null = null;
  private focusLane: string | null = null;
  /** The lanes given the room: one lane (DRG weights), or every lane of an opened group (the guideline rules). */
  private focusSet = new Set<string>();
  private focusT = 0;
  /** Folded groups that are open: their detailed lanes show instead of their summary lane. */
  private open = new Set<string>();
  /** The rule whose panel is open: its bars and lane are marked on the stage. */
  private selRule: string | null = null;
  private geoKey = '';
  private bandTop = 0;
  private down: { x: number; y: number } | null = null;
  private storyPos = new Map<string, { x: number; y: number }>();

  constructor(host: HTMLElement, o: HistoryOptions) {
    this.o = o;
    const canvasHost = h('div', { class: 'rh-canvas' });
    this.labels = h('div', { class: 'rh-lanes' });
    this.el = h('div', { class: 'rh-history' }, canvasHost, this.labels);
    host.append(this.el);
    this.axis = new TimeAxis(canvasHost, {
      domain: o.domain, now: o.now, playhead: null, future: 'none', minimap: true, miniYears: true,
      margin: { left: Math.round(196 * S()), right: 16 }, label: 'Valid time, FY2024 to FY2028',
      layers: [(f) => this.draw(f)], onView: (v) => o.onView?.(v),
    });
    const c = this.axis.el;
    c.addEventListener('pointerdown', (e) => { this.down = { x: e.clientX, y: e.clientY }; });
    c.addEventListener('pointermove', (e) => this.hover(e));
    c.addEventListener('pointerleave', () => { this.setHover(null); tip.hide(60); });
    c.addEventListener('click', (e) => this.click(e));
  }

  setData(bars: Bar[]): void {
    this.bars = bars;
    this.rows.clear();
    for (const l of LANES) this.rows.set(l.id, pack(bars.filter((b) => b.lane === l.id), this.o.domain[1]));
    this.geoKey = '';
    this.axis.redraw();
  }

  select(b: Bar | null): void { this.selected = b; this.axis.redraw(); }
  /** The correction's accounts, once the app server answers (or again, when it recomputes them). */
  setCorrection(c: Correction | null): void { this.o.correction = c; this.axis.redraw(); }
  get focused(): string | null { return this.focusLane; }

  /** Give one lane, or a set of lanes, most of the room (or share it out again), with a glide. */
  focus(id: string | string[] | null, ms = 700): Promise<void> {
    const from = this.focusT, to = id ? 1 : 0;
    if (id) {
      const ids = Array.isArray(id) ? id : [id];
      this.focusLane = ids[0] ?? null;
      this.focusSet = new Set(ids);
    }
    return tween(ms, (t) => { this.focusT = lerp(from, to, t); this.geoKey = ''; this.axis.redraw(); }).done.then(() => {
      if (!id) { this.focusLane = null; this.focusSet = new Set(); }
      this.geoKey = '';
      this.axis.redraw();
    });
  }

  /** Open or fold a group (guidelines, coding): open, its lanes show one by one; folded, a single summary lane. */
  fold(key: string, open: boolean): void {
    if (this.open.has(key) === open) return;
    if (open) this.open.add(key); else this.open.delete(key);
    this.geoKey = '';
    this.axis.redraw();
  }
  isOpen(key: string): boolean { return this.open.has(key); }

  /** Mark a rule's bars and lane (null clears). */
  selectRule(id: string | null): void { this.selRule = id; this.geoKey = ''; this.axis.redraw(); }

  /** The lanes on the stage now: folded groups show their summary lane, open ones their detailed lanes. */
  lanesNow(): Lane[] {
    return LANES.filter((l) => (l.expand ? this.open.has(l.expand) : l.summary ? !this.open.has(l.summary) : true));
  }

  private ruleIn(b: Bar): boolean {
    const id = this.selRule;
    return !!id && (b.rule?.rule_id === id || !!b.members?.some((m) => m.rule?.rule_id === id));
  }

  /** Page position of a story mark of the worked example, for the demo's rings. */
  storyAt(key: string): { x: number; y: number } | null {
    const p = this.storyPos.get(key);
    if (!p) return null;
    const r = this.axis.el.getBoundingClientRect();
    return { x: r.left + p.x, y: r.top + p.y };
  }

  ringStory(key: string, color: 'accent' | 'blue' | 'text' = 'text'): Promise<void> {
    const p = this.storyAt(key);
    return p ? ringOnce(p, { color, spread: 18, ms: 1100 }) : Promise.resolve();
  }

  rectOf(id: string): DOMRect | null {
    const hit = this.hits.find((x) => x.bar?.id === id);
    if (!hit) return null;
    const r = this.axis.el.getBoundingClientRect();
    return new DOMRect(r.left + hit.x, r.top + hit.y, hit.w, hit.h);
  }

  destroy(): void { this.axis.destroy(); this.el.remove(); }

  // Layout ------------------------------------------------------------------------------------------------------------

  /** A row: a bar 13 px tall (room for its label inside) and the record line under it with its marks. */
  private rowH(_lane: Lane, focused: boolean): number {
    return (focused ? (this.focusSet.size > 1 ? 32 : 26) : 21) * S();
  }

  /** The top of a row: rows sit at the top of their lane, or in its middle when an opened group gives the lane room. */
  private rowTop(lg: LaneGeo, rowH: number, row: number): number {
    const s = S();
    const pad = this.focusSet.size > 1 && this.focusSet.has(lg.lane.id) ? Math.max(0, (lg.h - lg.rows * rowH - 8 * s) / 2) * this.focusT : 0;
    return lg.top + 4 * s + pad + row * rowH;
  }

  private layout(f: AxisFrame): LaneGeo[] {
    const s = S();
    const lanes = this.lanesNow();
    const band = this.o.band ? Math.round(this.o.band.height * s) : 0;
    const top = f.y0 + band + Math.round(26 * s), avail = f.y1 - top;
    const groupGap = Math.round(20 * s);
    const groups = new Set(lanes.map((l) => l.group)).size;
    const usable = avail - groupGap * (groups - 1);
    const natural = lanes.map((l) => Math.max(22 * s, 7 * s + (this.rows.get(l.id) ?? 1) * this.rowH(l, false)));
    const sumN = natural.reduce((a, b) => a + b, 0);
    const scale = sumN > usable ? usable / sumN : 1;
    const base = natural.map((v) => v * scale + (scale === 1 ? (usable - sumN) / lanes.length : 0));
    let heights = base;
    if (this.focusSet.size && this.focusT > 0) {
      const on = lanes.map((l) => this.focusSet.has(l.id));
      const min = 15 * s;
      const n = on.filter(Boolean).length || 1;
      const big = usable - min * (lanes.length - n);
      const share = lanes.map((_l, i) => (on[i] ? natural[i]! : 0));
      const sumS = share.reduce((a, b) => a + b, 0) || 1;
      const target = lanes.map((_, i) => (on[i] ? (big * share[i]!) / sumS : min));
      heights = base.map((v, i) => lerp(v, target[i]!, this.focusT));
    }
    let y = top, prev = '';
    return lanes.map((l, i) => {
      if (prev && l.group !== prev) y += groupGap * (1 - 0.6 * this.focusT * (this.focusSet.size > 1 ? 0 : 1));
      prev = l.group;
      const g = { lane: l, top: y, h: heights[i]!, rows: this.rows.get(l.id) ?? 1 };
      y += heights[i]!;
      return g;
    });
  }

  // Drawing -----------------------------------------------------------------------------------------------------------

  private draw(f: AxisFrame): void {
    const { g, colors: C } = f;
    const s = S();
    this.lanes = this.layout(f);
    this.bandTop = f.y0;
    const key = `${f.w}x${f.h}:${this.lanes.map((l) => `${l.lane.id}@${Math.round(l.top)}`).join(',')}:${this.selRule}:${Math.round(this.focusT)}`;
    if (key !== this.geoKey) { this.geoKey = key; this.renderLabels(); }
    this.hits = [];
    this.storyPos.clear();
    const band = this.o.band ? Math.round(this.o.band.height * s) : 0;
    if (this.o.band) this.o.band.draw(f, f.y0, band);
    this.fyBand(f, f.y0 + band);

    const pxDay = f.x(f.t0 + DAY) - f.x(f.t0);
    const now = f.now ?? wallNow().getTime();
    for (const lg of this.lanes) {
      const { lane, top } = lg;
      g.strokeStyle = C.border;
      g.lineWidth = 1;
      g.beginPath();
      g.moveTo(f.x0, Math.round(top) + 0.5);
      g.lineTo(f.x1, Math.round(top) + 0.5);
      g.stroke();
      const list = this.bars.filter((b) => b.lane === lane.id);
      // The selected rule's lane, tinted the whole way across
      if (this.selRule && list.some((b) => this.ruleIn(b))) {
        g.fillStyle = C.surface2;
        g.fillRect(f.x0, Math.round(top) + 1, f.x1 - f.x0, Math.max(0, lg.h - 1));
      }
      const focused = this.focusSet.has(lane.id) && this.focusT > 0.5;
      const story = focused && lane.id === 'msdrg_weights' && lg.h > 220 * s;
      const rowH = Math.min(this.rowH(lane, focused), (lg.h - 7 * s) / Math.max(1, lg.rows));
      const compact = rowH < 9 * s;
      // Before the first recorded version: hatched, nothing recorded.
      const first = Math.min(...list.filter((b) => b.kind !== 'proposal' && b.from != null).map((b) => b.from!));
      if (Number.isFinite(first) && f.x(first) > f.x0 + 2) {
        g.save();
        g.globalAlpha = 0.3;
        g.fillStyle = f.hatch.faint;
        const yb = this.rowTop(lg, rowH, 0), hb = Math.min(lg.h - 8 * s, lg.rows * rowH);
        g.fillRect(f.x0, yb, Math.max(0, f.x(first) - f.x0 - 4), Math.max(2, hb));
        g.restore();
      }
      // An opened guideline lane says what its rule says, above its bars
      const only = lane.rules?.length === 1 ? list.find((b) => b.rule)?.rule : undefined;
      if (only && focused && this.focusSet.size > 1 && this.rowTop(lg, rowH, 0) - top >= 18 * s) {
        g.font = f.font.labelSans;
        g.fillStyle = C.text2;
        g.fillText(only.title, Math.max(f.x0, f.x(list.find((b) => b.from != null)?.from ?? f.t0)) + 6, this.rowTop(lg, rowH, 0) - 6 * s);
      }
      const skip = new Map<string, number>();
      for (const b of list) this.drawBar(f, C, b, lg, rowH, compact, now, skip);
      const taken: [number, number, number, number][] = [];
      for (const b of list) this.drawText(f, C, b, lg, rowH, compact, pxDay, now, focused, skip, list, taken);
      if (lane.id === 'msdrg_weights' && !story && this.focusT < 0.5) this.drawLagCallout(f, C, lg, rowH, compact, skip, taken);
      if (story) this.drawStory(f, C, lg, (lg.rows) * rowH + 10 * s);
    }
    // One note in the hatched stretch of the first lane, where there's room for it.
    const lg0 = this.lanes[0];
    if (lg0) {
      const first = Math.min(...this.bars.filter((b) => b.lane === lg0.lane.id && b.kind !== 'proposal' && b.from != null).map((b) => b.from!));
      const x1 = f.x(first);
      g.font = f.font.label;
      const txt = 'Nothing recorded in the registry before these versions';
      const tw = g.measureText(txt).width;
      if (Number.isFinite(x1) && x1 - f.x0 > tw + 30) {
        const y = lg0.top + Math.min(lg0.h, 24 * s) / 2 + 4 * s;
        g.fillStyle = C.panel;
        g.fillRect(f.x0 + 10, y - 10 * s, tw + 12, 14 * s);
        g.fillStyle = C.text2;
        g.fillText(txt, f.x0 + 16, y);
      }
    }
  }

  private fyBand(f: AxisFrame, top: number): void {
    const { g, colors: C } = f;
    const s = S();
    const y = top + 2, hh = 20 * s;
    g.font = f.font.label;
    for (let fy = 2024; fy <= 2029; fy++) {
      const a = new Date(fy - 1, 9, 1).getTime(), b = new Date(fy, 9, 1).getTime();
      const xa = f.x(a), xb = f.x(b);
      if (xb < f.x0 || xa > f.x1) continue;
      const l = Math.max(xa, f.x0), r = Math.min(xb, f.x1);
      if (fy % 2 === 0) { g.fillStyle = C.grid; g.fillRect(l, y, r - l, hh); }
      g.strokeStyle = C.borderStrong;
      g.beginPath();
      g.moveTo(Math.round(xa) + 0.5, y);
      g.lineTo(Math.round(xa) + 0.5, f.y1);
      g.stroke();
      const label = `FY${fy}`;
      const tw = g.measureText(label).width;
      if (r - l > tw + 12) { g.fillStyle = C.text2; g.fillText(label, Math.max(l, xa) + 6, y + 14 * s); }
    }
  }

  private geo(f: AxisFrame, b: Bar, lg: LaneGeo, rowH: number, compact: boolean) {
    const s = S();
    const focused = this.focusSet.has(lg.lane.id) && this.focusT > 0.5;
    const xa = f.x(b.from ?? 0), xb = f.x(b.to ?? f.t1 + 30 * DAY);
    const x = Math.max(xa, f.x0 - 2), w = Math.max(2, Math.min(xb, f.x1 + 2) - x);
    // A bar is 13 px when its row has room for that and the record line; otherwise what's left after the record line.
    const bh = compact ? Math.max(2, rowH - 1.5) : clamp(rowH - 7 * s, 4, focused ? 14 * s : 13 * s);
    const y = this.rowTop(lg, rowH, b.row ?? 0);
    return { xa, xb, x, w, bh, y, off: b.from == null || xb < f.x0 + 3 || xa > f.x1 - 3 };
  }

  private drawBar(f: AxisFrame, C: Palette, b: Bar, lg: LaneGeo, rowH: number, compact: boolean, now: number, skip: Map<string, number>): void {
    const { g } = f;
    const { xa, x, w, bh, y, off } = this.geo(f, b, lg, rowH, compact);
    if (off || b.from == null) return;
    const sel = this.ruleIn(b);
    const hot = this.selected?.id === b.id || this.hovered?.id === b.id || sel;
    const c = b.clocks;
    const superseded = !!c?.superseded_at;
    const valid = b.from <= now && (b.to == null || b.to > now);
    const future = b.from > now;
    if (b.kind === 'proposal') {
      if (b.change?.kind === 'expected') {
        g.strokeStyle = hot ? C.text : C.text2;
        g.setLineDash([3, 2]);
        g.strokeRect(Math.round(x) + 0.5, Math.round(y) + 0.5, w - 1, bh - 1);
        g.setLineDash([]);
      } else {
        g.fillStyle = f.hatch.blue;
        g.fillRect(x, y, w, bh);
        g.strokeStyle = C.blue;
        g.strokeRect(Math.round(x) + 0.5, Math.round(y) + 0.5, w - 1, bh - 1);
      }
    } else if (superseded) {
      g.fillStyle = f.hatch.ink;
      g.fillRect(x, y, w, bh);
      g.strokeStyle = C.text2;
      g.strokeRect(Math.round(x) + 0.5, Math.round(y) + 0.5, w - 1, bh - 1);
    } else if (future) {
      g.fillStyle = C.surface3;
      g.fillRect(x, y, w, bh);
      g.strokeStyle = C.text2;
      g.strokeRect(Math.round(x) + 0.5, Math.round(y) + 0.5, w - 1, bh - 1);
    } else {
      g.fillStyle = valid ? C.text2 : C.neutral;
      g.fillRect(x, y, w, bh);
    }
    // A summary bar: a notch wherever new versions start in the group.
    if (b.notches?.length) {
      g.fillStyle = C.panel;
      for (const t of b.notches) { const xn = f.x(t); if (xn > x + 2 && xn < x + w - 2) g.fillRect(Math.round(xn) - 1, y, 2, bh); }
    }
    // Local deployment: valid but not live here yet (hatched orange); the version it replaced, still in use (orange).
    const dep = dateOf(deployedOn(c));
    if (dep && dep > b.from && b.kind === 'version') {
      const xd = clamp(f.x(dep), f.x0, f.x1);
      if (xd > xa) {
        g.fillStyle = C.bg;
        g.fillRect(Math.max(xa, f.x0), y, xd - Math.max(xa, f.x0), bh);
        g.fillStyle = f.hatch.accent;
        g.fillRect(Math.max(xa, f.x0), y, xd - Math.max(xa, f.x0), bh);
        skip.set(b.id, xd);
        const pred = predecessor(b, this.bars);
        if (pred?.row != null) {
          const yp = this.rowTop(lg, rowH, pred.row);
          g.fillStyle = C.accent;
          g.fillRect(Math.max(xa, f.x0), yp, xd - Math.max(xa, f.x0), bh);
          skip.set(pred.id, xd);
        }
      }
    }
    if (hot) {
      g.strokeStyle = sel ? C.accent : C.text;
      g.lineWidth = 1.5;
      g.strokeRect(x - 2, y - 2, w + 4, bh + 4);
      g.lineWidth = 1;
    }
    this.hits.push({ x, y: y - 2, w, h: Math.max(bh + 4, rowH - 2), bar: b });
  }

  /** A bar's label: inside the bar when the bar is at least 13 px tall, after any stretch drawn in orange; otherwise
   *  beside it on a knockout, after its end or before its start, where its row is free; otherwise only on hover. */
  private drawText(f: AxisFrame, C: Palette, b: Bar, lg: LaneGeo, rowH: number, compact: boolean, pxDay: number, now: number, focused: boolean,
    skip: Map<string, number>, list: Bar[], taken: [number, number, number, number][]): void {
    const { g } = f;
    const s = S();
    const { xa, xb, x, bh, y, off } = this.geo(f, b, lg, rowH, compact);
    if (off || b.from == null) return;
    const hot = this.selected?.id === b.id || this.hovered?.id === b.id || this.ruleIn(b);
    const c = b.clocks;
    const superseded = !!c?.superseded_at;
    const valid = b.from <= now && (b.to == null || b.to > now);
    const future = b.from > now;
    if (!compact || focused) {
      const titled = !!lg.lane.noun;
      g.font = focused || titled ? f.font.labelSans : f.font.label;
      const txt = b.label;
      const tw = g.measureText(txt).width;
      const lx = Math.max(x, f.x0, skip.get(b.id) ?? -Infinity) + 5;
      const ty = y + bh / 2 + 4 * s;
      if (bh >= 13 * s - 0.5 && tw + 10 < Math.min(xb, f.x1) - lx) {
        const solid = b.kind !== 'proposal' && !superseded && !future;
        g.fillStyle = solid ? (valid ? C.bg : C.text) : b.kind === 'proposal' ? C.blue : C.text;
        if (!solid && b.kind !== 'proposal') { g.fillStyle = C.panel; g.fillRect(lx - 3, y + 2, tw + 6, bh - 4); g.fillStyle = C.text; }
        if (b.kind === 'proposal') { g.fillStyle = C.panel; g.fillRect(lx - 3, y + 2, tw + 6, bh - 4); g.fillStyle = C.blue; }
        if (b.notches?.length) { g.fillStyle = C.panel; g.fillRect(lx - 4, y, tw + 8, bh); g.fillStyle = C.text; }
        g.fillText(txt, lx, ty);
      } else if (!compact) {
        // Beside the bar: the row must be free from the label's start to its end.
        const row = list.filter((o) => o !== b && o.row === b.row && o.from != null);
        const free = (a0: number, a1: number) => a0 > f.x0 + 2 && a1 < f.x1 - 2
          && !row.some((o) => f.x(o.from!) < a1 + 4 && f.x(o.to ?? f.t1 + 30 * DAY) > a0 - 4)
          && !taken.some((t) => a0 < t[2] && a1 > t[0] && y - 2 < t[3] && y + bh + 2 > t[1]);
        const yb = y + Math.min(bh, 13 * s) / 2 + 4 * s;
        let lx2: number | null = null;
        if (xb < f.x1 && free(xb + 6, xb + 6 + tw + 6)) lx2 = xb + 6;
        else if (xa > f.x0 && free(xa - 12 - tw, xa - 6)) lx2 = xa - 6 - tw;
        if (lx2 != null) {
          g.fillStyle = C.panel;
          g.fillRect(lx2 - 3, yb - 10 * s, tw + 6, 14 * s);
          g.fillStyle = b.kind === 'proposal' ? C.blue : C.text2;
          g.fillText(txt, lx2, yb);
          taken.push([lx2 - 3, yb - 10 * s, lx2 + tw + 3, yb + 4 * s]);
        }
      }
    }

    // The record: recorded to superseded, with published, recorded, approved and deployed marks, where the row has room
    if (compact || !c || rowH - bh < 5 * s) return;
    const yr = y + bh + 3.5 * s;
    const rec = dateOf(c.recorded_at), sup = dateOf(c.superseded_at);
    if (rec != null) {
      const ra = clamp(f.x(rec), f.x0, f.x1), rb = clamp(sup != null ? f.x(sup) : f.x1, f.x0, f.x1);
      if (rb > ra) {
        g.strokeStyle = hot ? C.text : C.text2;
        g.globalAlpha = 0.85;
        g.lineWidth = 1.5;
        g.beginPath();
        g.moveTo(ra, Math.round(yr) + 0.5);
        g.lineTo(rb, Math.round(yr) + 0.5);
        g.stroke();
        if (sup != null && rb < f.x1) { g.beginPath(); g.moveTo(rb, yr - 3); g.lineTo(rb, yr + 4); g.stroke(); }
        g.globalAlpha = 1;
        g.lineWidth = 1;
        // A stem from the record's start to the bar when it was recorded before it applied
        if (ra < xa - 2) {
          g.strokeStyle = C.border;
          g.beginPath();
          g.moveTo(Math.min(xa, f.x1), yr + 0.5);
          g.lineTo(Math.min(xa, f.x1), y + bh);
          g.stroke();
        }
      }
    }
    const marks: [string, number | null, 'tick' | 'square' | 'hollow' | 'dep'][] = [
      ['P', dateOf(c.published_on), 'tick'], ['R', rec, 'square'], ['A', dateOf(approvedOn(c)), 'hollow'], ['D', dateOf(deployedOn(c)), 'dep'],
    ];
    let lastLetter = -Infinity;
    g.font = f.font.label;
    for (const [k, t, shape] of marks) {
      if (t == null) continue;
      const xm = f.x(t);
      if (xm < f.x0 - 1 || xm > f.x1 + 1) continue;
      if (shape === 'tick') { g.fillStyle = C.text; g.fillRect(Math.round(xm) - 1, yr - 4, 2, 8); }
      else if (shape === 'square') { g.fillStyle = C.text2; g.fillRect(Math.round(xm) - 2, yr - 2, 4, 4); }
      else if (shape === 'hollow') { g.strokeStyle = C.text; g.lineWidth = 1.2; g.strokeRect(Math.round(xm) - 3.5, yr - 3.5, 7, 7); g.lineWidth = 1; }
      else { g.fillStyle = C.blue; g.fillRect(Math.round(xm) - 3.5, yr - 3.5, 7, 7); }
      const showLetters = (focused || pxDay > 1.6 || hot) && rowH - bh >= 16 * s;
      if (showLetters && xm - lastLetter > 10 * s) {
        g.fillStyle = shape === 'dep' ? C.blue : C.faint;
        g.fillText(k, xm - 3, yr + 13 * s);
        lastLetter = xm;
      }
    }
  }

  /** In the overview, the DRG weights lane names its lag: days late, accounts priced on the August table, dollars. */
  private drawLagCallout(f: AxisFrame, C: Palette, lg: LaneGeo, rowH: number, compact: boolean, skip: Map<string, number>, taken: [number, number, number, number][]): void {
    if (compact) return;
    const { g } = f;
    const s = S();
    const cn = this.bars.find((b) => b.id === 'v:CMS-1849-CN');
    const D = this.o.story, corr = this.o.correction;
    if (!cn || !D.effective || !D.deployed) return;
    const late = Math.round((ts(D.deployed) - ts(D.effective)) / DAY);
    const txt = [`${late}-day lag`, corr?.available ? `${fmtNum(corr.count)} accounts` : null, corr?.available ? signedUsd(corr.amount) : null].filter(Boolean).join(' · ');
    const { xb, bh, y } = this.geo(f, cn, lg, rowH, compact);
    g.font = f.font.labelSans;
    const lab = cn.label;
    const start = Math.max(skip.get(cn.id) ?? f.x(cn.from!), f.x0) + 5 + g.measureText(lab).width + 14;
    const tw = g.measureText(txt).width;
    const yb = y + Math.min(bh, 13 * s) / 2 + 4 * s;
    if (start + tw + 10 > Math.min(xb, f.x1) - 4) return;
    if (taken.some((t) => start < t[2] && start + tw > t[0] && yb - 10 * s < t[3] && yb + 4 * s > t[1])) return;
    g.fillStyle = C.panel;
    g.fillRect(start - 5, y + 1, tw + 10, Math.max(4, bh - 2));
    g.fillStyle = C.accent;
    g.fillRect(start - 5, y + 1, 2, Math.max(4, bh - 2));
    g.fillStyle = C.accent;
    g.fillText(txt, start + 1, yb);
    this.hits.push({ x: start - 5, y, w: tw + 10, h: bh, story: 'callout' });
    this.storyPos.set('callout', { x: start + tw / 2, y: y + bh / 2 });
  }

  /** The FY2027 correction, told along the time axis: the dated marks from the registry, the days this system priced on
   *  the August table, and the accounts discharged each of those days (the app server's figure, Simulated). */
  private drawStory(f: AxisFrame, C: Palette, lg: LaneGeo, used: number): void {
    const { g } = f;
    const s = S();
    const D = this.o.story;
    const corr = this.o.correction;
    const yTrack = lg.top + used + 58 * s;
    const eff = D.effective ? ts(D.effective) : null, dep = D.deployed ? ts(D.deployed) : null;
    const short = (iso: string | null) => (iso ? fmtDate(iso) : '');
    const steps: { key: string; t: number | null; label: string; sub: string; above: number; right: boolean }[] = [
      { key: 'final', t: D.final ? ts(D.final) : null, label: 'Final rule published', sub: `CMS-1849-FR · ${short(D.final)}`, above: 1, right: false },
      { key: 'correction', t: D.correction ? ts(D.correction) : null, label: 'Correction published', sub: `CMS-1849-CN · ${short(D.correction)}`, above: 1, right: true },
      { key: 'effective', t: eff, label: 'Both take effect', sub: short(D.effective), above: -1, right: true },
      { key: 'deployed', t: dep, label: 'Correction deployed here', sub: `${short(D.deployed)} · Simulated`, above: -1, right: false },
    ];
    // The track
    g.strokeStyle = C.borderStrong;
    g.lineWidth = 1;
    g.beginPath();
    g.moveTo(f.x0, Math.round(yTrack) + 0.5);
    g.lineTo(f.x1, Math.round(yTrack) + 0.5);
    g.stroke();
    const xe = eff != null ? f.x(eff) : null, xd = dep != null ? f.x(dep) : null;
    if (xe != null && xd != null) {
      g.fillStyle = C.accent;
      g.fillRect(xe, yTrack - 2, xd - xe, 5);
    }
    const placed: [number, number, number, number][] = [];
    // The orange stretch's words take the first place above it; the steps' labels find their levels around them.
    let days: { txt: string; x: number; y: number; box: [number, number, number, number] } | null = null;
    if (eff != null && dep != null && xe != null && xd != null && xd - xe > 6) {
      g.font = f.font.labelSans;
      const n = Math.round((dep - eff) / DAY);
      const long = `${n} days on the August table`, brief = `${n} days late`;
      const txt = xe + 2 + g.measureText(long).width + 8 <= f.x1 ? long : brief;
      const tw = g.measureText(txt).width;
      const x = clamp(xe + 2, f.x0 + 4, f.x1 - tw - 8), y = yTrack - 11 * s;
      days = { txt, x, y, box: [x - 4, y - 12 * s, x + tw + 4, y + 4 * s] };
      placed.push(days.box);
    }
    for (const st of steps) {
      if (st.t == null) continue;
      const x = f.x(st.t);
      if (x < f.x0 - 40 || x > f.x1 + 40) continue;
      g.fillStyle = st.key === 'deployed' ? C.blue : C.text;
      g.fillRect(Math.round(x) - 5, yTrack - 5, 10, 10);
      this.storyPos.set(st.key, { x, y: yTrack });
      this.hits.push({ x: x - 8, y: yTrack - 8, w: 16, h: 16, story: st.key });
      g.font = f.font.label;
      const subW = g.measureText(st.sub).width;
      g.font = `600 ${(15 * s).toFixed(2)}px "Fira Sans Condensed"`;
      const tw = Math.max(g.measureText(st.label).width, subW);
      const right = st.right ? x - tw - 8 >= f.x0 : x + tw + 8 > f.x1;
      const lx = right ? x - 6 : x + 6;
      const bx0 = right ? lx - tw : lx, bx1 = right ? lx : lx + tw;
      const up = st.above > 0;
      // The first free level on this side of the track
      let level = 1, yl = 0;
      for (; level < 5; level++) {
        yl = up ? yTrack - 22 * s - (level - 1) * 30 * s : yTrack + 22 * s + (level - 1) * 30 * s;
        const box: [number, number, number, number] = [bx0 - 4, yl - 13 * s, bx1 + 4, yl + 15 * s];
        if (!placed.some((b) => box[0] < b[2] && box[2] > b[0] && box[1] < b[3] && box[3] > b[1])) { placed.push(box); break; }
      }
      g.strokeStyle = C.border;
      g.beginPath();
      g.moveTo(Math.round(x) + 0.5, up ? yTrack - 6 : yTrack + 6);
      g.lineTo(Math.round(x) + 0.5, up ? yl + 4 : yl - 12 * s);
      g.stroke();
      g.fillStyle = C.text;
      g.textAlign = right ? 'right' : 'left';
      g.fillText(st.label, lx, yl);
      g.font = f.font.label;
      g.fillStyle = st.key === 'deployed' ? C.blue : C.faint;
      g.fillText(st.sub, lx, yl + 13 * s);
      g.textAlign = 'left';
    }
    // The days on the August table, named above the orange stretch on a knockout (its place kept before the steps)
    if (days) {
      g.font = f.font.labelSans;
      g.fillStyle = C.panel;
      g.fillRect(days.box[0], days.box[1], days.box[2] - days.box[0], days.box[3] - days.box[1]);
      g.fillStyle = C.accent;
      g.fillText(days.txt, days.x, days.y);
    }

    // Accounts discharged each day of the window, all priced on the August table. The bars leave a band at the top for
    // the two group names; from the deployment on, the corrected table prices every account.
    const top = yTrack + 92 * s, bottom = lg.top + lg.h - 18 * s;
    if (bottom - top < 110 * s) return;
    // The two group names sit on line 1 and line 2; the tallest bar's count stays 20 px under line 2.
    const barTop = top + 40 * s + 20 + 18 * s;
    g.strokeStyle = C.borderStrong;
    g.beginPath();
    g.moveTo(f.x0, Math.round(bottom) + 0.5);
    g.lineTo(f.x1, Math.round(bottom) + 0.5);
    g.stroke();
    g.font = f.font.label;
    g.fillStyle = C.faint;
    const captions = [
      `Accounts discharged each day, priced on the August table · Simulated${corr?.live === false ? ' · snapshot of the app server' : ''}`,
      'Accounts discharged each day, priced on the August table · Simulated',
      'Accounts each day on the August table · Simulated',
    ];
    const caption = captions.find((c) => g.measureText(c).width < f.x1 - f.x0 - 12) ?? captions[captions.length - 1]!;
    g.fillText(caption, f.x0 + 6, bottom + 13 * s);
    if (!corr || !corr.available) {
      g.font = f.font.labelSans;
      g.fillStyle = C.text2;
      g.fillText(corr ? (corr.message ? plain(corr.message) : 'The app server has no figure for the correction yet.') : 'Asking the app server for the correction\'s accounts…', f.x0 + 6, bottom - 12 * s);
      return;
    }
    const grow = ease.app(clamp((this.focusT - 0.45) / 0.55, 0, 1));
    const pxDay = f.x(f.t0 + DAY) - f.x(f.t0);
    const bw = Math.max(2, pxDay * 0.72);
    const max = Math.max(1, ...corr.days.map((d0) => d0.count));
    const min = Math.min(...corr.days.map((d0) => d0.count));
    // Every bar's count when the bars are 24 px wide; narrower, only the peak and the lowest day.
    const every = bw >= 24 * s;
    const counts: [string, number, number][] = [];
    let peakDone = false, minDone = false;
    for (const d0 of corr.days) {
      const t = ts(d0.day);
      const x = f.x(t + DAY / 2) - bw / 2;
      if (x < f.x0 - bw || x > f.x1) continue;
      const hh = (((bottom - barTop) * d0.count) / max) * grow;
      g.fillStyle = C.accent;
      g.fillRect(x, bottom - hh, bw, hh);
      const isPeak = d0.count === max && !peakDone, isMin = d0.count === min && !minDone;
      if (isPeak) peakDone = true;
      if (isMin) minDone = true;
      if ((every || isPeak || isMin) && grow > 0.6) counts.push([fmtNum(d0.count), x + bw / 2, bottom - hh - 5]);
      this.hits.push({ x, y: bottom - hh, w: bw, h: hh, day: d0.day, story: 'claims' });
    }
    // The counts over their bars, each on a knockout so a taller neighbour doesn't cut it
    g.font = f.font.label;
    g.textAlign = 'center';
    for (const [txt, cx, yb] of counts) {
      const tw = g.measureText(txt).width;
      g.fillStyle = C.panel;
      g.fillRect(cx - tw / 2 - 3, yb - 10 * s, tw + 6, 13 * s);
      g.fillStyle = every ? C.accent : C.text;
      g.fillText(txt, cx, yb);
    }
    g.textAlign = 'left';
    // After the deployment: no count here, the corrected table prices everything.
    if (xd != null && xd < f.x1) {
      const xa = Math.max(xd, f.x0);
      g.save();
      g.globalAlpha = 0.35;
      g.fillStyle = f.hatch.ink;
      g.fillRect(xa + 2, bottom - 10 * s, f.x1 - xa - 2, 10 * s);
      g.restore();
    }
    // Name the two groups: the August one beside its bars when there's room to their left, else in the band above; the
    // corrected one in the band, a line lower if the two would touch.
    g.font = `600 ${(15 * s).toFixed(2)}px "Fira Sans Condensed"`;
    const taken: [number, number, number, number][] = [];
    const put = (txt: string, x: number, y: number, col: string) => {
      const tw = g.measureText(txt).width;
      g.fillStyle = C.panel;
      g.fillRect(x - 3, y - 13 * s, tw + 6, 17 * s);
      g.fillStyle = col;
      g.fillText(txt, x, y);
      taken.push([x - 3, y - 13 * s, x + tw + 3, y + 4 * s]);
    };
    const line1 = top + 16 * s, line2 = top + 36 * s;
    const frTxt = `${fmtNum(corr.count)} accounts priced on the August table`;
    const cnTxt = `From ${short(D.deployed)}, the corrected table`;
    const frW = g.measureText(frTxt).width, cnW = g.measureText(cnTxt).width;
    if (xe != null && xe >= f.x0 && xe <= f.x1 - 40) {
      const tallest = Math.max(0, ...corr.days.map((d0) => d0.count));
      if (xe - frW - 10 > f.x0) put(frTxt, xe - frW - 10, bottom - ((bottom - barTop) * tallest * 0.75) / max - 10 * s, C.accent);
      else put(frTxt, Math.min(Math.max(f.x0 + 6, xe + 2), f.x1 - frW - 4), line1, C.accent);
    }
    if (xd != null && xd >= f.x0 && xd <= f.x1 - 40) {
      const x = Math.min(xd + 4, f.x1 - cnW - 4);
      const hit = (y: number) => taken.some((b) => x - 3 < b[2] && x + cnW + 3 > b[0] && y - 13 * s < b[3] && y + 4 * s > b[1]);
      put(cnTxt, x, hit(line1) ? line2 : line1, C.text2);
    }
    if (eff != null) this.storyPos.set('claims', { x: f.x(eff + 4 * DAY), y: bottom - 20 * s });
  }

  private renderLabels(): void {
    const s = S();
    const groups = new Set<string>();
    const band = this.o.band;
    if (band) {
      band.label.classList.add('rh-lane', 'rh-band-lab');
      band.label.setAttribute('style', `top:${Math.round(this.bandTop + 2 * s)}px;height:${Math.round(band.height * s - 4 * s)}px`);
    }
    const lanes = this.lanes.flatMap((lg) => {
      const l = lg.lane;
      const out: HTMLElement[] = [];
      if (!groups.has(l.group)) {
        groups.add(l.group);
        // A group that folds: its name carries the fold button while it's open.
        const key = LANES.find((x) => x.group === l.group && (x.expand || x.summary));
        const fk = key?.expand ?? key?.summary ?? null;
        const fold = fk && this.open.has(fk) ? h('button', { type: 'button', class: 'rh-fold', 'data-fold': fk, title: `Fold the ${FOLDS[fk]?.toLowerCase() ?? 'group'} into one lane` }, 'Fold') : null;
        fold?.addEventListener('click', () => this.o.onFold(fk!, false));
        if (this.focusT < 0.5 || (fold && this.focusSet.size > 1)) out.push(h('div', { class: 'rh-group eyebrow', style: `top:${Math.round(lg.top - 16 * s)}px` }, l.group, fold));
      }
      const small = lg.h < 20 * s;
      const roomy = lg.h >= 31 * s;
      const sel = !!this.selRule && this.bars.some((b) => b.lane === l.id && this.ruleIn(b));
      const summary = l.summary ?? null;
      const title = summary ? `Open the ${FOLDS[summary]?.toLowerCase() ?? 'group'}, one lane each`
        : this.focusLane === l.id ? 'Share the room out again' : `Give ${l.label} most of the room`;
      const on = this.focusLane === l.id && this.focusSet.size === 1;
      const b = h('button', { type: 'button', class: `rh-lane${small ? ' small' : ''}${on ? ' on' : ''}${sel ? ' sel' : ''}${summary ? ' sum' : ''}`, 'data-lane': l.id,
        title, style: `top:${Math.round(lg.top + 2 * s)}px;height:${Math.max(12, Math.round(lg.h - 3 * s))}px` },
        h('span', { class: `nm${l.rules ? ' sec' : ''}` }, summary ? h('i', { class: 'chev', 'aria-hidden': 'true' }, '+') : null, l.label),
        l.sub && roomy ? h('span', { class: 'sb' }, l.sub) : null);
      b.addEventListener('click', () => (summary ? this.o.onFold(summary, true) : this.o.onLane(l.id)));
      out.push(b);
      return out;
    });
    this.labels.replaceChildren(...(band ? [band.label] : []), ...lanes);
  }

  // Hands ----------------------------------------------------------------------------------------------------------------

  private hitAt(e: MouseEvent): Hit | null {
    const r = this.axis.el.getBoundingClientRect();
    const x = e.clientX - r.left, y = e.clientY - r.top;
    for (let i = this.hits.length - 1; i >= 0; i--) {
      const hh = this.hits[i]!;
      if (x >= hh.x - 2 && x <= hh.x + hh.w + 2 && y >= hh.y - 1 && y <= hh.y + hh.h + 1) return hh;
    }
    return null;
  }

  private setHover(b: Bar | null): void {
    if (b?.id === this.hovered?.id) return;
    this.hovered = b;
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
    const hit = this.hitAt(e);
    this.setHover(hit?.bar ?? null);
    if (!hit) { tip.hide(80); return; }
    this.axis.el.style.cursor = 'pointer';
    tip.show(hit.bar ? barTip(hit.bar) : storyTip(hit, this.o.weights, this.o.story, this.o.correction), { x: e.clientX, y: e.clientY });
  }

  private click(e: MouseEvent): void {
    const d = this.down;
    this.down = null;
    if (d && Math.hypot(e.clientX - d.x, e.clientY - d.y) > 4) return;
    const bh = this.bandHit(e);
    if (bh) { tip.hide(); this.o.band!.click(bh); return; }
    const hit = this.hitAt(e);
    if (!hit) return;
    tip.hide();
    if (hit.bar) this.o.onSelect(hit.bar); else if (hit.story) this.o.onStory(hit.story);
  }
}

function barTip(b: Bar): HTMLElement {
  const c = b.clocks;
  const rows: string[] = [];
  if (b.from != null) rows.push(`Applies ${fmtDate(b.from)}${b.to != null ? ` to ${fmtDate(b.to - DAY)}` : ' onward'}`);
  if (c?.published_on) rows.push(`Published ${fmtDate(c.published_on)}`);
  if (c?.recorded_at) rows.push(`Recorded ${fmtDate(c.recorded_at)}${c.superseded_at ? `, superseded ${fmtDate(c.superseded_at)}` : ''}`);
  const dep = deployedOn(c);
  if (dep) rows.push(`Deployed here ${fmtDate(dep)}`);
  if (b.kind === 'proposal' && b.change) rows.push(`${b.change.kind === 'expected' ? 'Expected' : 'Proposed'}, from the change watch`);
  if (b.kind === 'group' && b.members) {
    const names = b.members.map((m) => m.title);
    return h('div', null, h('span', { class: 'h' }, b.label), rows.map((r) => h('div', null, r)),
      h('div', null, names.slice(0, 8).join(' · ')), names.length > 8 ? h('div', { class: 'faint' }, `and ${names.length - 8} more; press for the list`) : null);
  }
  return h('div', null, h('span', { class: 'h' }, b.kind === 'rule' ? `${b.rule?.title ?? b.title} · ${b.label}` : `${b.label}`),
    b.kind !== 'rule' && b.title !== b.label ? h('div', null, b.title) : null, rows.map((r) => h('div', null, r)));
}

function storyTip(hit: Hit, W: Weights, D: StoryDates, corr: Correction | null): HTMLElement {
  if (hit.story === 'claims' && hit.day && corr) {
    const day = corr.days.find((x) => x.day === hit.day);
    const list = corr.accounts.filter((a) => a.discharge === hit.day);
    const byH = new Map<string, number>();
    for (const a of list) byH.set(a.hospital, (byH.get(a.hospital) ?? 0) + 1);
    const top = [...byH.entries()].sort((a, b) => b[1] - a[1]).slice(0, 3).map(([k, n]) => `${corr.names[k] ?? k} ${fmtNum(n)}`);
    return h('div', null, h('span', { class: 'h' }, `${fmtDate(hit.day)}, ${fmtNum(day?.count ?? list.length)} accounts`),
      h('div', null, `Priced on the final rule's table (CMS-1849-FR); repricing on the correction moves ${signedUsd(day?.amount ?? 0)}.`),
      top.length ? h('div', null, top.join(' · ')) : null,
      h('div', { class: 'faint' }, corr.live ? 'From the app server · Simulated' : 'Snapshot of the app server · Simulated'));
  }
  if (hit.story === 'callout') {
    const late = D.effective && D.deployed ? Math.round((ts(D.deployed) - ts(D.effective)) / DAY) : null;
    return h('div', null, h('span', { class: 'h' }, 'The FY2027 weight correction'),
      h('div', null, `Effective ${D.effective ? fmtDate(D.effective) : '1 Oct 2026'}, deployed here ${D.deployed ? fmtDate(D.deployed) : 'later'}${late != null ? `, ${late} days late` : ''} (Simulated).`),
      corr?.available ? h('div', null, `${fmtNum(corr.count)} accounts priced on the August table; repricing moves ${signedUsd(corr.amount)}.`) : null,
      h('div', { class: 'faint' }, 'Press for the story'));
  }
  const text: Record<string, string> = {
    final: `CMS published the FY2027 final rule with Table 5, the relative weights of ${W.counts.drgs} MS-DRGs.`,
    correction: `CMS corrected ${W.counts.changed} of the ${W.counts.drgs} weights before they took effect.`,
    effective: `Both tables are valid from ${D.effective ? fmtDate(D.effective) : 'the first day of FY2027'}; the correction is the one that applies.`,
    deployed: `Here the corrected table reached the pricer on ${D.deployed ? fmtDate(D.deployed) : 'a later day'} (Simulated), so accounts priced before it used the August table.`,
  };
  return h('div', null, h('span', { class: 'h' }, hit.story ?? ''), h('div', null, text[hit.story ?? ''] ?? ''));
}
