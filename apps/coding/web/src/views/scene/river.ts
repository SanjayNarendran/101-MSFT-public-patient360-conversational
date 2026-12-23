// The gap river on the stage. Canvas 2D draws the flow as physical matter: fine threads in each band, hatching where
// billing has no support or a query is still open, a braid where the settings come together, gates where the evidence is
// documented and coded, and each leak peeling off at its own gate into a column of figures. DOM carries the words, so they
// stay crisp.
//
// Width is the gap only. The clean encounters run along the spine, a line with no width, and say their number at the end.
// Colour and hatching carry direction: blue threads for money the record supports and the claim leaves out (room), blue
// hatching for what a query could still confirm, orange hatching for billing without support (pressure), grey for gaps
// that change reports and not money. A leak that goes both ways splits into a blue and an orange band with a figure each,
// so the blue figures add up to what coding missed and the orange ones to what was billed without support. What open
// queries would add if answered is a hollow channel outside the trunk: conditional, it never counts in a total or a gate.

import { canvasHatch, canvasHatches, clamp, countUp, ease, fmtNum, fonts, h, lerp, palette, rem, ringOnce, watchSize, type HatchColor, type Palette } from '../../kit';
import { gapOf, partOf, quietIn, shareText, type Dir, type LeakM, type Measure, type RiverModel } from './model';

type Fonts = ReturnType<typeof fonts>;

interface PartL { leak: LeakM; dir: Dir; w: number; yE: number; peelX: number; yCard: number; side: 'above' | 'below' }
interface SubL { setting: string; leak: string; dir: Dir; w: number; y0: number; y1: number }
interface SlotL { id: string; y0: number; y1: number; yc: number; nodeY: number; nodeH: number }
interface SetL { id: string; label: string; y0: number; w: number; yc: number }
interface GateL { id: string; label: string; x: number; y0: number; y1: number; remaining: number }
/** The open queries' conditional value: a hollow channel outside the trunk, from the evidence gate to its leak's card. */
interface ChanL { leak: string; w: number; yE: number; peelX: number; yCard: number }
export interface Layout {
  W: number; H: number; k: number; xS: number; xE: number; xD: number; xC: number; xCard: number; yS: number;
  parts: PartL[]; subs: SubL[]; slots: SlotL[]; settings: SetL[]; gates: GateL[]; asOfW: number;
  chan: ChanL | null;
  /** Where the line naming the leaks with nothing in this measure sits (null when there are none). */
  footY: number | null;
}

/** What the as-of playhead puts on the river: the claims priced on superseded weights, as of the playhead. */
export interface AsOfMark { count: number; dollars: number; phase: string; label: string; active: boolean }

const DIR_RANK: Record<Dir, number> = { up: 0, down: 1, neutral: 2 };
const STAGE_RANK: Record<string, number> = { evidence: 0, documented: 1, coded: 2, reported: 3 };
/** A leak leaves the trunk right after its gate: the curve's control points sit early, then it runs flat to its card. */
const PEEL_C1 = 0.2, PEEL_C2 = 0.5;
export const EASE = ease.app;

function fmtFor(m: Measure, v: number): string {
  return m === 'dollars' ? fmtNum(v, 'usd_compact') : fmtNum(v, 'int');
}

/** A count in short form from 100,000 up: 651K, 1.19M. */
function shortCount(v: number): string {
  if (v >= 1e6) return `${(v / 1e6).toFixed(2).replace(/\.?0+$/, '')}M`;
  return v >= 1e5 ? `${Math.round(v / 1e3)}K` : fmtNum(v, 'int');
}

/** Size a canvas to its layout box at device pixels: unlike the kit's fitCanvas (its bounding box), a transform on the
 * river (the camera's scale while it grows back out of its corner) doesn't change it. */
function fitLayout(c: HTMLCanvasElement): { g: CanvasRenderingContext2D; w: number; h: number; dpr: number } {
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  const w = Math.max(1, c.clientWidth), h = Math.max(1, c.clientHeight);
  if (c.width !== Math.round(w * dpr) || c.height !== Math.round(h * dpr)) {
    c.width = Math.round(w * dpr);
    c.height = Math.round(h * dpr);
  }
  const g = c.getContext('2d')!;
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  return { g, w, h, dpr };
}

/** The leak whose conditional value (if_answered) the river draws in dollars. */
function chanLeak(model: RiverModel, m: Measure): LeakM | undefined {
  return m === 'dollars' ? model.leaks.find((l) => l.ifAnswered && l.ifAnswered.amount > 0) : undefined;
}

/** Lay the river out for one measure in a W x H box. open: how far each leak is opened (0 to 1). */
export function layout(model: RiverModel, m: Measure, W: number, Hfull: number, open: Map<string, number>, asOf: AsOfMark | null, foot = 0): Layout {
  const s = rem(1) / 15;
  // The caption sits in a band at the foot; the river lays out above it.
  const H = Math.max(120 * s, Hfull - foot);
  const padY = 18 * s, labelW = 184 * s, cardW = 292 * s, spineGap = 12 * s, minSlot = 54 * s, slotPad = 7 * s, minSet = 54 * s, topY = 46 * s;
  const chanGap = 12 * s;
  const xS = labelW;
  const xCard = W - cardW;
  const span = xCard - xS;
  const xE = xS + span * 0.3, xD = xS + span * 0.465, xC = xS + span * 0.63;
  const peelAt: Record<string, number> = { evidence: xE + 2 * s, documented: xD + 2 * s, coded: xC + 2 * s, reported: xC + 2 * s };

  const above = model.leaks.filter((l) => l.side === 'above').sort((a, b) => STAGE_RANK[a.from]! - STAGE_RANK[b.from]!);
  const below = model.leaks.filter((l) => l.side === 'below').sort((a, b) => STAGE_RANK[b.from]! - STAGE_RANK[a.from]! || model.leaks.indexOf(a) - model.leaks.indexOf(b));
  const quiet = model.leaks.filter((l) => quietIn(l, m));
  const footH = quiet.length ? 30 * s : 0;
  const G = gapOf(model, m) || 1;
  const cl = chanLeak(model, m);
  const cv = cl?.ifAnswered?.amount ?? 0;
  const extra = (id: string) => (open.get(id) ?? 0) * 10 * s;
  // A quiet leak keeps a slot of no height (its card hides and the footer names it), so a measure switch can shrink it.
  const slotW = (l: LeakM, k: number) => Math.max(l.total[m], l === cl ? cv : 0) * k;
  const slotH = (l: LeakM, k: number) => (quietIn(l, m) ? 0 : Math.max(minSlot, slotW(l, k) + 2 * slotPad) + extra(l.id) * 2);

  // Scale: the trunk takes at most 46% of the height, the column of figures and the settings must fit.
  const cleanSlot = minSlot * (asOf?.active ? 1.3 : 1.15);
  const colH = (k: number) => [...above, ...below].reduce((a, l) => a + slotH(l, k), 0) + cleanSlot + padY + topY + footH;
  const setH = (k: number) => model.settings.reduce((a, st) => a + Math.max(minSet, st.atRisk[m] * k + 10 * s), 0) + 2 * padY;
  let k = (H * 0.46) / G;
  for (let i = 0; i < 80 && (colH(k) > H || setH(k) > H); i++) k *= 0.96;
  const asOfW = asOf && asOf.active && asOf.count > 0 ? Math.max(1.5, (m === 'count' ? asOf.count : m === 'dollars' ? Math.abs(asOf.dollars) : 0) * k) : 0;

  // The column of figures, top to bottom: leaks above the river, the clean flow, leaks below, then the quiet ones' line.
  const slots: SlotL[] = [];
  const total = colH(k) - padY - topY;
  let y = Math.max(topY, topY + (H - topY - padY - total) / 2);
  const slotFor = (id: string, w: number, hgt: number) => {
    slots.push({ id, y0: y, y1: y + hgt, yc: y + hgt / 2, nodeY: y + hgt / 2 - w / 2, nodeH: w });
    y += hgt;
  };
  for (const l of above) slotFor(l.id, l.total[m] * k, slotH(l, k));
  slotFor('reported', Math.max(asOfW, 0), cleanSlot);
  for (const l of below) slotFor(l.id, l.total[m] * k, slotH(l, k));
  const footY = quiet.length ? y + 4 * s : null;
  const yS = slots.find((x) => x.id === 'reported')!.yc;

  // The trunk at the evidence gate: leaks above stacked up from the spine, leaks below down from it.
  const parts: PartL[] = [];
  const order = (l: LeakM) => [...l.parts].sort((a, b) => DIR_RANK[a.dir] - DIR_RANK[b.dir]);
  let yUp = yS - spineGap / 2 - asOfW / 2;
  for (const l of [...above].reverse()) {
    yUp -= extra(l.id);
    const ps = order(l);
    const wl = ps.reduce((a, p) => a + p.v[m] * k, 0);
    let yy = yUp - wl;
    const slot = slots.find((x) => x.id === l.id)!;
    let yc = slot.nodeY;
    for (const p of ps) {
      const w = p.v[m] * k;
      parts.push({ leak: l, dir: p.dir, w, yE: yy, peelX: peelAt[l.from]!, yCard: yc, side: 'above' });
      yy += w;
      yc += w;
    }
    yUp -= wl + extra(l.id);
  }
  let yDn = yS + spineGap / 2 + asOfW / 2;
  for (const l of below) {
    yDn += extra(l.id);
    const slot = slots.find((x) => x.id === l.id)!;
    let yc = slot.nodeY;
    for (const p of order(l)) {
      const w = p.v[m] * k;
      parts.push({ leak: l, dir: p.dir, w, yE: yDn, peelX: peelAt[l.from]!, yCard: yc, side: 'below' });
      yDn += w;
      yc += w;
    }
    yDn += extra(l.id);
  }
  const trunkTop = Math.min(...parts.map((p) => p.yE), yS - spineGap / 2);
  const trunkBot = Math.max(...parts.map((p) => p.yE + p.w), yS + spineGap / 2);

  // The conditional channel: outside the trunk, 12 px clear of it on its leak's side, landing on its leak's card.
  let chan: ChanL | null = null;
  if (cl && cv > 0) {
    const w = cv * k;
    const slot = slots.find((x) => x.id === cl.id)!;
    const yE = cl.side === 'above' ? trunkTop - chanGap - w : trunkBot + chanGap;
    chan = { leak: cl.id, w, yE, peelX: peelAt[cl.from]!, yCard: slot.yc - w / 2 };
  }

  // The settings on the left, centred on the spine, each a spring of its own gap.
  const sets: SetL[] = [];
  const sh = setH(k) - 2 * padY;
  let ys = clamp(yS - sh / 2, topY, Math.max(topY, H - padY - sh));
  for (const st of model.settings) {
    const w = st.atRisk[m] * k;
    const slot = Math.max(minSet, w + 10 * s);
    sets.push({ id: st.id, label: st.label, y0: ys + slot / 2 - w / 2, w, yc: ys + slot / 2 });
    ys += slot;
  }

  // The braid: each setting's share of each part, setting-major at the springs, part-major at the evidence gate.
  const subs: SubL[] = [];
  const atE = new Map(parts.map((p) => [`${p.leak.id}:${p.dir}`, p.yE]));
  const trunkOrder = [...parts].sort((a, b) => a.yE - b.yE);
  for (const st of sets) {
    let y0 = st.y0;
    for (const p of trunkOrder) {
      const part = p.leak.parts.find((x) => x.dir === p.dir);
      const w = (part?.bySetting[m][st.id] ?? 0) * k;
      if (w <= 0) continue;
      const key = `${p.leak.id}:${p.dir}`;
      const y1 = atE.get(key)!;
      atE.set(key, y1 + w);
      subs.push({ setting: st.id, leak: p.leak.id, dir: p.dir, w, y0, y1 });
      y0 += w;
    }
  }

  // Gates: what is still at stake as the evidence becomes documentation, then codes.
  const gone = (stages: string[]) => model.leaks.filter((l) => stages.includes(l.from)).reduce((a, l) => a + l.total[m], 0);
  const extent = (x: number) => {
    const live = parts.filter((p) => p.peelX > x && p.w > 0.05);
    return [Math.min(...live.map((p) => p.yE), yS - spineGap / 2), Math.max(...live.map((p) => p.yE + p.w), yS + spineGap / 2)] as const;
  };
  const gE = [trunkTop, trunkBot] as const, gD = extent(xD), gC = extent(xC);
  const gates: GateL[] = [
    { id: 'evidence', label: 'Evidence', x: xE, y0: gE[0], y1: gE[1], remaining: G },
    { id: 'documented', label: 'Documented', x: xD, y0: Math.min(gD[0], yS - spineGap), y1: gD[1], remaining: G - gone(['evidence']) },
    { id: 'coded', label: 'Coded', x: xC, y0: Math.min(gC[0], yS - spineGap), y1: gC[1], remaining: G - gone(['evidence', 'documented']) },
  ];
  return { W, H: Hfull, k, xS, xE, xD, xC, xCard, yS, parts, subs, slots, settings: sets, gates, asOfW, chan, footY };
}

/** Interpolate two layouts (a measure switch, a leak opening, another hospital's river). */
function mix(a: Layout, b: Layout, t: number): Layout {
  if (t >= 1) return b;
  const pa = new Map(a.parts.map((p) => [`${p.leak.id}:${p.dir}`, p]));
  const sa = new Map(a.subs.map((x) => [`${x.setting}:${x.leak}:${x.dir}`, x]));
  const la = new Map(a.slots.map((x) => [x.id, x]));
  const ta = new Map(a.settings.map((x) => [x.id, x]));
  const L = (x: number | undefined, y: number) => lerp(x ?? y, y, t);
  const chan = b.chan
    ? { ...b.chan, w: L(a.chan?.w ?? 0, b.chan.w), yE: L(a.chan?.yE, b.chan.yE), yCard: L(a.chan?.yCard, b.chan.yCard) }
    : a.chan ? { ...a.chan, w: lerp(a.chan.w, 0, t) } : null;
  return {
    ...b,
    k: L(a.k, b.k), yS: L(a.yS, b.yS), asOfW: L(a.asOfW, b.asOfW), chan, footY: b.footY == null ? null : L(a.footY ?? undefined, b.footY),
    parts: b.parts.map((p) => { const q = pa.get(`${p.leak.id}:${p.dir}`); return { ...p, w: L(q?.w ?? 0, p.w), yE: L(q?.yE, p.yE), yCard: L(q?.yCard, p.yCard) }; }),
    subs: b.subs.map((x) => { const q = sa.get(`${x.setting}:${x.leak}:${x.dir}`); return { ...x, w: L(q?.w ?? 0, x.w), y0: L(q?.y0, x.y0), y1: L(q?.y1, x.y1) }; }),
    slots: b.slots.map((x) => { const q = la.get(x.id); return { ...x, y0: L(q?.y0, x.y0), y1: L(q?.y1, x.y1), yc: L(q?.yc, x.yc), nodeY: L(q?.nodeY, x.nodeY), nodeH: L(q?.nodeH, x.nodeH) }; }),
    settings: b.settings.map((x) => { const q = ta.get(x.id); return { ...x, y0: L(q?.y0, x.y0), w: L(q?.w, x.w), yc: L(q?.yc, x.yc) }; }),
    gates: b.gates.map((g, i) => ({ ...g, y0: L(a.gates[i]?.y0, g.y0), y1: L(a.gates[i]?.y1, g.y1) })),
  };
}

// Drawing ---------------------------------------------------------------------------------------------------------------

function ribbon(g: CanvasRenderingContext2D | Path2D, x0: number, y0: number, x1: number, y1: number, w: number): void {
  const xm = (x0 + x1) / 2;
  g.moveTo(x0, y0);
  g.bezierCurveTo(xm, y0, xm, y1, x1, y1);
  g.lineTo(x1, y1 + w);
  g.bezierCurveTo(xm, y1 + w, xm, y0 + w, x0, y0 + w);
  g.closePath();
}

/** The curve's control x positions from where a band peels to the column of figures. */
function ctl(peelX: number, xCard: number): [number, number] {
  const dx = xCard - peelX;
  return [peelX + PEEL_C1 * dx, peelX + PEEL_C2 * dx];
}

/** The outline of a band: along the trunk from the evidence gate to its own gate, then off to its figure. */
function bandPath(L: Layout, peelX: number, yE: number, yCard: number, w: number): Path2D {
  const path = new Path2D();
  const [c1, c2] = ctl(peelX, L.xCard);
  path.moveTo(L.xE, yE);
  path.lineTo(peelX, yE);
  path.bezierCurveTo(c1, yE, c2, yCard, L.xCard, yCard);
  path.lineTo(L.xCard, yCard + w);
  path.bezierCurveTo(c2, yCard + w, c1, yE + w, peelX, yE + w);
  path.lineTo(L.xE, yE + w);
  path.closePath();
  return path;
}
const bundlePath = (L: Layout, p: PartL): Path2D => bandPath(L, p.peelX, p.yE, p.yCard, p.w);

function linePath(g: CanvasRenderingContext2D | Path2D, L: Layout, peelX: number, yE: number, yCard: number, o: number): void {
  const [c1, c2] = ctl(peelX, L.xCard);
  g.moveTo(L.xE, yE + o);
  g.lineTo(peelX, yE + o);
  g.bezierCurveTo(c1, yE + o, c2, yCard + o, L.xCard, yCard + o);
}
const threadPath = (g: CanvasRenderingContext2D, L: Layout, p: PartL, o: number): void => linePath(g, L, p.peelX, p.yE, p.yCard, o);

/** The point at fraction u along a part's centre line (for chevrons and the demo's pointer). */
function along(L: Layout, p: { peelX: number; yE: number; yCard: number; w: number }, u: number): { x: number; y: number; dy: number } {
  const ox = L.xE, x1 = p.peelX;
  const [c1, c2] = ctl(p.peelX, L.xCard);
  const straight = x1 - ox, curve = L.xCard - x1;
  const d = u * (straight + curve);
  const yc = p.w / 2;
  if (d <= straight) return { x: ox + d, y: p.yE + yc, dy: 0 };
  const t = (d - straight) / curve;
  const mt = 1 - t;
  const bx = mt ** 3 * x1 + 3 * mt * mt * t * c1 + 3 * mt * t * t * c2 + t ** 3 * L.xCard;
  const by = mt ** 3 * p.yE + 3 * mt * mt * t * p.yE + 3 * mt * t * t * p.yCard + t ** 3 * p.yCard;
  const dxdt = 3 * mt * mt * (c1 - x1) + 6 * mt * t * (c2 - c1) + 3 * t * t * (L.xCard - c2);
  const dydt = 6 * mt * t * (p.yCard - p.yE);
  return { x: bx, y: by + yc, dy: dydt / Math.max(1e-3, dxdt) };
}

export interface DrawState {
  open: Map<string, number>;
  selected: string | null;
  /** The leak pointed at (its setting chords light in its colour). */
  hovered?: string | null;
  /** A setting lit from elsewhere (a strip pointed at). */
  litSetting?: string | null;
  /** 0 to 1: how far the flow has run in from the left when the view opens. */
  front: number;
  asOf: AsOfMark | null;
}

const dirCol = (C: Palette, d: Dir) => (d === 'up' ? C.blue : d === 'down' ? C.accent : C.text2);

export function drawRiver(g: CanvasRenderingContext2D, L: Layout, m: Measure, C: Palette, H: Record<HatchColor, CanvasPattern>, F: Fonts, st: DrawState, sparse?: CanvasPattern): void {
  const s = F.scale;
  const anyOpen = Math.max(0, ...st.open.values(), st.selected ? 1 : 0);
  const lit = (id: string) => Math.max(st.open.get(id) ?? 0, st.selected === id ? 1 : 0);
  const alphaFor = (id: string) => 1 - 0.66 * anyOpen * (1 - lit(id));
  const chord = st.hovered ?? st.selected ?? null;

  g.save();
  if (st.front < 1) {
    const xf = lerp(-20, L.W + 40, st.front);
    g.beginPath();
    g.rect(0, 0, xf, L.H);
    g.clip();
  }

  // The springs: each setting's gap as a short bar at the left.
  for (const set of L.settings) {
    g.fillStyle = st.litSetting === set.id ? C.text : C.text2;
    g.globalAlpha = 0.9;
    g.fillRect(L.xS - 3 * s, set.y0, 3 * s, Math.max(1, set.w));
  }

  // The braid from the springs to the evidence gate: grey threads, a quiet weave. The leak pointed at lights its chords in
  // its own colour, so each setting's share of it shows.
  g.globalAlpha = 1;
  const spacing = 3.4 * s;
  for (const sub of L.subs) {
    if (sub.w < 0.2) continue;
    const on = chord === sub.leak;
    const setLit = st.litSetting === sub.setting;
    const a = on ? 0.85 : alphaFor(sub.leak) * (setLit ? 0.8 : st.litSetting ? 0.3 : 0.5);
    const col = on ? dirCol(C, sub.dir) : C.text2;
    g.globalAlpha = a * (on ? 0.2 : 0.22);
    g.fillStyle = col;
    g.beginPath();
    ribbon(g, L.xS, sub.y0, L.xE, sub.y1, sub.w);
    g.fill();
    g.globalAlpha = a;
    g.strokeStyle = col;
    g.lineWidth = (on ? 0.85 : 0.7) * s;
    const n = Math.max(1, Math.round(sub.w / spacing));
    g.beginPath();
    for (let i = 0; i < n; i++) {
      const o = ((i + 0.5) / n) * sub.w;
      const xm = (L.xS + L.xE) / 2;
      g.moveTo(L.xS, sub.y0 + o);
      g.bezierCurveTo(xm, sub.y0 + o, xm, sub.y1 + o, L.xE, sub.y1 + o);
    }
    g.stroke();
  }

  // The clean flow: hairlines from each spring into the spine, then the spine to the end.
  g.globalAlpha = 0.55;
  g.strokeStyle = C.faint;
  g.lineWidth = 0.8 * s;
  g.beginPath();
  for (const set of L.settings) {
    const xm = (L.xS + L.xE) / 2;
    g.moveTo(L.xS, set.yc);
    g.bezierCurveTo(xm, set.yc, xm, L.yS, L.xE, L.yS);
  }
  g.stroke();
  g.globalAlpha = 1;
  g.strokeStyle = C.text2;
  g.lineWidth = 1.6 * s;
  g.beginPath();
  g.moveTo(L.xE, L.yS);
  g.lineTo(L.xCard, L.yS);
  g.stroke();
  g.lineWidth = 1.1 * s;
  g.strokeStyle = C.text2;
  for (let x = L.xE + 34 * s; x < L.xCard - 20 * s; x += 64 * s) chevron(g, x, L.yS - 5 * s, 4 * s);

  // The claims priced on superseded weights, along the spine from the coded gate (the as-of playhead's mark).
  if (L.asOfW > 0 && st.asOf) {
    // Ink threads while the claims reproduce on the weights then in force; a blue edge once the correction is live.
    const x0 = L.xC, x1 = L.xCard, w = L.asOfW, y0 = L.yS - w / 2;
    const live = st.asOf.phase === 'deployed';
    g.fillStyle = C.surface3;
    g.fillRect(x0, y0, x1 - x0, w);
    g.strokeStyle = C.text;
    g.globalAlpha = 0.55;
    g.lineWidth = 0.8 * s;
    const n = Math.max(1, Math.round(w / spacing));
    g.beginPath();
    for (let i = 0; i < n; i++) { const y = y0 + ((i + 0.5) / n) * w; g.moveTo(x0, y); g.lineTo(x1, y); }
    g.stroke();
    g.globalAlpha = 1;
    g.strokeStyle = live ? C.blue : C.text;
    g.lineWidth = (live ? 1.8 : 1.2) * s;
    g.setLineDash(live ? [] : [4 * s, 3 * s]);
    g.strokeRect(x0 + 0.5, y0 + 0.5, x1 - x0 - 1, Math.max(1, w - 1));
    g.setLineDash([]);
  }

  // What the open queries would add if answered: hollow, dashed blue edges and a sparse hatch, no fill. It isn't part of
  // the trunk, a gate or a total.
  const ch = L.chan;
  if (ch && ch.w > 0.3) {
    const a = alphaFor(ch.leak);
    const path = bandPath(L, ch.peelX, ch.yE, ch.yCard, ch.w);
    if (sparse && ch.w >= 3 * s) {
      g.globalAlpha = a * 0.55;
      g.fillStyle = sparse;
      g.fill(path);
    }
    g.globalAlpha = a;
    g.strokeStyle = C.blue;
    g.lineWidth = (lit(ch.leak) > 0.01 ? 1.4 : 1.1) * s;
    g.setLineDash([5 * s, 4 * s]);
    g.beginPath();
    linePath(g, L, ch.peelX, ch.yE, ch.yCard, 0);
    linePath(g, L, ch.peelX, ch.yE, ch.yCard, ch.w);
    g.moveTo(L.xE, ch.yE);
    g.lineTo(L.xE, ch.yE + ch.w);
    g.stroke();
    g.setLineDash([]);
  }

  // The leaks: blue threads for what the claim leaves out, hatching for queries and for billing without support.
  for (const p of L.parts) {
    if (p.w < 0.05) continue;
    const a = alphaFor(p.leak.id);
    const path = bundlePath(L, p);
    // A query's band is hatched blue in every measure: its gap waits on the provider's answer.
    const query = p.leak.query && p.dir !== 'down';
    const dir: Dir = query ? 'up' : p.dir;
    const hatched = dir === 'down' || query;
    const col = dirCol(C, dir);
    g.globalAlpha = a;
    if (hatched) {
      g.fillStyle = dir === 'down' ? H.accent : H.blue;
      g.fill(path);
      g.globalAlpha = a * 0.12;
      g.fillStyle = col;
      g.fill(path);
    } else {
      g.globalAlpha = a * (dir === 'neutral' ? 0.16 : 0.2);
      g.fillStyle = col;
      g.fill(path);
      g.globalAlpha = a * (dir === 'neutral' ? 0.7 : 0.95);
      g.strokeStyle = col;
      g.lineWidth = 0.85 * s;
      const n = Math.max(1, Math.round(p.w / spacing));
      g.beginPath();
      for (let i = 0; i < n; i++) threadPath(g, L, p, ((i + 0.5) / n) * p.w);
      g.stroke();
    }
    // Edges: a hairline each side, stronger when the leak is open.
    g.globalAlpha = a;
    g.strokeStyle = col;
    g.lineWidth = (lit(p.leak.id) > 0.01 ? 1.4 : 1) * s;
    if (p.w >= 1.2) {
      g.beginPath();
      threadPath(g, L, p, 0);
      threadPath(g, L, p, p.w);
      g.stroke();
    } else {
      g.lineWidth = Math.max(1, p.w) * s;
      g.setLineDash(dir === 'neutral' || p.w < 0.3 ? [3 * s, 3 * s] : []);
      g.beginPath();
      threadPath(g, L, p, p.w / 2);
      g.stroke();
      g.setLineDash([]);
    }
    // Chevrons on the wider bands show which way the gap runs.
    if (p.w >= 9 * s) {
      g.strokeStyle = col;
      g.globalAlpha = a * 0.9;
      g.lineWidth = 1.1 * s;
      for (const u of [0.42, 0.8]) {
        const q = along(L, p, u);
        chevron(g, q.x, q.y, Math.min(5 * s, p.w / 3), q.dy);
      }
    }
    // The node where the leak lands.
    g.globalAlpha = a;
    g.fillStyle = col;
    g.fillRect(L.xCard, p.yCard, 3 * s, Math.max(1, p.w));
  }
  g.globalAlpha = 1;

  // Gates: hairlines across the trunk, with what is still at stake.
  g.textAlign = 'center';
  for (const gt of L.gates) {
    const x = Math.round(gt.x) + 0.5;
    g.strokeStyle = C.borderStrong;
    g.lineWidth = 1;
    g.setLineDash([2 * s, 3 * s]);
    g.beginPath();
    g.moveTo(x, 40 * s);
    g.lineTo(x, gt.y0 - 8 * s);
    g.stroke();
    g.setLineDash([]);
    g.strokeStyle = C.text2;
    g.beginPath();
    g.moveTo(x, gt.y0 - 8 * s);
    g.lineTo(x, gt.y1 + 8 * s);
    g.stroke();
    g.font = F.label;
    g.fillStyle = C.faint;
    g.fillText(gt.label.toUpperCase(), gt.x, 13 * s);
    g.font = F.title;
    g.fillStyle = C.text;
    g.fillText(fmtFor(m, gt.remaining), gt.x, 33 * s);
  }
  g.textAlign = 'left';
  g.restore();
}

function chevron(g: CanvasRenderingContext2D, x: number, y: number, r: number, slope = 0): void {
  const a = Math.atan(slope);
  const c = Math.cos(a), sn = Math.sin(a);
  const pt = (dx: number, dy: number) => [x + dx * c - dy * sn, y + dx * sn + dy * c] as const;
  const [ax, ay] = pt(-r * 0.6, -r);
  const [bx, by] = pt(r * 0.6, 0);
  const [cx, cy] = pt(-r * 0.6, r);
  g.beginPath();
  g.moveTo(ax, ay);
  g.lineTo(bx, by);
  g.lineTo(cx, cy);
  g.stroke();
}

// The stage component ------------------------------------------------------------------------------------------------------

export interface RiverEvents {
  hover?(leak: string | null): void;
  select?(leak: string | null): void;
}

/** What the settings' figures and the end of the spine mean, per measure (P0's definitions). */
const INFLOW: Record<Measure, string> = { dollars: 'As billed, plus missed', count: 'Encounters', quality: 'Encounters' };
const QUIET_LINE: Record<Measure, string> = { dollars: 'No dollar effect', count: 'No encounters', quality: 'No quality effect' };

export class RiverStage {
  readonly el: HTMLElement;
  readonly canvas: HTMLCanvasElement;
  private words: HTMLElement;
  private caption: HTMLElement;
  private inflow: HTMLElement;
  private footer: HTMLElement;
  private g: CanvasRenderingContext2D;
  private C: Palette;
  private H: Record<HatchColor, CanvasPattern>;
  private sparse: CanvasPattern;
  private W = 0;
  private Hh = 0;
  private dpr = 1;
  private model: RiverModel | null = null;
  private measure: Measure = 'dollars';
  private open = new Map<string, number>();
  private openTarget = new Map<string, number>();
  private selected: string | null = null;
  private hovered: string | null = null;
  private litSetting: string | null = null;
  private front = 1;
  private asOf: AsOfMark | null = null;
  private from: Layout | null = null;
  private to: Layout | null = null;
  private morph = { t0: 0, ms: 0 };
  private raf = 0;
  private paths: { id: string; path: Path2D; thin: boolean; p: PartL }[] = [];
  private cards = new Map<string, HTMLElement>();
  private setEls = new Map<string, HTMLElement>();
  /** Each card's height and the centre of its first figure from its top, measured when its words change. */
  private sizes = new Map<string, { h: number; fy: number }>();
  private cardW = 0;
  private shown = new Set<string>();
  private offs: (() => void)[] = [];
  private ev: RiverEvents;
  private last: Layout | null = null;

  constructor(host: HTMLElement, ev: RiverEvents = {}) {
    this.ev = ev;
    this.canvas = h('canvas', { class: 'sc-canvas', 'aria-label': 'The gap river', role: 'img' });
    this.caption = h('div', { class: 'sc-caption' });
    this.inflow = h('div', { class: 'sc-inflow' }, h('span', { class: 'k' }), h('span', { class: 'v' }));
    this.footer = h('div', { class: 'sc-quiet' });
    this.words = h('div', { class: 'sc-words' }, this.caption, this.inflow, this.footer);
    this.el = h('div', { class: 'sc-river-draw' }, this.canvas, this.words);
    host.append(this.el);
    const f = fitLayout(this.canvas);
    this.g = f.g; this.W = f.w; this.Hh = f.h; this.dpr = f.dpr;
    this.C = palette(this.el);
    this.H = this.hatches();
    this.sparse = canvasHatch(this.g, this.C.blue, { gap: 11, width: 1, dpr: this.dpr });
    this.offs.push(watchSize(this.el, () => this.resize()));
    this.canvas.addEventListener('pointermove', (e) => this.pointer(e));
    this.canvas.addEventListener('pointerleave', () => this.setHover(null));
    this.canvas.addEventListener('click', (e) => {
      const id = this.hit(e);
      if (id) this.ev.select?.(id === this.selected ? null : id);
    });
  }

  get layoutNow(): Layout | null { return this.last; }
  get currentMeasure(): Measure { return this.measure; }
  get currentModel(): RiverModel | null { return this.model; }

  retheme(): void {
    this.C = palette(this.el);
    this.H = this.hatches();
    this.sparse = canvasHatch(this.g, this.C.blue, { gap: 11, width: 1, dpr: this.dpr });
    this.request();
  }

  setModel(model: RiverModel, measure: Measure): void {
    this.model = model;
    this.measure = measure;
    this.buildWords();
    this.relayout(0);
  }

  /** Another river of the same shape (one hospital's, or the system's again): every width eases to its new value. */
  swapModel(model: RiverModel, ms = 700): void {
    if (!this.model) { this.setModel(model, this.measure); return; }
    this.model = model;
    this.relayout(ms);
    this.updateWords(true);
    if (this.hovered) this.showShares(this.hovered);
  }

  /** Switch the measure; widths and figures move to their new values. A leak pointed at closes. */
  setMeasure(m: Measure, ms = 700): void {
    if (!this.model || m === this.measure) return;
    this.measure = m;
    if (this.hovered) {
      this.hovered = null;
      this.canvas.style.cursor = '';
      this.ev.hover?.(null);
    }
    for (const l of this.model.leaks) this.openTarget.set(l.id, l.id === this.selected ? 1 : 0);
    this.syncCards();
    this.relayout(ms);
    this.updateWords(true);
    this.showShares(this.selected);
  }

  setAsOf(mark: AsOfMark | null, ms = 0): void {
    this.asOf = mark;
    this.relayout(ms);
    this.updateWords(false);
  }

  /** Open a leak as if pointed at (null closes). */
  setHover(id: string | null): void {
    if (id === this.hovered) return;
    this.hovered = id;
    this.canvas.style.cursor = id ? 'pointer' : '';
    for (const l of this.model?.leaks ?? []) this.openTarget.set(l.id, l.id === id || l.id === this.selected ? 1 : 0);
    this.ev.hover?.(id);
    this.showShares(id ?? this.selected);
    this.relayout(380);
    this.syncCards();
  }

  /** Light a setting's spring, label and chords (a strip pointed at lights where its encounter came from). */
  lightSetting(id: string | null): void {
    if (id === this.litSetting) return;
    this.litSetting = id;
    for (const [sid, el] of this.setEls) el.classList.toggle('lit', sid === id);
    this.request();
  }

  select(id: string | null): void {
    this.selected = id;
    for (const l of this.model?.leaks ?? []) this.openTarget.set(l.id, l.id === id || l.id === this.hovered ? 1 : 0);
    this.showShares(this.hovered ?? id);
    this.relayout(420);
    this.syncCards();
    if (id) {
      const c = this.cards.get(id);
      if (c) setTimeout(() => void ringOnce(c.querySelector('.fig') ?? c, { color: this.dirColor(id) }), 260);
    }
  }

  /** The flow runs in from the left and settles; figures count up as it reaches them. */
  settle(ms = 1700): Promise<void> {
    this.front = 0;
    this.shown.clear();
    for (const el of [...this.cards.values(), ...this.setEls.values()]) el.classList.remove('on');
    return new Promise((res) => {
      const t0 = performance.now();
      const step = (n: number) => {
        const u = Math.min(1, (n - t0) / ms);
        this.front = EASE(u);
        this.revealWords();
        this.paint();
        if (u < 1) requestAnimationFrame(step);
        else { this.front = 1; this.revealWords(); this.paint(); res(); }
      };
      requestAnimationFrame(step);
    });
  }

  /** Hide the flow before it settles (the demo's first frame). */
  hold(): void { this.front = 0; for (const el of [...this.cards.values(), ...this.setEls.values()]) el.classList.remove('on'); this.request(); }

  cardFor(id: string): HTMLElement | undefined { return this.cards.get(id); }

  /** The centre of a leak's band where it fans out, in page coordinates (for the demo's pointer and the camera's ring). */
  leakPoint(id: string, u = 0.8): { x: number; y: number } | null {
    const L = this.last;
    const p = L?.parts.filter((x) => x.leak.id === id).sort((a, b) => b.w - a.w)[0];
    if (!L || !p) return null;
    const q = along(L, p, u);
    const r = this.canvas.getBoundingClientRect();
    return { x: r.left + q.x, y: r.top + q.y };
  }

  /** Where a leak's band sits (its query channel, when the band carries nothing in this measure), in the canvas's own
   * pixels from its top-left corner (for the camera's ring on the shrinking river). */
  bandPoint(id: string, u = 0.62): { x: number; y: number } | null {
    const L = this.last;
    if (!L) return null;
    const p = L.parts.filter((x) => x.leak.id === id).sort((a, b) => b.w - a.w)[0];
    const band = p && p.w > 0.5 ? p : L.chan?.leak === id ? { ...L.chan, dir: 'up' as Dir } : p;
    if (!band) return null;
    const q = along(L, band, u);
    return { x: q.x, y: q.y };
  }

  destroy(): void {
    cancelAnimationFrame(this.raf);
    this.offs.forEach((f) => f());
    this.el.remove();
  }

  // Internals -------------------------------------------------------------------------------------------------------------

  private hatches() {
    const C = this.C;
    return canvasHatches(this.g, { accent: C.accent, blue: C.blue, ink: C.text2, faint: C.faint, fail: C.fail, text: C.text }, this.dpr);
  }

  private resize(): void {
    const f = fitLayout(this.canvas);
    this.g = f.g; this.W = f.w; this.Hh = f.h; this.dpr = f.dpr;
    this.H = this.hatches();
    this.sparse = canvasHatch(this.g, this.C.blue, { gap: 11, width: 1, dpr: this.dpr });
    this.measureCards();
    this.relayout(0);
  }

  private target(): Layout | null {
    if (!this.model || this.W < 50 || this.Hh < 50) return null;
    return layout(this.model, this.measure, this.W, this.Hh, this.openTarget, this.asOf, this.footBand());
  }

  /** The caption's band at the foot of the river, as wide as the river left of the column of figures. */
  private footBand(): number {
    const s = rem(1) / 15;
    const xCard = this.W - 292 * s;
    this.caption.style.maxWidth = `${Math.max(240, Math.round(xCard - 16 * s))}px`;
    return this.caption.offsetHeight + 10 * s;
  }

  private relayout(ms: number): void {
    const next = this.target();
    if (!next) return;
    this.from = ms > 0 && this.last ? this.last : null;
    this.to = next;
    this.morph = { t0: performance.now(), ms };
    for (const [k, v] of this.openTarget) if (ms <= 0) this.open.set(k, v);
    this.request();
  }

  private request(): void {
    if (this.raf) return;
    this.raf = requestAnimationFrame(() => { this.raf = 0; this.frame(); });
  }

  private frame(): void {
    if (!this.to) return;
    const u = this.morph.ms > 0 ? Math.min(1, (performance.now() - this.morph.t0) / this.morph.ms) : 1;
    const e = EASE(u);
    for (const [k, v] of this.openTarget) {
      const o = this.open.get(k) ?? 0;
      this.open.set(k, u >= 1 ? v : lerp(o, v, Math.min(1, e * 0.5 + 0.2)));
    }
    this.last = this.from && u < 1 ? mix(this.from, this.to, e) : this.to;
    this.paint();
    if (u < 1) this.request();
  }

  private paint(): void {
    const L = this.last ?? this.to;
    if (!L || !this.model) return;
    const g = this.g;
    g.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    g.clearRect(0, 0, this.W, this.Hh);
    drawRiver(g, L, this.measure, this.C, this.H, fonts(), {
      open: this.open, selected: this.selected, hovered: this.hovered, litSetting: this.litSetting, front: this.front, asOf: this.asOf,
    }, this.sparse);
    this.paths = L.parts.filter((p) => p.w > 0.05).map((p) => ({ id: p.leak.id, path: bundlePath(L, p), thin: p.w < 10, p }));
    if (L.chan && L.chan.w > 0.3) {
      const c = L.chan;
      const fake = { leak: this.model.leaks.find((x) => x.id === c.leak)!, dir: 'up' as Dir, w: c.w, yE: c.yE, peelX: c.peelX, yCard: c.yCard, side: 'above' as const };
      this.paths.push({ id: c.leak, path: bandPath(L, c.peelX, c.yE, c.yCard, c.w), thin: c.w < 10, p: fake });
    }
    this.placeWords(L);
  }

  private hit(e: MouseEvent): string | null {
    const r = this.canvas.getBoundingClientRect();
    const x = e.clientX - r.left, y = e.clientY - r.top;
    const L = this.last;
    if (!L || x < L.xE) return null;
    const g = this.g;
    g.save();
    g.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    const px = x * this.dpr, py = y * this.dpr;
    let found: string | null = null;
    for (const q of this.paths) {
      if (g.isPointInPath(q.path, px, py)) { found = q.id; break; }
    }
    if (!found) {
      g.lineWidth = 12;
      for (const q of this.paths) {
        if (!q.thin) continue;
        const c = new Path2D();
        linePath(c, L, q.p.peelX, q.p.yE, q.p.yCard, q.p.w / 2);
        if (g.isPointInStroke(c, px, py)) { found = q.id; break; }
      }
    }
    g.restore();
    return found;
  }

  private pointer(e: PointerEvent): void {
    this.setHover(this.hit(e));
  }

  private dirColor(id: string): 'blue' | 'accent' | 'text' {
    const l = this.model?.leaks.find((x) => x.id === id);
    return l?.dominant === 'up' ? 'blue' : l?.dominant === 'down' ? 'accent' : 'text';
  }

  // Words --------------------------------------------------------------------------------------------------------------

  /** The line under the river that says what its width is (the river keeps clear of it). */
  setCaption(text: string): void {
    if (this.caption.textContent === text) return;
    this.caption.textContent = text;
    this.relayout(0);
  }

  private buildWords(): void {
    this.words.replaceChildren(this.caption, this.inflow, this.footer);
    this.cards.clear();
    this.setEls.clear();
    this.sizes.clear();
    const model = this.model!;
    for (const st of model.settings) {
      const el = h('div', { class: 'sc-set', 'data-setting': st.id },
        h('div', { class: 't' }, st.label),
        h('div', { class: 'n' }, h('span', { class: 'tot' }), h('span', { class: 'gap' })));
      this.setEls.set(st.id, el);
      this.words.append(el);
    }
    const mk = (id: string, title: string, dir: Dir | 'clean') => {
      const el = h('button', { type: 'button', class: `sc-card d-${dir}`, 'data-leak': id },
        h('span', { class: 'figs' }, h('span', { class: 'fig' }), h('span', { class: 'fig2' })),
        h('span', { class: 'tt' }, title), h('span', { class: 'cond' }), h('span', { class: 'sub' }));
      el.addEventListener('pointerenter', () => { if (id !== 'reported') this.setHover(id); });
      el.addEventListener('pointerleave', () => { if (id !== 'reported') this.setHover(null); });
      el.addEventListener('click', () => { if (id !== 'reported') this.ev.select?.(id === this.selected ? null : id); });
      this.cards.set(id, el);
      this.words.append(el);
    };
    for (const l of model.leaks) mk(l.id, l.label, l.dominant);
    mk('reported', 'Billing and record agree', 'clean');
    this.updateWords(false);
  }

  /** Figures and lines under each title, for the current measure. */
  private updateWords(animate: boolean): void {
    const model = this.model;
    if (!model) return;
    const m = this.measure;
    const gap = gapOf(model, m);
    const show = (el: HTMLElement, id: string, v: number) => {
      if (animate && this.shown.has(id)) void countUp(el, v, { render: (x) => fmtFor(m, x), ms: 700 });
      else if (this.shown.has(id) || this.front >= 1) el.textContent = fmtFor(m, v);
    };
    for (const l of model.leaks) {
      const el = this.cards.get(l.id);
      if (!el) continue;
      const quiet = quietIn(l, m);
      el.classList.toggle('quiet', quiet);
      el.tabIndex = quiet ? -1 : 0;
      const up = partOf(l, 'up', m), down = partOf(l, 'down', m);
      const both = up > 0 && down > 0;
      // The larger direction leads; a leak that goes both ways shows the other under it, in its own colour.
      const first: Dir = l.query ? 'up' : both ? (down > up ? 'down' : 'up') : l.dominant;
      const fv = both ? (first === 'up' ? up : down) : l.total[m];
      const fig = el.querySelector<HTMLElement>('.fig')!, fig2 = el.querySelector<HTMLElement>('.fig2')!;
      fig.dataset.dir = first;
      fig.dataset.v = String(fv);
      show(fig, l.id, fv);
      if (both) {
        const second: Dir = first === 'up' ? 'down' : 'up';
        const sv = first === 'up' ? down : up;
        fig2.dataset.dir = second;
        fig2.dataset.v = String(sv);
        fig2.textContent = fmtFor(m, sv);
        fig2.hidden = false;
      } else {
        fig2.hidden = true;
        delete fig2.dataset.dir;
        delete fig2.dataset.v;
        fig2.textContent = '';
      }
      el.className = el.className.replace(/\bd-(up|down|neutral|clean)\b/, `d-${first}`);
      const cond = el.querySelector<HTMLElement>('.cond')!;
      const ia = m === 'dollars' ? l.ifAnswered : null;
      cond.hidden = !ia;
      cond.textContent = ia ? `up to ${fmtNum(ia.amount, 'usd_compact')} if providers confirm` : '';
      let sub = `${fmtNum(l.total.count)} encounters · ${shareText(l.total[m], gap)}`;
      if (ia && !l.total.dollars) sub = `${fmtNum(l.total.count)} encounters · ${fmtNum(ia.queries)} queries priced`;
      el.querySelector('.sub')!.textContent = sub;
      el.dataset.dir = first;
      el.title = [l.description, ia ? ia.note : ''].filter(Boolean).join(' ');
    }
    const rep = this.cards.get('reported');
    const stage = model.stages.find((x) => x.id === 'reported');
    if (rep && stage) {
      const fig = rep.querySelector<HTMLElement>('.fig')!;
      const enc = model.encounters ?? stage.v.count + (model.withFindings ?? 0);
      // Dollars: the expected payment where billing and the record agree. Count: encounters with no finding. Quality:
      // encounters whose quality results don't move.
      const v = m === 'quality' && model.withQuality != null && model.encounters != null ? model.encounters - model.withQuality : stage.v[m];
      show(fig, 'reported', v);
      fig.dataset.v = String(v);
      const tt = rep.querySelector<HTMLElement>('.tt')!;
      tt.textContent = m === 'dollars' ? 'Billing and record agree' : m === 'count' ? 'Encounters, no finding' : 'Encounters, results unchanged';
      const inflow = model.stages.find((x) => x.id === 'evidence')?.v.dollars ?? 0;
      const a = this.asOf;
      rep.querySelector('.sub')!.textContent = a && a.active && a.count > 0
        ? `${fmtNum(a.count)} claims ${a.label}`
        : m === 'dollars' ? `expected payment: ${fmtNum(inflow, 'usd_compact')} in, less the ${fmtNum(gap, 'usd_compact')} gap`
          : m === 'count' ? `of ${fmtNum(enc)}; ${fmtNum(model.withFindings ?? gap)} have a finding`
            : model.withQuality != null ? `of ${fmtNum(enc)}; ${fmtNum(gap)} entries move on the other ${fmtNum(model.withQuality)}` : 'quality results';
    }
    const k = this.inflow;
    k.querySelector('.k')!.textContent = INFLOW[m];
    const evid = model.stages.find((x) => x.id === 'evidence');
    k.querySelector('.v')!.textContent = m === 'dollars' ? fmtNum(evid?.v.dollars ?? 0, 'usd_compact') : fmtNum(model.encounters ?? evid?.v.count ?? 0);
    for (const st of model.settings) {
      const el = this.setEls.get(st.id);
      if (!el) continue;
      // Settings carry their totals in short form; the cards and the rail have the exact figures and their receipts.
      const short = (v: number) => (m === 'dollars' ? fmtFor(m, v) : shortCount(v));
      el.querySelector('.tot')!.textContent = m === 'dollars' ? fmtNum(st.total.dollars, 'usd_compact') : shortCount(st.total.count);
      el.dataset.gap = ` · ${short(st.atRisk[m])} ${m === 'dollars' ? 'at stake' : m === 'count' ? 'with a gap' : 'entries move'}`;
      if (!el.classList.contains('share')) el.querySelector('.gap')!.textContent = el.dataset.gap;
    }
    // The leaks with nothing in this measure, on one line under the column.
    const quiet = model.leaks.filter((l) => quietIn(l, m));
    this.footer.replaceChildren(...(quiet.length ? [h('span', { class: 'k' }, QUIET_LINE[m]),
      ...quiet.map((l) => {
        const b = h('button', { type: 'button', 'data-leak': l.id, title: l.description },
          l.label, l.total.count && m !== 'count' ? h('small', null, ` ${fmtNum(l.total.count)} encounters`) : null);
        b.addEventListener('click', () => this.ev.select?.(l.id === this.selected ? null : l.id));
        return b;
      })] : []));
    this.footer.hidden = !quiet.length;
    this.measureCards();
  }

  /** While a leak is pointed at, each setting says its share of that leak. */
  private showShares(id: string | null): void {
    const model = this.model;
    const l = id ? model?.leaks.find((x) => x.id === id) : undefined;
    const m = this.measure;
    for (const [sid, el] of this.setEls) {
      const gapEl = el.querySelector('.gap')!;
      if (!l || !(l.total[m] > 0)) {
        el.classList.remove('share');
        gapEl.textContent = el.dataset.gap ?? '';
        continue;
      }
      const v = l.parts.reduce((a, p) => a + (p.bySetting[m][sid] ?? 0), 0);
      el.classList.add('share');
      el.dataset.tone = l.dominant;
      gapEl.textContent = v > 0 ? ` · ${shareText(v, l.total[m])} of this leak` : ' · none of this leak';
    }
  }

  /** Measure each card once its words change, so placing them each frame reads no layout. */
  private measureCards(): void {
    for (const [id, el] of this.cards) {
      const fig = el.querySelector<HTMLElement>('.fig');
      const hgt = el.offsetHeight;
      if (!hgt) continue;
      this.sizes.set(id, { h: hgt, fy: fig ? fig.offsetTop + fig.offsetHeight / 2 : hgt / 2 });
    }
  }

  private revealWords(): void {
    const L = this.last ?? this.to;
    if (!L) return;
    const xf = lerp(-20, L.W + 40, this.front);
    for (const el of this.setEls.values()) if (xf > 40 && !el.classList.contains('on')) el.classList.add('on');
    for (const [id, el] of this.cards) {
      if (xf >= L.xCard + 10 && !this.shown.has(id)) {
        this.shown.add(id);
        el.classList.add('on');
        const fig = el.querySelector<HTMLElement>('.fig')!;
        const m = this.measure;
        const v = Number(fig.dataset.v ?? 0);
        void countUp(fig, v, { from: 0, render: (x) => fmtFor(m, x), ms: 900 });
      }
    }
  }

  /** Words on the stage: the settings at their springs, each card with its first figure level with its band's end (pushed
   * apart where they would meet, with a hairline back to the band when one moves more than 8 px), and the footer. */
  private placeWords(L: Layout): void {
    const s = rem(1) / 15;
    for (const st of L.settings) {
      const el = this.setEls.get(st.id);
      if (el) el.style.transform = `translate(0px, ${Math.round(st.yc)}px) translateY(-50%)`;
      if (el) el.style.width = `${Math.round(L.xS - 14 * s)}px`;
    }
    // A setting another river doesn't have (one hospital's) fades out.
    for (const [sid, el] of this.setEls) el.classList.toggle('off', !L.settings.some((x) => x.id === sid));
    this.inflow.style.width = `${Math.round(L.xS - 14 * s)}px`;
    const x = Math.round(L.xCard + 12 * s), w = Math.round(L.W - L.xCard - 12 * s);
    // The cards' width decides how their titles wrap, so a new width measures them again before they are placed.
    if (w !== this.cardW) {
      this.cardW = w;
      for (const el of this.cards.values()) el.style.width = `${w}px`;
      this.footer.style.width = `${w}px`;
      this.measureCards();
    }
    const items: { id: string; el: HTMLElement; top: number; h: number; fy: number; yc: number }[] = [];
    for (const sl of L.slots) {
      const el = this.cards.get(sl.id);
      if (!el || el.classList.contains('quiet')) continue;
      const z = this.sizes.get(sl.id) ?? { h: 40 * s, fy: 14 * s };
      items.push({ id: sl.id, el, top: sl.yc - z.fy, h: z.h, fy: z.fy, yc: sl.yc });
    }
    const gapY = 3 * s;
    for (let i = 1; i < items.length; i++) {
      const p = items[i - 1]!, q = items[i]!;
      if (q.top < p.top + p.h + gapY) q.top = p.top + p.h + gapY;
    }
    const floor = (L.footY ?? L.H) - 2 * s;
    for (let i = items.length - 1; i >= 0; i--) {
      const q = items[i]!;
      const max = i === items.length - 1 ? floor - q.h : items[i + 1]!.top - gapY - q.h;
      if (q.top > max) q.top = Math.max(0, max);
    }
    const leaders: [number, number][] = [];
    for (const it of items) {
      it.el.style.transform = `translate(${x}px, ${Math.round(it.top)}px)`;
      const fyAt = it.top + it.fy;
      if (Math.abs(fyAt - it.yc) > 8 * s) leaders.push([it.yc, fyAt]);
    }
    if (L.footY != null) this.footer.style.transform = `translate(${x}px, ${Math.round(L.footY)}px)`;
    // Hairlines from a band's end to its card's figure, when the card had to move.
    if (leaders.length && this.front >= 1) {
      const g = this.g;
      g.save();
      g.strokeStyle = this.C.borderStrong;
      g.lineWidth = 1;
      g.beginPath();
      for (const [y0, y1] of leaders) {
        g.moveTo(L.xCard + 3 * s, Math.round(y0) + 0.5);
        g.lineTo(L.xCard + 7 * s, Math.round(y0) + 0.5);
        g.lineTo(x - 1, Math.round(y1) + 0.5);
      }
      g.stroke();
      g.restore();
    }
    if (this.front >= 1) for (const el of [...this.cards.values(), ...this.setEls.values()]) el.classList.add('on');
  }

  private syncCards(): void {
    for (const [id, el] of this.cards) {
      el.classList.toggle('open', id === this.hovered || id === this.selected);
      el.classList.toggle('sel', id === this.selected);
      el.classList.toggle('dim', !!(this.hovered || this.selected) && id !== this.hovered && id !== this.selected && id !== 'reported');
      el.setAttribute('aria-pressed', String(id === this.selected));
    }
    for (const b of this.footer.querySelectorAll<HTMLElement>('button[data-leak]')) b.classList.toggle('on', b.dataset.leak === this.selected);
  }
}
