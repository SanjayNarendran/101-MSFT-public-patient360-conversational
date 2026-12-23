// The strip: the stay on one time axis, lanes stacked like an ICU chart. The kit's TimeAxis is the engine (zoom, pan,
// brush, playhead, detents, keys); every lane draws through one layer, the label column on the left is DOM so its
// monitor numbers stay crisp, and pointing or clicking finds the mark under the pointer from the last frame's hits.
// The playhead is the replay: marks before it are drawn in full, what comes after is a ghost, and knowledge (codes,
// signals, signed notes) appears only when the playhead reaches the moment it became known.

import { clamp, ease, h, rem, s as svgEl, tip, TimeAxis, toMs, tween, type AxisFrame, type AxisView } from '../../kit';
import { GHOST, GROUP_LABEL, type DrawCtx, type Fonts, type Hit, type Lane, type Moment } from './lanes';

export interface StripOptions {
  domain: [number, number];
  lanes: Lane[];
  /** Drawn across every lane before them (the delivery line, calendar days), so the lanes' words sit on top. */
  overlays?: ((c: DrawCtx) => void)[];
  playhead: number;
  onPick(hit: Hit): void;
  onPlayhead?(t: number): void;
  onMoment?(m: Moment): void;
  onView?(v: AxisView): void;
  /** Called once a frame is drawn, with the playhead it was drawn at (the header clock reads it). */
  onFrame?(t: number): void;
  focus(): string | null;
  /** The evidence thread to draw: the lanes it runs through stay bright, the rest is veiled, and hairlines join its
   *  stages (indicators, the notes that state it, the code it makes). */
  threads?(): Thread | null;
}

export interface Thread { key: string; lanes: Set<string>; stages: { kind: string; id: string }[][] }

interface Slot { lane: Lane; top: number; h: number; first: boolean }

export function fonts(): Fonts {
  const r = rem(1) / 15;
  const px = (v: number) => `${(v * r).toFixed(2)}px`;
  return {
    mono: `400 ${px(11)} "Fira Mono"`, small: `400 ${px(12)} "Fira Sans"`, smallM: `500 ${px(12)} "Fira Sans"`,
    body: `400 ${px(13)} "Fira Sans"`, bodyM: `500 ${px(13)} "Fira Sans"`, bodyI: `italic 400 ${px(13)} "Fira Sans"`,
    cond: `600 ${px(14)} "Fira Sans Condensed"`, condL: `600 ${px(20)} "Fira Sans Condensed"`, r,
  };
}

export const LABEL_W = 200;

export class EncStrip {
  readonly el: HTMLElement;
  readonly axis: TimeAxis;
  private labels: HTMLElement;
  private anchors: HTMLElement;
  private canvasHost: HTMLElement;
  private o: StripOptions;
  private slots: Slot[] = [];
  private hits: Hit[] = [];
  private labelEls = new Map<string, { root: HTMLElement; v: HTMLElement; u: HTMLElement; s: HTMLElement }>();
  private geoKey = '';
  private sel: string | null = null;
  private moments: Moment[] = [];
  private lastTp: number;
  private playing = false;
  private raf = 0;
  private playFns: (() => void)[] = [];
  private playEnd = Infinity;
  private playSpeed = 0;
  private hover: Hit | null = null;
  private T0: number;
  private T1: number;
  private offs: (() => void)[] = [];
  private pinLayer: HTMLElement;
  private pins: { t: number; el: HTMLElement; x: number; w: number }[] = [];
  private ringLayer: SVGSVGElement;
  private ringTws = new Set<{ cancel(): void }>();
  private resizeObs: ResizeObserver;
  private veil = { key: '', since: 0 };

  constructor(host: HTMLElement, o: StripOptions) {
    this.o = o;
    [this.T0, this.T1] = o.domain;
    this.lastTp = o.playhead;
    this.labels = h('div', { class: 'enc-labels', 'aria-hidden': 'true' });
    this.anchors = h('div', { class: 'enc-anchors' });
    this.canvasHost = h('div', { class: 'enc-canvas' });
    this.pinLayer = h('div', { class: 'enc-pins', 'aria-hidden': 'true' });
    this.ringLayer = svgEl('svg', { class: 'enc-rings', 'aria-hidden': 'true' }) as SVGSVGElement;
    this.el = h('div', { class: 'enc-strip' }, this.canvasHost, this.labels, this.pinLayer, this.anchors, this.ringLayer);
    host.append(this.el);
    // A ring belongs to where its mark was: when the strip changes size (the side panel opens) it goes
    this.resizeObs = new ResizeObserver(() => this.clearRings());
    this.resizeObs.observe(this.el);
    const r = rem(1) / 15;
    this.axis = new TimeAxis(this.canvasHost, {
      domain: o.domain, now: null, playhead: o.playhead, minimap: true, margin: { left: Math.round(LABEL_W * r), right: Math.round(18 * r) },
      layers: [(f) => this.draw(f)], label: 'The stay, hour by hour',
      onPlayhead: (t) => this.onPlay(t), onView: (v) => o.onView?.(v),
    });
    this.setLanes(o.lanes);
    this.bind();
  }

  // Public ---------------------------------------------------------------------------------------------------------------

  get playhead(): number { return this.axis.playhead ?? this.T1; }
  allMoments(): Moment[] { return this.moments.slice(); }
  get isPlaying(): boolean { return this.playing; }
  get domain(): [number, number] { return [this.T0, this.T1]; }

  setLanes(lanes: Lane[], overlays?: ((c: DrawCtx) => void)[]): void {
    this.o.lanes = lanes;
    if (overlays) this.o.overlays = overlays;
    this.moments = lanes.flatMap((l) => l.moments?.() ?? []).sort((a, b) => a.ts - b.ts);
    this.axis.setDetents(this.moments.map((m) => m.ts));
    this.geoKey = '';
    this.labels.replaceChildren();
    this.labelEls.clear();
    this.axis.redraw();
  }

  /** Labels in the row above the lanes (the chart clips the canvas there), held at their time. */
  setPins(pins: { t: number; text: string }[]): void {
    this.pinLayer.replaceChildren();
    this.pins = pins.map((p) => ({ t: p.t, x: NaN, w: 0, el: this.pinLayer.appendChild(h('div', { class: 'enc-pin' }, p.text)) }));
    this.axis.redraw();
  }

  setDomain(d: [number, number], playhead: number): void {
    [this.T0, this.T1] = d;
    this.axis.setDomain(d);
    this.lastTp = playhead;
    void this.axis.setPlayhead(playhead, { emit: false });
    this.refreshReadouts(playhead);
  }

  select(id: string | null): void { this.sel = id; this.axis.redraw(); }

  /** Move the playhead; animate glides there over 0.9 s. */
  seek(t: number, animate = false): Promise<void> {
    this.lastTp = Math.min(this.lastTp, t);
    return this.axis.setPlayhead(clamp(t, this.T0, this.T1), { animate });
  }

  /** Play from the playhead (from the start when it sits at the end) at `speed` ms of the stay per second, until `until`. */
  play(speed: number, until = this.T1): Promise<void> {
    this.pause();
    if (this.playhead >= until - 1000 || this.playhead >= this.T1 - 1000) { this.lastTp = this.T0; void this.axis.setPlayhead(this.T0, { emit: true }); }
    this.playing = true;
    this.playSpeed = speed;
    this.playEnd = Math.min(until, this.T1);
    let last = performance.now();
    const step = (now: number) => {
      if (!this.playing) return;
      const dt = Math.min(64, now - last);
      last = now;
      const t = Math.min(this.playEnd, this.playhead + (dt / 1000) * this.playSpeed);
      void this.axis.setPlayhead(t);
      this.follow(t);
      if (t >= this.playEnd) { this.finish(); return; }
      this.raf = requestAnimationFrame(step);
    };
    this.raf = requestAnimationFrame(step);
    this.el.classList.add('playing');
    return new Promise((res) => this.playFns.push(res));
  }

  setSpeed(speed: number): void { this.playSpeed = speed; }

  /** The height the lanes need at their minimum, with the playhead row and the axis (CSS pixels). */
  minHeight(): number {
    const r = rem(1) / 15, lanes = this.o.lanes;
    let gaps = 0;
    lanes.forEach((l, i) => { if (i) gaps += l.group !== lanes[i - 1]!.group ? 9 * r : 3 * r; });
    return Math.ceil(lanes.reduce((a, l) => a + l.min * r, 0) + gaps + 24 + 22 + 18 + 12);
  }

  pause(): void {
    if (!this.playing) return;
    this.playing = false;
    cancelAnimationFrame(this.raf);
    this.el.classList.remove('playing');
    this.playFns.splice(0).forEach((f) => f());
  }

  zoomRange(a: number, b: number, ms = 600): Promise<void> { return this.axis.zoomRange(a, b, ms); }
  resetZoom(ms = 600): Promise<void> { return this.axis.reset(ms); }

  /** A transparent element over a mark, for the demo pointer and its ring; clicking it picks the mark. */
  anchor(kind: string, id: string): HTMLElement | null {
    const hit = this.findHit(kind, id);
    if (!hit) return null;
    const key = `${kind}:${id}`;
    let a = this.anchors.querySelector<HTMLElement>(`[data-key="${CSS.escape(key)}"]`);
    if (!a) {
      a = h('div', { class: 'enc-anchor', 'data-key': key });
      a.addEventListener('click', () => { const hh = this.findHit(kind, id); if (hh) this.o.onPick(hh); });
      this.anchors.append(a);
    }
    a.style.cssText = `left:${hit.x0}px;top:${hit.y0}px;width:${Math.max(6, hit.x1 - hit.x0)}px;height:${Math.max(6, hit.y1 - hit.y0)}px`;
    return a;
  }

  /** A ring goes out once around a mark, inside the strip (which clips it), so it never lands on the side panel. */
  ring(kind: string, id: string, color: 'accent' | 'blue' | 'text' = 'accent'): void {
    const hit = this.findHit(kind, id);
    if (!hit) return;
    const er = this.el.getBoundingClientRect(), cr = this.canvasHost.getBoundingClientRect();
    const ox = cr.left - er.left, oy = cr.top - er.top;
    const w = hit.x1 - hit.x0, hh = hit.y1 - hit.y0;
    let el: SVGElement;
    let update: (t: number) => void;
    if (w < 30 && hh < 30) {
      const cx = ox + (hit.x0 + hit.x1) / 2, cy = oy + (hit.y0 + hit.y1) / 2, r0 = Math.max(w, hh) / 2;
      const c = svgEl('circle', { cx, cy, fill: 'none' });
      update = (t) => { c.setAttribute('r', String(r0 + 4 + 26 * t)); c.setAttribute('stroke-opacity', String(0.95 * (1 - t))); };
      el = c;
    } else {
      const rect = svgEl('rect', { rx: 4, fill: 'none' });
      update = (t) => {
        const g = 3 + 10 * t;
        rect.setAttribute('x', String(ox + hit.x0 - g)); rect.setAttribute('y', String(oy + hit.y0 - g));
        rect.setAttribute('width', String(w + 2 * g)); rect.setAttribute('height', String(hh + 2 * g));
        rect.setAttribute('stroke-opacity', String(0.95 * (1 - t)));
      };
      el = rect;
    }
    el.setAttribute('style', `stroke: var(--${color === 'blue' ? 'blue' : color === 'text' ? 'text' : 'accent'}); stroke-width: 2`);
    update(0);
    this.ringLayer.append(el);
    const tw = tween(1000, update, ease.out);
    this.ringTws.add(tw);
    void tw.done.then(() => { el.remove(); this.ringTws.delete(tw); });
  }

  clearRings(): void {
    for (const t of this.ringTws) t.cancel();
    this.ringTws.clear();
    this.ringLayer.replaceChildren();
  }

  /** Redraw (the evidence thread follows the focus). */
  redraw(): void { this.axis.redraw(); }

  laneRect(id: string): DOMRect | null {
    const s = this.slots.find((x) => x.lane.id === id);
    if (!s) return null;
    const r = this.canvasHost.getBoundingClientRect();
    return new DOMRect(r.left, r.top + s.top, r.width, s.h);
  }

  destroy(): void {
    this.pause();
    this.clearRings();
    this.resizeObs.disconnect();
    this.offs.forEach((f) => f());
    this.axis.destroy();
    this.el.remove();
  }

  // Drawing --------------------------------------------------------------------------------------------------------------

  private layout(f: AxisFrame): void {
    const r = rem(1) / 15;
    const avail = f.y1 - f.y0 - 4;
    const lanes = this.o.lanes;
    const gapG = 9 * r, gapL = 3 * r;
    let gaps = 0;
    lanes.forEach((l, i) => { if (i) gaps += l.group !== lanes[i - 1]!.group ? gapG : gapL; });
    const pref = lanes.map((l) => l.h * r), mins = lanes.map((l) => l.min * r);
    let total = pref.reduce((a, b) => a + b, 0) + gaps;
    const hs = pref.slice();
    if (total < avail) {
      const flex = lanes.reduce((a, l) => a + (l.flex ?? 0), 0);
      if (flex > 0) lanes.forEach((l, i) => { hs[i] = pref[i]! + ((avail - total) * (l.flex ?? 0)) / flex; });
    } else if (total > avail) {
      const room = pref.reduce((a, p, i) => a + (p - mins[i]!), 0);
      const cut = Math.min(room, total - avail);
      lanes.forEach((_, i) => { hs[i] = pref[i]! - (room ? ((pref[i]! - mins[i]!) / room) * cut : 0); });
      total = hs.reduce((a, b) => a + b, 0) + gaps;
      if (total > avail) { const k = (avail - gaps) / (total - gaps); hs.forEach((v, i) => { hs[i] = v * k; }); }
    }
    let y = f.y0 + 2;
    this.slots = lanes.map((l, i) => {
      const first = !i || l.group !== lanes[i - 1]!.group;
      if (i) y += first ? gapG : gapL;
      const s = { lane: l, top: y, h: hs[i]!, first };
      y += hs[i]!;
      return s;
    });
    const key = `${f.w}x${f.h}:${this.slots.map((s) => `${s.lane.id}@${s.top.toFixed(1)}+${s.h.toFixed(1)}`).join('|')}`;
    if (key !== this.geoKey) { this.geoKey = key; this.placeLabels(f); }
  }

  private placeLabels(f: AxisFrame): void {
    const r = rem(1) / 15;
    this.labels.style.width = `${f.x0 - 10 * r}px`;
    for (const s of this.slots) {
      let el = this.labelEls.get(s.lane.id);
      if (!el) {
        const v = h('span', { class: 'v' }), u = h('span', { class: 'u' }), sub = h('span', { class: 's' });
        const root = h('div', { class: `lab g-${s.lane.group}` },
          s.first ? h('span', { class: 'grp' }, GROUP_LABEL[s.lane.group]) : null,
          h('span', { class: 'n' }, s.lane.label), h('span', { class: 'rd' }, v, u), sub);
        this.labels.append(root);
        el = { root, v, u, s: sub };
        this.labelEls.set(s.lane.id, el);
      }
      el.root.style.top = `${s.top}px`;
      el.root.style.height = `${s.h}px`;
      el.root.classList.toggle('first', s.first);
      el.root.classList.toggle('tall', s.h >= 34 * r);
      el.root.classList.toggle('short', s.h < 22 * r);
    }
    this.refreshReadouts(this.playhead);
  }

  private refreshReadouts(tp: number): void {
    for (const s of this.slots) {
      const el = this.labelEls.get(s.lane.id);
      if (!el || !s.lane.readout) continue;
      const r = s.lane.readout(tp);
      const val = r?.value ?? '';
      if (el.v.textContent !== val) el.v.textContent = val;
      if (el.u.textContent !== (r?.unit ?? '')) el.u.textContent = r?.unit ?? '';
      if (el.s.textContent !== (r?.sub ?? '')) el.s.textContent = r?.sub ?? '';
      el.v.className = `v${r?.tone && r.tone !== 'ink' ? ` t-${r.tone}` : ''}`;
    }
  }

  private draw(f: AxisFrame): void {
    this.layout(f);
    const F = fonts();
    const tp = f.playhead ?? this.T1;
    const revealing = tp < this.T1 - 60e3;
    const g = f.g;
    this.hits = [];
    const hit = (hh: Hit) => { this.hits.push(hh); };
    const base = {
      g, C: f.colors, H: f.hatch, F, x: f.x, t: f.t, x0: f.x0, x1: f.x1, tp, revealing, T0: this.T0, T1: this.T1, t0: f.t0, t1: f.t1,
      r: F.r, hit, known: (ts: number) => !revealing || ts <= tp, sel: this.sel,
    };
    // Group rules
    g.strokeStyle = f.colors.border;
    for (const s of this.slots) {
      if (!s.first || s === this.slots[0]) continue;
      const y = Math.round(s.top - 5 * F.r) + 0.5;
      g.beginPath(); g.moveTo(f.x0, y); g.lineTo(f.x1, y); g.stroke();
    }
    const all: DrawCtx = { ...base, top: f.y0, h: f.y1 - f.y0, split: (fn) => fn() };
    for (const ov of this.o.overlays ?? []) { g.save(); try { ov(all); } catch (err) { console.error(err); } g.restore(); }
    for (const s of this.slots) {
      const c: DrawCtx = {
        ...base, top: s.top, h: s.h,
        split: (fn) => {
          const xp = revealing ? clamp(f.x(tp), f.x0 - 1, f.x1 + 1) : f.x1 + 2;
          if (xp > f.x0) { g.save(); g.beginPath(); g.rect(f.x0 - 1, s.top - 3, xp - f.x0 + 1, s.h + 6); g.clip(); fn(); g.restore(); }
          if (revealing && xp < f.x1) { g.save(); g.globalAlpha = GHOST; g.beginPath(); g.rect(xp, s.top - 3, f.x1 - xp + 2, s.h + 6); g.clip(); fn(); g.restore(); }
        },
      };
      g.save();
      try { s.lane.draw(c); } catch (err) { console.error(err); }
      g.restore();
    }
    this.drawThread(f);
    // Pins keep clear of the playhead's date pill (about 160 px wide, centred on the playhead)
    const xp = f.playhead != null ? f.x(f.playhead) : -1e9, half = 82 * F.r;
    for (const p of this.pins) {
      const x = Math.round(f.x(p.t));
      if (!p.w) p.w = p.el.offsetWidth;
      const w = p.w || 120;
      const clear = (a: number) => a + w < xp - half || a > xp + half;
      const right = Math.min(x, f.x1 - w), left = x - w;
      const at = clear(right) ? right : clear(left) ? left : NaN;
      const vis = x >= f.x0 && x <= f.x1 && (!revealing || p.t <= tp) && Number.isFinite(at);
      const nx = vis ? at : -1;
      if (nx === p.x) continue;
      p.x = nx;
      p.el.style.display = vis ? '' : 'none';
      if (vis) p.el.style.transform = `translateX(${at}px)`;
    }
    // Keep demo anchors on their marks while the view glides
    for (const a of this.anchors.children) {
      const [kind, ...rest] = (a as HTMLElement).dataset.key!.split(':');
      const hh = this.findHit(kind!, rest.join(':'));
      if (hh) (a as HTMLElement).style.cssText = `left:${hh.x0}px;top:${hh.y0}px;width:${Math.max(6, hh.x1 - hh.x0)}px;height:${Math.max(6, hh.y1 - hh.y0)}px`;
    }
    this.o.onFrame?.(tp);
  }

  /** The focused finding's evidence thread: unrelated lanes veiled to about a quarter, then hairlines from each
   *  indicator to the note that states it, and from the notes to the code they make. */
  private drawThread(f: AxisFrame): void {
    const th = this.o.threads?.() ?? null;
    const g = f.g, C = f.colors, r = rem(1) / 15;
    if (!th || !th.stages.length) {
      if (this.veil.key) { this.veil.key = ''; for (const el of this.labelEls.values()) el.root.classList.remove('veil'); }
      return;
    }
    if (th.key !== this.veil.key) {
      this.veil = { key: th.key, since: performance.now() };
      for (const [id, el] of this.labelEls) el.root.classList.toggle('veil', !th.lanes.has(id));
    }
    const k = Math.min(1, (performance.now() - this.veil.since) / 320);
    if (k < 1) requestAnimationFrame(() => this.axis.redraw());
    g.save();
    g.fillStyle = C.bg;
    g.globalAlpha = 0.74 * k;
    for (const sl of this.slots) if (!th.lanes.has(sl.lane.id)) g.fillRect(f.x0 - 2, sl.top - 3, f.x1 - f.x0 + 4, sl.h + 6);
    g.restore();
    // The stages' marks as drawn this frame (a mark not yet known to the replay has no hit, so no line)
    const at = th.stages.map((st) => st.map((x) => this.findHit(x.kind, x.id)).filter((x): x is Hit => !!x));
    g.save();
    g.globalAlpha = 0.8 * k;
    g.strokeStyle = C.blue; g.fillStyle = C.blue; g.lineWidth = 1.1 * r;
    const mid = (hh: Hit) => [(hh.x0 + hh.x1) / 2, (hh.y0 + hh.y1) / 2] as const;
    const curve = (x0: number, y0: number, x1: number, y1: number) => {
      const dy = (y1 - y0) * 0.5;
      g.beginPath(); g.moveTo(x0, y0); g.bezierCurveTo(x0, y0 + dy, x1, y1 - dy, x1, y1); g.stroke();
      for (const [x, y] of [[x0, y0], [x1, y1]] as const) { g.beginPath(); g.arc(x, y, 2.4 * r, 0, Math.PI * 2); g.fill(); }
    };
    for (let i = 0; i + 1 < at.length; i++) {
      const from = at[i]!, to = at[i + 1]!;
      if (!from.length || !to.length) continue;
      const last = i + 1 === at.length - 1;
      // Every note to the code; into the notes, one line each, from the earliest mark before it (the reading that
      // the note goes on to state), readings before the signals built on them
      const pairs: [Hit, Hit][] = [];
      if (last) for (const a of from) pairs.push([a, to[0]!]);
      else {
        const marks = [...from].sort((p, q) => Number(p.kind === 'signal') - Number(q.kind === 'signal') || mid(p)[0] - mid(q)[0]);
        for (const b of to) {
          const a = marks.find((m) => mid(m)[0] <= mid(b)[0] + 2);
          if (a) pairs.push([a, b]);
        }
      }
      for (const [a, b] of pairs) {
        const [ax] = mid(a), [bx] = mid(b);
        const down = b.y0 >= a.y1;
        // Into a code bar at its start; into a card at its top edge; out of a card at its bottom edge
        const tx = b.kind === 'code' ? b.x0 + 6 : clamp(ax, b.x0 + 6, b.x1 - 6);
        const sx = a.kind === 'note' || a.kind === 'transcript' ? clamp(bx, a.x0 + 6, a.x1 - 6) : ax;
        curve(clamp(sx, f.x0, f.x1), down ? a.y1 : a.y0, clamp(tx, f.x0, f.x1), down ? b.y0 : b.y1);
      }
    }
    g.restore();
  }

  private findHit(kind: string, id: string): Hit | null {
    for (let i = this.hits.length - 1; i >= 0; i--) { const hh = this.hits[i]!; if (hh.kind === kind && hh.id === id) return hh; }
    return null;
  }

  private hitAt(x: number, y: number): Hit | null {
    let best: Hit | null = null;
    for (let i = this.hits.length - 1; i >= 0; i--) {
      const hh = this.hits[i]!;
      if (x >= hh.x0 && x <= hh.x1 && y >= hh.y0 && y <= hh.y1) {
        if (hh.click) return hh;
        best ??= hh;
      }
    }
    return best;
  }

  // Playhead and moments -----------------------------------------------------------------------------------------------

  private onPlay(t: number): void {
    this.refreshReadouts(t);
    if (this.playing && t > this.lastTp) {
      for (const m of this.moments) {
        if (m.ts > this.lastTp && m.ts <= t) {
          this.o.onMoment?.(m);
          requestAnimationFrame(() => requestAnimationFrame(() => this.ring(m.kind === 'turn' ? 'transcript' : m.kind, m.id, m.ring ?? 'accent')));
        }
      }
    }
    this.lastTp = t;
    this.o.onPlayhead?.(t);
  }

  private follow(t: number): void {
    if (!this.axis.zoomed) return;
    const v = this.axis.view;
    const span = v.t1 - v.t0;
    if (t > v.t1 - span * 0.12 || t < v.t0) void this.axis.panTo((t - span * 0.3 - this.T0) / (this.T1 - this.T0), 0);
  }

  private finish(): void {
    this.playing = false;
    this.el.classList.remove('playing');
    this.playFns.splice(0).forEach((f) => f());
  }

  // Hands -----------------------------------------------------------------------------------------------------------------

  private bind(): void {
    const cv = this.axis.el;
    const pt = (e: MouseEvent) => { const r = cv.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top] as const; };
    const down = (e: PointerEvent) => {
      if (e.button !== 0) return;
      const [x, y] = pt(e);
      const hh = this.hitAt(x, y);
      if (hh?.click) { e.stopPropagation(); e.preventDefault(); tip.hide(); this.o.onPick(hh); }
    };
    const move = (e: PointerEvent) => {
      const [x, y] = pt(e);
      const hh = this.hitAt(x, y);
      if (hh !== this.hover) {
        this.hover = hh;
        if (hh?.tip) tip.show(hh.tip(), { x: e.clientX, y: e.clientY }); else tip.hide(40);
      } else if (hh) tip.move(e.clientX, e.clientY);
      if (hh?.click) cv.style.cursor = 'pointer';
    };
    const leave = () => { this.hover = null; tip.hide(40); };
    const dbl = (e: MouseEvent) => { const [x, y] = pt(e); if (this.hitAt(x, y)?.click) e.stopPropagation(); };
    this.canvasHost.addEventListener('pointerdown', down, true);
    this.canvasHost.addEventListener('dblclick', dbl, true);
    cv.addEventListener('pointermove', move);
    cv.addEventListener('pointerleave', leave);
    this.offs.push(() => {
      this.canvasHost.removeEventListener('pointerdown', down, true);
      this.canvasHost.removeEventListener('dblclick', dbl, true);
    });
  }
}

export { toMs };
